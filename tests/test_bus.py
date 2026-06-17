"""Tests for EventBus."""
from __future__ import annotations

import threading
import time
from typing import Callable

import pytest

from aiogram_devtools.bus import EventBus
from aiogram_devtools.records import Record, RecordKind


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_record() -> Record:
    """Return a minimal Record with seq=0 (bus will overwrite seq)."""
    return Record(kind=RecordKind.UPDATE, trace_id="t1", ts=0.0, seq=0)


# ---------------------------------------------------------------------------
# 9.1  Strictly-increasing seq
# ---------------------------------------------------------------------------

class TestSeqMonotonicity:
    def test_seq_increments_across_publishes(self) -> None:
        bus = EventBus()
        received: list[int] = []
        bus.subscribe(lambda r: received.append(r.seq))

        for _ in range(5):
            bus.publish(make_record())

        assert received == sorted(received), "seq must be non-decreasing"
        assert len(set(received)) == 5, "seq must be strictly increasing (no repeats)"

    def test_seq_strictly_greater(self) -> None:
        bus = EventBus()
        seqs: list[int] = []
        bus.subscribe(lambda r: seqs.append(r.seq))

        bus.publish(make_record())
        bus.publish(make_record())

        assert seqs[1] > seqs[0]

    def test_seq_unique_across_concurrent_publishes(self) -> None:
        """Concurrent publishes from different threads must yield distinct seqs."""
        bus = EventBus()
        seqs: list[int] = []
        lock = threading.Lock()

        def collect(r: Record) -> None:
            with lock:
                seqs.append(r.seq)

        bus.subscribe(collect)

        threads = [threading.Thread(target=bus.publish, args=(make_record(),)) for _ in range(50)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(seqs) == 50
        assert len(set(seqs)) == 50, "all seqs must be unique under concurrent access"

    def test_seq_assigned_to_record_object(self) -> None:
        """publish mutates record.seq in place."""
        bus = EventBus()
        record = make_record()
        record.seq = 0
        bus.publish(record)
        assert record.seq > 0


# ---------------------------------------------------------------------------
# 9.2  Synchronous delivery in registration order
# ---------------------------------------------------------------------------

class TestDeliveryOrder:
    def test_all_subscribers_receive_record(self) -> None:
        bus = EventBus()
        results: list[int] = []
        bus.subscribe(lambda r: results.append(1))
        bus.subscribe(lambda r: results.append(2))
        bus.subscribe(lambda r: results.append(3))

        bus.publish(make_record())

        assert results == [1, 2, 3]

    def test_delivery_is_synchronous(self) -> None:
        """Subscriber executes before publish returns."""
        bus = EventBus()
        flag: list[bool] = []
        bus.subscribe(lambda r: flag.append(True))

        bus.publish(make_record())

        assert flag == [True], "subscriber must run synchronously before publish returns"

    def test_delivery_order_matches_registration_order(self) -> None:
        bus = EventBus()
        order: list[str] = []
        bus.subscribe(lambda r: order.append("first"))
        bus.subscribe(lambda r: order.append("second"))

        bus.publish(make_record())

        assert order == ["first", "second"]


# ---------------------------------------------------------------------------
# 9.3  Failing subscriber is logged; remaining subscribers still called
# ---------------------------------------------------------------------------

class TestFailingSubscriber:
    def test_exception_in_subscriber_does_not_prevent_others(self) -> None:
        bus = EventBus()
        received: list[int] = []

        def bad(r: Record) -> None:
            raise RuntimeError("oops")

        bus.subscribe(lambda r: received.append(1))
        bus.subscribe(bad)
        bus.subscribe(lambda r: received.append(3))

        bus.publish(make_record())

        assert received == [1, 3], "subscribers after the failing one must still be called"

    def test_exception_logged(self, caplog: pytest.LogCaptureFixture) -> None:
        import logging

        bus = EventBus()

        def bad(r: Record) -> None:
            raise ValueError("boom")

        bus.subscribe(bad)

        with caplog.at_level(logging.ERROR, logger="aiogram_devtools.bus"):
            bus.publish(make_record())

        # caplog.text includes the formatted record + traceback text.
        assert "ValueError" in caplog.text or "boom" in caplog.text, (
            "exception must be logged"
        )

    def test_first_subscriber_called_before_failing_second(self) -> None:
        bus = EventBus()
        order: list[str] = []

        bus.subscribe(lambda r: order.append("before"))

        def bad(r: Record) -> None:
            order.append("bad")
            raise RuntimeError("err")

        bus.subscribe(bad)
        bus.subscribe(lambda r: order.append("after"))

        bus.publish(make_record())

        assert order == ["before", "bad", "after"]


# ---------------------------------------------------------------------------
# 9.4  publish never raises into the caller
# ---------------------------------------------------------------------------

class TestPublishNeverRaises:
    def test_no_subscribers(self) -> None:
        bus = EventBus()
        bus.publish(make_record())  # must not raise

    def test_all_subscribers_raise(self) -> None:
        bus = EventBus()

        def bad(_: Record) -> None:
            raise RuntimeError("all bad")

        bus.subscribe(bad)
        bus.subscribe(bad)

        bus.publish(make_record())  # must not raise

    def test_subscriber_raises_base_exception(self) -> None:
        """Even a BaseException subclass (except SystemExit/KeyboardInterrupt)
        must not propagate (plain Exception covers this; the spec says Exception)."""
        bus = EventBus()

        def bad(_: Record) -> None:
            raise Exception("base exc")

        bus.subscribe(bad)
        bus.publish(make_record())  # must not raise


# ---------------------------------------------------------------------------
# 9.5  subscribe returns a callable that removes the subscriber
# ---------------------------------------------------------------------------

class TestUnsubscribe:
    def test_unsubscribe_stops_delivery(self) -> None:
        bus = EventBus()
        received: list[Record] = []
        unsub = bus.subscribe(received.append)

        bus.publish(make_record())
        assert len(received) == 1

        unsub()
        bus.publish(make_record())
        assert len(received) == 1, "subscriber must receive nothing after unsubscribe"

    def test_other_subscribers_unaffected_by_unsubscribe(self) -> None:
        bus = EventBus()
        a: list[Record] = []
        b: list[Record] = []

        unsub_a = bus.subscribe(a.append)
        bus.subscribe(b.append)

        bus.publish(make_record())
        unsub_a()
        bus.publish(make_record())

        assert len(a) == 1
        assert len(b) == 2

    def test_subscribe_returns_callable(self) -> None:
        bus = EventBus()
        result = bus.subscribe(lambda r: None)
        assert callable(result)


# ---------------------------------------------------------------------------
# 9.6  Unsubscribe callable is idempotent
# ---------------------------------------------------------------------------

class TestIdempotentUnsubscribe:
    def test_double_unsubscribe_is_no_op(self) -> None:
        bus = EventBus()
        received: list[Record] = []
        unsub = bus.subscribe(received.append)

        unsub()
        unsub()  # second call must not raise

    def test_triple_unsubscribe_is_no_op(self) -> None:
        bus = EventBus()
        unsub = bus.subscribe(lambda r: None)
        unsub()
        unsub()
        unsub()  # must not raise

    def test_unsubscribe_does_not_remove_other_subscribers(self) -> None:
        bus = EventBus()
        results: list[int] = []

        unsub1 = bus.subscribe(lambda r: results.append(1))
        bus.subscribe(lambda r: results.append(2))

        unsub1()
        unsub1()  # idempotent — must not affect subscriber 2

        bus.publish(make_record())

        assert results == [2], "only subscriber 2 should remain"
