"""Non-activating floating ink canvas and async recognition controller."""

from __future__ import annotations

import ctypes
import sys
import time
from collections import deque
from copy import deepcopy

from PySide6.QtCore import QPoint, QPointF, QRect, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPainterPath, QPen, QTabletEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME
from ..config import AppConfig, save_config
from ..engines.base import MODE_MATH_LATEX, MODE_MULTILINGUAL, RecognitionResult
from ..engines.openai_vlm import OpenAICompatibleVLMBackend
from ..ink.renderer import render_strokes_to_png
from ..ink.stroke import Stroke, StrokeHistory
from ..platform.win32_input import (
    IS_WINDOWS,
    MA_NOACTIVATE,
    MOD_ALT,
    MOD_NOREPEAT,
    MOD_SHIFT,
    VK_SPACE,
    WM_HOTKEY,
    WM_MOUSEACTIVATE,
    apply_no_activate,
    inject_text,
    register_global_hotkey,
    send_backspaces,
    unregister_global_hotkey,
)
from .settings import SettingsDialog

if IS_WINDOWS:
    from ctypes import wintypes

HOTKEY_TOGGLE_ID = 1001


class _RecognizeWorker(QThread):
    succeeded = Signal(object, object)  # (RecognitionResult, list[Stroke])
    failed = Signal(str, object)  # (error_msg, list[Stroke])

    def __init__(
        self,
        config: AppConfig,
        strokes: list[Stroke],
        mode: str,
        context_text: str,
    ) -> None:
        super().__init__()
        self._config = deepcopy(config)
        self._strokes = strokes
        self._mode = mode
        self._context_text = context_text

    def run(self) -> None:
        try:
            png_bytes = render_strokes_to_png(
                self._strokes,
                base_stroke_width=self._config.stroke_width,
            )
            backend = OpenAICompatibleVLMBackend(self._config)
            result = backend.recognize(
                image_png=png_bytes,
                mode=self._mode,
                languages_hint=self._config.languages_hint,
                context_text=self._context_text,
                math_wrap=self._config.math_wrap,
            )
            self.succeeded.emit(result, self._strokes)
        except Exception as exc:
            self.failed.emit(str(exc), self._strokes)


class InkSurface(QWidget):
    """Pressure-aware writing surface supporting both stylus (QTabletEvent) and mouse."""

    stroke_started = Signal()
    stroke_finished = Signal()
    quick_submit_requested = Signal()

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.history = StrokeHistory()
        self._current_stroke: Stroke | None = None
        self._tablet_active = False
        self._mouse_active = False

        self.setAttribute(Qt.WidgetAttribute.WA_TabletTracking, True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def has_ink(self) -> bool:
        return self.history.has_ink() or (
            self._current_stroke is not None and not self._current_stroke.is_empty()
        )

    def clear_ink(self) -> None:
        self._current_stroke = None
        self.history.clear()
        self.update()

    def undo_stroke(self) -> bool:
        changed = self.history.undo()
        if changed:
            self.update()
        return changed

    def snapshot_and_clear(self) -> list[Stroke]:
        if self._current_stroke is not None and not self._current_stroke.is_empty():
            self.history.add_stroke(self._current_stroke)
            self._current_stroke = None
        snap = self.history.snapshot_and_clear()
        self.update()
        return snap

    def restore_strokes_if_empty(self, strokes: list[Stroke]) -> None:
        if not self.has_ink() and strokes:
            self.history.strokes = [Stroke(points=list(s.points)) for s in strokes]
            self.update()

    def restore_last_submitted(self) -> bool:
        ok = self.history.restore_last_submitted()
        if ok:
            self.update()
        return ok

    # --- Tablet input (Wacom / Surface Pen / Huion / XP-Pen) ---
    def tabletEvent(self, event: QTabletEvent) -> None:
        etype = event.type()
        pos = event.position()
        pressure = max(0.08, float(event.pressure()))

        if etype == QTabletEvent.Type.TabletPress:
            if event.button() == Qt.MouseButton.RightButton and self.config.right_click_submit:
                event.accept()
                if self.has_ink():
                    self.quick_submit_requested.emit()
                return
            self._tablet_active = True
            self._current_stroke = Stroke()
            self._current_stroke.add_point(pos.x(), pos.y(), time.monotonic(), pressure)
            self.stroke_started.emit()
            self.update()
            event.accept()
        elif etype == QTabletEvent.Type.TabletMove and self._tablet_active:
            if self._current_stroke is not None:
                self._current_stroke.add_point(pos.x(), pos.y(), time.monotonic(), pressure)
                self.update()
            event.accept()
        elif etype == QTabletEvent.Type.TabletRelease and self._tablet_active:
            self._tablet_active = False
            if self._current_stroke is not None:
                self._current_stroke.add_point(pos.x(), pos.y(), time.monotonic(), pressure)
                self.history.add_stroke(self._current_stroke)
                self._current_stroke = None
                self.update()
                self.stroke_finished.emit()
            event.accept()
        else:
            event.ignore()

    # --- Mouse input fallback (guarded against synthesized tablet mouse events) ---
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._tablet_active:
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton and self.config.right_click_submit:
            event.accept()
            if self.has_ink():
                self.quick_submit_requested.emit()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._mouse_active = True
            pos = event.position()
            self._current_stroke = Stroke()
            self._current_stroke.add_point(pos.x(), pos.y(), time.monotonic(), 0.55)
            self.stroke_started.emit()
            self.update()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._tablet_active or not self._mouse_active:
            return
        if self._current_stroke is not None:
            pos = event.position()
            self._current_stroke.add_point(pos.x(), pos.y(), time.monotonic(), 0.55)
            self.update()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._tablet_active or not self._mouse_active:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._mouse_active = False
            if self._current_stroke is not None:
                pos = event.position()
                self._current_stroke.add_point(pos.x(), pos.y(), time.monotonic(), 0.55)
                self.history.add_stroke(self._current_stroke)
                self._current_stroke = None
                self.update()
                self.stroke_finished.emit()
            event.accept()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = self.rect()
        # Subtle notebook guide lines
        guide_pen = QPen(QColor(148, 163, 184, 55), 1, Qt.PenStyle.DashLine)
        painter.setPen(guide_pen)
        step = 56
        y = step
        while y < rect.height() - 12:
            painter.drawLine(14, y, rect.width() - 14, y)
            y += step

        # Empty placeholder hint
        if not self.has_ink():
            painter.setPen(QColor(148, 163, 184, 175))
            font = QFont("Microsoft YaHei UI", 10)
            painter.setFont(font)
            hint = (
                "在此自由书写中文 / 法语草体 / 英文…"
                if self.config.mode == MODE_MULTILINGUAL
                else "在此手写数学公式（自动转 LaTeX 上屏）…"
            )
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, hint)

        ink_color = QColor(self.config.ink_color)
        base_w = float(self.config.stroke_width)
        all_strokes = list(self.history.strokes)
        if self._current_stroke is not None:
            all_strokes.append(self._current_stroke)

        for stroke in all_strokes:
            pts = stroke.points
            if not pts:
                continue
            if len(pts) == 1:
                p0 = pts[0]
                r = max(1.5, base_w * (0.55 + 0.75 * p0.pressure) * 0.5)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(ink_color)
                painter.drawEllipse(QPointF(p0.x, p0.y), r, r)
                continue

            for i in range(len(pts) - 1):
                p0 = pts[i]
                p1 = pts[i + 1]
                avg_p = 0.5 * (p0.pressure + p1.pressure)
                w = max(1.4, base_w * (0.55 + 0.75 * avg_p))
                pen = QPen(
                    ink_color,
                    w,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
                painter.setPen(pen)
                if i > 0 and i < len(pts) - 1:
                    prev = pts[i - 1]
                    mid0 = QPointF((prev.x + p0.x) * 0.5, (prev.y + p0.y) * 0.5)
                    mid1 = QPointF((p0.x + p1.x) * 0.5, (p0.y + p1.y) * 0.5)
                    path = QPainterPath(mid0)
                    path.quadTo(QPointF(p0.x, p0.y), mid1)
                    painter.drawPath(path)
                else:
                    painter.drawLine(QPointF(p0.x, p0.y), QPointF(p1.x, p1.y))


class FloatingInkWindow(QWidget):
    """Frameless, always-on-top, non-activating floating ink input pad."""

    def __init__(self, config: AppConfig) -> None:
        super().__init__(None)
        self.config = config
        self._drag_offset: QPoint | None = None
        self._resizing = False
        self._resize_start_pos: QPoint | None = None
        self._resize_start_size = None

        self._active_workers: list[_RecognizeWorker] = []
        self._pending_jobs = 0
        self._last_committed_text = ""
        self._context_buffer: deque[str] = deque(maxlen=60)
        self._last_commit_ts = 0.0
        self._hotkey_registered = False

        self.setWindowTitle(APP_NAME)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMinimumSize(420, 170)

        self.debounce_timer = QTimer(self)
        self.debounce_timer.setSingleShot(True)
        self.debounce_timer.timeout.connect(self.trigger_recognition)

        self._build_ui()
        self._restore_geometry()
        self._apply_config_to_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(0)

        self.card = QWidget(self)
        self.card.setObjectName("InkCard")
        self.card.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(10, 6, 10, 6)
        card_layout.setSpacing(4)

        # --- Top floating toolbar ---
        top = QHBoxLayout()
        top.setSpacing(6)

        self.drag_handle = QLabel(f"⋮⋮ {APP_NAME}")
        self.drag_handle.setCursor(Qt.CursorShape.SizeAllCursor)
        self.drag_handle.setStyleSheet(
            "color: #334155; font-weight: 600; font-size: 12px; padding: 2px 6px;"
        )
        self.drag_handle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        top.addWidget(self.drag_handle)

        self.mode_btn = self._make_btn("多语狂草", "切换模式：多语狂草 / LaTeX 公式")
        self.mode_btn.clicked.connect(self.toggle_mode)
        top.addWidget(self.mode_btn)

        top.addStretch()

        self.submit_btn = self._make_btn("提交", "立即识别当前笔迹并上屏 (也可右键/笔侧键)")
        self.submit_btn.clicked.connect(self.trigger_recognition)
        top.addWidget(self.submit_btn)

        self.undo_btn = self._make_btn("撤销", "撤销上一笔")
        self.undo_btn.clicked.connect(self._on_undo_stroke)
        top.addWidget(self.undo_btn)

        self.clear_btn = self._make_btn("清空", "清空当前画布")
        self.clear_btn.clicked.connect(self._on_clear)
        top.addWidget(self.clear_btn)

        self.rollback_btn = self._make_btn("撤回上屏", "删除刚刚上屏的错字并恢复笔迹")
        self.rollback_btn.setEnabled(False)
        self.rollback_btn.clicked.connect(self._on_rollback_commit)
        top.addWidget(self.rollback_btn)

        self.settings_btn = self._make_btn("⚙", "打开引擎与偏好设置")
        self.settings_btn.setFixedWidth(28)
        self.settings_btn.clicked.connect(self.open_settings)
        top.addWidget(self.settings_btn)

        self.hide_btn = self._make_btn("—", "隐藏到系统托盘 (Alt+Shift+Space 呼出)")
        self.hide_btn.setFixedWidth(26)
        self.hide_btn.clicked.connect(self.hide)
        top.addWidget(self.hide_btn)

        card_layout.addLayout(top)

        # --- Ink Surface ---
        self.surface = InkSurface(self.config, self.card)
        self.surface.stroke_started.connect(self._on_stroke_started)
        self.surface.stroke_finished.connect(self._on_stroke_finished)
        self.surface.quick_submit_requested.connect(self.trigger_recognition)
        card_layout.addWidget(self.surface, stretch=1)

        # --- Bottom status strip ---
        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self.status_label = QLabel("就绪 · 写字不抢焦点 · Alt+Shift+Space 显隐")
        self.status_label.setStyleSheet("color: #64748B; font-size: 11px;")
        self.status_label.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bottom.addWidget(self.status_label, stretch=1)

        self.resize_grip = QLabel("◢")
        self.resize_grip.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self.resize_grip.setStyleSheet("color: #94A3B8; font-size: 11px; padding-left: 4px;")
        self.resize_grip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bottom.addWidget(self.resize_grip)

        card_layout.addLayout(bottom)
        outer.addWidget(self.card)

        self._update_card_style(busy=False)

    def _make_btn(self, text: str, tooltip: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setToolTip(tooltip)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(
            """
            QPushButton {
                background-color: rgba(241, 245, 249, 220);
                color: #1E293B;
                border: 1px solid rgba(203, 213, 225, 210);
                border-radius: 6px;
                padding: 3px 8px;
                font-size: 11px;
                font-family: "Microsoft YaHei UI";
            }
            QPushButton:hover {
                background-color: rgba(226, 232, 240, 240);
                border-color: #94A3B8;
            }
            QPushButton:pressed {
                background-color: rgba(203, 213, 225, 255);
            }
            QPushButton:disabled {
                color: #94A3B8;
                background-color: rgba(248, 250, 252, 160);
            }
            """
        )
        return btn

    def _update_card_style(self, busy: bool) -> None:
        alpha = max(140, min(255, int(round(self.config.canvas_opacity * 255))))
        border = "#38BDF8" if busy else "rgba(148, 163, 184, 180)"
        bw = "2px" if busy else "1px"
        self.card.setStyleSheet(
            f"""
            QWidget#InkCard {{
                background-color: rgba(255, 255, 255, {alpha});
                border: {bw} solid {border};
                border-radius: 12px;
            }}
            """
        )

    def _restore_geometry(self) -> None:
        self.resize(max(420, self.config.canvas_width), max(170, self.config.canvas_height))
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            if self.config.canvas_x >= 0 and self.config.canvas_y >= 0:
                x = min(max(avail.left(), self.config.canvas_x), avail.right() - 120)
                y = min(max(avail.top(), self.config.canvas_y), avail.bottom() - 80)
                self.move(x, y)
            else:
                x = avail.left() + (avail.width() - self.width()) // 2
                y = avail.bottom() - self.height() - 48
                self.move(x, y)

    def _apply_config_to_ui(self) -> None:
        self.surface.config = self.config
        if self.config.mode == MODE_MATH_LATEX:
            self.mode_btn.setText("LaTeX 公式")
            self.mode_btn.setStyleSheet(
                self.mode_btn.styleSheet()
                + "QPushButton { background-color: #DBEAFE; color: #1D4ED8; border-color: #93C5FD; }"
            )
        else:
            self.mode_btn.setText("多语狂草")
            self.mode_btn.setStyleSheet(
                """
                QPushButton {
                    background-color: #ECFDF5;
                    color: #047857;
                    border: 1px solid #A7F3D0;
                    border-radius: 6px;
                    padding: 3px 8px;
                    font-size: 11px;
                    font-family: "Microsoft YaHei UI";
                }
                QPushButton:hover { background-color: #D1FAE5; }
                """
            )
        self._update_card_style(busy=self._pending_jobs > 0)
        self.surface.update()

        if not self.config.api_base_url or not self.config.model:
            self._set_status("首次使用请点击右上角 ⚙ 配置本地 Ollama 或云端 API Key", color="#D97706")

    def _set_status(self, text: str, color: str = "#64748B") -> None:
        self.status_label.setStyleSheet(f"color: {color}; font-size: 11px;")
        self.status_label.setText(text)

    # --- Win32 non-activating + global hotkey integration ---
    def showEvent(self, event) -> None:
        super().showEvent(event)
        hwnd = int(self.winId())
        apply_no_activate(hwnd)
        if not self._hotkey_registered:
            self._hotkey_registered = register_global_hotkey(
                hwnd, HOTKEY_TOGGLE_ID, MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, VK_SPACE
            )

    def nativeEvent(self, eventType, message):
        if IS_WINDOWS:
            try:
                msg = ctypes.cast(int(message), ctypes.POINTER(wintypes.MSG)).contents
                if msg.message == WM_MOUSEACTIVATE:
                    return True, MA_NOACTIVATE
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_TOGGLE_ID:
                    self.toggle_visibility()
                    return True, 0
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def toggle_visibility(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.show()
            apply_no_activate(int(self.winId()))

    # --- Dragging & resizing without stealing focus ---
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            grip_rect = QRect(self.width() - 28, self.height() - 28, 28, 28)
            if grip_rect.contains(pos):
                self._resizing = True
                self._resize_start_pos = event.globalPosition().toPoint()
                self._resize_start_size = self.size()
                event.accept()
                return
            if pos.y() <= 46:
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._resizing and self._resize_start_pos is not None and self._resize_start_size is not None:
            delta = event.globalPosition().toPoint() - self._resize_start_pos
            self.resize(
                max(self.minimumWidth(), self._resize_start_size.width() + delta.x()),
                max(self.minimumHeight(), self._resize_start_size.height() + delta.y()),
            )
            event.accept()
            return
        if self._drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._resizing or self._drag_offset is not None:
            self._resizing = False
            self._drag_offset = None
            self.save_window_state()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def save_window_state(self) -> None:
        self.config.canvas_width = self.width()
        self.config.canvas_height = self.height()
        self.config.canvas_x = self.x()
        self.config.canvas_y = self.y()
        save_config(self.config)

    # --- Ink lifecycle & async VLM recognition ---
    def _on_stroke_started(self) -> None:
        self.debounce_timer.stop()
        self._set_status("书写中...", color="#2563EB")

    def _on_stroke_finished(self) -> None:
        if self.config.auto_commit:
            self.debounce_timer.start(max(250, int(self.config.debounce_ms)))
            self._set_status(
                f"停笔 {self.config.debounce_ms}ms 后自动上屏（右键/点击「提交」可立即识别）",
                color="#64748B",
            )
        else:
            self._set_status("点击「提交」或右键/笔侧键识别上屏", color="#64748B")

    def _on_undo_stroke(self) -> None:
        self.debounce_timer.stop()
        if self.surface.undo_stroke():
            self._set_status("已撤销上一笔", color="#64748B")
            if self.surface.has_ink() and self.config.auto_commit:
                self.debounce_timer.start(max(250, int(self.config.debounce_ms)))

    def _on_clear(self) -> None:
        self.debounce_timer.stop()
        self.surface.clear_ink()
        self._set_status("画布已清空", color="#64748B")

    def toggle_mode(self) -> None:
        self.config.mode = (
            MODE_MATH_LATEX if self.config.mode == MODE_MULTILINGUAL else MODE_MULTILINGUAL
        )
        save_config(self.config)
        self._apply_config_to_ui()
        label = "LaTeX 公式模式" if self.config.mode == MODE_MATH_LATEX else "多语狂草模式"
        self._set_status(f"已切换至：{label}", color="#0F766E")

    def _current_context(self) -> str:
        if not self.config.context_enabled:
            return ""
        if time.monotonic() - self._last_commit_ts > 45.0:
            self._context_buffer.clear()
            return ""
        return "".join(self._context_buffer)

    def trigger_recognition(self) -> None:
        self.debounce_timer.stop()
        if not self.surface.has_ink():
            return

        snapshot = self.surface.snapshot_and_clear()
        if not snapshot:
            return

        self._pending_jobs += 1
        self._update_card_style(busy=True)
        self._set_status(f"正在识别 ({self.config.model or '未配置模型'})… 可继续写下一句", color="#0284C7")

        worker = _RecognizeWorker(
            config=self.config,
            strokes=snapshot,
            mode=self.config.mode,
            context_text=self._current_context(),
        )
        worker.succeeded.connect(self._on_recognition_succeeded)
        worker.failed.connect(self._on_recognition_failed)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        self._active_workers.append(worker)
        worker.start()

    def _cleanup_worker(self, worker: _RecognizeWorker) -> None:
        if worker in self._active_workers:
            self._active_workers.remove(worker)
        self._pending_jobs = max(0, self._pending_jobs - 1)
        self._update_card_style(busy=self._pending_jobs > 0)

    def _on_recognition_succeeded(self, result: RecognitionResult, strokes: list[Stroke]) -> None:
        text = result.text
        if not text:
            self._set_status("未识别到有效文字（可点击「撤回上屏」或重写）", color="#D97706")
            return

        ok = inject_text(text, strategy=self.config.inject_strategy)
        self._last_committed_text = text
        self._last_commit_ts = time.monotonic()
        for ch in text:
            self._context_buffer.append(ch)
        self.rollback_btn.setEnabled(True)

        preview = text.replace("\n", " ↵ ")
        if len(preview) > 32:
            preview = preview[:32] + "…"
        if ok:
            self._set_status(f"✓ 已上屏 ({result.latency_ms:.0f}ms)：{preview}", color="#059669")
        else:
            self._set_status(f"⚠ 识别完成但注入失败：{preview}", color="#DC2626")

    def _on_recognition_failed(self, err_msg: str, strokes: list[Stroke]) -> None:
        self.surface.restore_strokes_if_empty(strokes)
        self._set_status(f"✗ {err_msg}", color="#DC2626")

    def _on_rollback_commit(self) -> None:
        if not self._last_committed_text:
            return
        count = len(self._last_committed_text)
        send_backspaces(count)
        for _ in range(min(count, len(self._context_buffer))):
            self._context_buffer.pop()
        self._last_committed_text = ""
        self.rollback_btn.setEnabled(False)
        self.surface.restore_last_submitted()
        self._set_status(f"已撤回 {count} 个字符并还原笔迹", color="#7C3AED")

    def open_settings(self) -> None:
        self.debounce_timer.stop()
        dlg = SettingsDialog(self.config, parent=None)
        if dlg.exec():
            self.config = dlg.result_config()
            save_config(self.config)
            self._apply_config_to_ui()
            self._set_status(f"配置已保存（模型：{self.config.model}）", color="#059669")

    def cleanup(self) -> None:
        self.save_window_state()
        if self._hotkey_registered:
            unregister_global_hotkey(int(self.winId()), HOTKEY_TOGGLE_ID)
            self._hotkey_registered = False
