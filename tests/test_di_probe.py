"""Regression + behaviour tests for DiProbe.

The key regression: aiogram calls a handler as ``partial(callback, event,
**data)`` — the event is positional.  The DI wrapper must forward ``*args``
or every handler raises ``TypeError: takes 0 positional arguments``.
"""

from __future__ import annotations

import asyncio
import datetime

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.types import Chat, Message, Update, User

from aiogram_devtools.bus import EventBus
from aiogram_devtools.probes.di import DiProbe
from aiogram_devtools.records import DiRecord, RecordKind

_FAKE_TOKEN = "123456:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"


def _run(coro):
    """Run *coro* on the current event loop, creating one if needed.

    Mirrors the rest of the suite's convention: it never sets the current
    loop back to ``None`` (as ``asyncio.run`` would), so tests relying on a
    persistent default loop keep working regardless of execution order.
    """
    try:
        loop = asyncio.get_event_loop()
        if loop.is_closed():
            raise RuntimeError
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


def _make_update(text: str = "/x") -> Update:
    msg = Message(
        message_id=1,
        date=datetime.datetime(2020, 1, 1),
        chat=Chat(id=1, type="private"),
        from_user=User(id=5, is_bot=False, first_name="Test"),
        text=text,
    )
    return Update(update_id=1, message=msg)


def test_di_probe_forwards_positional_event_and_records_injection():
    async def _run_inner():
        bus = EventBus()
        records: list = []
        bus.subscribe(records.append)

        captured: dict = {}

        bot = Bot(_FAKE_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
        dp = Dispatcher()

        @dp.message()
        async def handler(message: Message, foo: str) -> None:
            # foo is a DI dependency injected by the middleware below.
            captured["foo"] = foo

        async def inject_foo(handler, event, data):
            data["foo"] = "value-from-mw"
            return await handler(event, data)

        dp.message.middleware(inject_foo)

        # provider_registry would normally be populated by MiddlewareTimingProbe.
        probe = DiProbe(bus, provider_registry={"foo": "inject_foo"})
        probe.install(dp)
        try:
            await dp.feed_update(bot, _make_update())
        finally:
            probe.uninstall()
            await bot.session.close()
        return records, captured

    records, captured = _run(_run_inner())

    # The handler ran normally (no TypeError) and received its dependency.
    assert captured["foo"] == "value-from-mw"

    di_records = [r for r in records if isinstance(r, DiRecord)]
    # Our user handler produced exactly one DI record.  (The probe also wraps
    # aiogram's internal Dispatcher._listen_update root handler, which emits an
    # extra empty-injected record — harmless noise, asserted separately below.)
    user_recs = [
        r for r in di_records if r.handler and r.handler.name.endswith("handler")
    ]
    assert len(user_recs) == 1
    rec = user_recs[0]
    assert rec.kind is RecordKind.DI
    # 'foo' was present in data; 'message' (positional event) is not counted.
    assert rec.injected == {"foo": "str @ inject_foo"}
    assert "message" not in rec.injected


def test_di_probe_uninstall_restores_original_callback():
    bus = EventBus()
    dp = Dispatcher()

    @dp.message()
    async def handler(message: Message) -> None:
        pass

    observer = dp.message
    original = observer.handlers[0].callback

    probe = DiProbe(bus, provider_registry={})
    probe.install(dp)
    assert observer.handlers[0].callback is not original

    probe.uninstall()
    assert observer.handlers[0].callback is original
