"""System tray icon and menu with programmatically drawn crisp vector icon."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .. import APP_NAME


def create_app_icon() -> QIcon:
    """Draw a minimalist fountain-nib badge icon (no external asset files needed)."""
    size = 64
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)

    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    # Rounded dark-indigo badge
    p.setBrush(QColor("#1E293B"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(4, 4, size - 8, size - 8, 14, 14)

    # Flowing calligraphy stroke + nib dot
    pen = QPen(QColor("#38BDF8"), 4.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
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
    def __init__(self, on_toggle, on_settings, on_quit, parent=None) -> None:
        super().__init__(create_app_icon(), parent)
        self.setToolTip(f"{APP_NAME} — AI 自由手写板 (Alt+Shift+Space 显隐)")

        menu = QMenu()
        toggle_action = QAction("显示 / 隐藏手写板 (Alt+Shift+Space)", menu)
        toggle_action.triggered.connect(on_toggle)
        menu.addAction(toggle_action)

        settings_action = QAction("打开引擎与偏好设置...", menu)
        settings_action.triggered.connect(on_settings)
        menu.addAction(settings_action)

        menu.addSeparator()

        quit_action = QAction(f"退出 {APP_NAME}", menu)
        quit_action.triggered.connect(on_quit)
        menu.addAction(quit_action)

        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)

        self._on_toggle = on_toggle

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._on_toggle()
