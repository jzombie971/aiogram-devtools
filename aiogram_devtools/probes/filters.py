"""FilterProbe: wraps handler checks to emit FilterRecords and RoutingRecords."""

from __future__ import annotations

import time
from typing import Any

from aiogram import Dispatcher
from aiogram.dispatcher.event.handler import HandlerObject

from aiogram_devtools.bus import EventBus
from aiogram_devtools.introspect import RouterIntrospector
from aiogram_devtools.records import FilterRecord, RecordKind, RoutingRecord
from aiogram_devtools.trace import current_trace_id


def _describe_filter(callback: Any) -> str:
    """Return a human-readable filter name instead of a raw object repr."""
    # Magic filters are bound methods; unwrap to the actual object
    target = getattr(callback, "__self__", callback)

    # aiogram Command filter exposes its configured commands
    commands = getattr(target, "commands", None)
    if commands:
        try:
            parts = [str(getattr(c, "pattern", None) or c) for c in commands]
            if parts:
                return "Command(" + ", ".join(parts) + ")"
        except Exception:
            pass

    # use str() when it gives something readable (e.g. "<State 'Form:name'>")
    try:
        text = str(target)
        if " object at 0x" not in text and not text.startswith("<bound method"):
            return text
    except Exception:
        pass

    return type(target).__name__


def _build_router_path(handler_obj: HandlerObject, dispatcher: Dispatcher) -> list[str]:
    """Return [router_names..., handler_qualname] for this handler."""
    qualname = getattr(handler_obj.callback, "__qualname__", repr(handler_obj.callback))

    def _search(router, path: list[str]) -> list[str] | None:
        current = path + [router.name or hex(id(router))]
        for observer in router.observers.values():
            for h in observer.handlers:
                if h is handler_obj:
                    return current + [qualname]
        for child in router.sub_routers:
            result = _search(child, current)
            if result is not None:
                return result
        return None

    return _search(dispatcher, []) or [qualname]


def wrap_handler_check(handler_obj: HandlerObject, dispatcher: Dispatcher, bus: EventBus) -> None:
    """Replace handler_obj.check with a version that emits filter and routing records."""
    original_check = handler_obj.check
    router_path = _build_router_path(handler_obj, dispatcher)
    handler_ref = RouterIntrospector.handler_ref(handler_obj)

    async def _wrapped_check(*args: Any, **kwargs: Any) -> tuple[bool, dict[str, Any]]:
        trace_id = current_trace_id()
        filters = handler_obj.filters or []

        if not filters:
            bus.publish(RoutingRecord(
                kind=RecordKind.ROUTING, trace_id=trace_id, ts=time.time(), seq=0,
                router_path=list(router_path), handler=handler_ref, matched=True,
            ))
            return True, kwargs

        passed = True
        for event_filter in filters:
            try:
                check = await event_filter.call(*args, **kwargs)
            except Exception:
                raise  # re-raise unchanged; only filters evaluated before this are recorded

            result = bool(check)
            bus.publish(FilterRecord(
                kind=RecordKind.FILTER, trace_id=trace_id, ts=time.time(), seq=0,
                handler=handler_ref,
                filter_repr=_describe_filter(event_filter.callback),
                result=result,
                resolved=check if isinstance(check, dict) else None,
            ))

            if not result:
                passed = False
                break
            if isinstance(check, dict):
                kwargs.update(check)

        bus.publish(RoutingRecord(
            kind=RecordKind.ROUTING, trace_id=trace_id, ts=time.time(), seq=0,
            router_path=list(router_path), handler=handler_ref, matched=passed,
        ))
        return passed, kwargs

    handler_obj.check = _wrapped_check  # type: ignore[method-assign]
    handler_obj._devtools_original_check = original_check  # type: ignore[attr-defined]


class FilterProbe:
    """Wraps every handler's check method on install and restores it on uninstall."""

    name = "filters"

    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self._wrapped: list[HandlerObject] = []

    def _walk_router(self, router: Any, dispatcher: Dispatcher) -> None:
        for observer in router.observers.values():
            for handler_obj in observer.handlers:
                wrap_handler_check(handler_obj, dispatcher, self._bus)
                self._wrapped.append(handler_obj)
        for child in router.sub_routers:
            self._walk_router(child, dispatcher)

    def install(self, dispatcher: Dispatcher) -> None:
        self._walk_router(dispatcher, dispatcher)

    def uninstall(self) -> None:
        for handler_obj in reversed(self._wrapped):
            original = getattr(handler_obj, "_devtools_original_check", None)
            if original is not None:
                handler_obj.check = original  # type: ignore[method-assign]
                try:
                    del handler_obj._devtools_original_check  # type: ignore[attr-defined]
                except AttributeError:
                    pass
        self._wrapped.clear()
