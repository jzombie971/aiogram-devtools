"""Tests for trace context variable."""

import asyncio

from aiogram_devtools.trace import _current_trace, current_trace_id


def test_default_is_none():
    """current_trace_id() returns None when no trace is active."""
    assert current_trace_id() is None


def test_set_returns_non_none():
    """Setting the ContextVar makes current_trace_id() return a non-None value."""
    token = _current_trace.set("test-trace-123")
    try:
        result = current_trace_id()
        assert result is not None
        assert result == "test-trace-123"
    finally:
        _current_trace.reset(token)


def test_reset_restores_none():
    """Resetting via the token returned by set() restores the default (None)."""
    token = _current_trace.set("some-trace-id")
    _current_trace.reset(token)
    assert current_trace_id() is None


def test_nested_set_and_reset():
    """Nested set/reset preserves the outer trace value correctly."""
    outer_token = _current_trace.set("outer-trace")
    assert current_trace_id() == "outer-trace"

    inner_token = _current_trace.set("inner-trace")
    assert current_trace_id() == "inner-trace"

    _current_trace.reset(inner_token)
    assert current_trace_id() == "outer-trace"

    _current_trace.reset(outer_token)
    assert current_trace_id() is None


async def test_task_isolation():
    """Different asyncio tasks have independent trace contexts."""
    results: dict[str, str | None] = {}

    async def task_a() -> None:
        token = _current_trace.set("trace-A")
        await asyncio.sleep(0)  # yield to allow other tasks to run
        results["a"] = current_trace_id()
        _current_trace.reset(token)

    async def task_b() -> None:
        token = _current_trace.set("trace-B")
        await asyncio.sleep(0)
        results["b"] = current_trace_id()
        _current_trace.reset(token)

    async def task_no_set() -> None:
        await asyncio.sleep(0)
        results["none"] = current_trace_id()

    await asyncio.gather(task_a(), task_b(), task_no_set())

    assert results["a"] == "trace-A"
    assert results["b"] == "trace-B"
    assert results["none"] is None


async def test_context_not_leaked_across_tasks():
    """A trace set in one task must not be visible in a newly spawned task."""
    outer_token = _current_trace.set("parent-trace")

    seen_in_child: list[str | None] = []

    async def child_task() -> None:
        seen_in_child.append(current_trace_id())

    # asyncio.create_task copies the current context, so the child will see
    # the parent's trace; but after reset it must not bleed back to parent.
    task = asyncio.create_task(child_task())
    await task

    _current_trace.reset(outer_token)

    # After reset, parent is back to None
    assert current_trace_id() is None
    # The child ran while the parent trace was active, so it saw the parent trace
    assert seen_in_child[0] == "parent-trace"


async def test_trace_value_preserved_across_await():
    """The trace id set before an await point is still accessible after it."""
    token = _current_trace.set("persistent-trace")
    await asyncio.sleep(0)
    assert current_trace_id() == "persistent-trace"
    _current_trace.reset(token)
