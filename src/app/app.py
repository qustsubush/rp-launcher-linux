#!/usr/bin/env python3
import math
import os
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1]
APP_DIR = Path(__file__).resolve().parent
RES_DIR = Path(getattr(sys, "_MEIPASS", SRC_DIR))
sys.path.insert(0, str(SRC_DIR))
sys.path.insert(0, str(APP_DIR))
os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.services.warning=false")

if "--supervise" in sys.argv:
    from backend.supervisor import main as supervisor_main

    raise SystemExit(supervisor_main(sys.argv[1:]))

if "--ro-watch" in sys.argv:
    from backend.majestic import watch_russia_online

    watch_russia_online()
    raise SystemExit(0)

from PySide6.QtCore import (
    QEasingCurve, QPointF, QRectF, QSettings, QSize, Qt, QThread, QTimer, QUrl,
    QObject, QVariantAnimation, Signal, Slot,
)
from PySide6.QtGui import (
    QColor, QDesktopServices, QFont, QIcon, QPainter, QPalette, QPen, QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QComboBox, QFileDialog, QFrame,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QMainWindow, QPlainTextEdit,
    QMessageBox, QPushButton, QScrollArea, QSpinBox, QStackedWidget,
    QVBoxLayout, QWidget,
)

import backend.core as core
import i18n
from backend import debug, gamemode, links, logs, patch_proton, perf
from i18n import t

APP_VERSION = "1.0.0"
APP_ID = "rp-launcher-linux"
DESKTOP_ID = "rplauncherlinux"
ICON_PATH = RES_DIR / "assets" / "icon.svg"
ICON_PNG = RES_DIR / "assets" / "icon.png"
WIN_W, WIN_H = 900, 620
DEFAULT_ARGS = {
    core.GAME_MAJESTIC: "",
    core.GAME_RAGE: "",
}
# Older builds passed -disable-gpu themselves; the Majestic launcher already
# disables Electron's GPU under Wine, so drop the obsolete saved default.
OBSOLETE_DEFAULT_ARGS = {
    core.GAME_MAJESTIC: "-disable-gpu",
}
APP_TITLE = "RP Launcher Linux"

ACCENT = "#4a7fb5"
OK_COLOR, BAD_COLOR, WARN_COLOR = "#6fb06f", "#c96a6a", "#c9a24a"

STYLE = f"""
QPushButton {{
    background: #2b2b2b; border: 1px solid #3c3c3c; border-radius: 3px; padding: 6px 12px;
}}
QPushButton:hover {{ background: #333333; }}
QPushButton:pressed {{ background: #262626; }}
QPushButton:disabled {{ color: #777777; }}
QPushButton#iconBtn {{ padding: 0; }}
QPushButton#socialLink {{ padding: 6px 12px; min-height: 22px; }}
QPushButton#play {{
    background: {ACCENT}; border: 1px solid {ACCENT}; color: white;
    font-weight: bold; padding: 10px;
}}
QPushButton#play:hover {{ background: #5a8fc5; }}
QPushButton#play:disabled {{ background: #333333; border-color: #3c3c3c; color: #777777; }}
QPushButton#play[running="true"] {{ background: #a54b4b; border-color: #a54b4b; }}
QPushButton#play[big="true"] {{ font-size: 20px; }}
QComboBox QAbstractItemView {{ background: #1b1b1b; selection-background-color: #2e2e2e; outline: 0; }}
#panel {{ background: #1b1b1b; border: 1px solid #3c3c3c; border-radius: 3px; }}
QListWidget {{ background: #1b1b1b; border: none; outline: 0; }}
QListWidget::item {{ padding: 9px 12px; }}
QListWidget::item:selected {{ background: #2e2e2e; color: white; }}
QListWidget::item:hover {{ background: #262626; }}
QLineEdit, QPlainTextEdit, QSpinBox {{
    background: #1b1b1b; border: 1px solid #3c3c3c; border-radius: 3px; padding: 5px;
}}
QLineEdit:focus, QSpinBox:focus {{ border-color: {ACCENT}; }}
QScrollArea {{ border: none; background: transparent; }}
#scrollInner {{ background: transparent; }}
#row {{ border-bottom: 1px solid #333333; }}
#muted {{ color: #8a8a8a; }}
#pageTitle {{ font-size: 16px; font-weight: bold; }}
"""


def apply_dark_palette(app: QApplication) -> None:
    p = QPalette()
    p.setColor(QPalette.Window, QColor("#232323"))
    p.setColor(QPalette.WindowText, QColor("#e0e0e0"))
    p.setColor(QPalette.Base, QColor("#1b1b1b"))
    p.setColor(QPalette.Text, QColor("#e0e0e0"))
    p.setColor(QPalette.Button, QColor("#2b2b2b"))
    p.setColor(QPalette.ButtonText, QColor("#e0e0e0"))
    p.setColor(QPalette.Highlight, QColor(ACCENT))
    p.setColor(QPalette.HighlightedText, QColor("white"))
    p.setColor(QPalette.PlaceholderText, QColor("#777777"))
    app.setPalette(p)


def open_logs():
    try:
        core.open_logs_dir()
    except core.SetupError as e:
        QMessageBox.warning(None, APP_TITLE, str(e))


def copy_to_clipboard(text: str, status: QLabel, key: str = "status.log_copied") -> None:
    QApplication.clipboard().setText(text)
    status.setText(t(key))


def load_debug(s: QSettings) -> tuple[dict, str]:
    values: dict = {}
    for opt in debug.OPTIONS:
        key = f"dbg/{opt.id}"
        if opt.kind == "bool":
            values[opt.id] = s.value(key, opt.default, type=bool)
        elif opt.kind == "int":
            values[opt.id] = s.value(key, opt.default, type=int)
        else:
            value = str(s.value(key, opt.default))
            values[opt.id] = value if value in opt.choices else opt.default
    return values, str(s.value("dbg/extra", ""))


def saved_args(s: QSettings, game: str) -> str:
    raw = str(s.value(f"{game}/args", DEFAULT_ARGS[game]))
    if raw.strip() == OBSOLETE_DEFAULT_ARGS.get(game):
        raw = ""
        s.setValue(f"{game}/args", raw)
        s.sync()
    return raw


def load_config(s: QSettings, game: str) -> core.Config:
    values, extra = load_debug(s) if s.value("debug", False, type=bool) else ({}, "")
    majestic = game == core.GAME_MAJESTIC
    profile = majestic and s.value("perf/recommended", False, type=bool)
    gamemode_on = majestic and s.value("gamemode/enabled", False, type=bool)
    values["gamemode"] = gamemode_on
    cfg = core.Config(
        extra_args=saved_args(s, game) if majestic else "",
        proton=str(s.value("proton", "")),
        debug=values,
        debug_extra=extra,
        profile=profile,
        gamemode_install=(
            majestic and gamemode_on and s.value("gamemode/install", True, type=bool)
        ),
        installer_path=str(s.value(f"{game}/installer", "") or ""),
    )
    core.use_config(cfg)
    return cfg


class LangSwitch(QAbstractButton):
    def __init__(self, checked: bool = False):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(72, 26)
        self._pos = 1.0 if checked else 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.InOutQuad)
        self._anim.valueChanged.connect(self._set_pos)
        self.toggled.connect(self._animate)

    def _set_pos(self, value):
        self._pos = float(value)
        self.update()

    def _animate(self, on: bool):
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(QPen(QColor("#3c3c3c"), 1))
        p.setBrush(QColor("#2b2b2b"))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), h / 2, h / 2)
        half = (w - 6) / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ACCENT))
        p.drawRoundedRect(QRectF(3 + half * self._pos, 3, half, h - 6), (h - 6) / 2, (h - 6) / 2)
        font = self.font()
        font.setBold(True)
        p.setFont(font)
        for i, text in enumerate(("EN", "RU")):
            cell = QRectF(3 + half * i, 3, half, h - 6)
            active = abs(self._pos - i) < 0.5
            p.setPen(QColor("white" if active else "#8a8a8a"))
            p.drawText(cell, Qt.AlignCenter, text)


def _mix(a: str, b: str, k: float) -> QColor:
    ca, cb = QColor(a), QColor(b)
    return QColor(
        round(ca.red() + (cb.red() - ca.red()) * k),
        round(ca.green() + (cb.green() - ca.green()) * k),
        round(ca.blue() + (cb.blue() - ca.blue()) * k),
    )


class ToggleSwitch(LangSwitch):
    def __init__(self, checked: bool = False):
        super().__init__(checked)
        self.setFixedSize(44, 24)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(QPen(QColor("#3c3c3c"), 1))
        p.setBrush(_mix("#2b2b2b", ACCENT, self._pos))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), h / 2, h / 2)
        d = h - 6
        x = 3 + (w - 6 - d) * self._pos
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("white" if self.isChecked() else "#8a8a8a"))
        p.drawEllipse(QRectF(x, 3, d, d))


def reset_icon() -> QIcon:
    icon = QIcon()
    scale = 2
    for mode, color in ((QIcon.Normal, "#e0e0e0"), (QIcon.Disabled, "#5a5a5a")):
        pm = QPixmap(16 * scale, 16 * scale)
        pm.fill(Qt.transparent)
        pm.setDevicePixelRatio(scale)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(color), 1.6)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        cx, cy, r = 8.0, 8.0, 5.5
        p.drawArc(QRectF(cx - r, cy - r, 2 * r, 2 * r), 30 * 16, 300 * 16)
        theta = math.radians(330)
        end = QPointF(cx + r * math.cos(theta), cy - r * math.sin(theta))
        d = QPointF(-math.sin(theta), -math.cos(theta))
        n = QPointF(-d.y(), d.x())
        tip = end + d * 2.6
        base = end - d * 0.8
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([tip, base + n * 2.8, base - n * 2.8]))
        p.end()
        icon.addPixmap(pm, mode)
    return icon


class SettingRow(QFrame):
    def __init__(self, widget: QWidget):
        super().__init__()
        self.setObjectName("row")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 10, 0, 10)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title = QLabel()
        self.desc = QLabel()
        self.desc.setObjectName("muted")
        self.desc.setWordWrap(True)
        texts.addWidget(self.title)
        texts.addWidget(self.desc)
        lay.addLayout(texts, 1)
        lay.addWidget(widget, 0, Qt.AlignVCenter)

    def set_texts(self, title: str, desc: str):
        self.title.setText(title)
        self.desc.setText(desc)


class ArgsEditor(QWidget):
    def __init__(self, settings: QSettings, game: str):
        super().__init__()
        self.settings = settings
        self.game = game
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.edit = QLineEdit()
        self.edit.setMinimumWidth(220)
        self.edit.editingFinished.connect(self.save)
        self.edit.textChanged.connect(self.update_reset)
        self.reset_btn = QPushButton()
        self.reset_btn.setObjectName("iconBtn")
        self.reset_btn.setIcon(reset_icon())
        self.reset_btn.setIconSize(QSize(16, 16))
        self.reset_btn.setFixedSize(30, 30)
        self.reset_btn.setCursor(Qt.PointingHandCursor)
        self.reset_btn.clicked.connect(self.reset)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.reset_btn)
        self.load()
        self.update_reset()

    def _key(self) -> str:
        return f"{self.game}/args"

    def load(self):
        self.edit.blockSignals(True)
        self.edit.setText(saved_args(self.settings, self.game))
        self.edit.blockSignals(False)
        self.update_reset()

    def set_game(self, game: str):
        self.game = game
        self.load()

    def save(self):
        self.settings.setValue(self._key(), self.edit.text())

    def update_reset(self):
        self.reset_btn.setEnabled(self.edit.text() != DEFAULT_ARGS[self.game])

    def reset(self):
        self.edit.setText(DEFAULT_ARGS[self.game])
        self.save()

    def retranslate(self):
        self.edit.setPlaceholderText(t("settings.args.placeholder"))
        self.reset_btn.setToolTip(t("settings.args.reset"))


class InstallerEditor(QWidget):
    def __init__(self, settings: QSettings, game: str):
        super().__init__()
        self.settings = settings
        self.game = game
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.edit = QLineEdit()
        self.edit.setMinimumWidth(260)
        self.edit.setPlaceholderText(t("settings.installer.placeholder"))
        self.edit.editingFinished.connect(self.save)
        self.edit.textChanged.connect(self.update_reset)
        self.browse_btn = QPushButton()
        self.browse_btn.clicked.connect(self.browse)
        self.reset_btn = QPushButton()
        self.reset_btn.setObjectName("iconBtn")
        self.reset_btn.setIcon(reset_icon())
        self.reset_btn.setIconSize(QSize(16, 16))
        self.reset_btn.setFixedSize(30, 30)
        self.reset_btn.setCursor(Qt.PointingHandCursor)
        self.reset_btn.clicked.connect(self.reset)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.browse_btn)
        lay.addWidget(self.reset_btn)
        self.load()
        self.update_reset()

    def _key(self) -> str:
        return f"{self.game}/installer"

    def load(self):
        self.edit.blockSignals(True)
        self.edit.setText(str(self.settings.value(self._key(), "") or ""))
        self.edit.blockSignals(False)
        self.update_reset()

    def set_game(self, game: str):
        self.game = game
        self.load()

    def save(self):
        self.settings.setValue(self._key(), self.edit.text().strip())

    def update_reset(self):
        self.reset_btn.setEnabled(bool(self.edit.text().strip()))

    def browse(self):
        start = self.edit.text().strip() or str(Path.home() / "Downloads")
        chosen, _ = QFileDialog.getOpenFileName(
            self, t("settings.installer.pick"), start, "Executable (*.exe);;All files (*)")
        if chosen:
            self.edit.setText(chosen)
            self.save()

    def reset(self):
        self.edit.clear()
        self.save()

    def retranslate(self):
        self.edit.setPlaceholderText(t("settings.installer.placeholder"))
        self.browse_btn.setText(t("settings.installer.browse"))
        self.reset_btn.setToolTip(t("settings.args.reset"))


class ProtonPicker(QComboBox):
    changed = Signal()
    BROWSE = "__browse__"

    def __init__(self, settings: QSettings):
        super().__init__()
        self.settings = settings
        self.setMinimumWidth(260)
        self.populate()
        self.activated.connect(self._on_activated)

    def populate(self):
        current = str(self.settings.value("proton", ""))
        self.blockSignals(True)
        self.clear()
        self.addItem(t("settings.proton.default"), "")
        for src in patch_proton.list_sources():
            self.addItem(src.label, src.id)
        index = self.findData(current)
        if index < 0:
            self.addItem(current.partition(":")[2] or current, current)
            index = self.count() - 1
        self.addItem(t("settings.proton.browse"), self.BROWSE)
        self.setCurrentIndex(index)
        self.blockSignals(False)

    def showPopup(self):
        self.populate()
        super().showPopup()

    def _on_activated(self, index: int):
        value = str(self.itemData(index))
        if value == self.BROWSE:
            start = str(core.STEAM)
            chosen = QFileDialog.getExistingDirectory(self, t("settings.proton.pick"), start)
            if not chosen:
                self.populate()
                return
            if not (Path(chosen) / "proton").is_file():
                QMessageBox.warning(self, APP_TITLE, t("settings.proton.invalid"))
                self.populate()
                return
            value = f"path:{chosen}"
        if value == str(self.settings.value("proton", "")):
            self.populate()
            return
        self.settings.setValue("proton", value)
        self.populate()
        self.changed.emit()

    def retranslate(self):
        self.populate()


class LogBus(QObject):
    line = Signal(str)

    def __init__(self, prefix: str = ""):
        super().__init__()
        self.prefix = prefix
        self.session = logs.SessionLog(core.LOGS_DIR)

    def begin(self):
        path = self.session.begin(self.prefix)
        self.push(t("gui.log_file", path=path))

    @Slot(str)
    def push(self, text: str):
        self.session.write(text)
        self.line.emit(text)

    def close(self):
        self.session.close()


def new_log_view() -> QPlainTextEdit:
    view = QPlainTextEdit()
    view.setReadOnly(True)
    view.setMaximumBlockCount(5000)
    view.setFont(QFont("monospace", 9))
    return view


class Worker(QThread):
    line = Signal(str)
    step = Signal(int, str)
    packages = Signal(list, str, str)
    requirements = Signal(list)
    finished_with = Signal(object)

    def __init__(self, job):
        super().__init__()
        self.job = job

    def run(self):
        code = 1
        try:
            code = self.job(self)
        except core.SetupError as e:
            self.line.emit(t("gui.error", err=e))
        except Exception as e:
            self.line.emit(t("gui.unexpected", err=repr(e)))
        self.finished_with.emit(code)


_debug_windows: list = []
_diag_windows: list = []


class DiagnosticsWindow(QWidget):
    def __init__(self, cfg: core.Config, game: str):
        super().__init__()
        self.cfg = cfg
        self.game = game
        self.bus = LogBus(f"{core.log_prefix(game)}-diag-")
        self.worker: Worker | None = None
        self.setWindowTitle(t("diag.title"))
        self.resize(720, 460)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)
        self.view = new_log_view()
        self.view.setPlaceholderText(t("dbg.diag.placeholder"))
        self.bus.line.connect(self.view.appendPlainText)
        root.addWidget(self.view, 1)

        bar = QHBoxLayout()
        self.copy_btn = QPushButton(t("btn.copy_log"))
        self.copy_btn.clicked.connect(self.copy_log)
        self.status = QLabel(t("dbg.diag.running"))
        self.status.setObjectName("muted")
        bar.addWidget(self.copy_btn)
        bar.addStretch(1)
        bar.addWidget(self.status)
        root.addLayout(bar)

    def is_running(self) -> bool:
        return bool(self.worker and self.worker.isRunning())

    def run_diag(self):
        if self.is_running():
            return
        game = self.game
        cfg = self.cfg

        def job(w: Worker):
            core.run_diagnostics(game, cfg, w.line.emit)
            return 0

        self.view.clear()
        self.bus.begin()
        self.worker = Worker(job)
        self.worker.line.connect(self.bus.push)
        self.worker.finished_with.connect(self._diag_done)
        self.status.setText(t("dbg.diag.running"))
        self.worker.start()

    def _diag_done(self, code):
        self.worker.wait()
        self.status.setText(t("dbg.diag.done"))

    def copy_log(self):
        copy_to_clipboard(self.view.toPlainText(), self.status)

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.worker.wait(3000)
        self.bus.close()
        if self in _diag_windows:
            _diag_windows.remove(self)
        super().closeEvent(event)


def open_diagnostics(cfg: core.Config, game: str):
    for win in _diag_windows:
        if win.game == game:
            win.cfg = cfg
            if not win.is_running():
                win.run_diag()
            win.show()
            win.raise_()
            win.activateWindow()
            return win
    win = DiagnosticsWindow(cfg, game)
    _diag_windows.append(win)
    win.show()
    win.run_diag()
    return win


class DebugWindow(QWidget):
    def __init__(self, cfg: core.Config, game: str):
        super().__init__()
        self.cfg = cfg
        self.game = game
        self.bus = LogBus(f"{core.log_prefix(game)}-launch-")
        self.worker: Worker | None = None
        self.setWindowTitle(t("debug.title"))
        self.resize(780, 480)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)
        self.view = new_log_view()
        self.view.setPlaceholderText(t("log.placeholder"))
        self.bus.line.connect(self.view.appendPlainText)
        root.addWidget(self.view, 1)

        bar = QHBoxLayout()
        self.stop_btn = QPushButton(t("debug.stop_prefix"))
        self.stop_btn.clicked.connect(self.stop_prefix)
        self.diag_btn = QPushButton(t("dbg.diag.btn"))
        self.diag_btn.clicked.connect(self.run_diag)
        self.copy_btn = QPushButton(t("btn.copy_log"))
        self.copy_btn.clicked.connect(self.copy_log)
        self.logs_btn = QPushButton(t("btn.open_logs"))
        self.logs_btn.clicked.connect(open_logs)
        self.status = QLabel(t("status.running"))
        self.status.setObjectName("muted")
        bar.addWidget(self.stop_btn)
        bar.addWidget(self.diag_btn)
        bar.addWidget(self.copy_btn)
        bar.addWidget(self.logs_btn)
        bar.addStretch(1)
        bar.addWidget(self.status)
        root.addLayout(bar)

    def start(self):
        cfg = self.cfg

        def job(w: Worker):
            w.line.emit(t("gui.launching"))
            return core.launch(self.game, cfg, w.line.emit)

        self.bus.begin()
        self.worker = Worker(job)
        self.worker.line.connect(self.bus.push)
        self.worker.finished_with.connect(self._on_finished)
        self.worker.start()

    def _running(self) -> bool:
        return bool(self.worker and self.worker.isRunning())

    def stop_prefix(self):
        if not self._running():
            return
        self.stop_btn.setEnabled(False)
        self.status.setText(t("status.stopping"))
        core.stop()
        QTimer.singleShot(3000, self._force_stop)

    def _force_stop(self):
        if self._running():
            core.stop(force=True)

    def copy_log(self):
        copy_to_clipboard(self.view.toPlainText(), self.status)

    def run_diag(self):
        open_diagnostics(self.cfg, self.game)

    def _on_finished(self, code):
        self.bus.push(t("gui.finished", code=code))
        self.stop_btn.setEnabled(False)
        self.status.setText(t("debug.finished"))

    def closeEvent(self, event):
        if self._running():
            answer = QMessageBox.question(self, t("debug.title"), t("debug.confirm_close"))
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            core.stop(force=True)
            self.worker.wait(3000)
        self.bus.close()
        if self in _debug_windows:
            _debug_windows.remove(self)
        super().closeEvent(event)


class GeneralPage(QWidget):
    running_changed = Signal(bool)
    game_changed = Signal(str)

    def __init__(self, settings: QSettings):
        super().__init__()
        self.settings = settings
        self.game = str(settings.value("game", core.GAME_MAJESTIC))
        if self.game not in core.GAMES:
            self.game = core.GAME_MAJESTIC
        self.bus = LogBus(f"{core.log_prefix(self.game)}-launch-")
        self.worker: Worker | None = None
        self._busy = False
        self._locked = False
        self._fail_code = None

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 14, 14)
        root.setSpacing(10)

        self.title = QLabel()
        self.title.setObjectName("pageTitle")
        root.addWidget(self.title)

        self.play = QPushButton()
        self.play.setObjectName("play")
        self.play.setProperty("big", True)
        self.play.setCursor(Qt.PointingHandCursor)
        self.play.setFixedSize(300, 80)
        self.play.clicked.connect(self.start)

        self.game_combo = QComboBox()
        self.game_combo.setFixedWidth(300)
        self.game_combo.setCursor(Qt.PointingHandCursor)
        for game in (core.GAME_RAGE, core.GAME_MAJESTIC):
            self.game_combo.addItem(core.game_label(game), game)
        self.game_combo.currentIndexChanged.connect(self._on_game_index_changed)
        self._update_game_selector()

        self.logs_btn = QPushButton()
        self.logs_btn.setFixedSize(300, 32)
        self.logs_btn.clicked.connect(open_logs)

        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setAlignment(Qt.AlignCenter)
        self.note.setStyleSheet(f"color: {WARN_COLOR};")

        root.addStretch(1)
        root.addWidget(self.play, 0, Qt.AlignHCenter)
        root.addSpacing(4)
        root.addWidget(self.game_combo, 0, Qt.AlignHCenter)
        root.addWidget(self.logs_btn, 0, Qt.AlignHCenter)
        root.addSpacing(6)
        root.addWidget(self.note)
        root.addStretch(1)

        self.retranslate()

    def _on_game_index_changed(self, index: int):
        game = self.game_combo.itemData(index)
        if isinstance(game, str):
            self.select_game(game)

    def _update_game_selector(self):
        self.game_combo.blockSignals(True)
        for i in range(self.game_combo.count()):
            game = self.game_combo.itemData(i)
            self.game_combo.setItemText(i, core.game_label(game))
            if game == self.game:
                self.game_combo.setCurrentIndex(i)
        self.game_combo.blockSignals(False)
        self.game_combo.setEnabled(not self._locked and not self._busy)

    def select_game(self, game: str):
        if game not in core.GAMES or game == self.game:
            self._update_game_selector()
            return
        self.game = game
        self.settings.setValue("game", game)
        self.settings.sync()
        self._fail_code = None
        self.bus.prefix = f"{core.log_prefix(game)}-launch-"
        self._update_game_selector()
        self.game_changed.emit(game)
        self.refresh()

    def retranslate(self):
        self.title.setText(t("nav.general"))
        self.play.setText(t("status.starting" if self._busy else "btn.play"))
        self.logs_btn.setText(t("btn.open_logs"))
        self._update_game_selector()
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def set_locked(self, locked: bool):
        self._locked = locked
        self._update_game_selector()
        self.refresh()

    def refresh(self):
        cfg = load_config(self.settings, self.game)
        installed = core.is_installed(self.game, cfg)
        if not installed:
            self.note.setText(t("general.not_installed"))
        elif self._fail_code is not None:
            self.note.setText(t("gui.launch_failed", code=self._fail_code))
        else:
            self.note.setText("")
        self.note.setVisible(not installed or self._fail_code is not None)
        self.play.setEnabled(installed and not self._locked and not self._busy)
        self._update_game_selector()

    def _set_busy(self, busy: bool):
        self._busy = busy
        self.play.setText(t("status.starting" if busy else "btn.play"))
        self.running_changed.emit(busy)
        self.refresh()

    def start(self):
        cfg = load_config(self.settings, self.game)
        if not core.is_installed(self.game, cfg):
            self.refresh()
            return
        self._fail_code = None
        if self.settings.value("debug", False, type=bool):
            self._start_debug(cfg)
        else:
            self._start_plain(cfg)

    def _start_debug(self, cfg: core.Config):
        win = DebugWindow(cfg, self.game)
        _debug_windows.append(win)
        win.show()
        win.start()
        self.window().close()

    def _start_plain(self, cfg: core.Config):
        game = self.game
        self.bus.prefix = f"{core.log_prefix(game)}-launch-"
        self.bus.begin()
        log_path = self.bus.session.path
        stream = self.bus.session.stream()

        if game == core.GAME_RAGE:
            def job(w: Worker):
                w.line.emit(t("gui.launching"))
                core.start_supervisor(game, cfg, log_path, i18n.language())
                w.line.emit(t("gui.supervisor_started"))
                return None
        else:
            def job(w: Worker):
                w.line.emit(t("gui.launching"))
                return core.launch(game, cfg, w.line.emit, detach_out=stream)

        self.worker = Worker(job)
        self.worker.line.connect(self.bus.push)
        self.worker.finished_with.connect(self._on_finished)
        self._set_busy(True)
        self.worker.start()

    def _on_finished(self, code):
        self.worker.wait()
        if code is None:
            self.window().close()
            return
        self.bus.push(t("gui.finished", code=code))
        self._fail_code = code
        self._set_busy(False)


class InstallPage(QWidget):
    running_changed = Signal(bool)

    GLYPHS = {
        "pending": ("○", "#8a8a8a"),
        "running": ("▸", ACCENT),
        "done": ("✓", OK_COLOR),
        "warn": ("!", WARN_COLOR),
        "error": ("✗", BAD_COLOR),
    }

    def __init__(self, settings: QSettings):
        super().__init__()
        self.settings = settings
        self.game = str(settings.value("game", core.GAME_MAJESTIC))
        if self.game not in core.GAMES:
            self.game = core.GAME_MAJESTIC
        self.bus = LogBus(f"{core.log_prefix(self.game)}-install-")
        self.worker: Worker | None = None
        self._running = False
        self._stopping = False
        self._status_key = "install.status.idle"
        self._install_needed = True
        self._states: list[str] = []
        self._titles: list[str] = []
        self._packages: tuple[list[str], str, str] = ([], "", "")

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 14, 14)
        root.setSpacing(10)

        head = QHBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("pageTitle")
        self.status = QLabel()
        self.status.setObjectName("muted")
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.status)
        root.addLayout(head)

        self.desc = QLabel()
        self.desc.setObjectName("muted")
        self.desc.setWordWrap(True)
        root.addWidget(self.desc)

        self.req_panel = QFrame()
        self.req_panel.setObjectName("panel")
        req_lay = QVBoxLayout(self.req_panel)
        req_lay.setContentsMargins(10, 8, 10, 10)
        req_lay.setSpacing(6)
        self.req_title = QLabel()
        self.req_title.setStyleSheet("font-weight: bold;")
        self.req_desc = QLabel()
        self.req_desc.setObjectName("muted")
        self.req_desc.setWordWrap(True)
        self.req_text = QPlainTextEdit()
        self.req_text.setReadOnly(True)
        self.req_text.setFont(QFont("monospace", 9))
        self.req_text.setFixedHeight(92)
        self.req_copy = QPushButton()
        self.req_copy.clicked.connect(self.copy_requirements)
        req_lay.addWidget(self.req_title)
        req_lay.addWidget(self.req_desc)
        req_lay.addWidget(self.req_text)
        req_lay.addWidget(self.req_copy, 0, Qt.AlignLeft)
        self.req_panel.hide()
        root.addWidget(self.req_panel)

        self.steps_box = QVBoxLayout()
        self.steps_box.setSpacing(2)
        root.addLayout(self.steps_box)
        self.step_labels: list[QLabel] = []

        self.panel = QFrame()
        self.panel.setObjectName("panel")
        panel_lay = QVBoxLayout(self.panel)
        panel_lay.setContentsMargins(10, 8, 10, 10)
        panel_lay.setSpacing(6)
        self.panel_title = QLabel()
        self.panel_title.setStyleSheet("font-weight: bold;")
        self.panel_desc = QLabel()
        self.panel_desc.setObjectName("muted")
        self.panel_desc.setWordWrap(True)
        cmd_row = QHBoxLayout()
        self.cmd = QLineEdit()
        self.cmd.setReadOnly(True)
        self.cmd.setFont(QFont("monospace", 9))
        self.cmd_copy = QPushButton()
        self.cmd_copy.clicked.connect(self.copy_command)
        cmd_row.addWidget(self.cmd, 1)
        cmd_row.addWidget(self.cmd_copy)
        panel_lay.addWidget(self.panel_title)
        panel_lay.addWidget(self.panel_desc)
        panel_lay.addLayout(cmd_row)
        self.panel.hide()
        root.addWidget(self.panel)

        self.action = QPushButton()
        self.action.setObjectName("play")
        self.action.setCursor(Qt.PointingHandCursor)
        self.action.clicked.connect(self.toggle)
        root.addWidget(self.action)

        self.log = new_log_view()
        self.bus.line.connect(self.log.appendPlainText)
        root.addWidget(self.log, 1)

        bar = QHBoxLayout()
        self.copy_log_btn = QPushButton()
        self.copy_log_btn.clicked.connect(self.copy_log)
        self.logs_btn = QPushButton()
        self.logs_btn.clicked.connect(open_logs)
        bar.addWidget(self.copy_log_btn)
        bar.addWidget(self.logs_btn)
        bar.addStretch(1)
        root.addLayout(bar)

        self.retranslate()

    def copy_log(self):
        copy_to_clipboard(self.log.toPlainText(), self.status)
        QTimer.singleShot(2000, lambda: self.status.setText(t(self._status_key)))

    def retranslate(self):
        self.title.setText(t("nav.install"))
        self.copy_log_btn.setText(t("btn.copy_log"))
        self.logs_btn.setText(t("btn.open_logs"))
        self.desc.setText(t("install.desc"))
        self.req_title.setText(t("install.req.title"))
        self.req_desc.setText(t("install.req.desc"))
        self.req_copy.setText(t("btn.copy"))
        self.cmd_copy.setText(t("btn.copy"))
        self.log.setPlaceholderText(t("log.placeholder"))
        self.action.setText(t("btn.stop" if self._running else "btn.install"))
        self.status.setText(t(self._status_key))
        self._render_packages()
        self.refresh()

    def settings_changed(self, _value=None):
        self.refresh()

    def set_game(self, game: str):
        if game not in core.GAMES:
            return
        self.game = game
        self.bus.prefix = f"{core.log_prefix(game)}-install-"
        self._packages = ([], "", "")
        self._render_packages()
        self._titles = []
        self._states = []
        self._status_key = "install.status.idle"
        self.refresh()

    def _show_requirements(self, commands: list[str]):
        if not commands:
            self.req_panel.hide()
            return
        self.req_text.setPlainText("\n".join(commands))
        self.req_panel.show()

    def on_requirements(self, commands: list):
        self._show_requirements(commands)
        if commands:
            self._set_status("install.status.requirements")
        elif self._running:
            self._set_status("install.status.running")

    def copy_requirements(self):
        copy_to_clipboard(self.req_text.toPlainText(), self.status, "status.cmd_copied")

    def _set_status(self, key: str):
        self._status_key = key
        self.status.setText(t(key))

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def set_locked(self, locked: bool):
        self.action.setEnabled(not locked and self._install_needed)

    @staticmethod
    def _pending(game: str, cfg: core.Config) -> bool:
        if game != core.GAME_MAJESTIC:
            return False
        profile_pending = cfg.profile and not perf.profile_ready()
        gamemode_pending = cfg.gamemode_install and not gamemode.is_configured()
        return profile_pending or gamemode_pending

    def refresh(self):
        if self._running:
            return
        game = self.game
        cfg = load_config(self.settings, game)
        items = core.steps(game, cfg)
        old_titles, old_states = self._titles, self._states
        self._titles = [st.title for st in items]
        states = []
        for i, st in enumerate(items):
            if st.done():
                states.append("done")
            elif i < len(old_states) and old_states[i] in ("warn", "error") \
                    and old_titles[i] == st.title:
                states.append(old_states[i])
            else:
                states.append("pending")
        self._states = states
        self._render_steps()
        pending_requirements = [req for req in core.requirements(game, cfg) if not req.done()]
        self._show_requirements([req.command for req in pending_requirements])
        complete = not core.missing_packages(game, cfg, include_optional=False) and all(
            state == "done"
            for state, st in zip(states, items)
            if not st.optional
        )
        pending = self._pending(game, cfg)
        self._install_needed = not complete or pending
        self.action.setEnabled(self._install_needed)
        if complete and not pending:
            self._set_status("install.status.done")
        elif self._status_key == "install.status.done":
            self._set_status("install.status.idle")

    def _render_steps(self):
        while len(self.step_labels) < len(self._titles):
            lab = QLabel()
            self.step_labels.append(lab)
            self.steps_box.addWidget(lab)
        for i, lab in enumerate(self.step_labels):
            if i >= len(self._titles):
                lab.hide()
                continue
            lab.show()
            glyph, color = self.GLYPHS[self._states[i]]
            lab.setText(f'<span style="color:{color}">{glyph}</span>&nbsp;&nbsp;{self._titles[i]}')

    def _render_packages(self):
        pkgs, command, manager = self._packages
        if not pkgs:
            self.panel.hide()
            return
        self.panel_title.setText(t("install.packages.title"))
        if manager and command:
            self.panel_desc.setText(t("install.packages.desc", pm=manager))
        else:
            self.panel_desc.setText(t("install.packages.unknown"))
        self.cmd.setText(command or " ".join(pkgs))
        self.cmd.setCursorPosition(0)
        self.panel.show()

    def copy_command(self):
        copy_to_clipboard(self.cmd.text(), self.status, "status.cmd_copied")

    def on_step(self, index: int, state: str):
        if index < len(self._states):
            self._states[index] = state
            self._render_steps()

    def on_packages(self, pkgs: list, command: str, manager: str):
        self._packages = (pkgs, command, manager)
        self._render_packages()
        self._set_status("install.status.waiting" if pkgs else "install.status.running")

    def toggle(self):
        if self.worker and self.worker.isRunning():
            self._stopping = True
            self._set_status("status.stopping")
            core.stop()
            QTimer.singleShot(3000, lambda: core.stop(force=True))
            return

        game = self.game
        cfg = load_config(self.settings, game)

        def job(w: Worker):
            core.install(game, cfg, w.line.emit, w.step.emit, w.packages.emit,
                         w.requirements.emit)
            return 0

        self.log.clear()
        self.bus.begin()
        self._stopping = False
        self._states = ["pending"] * len(self._titles)
        self._render_steps()
        self.worker = Worker(job)
        self.worker.line.connect(self.bus.push)
        self.worker.step.connect(self.on_step)
        self.worker.packages.connect(self.on_packages)
        self.worker.requirements.connect(self.on_requirements)
        self.worker.finished_with.connect(self._on_finished)
        self._running = True
        self.action.setText(t("btn.stop"))
        self.action.setProperty("running", True)
        self.action.style().unpolish(self.action)
        self.action.style().polish(self.action)
        self._set_status("install.status.running")
        self.running_changed.emit(True)
        self.worker.start()

    def _on_finished(self, code: int):
        self._running = False
        self._packages = ([], "", "")
        self._render_packages()
        self.action.setText(t("btn.install"))
        self.action.setProperty("running", False)
        self.action.style().unpolish(self.action)
        self.action.style().polish(self.action)
        self.refresh()
        if self._status_key != "install.status.done":
            self._set_status("install.status.idle" if self._stopping else "install.status.failed")
        self.running_changed.emit(False)


class SettingsPage(QWidget):
    language_changed = Signal(str)
    proton_changed = Signal()

    def __init__(self, settings: QSettings):
        super().__init__()
        self.settings = settings
        self.game = str(settings.value("game", core.GAME_MAJESTIC))
        if self.game not in core.GAMES:
            self.game = core.GAME_MAJESTIC
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 14, 14)
        root.setSpacing(0)
        self.title = QLabel()
        self.title.setObjectName("pageTitle")
        root.addWidget(self.title)
        root.addSpacing(8)

        self.lang_switch = LangSwitch(i18n.language() == "ru")
        self.lang_switch.toggled.connect(
            lambda v: self.language_changed.emit("ru" if v else "en"))
        self.lang_row = SettingRow(self.lang_switch)
        root.addWidget(self.lang_row)

        self.proton = ProtonPicker(settings)
        self.proton.changed.connect(self.proton_changed)
        self.proton_row = SettingRow(self.proton)
        root.addWidget(self.proton_row)

        self.installer = InstallerEditor(settings, self.game)
        self.installer_row = SettingRow(self.installer)
        root.addWidget(self.installer_row)

        self.args = ArgsEditor(settings, self.game)
        self.args_row = SettingRow(self.args)
        root.addWidget(self.args_row)
        root.addStretch(1)

        self.retranslate()

    def set_game(self, game: str):
        if game not in core.GAMES:
            return
        self.game = game
        self.installer.set_game(game)
        self.args.set_game(game)
        self.retranslate()

    def set_locked(self, locked: bool):
        self.proton.setEnabled(not locked)
        self.installer.setEnabled(not locked)
        self.args.setEnabled(not locked)

    def retranslate(self):
        self.title.setText(t("nav.settings"))
        self.lang_row.set_texts(t("settings.language.title"), t("settings.language.desc"))
        self.proton_row.set_texts(t("settings.proton.title"), t("settings.proton.desc"))
        self.proton.retranslate()
        self.installer_row.set_texts(
            t("settings.installer.title", game=core.game_label(self.game)),
            t("settings.installer.desc", game=core.game_label(self.game)),
        )
        self.installer.retranslate()
        self.args_row.setVisible(self.game == core.GAME_MAJESTIC)
        self.args_row.set_texts(t("settings.args.title"), t("settings.args.desc"))
        self.args.retranslate()


class DebugPage(QWidget):
    def __init__(self, settings: QSettings):
        super().__init__()
        self.settings = settings
        self.game = str(settings.value("game", core.GAME_MAJESTIC))
        if self.game not in core.GAMES:
            self.game = core.GAME_MAJESTIC
        self._rows: list[tuple[debug.Option, SettingRow]] = []
        self._group_labels: dict[str, QLabel] = {}
        self._combos: dict[str, tuple[debug.Option, QComboBox]] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 14, 14)
        root.setSpacing(8)
        self.title = QLabel()
        self.title.setObjectName("pageTitle")
        root.addWidget(self.title)
        self.hint = QLabel()
        self.hint.setObjectName("muted")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner.setObjectName("scrollInner")
        box = QVBoxLayout(inner)
        box.setContentsMargins(0, 0, 10, 0)
        box.setSpacing(0)
        for group in debug.GROUPS:
            label = QLabel()
            label.setStyleSheet("font-weight: bold;")
            box.addSpacing(10)
            box.addWidget(label)
            self._group_labels[group] = label
            for opt in debug.OPTIONS:
                if opt.group != group:
                    continue
                row = SettingRow(self._make_widget(opt))
                box.addWidget(row)
                self._rows.append((opt, row))

        self.extra_edit = QPlainTextEdit(str(settings.value("dbg/extra", "")))
        self.extra_edit.setFont(QFont("monospace", 9))
        self.extra_edit.setFixedHeight(76)
        self.extra_edit.setMinimumWidth(300)
        self.extra_edit.textChanged.connect(
            lambda: settings.setValue("dbg/extra", self.extra_edit.toPlainText()))
        self.extra_row = SettingRow(self.extra_edit)
        box.addSpacing(10)
        box.addWidget(self.extra_row)
        box.addStretch(1)
        scroll.setWidget(inner)
        root.addWidget(scroll, 1)

        bar = QHBoxLayout()
        self.folder_btn = QPushButton()
        self.folder_btn.clicked.connect(self.open_metrics)
        bar.addWidget(self.folder_btn)
        bar.addStretch(1)
        root.addLayout(bar)

        self.retranslate()

    def _make_widget(self, opt: debug.Option) -> QWidget:
        key = f"dbg/{opt.id}"
        if opt.kind == "bool":
            switch = ToggleSwitch(self.settings.value(key, opt.default, type=bool))
            switch.toggled.connect(lambda v, k=key: self.settings.setValue(k, v))
            return switch
        if opt.kind == "int":
            spin = QSpinBox()
            spin.setRange(0, 360)
            spin.setFixedWidth(90)
            spin.setValue(self.settings.value(key, opt.default, type=int))
            spin.valueChanged.connect(lambda v, k=key: self.settings.setValue(k, v))
            return spin
        combo = QComboBox()
        combo.setMinimumWidth(190)
        combo.currentIndexChanged.connect(
            lambda _, c=combo, k=key: self.settings.setValue(k, c.currentData()))
        self._combos[opt.id] = (opt, combo)
        return combo

    def _fill_combo(self, opt: debug.Option, combo: QComboBox):
        stored = str(self.settings.value(f"dbg/{opt.id}", opt.default))
        combo.blockSignals(True)
        combo.clear()
        for choice in opt.choices:
            combo.addItem(t(f"dbg.{opt.id}.{choice}"), choice)
        index = combo.findData(stored)
        combo.setCurrentIndex(index if index >= 0 else combo.findData(opt.default))
        combo.blockSignals(False)

    def retranslate(self):
        self.title.setText(t("nav.debug"))
        self.hint.setText(t("dbg.hint"))
        for group, label in self._group_labels.items():
            label.setText(t(f"dbg.group.{group}"))
        for opt, row in self._rows:
            row.set_texts(t(f"dbg.{opt.id}.title"), t(f"dbg.{opt.id}.desc"))
        for opt, combo in self._combos.values():
            self._fill_combo(opt, combo)
        self.extra_row.set_texts(t("dbg.extra.title"), t("dbg.extra.desc"))
        self.extra_edit.setPlaceholderText(t("dbg.extra.placeholder"))
        self.folder_btn.setText(t("dbg.metrics.btn"))

    def set_game(self, game: str):
        if game in core.GAMES:
            self.game = game

    def open_metrics(self):
        try:
            core.open_dir(debug.MANGOHUD_DIR)
        except core.SetupError as e:
            QMessageBox.warning(self, APP_TITLE, str(e))


class AddPage(QWidget):
    debug_toggled = Signal(bool)
    perf_changed = Signal(bool)
    gamemode_changed = Signal(bool)

    def __init__(self, settings: QSettings):
        super().__init__()
        self.settings = settings
        self._shortcut_msg: tuple[str, dict] | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 14, 14)
        root.setSpacing(0)
        self.title = QLabel()
        self.title.setObjectName("pageTitle")
        root.addWidget(self.title)
        root.addSpacing(8)

        self.debug_switch = ToggleSwitch(settings.value("debug", False, type=bool))
        self.debug_switch.toggled.connect(self._on_debug_toggled)
        self.debug_row = SettingRow(self.debug_switch)
        root.addWidget(self.debug_row)

        self.perf_switch = ToggleSwitch(
            settings.value("perf/recommended", False, type=bool))
        self.perf_switch.toggled.connect(self._on_perf_toggled)
        self.perf_row = SettingRow(self.perf_switch)
        root.addWidget(self.perf_row)

        self.cef_switch = ToggleSwitch(perf.cef_disabled())
        self.cef_switch.toggled.connect(self._on_cef_toggled)
        self.cef_row = SettingRow(self.cef_switch)
        root.addWidget(self.cef_row)

        self.gamemode_switch = ToggleSwitch(
            settings.value("gamemode/enabled", False, type=bool))
        self.gamemode_switch.toggled.connect(self._on_gamemode_toggled)
        self.gamemode_row = SettingRow(self.gamemode_switch)
        root.addWidget(self.gamemode_row)

        self.shortcut_status = QLabel("")
        self.shortcut_status.setObjectName("muted")
        self.shortcut_status.setWordWrap(True)
        self.shortcut_btn = QPushButton()
        self.shortcut_btn.clicked.connect(self.make_shortcut)
        self.shortcut_row = SettingRow(self.shortcut_btn)
        root.addWidget(self.shortcut_row)
        root.addWidget(self.shortcut_status)
        root.addStretch(1)

        self.retranslate()

    def set_game(self, game: str):
        majestic = game == core.GAME_MAJESTIC
        self.perf_row.setVisible(majestic)
        self.cef_row.setVisible(majestic)
        self.gamemode_row.setVisible(majestic)
        if majestic:
            self._sync_cef_switch()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_cef_switch()

    def _sync_cef_switch(self):
        disabled = perf.cef_disabled()
        self.cef_switch.blockSignals(True)
        self.cef_switch.setChecked(disabled)
        self.cef_switch.blockSignals(False)
        self.cef_switch._set_pos(1.0 if disabled else 0.0)

    def retranslate(self):
        self.title.setText(t("nav.additional"))
        self.debug_row.set_texts(t("add.debug.title"), t("add.debug.desc"))
        self.perf_row.set_texts(t("add.perf.title"), t("add.perf.desc"))
        self.cef_row.set_texts(t("add.cef.title"), t("add.cef.desc"))
        self.gamemode_row.set_texts(t("add.gm.title"), t("add.gm.desc"))
        self.shortcut_row.set_texts(t("add.shortcut.title"), t("add.shortcut.desc"))
        self.shortcut_btn.setText(t("add.shortcut.btn"))
        if self._shortcut_msg:
            key, kw = self._shortcut_msg
            self.shortcut_status.setText(t(key, **kw))

    def _on_debug_toggled(self, enabled: bool) -> None:
        self.settings.setValue("debug", enabled)
        self.debug_toggled.emit(enabled)

    def _on_perf_toggled(self, enabled: bool):
        if enabled:
            self.settings.setValue("perf/recommended", True)
            self.settings.sync()
        else:
            try:
                perf.revert(self.settings)
            except (perf.PerfError, OSError) as exc:
                self.perf_switch.blockSignals(True)
                self.perf_switch.setChecked(True)
                self.perf_switch.blockSignals(False)
                self.perf_switch._set_pos(1.0)
                self.perf_changed.emit(True)
                QMessageBox.warning(self, APP_TITLE, str(exc))
                return
        self.perf_changed.emit(enabled)

    def _on_cef_toggled(self, enabled: bool):
        try:
            perf.set_cef_disabled(enabled)
        except (perf.PerfError, OSError) as exc:
            self._sync_cef_switch()
            QMessageBox.warning(self, APP_TITLE, str(exc))

    def _on_gamemode_toggled(self, enabled: bool):
        self.settings.setValue("gamemode/enabled", enabled)
        if enabled and not self.settings.contains("gamemode/install"):
            self.settings.setValue("gamemode/install", True)
        self.settings.sync()
        self.gamemode_changed.emit(enabled)

    def set_locked(self, locked: bool):
        self.debug_switch.setEnabled(not locked)
        self.gamemode_switch.setEnabled(not locked)
        self.shortcut_btn.setEnabled(not locked)

    def _set_shortcut_msg(self, key: str, **kw):
        self._shortcut_msg = (key, kw)
        self.shortcut_status.setText(t(key, **kw))

    def make_shortcut(self):
        if getattr(sys, "frozen", False):
            command = [sys.executable]
        else:
            command = [sys.executable, str(Path(__file__).resolve())]
        try:
            path = core.create_shortcut(ICON_PNG, command)
        except (core.SetupError, OSError) as e:
            self._set_shortcut_msg("add.shortcut.error", err=e)
            return
        self._set_shortcut_msg("add.shortcut.ok", path=path)


class InviteResolver(QThread):
    resolved = Signal(str)
    failed = Signal()

    def __init__(self, guild_id: str, parent=None):
        super().__init__(parent)
        self.guild_id = guild_id

    def run(self):
        try:
            url = links.fetch_discord_invite(self.guild_id)
        except Exception:
            self.failed.emit()
        else:
            self.resolved.emit(url)


class AboutPage(QWidget):
    def __init__(self, settings: QSettings):
        super().__init__()
        self.settings = settings
        self._invite_worker: InviteResolver | None = None
        self._discord_status: tuple[str, str] | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 14, 14)
        root.setSpacing(8)
        self.title = QLabel()
        self.title.setObjectName("pageTitle")
        root.addWidget(self.title)
        root.addWidget(QLabel(f"{APP_TITLE}  v{APP_VERSION}"))
        self.info = QLabel()
        self.info.setObjectName("muted")
        self.info.setWordWrap(True)
        root.addWidget(self.info)
        root.addSpacing(8)

        panel = QFrame()
        panel.setObjectName("panel")
        panel_lay = QVBoxLayout(panel)
        panel_lay.setContentsMargins(12, 10, 12, 10)
        panel_lay.setSpacing(10)
        self.community_title = QLabel()
        self.community_title.setStyleSheet("font-weight: bold;")
        panel_lay.addWidget(self.community_title)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.gh = self._social_button("github", 18)
        self.gh.clicked.connect(lambda: self._open_external(links.GITHUB_URL))
        self.youtube = self._social_button("youtube", 20)
        self.youtube.clicked.connect(lambda: self._open_external(links.YOUTUBE_URL))
        self.discord = self._social_button("discord", 24)
        self.discord.clicked.connect(self.open_discord)
        row.addWidget(self.gh)
        row.addWidget(self.youtube)
        row.addWidget(self.discord)
        row.addStretch(1)
        panel_lay.addLayout(row)

        self.discord_status = QLabel()
        self.discord_status.setObjectName("muted")
        self.discord_status.setWordWrap(True)
        self.discord_status.hide()
        panel_lay.addWidget(self.discord_status)
        root.addWidget(panel)
        root.addStretch(1)
        self.retranslate()

    @staticmethod
    def _social_button(icon_name: str, icon_size: int) -> QPushButton:
        button = QPushButton()
        button.setObjectName("socialLink")
        button.setIcon(QIcon(str(RES_DIR / "assets" / f"{icon_name}.svg")))
        button.setIconSize(QSize(icon_size, icon_size))
        return button

    def _open_external(self, url: str) -> bool:
        if QDesktopServices.openUrl(QUrl(url)):
            return True
        self._set_discord_status("about.link.open_error", "error")
        return False

    def _set_discord_status(self, key: str | None, tone: str = "muted") -> None:
        self._discord_status = (key, tone) if key else None
        self._refresh_discord_status()

    def _refresh_discord_status(self) -> None:
        if not self._discord_status:
            self.discord_status.hide()
            return
        key, tone = self._discord_status
        self.discord_status.setText(t(key))
        color = {"warn": WARN_COLOR, "error": BAD_COLOR}.get(tone, "")
        self.discord_status.setStyleSheet(f"color: {color};" if color else "")
        self.discord_status.show()

    def _cached_invite(self) -> str | None:
        try:
            return links.validate_discord_invite(
                self.settings.value("links/discord_invite", ""))
        except links.LinkError:
            return None

    def open_discord(self) -> None:
        if self._invite_worker is not None:
            return
        self._set_discord_status("about.discord.loading", "muted")
        worker = InviteResolver(links.DISCORD_GUILD_ID, self)
        worker.resolved.connect(self._discord_resolved)
        worker.failed.connect(self._discord_failed)
        worker.finished.connect(self._discord_finished)
        self._invite_worker = worker
        worker.start()

    def _discord_resolved(self, url: str) -> None:
        self.settings.setValue("links/discord_invite", url)
        self.settings.sync()
        self._set_discord_status(None)
        self._open_external(url)

    def _discord_failed(self) -> None:
        url = self._cached_invite() or links.DISCORD_FALLBACK_INVITE
        self._set_discord_status("about.discord.fallback", "warn")
        self._open_external(url)

    def _discord_finished(self) -> None:
        worker = self._invite_worker
        self._invite_worker = None
        if worker is not None:
            worker.deleteLater()

    def shutdown(self) -> None:
        worker = self._invite_worker
        if worker is not None and worker.isRunning():
            worker.wait(5000)

    def retranslate(self):
        self.title.setText(t("nav.about"))
        self.info.setText(t("about.info"))
        self.community_title.setText(t("about.community"))
        self.gh.setText(t("about.github"))
        self.youtube.setText(t("about.youtube"))
        self.discord.setText(t("about.discord"))
        self._refresh_discord_status()


NAV_KEYS = ("nav.general", "nav.install", "nav.settings", "nav.additional", "nav.debug",
            "nav.about")
DEBUG_ROW = NAV_KEYS.index("nav.debug")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.resize(WIN_W, WIN_H)
        core.STATE.mkdir(parents=True, exist_ok=True)
        self.settings = QSettings(str(core.STATE / "config.ini"), QSettings.IniFormat)
        if not self.settings.contains("gamemode/enabled"):
            self.settings.setValue(
                "gamemode/enabled",
                self.settings.value("dbg/gamemode", False, type=bool),
            )
        if not self.settings.contains("gamemode/install"):
            self.settings.setValue("gamemode/install", True)
        if self.settings.contains("dbg/winedebug_off") \
                and not self.settings.contains("dbg/wine_logs"):
            old = self.settings.value("dbg/winedebug_off", True, type=bool)
            self.settings.setValue("dbg/wine_logs", not old)
            self.settings.remove("dbg/winedebug_off")
        self.settings.sync()
        i18n.set_language(str(self.settings.value("language", i18n.DEFAULT)))
        logs.SessionLog(core.LOGS_DIR).cleanup((core.LEGACY_LOG,))
        self._cleanup_timer = QTimer(self)
        self._cleanup_timer.timeout.connect(
            lambda: logs.cleanup_logs(core.LOGS_DIR, (core.LEGACY_LOG,)))
        self._cleanup_timer.start(60 * 60 * 1000)

        central = QWidget()
        self.setCentralWidget(central)
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        side = QWidget()
        side.setFixedWidth(190)
        side.setStyleSheet("background: #1b1b1b;")
        side_lay = QVBoxLayout(side)
        side_lay.setContentsMargins(0, 12, 0, 8)
        side_lay.setSpacing(8)

        brand = QHBoxLayout()
        brand.setContentsMargins(12, 0, 12, 0)
        logo = QLabel()
        logo.setPixmap(QIcon(str(ICON_PATH)).pixmap(32, 32))
        name = QLabel(APP_TITLE)
        name.setStyleSheet("font-weight: bold;")
        brand.addWidget(logo)
        brand.addWidget(name, 1)
        side_lay.addLayout(brand)

        self.nav = QListWidget()
        for key in NAV_KEYS:
            self.nav.addItem(t(key))
        side_lay.addWidget(self.nav, 1)
        outer.addWidget(side)

        self.stack = QStackedWidget()
        self.general = GeneralPage(self.settings)
        self.installer = InstallPage(self.settings)
        self.settings_page = SettingsPage(self.settings)
        self.add_page = AddPage(self.settings)
        self.debug_page = DebugPage(self.settings)
        self.about_page = AboutPage(self.settings)
        self.pages = [self.general, self.installer, self.settings_page,
                      self.add_page, self.debug_page, self.about_page]
        for page in self.pages:
            self.stack.addWidget(page)
        self.settings_page.language_changed.connect(self.apply_language)
        self.settings_page.proton_changed.connect(self.on_proton_changed)
        self.general.running_changed.connect(self.installer.set_locked)
        self.general.running_changed.connect(self.settings_page.set_locked)
        self.general.running_changed.connect(self.add_page.set_locked)
        self.installer.running_changed.connect(self.general.set_locked)
        self.installer.running_changed.connect(self.settings_page.set_locked)
        self.installer.running_changed.connect(self.add_page.set_locked)
        self.general.game_changed.connect(self.on_game_changed)
        outer.addWidget(self.stack, 1)

        self.add_page.debug_toggled.connect(self.set_debug_visible)
        self.add_page.perf_changed.connect(self.installer.settings_changed)
        self.add_page.gamemode_changed.connect(self.installer.settings_changed)
        self.set_debug_visible(self.settings.value("debug", False, type=bool))
        self.on_game_changed(self.general.game)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

    def closeEvent(self, event):
        workers = [w for w in (self.general.worker, self.installer.worker) if w and w.isRunning()]
        if workers:
            core.stop(force=True)
            for w in workers:
                w.wait(3000)
        self.about_page.shutdown()
        self.general.bus.close()
        self.installer.bus.close()
        super().closeEvent(event)

    def set_debug_visible(self, visible: bool):
        self.nav.item(DEBUG_ROW).setHidden(not visible)
        if not visible and self.nav.currentRow() == DEBUG_ROW:
            self.nav.setCurrentRow(DEBUG_ROW - 1)

    def on_proton_changed(self):
        self.general.refresh()
        self.nav.setCurrentRow(1)

    def on_game_changed(self, game: str):
        self.settings_page.set_game(game)
        self.installer.set_game(game)
        self.debug_page.set_game(game)
        self.add_page.set_game(game)
        self.general.refresh()

    def apply_language(self, code: str):
        i18n.set_language(code)
        self.settings.setValue("language", i18n.language())
        for i, key in enumerate(NAV_KEYS):
            self.nav.item(i).setText(t(key))
        for page in self.pages:
            page.retranslate()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName(APP_ID)
    app.setDesktopFileName(DESKTOP_ID)
    app.setWindowIcon(QIcon(str(ICON_PATH)))
    app.setStyle("Fusion")
    apply_dark_palette(app)
    app.setStyleSheet(STYLE)

    win = MainWindow()
    win.show()
    sys.exit(app.exec())