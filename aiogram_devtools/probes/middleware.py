"""MiddlewareTimingProbe: wraps inner middlewares to measure timing and data changes."""

from __future__ import annotations

import time
from typing import Any

from aiogram import Dispatcher

from aiogram_devtools.bus import EventBus
from aiogram_devtools.config import DevToolsConfig
from aiogram_devtools.records import MiddlewareRecord, RecordKind
from aiogram_devtools.redaction import Redactor
from aiogram_devtools.trace import current_trace_id


def _event_type_from_data(data: dict[str, Any]) -> str:
    update = data.get("event_update")
    if update is not None:
        for field_name in update.model_fields_set:
            if field_name != "update_id":
                return field_name
    return ""


def _snapshot(data: dict[str, Any]) -> dict[str, Any]:
    return dict(data)


def _diff_keys(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """Return sorted list of keys that are new or whose value changed."""
    changed: list[str] = []
    for key, after_val in after.items():
        if key not in before:
            changed.append(key)
        else:
            before_val = before[key]
            if before_val is not after_val:
                try:
                    equal = before_val == after_val
                except Exception:
                    equal = False
                if not equal:
                    changed.append(key)
    return sorted(changed)


def timing_wrapper(
    mw: Any,
    name: str,
    scope: str,
    order: int,
    bus: EventBus,
    redactor: Redactor,
    provider_registry: dict[str, str],
) -> Any:
    """Wrap a middleware callable to emit a MiddlewareRecord after each call."""

    async def _wrapper(handler: Any, event: Any, data: dict[str, Any]) -> Any:
        start = time.monotonic()
        before = _snapshot(data)
        try:
            return await mw(handler, event, data)
        finally:
            duration_ms = (time.monotonic() - start) * 1000
            changes = _diff_keys(before, data)
            for key in changes:
                if key not in provider_registry:
                    provider_registry[key] = name
            bus.publish(MiddlewareRecord(
                kind=RecordKind.MIDDLEWARE,
                trace_id=current_trace_id() or "",
                ts=time.time(),
                seq=0,
                name=name,
                scope=scope,
                event_type=_event_type_from_data(data),
                duration_ms=duration_ms,
                order=order,
                data_changes=[redactor.redact(k) for k in changes],
            ))

    _wrapper.__name__ = f"_timing_{name}"
    _wrapper.__qualname__ = f"timing_wrapper.<locals>._timing_{name}"
    return _wrapper


def _middleware_name(mw: Any) -> str:
    cls = type(mw)
    if cls.__name__ not in ("function", "coroutinefunction", "method"):
        return cls.__name__
    return getattr(mw, "__name__", repr(mw))


class MiddlewareTimingProbe:
    """Wraps all inner middlewares with timing_wrapper on install.

    Exposes provider_registry so DiProbe can label injected dependencies
    with the middleware that put them into workflow data.
    """

    name = "middleware"

    def __init__(self, bus: EventBus, config: DevToolsConfig, redactor: Redactor) -> None:
        self._bus = bus
        self._config = config
        self._redactor = redactor
        self.provider_registry: dict[str, str] = {}  # data key -> middleware name
        self._reversals: list[tuple[Any, Any, Any]] = []

    def install(self, dispatcher: Dispatcher) -> None:
        for router in dispatcher.chain_head:
            for observer in router.observers.values():
                manager = observer.middleware
                for order, original in enumerate(list(manager._middlewares)):
                    mw_name = _middleware_name(original)
                    wrapped = timing_wrapper(
                        mw=original, name=mw_name, scope="inner", order=order,
                        bus=self._bus, redactor=self._redactor,
                        provider_registry=self.provider_registry,
                    )
                    idx = manager._middlewares.index(original)
                    manager._middlewares[idx] = wrapped
                    self._reversals.append((manager, wrapped, original))

    def uninstall(self) -> None:
        for manager, wrapped, original in reversed(self._reversals):
            try:
                idx = manager._middlewares.index(wrapped)
                manager._middlewares[idx] = original
            except ValueError:
                pass
        self._reversals.clear()
