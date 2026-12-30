"""Vector stroke data model and undo/redo history."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class StrokePoint:
    x: float
    y: float
    t: float
    pressure: float = 0.5


@dataclass
class Stroke:
    points: list[StrokePoint] = field(default_factory=list)

    def add_point(self, x: float, y: float, t: float, pressure: float = 0.5) -> None:
        self.points.append(StrokePoint(x=x, y=y, t=t, pressure=max(0.05, min(1.0, pressure))))

    def is_empty(self) -> bool:
        return len(self.points) == 0

    def bbox(self) -> tuple[float, float, float, float] | None:
        if not self.points:
            return None
        xs = [p.x for p in self.points]
        ys = [p.y for p in self.points]
        return (min(xs), min(ys), max(xs), max(ys))


def union_bbox(strokes: list[Stroke]) -> tuple[float, float, float, float] | None:
    boxes = [b for s in strokes if (b := s.bbox()) is not None]
    if not boxes:
        return None
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


class StrokeHistory:
    """Manages active strokes, undo/redo, and last-submitted snapshot for rollback."""

    def __init__(self) -> None:
        self.strokes: list[Stroke] = []
        self.redo_stack: list[Stroke] = []
        self.last_submitted_strokes: list[Stroke] = []

    def add_stroke(self, stroke: Stroke) -> None:
        if stroke.is_empty():
            return
        self.strokes.append(stroke)
        self.redo_stack.clear()

    def undo(self) -> bool:
        if not self.strokes:
            return False
        self.redo_stack.append(self.strokes.pop())
        return True

    def redo(self) -> bool:
        if not self.redo_stack:
            return False
        self.strokes.append(self.redo_stack.pop())
        return True

    def clear(self) -> None:
        self.strokes.clear()
        self.redo_stack.clear()

    def has_ink(self) -> bool:
        return any(not s.is_empty() for s in self.strokes)

    def snapshot_and_clear(self) -> list[Stroke]:
        snapshot = [Stroke(points=list(s.points)) for s in self.strokes if not s.is_empty()]
        self.last_submitted_strokes = snapshot
        self.clear()
        return snapshot

    def restore_last_submitted(self) -> bool:
        if not self.last_submitted_strokes:
            return False
        self.strokes = [Stroke(points=list(s.points)) for s in self.last_submitted_strokes]
        self.redo_stack.clear()
        return True
