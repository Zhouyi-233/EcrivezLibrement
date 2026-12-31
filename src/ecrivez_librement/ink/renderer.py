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
    """Render vector strokes to a smooth, anti-aliased dark-on-white PNG for vision models.

    Uses quadratic Bezier smoothing (matching InkSurface), proportional stroke scaling,
    and balanced breathing margins so isolated lowercase cursive letters (like 'u', 'i', 'e')
    keep natural roundness instead of turning into spiky thin zig-zags.
    """
    bbox = union_bbox(strokes)
    if bbox is None:
        raise ValueError("Cannot render empty stroke list.")

    min_x, min_y, max_x, max_y = bbox
    raw_w = max(max_x - min_x, 12.0)
    raw_h = max(max_y - min_y, 12.0)

    # Gentle scale with generous breathing room so small lowercase cursive keeps natural proportion
    scale = 1.0
    if raw_h < 90.0:
        scale = min(2.2, 90.0 / raw_h)
    eff_pad = max(padding, int(round(raw_h * scale * 0.34)))
    est_w = raw_w * scale + 2 * eff_pad
    est_h = raw_h * scale + 2 * eff_pad
    longest = max(est_w, est_h)
    if longest > max_side:
        scale *= (max_side - 2 * eff_pad) / max(raw_w * scale, raw_h * scale)

    out_w = max(96, int(math.ceil(raw_w * scale + 2 * eff_pad)))
    out_h = max(96, int(math.ceil(raw_h * scale + 2 * eff_pad)))

    ss = max(1, supersample)
    canvas_w = out_w * ss
    canvas_h = out_h * ss

    img = Image.new("RGB", (canvas_w, canvas_h), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    ink_rgb = (15, 18, 25)
    offset_x = (out_w - raw_w * scale) * 0.5 - min_x * scale
    offset_y = (out_h - raw_h * scale) * 0.5 - min_y * scale
    # Scale stroke thickness gently with zoom so enlarged small letters don't turn razor-thin
    w_scale = scale ** 0.72

    for stroke in strokes:
        raw_pts = stroke.points
        if not raw_pts:
            continue
        pts = [
            ((p.x * scale + offset_x) * ss, (p.y * scale + offset_y) * ss, p.pressure)
            for p in raw_pts
        ]
        if len(pts) == 1:
            cx, cy, pr = pts[0]
            r = max(2.6 * ss, base_stroke_width * w_scale * (0.62 + 0.68 * pr) * 0.62 * ss)
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=ink_rgb)
            continue

        # Quadratic Bezier subdivision so cursive cups/loops stay smooth and round
        dense = [pts[0]]
        if len(pts) >= 3:
            for i in range(1, len(pts) - 1):
                p_prev, p_cur, p_next = pts[i - 1], pts[i], pts[i + 1]
                m0 = (
                    (p_prev[0] + p_cur[0]) * 0.5,
                    (p_prev[1] + p_cur[1]) * 0.5,
                    0.5 * (p_prev[2] + p_cur[2]),
                )
                m1 = (
                    (p_cur[0] + p_next[0]) * 0.5,
                    (p_cur[1] + p_next[1]) * 0.5,
                    0.5 * (p_cur[2] + p_next[2]),
                )
                if i == 1:
                    dense.append(m0)
                for k in range(1, 5):
                    t = k / 4.0
                    omt = 1.0 - t
                    qx = omt * omt * m0[0] + 2.0 * omt * t * p_cur[0] + t * t * m1[0]
                    qy = omt * omt * m0[1] + 2.0 * omt * t * p_cur[1] + t * t * m1[1]
                    qp = omt * m0[2] + t * m1[2]
                    dense.append((qx, qy, qp))
        dense.append(pts[-1])

        for i in range(len(dense) - 1):
            x0, y0, p0 = dense[i]
            x1, y1, p1 = dense[i + 1]
            avg_pressure = 0.5 * (p0 + p1)
            width = max(
                2,
                int(round(base_stroke_width * w_scale * (0.55 + 0.75 * avg_pressure) * ss)),
            )
            draw.line((x0, y0, x1, y1), fill=ink_rgb, width=width)
            r = width * 0.5
            draw.ellipse((x0 - r, y0 - r, x0 + r, y0 + r), fill=ink_rgb)
            if i == len(dense) - 2:
                draw.ellipse((x1 - r, y1 - r, x1 + r, y1 + r), fill=ink_rgb)

    if ss > 1:
        img = img.resize((out_w, out_h), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def png_bytes_to_data_url(png_bytes: bytes) -> str:
    b64 = base64.b64encode(png_bytes).decode("ascii")
    return f"data:image/png;base64,{b64}"
