"""Tests for FilterProbe and wrap_handler_check."""
from __future__ import annotations

import asyncio
import time
from contextvars import copy_context
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from aiogram import Dispatcher, Router
from aiogram.dispatcher.event.handler import FilterObject, HandlerObject

from aiogram_devtools.bus import EventBus
from aiogram_devtools.probes.filters import FilterProbe, wrap_handler_check
from aiogram_devtools.records import FilterRecord, RecordKind, RoutingRecord
from aiogram_devtools.trace import _current_trace


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_bus() -> tuple[EventBus, list]:
    """Return an EventBus and a list that collects all published records."""
    bus = EventBus()
    records: list = []
    bus.subscribe(records.append)
    return bus, records


def _make_filter_object(result) -> FilterObject:
    """Build a minimal FilterObject whose call() returns *result*."""
    async def _filter(*args, **kwargs):
        return result

    _filter.__qualname__ = f"_filter_returning_{result}"
    obj = object.__new__(FilterObject)
    object.__setattr__(obj, "callback", _filter)
    object.__setattr__(obj, "awaitable", True)
    object.__setattr__(obj, "params", set())
    object.__setattr__(obj, "varkw", False)
    object.__setattr__(obj, "magic", None)
    return obj


def _make_raising_filter(exc: Exception) -> FilterObject:
    """Build a FilterObject whose call() raises *exc*."""
    async def _filter(*args, **kwargs):
        raise exc

    _filter.__qualname__ = "raising_filter"
    obj = object.__new__(FilterObject)
    object.__setattr__(obj, "callback", _filter)
    object.__setattr__(obj, "awaitable", True)
    object.__setattr__(obj, "params", set())
    object.__setattr__(obj, "varkw", False)
    object.__setattr__(obj, "magic", None)
    return obj


def _make_handler_obj(filters=None) -> HandlerObject:
    """Build a minimal HandlerObject with optional filters list."""
    async def _handler(*args, **kwargs):
        pass

    obj = object.__new__(HandlerObject)
    object.__setattr__(obj, "callback", _handler)
    object.__setattr__(obj, "awaitable", True)
    object.__setattr__(obj, "params", set())
    object.__setattr__(obj, "varkw", False)
    object.__setattr__(obj, "filters", filters)
    object.__setattr__(obj, "flags", {})
    return obj


def _make_dispatcher_with_handler(handler_obj: HandlerObject) -> Dispatcher:
    """Create a Dispatcher and inject *handler_obj* into its message observer."""
    dp = Dispatcher(name="Dispatcher")
    dp.message.handlers.append(handler_obj)
    return dp


def run_async(coro):
    """Run a coroutine synchronously."""
    return asyncio.get_event_loop().run_until_complete(coro)


# ---------------------------------------------------------------------------
# 5.1 — Identical (passed, data) tuple returned
# ---------------------------------------------------------------------------

class TestIdenticalTupleReturned:
    def test_passing_filters_returns_true_and_data(self):
        bus, _ = _make_bus()
        f1 = _make_filter_object(True)
        handler_obj = _make_handler_obj(filters=[f1])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)

        passed, data = run_async(handler_obj.check("event", key="value"))
        assert passed is True
        assert data == {"key": "value"}

    def test_failing_filter_returns_false_and_data(self):
        bus, _ = _make_bus()
        f1 = _make_filter_object(False)
        handler_obj = _make_handler_obj(filters=[f1])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)

        passed, data = run_async(handler_obj.check("event"))
        assert passed is False

    def test_filter_returning_dict_merges_into_kwargs(self):
        """When a filter returns a dict, it is merged into kwargs (aiogram behavior)."""
        bus, _ = _make_bus()
        f1 = _make_filter_object({"extra": 42})
        handler_obj = _make_handler_obj(filters=[f1])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)

        passed, data = run_async(handler_obj.check("event"))
        assert passed is True
        assert data.get("extra") == 42

    def test_no_filters_returns_true_empty_data(self):
        bus, _ = _make_bus()
        handler_obj = _make_handler_obj(filters=None)
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)

        passed, data = run_async(handler_obj.check("event"))
        assert passed is True


# ---------------------------------------------------------------------------
# 5.2 — One FilterRecord per evaluated filter, in order
# ---------------------------------------------------------------------------

class TestFilterRecordsEmitted:
    def test_one_record_per_filter(self):
        bus, records = _make_bus()
        f1 = _make_filter_object(True)
        f2 = _make_filter_object(True)
        handler_obj = _make_handler_obj(filters=[f1, f2])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        filter_records = [r for r in records if isinstance(r, FilterRecord)]
        assert len(filter_records) == 2

    def test_filter_record_result_is_boolean(self):
        bus, records = _make_bus()
        f1 = _make_filter_object(True)
        f2 = _make_filter_object({"data": 1})  # dict is truthy
        handler_obj = _make_handler_obj(filters=[f1, f2])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        filter_records = [r for r in records if isinstance(r, FilterRecord)]
        assert all(isinstance(r.result, bool) for r in filter_records)
        assert filter_records[0].result is True
        assert filter_records[1].result is True

    def test_filter_record_has_repr(self):
        bus, records = _make_bus()
        f1 = _make_filter_object(True)
        handler_obj = _make_handler_obj(filters=[f1])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        filter_records = [r for r in records if isinstance(r, FilterRecord)]
        assert len(filter_records) == 1
        assert isinstance(filter_records[0].filter_repr, str)
        assert filter_records[0].filter_repr != ""

    def test_filter_records_in_evaluation_order(self):
        """The order of FilterRecords must match the order of filter evaluation."""
        bus, records = _make_bus()

        eval_order: list[int] = []

        async def filter_a(*args, **kwargs):
            eval_order.append(0)
            return True

        async def filter_b(*args, **kwargs):
            eval_order.append(1)
            return True

        filter_a.__qualname__ = "filter_a"
        filter_b.__qualname__ = "filter_b"

        def _fo(cb):
            obj = object.__new__(FilterObject)
            object.__setattr__(obj, "callback", cb)
            object.__setattr__(obj, "awaitable", True)
            object.__setattr__(obj, "params", set())
            object.__setattr__(obj, "varkw", False)
            object.__setattr__(obj, "magic", None)
            return obj

        fa = _fo(filter_a)
        fb = _fo(filter_b)

        handler_obj = _make_handler_obj(filters=[fa, fb])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        filter_records = [r for r in records if isinstance(r, FilterRecord)]
        assert len(filter_records) == 2
        assert eval_order == [0, 1], "filters run in order"

    def test_filter_record_kind_is_filter(self):
        bus, records = _make_bus()
        handler_obj = _make_handler_obj(filters=[_make_filter_object(True)])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        filter_records = [r for r in records if isinstance(r, FilterRecord)]
        assert all(r.kind == RecordKind.FILTER for r in filter_records)

    def test_filter_record_dict_result_stored_in_resolved(self):
        """When a filter returns a dict, resolved field is set to that dict."""
        bus, records = _make_bus()
        extra_data = {"user": "alice"}
        f1 = _make_filter_object(extra_data)
        handler_obj = _make_handler_obj(filters=[f1])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        filter_records = [r for r in records if isinstance(r, FilterRecord)]
        assert filter_records[0].resolved == extra_data


# ---------------------------------------------------------------------------
# 5.3 — Short-circuit after first falsy filter
# ---------------------------------------------------------------------------

class TestShortCircuit:
    def test_second_filter_not_evaluated_after_false(self):
        second_called = []

        async def second_filter(*args, **kwargs):
            second_called.append(True)
            return True

        second_filter.__qualname__ = "second_filter"

        bus, records = _make_bus()
        f1 = _make_filter_object(False)

        obj = object.__new__(FilterObject)
        object.__setattr__(obj, "callback", second_filter)
        object.__setattr__(obj, "awaitable", True)
        object.__setattr__(obj, "params", set())
        object.__setattr__(obj, "varkw", False)
        object.__setattr__(obj, "magic", None)

        handler_obj = _make_handler_obj(filters=[f1, obj])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        assert not second_called, "second filter must not be evaluated"

    def test_only_one_filter_record_on_short_circuit(self):
        bus, records = _make_bus()
        f1 = _make_filter_object(False)
        f2 = _make_filter_object(True)
        handler_obj = _make_handler_obj(filters=[f1, f2])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        filter_records = [r for r in records if isinstance(r, FilterRecord)]
        assert len(filter_records) == 1
        assert filter_records[0].result is False

    def test_short_circuit_still_emits_routing_record(self):
        bus, records = _make_bus()
        f1 = _make_filter_object(False)
        f2 = _make_filter_object(True)
        handler_obj = _make_handler_obj(filters=[f1, f2])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        routing_records = [r for r in records if isinstance(r, RoutingRecord)]
        assert len(routing_records) == 1
        assert routing_records[0].matched is False


# ---------------------------------------------------------------------------
# 5.4 — One RoutingRecord per handler check
# ---------------------------------------------------------------------------

class TestRoutingRecordEmitted:
    def test_one_routing_record_emitted(self):
        bus, records = _make_bus()
        f1 = _make_filter_object(True)
        handler_obj = _make_handler_obj(filters=[f1])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        routing_records = [r for r in records if isinstance(r, RoutingRecord)]
        assert len(routing_records) == 1

    def test_routing_record_matched_true_on_all_pass(self):
        bus, records = _make_bus()
        f1 = _make_filter_object(True)
        f2 = _make_filter_object(True)
        handler_obj = _make_handler_obj(filters=[f1, f2])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        routing_records = [r for r in records if isinstance(r, RoutingRecord)]
        assert routing_records[0].matched is True

    def test_routing_record_matched_false_on_fail(self):
        bus, records = _make_bus()
        f1 = _make_filter_object(False)
        handler_obj = _make_handler_obj(filters=[f1])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        routing_records = [r for r in records if isinstance(r, RoutingRecord)]
        assert routing_records[0].matched is False

    def test_routing_record_has_handler_ref(self):
        bus, records = _make_bus()
        f1 = _make_filter_object(True)
        handler_obj = _make_handler_obj(filters=[f1])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        routing_records = [r for r in records if isinstance(r, RoutingRecord)]
        assert routing_records[0].handler is not None
        assert routing_records[0].handler.id != ""

    def test_routing_record_has_router_path(self):
        bus, records = _make_bus()
        f1 = _make_filter_object(True)
        handler_obj = _make_handler_obj(filters=[f1])
        dp = Dispatcher(name="Dispatcher")
        dp.message.handlers.append(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        routing_records = [r for r in records if isinstance(r, RoutingRecord)]
        assert len(routing_records[0].router_path) >= 1

    def test_routing_record_kind_is_routing(self):
        bus, records = _make_bus()
        handler_obj = _make_handler_obj(filters=[_make_filter_object(True)])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        routing_records = [r for r in records if isinstance(r, RoutingRecord)]
        assert all(r.kind == RecordKind.ROUTING for r in routing_records)

    def test_routing_record_comes_after_filter_records(self):
        """RoutingRecord must be the last record emitted for this handler check."""
        bus, records = _make_bus()
        f1 = _make_filter_object(True)
        f2 = _make_filter_object(True)
        handler_obj = _make_handler_obj(filters=[f1, f2])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        assert isinstance(records[-1], RoutingRecord), "last record must be RoutingRecord"

    def test_routing_record_router_path_contains_dispatcher_name(self):
        """Router path should include the Dispatcher name when handler is on root."""
        bus, records = _make_bus()
        f1 = _make_filter_object(True)
        handler_obj = _make_handler_obj(filters=[f1])
        dp = Dispatcher(name="MyDispatcher")
        dp.message.handlers.append(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        routing_records = [r for r in records if isinstance(r, RoutingRecord)]
        path = routing_records[0].router_path
        assert "MyDispatcher" in path


# ---------------------------------------------------------------------------
# 5.5 — No filters: no FilterRecord, one RoutingRecord matched=True
# ---------------------------------------------------------------------------

class TestNoFilters:
    def test_no_filter_records_when_no_filters(self):
        bus, records = _make_bus()
        handler_obj = _make_handler_obj(filters=None)
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        filter_records = [r for r in records if isinstance(r, FilterRecord)]
        assert filter_records == []

    def test_one_routing_record_when_no_filters(self):
        bus, records = _make_bus()
        handler_obj = _make_handler_obj(filters=None)
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        routing_records = [r for r in records if isinstance(r, RoutingRecord)]
        assert len(routing_records) == 1

    def test_routing_record_matched_true_when_no_filters(self):
        bus, records = _make_bus()
        handler_obj = _make_handler_obj(filters=None)
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        routing_records = [r for r in records if isinstance(r, RoutingRecord)]
        assert routing_records[0].matched is True

    def test_empty_filters_list_behaves_same_as_none(self):
        """An empty list should behave the same as None (no FilterRecords, routing matched=True)."""
        bus, records = _make_bus()
        handler_obj = _make_handler_obj(filters=[])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)
        run_async(handler_obj.check("event"))

        filter_records = [r for r in records if isinstance(r, FilterRecord)]
        routing_records = [r for r in records if isinstance(r, RoutingRecord)]
        assert filter_records == []
        assert len(routing_records) == 1
        assert routing_records[0].matched is True


# ---------------------------------------------------------------------------
# 5.6 + 3.5 — Filter exception: re-raise unchanged, record only prior filters
# ---------------------------------------------------------------------------

class TestFilterException:
    def test_exception_reraised_unchanged(self):
        bus, _ = _make_bus()
        exc = ValueError("filter failed")
        f_raise = _make_raising_filter(exc)
        handler_obj = _make_handler_obj(filters=[f_raise])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)

        with pytest.raises(ValueError, match="filter failed"):
            run_async(handler_obj.check("event"))

    def test_exception_type_preserved(self):
        bus, _ = _make_bus()

        class CustomError(Exception):
            pass

        exc = CustomError("custom")
        f_raise = _make_raising_filter(exc)
        handler_obj = _make_handler_obj(filters=[f_raise])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)

        with pytest.raises(CustomError):
            run_async(handler_obj.check("event"))

    def test_exception_traceback_preserved(self):
        """The original exception instance (with traceback) is re-raised, not a copy."""
        bus, _ = _make_bus()
        exc = RuntimeError("original")
        f_raise = _make_raising_filter(exc)
        handler_obj = _make_handler_obj(filters=[f_raise])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)

        caught = None
        try:
            run_async(handler_obj.check("event"))
        except RuntimeError as e:
            caught = e

        assert caught is exc, "same exception instance must be raised"

    def test_filters_before_exception_are_recorded(self):
        """FilterRecords for filters evaluated before the raising filter must be emitted."""
        bus, records = _make_bus()
        f_pass = _make_filter_object(True)
        f_raise = _make_raising_filter(RuntimeError("boom"))
        handler_obj = _make_handler_obj(filters=[f_pass, f_raise])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)

        try:
            run_async(handler_obj.check("event"))
        except RuntimeError:
            pass

        filter_records = [r for r in records if isinstance(r, FilterRecord)]
        assert len(filter_records) == 1
        assert filter_records[0].result is True

    def test_no_filter_record_for_raising_filter(self):
        """The filter that raises must not produce a FilterRecord."""
        bus, records = _make_bus()
        f_raise = _make_raising_filter(RuntimeError("kaboom"))
        handler_obj = _make_handler_obj(filters=[f_raise])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)

        try:
            run_async(handler_obj.check("event"))
        except RuntimeError:
            pass

        filter_records = [r for r in records if isinstance(r, FilterRecord)]
        assert filter_records == []


# ---------------------------------------------------------------------------
# 5.7 — trace_id tagging
# ---------------------------------------------------------------------------

class TestTraceIdTagging:
    def test_records_tagged_with_active_trace_id(self):
        bus, records = _make_bus()
        f1 = _make_filter_object(True)
        handler_obj = _make_handler_obj(filters=[f1])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)

        token = _current_trace.set("test-trace-123")
        try:
            run_async(handler_obj.check("event"))
        finally:
            _current_trace.reset(token)

        assert all(r.trace_id == "test-trace-123" for r in records)

    def test_records_trace_id_is_none_when_no_active_trace(self):
        """When no update is being processed, trace_id should be None."""
        bus, records = _make_bus()
        f1 = _make_filter_object(True)
        handler_obj = _make_handler_obj(filters=[f1])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)

        # Ensure no active trace
        token = _current_trace.set(None)
        try:
            run_async(handler_obj.check("event"))
        finally:
            _current_trace.reset(token)

        assert all(r.trace_id is None for r in records)

    def test_filter_record_trace_id_matches_routing_record(self):
        """FilterRecord and RoutingRecord must share the same trace_id."""
        bus, records = _make_bus()
        f1 = _make_filter_object(True)
        f2 = _make_filter_object(True)
        handler_obj = _make_handler_obj(filters=[f1, f2])
        dp = _make_dispatcher_with_handler(handler_obj)

        wrap_handler_check(handler_obj, dp, bus)

        token = _current_trace.set("shared-trace")
        try:
            run_async(handler_obj.check("event"))
        finally:
            _current_trace.reset(token)

        trace_ids = {r.trace_id for r in records}
        assert trace_ids == {"shared-trace"}


# ---------------------------------------------------------------------------
# FilterProbe install / uninstall
# ---------------------------------------------------------------------------

class TestFilterProbeInstallUninstall:
    def test_install_wraps_handler_checks(self):
        """After install, calling handler_obj.check emits records to the bus."""
        bus, records = _make_bus()
        handler_obj = _make_handler_obj(filters=[_make_filter_object(True)])
        dp = Dispatcher(name="Dispatcher")
        dp.message.handlers.append(handler_obj)

        probe = FilterProbe(bus=bus)
        probe.install(dp)

        run_async(handler_obj.check("event"))
        assert len(records) > 0, "wrapped check must publish records"
        probe.uninstall()

    def test_uninstall_restores_original_check(self):
        """After uninstall, handler_obj.check is no longer the wrapped version.

        Bound methods are re-created on each attribute access on dataclasses, so
        identity comparison is not reliable.  We verify that the wrapper is gone
        by confirming no records are published when check is called after uninstall.
        """
        bus, records = _make_bus()
        handler_obj = _make_handler_obj(filters=[_make_filter_object(True)])
        dp = Dispatcher(name="Dispatcher")
        dp.message.handlers.append(handler_obj)

        probe = FilterProbe(bus=bus)
        probe.install(dp)
        # Wrapped: calling check emits records
        run_async(handler_obj.check("event"))
        assert len(records) > 0

        probe.uninstall()
        records.clear()

        # Unwrapped: calling the original check emits nothing to bus
        run_async(handler_obj.check("event"))
        assert records == [], "original check should not publish to bus"

    def test_probe_name_is_filters(self):
        bus, _ = _make_bus()
        probe = FilterProbe(bus=bus)
        assert probe.name == "filters"

    def test_double_uninstall_is_safe(self):
        """Calling uninstall twice should not raise."""
        bus, _ = _make_bus()
        handler_obj = _make_handler_obj(filters=[_make_filter_object(True)])
        dp = Dispatcher(name="Dispatcher")
        dp.message.handlers.append(handler_obj)

        probe = FilterProbe(bus=bus)
        probe.install(dp)
        probe.uninstall()
        probe.uninstall()  # should not raise

    def test_install_wraps_handlers_on_child_routers(self):
        """Handlers registered on a child router are also wrapped."""
        bus, records = _make_bus()
        handler_obj = _make_handler_obj(filters=[_make_filter_object(True)])
        dp = Dispatcher(name="Dispatcher")
        child = Router(name="child")
        child.message.handlers.append(handler_obj)
        dp.include_router(child)

        probe = FilterProbe(bus=bus)
        probe.install(dp)
        run_async(handler_obj.check("event"))

        routing_records = [r for r in records if isinstance(r, RoutingRecord)]
        assert len(routing_records) == 1
        probe.uninstall()

    def test_uninstall_clears_devtools_attribute(self):
        """After uninstall, the _devtools_original_check attribute is removed."""
        bus, _ = _make_bus()
        handler_obj = _make_handler_obj(filters=[_make_filter_object(True)])
        dp = Dispatcher(name="Dispatcher")
        dp.message.handlers.append(handler_obj)

        probe = FilterProbe(bus=bus)
        probe.install(dp)
        assert hasattr(handler_obj, "_devtools_original_check")

        probe.uninstall()
        assert not hasattr(handler_obj, "_devtools_original_check")
