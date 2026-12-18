from __future__ import annotations

import os
import signal
import time
from typing import Callable

from backend import paths, procs
from i18n import t

Log = Callable[[str], None]

PFX = paths.PFX
_PFX_NORM = os.path.normpath(str(PFX))


def _norm_prefix(value: str | None) -> str | None:
    if not value:
        return None
    return os.path.normpath(value)


def _is_prefix_process(pid: int) -> bool:
    env = procs.environ(pid)
    return _norm_prefix(env.get("WINEPREFIX")) == _PFX_NORM


def prefix_processes() -> list[tuple[int, str]]:
    me = os.getpid()
    found: list[tuple[int, str]] = []
    for pid in procs.iter_pids():
        if pid == me or pid <= 1:
            continue
        if not _is_prefix_process(pid):
            continue
        cmd = procs.cmdline(pid) or "?"
        found.append((pid, cmd))
    return found


def process_running(marker: str) -> bool:
    needle = marker.lower()
    me = os.getpid()
    for pid in procs.iter_pids():
        if pid == me or pid <= 1:
            continue
        cmd = procs.cmdline(pid)
        if not cmd or needle not in cmd.lower():
            continue
        if _is_prefix_process(pid):
            return True
    return False


def reset_prefix(cfg, log: Log, timeout: float = 10.0) -> int:
    """Fully terminate the GTA V Wine prefix (wineserver -k + fallback SIGKILL)."""
    from backend import majestic

    majestic.use_config(cfg)
    before = prefix_processes()
    count = len(before)
    for pid, cmd in before:
        log(f"[prefix] kill {pid}: {cmd[:140]}")
    try:
        majestic._wineserver(["-k"], timeout=timeout)
    except Exception as exc:
        log(t("prefix.wineserver_error", err=exc))

    deadline = time.monotonic() + timeout
    remaining: list[tuple[int, str]] = []
    while True:
        remaining = prefix_processes()
        if not remaining or time.monotonic() >= deadline:
            break
        time.sleep(0.25)

    if remaining:
        for pid, cmd in remaining:
            log(f"[prefix] SIGKILL {pid}: {cmd[:140]}")
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(0.5)
        remaining = prefix_processes()
        for pid, _cmd in remaining:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass

    try:
        majestic._wineserver(["-w"], timeout=5.0)
    except Exception:
        pass

    if count:
        log(t("prefix.reset", count=count))
    else:
        log(t("prefix.already_clean"))
    return count
