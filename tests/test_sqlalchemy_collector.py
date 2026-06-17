"""Tests for SQLAlchemyCollector."""

from __future__ import annotations

import time
from contextvars import copy_context
from unittest.mock import MagicMock, patch

import pytest

from aiogram_devtools.bus import EventBus
from aiogram_devtools.config import DevToolsConfig
from aiogram_devtools.integrations.sqlalchemy import SQLAlchemyCollector, _redact_params
from aiogram_devtools.records import RecordKind, SqlRecord
from aiogram_devtools.redaction import Redactor
from aiogram_devtools.trace import _current_trace


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_collector(
    engines: list | None = None,
    secret_keys: list[str] | None = None,
    enable_sqlalchemy: bool = True,
) -> tuple[SQLAlchemyCollector, Redactor, DevToolsConfig]:
    config = DevToolsConfig(
        enable_sqlalchemy=enable_sqlalchemy,
        secret_keys=secret_keys or [],
    )
    redactor = Redactor(bot_token=None, config=config)
    collector = SQLAlchemyCollector(config=config, redactor=redactor, engines=engines)
    return collector, redactor, config


def make_mock_engine():
    """Return a unique mock object that stands in for a SQLAlchemy Engine."""
    return MagicMock(name="Engine")


def make_mock_cursor(rowcount: int = 3):
    cursor = MagicMock()
    cursor.rowcount = rowcount
    return cursor


def make_mock_context():
    return MagicMock(name="ExecutionContext")


def simulate_execute(
    collector: SQLAlchemyCollector,
    statement: str = "SELECT 1",
    parameters: object = {},
    rowcount: int = 1,
    context: object | None = None,
) -> SqlRecord | None:
    """Drive before/after execute listeners directly and return the published record."""
    if context is None:
        context = make_mock_context()
    cursor = make_mock_cursor(rowcount=rowcount)

    published: list[SqlRecord] = []
    if collector._bus:
        original_publish = collector._bus.publish

        def capture(record):
            published.append(record)
            original_publish(record)

        collector._bus.publish = capture  # type: ignore[method-assign]

    collector._before_execute(None, cursor, statement, parameters, context, False)
    collector._after_execute(None, cursor, statement, parameters, context, False)

    if collector._bus:
        collector._bus.publish = original_publish  # type: ignore[method-assign]

    return published[-1] if published else None


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------

def test_install_is_noop_when_no_engines():
    """install() with an empty engine list registers no listeners and emits nothing."""
    collector, _, _ = make_collector(engines=[])
    bus = EventBus()
    records: list = []
    bus.subscribe(records.append)
    collector.install(bus)
    # Simulate after_execute directly (no listeners registered, but bus set)
    # Manually trigger to ensure nothing is emitted because no listeners were added
    assert collector._installed_engines == []


def test_install_is_noop_when_engines_is_none():
    """install() with engines=None is also a no-op."""
    collector, _, _ = make_collector(engines=None)
    bus = EventBus()
    collector.install(bus)
    assert collector._installed_engines == []


def test_install_is_noop_when_sqlalchemy_disabled_in_config():
    """install() respects enable_sqlalchemy=False in config."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine], enable_sqlalchemy=False)
    bus = EventBus()
    collector.install(bus)
    assert collector._installed_engines == []


def test_install_is_noop_when_sqlalchemy_not_importable():
    """install() is a no-op when SQLAlchemy cannot be imported."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine])
    bus = EventBus()
    import aiogram_devtools.integrations.sqlalchemy as sa_mod
    original = sa_mod._SQLALCHEMY_AVAILABLE
    sa_mod._SQLALCHEMY_AVAILABLE = False
    try:
        collector.install(bus)
        assert collector._installed_engines == []
    finally:
        sa_mod._SQLALCHEMY_AVAILABLE = original


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------

def test_install_registers_listeners_on_each_engine():
    """Each engine gets before/after listeners registered exactly once."""
    engine1 = make_mock_engine()
    engine2 = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine1, engine2])
    bus = EventBus()

    with patch("sqlalchemy.event.listen") as mock_listen:
        collector.install(bus)

    # 2 engines × 2 events = 4 calls
    assert mock_listen.call_count == 4
    events_registered = {call.args[1] for call in mock_listen.call_args_list}
    assert events_registered == {"before_cursor_execute", "after_cursor_execute"}


def test_install_is_idempotent_for_same_engine():
    """Calling install() twice on the same engine registers listeners only once."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine])
    bus = EventBus()

    with patch("sqlalchemy.event.listen") as mock_listen:
        collector.install(bus)
        collector.install(bus)

    # Should still be 2 calls (before + after), not 4.
    assert mock_listen.call_count == 2


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------

def test_after_execute_emits_one_sql_record():
    """A completed statement produces exactly one SqlRecord on the bus."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine])
    bus = EventBus()
    records: list = []
    bus.subscribe(records.append)

    # Patch sa_event.listen so install() doesn't require a real Engine.
    with patch("sqlalchemy.event.listen"):
        collector.install(bus)

    simulate_execute(collector, statement="SELECT * FROM users")
    assert len(records) == 1
    assert isinstance(records[0], SqlRecord)


def test_sql_record_has_correct_kind():
    """Emitted record has kind == RecordKind.SQL."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine])
    bus = EventBus()
    collector._bus = bus

    record = simulate_execute(collector, statement="INSERT INTO t VALUES (1)")
    assert record is not None
    assert record.kind == RecordKind.SQL


def test_sql_record_contains_statement_text():
    """Emitted SqlRecord carries the exact statement text."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine])
    bus = EventBus()
    collector._bus = bus

    stmt = "SELECT id, name FROM users WHERE id = :id"
    record = simulate_execute(collector, statement=stmt)
    assert record is not None
    assert record.statement == stmt


def test_sql_record_duration_is_non_negative():
    """duration_ms is always >= 0."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine])
    bus = EventBus()
    collector._bus = bus

    record = simulate_execute(collector)
    assert record is not None
    assert record.duration_ms >= 0.0


def test_sql_record_rowcount_set():
    """rowcount is taken from cursor.rowcount when it is not -1."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine])
    bus = EventBus()
    collector._bus = bus

    record = simulate_execute(collector, rowcount=5)
    assert record is not None
    assert record.rowcount == 5


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------

def test_params_dict_is_redacted():
    """Dict parameters with a secret key are redacted in params_repr."""
    engine = make_mock_engine()
    collector, redactor, config = make_collector(
        engines=[engine], secret_keys=["password"]
    )
    bus = EventBus()
    collector._bus = bus

    params = {"password": "hunter2", "username": "alice"}
    record = simulate_execute(collector, parameters=params)
    assert record is not None
    assert "hunter2" not in record.params_repr
    assert "[REDACTED]" in record.params_repr


def test_params_list_included_in_repr():
    """List parameters are included as a repr string."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine])
    bus = EventBus()
    collector._bus = bus

    params = [1, 2, 3]
    record = simulate_execute(collector, parameters=params)
    assert record is not None
    assert "1" in record.params_repr


def test_params_empty_dict_repr():
    """Empty dict parameters produce a valid repr."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine])
    bus = EventBus()
    collector._bus = bus

    record = simulate_execute(collector, parameters={})
    assert record is not None
    assert record.params_repr == repr({})


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------

def test_rowcount_none_when_driver_reports_minus_one():
    """rowcount is None when cursor.rowcount is -1."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine])
    bus = EventBus()
    collector._bus = bus

    record = simulate_execute(collector, rowcount=-1)
    assert record is not None
    assert record.rowcount is None


def test_rowcount_none_when_cursor_raises():
    """rowcount is None when cursor.rowcount raises an exception."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine])
    bus = EventBus()
    collector._bus = bus

    context = make_mock_context()
    cursor = MagicMock()
    type(cursor).rowcount = property(lambda self: (_ for _ in ()).throw(Exception("not supported")))

    published: list[SqlRecord] = []
    original_publish = bus.publish

    def capture(r):
        published.append(r)
        original_publish(r)

    bus.publish = capture  # type: ignore[method-assign]
    collector._before_execute(None, cursor, "SELECT 1", {}, context, False)
    collector._after_execute(None, cursor, "SELECT 1", {}, context, False)
    bus.publish = original_publish  # type: ignore[method-assign]

    assert len(published) == 1
    assert published[0].rowcount is None


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------

def test_sql_record_carries_active_trace_id():
    """trace_id is the currently active trace when a statement completes."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine])
    bus = EventBus()
    collector._bus = bus

    records: list[SqlRecord] = []

    def ctx_run():
        token = _current_trace.set("trace-abc")
        try:
            r = simulate_execute(collector, statement="SELECT 1")
            if r:
                records.append(r)
        finally:
            _current_trace.reset(token)

    copy_context().run(ctx_run)
    assert records[0].trace_id == "trace-abc"


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------

def test_sql_record_has_empty_trace_id_when_no_active_trace():
    """trace_id is '' (empty string / ungrouped) when no trace is active."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine])
    bus = EventBus()
    collector._bus = bus

    # Ensure no active trace by running in a fresh context
    records: list[SqlRecord] = []

    def ctx_run():
        r = simulate_execute(collector, statement="SELECT 1")
        if r:
            records.append(r)

    copy_context().run(ctx_run)
    assert records[0].trace_id == ""


# ---------------------------------------------------------------------------
# uninstall
# ---------------------------------------------------------------------------

def test_uninstall_removes_listeners():
    """uninstall() removes the registered listeners from engines."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine])
    bus = EventBus()

    with patch("sqlalchemy.event.listen"):
        collector.install(bus)

    assert engine in collector._installed_engines

    with patch("sqlalchemy.event.remove") as mock_remove:
        collector.uninstall()

    assert mock_remove.call_count == 2
    assert collector._installed_engines == []


def test_uninstall_clears_start_times():
    """uninstall() clears any pending start times."""
    engine = make_mock_engine()
    collector, _, _ = make_collector(engines=[engine])
    bus = EventBus()
    collector._bus = bus
    collector._start_times[42] = time.perf_counter()

    with patch("sqlalchemy.event.remove"):
        collector.uninstall()

    assert collector._start_times == {}


# ---------------------------------------------------------------------------
# _redact_params helper
# ---------------------------------------------------------------------------

def test_redact_params_dict():
    config = DevToolsConfig(secret_keys=["secret"])
    redactor = Redactor(bot_token=None, config=config)
    result = _redact_params({"secret": "hidden", "key": "val"}, redactor)
    assert "hidden" not in result
    assert "[REDACTED]" in result


def test_redact_params_list():
    config = DevToolsConfig()
    redactor = Redactor(bot_token=None, config=config)
    result = _redact_params([1, 2, 3], redactor)
    assert "1" in result


def test_redact_params_tuple():
    config = DevToolsConfig()
    redactor = Redactor(bot_token=None, config=config)
    result = _redact_params((1, "hello"), redactor)
    assert "hello" in result
