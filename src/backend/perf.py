from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend import paths, procs
from i18n import t

STATE = paths.STATE
CLIENT_CONFIG = paths.RO_CONFIG
BACKUP = STATE / "perf-backup.json"
CEF_KEY = "cefUseHardwareAcceleration"

SWAPPINESS_TARGET = 60
SWAPPINESS_COMMAND = (
    "sudo sysctl -w vm.swappiness=60\n"
    "printf 'vm.swappiness=60\\n' | sudo tee /etc/sysctl.d/99-majestic.conf"
)

CLIENT_KEYS: dict[str, Any] = {
    "cefDeferredFrameRelease": False,
    "cefUseHardwareAcceleration": True,
    "cefAlwaysFullCopy": False,
    "heapSize": 512,
    "textureBudgetPatch": False,
    "expandedConsole": False,
    "enableDiscordOverlay": False,
    "enableGuildedOverlay": False,
    "enableNvidiaShadowPlayOverlay": False,
    "enableOverwolfOverlay": False,
    "discordRichPresence": False,
    "audioFrameLimit": False,
    "voiceNoiseSuppression": False,
    "voiceInputNormalization": False,
    "voiceAutoInputVolume": False,
    "debug": False,
}


class PerfError(Exception):
    pass


@dataclass(frozen=True)
class ApplyResult:
    changed: int


@dataclass(frozen=True)
class RevertResult:
    restored: int


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise PerfError(t("perf.err.client_missing", path=path))
    except (OSError, ValueError) as exc:
        raise PerfError(t("perf.err.read", path=path, err=exc))
    if not isinstance(data, dict):
        raise PerfError(t("perf.err.read", path=path, err="not a JSON object"))
    return data


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        try:
            dir_fd = os.open(path.parent, os.O_DIRECTORY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise PerfError(t("perf.err.write", path=path, err=exc))


def _read_backup() -> dict | None:
    if not BACKUP.is_file():
        return None
    try:
        data = json.loads(BACKUP.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PerfError(t("perf.err.backup", path=BACKUP, err=exc))
    if not isinstance(data, dict):
        raise PerfError(t("perf.err.backup", path=BACKUP, err="not a JSON object"))
    return data


def _ensure_backup_keys(backup: dict, data: dict) -> bool:
    """Migrate an older backup so newly added profile keys can be reverted."""
    changed = False
    keys = backup.get("keys")
    if not isinstance(keys, dict):
        keys = {}
        backup["keys"] = keys
        changed = True
    for key in CLIENT_KEYS:
        if key not in keys:
            keys[key] = {"present": key in data, "value": data.get(key)}
            changed = True
    if "vm_swappiness" not in backup:
        backup["vm_swappiness"] = vm_swappiness()
        changed = True
    if backup.get("version") != 2:
        backup["version"] = 2
        changed = True
    return changed


def launcher_running() -> bool:
    return procs.running("majestic launcher.exe")


def game_running() -> bool:
    return procs.running("gta5.exe") or procs.running("playgtav.exe")


def _ensure_can_write() -> None:
    if launcher_running() or game_running():
        raise PerfError(t("perf.err.running"))


def vm_swappiness() -> int | None:
    proc = Path("/proc/sys/vm/swappiness")
    try:
        return int(proc.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        pass
    try:
        out = subprocess.run(
            ["sysctl", "-n", "vm.swappiness"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        return int(out.stdout.strip())
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def _set_vm_swappiness(value: int) -> bool:
    proc = Path("/proc/sys/vm/swappiness")
    try:
        proc.write_text(f"{value}\n", encoding="ascii")
        return vm_swappiness() == value
    except OSError:
        pass
    for cmd in (
        ["sysctl", "-w", f"vm.swappiness={value}"],
        ["sudo", "-n", "sysctl", "-w", f"vm.swappiness={value}"],
    ):
        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=5, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0:
            return True
    return False


def swappiness_error() -> str | None:
    value = vm_swappiness()
    if value == SWAPPINESS_TARGET:
        return None
    return t(
        "perf.err.swappiness",
        value="?" if value is None else value,
        command=SWAPPINESS_COMMAND,
    )


def client_matches() -> bool:
    try:
        data = _read_json(CLIENT_CONFIG)
    except PerfError:
        return False
    return all(data.get(key) == value for key, value in CLIENT_KEYS.items())


def profile_ready() -> bool:
    return (
        BACKUP.is_file()
        and vm_swappiness() == SWAPPINESS_TARGET
        and client_matches()
    )


def apply(settings=None) -> ApplyResult:
    error = swappiness_error()
    if error:
        raise PerfError(error)
    _ensure_can_write()
    if not CLIENT_CONFIG.is_file():
        raise PerfError(t("perf.err.client_missing", path=CLIENT_CONFIG))

    data = _read_json(CLIENT_CONFIG)
    backup = _read_backup()
    if backup is None:
        backup = {
            "version": 2,
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "client_path": str(CLIENT_CONFIG),
            "vm_swappiness": vm_swappiness(),
            "majestic": data,
            "keys": {
                key: {"present": key in data, "value": data.get(key)}
                for key in CLIENT_KEYS
            },
        }
        _write_json(BACKUP, backup)
    elif _ensure_backup_keys(backup, data):
        _write_json(BACKUP, backup)

    changed = 0
    for key, value in CLIENT_KEYS.items():
        if data.get(key) != value or key not in data:
            data[key] = value
            changed += 1
    _write_json(CLIENT_CONFIG, data)

    if settings is not None:
        settings.setValue("perf/recommended", True)
        settings.sync()
    return ApplyResult(changed)


def install_profile(_cfg, log) -> None:
    result = apply(None)
    log(t("perf.log.install", count=result.changed))


def revert(settings) -> RevertResult:
    backup = _read_backup()
    if backup is None:
        settings.setValue("perf/recommended", False)
        settings.sync()
        return RevertResult(0)

    _ensure_can_write()
    swappiness = backup.get("vm_swappiness")
    if isinstance(swappiness, int) and not isinstance(swappiness, bool) \
            and vm_swappiness() != swappiness:
        if not _set_vm_swappiness(swappiness):
            raise PerfError(t(
                "perf.err.swappiness_restore",
                value=swappiness,
                command=f"sudo sysctl -w vm.swappiness={swappiness}",
            ))
    data = _read_json(CLIENT_CONFIG)
    restored = 0
    keys = backup.get("keys")
    if not isinstance(keys, dict):
        raise PerfError(t("perf.err.backup", path=BACKUP, err="missing keys"))
    for key, info in keys.items():
        if not isinstance(info, dict):
            continue
        if info.get("present"):
            data[key] = info.get("value")
        else:
            data.pop(key, None)
        restored += 1
    _write_json(CLIENT_CONFIG, data)

    try:
        BACKUP.unlink()
    except OSError as exc:
        raise PerfError(t("perf.err.backup", path=BACKUP, err=exc))
    settings.setValue("perf/recommended", False)
    settings.sync()
    return RevertResult(restored)


def cef_disabled() -> bool:
    try:
        data = _read_json(CLIENT_CONFIG)
    except PerfError:
        return False
    return data.get(CEF_KEY) is False


def set_cef_disabled(disabled: bool) -> None:
    _ensure_can_write()
    if not CLIENT_CONFIG.is_file():
        raise PerfError(t("perf.err.client_missing", path=CLIENT_CONFIG))
    data = _read_json(CLIENT_CONFIG)
    value = not disabled
    if CEF_KEY in data and data.get(CEF_KEY) == value:
        return
    data[CEF_KEY] = value
    _write_json(CLIENT_CONFIG, data)
