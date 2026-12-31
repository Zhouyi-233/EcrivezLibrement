"""Crisp HiDPI programmatic vector icons for toolbar buttons (no font-clipping issues)."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap


def _blank_pixmap(size: int = 32) -> QPixmap:
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    return pix


def create_gear_icon(color: str = "#334155") -> QIcon:
    """Draw a clean, balanced vector gear icon that never clips inside compact buttons."""
    size = 32
    pix = _blank_pixmap(size)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    cx = cy = size / 2.0
    pen = QPen(QColor(color), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    # Outer gear teeth (8 evenly spaced)
    for i in range(8):
        angle = i * (math.pi / 4.0)
        x1 = cx + math.cos(angle) * 8.2
        y1 = cy + math.sin(angle) * 8.2
        x2 = cx + math.cos(angle) * 11.4
        y2 = cy + math.sin(angle) * 11.4
        p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    # Main ring & center hub
    p.drawEllipse(QPointF(cx, cy), 7.6, 7.6)
    p.drawEllipse(QPointF(cx, cy), 3.0, 3.0)
    p.end()
    return QIcon(pix)


def create_fullscreen_icon(active: bool = False, color: str = "#334155") -> QIcon:
    """Draw expand-to-fullscreen corners or collapse-from-fullscreen corners."""
    size = 32
    pix = _blank_pixmap(size)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)

    if not active:
        # Four outward corner brackets
        # Top-left
        p.drawLine(6, 12, 6, 6)
        p.drawLine(6, 6, 12, 6)
        # Top-right
        p.drawLine(20, 6, 26, 6)
        p.drawLine(26, 6, 26, 12)
        # Bottom-left
        p.drawLine(6, 20, 6, 26)
        p.drawLine(6, 26, 12, 26)
        # Bottom-right
        p.drawLine(20, 26, 26, 26)
        p.drawLine(26, 26, 26, 20)
    else:
        # Four inward corner brackets (exit fullscreen)
        p.drawLine(6, 12, 12, 12)
        p.drawLine(12, 12, 12, 6)

        p.drawLine(26, 12, 20, 12)
        p.drawLine(20, 12, 20, 6)

        p.drawLine(6, 20, 12, 20)
        p.drawLine(12, 20, 12, 26)

        p.drawLine(26, 20, 20, 20)
        p.drawLine(20, 20, 20, 26)

    p.end()
    return QIcon(pix)


def create_hide_icon(color: str = "#334155") -> QIcon:
    """Draw a crisp horizontal minimize/hide bar."""
    size = 32
    pix = _blank_pixmap(size)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color), 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(8, 16), QPointF(24, 16))
    p.end()
    return QIcon(pix)


def create_close_icon(color: str = "#475569") -> QIcon:
    """Draw a crisp centered X close/quit icon."""
    size = 32
    pix = _blank_pixmap(size)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(9, 9), QPointF(23, 23))
    p.drawLine(QPointF(23, 9), QPointF(9, 23))
    p.end()
    return QIcon(pix)


def create_math_icon(active: bool = False, color: str = "#475569") -> QIcon:
    """Draw a minimalist crisp Σ icon for one-tap LaTeX math mode toggle."""
    size = 32
    pix = _blank_pixmap(size)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    stroke_color = "#0284C7" if active else color
    pen = QPen(
        QColor(stroke_color),
        2.5,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    # Clean geometric Sigma (Σ): top serif -> top-left -> middle apex -> bottom-left -> bottom serif
    p.drawLine(QPointF(23.0, 9.5), QPointF(23.0, 7.5))
    p.drawLine(QPointF(23.0, 7.5), QPointF(9.0, 7.5))
    p.drawLine(QPointF(9.0, 7.5), QPointF(17.2, 16.0))
    p.drawLine(QPointF(17.2, 16.0), QPointF(9.0, 24.5))
    p.drawLine(QPointF(9.0, 24.5), QPointF(23.0, 24.5))
    p.drawLine(QPointF(23.0, 24.5), QPointF(23.0, 22.5))
    p.end()
    return QIcon(pix)
