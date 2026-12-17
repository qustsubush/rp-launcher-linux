from __future__ import annotations

import ast
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

try:
    from backend import paths
    from i18n import t
except ImportError:
    import sys

    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    sys.path.insert(0, str(root / "app"))
    from backend import paths
    from i18n import t

from backend import rage_proton_patches

Log = Callable[[str], None]

STEAM = paths.STEAM
COMMON = STEAM / "steamapps/common"
CUSTOM = STEAM / "compatibilitytools.d"
SUFFIX = "-GTA-RP"
DISPLAY_SUFFIX = " (GTA RP)"

STOCK_PROTON = COMMON / "Proton - Experimental"
PATCHED_NAME = "Proton-Experimental-GTA-RP"
PATCHED_PROTON = CUSTOM / PATCHED_NAME
DEFAULT_DISPLAY = "Proton - Experimental (GTA RP)"

OLD = bytes.fromhex("4c871424" "4153" "48812424ffbfffff" "9d" "48cf")
NEW = bytes.fromhex("4c89d1" "4c871424" "4153" "80642401bf" "9d" "48cf")
assert len(OLD) == len(NEW) == 17

BATTERY_OLD = b"\x48\xb8Battery\n\x48\x39"
BATTERY_NEW = b"\x48\xb8BatterX\n\x48\x39"
assert len(BATTERY_OLD) == len(BATTERY_NEW)

# Scoped D3D12 patch from ragemp-linux-dev (applied to the Proton python script).
SCOPED_MARKER = "RAGEMP_SCOPED_D3D12"
SCOPED_ANCHOR = '        s = ""\n        for dll in self.dlloverrides:\n'
SCOPED_BLOCK = (
    "        # RP Launcher (GTA RP): scoped d3d12 disable.\n"
    "        # Drop d3d12/d3d12core from the env override string so Wine\n"
    "        # falls back to the registry (env > AppDefaults > standard):\n"
    "        # standard keeps n (vkd3d-proton) for GTA5/Social Club, while\n"
    "        # AppDefaults\\Launcher.exe sets d for the RGL launcher only.\n"
    "        if self.env.get(\"RAGEMP_SCOPED_D3D12\") == \"1\":\n"
    "            self.dlloverrides.pop(\"d3d12\", None)\n"
    "            self.dlloverrides.pop(\"d3d12core\", None)\n"
    "\n"
)


class PatchError(Exception):
    pass


@dataclass(frozen=True)
class Target:
    source: Path
    patched: Path
    name: str
    display: str


@dataclass(frozen=True)
class Source:
    id: str
    label: str


def make_vdf(name: str, display: str) -> str:
    return f'''"compatibilitytools"
{{
  "compat_tools"
  {{
    "{name}"
    {{
      "install_path" "."
      "display_name" "{display}"
      "from_oslist"  "windows"
      "to_oslist"    "linux"
    }}
  }}
}}
'''


def default_target() -> Target:
    return Target(STOCK_PROTON, PATCHED_PROTON, PATCHED_NAME, DEFAULT_DISPLAY)


def target_for(source_id: str = "") -> Target:
    kind, _, dirname = source_id.partition(":")
    if kind == "path" and dirname.startswith("/"):
        folder = Path(dirname.rstrip("/") or "/")
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", folder.name).strip("-") or "Proton"
        name = f"{slug}{SUFFIX}"
        return Target(folder, CUSTOM / name, name, folder.name + DISPLAY_SUFFIX)
    if kind not in ("common", "custom") or dirname in ("", ".", "..") or "/" in dirname:
        return default_target()
    root = COMMON if kind == "common" else CUSTOM
    if dirname == STOCK_PROTON.name:
        return default_target()
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", dirname).strip("-")
    name = f"{slug}{SUFFIX}"
    return Target(root / dirname, CUSTOM / name, name, dirname + DISPLAY_SUFFIX)


def list_sources() -> list[Source]:
    found: list[Source] = []
    for kind, root in (("common", COMMON), ("custom", CUSTOM)):
        if not root.is_dir():
            continue
        for d in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if not d.is_dir() or not (d / "proton").is_file():
                continue
            if d == STOCK_PROTON or d.name.endswith(SUFFIX) or d.name.endswith("-MJLX"):
                continue
            found.append(Source(f"{kind}:{d.name}", d.name))
    return found


def find_ntdll(root: Path) -> Path | None:
    return next(iter(sorted(root.glob("files/lib*/wine/x86_64-unix/ntdll.so"))), None)


def is_patched(root: Path = PATCHED_PROTON) -> bool:
    if not root.is_dir():
        return False
    so = find_ntdll(root)
    if so is None:
        return False
    try:
        data = so.read_bytes()
    except OSError:
        return False
    return NEW in data and OLD not in data


def is_battery_patched(root: Path = PATCHED_PROTON) -> bool:
    """True when the ACPI battery fix is applied (or is not applicable to this build)."""
    if not root.is_dir():
        return False
    so = find_ntdll(root)
    if so is None:
        return False
    try:
        data = so.read_bytes()
    except OSError:
        return False
    if BATTERY_NEW in data:
        return True
    return data.count(BATTERY_OLD) != 1


def is_scoped_patched(root: Path = PATCHED_PROTON) -> bool:
    """True when the scoped D3D12 patch is present in the Proton script."""
    script = root / "proton"
    try:
        text = script.read_text(encoding="utf-8")
    except OSError:
        return False
    return SCOPED_MARKER in text


def is_kernelbase_patched(root: Path = PATCHED_PROTON) -> bool:
    return rage_proton_patches.is_kernelbase_patched(root)


def is_ntdll_payload_patched(root: Path = PATCHED_PROTON) -> bool:
    return rage_proton_patches.is_ntdll_payload_patched(root)


def check_source(src: Path = STOCK_PROTON) -> None:
    if not src.is_dir():
        raise PatchError(t("err.proton_missing", name=src.name))
    so = find_ntdll(src)
    if so is None:
        raise PatchError(t("pp.err.no_ntdll_src"))
    count = so.read_bytes().count(OLD)
    if count != 1:
        raise PatchError(t("pp.err.pattern", count=count))


def apply_battery_fix(so: Path, log: Log = print) -> bool:
    """Stop Wine from reading the ACPI battery on every GetSystemPowerStatus call.

    Works on the 64-bit ntdll.so of the patched Proton copy. The patch is a single
    byte (the "Battery\\n" comparison constant), so it is applied only when that
    constant is found exactly once. Unknown Proton builds are left untouched.
    """
    data = so.read_bytes()
    if BATTERY_NEW in data:
        log(t("pp.log.battery_already"))
        return True
    count = data.count(BATTERY_OLD)
    if count != 1:
        log(t("pp.log.battery_skip", count=count))
        return False
    mode = so.stat().st_mode
    so.chmod(mode | 0o200)
    try:
        so.write_bytes(data.replace(BATTERY_OLD, BATTERY_NEW, 1))
    finally:
        so.chmod(mode)
    if BATTERY_NEW not in so.read_bytes():
        raise PatchError(t("pp.err.verify"))
    log(t("pp.log.battery_patched"))
    return True


def apply_scoped_d3d12_patch(root: Path, log: Log = print) -> None:
    """Apply the scoped D3D12 patch to the Proton python launcher script."""
    script = root / "proton"
    if not script.is_file():
        raise PatchError(t("err.proton_missing", name=root.name))
    text = script.read_text(encoding="utf-8")
    if SCOPED_MARKER in text:
        log(t("pp.log.scoped_already"))
        return
    count = text.count(SCOPED_ANCHOR)
    if count != 1:
        raise PatchError(t("pp.err.scoped_pattern", count=count))
    new = text.replace(SCOPED_ANCHOR, SCOPED_BLOCK + SCOPED_ANCHOR, 1)
    try:
        ast.parse(new)
    except SyntaxError as exc:
        raise PatchError(t("pp.err.scoped_syntax", err=exc))
    mode = script.stat().st_mode
    tmp = script.with_name(script.name + ".tmp")
    try:
        tmp.write_text(new, encoding="utf-8", newline="")
        os.chmod(tmp, mode)
        os.replace(tmp, script)
    finally:
        tmp.unlink(missing_ok=True)
    if not is_scoped_patched(root):
        raise PatchError(t("pp.err.verify"))
    log(t("pp.log.scoped_patched"))


def create_patched_copy(target: Target | None = None, log: Log = print,
                        require_rage: bool = False) -> None:
    target = target or default_target()
    src, dst = target.source, target.patched
    if not dst.exists():
        check_source(src)
        log(t("pp.log.copy", name=src.name, dst=dst))
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copytree(src, dst, symlinks=True)
        except Exception as e:
            shutil.rmtree(dst, ignore_errors=True)
            raise PatchError(t("pp.err.copy", err=e))

    so = find_ntdll(dst)
    if so is None:
        raise PatchError(t("pp.err.no_ntdll_dst"))
    data = so.read_bytes()
    if NEW in data and OLD not in data:
        log(t("pp.log.already"))
    else:
        count = data.count(OLD)
        if count != 1:
            raise PatchError(t("pp.err.pattern", count=count))
        mode = so.stat().st_mode
        so.chmod(mode | 0o200)
        so.write_bytes(data.replace(OLD, NEW, 1))
        so.chmod(mode)
        if NEW not in so.read_bytes():
            raise PatchError(t("pp.err.verify"))
        log(t("pp.log.patched"))
    apply_battery_fix(so, log)
    apply_scoped_d3d12_patch(dst, log)
    try:
        rage_proton_patches.apply_all(dst, log, require_rage)
    except rage_proton_patches.RagePatchError as e:
        raise PatchError(str(e))
    (dst / "compatibilitytool.vdf").write_text(make_vdf(target.name, target.display))


def main() -> None:
    import argparse
    import sys

    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path, default=STOCK_PROTON)
    ap.add_argument("--dst", type=Path, default=PATCHED_PROTON)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    target = Target(args.src, args.dst, args.dst.name, args.dst.name + DISPLAY_SUFFIX)
    try:
        if args.dry_run:
            check_source(args.src)
            print(t("pp.cli.dry"))
        else:
            create_patched_copy(target)
            print(t("pp.cli.done1"))
            print(t("pp.cli.done2"))
    except PatchError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
