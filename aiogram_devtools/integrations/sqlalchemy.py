"""SQLAlchemy integration: listens on engine events and emits SqlRecords."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from aiogram_devtools.config import DevToolsConfig
from aiogram_devtools.records import RecordKind, SqlRecord
from aiogram_devtools.redaction import Redactor
from aiogram_devtools.trace import current_trace_id

if TYPE_CHECKING:
    from aiogram_devtools.bus import EventBus

try:
    import sqlalchemy.event as _sa_event  # noqa: F401
    _SQLALCHEMY_AVAILABLE = True
except ImportError:
    _SQLALCHEMY_AVAILABLE = False


def _redact_params(params: Any, redactor: Redactor) -> str:
    try:
        return repr(redactor.redact(params))
    except Exception:
        return repr(params)


class SQLAlchemyCollector:
    """Registers before/after cursor execute listeners and emits one SqlRecord per query."""

    def __init__(self, config: DevToolsConfig, redactor: Redactor, engines: list | None = None) -> None:
        self._config = config
        self._redactor = redactor
        self._engines: list = list(engines) if engines else []
        self._bus: EventBus | None = None
        self._start_times: dict[int, float] = {}
        self._installed_engines: list = []

    def install(self, bus: EventBus) -> None:
        """Register listeners on all known engines. No-op if SQLAlchemy is unavailable."""
        if not _SQLALCHEMY_AVAILABLE or not self._engines or not self._config.enable_sqlalchemy:
            return
        self._bus = bus
        import sqlalchemy.event as sa_event
        for engine in self._engines:
            if engine not in self._installed_engines:
                sa_event.listen(engine, "before_cursor_execute", self._before_execute)
                sa_event.listen(engine, "after_cursor_execute", self._after_execute)
                self._installed_engines.append(engine)

    def uninstall(self) -> None:
        if not _SQLALCHEMY_AVAILABLE:
            return
        import sqlalchemy.event as sa_event
        for engine in list(self._installed_engines):
            try:
                sa_event.remove(engine, "before_cursor_execute", self._before_execute)
            except Exception:
                pass
            try:
                sa_event.remove(engine, "after_cursor_execute", self._after_execute)
            except Exception:
                pass
        self._installed_engines.clear()
        self._start_times.clear()
        self._bus = None

    def _before_execute(self, conn: Any, cursor: Any, statement: str,
                        parameters: Any, context: Any, executemany: bool) -> None:
        self._start_times[id(context)] = time.perf_counter()

    def _after_execute(self, conn: Any, cursor: Any, statement: str,
                       parameters: Any, context: Any, executemany: bool) -> None:
        if self._bus is None:
            return
        start = self._start_times.pop(id(context), None)
        duration_ms = max(0.0, (time.perf_counter() - start) * 1000.0) if start else 0.0
        try:
            raw = cursor.rowcount
            rowcount = raw if raw != -1 else None
        except Exception:
            rowcount = None
        self._bus.publish(SqlRecord(
            kind=RecordKind.SQL,
            trace_id=current_trace_id() or "",
            ts=time.time(),
            seq=0,
            statement=statement,
            params_repr=_redact_params(parameters, self._redactor),
            duration_ms=duration_ms,
            rowcount=rowcount,
        ))
