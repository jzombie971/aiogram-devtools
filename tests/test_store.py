"""Tests for Store."""
from __future__ import annotations

import pytest

from aiogram_devtools.records import (
    HandlerRef,
    MiddlewareRecord,
    Record,
    RecordKind,
    RoutingRecord,
    StoreStats,
    UpdateRecord,
)
from aiogram_devtools.store import Store, _percentile


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_SEQ = 0


def _seq() -> int:
    global _SEQ
    _SEQ += 1
    return _SEQ


def _base(kind: RecordKind, trace_id: str = "t1") -> dict:
    return dict(kind=kind, trace_id=trace_id, ts=1.0, seq=_seq())


def make_update(trace_id: str = "t1", *, duration_ms: float | None = None,
                outcome: str | None = None) -> UpdateRecord:
    return UpdateRecord(
        **_base(RecordKind.UPDATE, trace_id),
        update_id=1,
        event_type="message",
        summary="test",
        duration_ms=duration_ms,
        outcome=outcome,
    )


def make_routing(handler_id: str = "mod:fn", *, matched: bool = True,
                 trace_id: str = "t1") -> RoutingRecord:
    ref = HandlerRef(id=handler_id, name="fn", module="mod")
    return RoutingRecord(
        **_base(RecordKind.ROUTING, trace_id),
        handler=ref,
        matched=matched,
    )


def make_middleware(name: str = "MyMW", duration_ms: float = 10.0,
                    trace_id: str = "t1") -> MiddlewareRecord:
    return MiddlewareRecord(
        **_base(RecordKind.MIDDLEWARE, trace_id),
        name=name,
        duration_ms=duration_ms,
    )


def make_generic(kind: RecordKind = RecordKind.FSM, trace_id: str = "t1") -> Record:
    return Record(**_base(kind, trace_id))


# ---------------------------------------------------------------------------
# 10.1  Ring buffer size limit
# ---------------------------------------------------------------------------

class TestRingBufferSizeLimit:
    def test_does_not_exceed_history_size(self) -> None:
        store = Store(history_size=5)
        for i in range(10):
            store.add(make_update(trace_id=f"t{i}"))
        assert len(store.history(RecordKind.UPDATE)) == 5

    def test_exactly_at_limit(self) -> None:
        store = Store(history_size=3)
        for i in range(3):
            store.add(make_update(trace_id=f"t{i}"))
        assert len(store.history(RecordKind.UPDATE)) == 3

    def test_independent_per_kind(self) -> None:
        """Each RecordKind has its own ring; overflow of one kind doesn't affect others."""
        store = Store(history_size=3)
        for i in range(5):
            store.add(make_update(trace_id=f"u{i}"))
        for i in range(2):
            store.add(make_routing(trace_id=f"r{i}"))

        assert len(store.history(RecordKind.UPDATE)) == 3
        assert len(store.history(RecordKind.ROUTING)) == 2

    def test_invalid_history_size_raises(self) -> None:
        with pytest.raises(ValueError):
            Store(history_size=0)
        with pytest.raises(ValueError):
            Store(history_size=-1)


# ---------------------------------------------------------------------------
# 10.2  Oldest record dropped on overflow
# ---------------------------------------------------------------------------

class TestOldestDroppedOnOverflow:
    def test_first_record_dropped(self) -> None:
        store = Store(history_size=2)
        r0 = make_update(trace_id="first")
        r1 = make_update(trace_id="second")
        r2 = make_update(trace_id="third")

        store.add(r0)
        store.add(r1)
        store.add(r2)

        result = store.history(RecordKind.UPDATE)
        trace_ids = [r.trace_id for r in result]
        assert "first" not in trace_ids
        assert "second" in trace_ids
        assert "third" in trace_ids

    def test_order_oldest_to_newest(self) -> None:
        store = Store(history_size=3)
        for i in range(5):
            store.add(make_update(trace_id=f"t{i}"))
        result = store.history(RecordKind.UPDATE)
        assert [r.trace_id for r in result] == ["t2", "t3", "t4"]


# ---------------------------------------------------------------------------
# 10.3  history(kind, limit=N) returns at most min(N, stored) oldest-first
# ---------------------------------------------------------------------------

class TestHistoryWithLimit:
    def test_limit_smaller_than_stored(self) -> None:
        store = Store(history_size=10)
        for i in range(7):
            store.add(make_update(trace_id=f"t{i}"))
        result = store.history(RecordKind.UPDATE, limit=3)
        assert len(result) == 3

    def test_limit_larger_than_stored(self) -> None:
        store = Store(history_size=10)
        for i in range(3):
            store.add(make_update(trace_id=f"t{i}"))
        result = store.history(RecordKind.UPDATE, limit=100)
        assert len(result) == 3

    def test_limit_equal_to_stored(self) -> None:
        store = Store(history_size=10)
        for i in range(5):
            store.add(make_update(trace_id=f"t{i}"))
        result = store.history(RecordKind.UPDATE, limit=5)
        assert len(result) == 5

    def test_returns_newest_when_limit_truncates(self) -> None:
        """When limit < stored, the *newest* records are returned (oldest dropped)."""
        store = Store(history_size=10)
        for i in range(5):
            store.add(make_update(trace_id=f"t{i}"))
        result = store.history(RecordKind.UPDATE, limit=2)
        assert [r.trace_id for r in result] == ["t3", "t4"]

    def test_oldest_first_ordering(self) -> None:
        store = Store(history_size=10)
        for i in range(4):
            store.add(make_update(trace_id=f"t{i}"))
        result = store.history(RecordKind.UPDATE, limit=4)
        assert [r.trace_id for r in result] == ["t0", "t1", "t2", "t3"]


# ---------------------------------------------------------------------------
# 10.4  history(kind, limit=None) returns all stored records
# ---------------------------------------------------------------------------

class TestHistoryNoLimit:
    def test_returns_all_stored(self) -> None:
        store = Store(history_size=5)
        for i in range(5):
            store.add(make_update(trace_id=f"t{i}"))
        result = store.history(RecordKind.UPDATE)
        assert len(result) == 5

    def test_empty_kind_returns_empty_list(self) -> None:
        store = Store(history_size=5)
        assert store.history(RecordKind.UPDATE) == []

    def test_oldest_to_newest_order(self) -> None:
        store = Store(history_size=10)
        for i in range(5):
            store.add(make_update(trace_id=f"t{i}"))
        result = store.history(RecordKind.UPDATE)
        assert [r.trace_id for r in result] == ["t0", "t1", "t2", "t3", "t4"]

    def test_limit_none_explicit(self) -> None:
        store = Store(history_size=5)
        for i in range(4):
            store.add(make_update(trace_id=f"t{i}"))
        assert len(store.history(RecordKind.UPDATE, limit=None)) == 4


# ---------------------------------------------------------------------------
# 10.5  history(kind, limit<=0) returns empty list
# ---------------------------------------------------------------------------

class TestHistoryZeroOrNegativeLimit:
    def test_limit_zero_returns_empty(self) -> None:
        store = Store(history_size=5)
        store.add(make_update())
        assert store.history(RecordKind.UPDATE, limit=0) == []

    def test_limit_negative_returns_empty(self) -> None:
        store = Store(history_size=5)
        store.add(make_update())
        assert store.history(RecordKind.UPDATE, limit=-1) == []
        assert store.history(RecordKind.UPDATE, limit=-100) == []

    def test_empty_store_with_zero_limit(self) -> None:
        store = Store(history_size=5)
        assert store.history(RecordKind.UPDATE, limit=0) == []


# ---------------------------------------------------------------------------
# 10.6  get_update(trace_id) returns the matching UpdateRecord or None
# ---------------------------------------------------------------------------

class TestGetUpdate:
    def test_returns_matching_record(self) -> None:
        store = Store(history_size=10)
        r = make_update(trace_id="abc-123")
        store.add(r)
        result = store.get_update("abc-123")
        assert result is r

    def test_returns_none_for_unknown_trace(self) -> None:
        store = Store(history_size=10)
        store.add(make_update(trace_id="known"))
        assert store.get_update("unknown") is None

    def test_empty_store_returns_none(self) -> None:
        store = Store(history_size=10)
        assert store.get_update("x") is None

    def test_multiple_updates_returns_correct_one(self) -> None:
        store = Store(history_size=10)
        for i in range(5):
            store.add(make_update(trace_id=f"t{i}"))
        assert store.get_update("t2").trace_id == "t2"
        assert store.get_update("t4").trace_id == "t4"

    def test_routing_record_not_returned_by_get_update(self) -> None:
        """get_update must only match UpdateRecord, not other kinds with same trace_id."""
        store = Store(history_size=10)
        store.add(make_routing(trace_id="shared"))
        assert store.get_update("shared") is None

    def test_evicted_record_not_returned(self) -> None:
        """Once an UpdateRecord is evicted from the ring, get_update returns None."""
        store = Store(history_size=2)
        store.add(make_update(trace_id="old"))
        store.add(make_update(trace_id="mid"))
        store.add(make_update(trace_id="new"))   # evicts "old"
        assert store.get_update("old") is None
        assert store.get_update("mid") is not None


# ---------------------------------------------------------------------------
# 10.7  Heatmap incremented for RoutingRecord with matched=True
# ---------------------------------------------------------------------------

class TestHeatmapIncrement:
    def test_matched_routing_increments_count(self) -> None:
        store = Store(history_size=10)
        store.add(make_routing("mod:handler", matched=True))
        stats = store.stats()
        assert stats.heatmap.get("mod:handler", 0) == 1

    def test_unmatched_routing_does_not_increment(self) -> None:
        store = Store(history_size=10)
        store.add(make_routing("mod:handler", matched=False))
        stats = store.stats()
        assert stats.heatmap.get("mod:handler", 0) == 0

    def test_multiple_matches_accumulate(self) -> None:
        store = Store(history_size=100)
        for _ in range(5):
            store.add(make_routing("mod:handler", matched=True))
        assert store.stats().heatmap["mod:handler"] == 5

    def test_different_handlers_counted_separately(self) -> None:
        store = Store(history_size=100)
        for _ in range(3):
            store.add(make_routing("mod:alpha", matched=True))
        for _ in range(2):
            store.add(make_routing("mod:beta", matched=True))
        hm = store.stats().heatmap
        assert hm["mod:alpha"] == 3
        assert hm["mod:beta"] == 2

    def test_routing_without_handler_ref_does_not_crash(self) -> None:
        store = Store(history_size=10)
        r = RoutingRecord(**_base(RecordKind.ROUTING), handler=None, matched=True)
        store.add(r)  # must not raise

    def test_other_record_kinds_do_not_affect_heatmap(self) -> None:
        store = Store(history_size=10)
        store.add(make_update())
        store.add(make_middleware())
        assert store.stats().heatmap == {}


# ---------------------------------------------------------------------------
# 10.8  Duration samples appended for MiddlewareRecord and finalized UpdateRecord
# ---------------------------------------------------------------------------

class TestDurationSamples:
    def test_middleware_duration_captured(self) -> None:
        store = Store(history_size=10)
        store.add(make_middleware("MyMW", duration_ms=42.0))
        stats = store.stats()
        names = [name for name, _ in stats.slow_handlers]
        assert "MyMW" in names

    def test_multiple_middleware_samples_p95(self) -> None:
        store = Store(history_size=100)
        for ms in [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0]:
            store.add(make_middleware("MW", duration_ms=ms))
        stats = store.stats()
        p95 = next(v for k, v in stats.slow_handlers if k == "MW")
        # p95 of [10..100] with 10 samples (nearest-rank): index=ceil(0.95*10)-1=9 → 100.0
        assert p95 == 100.0

    def test_finalized_update_duration_attributed_to_matched_handler(self) -> None:
        # The matched handler for the trace fires first, then the update is
        # finalized; the duration is attributed to that handler's id.
        store = Store(history_size=10)
        store.add(make_routing("mod:handler", matched=True, trace_id="done"))
        store.add(make_update(trace_id="done", duration_ms=55.0, outcome="handled"))
        keys = [k for k, _ in store.stats().slow_handlers]
        assert "mod:handler" in keys
        assert "done" not in keys  # the opaque trace id is never shown

    def test_finalized_update_without_match_uses_fallback_label(self) -> None:
        store = Store(history_size=10)
        store.add(make_update(trace_id="x", duration_ms=12.0, outcome="unhandled"))
        keys = [k for k, _ in store.stats().slow_handlers]
        assert "(unmatched message)" in keys

    def test_unfinalized_update_duration_not_captured(self) -> None:
        """UpdateRecord without outcome is initial; duration_ms should be None."""
        store = Store(history_size=10)
        store.add(make_update(trace_id="pending"))   # duration_ms=None, outcome=None
        stats = store.stats()
        assert "pending" not in [k for k, _ in stats.slow_handlers]

    def test_slow_handlers_sorted_descending(self) -> None:
        store = Store(history_size=100)
        store.add(make_middleware("Fast", duration_ms=5.0))
        store.add(make_middleware("Slow", duration_ms=100.0))
        store.add(make_middleware("Medium", duration_ms=50.0))
        slow = store.stats().slow_handlers
        durations = [d for _, d in slow]
        assert durations == sorted(durations, reverse=True)

    def test_stats_returns_store_stats_instance(self) -> None:
        store = Store(history_size=10)
        assert isinstance(store.stats(), StoreStats)

    def test_empty_store_stats(self) -> None:
        store = Store(history_size=10)
        stats = store.stats()
        assert stats.heatmap == {}
        assert stats.slow_handlers == []


# ---------------------------------------------------------------------------
# _percentile helper
# ---------------------------------------------------------------------------

class TestPercentile:
    def test_single_element(self) -> None:
        assert _percentile([42.0], 95) == 42.0

    def test_empty_returns_zero(self) -> None:
        assert _percentile([], 95) == 0.0

    def test_p50_median(self) -> None:
        # [1,2,3,4,5]: p50 = ceil(0.5*5)-1 = 2 → 3
        assert _percentile([1, 2, 3, 4, 5], 50) == 3

    def test_p100(self) -> None:
        assert _percentile([1, 2, 3, 4, 5], 100) == 5

    def test_p0(self) -> None:
        assert _percentile([1, 2, 3, 4, 5], 0) == 1
