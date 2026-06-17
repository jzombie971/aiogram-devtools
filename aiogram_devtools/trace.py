"""Per-task trace context.

Each update is processed in its own asyncio task, so any probe (filters,
middleware, FSM, SQL, HTTP) can read the active trace_id without it being
threaded through every call signature.
"""

from contextvars import ContextVar

_current_trace: ContextVar[str | None] = ContextVar("devtools_trace", default=None)


def current_trace_id() -> str | None:
    return _current_trace.get()
