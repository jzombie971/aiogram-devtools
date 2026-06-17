"""All record dataclasses shared by the bus, store, and WebSocket feed.

Every record carries a trace_id that ties together all events from one update.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class RecordKind(str, Enum):
    UPDATE = "update"
    ROUTING = "routing"
    FILTER = "filter"
    MIDDLEWARE = "middleware"
    FSM = "fsm"
    DI = "di"
    SQL = "sql"
    HTTP = "http"
    ERROR = "error"


@dataclass
class Record:
    kind: RecordKind
    trace_id: str   # shared by all records from one update
    ts: float       # wall-clock epoch seconds
    seq: int        # monotonically increasing across the whole process


@dataclass
class UpdateRecord(Record):
    update_id: int = 0
    event_type: str = ""        # "message" | "callback_query" | …
    summary: str = ""           # e.g. 'Message: "/start" from 555'
    raw: dict | None = None     # full redacted update JSON; None if capture is off
    user_id: int | None = None
    chat_id: int | None = None
    duration_ms: float | None = None  # set on the finalise record after handling
    outcome: str | None = None        # "handled" | "unhandled" | "error"


@dataclass
class RoutingRecord(Record):
    router_path: list[str] = field(default_factory=list)  # ["Dispatcher", "user", "cmd_start"]
    handler: HandlerRef | None = None
    matched: bool = False


@dataclass
class FilterRecord(Record):
    handler: HandlerRef | None = None
    filter_repr: str = ""       # human-readable filter name, e.g. "Command(/start)"
    result: bool = False
    resolved: dict | None = None  # extra data returned by a magic filter


@dataclass
class MiddlewareRecord(Record):
    name: str = ""              # e.g. "LoggingMiddleware"
    scope: str = ""             # "outer" | "inner"
    event_type: str = ""
    duration_ms: float = 0.0
    order: int = 0              # zero-based position in the chain
    # workflow `data` keys this middleware added or changed (key names only, no values)
    data_changes: list[str] = field(default_factory=list)


@dataclass
class FsmRecord(Record):
    user_id: int | None = None
    chat_id: int | None = None
    kind_of_change: str = ""    # "state" | "data"
    old_state: str | None = None
    new_state: str | None = None
    data: dict | None = None    # current state-data snapshot (redacted)
    # Present only for kind_of_change=="data":
    # {"added": {k: v}, "changed": {k: {"old": v, "new": v}}, "removed": {k: v}}
    data_diff: dict | None = None


@dataclass
class DiRecord(Record):
    handler: HandlerRef | None = None
    # param name -> "type @ source", e.g. {"session": "AsyncSession @ DBMiddleware"}
    injected: dict[str, str] = field(default_factory=dict)


@dataclass
class SqlRecord(Record):
    statement: str = ""
    params_repr: str = ""
    duration_ms: float = 0.0
    rowcount: int | None = None  # None when the driver doesn't report it


@dataclass
class HttpRecord(Record):
    client: str = ""            # "httpx" | "aiohttp" | "requests" | "urllib"
    method: str = ""
    url: str = ""
    host: str = ""
    status: int | None = None   # None on connection error
    duration_ms: float = 0.0


@dataclass
class ErrorRecord(Record):
    exc_type: str = ""
    message: str = ""
    traceback: str = ""
    handler: HandlerRef | None = None
    user_id: int | None = None


@dataclass(frozen=True)
class HandlerRef:
    id: str      # "myapp.handlers:cmd_start"
    name: str    # "cmd_start"
    module: str


@dataclass
class RouterNode:
    name: str
    handlers: list[HandlerRef]
    children: list[RouterNode]
    observers: list[str]  # event types this router observes


@dataclass
class StoreStats:
    heatmap: dict[str, int]                 # handler id -> call count
    slow_handlers: list[tuple[str, float]]  # (handler id, p95 ms), sorted slowest first
