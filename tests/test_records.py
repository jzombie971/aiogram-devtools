"""Tests for RecordKind enum and all record dataclasses."""

import dataclasses
import pytest

from aiogram_devtools.records import (
    DiRecord,
    ErrorRecord,
    FilterRecord,
    FsmRecord,
    HandlerRef,
    HttpRecord,
    MiddlewareRecord,
    Record,
    RecordKind,
    RouterNode,
    RoutingRecord,
    SqlRecord,
    StoreStats,
    UpdateRecord,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _base_kwargs(**overrides):
    """Return minimal keyword arguments for the shared Record envelope."""
    base = dict(kind=RecordKind.UPDATE, trace_id="t-1", ts=1.0, seq=1)
    base.update(overrides)
    return base


def _handler_ref(suffix: str = "h") -> HandlerRef:
    return HandlerRef(
        id=f"mod:{suffix}",
        name=suffix,
        module="mod",
    )


# ---------------------------------------------------------------------------
# RecordKind
# ---------------------------------------------------------------------------

class TestRecordKind:
    def test_all_values_exist(self):
        expected = {
            "UPDATE", "ROUTING", "FILTER", "MIDDLEWARE",
            "FSM", "DI", "SQL", "HTTP", "ERROR",
        }
        assert {m.name for m in RecordKind} == expected

    def test_string_values(self):
        assert RecordKind.UPDATE == "update"
        assert RecordKind.ROUTING == "routing"
        assert RecordKind.FILTER == "filter"
        assert RecordKind.MIDDLEWARE == "middleware"
        assert RecordKind.FSM == "fsm"
        assert RecordKind.DI == "di"
        assert RecordKind.SQL == "sql"
        assert RecordKind.HTTP == "http"
        assert RecordKind.ERROR == "error"

    def test_is_str_subclass(self):
        assert isinstance(RecordKind.UPDATE, str)

    def test_count(self):
        assert len(RecordKind) == 9


# ---------------------------------------------------------------------------
# Record base
# ---------------------------------------------------------------------------

class TestRecord:
    def test_instantiation(self):
        r = Record(kind=RecordKind.UPDATE, trace_id="abc", ts=1.5, seq=42)
        assert r.kind is RecordKind.UPDATE
        assert r.trace_id == "abc"
        assert r.ts == 1.5
        assert r.seq == 42


# ---------------------------------------------------------------------------
# UpdateRecord
# ---------------------------------------------------------------------------

class TestUpdateRecord:
    def test_minimal_instantiation(self):
        r = UpdateRecord(**_base_kwargs())
        assert r.update_id == 0
        assert r.event_type == ""
        assert r.summary == ""
        assert r.raw is None
        assert r.user_id is None
        assert r.chat_id is None
        assert r.duration_ms is None
        assert r.outcome is None

    def test_full_instantiation(self):
        r = UpdateRecord(
            **_base_kwargs(kind=RecordKind.UPDATE),
            update_id=7,
            event_type="message",
            summary='Message: "/start" from 555',
            raw={"update_id": 7},
            user_id=555,
            chat_id=555,
            duration_ms=12.5,
            outcome="handled",
        )
        assert r.update_id == 7
        assert r.event_type == "message"
        assert r.summary == 'Message: "/start" from 555'
        assert r.raw == {"update_id": 7}
        assert r.user_id == 555
        assert r.chat_id == 555
        assert r.duration_ms == 12.5
        assert r.outcome == "handled"

    def test_is_record_subclass(self):
        r = UpdateRecord(**_base_kwargs())
        assert isinstance(r, Record)


# ---------------------------------------------------------------------------
# RoutingRecord
# ---------------------------------------------------------------------------

class TestRoutingRecord:
    def test_minimal_instantiation(self):
        r = RoutingRecord(**_base_kwargs(kind=RecordKind.ROUTING))
        assert r.router_path == []
        assert r.handler is None
        assert r.matched is False

    def test_full_instantiation(self):
        ref = _handler_ref()
        r = RoutingRecord(
            **_base_kwargs(kind=RecordKind.ROUTING),
            router_path=["Dispatcher", "users"],
            handler=ref,
            matched=True,
        )
        assert r.router_path == ["Dispatcher", "users"]
        assert r.handler is ref
        assert r.matched is True

    def test_router_path_default_is_independent(self):
        r1 = RoutingRecord(**_base_kwargs(kind=RecordKind.ROUTING))
        r2 = RoutingRecord(**_base_kwargs(kind=RecordKind.ROUTING))
        r1.router_path.append("X")
        assert r2.router_path == []


# ---------------------------------------------------------------------------
# FilterRecord
# ---------------------------------------------------------------------------

class TestFilterRecord:
    def test_minimal_instantiation(self):
        r = FilterRecord(**_base_kwargs(kind=RecordKind.FILTER))
        assert r.handler is None
        assert r.filter_repr == ""
        assert r.result is False
        assert r.resolved is None

    def test_full_instantiation(self):
        ref = _handler_ref()
        r = FilterRecord(
            **_base_kwargs(kind=RecordKind.FILTER),
            handler=ref,
            filter_repr='F.text == "/start"',
            result=True,
            resolved={"text": "/start"},
        )
        assert r.handler is ref
        assert r.filter_repr == 'F.text == "/start"'
        assert r.result is True
        assert r.resolved == {"text": "/start"}


# ---------------------------------------------------------------------------
# MiddlewareRecord
# ---------------------------------------------------------------------------

class TestMiddlewareRecord:
    def test_minimal_instantiation(self):
        r = MiddlewareRecord(**_base_kwargs(kind=RecordKind.MIDDLEWARE))
        assert r.name == ""
        assert r.scope == ""
        assert r.event_type == ""
        assert r.duration_ms == 0.0
        assert r.order == 0
        assert r.data_changes == []

    def test_data_changes_default_is_independent(self):
        r1 = MiddlewareRecord(**_base_kwargs(kind=RecordKind.MIDDLEWARE))
        r2 = MiddlewareRecord(**_base_kwargs(kind=RecordKind.MIDDLEWARE))
        r1.data_changes.append("session")
        assert r2.data_changes == []

    def test_full_instantiation(self):
        r = MiddlewareRecord(
            **_base_kwargs(kind=RecordKind.MIDDLEWARE),
            name="LoggingMiddleware",
            scope="outer",
            event_type="message",
            duration_ms=3.14,
            order=2,
            data_changes=["session", "user"],
        )
        assert r.name == "LoggingMiddleware"
        assert r.scope == "outer"
        assert r.event_type == "message"
        assert r.duration_ms == 3.14
        assert r.order == 2
        assert r.data_changes == ["session", "user"]


# ---------------------------------------------------------------------------
# FsmRecord
# ---------------------------------------------------------------------------

class TestFsmRecord:
    def test_minimal_instantiation(self):
        r = FsmRecord(**_base_kwargs(kind=RecordKind.FSM))
        assert r.user_id is None
        assert r.chat_id is None
        assert r.kind_of_change == ""
        assert r.old_state is None
        assert r.new_state is None
        assert r.data is None
        assert r.data_diff is None

    def test_full_instantiation(self):
        r = FsmRecord(
            **_base_kwargs(kind=RecordKind.FSM),
            user_id=1,
            chat_id=2,
            kind_of_change="state",
            old_state=None,
            new_state="Form:name",
            data={"step": "name"},
            data_diff={"added": {"step": "name"}, "changed": {}, "removed": {}},
        )
        assert r.user_id == 1
        assert r.kind_of_change == "state"
        assert r.new_state == "Form:name"
        assert r.data_diff is not None


# ---------------------------------------------------------------------------
# DiRecord
# ---------------------------------------------------------------------------

class TestDiRecord:
    def test_minimal_instantiation(self):
        r = DiRecord(**_base_kwargs(kind=RecordKind.DI))
        assert r.handler is None
        assert r.injected == {}

    def test_injected_default_is_independent(self):
        r1 = DiRecord(**_base_kwargs(kind=RecordKind.DI))
        r2 = DiRecord(**_base_kwargs(kind=RecordKind.DI))
        r1.injected["x"] = "int @ mw"
        assert "x" not in r2.injected

    def test_full_instantiation(self):
        ref = _handler_ref()
        r = DiRecord(
            **_base_kwargs(kind=RecordKind.DI),
            handler=ref,
            injected={"session": "AsyncSession @ DBMiddleware"},
        )
        assert r.handler is ref
        assert r.injected == {"session": "AsyncSession @ DBMiddleware"}


# ---------------------------------------------------------------------------
# SqlRecord
# ---------------------------------------------------------------------------

class TestSqlRecord:
    def test_minimal_instantiation(self):
        r = SqlRecord(**_base_kwargs(kind=RecordKind.SQL))
        assert r.statement == ""
        assert r.params_repr == ""
        assert r.duration_ms == 0.0
        assert r.rowcount is None

    def test_full_instantiation(self):
        r = SqlRecord(
            **_base_kwargs(kind=RecordKind.SQL),
            statement="SELECT 1",
            params_repr="()",
            duration_ms=0.5,
            rowcount=1,
        )
        assert r.statement == "SELECT 1"
        assert r.rowcount == 1


# ---------------------------------------------------------------------------
# HttpRecord
# ---------------------------------------------------------------------------

class TestHttpRecord:
    def test_minimal_instantiation(self):
        r = HttpRecord(**_base_kwargs(kind=RecordKind.HTTP))
        assert r.client == ""
        assert r.method == ""
        assert r.url == ""
        assert r.host == ""
        assert r.status is None
        assert r.duration_ms == 0.0

    def test_full_instantiation(self):
        r = HttpRecord(
            **_base_kwargs(kind=RecordKind.HTTP),
            client="httpx",
            method="GET",
            url="https://example.com/api",
            host="example.com",
            status=200,
            duration_ms=42.0,
        )
        assert r.client == "httpx"
        assert r.method == "GET"
        assert r.status == 200


# ---------------------------------------------------------------------------
# ErrorRecord
# ---------------------------------------------------------------------------

class TestErrorRecord:
    def test_minimal_instantiation(self):
        r = ErrorRecord(**_base_kwargs(kind=RecordKind.ERROR))
        assert r.exc_type == ""
        assert r.message == ""
        assert r.traceback == ""
        assert r.handler is None
        assert r.user_id is None

    def test_full_instantiation(self):
        ref = _handler_ref()
        r = ErrorRecord(
            **_base_kwargs(kind=RecordKind.ERROR),
            exc_type="ValueError",
            message="bad input",
            traceback="Traceback ...",
            handler=ref,
            user_id=99,
        )
        assert r.exc_type == "ValueError"
        assert r.handler is ref
        assert r.user_id == 99


# ---------------------------------------------------------------------------
# HandlerRef (frozen)
# ---------------------------------------------------------------------------

class TestHandlerRef:
    def test_instantiation(self):
        ref = HandlerRef(id="mod:fn", name="fn", module="mod")
        assert ref.id == "mod:fn"
        assert ref.name == "fn"
        assert ref.module == "mod"

    def test_frozen(self):
        ref = HandlerRef(id="mod:fn", name="fn", module="mod")
        with pytest.raises((dataclasses.FrozenInstanceError, AttributeError)):
            ref.name = "other"  # type: ignore[misc]

    def test_equality(self):
        r1 = HandlerRef(id="mod:fn", name="fn", module="mod")
        r2 = HandlerRef(id="mod:fn", name="fn", module="mod")
        assert r1 == r2

    def test_hashable(self):
        ref = HandlerRef(id="mod:fn", name="fn", module="mod")
        s = {ref}
        assert ref in s


# ---------------------------------------------------------------------------
# RouterNode
# ---------------------------------------------------------------------------

class TestRouterNode:
    def test_instantiation(self):
        child = RouterNode(
            name="child_router",
            handlers=[],
            children=[],
            observers=["message"],
        )
        root = RouterNode(
            name="Dispatcher",
            handlers=[_handler_ref()],
            children=[child],
            observers=["message", "callback_query"],
        )
        assert root.name == "Dispatcher"
        assert len(root.children) == 1
        assert root.children[0] is child
        assert len(root.observers) == 2


# ---------------------------------------------------------------------------
# StoreStats
# ---------------------------------------------------------------------------

class TestStoreStats:
    def test_instantiation(self):
        stats = StoreStats(
            heatmap={"mod:fn": 5},
            slow_handlers=[("mod:fn", 123.4)],
        )
        assert stats.heatmap == {"mod:fn": 5}
        assert stats.slow_handlers == [("mod:fn", 123.4)]

    def test_empty(self):
        stats = StoreStats(heatmap={}, slow_handlers=[])
        assert stats.heatmap == {}
        assert stats.slow_handlers == []


# ---------------------------------------------------------------------------
# Import sanity — all expected names are importable from records module
# ---------------------------------------------------------------------------

def test_module_exports():
    import aiogram_devtools.records as rec_mod
    expected_names = [
        "RecordKind", "Record", "UpdateRecord", "RoutingRecord",
        "FilterRecord", "MiddlewareRecord", "FsmRecord", "DiRecord",
        "SqlRecord", "HttpRecord", "ErrorRecord",
        "HandlerRef", "RouterNode", "StoreStats",
    ]
    for name in expected_names:
        assert hasattr(rec_mod, name), f"Missing export: {name}"
