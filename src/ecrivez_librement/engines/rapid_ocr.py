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
        # Lower text_score & box_thresh for clean handwriting (PP-OCRv4 scores hand-drawn strokes ~0.25-0.85)
        _CACHED_ENGINE = RapidOCR(use_cls=False, text_score=0.18, box_thresh=0.35)
        return _CACHED_ENGINE


def _split_handwriting_lines(gray) -> list:
    """Split a clean black-on-white handwriting crop into line strips via horizontal projection (<0.2ms).

    Avoids DBNet text-detector misses on single characters or tight-cropped handwriting strokes.
    """
    import cv2
    import numpy as np

    h, w = gray.shape
    ink_mask = gray < 235
    if not ink_mask.any():
        return []

    row_counts = ink_mask.sum(axis=1)
    active_rows = np.where(row_counts > 0)[0]
    if len(active_rows) == 0:
        return []

    # Group contiguous ink bands separated by clear whitespace gaps (>= 18px and >= 12% of total height)
    min_gap = max(18, int(round(h * 0.12)))
    bands: list[tuple[int, int]] = []
    start = int(active_rows[0])
    prev = start
    for r in active_rows[1:]:
        ri = int(r)
        if ri - prev > min_gap:
            bands.append((start, prev))
            start = ri
        prev = ri
    bands.append((start, prev))

    # Merge tiny dot bands (like the dot of 'i' / 'j' or diacritics above a letter) into their neighboring line
    merged: list[tuple[int, int]] = []
    for y0, y1 in bands:
        band_h = y1 - y0 + 1
        if merged and band_h < 18 and (y0 - merged[-1][1]) < 42:
            merged[-1] = (merged[-1][0], y1)
        elif merged and (merged[-1][1] - merged[-1][0] + 1) < 18 and (y0 - merged[-1][1]) < 42:
            merged[-1] = (merged[-1][0], y1)
        else:
            merged.append((y0, y1))

    crops = []
    for y0, y1 in merged:
        sub_mask = ink_mask[y0 : y1 + 1, :]
        xs = np.where(sub_mask.any(axis=0))[0]
        if len(xs) == 0:
            continue
        x0, x1 = int(xs[0]), int(xs[-1])
        strip = gray[y0 : y1 + 1, x0 : x1 + 1]
        sh = strip.shape[0]
        pad_y = max(8, int(round(sh * 0.14)))
        pad_x = max(12, int(round(sh * 0.22)))
        padded = cv2.copyMakeBorder(
            strip, pad_y, pad_y, pad_x, pad_x, cv2.BORDER_CONSTANT, value=255
        )
        crops.append(cv2.cvtColor(padded, cv2.COLOR_GRAY2BGR))
    return crops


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
        import cv2
        import numpy as np

        engine = _get_rapidocr_engine()
        gray = np.array(Image.open(io.BytesIO(image_png)).convert("L"))

        t0 = time.perf_counter()
        text = ""

        # Fast path: clean handwriting line projection -> direct PP-OCRv4 text_recognizer (~2-15ms!)
        # Bypasses DBNet detector which frequently drops single characters or tight handwriting crops.
        line_crops = _split_handwriting_lines(gray)
        if line_crops and hasattr(engine, "text_recognizer"):
            rec_res, _elapse = engine.text_recognizer(line_crops)
            if rec_res:
                lines: list[str] = []
                for item in rec_res:
                    if not item:
                        continue
                    txt = str(item[0] or "").strip()
                    score = float(item[1]) if len(item) > 1 else 1.0
                    if txt and score >= 0.16:
                        lines.append(txt)
                text = "\n".join(lines).strip()

        # Fallback: full det+rec with generous white margin if direct recognizer returned empty
        if not text:
            bgr = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
            padded = cv2.copyMakeBorder(bgr, 64, 64, 96, 96, cv2.BORDER_CONSTANT, value=(255, 255, 255))
            det_res, _elapse = engine(padded, use_det=True, use_cls=False, use_rec=True)
            text = _sort_and_join_ocr_results(det_res or [])

        latency_ms = (time.perf_counter() - t0) * 1000.0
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
