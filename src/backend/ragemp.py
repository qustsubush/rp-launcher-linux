from __future__ import annotations

import shlex
import subprocess
import threading
from pathlib import Path
from typing import Callable

from backend import majestic, paths, prefix, shared
from i18n import t

Log = Callable[[str], None]

APP_ID = paths.APP_ID
STEAM = paths.STEAM
GTA_DIR = paths.GTA_DIR
PFX = paths.PFX
COMPAT = paths.COMPAT
STATE = paths.STATE
CACHE = paths.CACHE
LOGS_DIR = paths.LOGS_DIR

RAGE_DIR = PFX / "drive_c/RAGEMP"
ENTRY = RAGE_DIR / "updater.exe"
LAUNCHER_PROCESS = "ragemp_v.exe"
SETUP_URL = "https://cdn-msk1.rgsvc.io/public/files/RAGEMultiplayer_Setup.exe"
SETUP_NAME = "RAGEMultiplayer_Setup.exe"
GTA_WIN_PATH = r"S:\steamapps\common\Grand Theft Auto V"
RAGE_WIN_PATH = r"C:\RAGEMP"
LAUNCH_GRACE = 4
NVIDIA_ICD = Path("/usr/share/vulkan/icd.d/nvidia_icd.json")


class RageError(majestic.SetupError):
    pass


def is_rage_installed() -> bool:
    return ENTRY.is_file()


def launcher_running() -> bool:
    return prefix.process_running(LAUNCHER_PROCESS)


def is_paths_configured() -> bool:
    try:
        system = (PFX / "system.reg").read_text(errors="ignore")
        user = (PFX / "user.reg").read_text(errors="ignore")
    except OSError:
        return False
    return (
        "InstallFolder" in system
        and "Grand Theft Auto V" in system
        and "game_v_path" in user
        and "rage_path" in user
    )


def _installer(cfg, log: Log) -> Path:
    if cfg.installer_path:
        installer = Path(cfg.installer_path).expanduser()
        if not installer.is_file():
            raise RageError(t("err.installer_missing", path=installer))
        log(t("log.installer_local", path=installer))
        return installer
    installer = CACHE / SETUP_NAME
    majestic._download(SETUP_URL, installer, log)
    return installer


def install_rage(cfg, log: Log) -> None:
    installer = _installer(cfg, log)
    majestic.use_config(cfg)
    majestic.proton_run([str(installer), "/S"], cfg, log)
    log(t("log.wait_install"))
    majestic._wait(is_rage_installed, 10, 1.0)
    if not is_rage_installed():
        raise RageError(t("err.rage_after_install"))


def configure_prefix(cfg, log: Log) -> None:
    majestic.use_config(cfg)
    base = r"HKLM\Software\Wow6432Node\Rockstar Games\Grand Theft Auto V"
    majestic.proton_run([
        "reg", "add", base, "/v", "InstallFolder", "/t", "REG_SZ",
        "/d", GTA_WIN_PATH, "/f",
    ], cfg, log)
    majestic.proton_run([
        "reg", "add", r"HKCU\Software\RAGE-MP", "/v", "game_v_path",
        "/t", "REG_SZ", "/d", GTA_WIN_PATH, "/f",
    ], cfg, log)
    majestic.proton_run([
        "reg", "add", r"HKCU\Software\RAGE-MP", "/v", "rage_path",
        "/t", "REG_SZ", "/d", RAGE_WIN_PATH, "/f",
    ], cfg, log)
    majestic._flush_registry()
    if not majestic._wait(is_paths_configured):
        raise RageError(t("err.rage_paths"))


def missing_packages(cfg, include_optional: bool = True) -> list[str]:
    return shared.missing_packages(include_gamemode=False)


def steps(cfg) -> list:
    majestic.use_config(cfg)
    items = shared.steps(cfg, require_rage=True)
    items.extend([
        majestic.Step(t("step.rage"), is_rage_installed, install_rage),
        majestic.Step(t("step.rage_paths"), is_paths_configured, configure_prefix),
    ])
    return items


def is_installed(cfg) -> bool:
    return not missing_packages(cfg, include_optional=False) and all(
        st.done() for st in steps(cfg) if not st.optional
    )


def _rage_env(cfg) -> dict:
    env = majestic._env(cfg, preload=True)
    env.setdefault("STEAM_COMPAT_INSTALL_PATH", str(GTA_DIR))
    env.setdefault("STEAM_COMPAT_LIBRARY_PATHS", str(STEAM / "steamapps"))
    env.setdefault("RAGEMP_SCOPED_D3D12", "1")
    if NVIDIA_ICD.is_file():
        env.setdefault("VK_DRIVER_FILES", str(NVIDIA_ICD))
        env.setdefault("VK_ICD_FILENAMES", str(NVIDIA_ICD))
    env.setdefault("DISABLE_VK_LAYER_VALVE_steam_overlay_1", "1")
    env.setdefault("DISABLE_VK_LAYER_VALVE_steam_fossilize_1", "1")
    env.setdefault("NODEVICE_SELECT", "1")
    return env


def _command(cfg) -> list:
    majestic.use_config(cfg)
    try:
        proton = majestic.proton_bin()
    except majestic.SetupError:
        raise
    return [str(proton), "run", str(ENTRY)]


def prepare_launch(cfg, log: Log) -> None:
    majestic.use_config(cfg)
    if not is_rage_installed():
        raise RageError(t("err.rage_missing"))
    majestic._cancel.clear()
    STATE.mkdir(parents=True, exist_ok=True)
    majestic._log_debug_setup(cfg, log)
    majestic._link_steam_drive(log)


def spawn_process(cfg, log: Log, out) -> subprocess.Popen:
    cmd = _command(cfg)
    env = _rage_env(cfg)
    log("$ " + " ".join(shlex.quote(str(c)) for c in cmd))
    try:
        return subprocess.Popen(
            majestic._filter_preload_cmd(cmd), env=env, cwd=RAGE_DIR,
            stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except FileNotFoundError:
        raise RageError(t("err.cmd_not_found", cmd=cmd[0]))


def launch(cfg, log: Log, detach_out=None) -> int | None:
    prepare_launch(cfg, log)
    cmd = _command(cfg)
    env = _rage_env(cfg)
    if detach_out is None:
        log("$ " + " ".join(shlex.quote(str(c)) for c in cmd))
        stop_evt = threading.Event()
        threading.Thread(
            target=majestic._watch_shim, args=(log, stop_evt), daemon=True
        ).start()
        try:
            return majestic._run(cmd, log, env=env, cwd=RAGE_DIR, check=False)
        finally:
            stop_evt.set()
    proc = spawn_process(cfg, log, detach_out)
    try:
        return proc.wait(timeout=LAUNCH_GRACE)
    except subprocess.TimeoutExpired:
        return None
