"""Builds a static snapshot of the router tree and resolves stable handler IDs."""

from __future__ import annotations

from aiogram import Dispatcher
from aiogram.dispatcher.event.handler import HandlerObject

from .records import HandlerRef, RouterNode

_UNKNOWN_MODULE = "<unknown_module>"
_UNKNOWN_QUALNAME = "<unknown_qualname>"


class RouterIntrospector:

    @staticmethod
    def build_tree(dispatcher: Dispatcher) -> RouterNode:
        """Return a RouterNode tree mirroring the dispatcher's router hierarchy."""
        return RouterIntrospector._node_for(dispatcher)

    @staticmethod
    def _node_for(router) -> RouterNode:
        handlers: list[HandlerRef] = []
        observed_types: list[str] = []

        for event_type, observer in router.observers.items():
            if observer.handlers:
                observed_types.append(event_type)
                for handler_obj in observer.handlers:
                    handlers.append(RouterIntrospector.handler_ref(handler_obj))

        children = [RouterIntrospector._node_for(child) for child in router.sub_routers]

        return RouterNode(
            name=router.name or "",
            handlers=handlers,
            children=children,
            observers=observed_types,
        )

    @staticmethod
    def handler_ref(handler: HandlerObject) -> HandlerRef:
        """Return a stable HandlerRef for handler. Uses placeholders if introspection fails."""
        callback = handler.callback
        try:
            module: str = callback.__module__ or _UNKNOWN_MODULE
        except AttributeError:
            module = _UNKNOWN_MODULE
        try:
            qualname: str = callback.__qualname__ or _UNKNOWN_QUALNAME
        except AttributeError:
            qualname = _UNKNOWN_QUALNAME
        return HandlerRef(id=f"{module}:{qualname}", name=qualname, module=module)
