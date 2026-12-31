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


def _axis_stats(
    pts: list[tuple[float, float]],
    ux: float,
    uy: float,
) -> tuple[int, float, float, float]:
    """Return (reversals, u_span, v_span, v_net_drift) along scrub axis u and perpendicular axis v."""
    if len(pts) < 4:
        return 0, 0.0, 0.0, 0.0

    vx, vy = -uy, ux
    u_projs = [x * ux + y * uy for x, y in pts]
    v_projs = [x * vx + y * vy for x, y in pts]

    u_span = max(u_projs) - min(u_projs)
    v_span = max(v_projs) - min(v_projs)
    v_net = abs(v_projs[-1] - v_projs[0])

    if u_span < 18.0:
        return 0, u_span, v_span, v_net

    # Each back-and-forth scrub pass must cover a substantial share of the scrub span
    # (filters out tiny cursive loops like 'o', 'u', 'e', 'j' inside a wide word)
    min_sweep = max(14.0, 0.30 * u_span)

    reversals = 0
    direction = 0  # +1 increasing, -1 decreasing
    extreme = u_projs[0]

    for val in u_projs[1:]:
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
    return reversals, u_span, v_span, v_net


def is_scribble_stroke(stroke: Stroke) -> bool:
    """Return True if a single stroke looks like a deliberate back-and-forth erase scribble.

    Calibrated to reject connected French cursive words ('jour', 'bonjour', 'minimum')
    and Chinese strokes ('之', '马', '乃', '弓') while reliably firing on deliberate
    horizontal/vertical/diagonal back-and-forth scrubbing over the same region.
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

    # Compact scrub density against bounding-box diagonal
    diag = math.hypot(w, h)
    if length / max(1.0, diag) < 2.8:
        return False

    # A true scribble reverses >=4 times (>=5 passes) along an axis WITHOUT marching
    # monotonically sideways along the perpendicular axis (which happens in cursive 'jour'/'minimum')
    for ux, uy in _AXES:
        revs, u_span, v_span, v_net = _axis_stats(pts, ux, uy)
        if revs < 4:
            continue
        # Reject cursive writing progressing steadily along perpendicular axis (e.g. left-to-right)
        if v_span > 1.25 * u_span and v_net > 0.50 * v_span:
            continue
        return True

    return False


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
    hits = find_intersected_stroke_indices(candidate, existing, hit_radius=hit_radius)
    if not hits:
        return []

    # Crucial cursive guard: a real scribble-to-erase stays predominantly OVER the ink it
    # is erasing (>=45% of its points inside the hit strokes' padded union bbox).
    # Connected cursive continuations like 'bon' + 'jour' (where only 'j' grazes 'n')
    # spend most of their path in empty space to the right and are rejected here.
    hit_boxes = [b for i in hits if (b := existing[i].bbox()) is not None]
    if not hit_boxes:
        return []
    pad = max(16.0, hit_radius * 1.4)
    ux0 = min(b[0] for b in hit_boxes) - pad
    uy0 = min(b[1] for b in hit_boxes) - pad
    ux1 = max(b[2] for b in hit_boxes) + pad
    uy1 = max(b[3] for b in hit_boxes) + pad

    c_pts = _simplify_points(candidate, min_step=5.5)
    if not c_pts:
        return []
    inside = sum(1 for x, y in c_pts if ux0 <= x <= ux1 and uy0 <= y <= uy1)
    if inside / len(c_pts) < 0.45:
        return []

    return hits


def is_dot_like_stroke(stroke: Stroke, ref_height: float) -> bool:
    """Return True if a stroke is a deliberate small pen tap / dot (filtering ultra-light hover noise)."""
    bbox = stroke.bbox()
    if bbox is None or not stroke.points:
        return False
    max_pressure = max(p.pressure for p in stroke.points)
    if max_pressure < 0.08:
        return False
    w = bbox[2] - bbox[0]
    h = bbox[3] - bbox[1]
    max_dim = max(14.0, 0.22 * ref_height)
    if w > max_dim or h > max_dim:
        return False
    pts = [(p.x, p.y) for p in stroke.points]
    length = _path_length(pts)
    return length <= max(26.0, 0.34 * ref_height)


def is_single_tiny_dot(strokes: list[Stroke]) -> bool:
    """Return True if the entire canvas submission is just one tiny isolated pen tap / dot."""
    non_empty = [s for s in strokes if not s.is_empty()]
    if len(non_empty) != 1:
        return False
    stroke = non_empty[0]
    bbox = stroke.bbox()
    if bbox is None:
        return False
    if (bbox[2] - bbox[0]) > 18.0 or (bbox[3] - bbox[1]) > 18.0:
        return False
    pts = [(p.x, p.y) for p in stroke.points]
    return _path_length(pts) <= 32.0


def _dot_touches_body(
    dot_stroke: Stroke,
    body_strokes: list[Stroke],
    touch_tol: float = 2.0,
) -> bool:
    """Return True if a dot stroke touches or intersects any body stroke."""
    d_box = dot_stroke.bbox()
    if d_box is None:
        return False
    tol_sq = touch_tol * touch_tol
    d_pts = [(p.x, p.y) for p in dot_stroke.points]

    for body in body_strokes:
        b_box = body.bbox()
        if b_box is None or not _boxes_overlap(d_box, b_box, touch_tol):
            continue
        b_pts = [(p.x, p.y) for p in body.points]
        if not b_pts:
            continue
        if len(b_pts) == 1:
            bx, by = b_pts[0]
            if any((dx - bx) ** 2 + (dy - by) ** 2 <= tol_sq for dx, dy in d_pts):
                return True
            continue
        for dx, dy in d_pts:
            for j in range(len(b_pts) - 1):
                if (
                    _point_to_segment_dist_sq(
                        dx, dy, b_pts[j][0], b_pts[j][1], b_pts[j + 1][0], b_pts[j + 1][1]
                    )
                    <= tol_sq
                ):
                    return True
    return False


def _strokes_order_or_time_close(
    idx_a: int,
    stroke_a: Stroke,
    idx_b: int,
    stroke_b: Stroke,
    max_gap_sec: float = 1.2,
) -> bool:
    """Return True if two dot strokes are consecutive in stroke order or drawn within `max_gap_sec`."""
    if abs(idx_a - idx_b) == 1:
        return True
    if not stroke_a.points or not stroke_b.points:
        return False
    a0, a1 = stroke_a.points[0].t, stroke_a.points[-1].t
    b0, b1 = stroke_b.points[0].t, stroke_b.points[-1].t
    if a0 <= 0.0 or b0 <= 0.0:
        return False
    gap = max(0.0, max(a0, b0) - min(a1, b1))
    return gap <= max_gap_sec


def detect_diaeresis_pairs(strokes: list[Stroke]) -> list[tuple[int, int]]:
    """Detect horizontal floating double-dot pairs (diaeresis/trema ¨) above letter bodies.

    Requires ALL 5 constraints simultaneously to prevent false triggers on 'mais'/'finir'/'midi'/'ici':
      1. Dot-like stroke (small bbox, non-hover pressure, similar size, strictly detached from body ink)
      2. Tight horizontal proximity: 0.06 * H <= dx <= 0.36 * H
      3. Level height & low tilt: dy <= 0.15 * H, tilt angle < 25 deg, floating in upper zone
      4. Underlying body support directly below midpoint (py > dot_bottom_y) without intervening ascender
      5. Stroke sequence adjacency (|i - j| == 1) or short time interval (<= 1.2s)
    """
    if len(strokes) < 3:
        return []

    boxes: list[tuple[float, float, float, float] | None] = [s.bbox() for s in strokes]
    valid_boxes = [b for b in boxes if b is not None]
    if len(valid_boxes) < 3:
        return []

    total_min_y = min(b[1] for b in valid_boxes)
    total_max_y = max(b[3] for b in valid_boxes)
    total_h = total_max_y - total_min_y
    if total_h < 18.0:
        return []

    raw_dot_indices: list[int] = []
    body_indices: list[int] = []
    for idx, stroke in enumerate(strokes):
        if boxes[idx] is None:
            continue
        if is_dot_like_stroke(stroke, total_h):
            raw_dot_indices.append(idx)
        else:
            body_indices.append(idx)

    if len(raw_dot_indices) < 2 or not body_indices:
        return []

    body_strokes = [strokes[bi] for bi in body_indices]
    # Constraint 1: dots must be strictly floating (must NOT touch or intersect any body stroke)
    dot_indices = [
        di for di in raw_dot_indices if not _dot_touches_body(strokes[di], body_strokes, touch_tol=2.0)
    ]
    if len(dot_indices) < 2:
        return []

    body_pts: list[tuple[float, float]] = []
    for bi in body_indices:
        for pt in strokes[bi].points:
            body_pts.append((pt.x, pt.y))
    if not body_pts:
        return []

    body_min_y = min(y for _, y in body_pts)
    body_max_y = max(y for _, y in body_pts)
    body_h = max(24.0, body_max_y - body_min_y)

    # Precompute dot centers & visual sizes
    dot_info: list[tuple[int, float, float, float]] = []
    for di in dot_indices:
        b = boxes[di]
        assert b is not None
        sz = max(3.0, math.hypot(b[2] - b[0], b[3] - b[1]))
        dot_info.append((di, (b[0] + b[2]) * 0.5, (b[1] + b[3]) * 0.5, sz))
    dot_info.sort(key=lambda item: item[1])

    max_tilt_tan = math.tan(math.radians(25.0))  # ~0.4663
    pairs: list[tuple[int, int]] = []
    used: set[int] = set()

    for a_pos in range(len(dot_info)):
        li, lx, ly, lsz = dot_info[a_pos]
        if li in used:
            continue
        best_match: tuple[float, int] | None = None
        for b_pos in range(a_pos + 1, len(dot_info)):
            ri, rx, ry, rsz = dot_info[b_pos]
            if ri in used:
                continue

            # Constraint 2: tight horizontal proximity
            dx = rx - lx
            if dx < max(4.0, 0.06 * body_h):
                continue
            if dx > max(28.0, 0.36 * body_h):
                break

            # Constraint 1 (size parity): reject pairing a tiny speck with a long dash
            if max(lsz, rsz) > 2.6 * min(lsz, rsz) + 4.0:
                continue

            # Constraint 3: level height & tilt angle < 25 deg
            dy = abs(ry - ly)
            if dy > max(8.0, 0.15 * body_h):
                continue
            if dy >= dx * max_tilt_tan:
                continue

            # Constraint 5: consecutive in stroke order or drawn within 1.2s
            if not _strokes_order_or_time_close(li, strokes[li], ri, strokes[ri], max_gap_sec=1.2):
                continue

            # Reject if a tall body stem (like 'd', 'l', 't' in 'midi'/'lit') rises between the two dots
            inner_l = lx + 0.15 * dx
            inner_r = rx - 0.15 * dx
            dot_bottom_y = max(ly, ry)
            has_intervening_ascender = any(
                inner_l <= px <= inner_r and py < dot_bottom_y + 4.0
                for px, py in body_pts
            )
            if has_intervening_ascender:
                continue

            # Constraint 4: underlying letter body directly below mid_x (handles tall neighbors like 'f'
            # in 'naïf' as well as hollow open-top letters like 'ü' where peaks sit on either side)
            mid_x = 0.5 * (lx + rx)
            x_win = max(24.0, 0.42 * body_h, 0.75 * dx + 10.0)
            local_below_ys = [
                py for px, py in body_pts if abs(px - mid_x) <= x_win and py > dot_bottom_y
            ]
            if not local_below_ys:
                continue
            local_top = min(local_below_ys)
            local_bot = max(local_below_ys)
            local_h = max(24.0, local_bot - local_top)

            # Both dots must float in the upper zone above the underlying letter body, within reach
            if local_top - dot_bottom_y > max(46.0, 0.75 * local_h):
                continue

            # Also guard dx against local letter height (prevents 'ici'/'finir' wide-gap two 'i' dots)
            if dx > max(28.0, 0.45 * local_h):
                continue

            score = dx + dy * 1.5
            if best_match is None or score < best_match[0]:
                best_match = (score, ri)

        if best_match is not None:
            ri = best_match[1]
            pairs.append((li, ri))
            used.add(li)
            used.add(ri)

    return pairs
