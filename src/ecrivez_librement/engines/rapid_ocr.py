"""Pure-CPU millisecond offline OCR backend powered by rapidocr-onnxruntime."""

from __future__ import annotations

import io
import threading
import time

from PIL import Image

from .base import MODE_MULTILINGUAL, RecognitionResult, RecognizerBackend

_ENGINE_LOCK = threading.Lock()
_CACHED_ENGINE = None


def _get_rapidocr_engine():
    global _CACHED_ENGINE
    with _ENGINE_LOCK:
        if _CACHED_ENGINE is not None:
            return _CACHED_ENGINE
        try:
            from rapidocr_onnxruntime import RapidOCR
        except ImportError as exc:
            raise RuntimeError(
                "未安装 rapidocr-onnxruntime，请先在项目虚拟环境中执行：pip install rapidocr-onnxruntime"
            ) from exc
        _CACHED_ENGINE = RapidOCR(use_cls=False)
        return _CACHED_ENGINE


def _sort_and_join_ocr_results(items: list) -> str:
    """Sort RapidOCR [(box, text, score), ...] in natural reading order and join cleanly."""
    if not items:
        return ""

    enriched: list[tuple[float, float, float, str]] = []
    for entry in items:
        if not entry or len(entry) < 2:
            continue
        box, txt = entry[0], str(entry[1] or "").strip()
        if not txt:
            continue
        try:
            ys = [float(pt[1]) for pt in box]
            xs = [float(pt[0]) for pt in box]
            cy = (min(ys) + max(ys)) * 0.5
            h = max(10.0, max(ys) - min(ys))
            left_x = min(xs)
        except Exception:
            cy, h, left_x = 0.0, 20.0, 0.0
        enriched.append((cy, left_x, h, txt))

    if not enriched:
        return ""

    # Group into horizontal lines when vertical centers are within ~0.6 * line height
    enriched.sort(key=lambda item: (item[0], item[1]))
    lines: list[list[tuple[float, float, float, str]]] = []
    for item in enriched:
        if not lines:
            lines.append([item])
            continue
        ref_cy = sum(x[0] for x in lines[-1]) / len(lines[-1])
        ref_h = max(x[2] for x in lines[-1])
        if abs(item[0] - ref_cy) <= max(14.0, ref_h * 0.65):
            lines[-1].append(item)
        else:
            lines.append([item])

    out_lines: list[str] = []
    for line in lines:
        line.sort(key=lambda item: item[1])
        joined = ""
        for _cy, _x, _h, seg in line:
            if not joined:
                joined = seg
            elif joined[-1].isascii() and joined[-1].isalnum() and seg[0].isascii() and seg[0].isalnum():
                joined += " " + seg
            else:
                joined += seg
        out_lines.append(joined)
    return "\n".join(out_lines).strip()


class RapidOCRBackend(RecognizerBackend):
    """Lightweight offline CPU OCR engine (no GPU/VLM server required)."""

    def recognize(
        self,
        image_png: bytes,
        mode: str = MODE_MULTILINGUAL,
        languages_hint: str = "",
        context_text: str = "",
        math_wrap: str = "inline",
    ) -> RecognitionResult:
        import numpy as np

        engine = _get_rapidocr_engine()
        img = Image.open(io.BytesIO(image_png)).convert("RGB")
        arr = np.array(img)

        t0 = time.perf_counter()
        result, _elapse = engine(arr)
        latency_ms = (time.perf_counter() - t0) * 1000.0

        text = _sort_and_join_ocr_results(result or [])
        return RecognitionResult(
            text=text,
            raw_text=text,
            latency_ms=latency_ms,
            model="RapidOCR (ONNX CPU)",
        )

    def test_connection(self) -> tuple[bool, str]:
        try:
            import numpy as np

            t0 = time.perf_counter()
            engine = _get_rapidocr_engine()
            probe = np.full((64, 160, 3), 255, dtype=np.uint8)
            engine(probe)
            ms = (time.perf_counter() - t0) * 1000.0
            return True, f"RapidOCR 本地 ONNX 引擎就绪 (纯 CPU 离线，耗时 {ms:.0f}ms)"
        except Exception as exc:
            return False, str(exc)
