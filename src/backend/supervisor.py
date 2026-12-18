from __future__ import annotations

import argparse
import base64
import json
import os
import signal
import subprocess
import sys
import time
import traceback
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Callable, TextIO

from backend import majestic, paths, prefix, ragemp
import i18n as i18n_mod
from i18n import t

Log = Callable[[str], None]

RGL_LOG = (
    paths.PFX / "drive_c/users/steamuser/Documents/Rockstar Games/Launcher/launcher.log"
)
MAX_ATTEMPTS = 3
RETRY_DELAY = 2.5
POLL_INTERVAL = 0.25
HANG_AFTER_UPDATE = 8.0
LAUNCHER_TIMEOUT = 45.0
TOTAL_TIMEOUT = 70.0
SUCCESS_HOLD = 1.5
CLOSED_GRACE = 2.0

FAIL_MARKERS = (
    "Steam is not initialized",
    "LAUNCHER_ERR_STEAM_FAILED",
)
SUCCESS_MARKERS = (
    "System tray: enabled",
    "Passed check:",
)


def encode_config(cfg) -> str:
    raw = json.dumps(asdict(cfg), ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_config(value: str):
    raw = base64.urlsafe_b64decode(value.encode("ascii"))
    data = json.loads(raw.decode("utf-8"))
    return majestic.Config(**data)


def command(game: str, cfg, log_path: Path, lang: str) -> list[str]:
    if getattr(sys, "frozen", False):
        base = [sys.executable]
    else:
        app = Path(__file__).resolve().parents[1] / "app" / "app.py"
        base = [sys.executable, str(app)]
    return [
        *base,
        "--supervise", game,
        "--config-b64", encode_config(cfg),
        "--log-file", str(log_path),
        "--lang", lang,
    ]


def spawn(game: str, cfg, log_path: Path, lang: str) -> None:
    cmd = command(game, cfg, log_path, lang)
    out = log_path.open("ab", buffering=0)
    try:
        subprocess.Popen(
            cmd, env=majestic._frozen_child_env(), stdin=subprocess.DEVNULL,
            stdout=out, stderr=subprocess.STDOUT,
            start_new_session=True, close_fds=True,
        )
    except FileNotFoundError:
        raise majestic.SetupError(t("err.cmd_not_found", cmd=cmd[0]))
    finally:
        out.close()


class RglLogWatcher:
    """Reads only new bytes of launcher.log, resetting when RGL rotates it."""

    def __init__(self, path: Path):
        self.path = path
        self.text = ""
        self.offset = 0
        self.inode: int | None = None
        self._set_baseline()

    def _set_baseline(self) -> None:
        try:
            st = self.path.stat()
        except OSError:
            self.inode = None
            self.offset = 0
            return
        self.inode = st.st_ino
        self.offset = st.st_size

    def poll(self) -> bool:
        try:
            st = self.path.stat()
        except OSError:
            return False
        if self.inode is None or st.st_ino != self.inode or st.st_size < self.offset:
            self.inode = st.st_ino
            self.offset = 0
            self.text = ""
        if st.st_size <= self.offset:
            return False
        try:
            with self.path.open("rb") as f:
                f.seek(self.offset)
                chunk = f.read()
        except OSError:
            return False
        if not chunk:
            return False
        self.offset += len(chunk)
        self.text += chunk.decode("utf-8", errors="replace")
        return True


def _terminate_child(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
    try:
        proc.wait(timeout=3)
    except (subprocess.TimeoutExpired, OSError):
        pass


def _monitor(watcher: RglLogWatcher, proc: subprocess.Popen, log: Log) -> str:
    started = time.monotonic()
    last_change = started
    rgl_started_at: float | None = None
    success_since: float | None = None
    launcher_seen = False
    gone_since: float | None = None
    logged_wait = False
    logged_launcher = False

    while True:
        now = time.monotonic()
        if watcher.poll():
            if rgl_started_at is None:
                rgl_started_at = now
            last_change = now
        text = watcher.text

        if any(marker in text for marker in FAIL_MARKERS):
            return "steam_failed"
        if all(marker in text for marker in SUCCESS_MARKERS):
            if success_since is None:
                success_since = now
            elif now - success_since >= SUCCESS_HOLD:
                return "success"
        else:
            success_since = None

        alive = ragemp.launcher_running()
        if alive:
            gone_since = None
            if not launcher_seen:
                launcher_seen = True
                if not logged_launcher:
                    log(t("supervisor.launcher_started"))
                    logged_launcher = True
        elif launcher_seen:
            if gone_since is None:
                gone_since = now
            elif now - gone_since >= CLOSED_GRACE and success_since is None:
                return "closed"

        if rgl_started_at is None:
            if not launcher_seen:
                if now - started >= LAUNCHER_TIMEOUT:
                    return "no_launcher"
                if not logged_wait and now - started >= 5.0:
                    log(t("supervisor.waiting_launcher"))
                    logged_wait = True
            time.sleep(POLL_INTERVAL)
            continue

        if "Up-to-date." in text and success_since is None:
            if now - last_change >= HANG_AFTER_UPDATE:
                return "hang_after_update"
        if now - rgl_started_at >= TOTAL_TIMEOUT:
            return "timeout"
        time.sleep(POLL_INTERVAL)


def run_rage(cfg, log: Log, out: TextIO) -> int:
    majestic.use_config(cfg)
    ragemp.prepare_launch(cfg, log)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        log(t("supervisor.attempt", attempt=attempt, total=MAX_ATTEMPTS))
        prefix.reset_prefix(cfg, log)
        watcher = RglLogWatcher(RGL_LOG)
        proc = ragemp.spawn_process(cfg, log, out)
        try:
            result = _monitor(watcher, proc, log)
        except Exception:
            _terminate_child(proc)
            prefix.reset_prefix(cfg, log)
            raise
        if result == "success":
            log(t("supervisor.success"))
            return 0
        if result == "closed":
            log(t("supervisor.closed"))
            return 0
        if result == "steam_failed":
            log(t("supervisor.steam_failed"))
        elif result == "hang_after_update":
            log(t("supervisor.hang_after_update"))
        elif result == "no_launcher":
            log(t("supervisor.no_launcher", seconds=int(LAUNCHER_TIMEOUT)))
        else:
            log(t("supervisor.timeout", seconds=int(TOTAL_TIMEOUT)))
        _terminate_child(proc)
        prefix.reset_prefix(cfg, log)
        if attempt < MAX_ATTEMPTS:
            log(t("supervisor.retry", seconds=RETRY_DELAY))
            time.sleep(RETRY_DELAY)
    log(t("supervisor.failed_all", attempts=MAX_ATTEMPTS))
    return 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--supervise", action="store_true", required=True)
    ap.add_argument("game", choices=("rage-mp", "majestic"))
    ap.add_argument("--config-b64", required=True)
    ap.add_argument("--log-file", required=True)
    ap.add_argument("--lang", default="en")
    args = ap.parse_args(argv)

    i18n_mod.set_language(args.lang)
    log_path = Path(args.log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    fh = log_path.open("a", encoding="utf-8", buffering=1)

    def log(message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        fh.write(f"[{stamp}] {message}\n")
        fh.flush()

    try:
        cfg = decode_config(args.config_b64)
        if args.game == "rage-mp":
            code = run_rage(cfg, log, fh)
        else:
            prefix.reset_prefix(cfg, log)
            code = majestic.launch(cfg, log, detach_out=fh)
            code = 0 if code is None else code
        return code
    except Exception as exc:
        log(t("supervisor.error", err=exc))
        fh.write(traceback.format_exc())
        fh.flush()
        return 1
    finally:
        try:
            fh.close()
        except OSError:
            pass
