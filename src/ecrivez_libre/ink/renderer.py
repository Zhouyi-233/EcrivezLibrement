"""Tight-crop high-contrast PNG renderer for vision models."""

from __future__ import annotations

import base64
import io
import math

from PIL import Image, ImageDraw

from .stroke import Stroke, union_bbox


def render_strokes_to_png(
    strokes: list[Stroke],
    padding: int = 26,
    target_min_height: int = 160,
    max_side: int = 1024,
    base_stroke_width: float = 4.0,
    supersample: int = 2,
) -> bytes:
    """Render vector strokes to a tightly cropped, anti-aliased dark-on-white PNG.

    Using 2x supersampling + LANCZOS downsampling produces crisp cursive lines
    while keeping visual token usage small for local and cloud VLMs.
    """
    bbox = union_bbox(strokes)
    if bbox is None:
        raise ValueError("Cannot render empty stroke list.")

    min_x, min_y, max_x, max_y = bbox
    raw_w = max(max_x - min_x, 12.0)
    raw_h = max(max_y - min_y, 12.0)

    # Compute gentle scale so tiny cursive gets enlarged and huge drawings stay compact
    scale = 1.0
    if raw_h + 2 * padding < target_min_height:
        scale = min(2.5, (target_min_height - 2 * padding) / raw_h)
    est_w = raw_w * scale + 2 * padding
    est_h = raw_h * scale + 2 * padding
    longest = max(est_w, est_h)
    if longest > max_side:
        scale *= (max_side - 2 * padding) / max(raw_w * scale, raw_h * scale)

    out_w = max(64, int(math.ceil(raw_w * scale + 2 * padding)))
    out_h = max(64, int(math.ceil(raw_h * scale + 2 * padding)))

    ss = max(1, supersample)
    canvas_w = out_w * ss
    canvas_h = out_h * ss

    img = Image.new("RGB", (canvas_w, canvas_h), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    ink_rgb = (15, 18, 25)
    offset_x = padding - min_x * scale
    offset_y = padding - min_y * scale

    for stroke in strokes:
        pts = stroke.points
        if not pts:
            continue
        if len(pts) == 1:
            p = pts[0]
            cx = (p.x * scale + offset_x) * ss
            cy = (p.y * scale + offset_y) * ss
            r = max(1.5, base_stroke_width * (0.55 + 0.75 * p.pressure) * 0.5 * ss)
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=ink_rgb)
            continue

        for i in range(len(pts) - 1):
            p0 = pts[i]
            p1 = pts[i + 1]
            x0 = (p0.x * scale + offset_x) * ss
            y0 = (p0.y * scale + offset_y) * ss
            x1 = (p1.x * scale + offset_x) * ss
            y1 = (p1.y * scale + offset_y) * ss
            avg_pressure = 0.5 * (p0.pressure + p1.pressure)
            width = max(2, int(round(base_stroke_width * (0.55 + 0.75 * avg_pressure) * ss)))
            draw.line((x0, y0, x1, y1), fill=ink_rgb, width=width)
            r = width * 0.5
            draw.ellipse((x0 - r, y0 - r, x0 + r, y0 + r), fill=ink_rgb)
            if i == len(pts) - 2:
                draw.ellipse((x1 - r, y1 - r, x1 + r, y1 + r), fill=ink_rgb)

    if ss > 1:
        img = img.resize((out_w, out_h), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def png_bytes_to_data_url(png_bytes: bytes) -> str:
    b64 = base64.b64encode(png_bytes).decode("ascii")
    return f"data:image/png;base64,{b64}"
