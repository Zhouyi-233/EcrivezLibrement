"""Rolling recognition context buffer with multi-layer anti-contamination guards."""

from __future__ import annotations

import time
from collections import deque


class ContextBuffer:
    """Maintains a short rolling history of recently committed text for optional VLM context.

    Built-in anti-contamination protections:
      1. Stale timeout expiry (default 18s)
      2. Foreground window change invalidation
      3. Repeated-text retry loop breaker (clears buffer if same word repeats)
      4. Single-character skip (isolated letters/symbols never bias the next word)
      5. Rollback pop support when user undoes the last commit
    """

    def __init__(
        self,
        maxlen: int = 6,
        max_chars: int = 30,
        ttl_sec: float = 18.0,
    ) -> None:
        self._chunks: deque[str] = deque(maxlen=maxlen)
        self._max_chars = max_chars
        self._ttl_sec = ttl_sec
        self.last_commit_ts: float = 0.0
        self.last_commit_hwnd: int = 0

    def clear(self) -> None:
        self._chunks.clear()

    def get(
        self,
        enabled: bool,
        current_hwnd: int = 0,
        self_hwnd: int = 0,
        now: float | None = None,
    ) -> str:
        if not enabled or not self._chunks:
            return ""
        ts = time.monotonic() if now is None else now
        if ts - self.last_commit_ts > self._ttl_sec:
            self._chunks.clear()
            return ""
        if (
            self.last_commit_hwnd
            and current_hwnd
            and current_hwnd != self_hwnd
            and current_hwnd != self.last_commit_hwnd
        ):
            self._chunks.clear()
            return ""
        joined = ""
        for chunk in self._chunks:
            if not joined:
                joined = chunk
            elif joined[-1].isascii() and chunk[0].isascii():
                joined += " " + chunk
            else:
                joined += chunk
        return joined[-self._max_chars :]

    def record_commit(
        self,
        text: str,
        prev_committed: str,
        hwnd: int = 0,
        self_hwnd: int = 0,
        now: float | None = None,
    ) -> None:
        self.last_commit_ts = time.monotonic() if now is None else now
        if hwnd and hwnd != self_hwnd:
            self.last_commit_hwnd = hwnd
        stripped = text.strip()
        if stripped and stripped == prev_committed.strip():
            # Break self-reinforcing retry loops (e.g. repeated misrecognition after user Backspaces)
            self._chunks.clear()
        elif len(stripped) >= 2:
            # Skip isolated 1-char letters (like ï/ü/p) so they never bias the next unrelated letter
            self._chunks.append(stripped)

    def pop_if_matches(self, text: str) -> None:
        if self._chunks and self._chunks[-1] == text.strip():
            self._chunks.pop()
