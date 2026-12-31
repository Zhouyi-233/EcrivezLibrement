"""Non-activating floating ink canvas (compact & fullscreen) and async recognition controller."""

from __future__ import annotations

import ctypes
import sys
import tempfile
import time
from collections import deque
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRect, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QMouseEvent, QPainter, QPainterPath, QPen, QTabletEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME
from ..config import AppConfig, build_languages_description, save_config
from ..engines.base import (
    DIAERESIS_VISUAL_HINT,
    MODE_MATH_LATEX,
    MODE_MULTILINGUAL,
    RecognitionResult,
)
from ..engines.router import backend_display_label, create_backend
from ..i18n import tr
from ..ink.gestures import detect_diaeresis_pairs, detect_scribble_erase, is_single_tiny_dot
from ..ink.renderer import render_strokes_to_png
from ..ink.stroke import Stroke, StrokeHistory, union_bbox
from ..platform.win32_input import (
    IS_WINDOWS,
    MA_NOACTIVATE,
    MOD_ALT,
    MOD_NOREPEAT,
    MOD_SHIFT,
    VK_F,
    VK_M,
    VK_SPACE,
    WM_ACTIVATE,
    WM_CHAR,
    WM_HOTKEY,
    WM_MOUSEACTIVATE,
    WM_SYSCHAR,
    apply_no_activate,
    clear_instance_hwnd,
    click_at,
    copy_text_to_clipboard,
    find_editable_control_point,
    get_foreground_window,
    inject_text,
    minimize_no_activate,
    register_global_hotkey,
    register_toggle_window_message,
    restore_no_activate,
    send_backspaces,
    set_foreground_window,
    unregister_global_hotkey,
    write_instance_hwnd,
)
from .icons import (
    create_close_icon,
    create_fullscreen_icon,
    create_gear_icon,
    create_hide_icon,
    create_math_icon,
)
from .settings import SettingsDialog
from .sound import play_commit_sound, warm_up_sound

if IS_WINDOWS:
    from ctypes import wintypes

HOTKEY_TOGGLE_ID = 1001
HOTKEY_FULLSCREEN_ID = 1002
HOTKEY_MODE_ID = 1003


class _RecognizeWorker(QThread):
    succeeded = Signal(object, object, bool, object)  # (result, strokes, was_fullscreen, target_candidates)
    failed = Signal(str, object)  # (error_msg, list[Stroke])

    def __init__(
        self,
        config: AppConfig,
        strokes: list[Stroke],
        mode: str,
        context_text: str,
        was_fullscreen: bool = False,
        target_candidates: list[tuple[int, int]] | None = None,
    ) -> None:
        super().__init__()
        self._config = deepcopy(config)
        self._strokes = strokes
        self._mode = mode
        self._context_text = context_text
        self._was_fullscreen = was_fullscreen
        self._target_candidates = target_candidates or []

    def run(self) -> None:
        try:
            diaeresis_pairs: list[tuple[int, int]] = []
            visual_hints: list[str] = []
            if self._mode == MODE_MULTILINGUAL:
                scripts = self._config.selected_scripts or []
                if (not scripts) or ("fr" in scripts):
                    diaeresis_pairs = detect_diaeresis_pairs(self._strokes)
                    if diaeresis_pairs:
                        visual_hints.append(DIAERESIS_VISUAL_HINT)

            png_bytes = render_strokes_to_png(
                self._strokes,
                base_stroke_width=self._config.stroke_width,
                diaeresis_pairs=diaeresis_pairs,
            )
            if self._config.debug_logging:
                try:
                    Path(tempfile.gettempdir(), "ecrivez_librement_last_ink.png").write_bytes(png_bytes)
                except Exception:
                    pass
            backend = create_backend(self._config)
            result = backend.recognize(
                image_png=png_bytes,
                mode=self._mode,
                languages_hint=build_languages_description(self._config),
                context_text=self._context_text,
                math_wrap=self._config.math_wrap,
                selected_scripts=self._config.selected_scripts,
                visual_hints=visual_hints or None,
            )
            # Guard against VLM captioning hallucinations on an accidental single tiny pen tap
            # (keeps deliberate single-char punctuation like '.' or '。', blocks multi-word prose)
            if self._mode == MODE_MULTILINGUAL and result.text and is_single_tiny_dot(self._strokes):
                stripped_out = result.text.strip()
                if len(stripped_out) > 3 or any(ch.isspace() for ch in stripped_out):
                    result.text = ""
            if self._config.debug_logging:
                try:
                    log_line = (
                        f"[{datetime.now().strftime('%H:%M:%S')}] "
                        f"mode={self._mode} has_diaeresis={bool(diaeresis_pairs)} "
                        f"pairs={diaeresis_pairs} latency={result.latency_ms:.0f}ms "
                        f"text={result.text!r}\n"
                    )
                    log_path = Path(tempfile.gettempdir(), "ecrivez_librement_debug.log")
                    if log_path.exists() and log_path.stat().st_size > 65536:
                        tail = log_path.read_text(encoding="utf-8", errors="ignore").splitlines()[-80:]
                        log_path.write_text("\n".join(tail) + "\n", encoding="utf-8")
                    with log_path.open("a", encoding="utf-8") as fh:
                        fh.write(log_line)
                    if sys.stderr is not None:
                        sys.stderr.write(log_line)
                except Exception:
                    pass
            self.succeeded.emit(result, self._strokes, self._was_fullscreen, self._target_candidates)
        except Exception as exc:
            self.failed.emit(str(exc), self._strokes)


class InkSurface(QWidget):
    """Pressure-aware writing surface supporting both stylus (QTabletEvent) and mouse."""

    stroke_started = Signal()
    stroke_finished = Signal()
    scribble_erased = Signal(int)
    quick_submit_requested = Signal()

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.lang_override: str | None = None
        self.history = StrokeHistory()
        self.is_fullscreen = False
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

    def _finalize_stroke(self, stroke: Stroke) -> None:
        if self.config.scribble_erase and self.history.strokes:
            hit_r = max(12.0, float(self.config.stroke_width) * 2.8)
            erased_idxs = detect_scribble_erase(stroke, self.history.strokes, hit_radius=hit_r)
            if erased_idxs:
                count = self.history.erase_indices(erased_idxs)
                self.update()
                if count > 0:
                    self.scribble_erased.emit(count)
                return
        self.history.add_stroke(stroke)
        self.update()
        self.stroke_finished.emit()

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
                finished = self._current_stroke
                self._current_stroke = None
                self._finalize_stroke(finished)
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
                finished = self._current_stroke
                self._current_stroke = None
                self._finalize_stroke(finished)
            event.accept()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = self.rect()
        # Guide lines only in compact card mode so fullscreen stays crystal-clear over documents
        if not self.is_fullscreen:
            guide_pen = QPen(QColor(148, 163, 184, 55), 1, Qt.PenStyle.DashLine)
            painter.setPen(guide_pen)
            step = 56
            y = step
            while y < rect.height() - 12:
                painter.drawLine(14, y, rect.width() - 14, y)
                y += step

        # Minimalist centered placeholder matching project name
        if not self.has_ink():
            alpha = 115 if self.is_fullscreen else 165
            painter.setPen(QColor(100, 116, 139, alpha))
            font = QFont("Microsoft YaHei UI", 16 if self.is_fullscreen else 11)
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.0)
            painter.setFont(font)
            lang = self.lang_override or self.config.ui_language or "zh"
            hint = (
                tr(lang, "placeholder_multilingual")
                if self.config.mode == MODE_MULTILINGUAL
                else tr(lang, "placeholder_math")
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
    """Frameless, always-on-top, non-activating floating ink pad (compact & fullscreen)."""

    language_changed = Signal(str)
    mode_changed = Signal(str)
    quit_requested = Signal()

    def __init__(self, config: AppConfig) -> None:
        super().__init__(None)
        self.config = config
        self._ui_lang_override: str | None = None
        self._drag_offset: QPoint | None = None
        self._resizing = False
        self._resize_start_pos: QPoint | None = None
        self._resize_start_size = None

        self._is_fullscreen = False
        self._saved_normal_geometry: QRect | None = None

        self._active_workers: list[_RecognizeWorker] = []
        self._pending_jobs = 0
        self._last_committed_text = ""
        self._context_buffer: deque[str] = deque(maxlen=6)
        self._last_commit_ts = 0.0
        self._last_commit_hwnd = 0
        self._toggle_hotkey_ok = False
        self._fullscreen_hotkey_ok = False
        self._mode_hotkey_ok = False
        self._toggle_msg_id = register_toggle_window_message()
        self._last_external_hwnd = 0

        self.setWindowTitle(APP_NAME)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMinimumSize(540, 170)

        self.debounce_timer = QTimer(self)
        self.debounce_timer.setSingleShot(True)
        self.debounce_timer.timeout.connect(self.trigger_recognition)

        self._build_ui()
        self._restore_geometry()
        self._apply_config_to_ui()
        warm_up_sound(self.config)

    def _active_lang(self) -> str:
        return self._ui_lang_override or self.config.ui_language or "zh"

    def _t(self, key: str, **kwargs) -> str:
        return tr(self._active_lang(), key, **kwargs)

    def _build_ui(self) -> None:
        self.outer_layout = QVBoxLayout(self)
        self.outer_layout.setContentsMargins(6, 6, 6, 6)
        self.outer_layout.setSpacing(0)

        self.card = QWidget(self)
        self.card.setObjectName("InkCard")
        self.card.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.card_layout = QVBoxLayout(self.card)
        self.card_layout.setContentsMargins(10, 6, 10, 6)
        self.card_layout.setSpacing(4)

        # --- Top floating toolbar (wrapped in container so fullscreen gets a crisp frosted pill) ---
        self.toolbar_container = QWidget(self.card)
        self.toolbar_container.setObjectName("ToolbarPill")
        self.toolbar_container.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        top = QHBoxLayout(self.toolbar_container)
        top.setContentsMargins(6, 3, 6, 3)
        top.setSpacing(6)

        self.drag_handle = QLabel(f"⋮⋮ {APP_NAME}")
        self.drag_handle.setCursor(Qt.CursorShape.SizeAllCursor)
        self.drag_handle.setStyleSheet(
            "color: #334155; font-weight: 600; font-size: 12px; padding: 2px 4px;"
        )
        self.drag_handle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        top.addWidget(self.drag_handle)

        # Compact inline status indicator shown ONLY in fullscreen (keeps bottom edge 100% open)
        self.fs_status_label = QLabel()
        self.fs_status_label.setStyleSheet("color: #0284C7; font-size: 11px; padding-left: 6px;")
        self.fs_status_label.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.fs_status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.fs_status_label.setVisible(False)
        top.addWidget(self.fs_status_label, stretch=1)

        self._toolbar_spacer_idx = top.count()
        top.addStretch()

        self.submit_btn = self._make_btn("", "")
        self.submit_btn.clicked.connect(self.trigger_recognition)
        top.addWidget(self.submit_btn)

        self.undo_btn = self._make_btn("", "")
        self.undo_btn.clicked.connect(self._on_undo_stroke)
        top.addWidget(self.undo_btn)

        self.clear_btn = self._make_btn("", "")
        self.clear_btn.clicked.connect(self._on_clear)
        top.addWidget(self.clear_btn)

        self.rollback_btn = self._make_btn("", "")
        self.rollback_btn.setEnabled(False)
        self.rollback_btn.clicked.connect(self._on_rollback_commit)
        top.addWidget(self.rollback_btn)

        # Minimalist Sigma toggle + Settings, followed by Windows-native window controls: [—] [⛶] [×]
        self.math_btn = self._make_icon_btn(create_math_icon(active=False), "")
        self.math_btn.clicked.connect(self.toggle_mode)
        top.addWidget(self.math_btn)

        self.settings_btn = self._make_icon_btn(create_gear_icon(), "")
        self.settings_btn.clicked.connect(self.open_settings)
        top.addWidget(self.settings_btn)

        top.addSpacing(4)

        self.hide_btn = self._make_icon_btn(create_hide_icon(), "")
        self.hide_btn.clicked.connect(self.minimize_to_taskbar)
        top.addWidget(self.hide_btn)

        self.fullscreen_btn = self._make_icon_btn(create_fullscreen_icon(active=False), "")
        self.fullscreen_btn.clicked.connect(self.toggle_fullscreen)
        top.addWidget(self.fullscreen_btn)

        self.close_btn = self._make_icon_btn(create_close_icon(), "")
        self.close_btn.setStyleSheet(
            """
            QPushButton {
                background-color: rgba(241, 245, 249, 230);
                border: 1px solid rgba(203, 213, 225, 220);
                border-radius: 6px;
                padding: 0px;
            }
            QPushButton:hover {
                background-color: #FEE2E2;
                border-color: #FCA5A5;
            }
            QPushButton:pressed {
                background-color: #FECACA;
            }
            """
        )
        self.close_btn.clicked.connect(self.quit_requested.emit)
        top.addWidget(self.close_btn)

        self.card_layout.addWidget(self.toolbar_container)

        # --- Ink Surface ---
        self.surface = InkSurface(self.config, self.card)
        self.surface.stroke_started.connect(self._on_stroke_started)
        self.surface.stroke_finished.connect(self._on_stroke_finished)
        self.surface.scribble_erased.connect(self._on_scribble_erased)
        self.surface.quick_submit_requested.connect(self.trigger_recognition)
        self.card_layout.addWidget(self.surface, stretch=1)

        # --- Bottom status strip (hidden in fullscreen so bottom-edge descenders like j/g/y never clip) ---
        self.bottom_bar = QWidget(self.card)
        self.bottom_bar.setObjectName("BottomPill")
        self.bottom_bar.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bottom = QHBoxLayout(self.bottom_bar)
        bottom.setContentsMargins(6, 2, 4, 2)
        bottom.setSpacing(6)
        self.status_label = QLabel()
        self.status_label.setStyleSheet("color: #64748B; font-size: 11px;")
        self.status_label.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bottom.addWidget(self.status_label, stretch=1)

        self.resize_grip = QLabel("◢")
        self.resize_grip.setCursor(Qt.CursorShape.SizeFDiagCursor)
        self.resize_grip.setStyleSheet("color: #94A3B8; font-size: 11px; padding-left: 4px;")
        self.resize_grip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        bottom.addWidget(self.resize_grip)

        self.card_layout.addWidget(self.bottom_bar)
        self.outer_layout.addWidget(self.card)

        self._update_card_style(busy=False)

    def _make_btn(self, text: str, tooltip: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setToolTip(tooltip)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFixedHeight(25)
        btn.setStyleSheet(
            """
            QPushButton {
                background-color: rgba(241, 245, 249, 230);
                color: #1E293B;
                border: 1px solid rgba(203, 213, 225, 220);
                border-radius: 6px;
                padding: 2px 8px;
                font-size: 11px;
                font-family: "Microsoft YaHei UI";
            }
            QPushButton:hover {
                background-color: rgba(226, 232, 240, 245);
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

    def _make_icon_btn(self, icon: QIcon, tooltip: str) -> QPushButton:
        btn = QPushButton()
        btn.setIcon(icon)
        btn.setIconSize(QSize(15, 15))
        btn.setFixedSize(28, 25)
        btn.setToolTip(tooltip)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(
            """
            QPushButton {
                background-color: rgba(241, 245, 249, 230);
                border: 1px solid rgba(203, 213, 225, 220);
                border-radius: 6px;
                padding: 0px;
            }
            QPushButton:hover {
                background-color: rgba(226, 232, 240, 245);
                border-color: #94A3B8;
            }
            QPushButton:pressed {
                background-color: rgba(203, 213, 225, 255);
            }
            """
        )
        return btn

    def _update_card_style(self, busy: bool) -> None:
        if self._is_fullscreen:
            alpha = max(16, min(180, int(round(self.config.fullscreen_opacity * 255))))
            border = "#38BDF8" if busy else "rgba(56, 189, 248, 120)"
            self.card.setStyleSheet(
                f"""
                QWidget#InkCard {{
                    background-color: rgba(255, 255, 255, {alpha});
                    border: 2px solid {border};
                    border-radius: 0px;
                }}
                QWidget#ToolbarPill {{
                    background-color: rgba(255, 255, 255, 238);
                    border: 1px solid rgba(203, 213, 225, 220);
                    border-radius: 10px;
                }}
                QWidget#BottomPill {{
                    background-color: rgba(255, 255, 255, 220);
                    border: 1px solid rgba(203, 213, 225, 190);
                    border-radius: 8px;
                }}
                """
            )
        else:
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
                QWidget#ToolbarPill, QWidget#BottomPill {{
                    background-color: transparent;
                    border: none;
                }}
                """
            )

    def _restore_geometry(self) -> None:
        self.resize(max(540, self.config.canvas_width), max(170, self.config.canvas_height))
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

    def _apply_translations(self) -> None:
        self.submit_btn.setText(self._t("btn_submit"))
        self.submit_btn.setToolTip(self._t("tip_submit"))
        self.undo_btn.setText(self._t("btn_undo"))
        self.undo_btn.setToolTip(self._t("tip_undo"))
        self.clear_btn.setText(self._t("btn_clear"))
        self.clear_btn.setToolTip(self._t("tip_clear"))
        self.rollback_btn.setText(self._t("btn_rollback"))
        self.rollback_btn.setToolTip(self._t("tip_rollback"))
        self._update_math_btn_style()
        self.fullscreen_btn.setToolTip(
            self._t("tip_fullscreen_exit") if self._is_fullscreen else self._t("tip_fullscreen_enter")
        )
        self.settings_btn.setToolTip(self._t("tip_settings"))
        self.hide_btn.setToolTip(self._t("tip_hide"))
        self.close_btn.setToolTip(self._t("tip_quit"))

    def _update_math_btn_style(self) -> None:
        is_math = self.config.mode == MODE_MATH_LATEX
        self.math_btn.setIcon(create_math_icon(active=is_math))
        self.math_btn.setToolTip(self._t("tip_math_on") if is_math else self._t("tip_math_off"))
        if is_math:
            self.math_btn.setStyleSheet(
                """
                QPushButton {
                    background-color: #E0F2FE;
                    border: 1px solid #38BDF8;
                    border-radius: 6px;
                    padding: 0px;
                }
                QPushButton:hover {
                    background-color: #BAE6FD;
                    border-color: #0284C7;
                }
                QPushButton:pressed {
                    background-color: #7DD3FC;
                }
                """
            )
        else:
            self.math_btn.setStyleSheet(
                """
                QPushButton {
                    background-color: rgba(241, 245, 249, 230);
                    border: 1px solid rgba(203, 213, 225, 220);
                    border-radius: 6px;
                    padding: 0px;
                }
                QPushButton:hover {
                    background-color: #E2E8F0;
                    border-color: #94A3B8;
                }
                QPushButton:pressed {
                    background-color: #CBD5E1;
                }
                """
            )

    def _apply_config_to_ui(self) -> None:
        self.surface.config = self.config
        self.surface.lang_override = self._ui_lang_override
        self._apply_translations()
        self._update_card_style(busy=self._pending_jobs > 0)
        self.surface.update()

        if not self.config.api_base_url or not self.config.model:
            self._set_status(self._t("status_setup_hint"), color="#D97706")
        else:
            self._set_status(self._t("status_ready"), color="#64748B")

    def _on_language_preview(self, lang: str) -> None:
        """Immediately update writing bar & tray when user switches UI language in Settings."""
        self._ui_lang_override = lang
        self.surface.lang_override = lang
        self._apply_translations()
        self.surface.update()
        if not self.config.api_base_url or not self.config.model:
            self._set_status(self._t("status_setup_hint"), color="#D97706")
        elif self._is_fullscreen:
            self._set_status(self._t("status_fullscreen_on"), color="#0284C7")
        else:
            self._set_status(self._t("status_ready"), color="#64748B")
        self.language_changed.emit(lang)

    def _set_status(self, text: str, color: str = "#64748B") -> None:
        self.status_label.setStyleSheet(f"color: {color}; font-size: 11px;")
        self.status_label.setText(text)
        self.fs_status_label.setStyleSheet(f"color: {color}; font-size: 11px; padding-left: 6px;")
        self.fs_status_label.setText(text)

    # --- Fullscreen free-writing mode ---
    def _enter_fullscreen(self) -> None:
        if not self._is_fullscreen and self.isVisible() and not self.isMinimized():
            self._saved_normal_geometry = self.geometry()
        elif self._saved_normal_geometry is None:
            self._saved_normal_geometry = self.geometry()
        if not self.isVisible() or self.isMinimized():
            self.restore_from_taskbar()
        self._is_fullscreen = True
        self.surface.is_fullscreen = True
        self.outer_layout.setContentsMargins(0, 0, 0, 0)
        # Keep top bar floating neatly while bottom/left/right reach full monitor edges
        # so descenders like j/g/y/p/q near bottom chat boxes never get clipped.
        self.card_layout.setContentsMargins(0, 6, 0, 0)
        self.bottom_bar.setVisible(False)
        self.fs_status_label.setVisible(True)
        self.resize_grip.setVisible(False)
        self.drag_handle.setCursor(Qt.CursorShape.ArrowCursor)
        self.fullscreen_btn.setIcon(create_fullscreen_icon(active=True, color="#0284C7"))
        self.fullscreen_btn.setToolTip(self._t("tip_fullscreen_exit"))

        screen = QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()
        if screen is not None:
            # Use full screen.geometry() (including taskbar zone) so writing j/g/y over
            # bottom input fields has full vertical travel below the box.
            self.setGeometry(screen.geometry())
        self._update_card_style(busy=self._pending_jobs > 0)
        apply_no_activate(int(self.winId()))
        self.surface.update()
        self._set_status(self._t("status_fullscreen_on"), color="#0284C7")

    def _exit_fullscreen(self, hide_window: bool = False) -> None:
        self._is_fullscreen = False
        self.surface.is_fullscreen = False
        self.outer_layout.setContentsMargins(6, 6, 6, 6)
        self.card_layout.setContentsMargins(10, 6, 10, 6)
        self.bottom_bar.setVisible(True)
        self.fs_status_label.setVisible(False)
        self.resize_grip.setVisible(True)
        self.drag_handle.setCursor(Qt.CursorShape.SizeAllCursor)
        self.fullscreen_btn.setIcon(create_fullscreen_icon(active=False))
        self.fullscreen_btn.setToolTip(self._t("tip_fullscreen_enter"))

        if hide_window:
            self.hide()
        if self._saved_normal_geometry is not None:
            self.setGeometry(self._saved_normal_geometry)
        else:
            self._restore_geometry()
        self._update_card_style(busy=self._pending_jobs > 0)
        if not hide_window:
            if not self.isVisible():
                self.show()
            apply_no_activate(int(self.winId()))
            self.surface.update()
            self._set_status(self._t("status_fullscreen_off"), color="#64748B")

    def toggle_fullscreen(self) -> None:
        if not self.isVisible() or self.isMinimized() or not self._is_fullscreen:
            self._enter_fullscreen()
        else:
            # Always return to the compact floating pad instead of vanishing completely
            self._exit_fullscreen(hide_window=False)

    # --- Win32 non-activating + global hotkeys ---
    def showEvent(self, event) -> None:
        super().showEvent(event)
        hwnd = int(self.winId())
        apply_no_activate(hwnd)
        write_instance_hwnd(hwnd)
        if not self._toggle_hotkey_ok:
            self._toggle_hotkey_ok = register_global_hotkey(
                hwnd, HOTKEY_TOGGLE_ID, MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, VK_SPACE
            )
        if not self._fullscreen_hotkey_ok:
            self._fullscreen_hotkey_ok = register_global_hotkey(
                hwnd, HOTKEY_FULLSCREEN_ID, MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, VK_F
            )
        if not self._mode_hotkey_ok:
            self._mode_hotkey_ok = register_global_hotkey(
                hwnd, HOTKEY_MODE_ID, MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, VK_M
            )

    def nativeEvent(self, eventType, message):
        if IS_WINDOWS:
            try:
                msg = ctypes.cast(int(message), ctypes.POINTER(wintypes.MSG)).contents
                if msg.message == WM_MOUSEACTIVATE:
                    return True, MA_NOACTIVATE
                if msg.message == WM_ACTIVATE:
                    if (msg.wParam & 0xFFFF) != 0 and msg.lParam:
                        other = int(msg.lParam)
                        if other != int(self.winId()):
                            self._last_external_hwnd = other
                if msg.message in (WM_CHAR, WM_SYSCHAR):
                    # Swallow stray key chars so DefWindowProc never triggers Windows default beep
                    return True, 0
                if self._toggle_msg_id and msg.message == self._toggle_msg_id:
                    self.toggle_visibility()
                    return True, 0
                if msg.message == WM_HOTKEY:
                    if msg.wParam == HOTKEY_TOGGLE_ID:
                        self.toggle_visibility()
                        return True, 0
                    if msg.wParam == HOTKEY_FULLSCREEN_ID:
                        self.toggle_fullscreen()
                        return True, 0
                    if msg.wParam == HOTKEY_MODE_ID:
                        self.toggle_mode()
                        return True, 0
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def minimize_to_taskbar(self) -> None:
        """Minimize to the Windows taskbar without stealing focus so running status stays visible."""
        if self._is_fullscreen:
            self._exit_fullscreen(hide_window=False)
        if IS_WINDOWS:
            minimize_no_activate(int(self.winId()))
        else:
            self.showMinimized()

    def restore_from_taskbar(self) -> None:
        """Restore the floating pad from taskbar without stealing focus."""
        if not self.isVisible():
            self.show()
        if IS_WINDOWS:
            apply_no_activate(int(self.winId()))
            restore_no_activate(int(self.winId()))
        else:
            self.showNormal()

    def toggle_visibility(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.minimize_to_taskbar()
        else:
            self.restore_from_taskbar()

    # --- Dragging & resizing (disabled in fullscreen) ---
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self._is_fullscreen and event.button() == Qt.MouseButton.LeftButton:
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
        if self._is_fullscreen and self._saved_normal_geometry is not None:
            g = self._saved_normal_geometry
            self.config.canvas_width = g.width()
            self.config.canvas_height = g.height()
            self.config.canvas_x = g.x()
            self.config.canvas_y = g.y()
        elif not self._is_fullscreen:
            self.config.canvas_width = self.width()
            self.config.canvas_height = self.height()
            self.config.canvas_x = self.x()
            self.config.canvas_y = self.y()
        save_config(self.config)

    # --- Ink lifecycle & async VLM recognition ---
    def _on_stroke_started(self) -> None:
        self.debounce_timer.stop()
        self._set_status(self._t("status_writing"), color="#2563EB")

    def _on_stroke_finished(self) -> None:
        if self.config.auto_commit:
            self.debounce_timer.start(max(250, int(self.config.debounce_ms)))
            self._set_status(
                self._t("status_waiting_auto", ms=self.config.debounce_ms),
                color="#64748B",
            )
        else:
            self._set_status(self._t("status_waiting_manual"), color="#64748B")

    def _on_scribble_erased(self, count: int) -> None:
        self.debounce_timer.stop()
        self._set_status(self._t("status_scribble_erased", count=count), color="#7C3AED")
        if self.surface.has_ink() and self.config.auto_commit:
            self.debounce_timer.start(max(250, int(self.config.debounce_ms)))

    def _on_undo_stroke(self) -> None:
        self.debounce_timer.stop()
        if self.surface.undo_stroke():
            self._set_status(self._t("status_undone"), color="#64748B")
            if self.surface.has_ink() and self.config.auto_commit:
                self.debounce_timer.start(max(250, int(self.config.debounce_ms)))

    def _on_clear(self) -> None:
        self.debounce_timer.stop()
        self.surface.clear_ink()
        self._set_status(self._t("status_cleared"), color="#64748B")

    def toggle_mode(self) -> None:
        self.config.mode = (
            MODE_MATH_LATEX if self.config.mode == MODE_MULTILINGUAL else MODE_MULTILINGUAL
        )
        self._context_buffer.clear()
        save_config(self.config)
        self._apply_config_to_ui()
        self.mode_changed.emit(self.config.mode)
        label = (
            self._t("mode_math")
            if self.config.mode == MODE_MATH_LATEX
            else self._t("mode_multilingual")
        )
        self._set_status(self._t("status_mode_switched", label=label), color="#0F766E")

    def _current_context(self) -> str:
        if not self.config.context_enabled or not self._context_buffer:
            return ""
        if time.monotonic() - self._last_commit_ts > 18.0:
            self._context_buffer.clear()
            return ""
        fg = get_foreground_window()
        if self._last_commit_hwnd and fg and fg != int(self.winId()) and fg != self._last_commit_hwnd:
            self._context_buffer.clear()
            return ""
        joined = ""
        for chunk in self._context_buffer:
            if not joined:
                joined = chunk
            elif joined[-1].isascii() and chunk[0].isascii():
                joined += " " + chunk
            else:
                joined += chunk
        return joined[-30:]

    def _surface_to_physical(self, x: float, y: float) -> tuple[int, int]:
        global_pt = self.surface.mapToGlobal(QPoint(int(round(x)), int(round(y))))
        screen = QApplication.screenAt(global_pt) or QApplication.primaryScreen()
        if screen is None:
            return (global_pt.x(), global_pt.y())
        dpr = screen.devicePixelRatio()
        origin = screen.geometry().topLeft()
        phys_x = int(round(origin.x() + (global_pt.x() - origin.x()) * dpr))
        phys_y = int(round(origin.y() + (global_pt.y() - origin.y()) * dpr))
        return (phys_x, phys_y)

    def _stroke_target_candidates_physical(self, strokes: list[Stroke]) -> list[tuple[int, int]]:
        """Collect prioritized physical-pixel probe points across the ink body.

        Solves letters like 'j', 'g', 'y', 'p', 'q' or dot-first strokes where the first
        pen-down point lands slightly above/below a thin input box while the stroke body
        passes right across the editable field.
        """
        non_empty = [s for s in strokes if s.points]
        if not non_empty:
            return []

        raw_pts: list[tuple[float, float]] = []
        first = non_empty[0].points
        raw_pts.append((first[0].x, first[0].y))
        for frac in (0.5, 0.25, 0.75, 1.0):
            idx = min(len(first) - 1, int(round(frac * (len(first) - 1))))
            raw_pts.append((first[idx].x, first[idx].y))

        # Also sample the longest stroke (critical when stroke 1 is the dot of 'j'/'i')
        longest = max(non_empty, key=lambda s: len(s.points)).points
        if longest is not first:
            for frac in (0.5, 0.33, 0.67, 0.0):
                idx = min(len(longest) - 1, int(round(frac * (len(longest) - 1))))
                raw_pts.append((longest[idx].x, longest[idx].y))

        bbox = union_bbox(non_empty)
        if bbox is not None:
            min_x, min_y, max_x, max_y = bbox
            w = max(1.0, max_x - min_x)
            h = max(1.0, max_y - min_y)
            cx = (min_x + max_x) * 0.5
            cy = (min_y + max_y) * 0.5
            raw_pts.extend(
                [
                    (cx, cy),
                    (cx, min_y + 0.35 * h),
                    (cx, min_y + 0.65 * h),
                    (min_x + 0.2 * w, cy),
                    # Small vertical forgiveness around center/start for ultra-thin boxes
                    (cx, cy - 16.0),
                    (cx, cy + 16.0),
                    (first[0].x, first[0].y + 18.0),
                    (first[0].x, first[0].y - 18.0),
                ]
            )

        deduped: list[tuple[int, int]] = []
        for sx, sy in raw_pts:
            pt = self._surface_to_physical(sx, sy)
            if all(abs(pt[0] - ox) + abs(pt[1] - oy) >= 10 for ox, oy in deduped):
                deduped.append(pt)
            if len(deduped) >= 14:
                break
        return deduped

    def trigger_recognition(self) -> None:
        self.debounce_timer.stop()
        if not self.surface.has_ink():
            return

        was_fullscreen = self._is_fullscreen
        snapshot = self.surface.snapshot_and_clear()
        if not snapshot:
            return
        target_candidates = (
            self._stroke_target_candidates_physical(snapshot) if was_fullscreen else []
        )

        self._pending_jobs += 1
        self._update_card_style(busy=True)
        model_label = backend_display_label(self.config, self._t("model_unset"))
        self._set_status(self._t("status_recognizing", model=model_label), color="#0284C7")

        worker = _RecognizeWorker(
            config=self.config,
            strokes=snapshot,
            mode=self.config.mode,
            context_text=self._current_context(),
            was_fullscreen=was_fullscreen,
            target_candidates=target_candidates,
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

    def _on_recognition_succeeded(
        self,
        result: RecognitionResult,
        strokes: list[Stroke],
        was_fullscreen: bool,
        target_candidates: list[tuple[int, int]],
    ) -> None:
        text = result.text
        if not text:
            self._set_status(self._t("status_no_text"), color="#D97706")
            return

        copied_only = False
        if was_fullscreen and self._is_fullscreen:
            if self.config.fullscreen_click_to_place and target_candidates:
                # Temporarily hide overlay so UIA hit-test and click reach the underlying app cleanly
                self.hide()
                QApplication.processEvents()
                time.sleep(0.055)
                editable_pt, ct = find_editable_control_point(target_candidates)
                if editable_pt is not None:
                    click_at(editable_pt[0], editable_pt[1])
                    time.sleep(0.08)
                    ok = inject_text(text, strategy=self.config.inject_strategy)
                else:
                    # Non-editable area: copy to clipboard instead of injecting into stale focus
                    copied_only = True
                    ok = copy_text_to_clipboard(text)
                if self.config.debug_logging:
                    try:
                        log_path = Path(tempfile.gettempdir(), "ecrivez_librement_debug.log")
                        with log_path.open("a", encoding="utf-8") as fh:
                            fh.write(
                                f"[{datetime.now().strftime('%H:%M:%S')}] "
                                f"click_place first={target_candidates[0]} "
                                f"hit={editable_pt} ct={ct} copied_only={copied_only}\n"
                            )
                    except Exception:
                        pass
                if self.config.fullscreen_auto_hide:
                    # Retreat to compact floating writing pad instead of vanishing completely
                    self._exit_fullscreen(hide_window=False)
                else:
                    self.show()
                    apply_no_activate(int(self.winId()))
            else:
                if self.config.fullscreen_auto_hide:
                    # Return to compact floating pad so user keeps the pad ready without blocking screen
                    self._exit_fullscreen(hide_window=False)
                    QApplication.processEvents()
                    time.sleep(0.025)
                ok = inject_text(text, strategy=self.config.inject_strategy)
        else:
            # If our own pad somehow got focus (e.g. via taskbar click), restore user's previous editor first
            if get_foreground_window() == int(self.winId()) and self._last_external_hwnd:
                set_foreground_window(self._last_external_hwnd)
                time.sleep(0.025)
            ok = inject_text(text, strategy=self.config.inject_strategy)

        if not copied_only:
            prev_committed = self._last_committed_text
            self._last_committed_text = text
            self._last_commit_ts = time.monotonic()
            fg = get_foreground_window()
            if fg and fg != int(self.winId()):
                self._last_commit_hwnd = fg
            stripped = text.strip()
            if stripped and stripped == prev_committed.strip():
                # Break self-reinforcing retry loops (e.g. repeated misrecognition after user Backspaces)
                self._context_buffer.clear()
            elif len(stripped) >= 2:
                # Skip isolated 1-char letters (like ï/ü/p) so they never bias the next unrelated letter
                self._context_buffer.append(stripped)
            self.rollback_btn.setEnabled(True)

        preview = text.replace("\n", " ↵ ")
        if len(preview) > 32:
            preview = preview[:32] + "…"
        if ok:
            play_commit_sound(self.config)
            if self.config.mode == MODE_MATH_LATEX and self.config.math_auto_return:
                self.config.mode = MODE_MULTILINGUAL
                save_config(self.config)
                self._update_math_btn_style()
                self.surface.update()
                self.mode_changed.emit(self.config.mode)
            status_key = "status_committed_skipped_click" if copied_only else "status_committed"
            status_color = "#0284C7" if copied_only else "#059669"
            self._set_status(
                self._t(status_key, ms=f"{result.latency_ms:.0f}", preview=preview),
                color=status_color,
            )
        else:
            self._set_status(self._t("status_inject_failed", preview=preview), color="#DC2626")

    def _on_recognition_failed(self, err_msg: str, strokes: list[Stroke]) -> None:
        self.surface.restore_strokes_if_empty(strokes)
        self._set_status(f"✗ {err_msg}", color="#DC2626")

    def _on_rollback_commit(self) -> None:
        if not self._last_committed_text:
            return
        count = len(self._last_committed_text)
        send_backspaces(count)
        if self._context_buffer and self._context_buffer[-1] == self._last_committed_text.strip():
            self._context_buffer.pop()
        self._last_committed_text = ""
        self.rollback_btn.setEnabled(False)
        self.surface.restore_last_submitted()
        self._set_status(self._t("status_rolled_back", count=count), color="#7C3AED")

    def open_settings(self) -> None:
        self.debounce_timer.stop()
        prev_lang = self.config.ui_language or "zh"
        prev_fg = get_foreground_window()
        my_hwnd = int(self.winId())
        dlg = SettingsDialog(self.config, parent=None)
        dlg.language_preview_changed.connect(self._on_language_preview)
        if dlg.exec():
            self._ui_lang_override = None
            self.config = dlg.result_config()
            save_config(self.config)
            self._apply_config_to_ui()
            self.language_changed.emit(self.config.ui_language)
            self.mode_changed.emit(self.config.mode)
            self._set_status(
                self._t("status_saved", model=backend_display_label(self.config, self._t("model_unset"))),
                color="#059669",
            )
        else:
            # Revert live language preview if user cancelled
            if self._ui_lang_override is not None:
                self._ui_lang_override = None
                self.surface.lang_override = None
                self._apply_config_to_ui()
                self.language_changed.emit(prev_lang)
        # Restore focus to the user's previous editor so the next commit never sends keys to a non-editable window (which triggers Windows beep)
        if prev_fg and prev_fg != my_hwnd:
            set_foreground_window(prev_fg)

    def cleanup(self) -> None:
        self.save_window_state()
        clear_instance_hwnd()
        hwnd = int(self.winId())
        if self._toggle_hotkey_ok:
            unregister_global_hotkey(hwnd, HOTKEY_TOGGLE_ID)
            self._toggle_hotkey_ok = False
        if self._fullscreen_hotkey_ok:
            unregister_global_hotkey(hwnd, HOTKEY_FULLSCREEN_ID)
            self._fullscreen_hotkey_ok = False
        if self._mode_hotkey_ok:
            unregister_global_hotkey(hwnd, HOTKEY_MODE_ID)
            self._mode_hotkey_ok = False
