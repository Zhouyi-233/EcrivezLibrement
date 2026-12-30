"""Local zero-latency coordinate-level gesture detection (Scribble-to-Erase)."""

from __future__ import annotations

import math

from .stroke import Stroke

# 4 canonical scrub axes (horizontal, vertical, 45-deg diagonals)
_AXES: tuple[tuple[float, float], ...] = (
    (1.0, 0.0),
    (0.0, 1.0),
    (0.70710678, 0.70710678),
    (0.70710678, -0.70710678),
)


def _simplify_points(stroke: Stroke, min_step: float = 5.5) -> list[tuple[float, float]]:
    if not stroke.points:
        return []
    out: list[tuple[float, float]] = [(stroke.points[0].x, stroke.points[0].y)]
    min_step_sq = min_step * min_step
    for pt in stroke.points[1:]:
        lx, ly = out[-1]
        dx = pt.x - lx
        dy = pt.y - ly
        if dx * dx + dy * dy >= min_step_sq:
            out.append((pt.x, pt.y))
    last = stroke.points[-1]
    if out[-1] != (last.x, last.y):
        out.append((last.x, last.y))
    return out


def _path_length(pts: list[tuple[float, float]]) -> float:
    total = 0.0
    for i in range(len(pts) - 1):
        total += math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
    return total


def _axis_reversals(pts: list[tuple[float, float]], ux: float, uy: float, min_sweep: float = 12.0) -> int:
    """Count substantial back-and-forth direction reversals projected onto unit axis (ux, uy)."""
    if len(pts) < 4:
        return 0
    projs = [x * ux + y * uy for x, y in pts]
    reversals = 0
    direction = 0  # +1 increasing, -1 decreasing
    extreme = projs[0]

    for val in projs[1:]:
        delta = val - extreme
        if direction == 0:
            if abs(delta) >= min_sweep:
                direction = 1 if delta > 0 else -1
                extreme = val
        elif direction == 1:
            if val > extreme:
                extreme = val
            elif extreme - val >= min_sweep:
                reversals += 1
                direction = -1
                extreme = val
        else:
            if val < extreme:
                extreme = val
            elif val - extreme >= min_sweep:
                reversals += 1
                direction = 1
                extreme = val
    return reversals


def is_scribble_stroke(stroke: Stroke) -> bool:
    """Return True if a single stroke looks like a deliberate back-and-forth erase scribble.

    Calibrated to reject normal French cursive ('m', 'w', 'e', 's') and Chinese strokes
    ('之', '马', '乃', '弓') while reliably firing on >=4 zig-zag reversals (>=5 passes)
    with high path-density over a compact region.
    """
    pts = _simplify_points(stroke)
    if len(pts) < 6:
        return False

    bbox = stroke.bbox()
    if bbox is None:
        return False
    w = max(1.0, bbox[2] - bbox[0])
    h = max(1.0, bbox[3] - bbox[1])
    major_span = max(w, h)
    if major_span < 18.0:
        return False

    length = _path_length(pts)
    if length < 110.0:
        return False

    # Compact scrub density: a back-and-forth scribble packs >=3x its major span in path length
    if length / major_span < 3.0:
        return False

    max_rev = max(_axis_reversals(pts, ux, uy, min_sweep=12.0) for ux, uy in _AXES)
    return max_rev >= 4


def _boxes_overlap(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
    pad: float,
) -> bool:
    return not (
        a[2] + pad < b[0]
        or b[2] + pad < a[0]
        or a[3] + pad < b[1]
        or b[3] + pad < a[1]
    )


def _orientation(ax: float, ay: float, bx: float, by: float, cx: float, cy: float) -> float:
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _segments_intersect(
    p1: tuple[float, float],
    p2: tuple[float, float],
    q1: tuple[float, float],
    q2: tuple[float, float],
) -> bool:
    if (
        max(p1[0], p2[0]) < min(q1[0], q2[0])
        or max(q1[0], q2[0]) < min(p1[0], p2[0])
        or max(p1[1], p2[1]) < min(q1[1], q2[1])
        or max(q1[1], q2[1]) < min(p1[1], p2[1])
    ):
        return False
    o1 = _orientation(p1[0], p1[1], p2[0], p2[1], q1[0], q1[1])
    o2 = _orientation(p1[0], p1[1], p2[0], p2[1], q2[0], q2[1])
    o3 = _orientation(q1[0], q1[1], q2[0], q2[1], p1[0], p1[1])
    o4 = _orientation(q1[0], q1[1], q2[0], q2[1], p2[0], p2[1])
    return (o1 * o2 <= 0.0) and (o3 * o4 <= 0.0)


def _point_to_segment_dist_sq(
    px: float,
    py: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
) -> float:
    dx = bx - ax
    dy = by - ay
    len_sq = dx * dx + dy * dy
    if len_sq <= 1e-6:
        return (px - ax) ** 2 + (py - ay) ** 2
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / len_sq))
    proj_x = ax + t * dx
    proj_y = ay + t * dy
    return (px - proj_x) ** 2 + (py - proj_y) ** 2


def find_intersected_stroke_indices(
    scribble: Stroke,
    existing: list[Stroke],
    hit_radius: float = 12.0,
) -> list[int]:
    """Return sorted indices of existing strokes crossed or covered by `scribble`."""
    s_box = scribble.bbox()
    if s_box is None or not existing:
        return []

    s_pts = _simplify_points(scribble, min_step=6.0)
    if len(s_pts) < 2:
        return []

    hit_r_sq = hit_radius * hit_radius
    hits: list[int] = []

    for idx, target in enumerate(existing):
        t_box = target.bbox()
        if t_box is None or not _boxes_overlap(s_box, t_box, hit_radius):
            continue

        t_pts = _simplify_points(target, min_step=6.0)
        if not t_pts:
            continue

        # 1. Coverage check: >=50% of target points fall inside scribble's padded bbox
        inside = sum(
            1
            for tx, ty in t_pts
            if (s_box[0] - hit_radius <= tx <= s_box[2] + hit_radius)
            and (s_box[1] - hit_radius <= ty <= s_box[3] + hit_radius)
        )
        if inside * 2 >= len(t_pts):
            hits.append(idx)
            continue

        # 2. Exact segment crossing or close proximity check
        matched = False
        if len(t_pts) == 1:
            tx, ty = t_pts[0]
            for i in range(len(s_pts) - 1):
                if _point_to_segment_dist_sq(tx, ty, s_pts[i][0], s_pts[i][1], s_pts[i + 1][0], s_pts[i + 1][1]) <= hit_r_sq:
                    matched = True
                    break
        else:
            for i in range(len(s_pts) - 1):
                p1, p2 = s_pts[i], s_pts[i + 1]
                for j in range(len(t_pts) - 1):
                    q1, q2 = t_pts[j], t_pts[j + 1]
                    if _segments_intersect(p1, p2, q1, q2):
                        matched = True
                        break
                    if (
                        _point_to_segment_dist_sq(q1[0], q1[1], p1[0], p1[1], p2[0], p2[1]) <= hit_r_sq
                        or _point_to_segment_dist_sq(p1[0], p1[1], q1[0], q1[1], q2[0], q2[1]) <= hit_r_sq
                    ):
                        matched = True
                        break
                if matched:
                    break
        if matched:
            hits.append(idx)

    return hits


def detect_scribble_erase(
    candidate: Stroke,
    existing: list[Stroke],
    hit_radius: float = 12.0,
) -> list[int]:
    """Detect whether `candidate` is a scribble-to-erase gesture over `existing` strokes.

    Returns the sorted list of existing stroke indices to erase, or [] if it is normal writing.
    """
    if not existing:
        return []
    if not is_scribble_stroke(candidate):
        return []
    return find_intersected_stroke_indices(candidate, existing, hit_radius=hit_radius)
