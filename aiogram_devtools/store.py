"""Bounded in-memory history store with heatmap and profiler aggregates."""

from __future__ import annotations

import math
from collections import defaultdict, deque

from .records import (
    MiddlewareRecord,
    Record,
    RecordKind,
    RoutingRecord,
    StoreStats,
    UpdateRecord,
)


class Store:
    """One ring buffer per RecordKind. Oldest records are evicted when full."""

    def __init__(self, history_size: int) -> None:
        if history_size <= 0:
            raise ValueError("history_size must be a positive integer")
        self._size = history_size
        self._buffers: dict[RecordKind, deque[Record]] = defaultdict(
            lambda: deque(maxlen=self._size)
        )
        self._heatmap: dict[str, int] = defaultdict(int)
        self._durations: dict[str, list[float]] = defaultdict(list)
        # maps trace_id -> matched handler id so update durations are attributed
        # to the handler that actually fired (not the opaque trace UUID).
        self._trace_handler: dict[str, str] = {}

    def add(self, record: Record) -> None:
        self._buffers[record.kind].append(record)
        self._update_aggregates(record)

    def _update_aggregates(self, record: Record) -> None:
        if isinstance(record, RoutingRecord) and record.matched and record.handler:
            self._heatmap[record.handler.id] += 1
            # skip aiogram's own internal handlers so they don't pollute the profiler.
            if not (record.handler.module or "").startswith("aiogram."):
                self._trace_handler[record.trace_id] = record.handler.id

        if isinstance(record, MiddlewareRecord) and record.name:
            self._durations[record.name].append(record.duration_ms)

        if isinstance(record, UpdateRecord) and record.duration_ms is not None and record.outcome:
            key = self._trace_handler.get(record.trace_id) or f"(unmatched {record.event_type or 'update'})"
            self._durations[key].append(record.duration_ms)

    def history(self, kind: RecordKind, limit: int | None = None) -> list[Record]:
        """Return records oldest-first. limit=None returns all; limit<=0 returns []."""
        if limit is not None and limit <= 0:
            return []
        buf = list(self._buffers[kind])
        if limit is None:
            return buf
        return buf[-limit:] if limit < len(buf) else buf

    def get_update(self, trace_id: str) -> UpdateRecord | None:
        for record in self._buffers[RecordKind.UPDATE]:
            if isinstance(record, UpdateRecord) and record.trace_id == trace_id:
                return record
        return None

    def stats(self) -> StoreStats:
        slow = [
            (name, _percentile(samples, 95))
            for name, samples in self._durations.items()
            if samples
        ]
        slow.sort(key=lambda t: t[1], reverse=True)
        return StoreStats(heatmap=dict(self._heatmap), slow_handlers=slow)


def _percentile(data: list[float], pct: float) -> float:
    """Nearest-rank percentile."""
    if not data:
        return 0.0
    s = sorted(data)
    idx = max(0, min(math.ceil(pct / 100.0 * len(s)) - 1, len(s) - 1))
    return s[idx]
