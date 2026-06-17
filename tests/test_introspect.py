"""Tests for RouterIntrospector."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from aiogram import Dispatcher, Router
from aiogram.dispatcher.event.handler import HandlerObject

from aiogram_devtools.introspect import RouterIntrospector, _UNKNOWN_MODULE, _UNKNOWN_QUALNAME
from aiogram_devtools.records import HandlerRef, RouterNode


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_handler_obj(callback) -> HandlerObject:
    """Wrap a plain callable in a HandlerObject (minimal construction)."""
    return HandlerObject(callback=callback)


# build_tree

class TestBuildTree:
    def test_dispatcher_only_returns_root_node(self):
        """A bare Dispatcher produces a root RouterNode (with its own internal handler)."""
        dp = Dispatcher()
        node = RouterIntrospector.build_tree(dp)

        assert isinstance(node, RouterNode)
        # Dispatcher installs its own internal _listen_update handler on 'update'.
        # The node should have no child routers.
        assert node.children == []
        # The node itself must be a RouterNode regardless of internal handler count.
        assert isinstance(node.handlers, list)
        assert isinstance(node.observers, list)

    def test_root_name_matches_dispatcher(self):
        dp = Dispatcher(name="my_dispatcher")
        node = RouterIntrospector.build_tree(dp)
        assert node.name == "my_dispatcher"

    def test_child_router_appears_in_children(self):
        dp = Dispatcher()
        child = Router(name="child_router")
        dp.include_router(child)

        node = RouterIntrospector.build_tree(dp)

        assert len(node.children) == 1
        assert node.children[0].name == "child_router"

    def test_nested_routers_mirror_hierarchy(self):
        dp = Dispatcher(name="dp")
        level1 = Router(name="level1")
        level2 = Router(name="level2")
        level1.include_router(level2)
        dp.include_router(level1)

        node = RouterIntrospector.build_tree(dp)

        assert len(node.children) == 1
        assert node.children[0].name == "level1"
        assert len(node.children[0].children) == 1
        assert node.children[0].children[0].name == "level2"

    def test_handler_appears_in_correct_router_node(self):
        dp = Dispatcher()
        child = Router(name="child")

        async def my_handler(message):
            pass

        child.message.register(my_handler)
        dp.include_router(child)

        node = RouterIntrospector.build_tree(dp)
        child_node = node.children[0]

        assert len(child_node.handlers) == 1
        # qualname includes enclosing scope; use endswith to stay robust
        assert child_node.handlers[0].name.endswith("my_handler")

    def test_observed_event_types_populated(self):
        dp = Dispatcher()
        child = Router(name="child")

        async def msg_handler(message):
            pass

        async def cb_handler(callback_query):
            pass

        child.message.register(msg_handler)
        child.callback_query.register(cb_handler)
        dp.include_router(child)

        node = RouterIntrospector.build_tree(dp)
        child_node = node.children[0]

        assert "message" in child_node.observers
        assert "callback_query" in child_node.observers

    def test_empty_router_has_empty_observers(self):
        dp = Dispatcher()
        empty_child = Router(name="empty")
        dp.include_router(empty_child)

        node = RouterIntrospector.build_tree(dp)
        child_node = node.children[0]

        assert child_node.handlers == []
        assert child_node.observers == []

    def test_multiple_handlers_on_same_observer(self):
        dp = Dispatcher()
        child = Router(name="child")

        async def handler_a(message):
            pass

        async def handler_b(message):
            pass

        child.message.register(handler_a)
        child.message.register(handler_b)
        dp.include_router(child)

        node = RouterIntrospector.build_tree(dp)
        child_node = node.children[0]

        assert len(child_node.handlers) == 2
        # qualnames include enclosing scope; use endswith to stay robust
        handler_names = {h.name for h in child_node.handlers}
        assert any(n.endswith("handler_a") for n in handler_names)
        assert any(n.endswith("handler_b") for n in handler_names)

    def test_observers_not_listed_for_parent_when_only_child_has_handlers(self):
        """User-registered handlers on a child should not appear in the parent's lists."""
        dp = Dispatcher()
        child = Router(name="child")

        async def msg_handler(message):
            pass

        child.message.register(msg_handler)
        dp.include_router(child)

        root_node = RouterIntrospector.build_tree(dp)
        # The root (dispatcher) only has its internal 'update' observer,
        # not the child's 'message' observer.
        assert "message" not in root_node.observers
        # Children list has exactly one entry
        assert len(root_node.children) == 1
        child_node = root_node.children[0]
        assert "message" in child_node.observers


# handler_ref

class TestHandlerRef:
    def test_id_is_module_colon_qualname(self):
        async def my_func():
            pass

        ref = RouterIntrospector.handler_ref(_make_handler_obj(my_func))

        expected_id = f"{my_func.__module__}:{my_func.__qualname__}"
        assert ref.id == expected_id

    def test_module_field_matches_callback_module(self):
        async def my_func():
            pass

        ref = RouterIntrospector.handler_ref(_make_handler_obj(my_func))
        assert ref.module == my_func.__module__

    def test_name_field_matches_callback_qualname(self):
        async def my_func():
            pass

        ref = RouterIntrospector.handler_ref(_make_handler_obj(my_func))
        assert ref.name == my_func.__qualname__

    def test_stability_same_callback_produces_equal_refs(self):
        """Calling handler_ref multiple times on the same callback produces equal HandlerRefs."""
        async def stable_handler():
            pass

        obj = _make_handler_obj(stable_handler)
        ref1 = RouterIntrospector.handler_ref(obj)
        ref2 = RouterIntrospector.handler_ref(obj)

        assert ref1.id == ref2.id
        assert ref1.module == ref2.module
        assert ref1.name == ref2.name

    def test_stability_different_handler_object_same_callback(self):
        """Two HandlerObjects wrapping the same callback produce equal refs."""
        async def stable_handler():
            pass

        ref1 = RouterIntrospector.handler_ref(_make_handler_obj(stable_handler))
        ref2 = RouterIntrospector.handler_ref(_make_handler_obj(stable_handler))

        assert ref1 == ref2

    def test_different_callbacks_produce_different_refs(self):
        async def handler_x():
            pass

        async def handler_y():
            pass

        ref_x = RouterIntrospector.handler_ref(_make_handler_obj(handler_x))
        ref_y = RouterIntrospector.handler_ref(_make_handler_obj(handler_y))

        assert ref_x.id != ref_y.id


# placeholder fallback

class TestHandlerRefPlaceholders:
    def _handler_obj_with_callback(self, callback) -> HandlerObject:
        obj = object.__new__(HandlerObject)
        object.__setattr__(obj, "callback", callback)
        # Minimal HandlerObject: set required dataclass fields manually
        object.__setattr__(obj, "awaitable", False)
        object.__setattr__(obj, "params", set())
        object.__setattr__(obj, "varkw", False)
        object.__setattr__(obj, "filters", None)
        object.__setattr__(obj, "flags", {})
        return obj

    def test_missing_module_uses_placeholder(self):
        mock_cb = MagicMock(spec=[])  # no __module__ attribute
        del mock_cb.__module__  # ensure AttributeError on access

        # Re-check: MagicMock(spec=[]) won't have __module__; but we may need to be explicit
        mock_cb2 = object()  # plain object has no __module__

        obj = self._handler_obj_with_callback(mock_cb2)
        # Should not raise
        ref = RouterIntrospector.handler_ref(obj)
        assert ref.module == _UNKNOWN_MODULE
        assert _UNKNOWN_MODULE in ref.id

    def test_missing_qualname_uses_placeholder(self):
        class NoQualname:
            pass

        cb = NoQualname()
        # Ensure __qualname__ raises AttributeError when accessed
        obj = self._handler_obj_with_callback(cb)
        ref = RouterIntrospector.handler_ref(obj)
        # __qualname__ is not on instances by default, so qualname should be placeholder
        assert ref.name == _UNKNOWN_QUALNAME
        assert _UNKNOWN_QUALNAME in ref.id

    def test_no_exception_raised_for_unresolvable_handler(self):
        """handler_ref must never raise even for a completely unresolvable callback."""
        obj = self._handler_obj_with_callback(object())
        # Must not raise
        ref = RouterIntrospector.handler_ref(obj)
        assert isinstance(ref, HandlerRef)

    def test_placeholder_id_is_deterministic(self):
        """Same unresolvable callback always produces the same placeholder-based id."""
        cb = object()
        obj1 = self._handler_obj_with_callback(cb)
        obj2 = self._handler_obj_with_callback(cb)
        ref1 = RouterIntrospector.handler_ref(obj1)
        ref2 = RouterIntrospector.handler_ref(obj2)
        assert ref1.id == ref2.id
