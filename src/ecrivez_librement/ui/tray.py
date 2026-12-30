"""System tray icon and menu with programmatically drawn crisp vector icon."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .. import APP_NAME
from ..engines.base import MODE_MATH_LATEX, MODE_MULTILINGUAL
from ..i18n import tr

_ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"


def create_app_icon() -> QIcon:
    """Load bespoke multi-resolution app icon (synced with taskbar & exe), with vector fallback."""
    for filename in ("app_icon.ico", "app_icon.png"):
        icon_path = _ASSETS_DIR / filename
        if icon_path.exists():
            icon = QIcon(str(icon_path))
            if not icon.isNull():
                return icon

    size = 64
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)

    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    p.setBrush(QColor("#1E293B"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(4, 4, size - 8, size - 8, 14, 14)

    pen = QPen(
        QColor("#38BDF8"),
        4.5,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    p.setPen(pen)
    path = QPainterPath()
    path.moveTo(QPointF(16, 44))
    path.cubicTo(QPointF(24, 18), QPointF(38, 16), QPointF(48, 22))
    path.cubicTo(QPointF(40, 32), QPointF(28, 36), QPointF(46, 45))
    p.drawPath(path)

    p.setBrush(QColor("#F8FAFC"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(47, 21), 3.5, 3.5)
    p.end()

    return QIcon(pix)


class AppTrayIcon(QSystemTrayIcon):
    def __init__(
        self,
        on_toggle,
        on_fullscreen,
        on_toggle_mode,
        on_settings,
        on_quit,
        lang: str = "zh",
        mode: str = MODE_MULTILINGUAL,
        parent=None,
    ) -> None:
        super().__init__(create_app_icon(), parent)
        self._on_toggle = on_toggle
        self._lang = lang
        self._mode = mode

        menu = QMenu()
        self.toggle_action = QAction("", menu)
        self.toggle_action.triggered.connect(on_toggle)
        menu.addAction(self.toggle_action)

        self.fullscreen_action = QAction("", menu)
        self.fullscreen_action.triggered.connect(on_fullscreen)
        menu.addAction(self.fullscreen_action)

        self.mode_action = QAction("", menu)
        self.mode_action.triggered.connect(on_toggle_mode)
        menu.addAction(self.mode_action)

        self.settings_action = QAction("", menu)
        self.settings_action.triggered.connect(on_settings)
        menu.addAction(self.settings_action)

        menu.addSeparator()

        self.quit_action = QAction("", menu)
        self.quit_action.triggered.connect(on_quit)
        menu.addAction(self.quit_action)

        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)
        self.update_language(lang)

    def _refresh_mode_text(self) -> None:
        key = "tray_mode_to_text" if self._mode == MODE_MATH_LATEX else "tray_mode_to_math"
        self.mode_action.setText(tr(self._lang, key))

    def update_mode(self, mode: str) -> None:
        self._mode = mode
        self._refresh_mode_text()

    def update_language(self, lang: str) -> None:
        self._lang = lang
        self.setToolTip(tr(lang, "tray_tooltip", app=APP_NAME))
        self.toggle_action.setText(tr(lang, "tray_toggle"))
        self.fullscreen_action.setText(tr(lang, "tray_fullscreen"))
        self._refresh_mode_text()
        self.settings_action.setText(tr(lang, "tray_settings"))
        self.quit_action.setText(tr(lang, "tray_quit", app=APP_NAME))

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._on_toggle()
