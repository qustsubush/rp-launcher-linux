from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

from backend import paths
from i18n import t

Log = Callable[[str], None]

ASSETS = (
    Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    / "assets" / "patches"
)

KERNELBASE_REL = "files/lib/wine/x86_64-windows/kernelbase.dll"
NTDLL_REL = "files/lib/wine/x86_64-unix/ntdll.so"

GMHW_RVA = 0x2D730
GMHW_RESUME = 0x2D738
KB_OLD_PROLOGUE = bytes.fromhex("488da42400000000")
KB_CAVE_RVA = 0x90A00
KB_CAVE_END = 0x91000

NTDLL_PAYLOAD_VADDR = 0x82080
SEGV_HANDLER = 0x4EDE0
SEGV_RESUME = 0x4EDE8
NTDLL_OLD_PROLOGUE = bytes.fromhex("5531c0b913000000")
NTCREATE_FILE = 0x23980
OLD_NTCREATE = bytes.fromhex("554989d24889e5")


class RagePatchError(Exception):
    pass


def _kernelbase(root: Path) -> Path:
    return root / KERNELBASE_REL


def _ntdll(root: Path) -> Path:
    return root / NTDLL_REL


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as exc:
        raise RagePatchError(t("ragepatch.err.read", path=path, err=exc))


def _replace(path: Path, data: bytes) -> None:
    mode = path.stat().st_mode
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_bytes(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def is_kernelbase_patched(root: Path) -> bool:
    kb = _kernelbase(root)
    try:
        data = kb.read_bytes()
    except OSError:
        return False
    if len(data) < GMHW_RVA + 8:
        return False
    if data[GMHW_RVA] != 0xE9:
        return False
    disp = struct.unpack_from("<i", data, GMHW_RVA + 1)[0]
    return GMHW_RVA + 5 + disp == KB_CAVE_RVA


def is_ntdll_payload_patched(root: Path) -> bool:
    so = _ntdll(root)
    try:
        data = so.read_bytes()
    except OSError:
        return False
    if len(data) < SEGV_HANDLER + 8:
        return False
    if data[SEGV_HANDLER] != 0xE9:
        return False
    disp = struct.unpack_from("<i", data, SEGV_HANDLER + 1)[0]
    return SEGV_HANDLER + 5 + disp == NTDLL_PAYLOAD_VADDR


def _build_kernelbase_hook() -> bytes:
    src = ASSETS / "kernelbase_hook.S"
    if not src.is_file():
        raise RagePatchError(t("ragepatch.err.asset", path=src))
    try:
        with tempfile.TemporaryDirectory(prefix="kbrp_") as td:
            td_path = Path(td)
            obj = td_path / "hook.o"
            elf = td_path / "hook.elf"
            out = td_path / "hook.bin"
            subprocess.run(["as", "--64", str(src), "-o", str(obj)], check=True,
                           capture_output=True)
            subprocess.run(
                ["ld", "-Ttext", hex(KB_CAVE_RVA),
                 "--defsym", f"gmhw_resume={hex(GMHW_RESUME)}",
                 "-e", "hook_entry", "-o", str(elf), str(obj)],
                check=True, capture_output=True,
            )
            subprocess.run(
                ["objcopy", "-O", "binary", "--only-section=.text", str(elf), str(out)],
                check=True, capture_output=True,
            )
            data = out.read_bytes()
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = exc.stderr.decode(errors="replace") if isinstance(exc, subprocess.CalledProcessError) else str(exc)
        raise RagePatchError(t("ragepatch.err.build", name="kernelbase hook", err=detail))
    if not data:
        raise RagePatchError(t("ragepatch.err.build", name="kernelbase hook", err="empty"))
    if KB_CAVE_RVA + len(data) >= KB_CAVE_END:
        raise RagePatchError(t("ragepatch.err.build", name="kernelbase hook", err="too large"))
    return data


def apply_kernelbase(root: Path, log: Log) -> None:
    kb = _kernelbase(root)
    if not kb.is_file():
        raise RagePatchError(t("ragepatch.err.kb_missing", path=kb))
    if is_kernelbase_patched(root):
        log(t("ragepatch.log.kb_already"))
        return
    raw = _read(kb)
    if len(raw) < KB_CAVE_END:
        raise RagePatchError(t("ragepatch.err.kb_unsupported"))
    if raw[GMHW_RVA:GMHW_RVA + 8] != KB_OLD_PROLOGUE:
        raise RagePatchError(t("ragepatch.err.kb_unsupported"))
    if any(raw[KB_CAVE_RVA:KB_CAVE_END]):
        raise RagePatchError(t("ragepatch.err.kb_cave"))
    hook = _build_kernelbase_hook()
    out = bytearray(raw)
    out[KB_CAVE_RVA:KB_CAVE_RVA + len(hook)] = hook
    disp = KB_CAVE_RVA - (GMHW_RVA + 5)
    out[GMHW_RVA:GMHW_RVA + 5] = b"\xe9" + struct.pack("<i", disp)
    out[GMHW_RVA + 5:GMHW_RVA + 8] = b"\x90\x90\x90"
    _replace(kb, bytes(out))
    if not is_kernelbase_patched(root):
        raise RagePatchError(t("ragepatch.err.verify"))
    log(t("ragepatch.log.kb_patched"))


def _bit_define(name: str, path: Path) -> str:
    escaped = str(path).replace("\\", "\\\\").replace('"', '\\"')
    return f'-D{name}="{escaped}"'


def _build_ntdll_payload() -> bytes:
    src_c = ASSETS / "ntdll_payload.c"
    src_s = ASSETS / "ntdll_payload.S"
    for p in (src_c, src_s):
        if not p.is_file():
            raise RagePatchError(t("ragepatch.err.asset", path=p))
    log_ntdll = paths.LOGS_DIR / "rage-mp-ntdll.log"
    log_table = paths.LOGS_DIR / "rage-mp-ntdll-table.log"
    try:
        paths.LOGS_DIR.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="ntdllrp_") as td:
            td_path = Path(td)
            c_o = td_path / "payload_c.o"
            s_o = td_path / "payload_s.o"
            ld_script = td_path / "link.ld"
            elf = td_path / "payload.elf"
            out = td_path / "payload.bin"
            ld_script.write_text(
                f"SECTIONS {{\n"
                f"  . = {hex(NTDLL_PAYLOAD_VADDR)};\n"
                f"  .payload : {{ *(.payload) *(.text*) *(.rodata*) }}\n"
                f"  /DISCARD/ : {{ *(.comment) *(.note*) *(.eh_frame*) }}\n"
                f"}}\n"
            )
            subprocess.run(
                ["gcc", "-c", "-Os", "-fPIC", "-ffreestanding", "-fno-builtin",
                 "-fno-stack-protector", "-fno-asynchronous-unwind-tables",
                 "-fno-unwind-tables", "-mno-red-zone",
                 _bit_define("LOG_PATH", log_ntdll),
                 _bit_define("TABLE_LOG_PATH", log_table),
                 str(src_c), "-o", str(c_o)],
                check=True, capture_output=True,
            )
            subprocess.run(["as", "--64", str(src_s), "-o", str(s_o)],
                           check=True, capture_output=True)
            subprocess.run(
                ["ld", "-T", str(ld_script),
                 "--defsym", f"segv_handler_resume={hex(SEGV_RESUME)}",
                 "-e", "ntdll_hook_entry", "-o", str(elf), str(s_o), str(c_o)],
                check=True, capture_output=True,
            )
            nm_out = subprocess.check_output(["nm", "-n", str(elf)], text=True)
            entries = {}
            for line in nm_out.splitlines():
                parts = line.split()
                if len(parts) >= 3:
                    entries[parts[2]] = int(parts[0], 16)
            if "ntdll_hook_entry" not in entries:
                raise RagePatchError(t("ragepatch.err.build", name="ntdll payload", err="symbol not found"))
            subprocess.run(
                ["objcopy", "-O", "binary", "--only-section=.payload", str(elf), str(out)],
                check=True, capture_output=True,
            )
            data = out.read_bytes()
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = exc.stderr.decode(errors="replace") if isinstance(exc, subprocess.CalledProcessError) else str(exc)
        raise RagePatchError(t("ragepatch.err.build", name="ntdll payload", err=detail))
    if not data:
        raise RagePatchError(t("ragepatch.err.build", name="ntdll payload", err="empty"))
    if NTDLL_PAYLOAD_VADDR + len(data) >= 0x83000:
        raise RagePatchError(t("ragepatch.err.build", name="ntdll payload", err="too large"))
    return data


def _find_exec_load(data: bytes):
    e_phoff = struct.unpack_from("<Q", data, 0x20)[0]
    e_phentsize = struct.unpack_from("<H", data, 0x36)[0]
    e_phnum = struct.unpack_from("<H", data, 0x38)[0]
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, p_flags = struct.unpack_from("<II", data, off)
        if p_type == 1 and (p_flags & 1):
            p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_align = (
                struct.unpack_from("<QQQQQQ", data, off + 8)
            )
            return off, p_offset, p_vaddr, p_filesz, p_memsz
    raise RagePatchError(t("ragepatch.err.ntdll_elf"))


def apply_ntdll_payload(root: Path, log: Log) -> None:
    so = _ntdll(root)
    if not so.is_file():
        raise RagePatchError(t("ragepatch.err.ntdll_missing", path=so))
    if is_ntdll_payload_patched(root):
        log(t("ragepatch.log.ntdll_already"))
        return
    raw = _read(so)
    if len(raw) < NTDLL_PAYLOAD_VADDR + 0x100:
        raise RagePatchError(t("ragepatch.err.ntdll_unsupported"))
    if raw[SEGV_HANDLER:SEGV_HANDLER + 8] != NTDLL_OLD_PROLOGUE:
        raise RagePatchError(t("ragepatch.err.ntdll_unsupported"))
    if raw[NTCREATE_FILE:NTCREATE_FILE + 7] != OLD_NTCREATE:
        raise RagePatchError(t("ragepatch.err.ntdll_unsupported"))
    if any(raw[NTDLL_PAYLOAD_VADDR:0x83000]):
        raise RagePatchError(t("ragepatch.err.ntdll_padding"))
    payload = _build_ntdll_payload()
    ph_off, p_offset, p_vaddr, p_filesz, p_memsz = _find_exec_load(raw)
    if p_offset != p_vaddr:
        raise RagePatchError(t("ragepatch.err.ntdll_elf"))
    pay_off = NTDLL_PAYLOAD_VADDR
    new_end = NTDLL_PAYLOAD_VADDR + len(payload)
    if new_end >= 0x83000:
        raise RagePatchError(t("ragepatch.err.ntdll_unsupported"))
    out = bytearray(raw)
    out[pay_off:pay_off + len(payload)] = payload
    new_filesz = new_end - p_offset
    new_memsz = new_end - p_vaddr
    if new_filesz < p_filesz or new_memsz < p_memsz:
        raise RagePatchError(t("ragepatch.err.ntdll_elf"))
    struct.pack_into("<Q", out, ph_off + 0x20, new_filesz)
    struct.pack_into("<Q", out, ph_off + 0x28, new_memsz)
    disp = NTDLL_PAYLOAD_VADDR - (SEGV_HANDLER + 5)
    out[SEGV_HANDLER:SEGV_HANDLER + 5] = b"\xe9" + struct.pack("<i", disp)
    out[SEGV_HANDLER + 5:SEGV_HANDLER + 8] = b"\x90\x90\x90"
    _replace(so, bytes(out))
    if not is_ntdll_payload_patched(root):
        raise RagePatchError(t("ragepatch.err.verify"))
    log(t("ragepatch.log.ntdll_patched"))


def apply_all(root: Path, log: Log, require_rage: bool) -> None:
    # Kernelbase firewallapi gate fix.
    try:
        apply_kernelbase(root, log)
    except RagePatchError as exc:
        if require_rage:
            raise
        log(t("ragepatch.log.skipped", err=exc))
    # ntdll TABLE1 payload fix.
    try:
        apply_ntdll_payload(root, log)
    except RagePatchError as exc:
        if require_rage:
            raise
        log(t("ragepatch.log.skipped", err=exc))
