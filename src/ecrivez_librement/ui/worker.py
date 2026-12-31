"""Background QThread worker for ink rendering, VLM recognition, and optional debug tracing."""

from __future__ import annotations

import sys
import tempfile
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ..config import AppConfig
from ..engines.base import DIAERESIS_VISUAL_HINT, MODE_MULTILINGUAL
from ..engines.router import create_backend
from ..ink.gestures import detect_diaeresis_pairs, is_single_tiny_dot
from ..ink.renderer import render_strokes_to_png
from ..ink.stroke import Stroke


def append_debug_log(message: str, enabled: bool) -> None:
    """Append a timestamped diagnostic line to %TEMP%\\ecrivez_librement_debug.log when enabled."""
    if not enabled:
        return
    try:
        line = f"[{datetime.now().strftime('%H:%M:%S')}] {message}\n"
        log_path = Path(tempfile.gettempdir(), "ecrivez_librement_debug.log")
        if log_path.exists() and log_path.stat().st_size > 65536:
            tail = log_path.read_text(encoding="utf-8", errors="ignore").splitlines()[-80:]
            log_path.write_text("\n".join(tail) + "\n", encoding="utf-8")
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(line)
        if sys.stderr is not None:
            sys.stderr.write(line)
    except Exception:
        pass


class RecognizeWorker(QThread):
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

            append_debug_log(
                f"mode={self._mode} has_diaeresis={bool(diaeresis_pairs)} "
                f"pairs={diaeresis_pairs} latency={result.latency_ms:.0f}ms "
                f"text={result.text!r}",
                enabled=self._config.debug_logging,
            )
            self.succeeded.emit(result, self._strokes, self._was_fullscreen, self._target_candidates)
        except Exception as exc:
            self.failed.emit(str(exc), self._strokes)
