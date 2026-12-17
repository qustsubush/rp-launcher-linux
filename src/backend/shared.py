from __future__ import annotations

import shutil
from typing import Callable

from backend import packages, patch_proton, paths
from i18n import t

Log = Callable[[str], None]

PFX = paths.PFX
STATE = paths.STATE
LOGS_DIR = paths.LOGS_DIR
COMPAT = paths.COMPAT
STEAM = paths.STEAM

SHIM_SO = STATE / "nolcall.so"
SHIM_C = STATE / "nolcall.c"
STEAM_BAT = PFX / "drive_c/rp-launcher/steam-run.bat"
STEAM_HANDLER_CMD = r'C:\windows\system32\cmd.exe /c C:\rp-launcher\steam-run.bat "%1"'
STEAM_BAT_TEXT = "\r\n".join([
    "@echo off",
    'echo [%DATE% %TIME%] %~1 >> "C:\\rp-launcher\\steam-handler.log"',
    'set "GAMEARGS="',
    'for /f "tokens=4 delims=/" %%a in ("%~1") do set "GAMEARGS=%%a"',
    'cd /d "S:\\steamapps\\common\\Grand Theft Auto V"',
    'start "" PlayGTAV.exe %GAMEARGS%',
]) + "\r\n"

NOLCALL_C = r"""
#include <stdlib.h>
#include <string.h>
__attribute__((constructor))
static void nolcall_init(void) {
    const char *v = getenv("LC_ALL");
    if (v && strcmp(v, "C") == 0)
        unsetenv("LC_ALL");
}
"""


def _mj():
    from backend import majestic
    return majestic


def proton_ready(cfg, require_rage: bool = False) -> bool:
    m = _mj()
    root = m._target().patched
    ready = (
        patch_proton.is_patched(root)
        and patch_proton.is_battery_patched(root)
        and patch_proton.is_scoped_patched(root)
    )
    if ready and require_rage:
        ready = (
            patch_proton.is_kernelbase_patched(root)
            and patch_proton.is_ntdll_payload_patched(root)
        )
    return ready


def create_patched_proton(cfg, log: Log, require_rage: bool = False) -> None:
    m = _mj()
    try:
        patch_proton.create_patched_copy(m._target(), log, require_rage=require_rage)
    except patch_proton.PatchError as e:
        raise m.SetupError(str(e))


def is_compat_tool_set(cfg) -> bool:
    m = _mj()
    from backend import steam
    try:
        return steam.compat_tool(paths.APP_ID) == m._target().name
    except (OSError, steam.SteamConfigError):
        return False


def set_compat_tool(cfg, log: Log) -> None:
    m = _mj()
    from backend import steam
    if steam.steam_running():
        raise m.SetupError(t("err.steam_running"))
    name = m._target().name
    try:
        steam.set_compat_tool(paths.APP_ID, name)
    except (OSError, steam.SteamConfigError) as e:
        raise m.SetupError(t("err.steam_config", err=e))
    log(t("gui.compat_set", name=name))


def is_steam_handler_patched() -> bool:
    try:
        reg = (PFX / "system.reg").read_text(errors="ignore")
    except OSError:
        return False
    return STEAM_BAT.is_file() and "rp-launcher" in reg and "steam-run.bat" in reg


def patch_steam_handler(cfg, log: Log):
    m = _mj()
    m.use_config(cfg)
    try:
        m.kill_launcher()
    except Exception:
        pass
    STEAM_BAT.parent.mkdir(parents=True, exist_ok=True)
    STEAM_BAT.write_bytes(STEAM_BAT_TEXT.encode())
    base = r"HKLM\Software\Classes\steam"
    m.proton_run(["reg", "add", base, "/ve", "/t", "REG_SZ",
                  "/d", "URL:steam protocol", "/f"], cfg, log)
    m.proton_run(["reg", "add", base, "/v", "URL Protocol", "/t", "REG_SZ",
                  "/d", "", "/f"], cfg, log)
    m.proton_run(["reg", "add", base + r"\shell\open\command", "/ve", "/t", "REG_SZ",
                  "/d", STEAM_HANDLER_CMD, "/f"], cfg, log)
    m._flush_registry()
    if not m._wait(is_steam_handler_patched):
        raise m.SetupError(t("err.steam_handler"))


def is_dll_overrides_set() -> bool:
    try:
        reg = (PFX / "user.reg").read_text(errors="ignore")
    except OSError:
        return False
    return (
        "AppDefaults\\\\Launcher.exe\\\\DllOverrides" in reg
        and '"d3d12"="n"' in reg
        and '"d3d12core"="n"' in reg
        and '"d3d12"="d"' in reg
        and '"d3d12core"="d"' in reg
    )


def ensure_dll_overrides(cfg, log: Log) -> None:
    m = _mj()
    m.use_config(cfg)
    key_std = r"HKCU\Software\Wine\DllOverrides"
    key_rgl = r"HKCU\Software\Wine\AppDefaults\Launcher.exe\DllOverrides"
    for args in (
        [key_std, "/v", "d3d12", "/t", "REG_SZ", "/d", "n", "/f"],
        [key_std, "/v", "d3d12core", "/t", "REG_SZ", "/d", "n", "/f"],
        [key_rgl, "/v", "d3d12", "/t", "REG_SZ", "/d", "d", "/f"],
        [key_rgl, "/v", "d3d12core", "/t", "REG_SZ", "/d", "d", "/f"],
    ):
        m.proton_run(["reg", "add", *args], cfg, log)
    m._flush_registry()
    if not m._wait(is_dll_overrides_set):
        raise m.SetupError(t("err.dll_overrides"))


def is_shim_built() -> bool:
    return SHIM_SO.is_file()


def build_shim(cfg, log: Log) -> None:
    m = _mj()
    STATE.mkdir(parents=True, exist_ok=True)
    SHIM_C.write_text(NOLCALL_C)
    m._run(["gcc", "-shared", "-fPIC", "-O2", "-o", SHIM_SO, SHIM_C], log)


def missing_packages(include_gamemode: bool = False) -> list[str]:
    miss = []
    if not shutil.which("protontricks"):
        miss.append("protontricks")
    if not is_shim_built() and not shutil.which("gcc"):
        miss.append("gcc")
    if include_gamemode:
        from backend import gamemode
        if not gamemode.package_installed():
            miss.append("gamemode")
    return miss


def steps(cfg, require_rage: bool = False) -> list:
    m = _mj()
    return [
        m.Step(t("step.proton"), lambda: proton_ready(cfg, require_rage),
               lambda c, l: create_patched_proton(c, l, require_rage)),
        m.Step(t("step.compat"), lambda: is_compat_tool_set(cfg), set_compat_tool),
        m.Step(t("step.handler"), is_steam_handler_patched, patch_steam_handler),
        m.Step(t("step.dll_overrides"), is_dll_overrides_set, ensure_dll_overrides),
        m.Step(t("step.ru_fix"), is_shim_built, build_shim),
    ]
