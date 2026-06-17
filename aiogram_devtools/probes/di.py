"""DiProbe: wraps handler callbacks to emit DiRecords showing injected dependencies."""

from __future__ import annotations

import inspect
import time
from typing import Any

from aiogram import Dispatcher
from aiogram.dispatcher.event.handler import HandlerObject

from aiogram_devtools.bus import EventBus
from aiogram_devtools.introspect import RouterIntrospector
from aiogram_devtools.records import DiRecord, RecordKind
from aiogram_devtools.trace import current_trace_id

_UNKNOWN_SOURCE = "unknown"


def _get_param_names(callback: Any) -> list[str]:
    """Return positional/keyword parameter names of callback, skipping self/cls."""
    try:
        sig = inspect.signature(callback)
    except (ValueError, TypeError):
        return []
    return [
        name for name, param in sig.parameters.items()
        if param.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
        and name not in ("self", "cls")
    ]


def capture_di(handler_obj: HandlerObject, bus: EventBus, provider_registry: dict[str, str]) -> None:
    """Wrap handler_obj.callback to emit a DiRecord on each call."""
    original_callback = handler_obj.callback
    param_names = _get_param_names(original_callback)
    handler_ref = RouterIntrospector.handler_ref(handler_obj)

    async def _wrapped(*args: Any, **kwargs: Any) -> Any:
        # forward *args so aiogram can pass the event positionally
        result = await original_callback(*args, **kwargs)

        injected = {
            name: f"{type(kwargs[name]).__name__} @ {provider_registry.get(name, _UNKNOWN_SOURCE)}"
            for name in param_names
            if name in kwargs
        }
        bus.publish(DiRecord(
            kind=RecordKind.DI, trace_id=current_trace_id() or "", ts=time.time(), seq=0,
            handler=handler_ref, injected=injected,
        ))
        return result

    _wrapped.__name__ = getattr(original_callback, "__name__", "_di_wrapped")
    _wrapped.__qualname__ = getattr(original_callback, "__qualname__", "_di_wrapped")
    _wrapped.__module__ = getattr(original_callback, "__module__", _wrapped.__module__)

    handler_obj.callback = _wrapped  # type: ignore[method-assign]
    handler_obj._devtools_original_callback = original_callback  # type: ignore[attr-defined]


class DiProbe:
    """Wraps every handler callback on install and restores originals on uninstall."""

    name = "di"

    def __init__(self, bus: EventBus, provider_registry: dict[str, str]) -> None:
        self._bus = bus
        self._provider_registry = provider_registry
        self._wrapped: list[HandlerObject] = []

    def _walk_router(self, router: Any) -> None:
        for observer in router.observers.values():
            for handler_obj in observer.handlers:
                capture_di(handler_obj, self._bus, self._provider_registry)
                self._wrapped.append(handler_obj)
        for child in router.sub_routers:
            self._walk_router(child)

    def install(self, dispatcher: Dispatcher) -> None:
        self._walk_router(dispatcher)

    def uninstall(self) -> None:
        for handler_obj in reversed(self._wrapped):
            original = getattr(handler_obj, "_devtools_original_callback", None)
            if original is not None:
                handler_obj.callback = original  # type: ignore[method-assign]
                try:
                    del handler_obj._devtools_original_callback  # type: ignore[attr-defined]
                except AttributeError:
                    pass
        self._wrapped.clear()
