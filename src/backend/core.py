from __future__ import annotations

import shutil
from pathlib import Path
from typing import Callable

from backend import gamemode, majestic, packages, paths, perf, prefix, ragemp
from i18n import t

GAME_MAJESTIC = "majestic"
GAME_RAGE = "rage-mp"
GAMES = (GAME_MAJESTIC, GAME_RAGE)
GAME_LABELS = {
    GAME_MAJESTIC: "Majestic RP",
    GAME_RAGE: "Rage MP",
}
GAME_LOG_PREFIX = {
    GAME_MAJESTIC: "majestic",
    GAME_RAGE: "rage-mp",
}

Config = majestic.Config
SetupError = majestic.SetupError
STATE = paths.STATE
LOGS_DIR = paths.LOGS_DIR
LEGACY_LOG = paths.LEGACY_LOG


def game_label(game: str) -> str:
    return GAME_LABELS.get(game, GAME_LABELS[GAME_MAJESTIC])


def log_prefix(game: str) -> str:
    return GAME_LOG_PREFIX.get(game, "majestic")


def use_config(cfg: Config) -> None:
    majestic.use_config(cfg)


def steps(game: str, cfg: Config) -> list:
    if game == GAME_RAGE:
        return ragemp.steps(cfg)
    return majestic.steps(cfg)


def missing_packages(game: str, cfg: Config, include_optional: bool = True) -> list[str]:
    if game == GAME_RAGE:
        return ragemp.missing_packages(cfg, include_optional=include_optional)
    return majestic.missing_packages(cfg, include_optional=include_optional)


def requirements(game: str, cfg: Config) -> list:
    if game == GAME_RAGE:
        return []
    return majestic.requirements(cfg)


def required_done(game: str, cfg: Config) -> bool:
    return all(st.done() for st in steps(game, cfg) if not st.optional)


def is_installed(game: str, cfg: Config) -> bool:
    use_config(cfg)
    return not missing_packages(game, cfg, include_optional=False) \
        and required_done(game, cfg)


def wait_for_packages(game: str, cfg: Config, log: Callable[[str], None],
                      on_missing: Callable[[list[str], str, str], None],
                      poll: float = 2.0) -> None:
    shown: list[str] = []
    while True:
        missing = missing_packages(game, cfg)
        if not missing:
            if shown:
                on_missing([], "", "")
                log(t("gui.packages_ok"))
            return
        if missing != shown:
            shown = missing
            command = packages.install_command(missing) or ""
            on_missing(missing, command, packages.detect_package_manager() or "")
            log(t("gui.waiting_packages", pkgs=", ".join(missing)))
            if command:
                log("$ " + command)
        if majestic._cancel.wait(poll):
            on_missing([], "", "")
            raise SetupError(t("err.cancelled"))


def wait_for_requirements(game: str, cfg: Config, log: Callable[[str], None],
                          on_requirements: Callable[[list[str]], None],
                          poll: float = 2.0) -> None:
    shown: list[tuple[str, str]] = []
    while True:
        pending = [req for req in requirements(game, cfg) if not req.done()]
        if not pending:
            if shown:
                on_requirements([])
                log(t("gui.requirements_ok"))
            return
        current = [(req.title, req.command) for req in pending]
        if current != shown:
            shown = current
            on_requirements([req.command for req in pending])
            for req in pending:
                log(t("gui.waiting_requirement", title=req.title, cmd=req.command))
        if majestic._cancel.wait(poll):
            on_requirements([])
            raise SetupError(t("err.cancelled"))


def install(game: str, cfg: Config, log: Callable[[str], None],
            on_step: Callable[[int, str], None] | None = None,
            on_missing: Callable[[list[str], str, str], None] | None = None,
            on_requirements: Callable[[list[str]], None] | None = None) -> None:
    use_config(cfg)
    on_step = on_step or (lambda i, state: None)
    on_missing = on_missing or (lambda pkgs, command, manager: None)
    on_requirements = on_requirements or (lambda commands: None)
    majestic._cancel.clear()
    if not paths.GTA_DIR.is_dir():
        raise SetupError(t("err.gta_missing"))
    if not paths.PFX.is_dir():
        raise SetupError(t("err.no_prefix"))
    wait_for_packages(game, cfg, log, on_missing)
    wait_for_requirements(game, cfg, log, on_requirements)
    for i, st in enumerate(steps(game, cfg)):
        if majestic._cancel.is_set():
            raise SetupError(t("err.cancelled"))
        if st.done():
            on_step(i, "done")
            log(t("gui.step_done", title=st.title))
            continue
        on_step(i, "running")
        log(t("gui.step_run", title=st.title))
        try:
            st.run(cfg, log)
        except (SetupError, gamemode.GamemodeError, perf.PerfError, OSError) as e:
            if not st.optional:
                on_step(i, "error")
                if not isinstance(e, SetupError):
                    raise SetupError(str(e))
                raise
            on_step(i, "warn")
            log(t("gui.step_warn", title=st.title, err=e))
            continue
        on_step(i, "done")
    log(t("gui.install_done"))


def start_supervisor(game: str, cfg: Config, log_path: Path, lang: str) -> None:
    from backend import supervisor
    supervisor.spawn(game, cfg, log_path, lang)


def launch(game: str, cfg: Config, log: Callable[[str], None],
           detach_out=None) -> int | None:
    use_config(cfg)
    prefix.reset_prefix(cfg, log)
    if game == GAME_RAGE:
        return ragemp.launch(cfg, log, detach_out=detach_out)
    return majestic.launch(cfg, log, detach_out=detach_out)


def stop(force: bool = False) -> None:
    majestic.stop(force=force)


def run_diagnostics(game: str, cfg: Config, log: Callable[[str], None]) -> None:
    use_config(cfg)
    majestic.run_diagnostics(log)


def open_logs_dir() -> None:
    open_dir(LOGS_DIR)


def open_dir(path: Path) -> None:
    majestic.open_dir(path)


def create_shortcut(icon_png: Path, command: list[str]) -> Path:
    return majestic.create_shortcut(icon_png, command)
