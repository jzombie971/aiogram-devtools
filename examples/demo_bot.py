r"""Demo bot that exercises the full aiogram-devtools features

Run it, then open the panel at http://127.0.0.1:8001/ and watch records
stream in as you interact with the bot.

What this demo triggers, and which devtools feature it validates:

  /start            -> UpdateRecord + RoutingRecord + DiRecord + MiddlewareRecord
  /menu             -> inline keyboard (KeyboardPreview in the panel)
  button presses    -> CallbackQuery capture + routing
  /form             -> FSM state transitions + data diffs (FsmRecord)
  /db               -> SQLAlchemy queries (SqlRecord)
  /http             -> outbound calls via httpx / aiohttp / requests / urllib
                       (HttpRecord, Telegram traffic filtered out)
  /admin            -> custom IsAdmin filter (FilterRecord) on a nested router
  /boom             -> handler exception (ErrorRecord), re-raised unchanged

The bot token is read from the BOT_TOKEN environment variable.

    Windows (cmd):   set BOT_TOKEN=123:abc && python examples\demo_bot.py
    PowerShell:      $env:BOT_TOKEN="123:abc"; python examples\demo_bot.py
    Linux/macOS:     BOT_TOKEN=123:abc python examples/demo_bot.py
"""

from __future__ import annotations

import asyncio
import logging
import os
import urllib.request
from typing import Any, Awaitable, Callable

import aiohttp
import httpx
import requests
from sqlalchemy import create_engine, text

from aiogram import Bot, Dispatcher, F, Router, BaseMiddleware
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command, BaseFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    TelegramObject,
)

from aiogram_devtools import setup_devtools

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("demo_bot")

# A small set of "admin" user ids for the IsAdmin filter demo.  Put your own
# Telegram id here to see the admin handler match; otherwise it stays unmatched
# (which is itself useful to observe in the Filters tab).
ADMIN_IDS: set[int] = set()


# ---------------------------------------------------------------------------
# Middlewares (validate MiddlewareRecord timing + data_changes + DI sources)
# ---------------------------------------------------------------------------


class RequestIdMiddleware(BaseMiddleware):
    """Outer middleware: stamps a per-update request id into workflow data."""

    def __init__(self) -> None:
        self._counter = 0

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        self._counter += 1
        data["request_id"] = f"req-{self._counter}"
        return await handler(event, data)


class FakeDbSessionMiddleware(BaseMiddleware):
    """Inner middleware: injects a 'db' dependency so the DI inspector has
    something to show and the provider registry records the source."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        data["db"] = {"connection": "fake-session"}
        return await handler(event, data)


# ---------------------------------------------------------------------------
# Custom filter (validate FilterRecord)
# ---------------------------------------------------------------------------


class IsAdmin(BaseFilter):
    async def __call__(self, event: Message) -> bool:
        user = event.from_user
        return bool(user and user.id in ADMIN_IDS)


# ---------------------------------------------------------------------------
# FSM (validate FsmRecord: state transitions + data diffs)
# ---------------------------------------------------------------------------


class Form(StatesGroup):
    name = State()
    age = State()


# ---------------------------------------------------------------------------
# Routers (validate nested router tree + routing path)
# ---------------------------------------------------------------------------

user_router = Router(name="user")
admin_router = Router(name="admin")


# -- user router handlers ----------------------------------------------------


@user_router.message(Command("start"))
async def cmd_start(message: Message, request_id: str, db: dict) -> None:
    # `request_id` and `db` are injected by middlewares -> appear in DI tab.
    await message.answer(
        f"Hi! I'm the devtools demo bot.\n"
        f"request_id={request_id}, db={db['connection']}\n\n"
        "Try: /menu /form /db /http /admin /boom"
    )


@user_router.message(Command("menu"))
async def cmd_menu(message: Message) -> None:
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Ping", callback_data="ping"),
                InlineKeyboardButton(text="Pong", callback_data="pong"),
            ],
            [InlineKeyboardButton(text="Docs", url="https://docs.aiogram.dev")],
        ]
    )
    await message.answer("Inline keyboard (rendered in the panel):", reply_markup=kb)


@user_router.callback_query(F.data.in_({"ping", "pong"}))
async def on_ping_pong(callback: CallbackQuery) -> None:
    await callback.answer(f"You pressed: {callback.data}")
    if callback.message:
        await callback.message.answer(f"callback -> {callback.data}")


# -- FSM flow ----------------------------------------------------------------


@user_router.message(Command("form"))
async def form_start(message: Message, state: FSMContext) -> None:
    await state.set_state(Form.name)
    await message.answer("What's your name?")


@user_router.message(Form.name)
async def form_name(message: Message, state: FSMContext) -> None:
    await state.update_data(name=message.text)
    await state.set_state(Form.age)
    await message.answer("How old are you?")


@user_router.message(Form.age)
async def form_age(message: Message, state: FSMContext) -> None:
    await state.update_data(age=message.text)
    data = await state.get_data()
    await state.set_state(None)
    await message.answer(f"Saved! name={data.get('name')}, age={data.get('age')}")


# -- SQL flow ----------------------------------------------------------------


@user_router.message(Command("db"))
async def cmd_db(message: Message, engine) -> None:
    # `engine` is injected by a middleware wired in main() so it correlates
    # to this update's trace.  Each execute() emits one SqlRecord.
    with engine.connect() as conn:
        conn.execute(text("INSERT INTO visits(user_id) VALUES (:uid)"), {"uid": message.from_user.id})
        conn.commit()
        total = conn.execute(text("SELECT COUNT(*) FROM visits")).scalar_one()
    await message.answer(f"DB ok. Total visits recorded: {total}")


# -- HTTP flow ---------------------------------------------------------------


@user_router.message(Command("http"))
async def cmd_http(message: Message) -> None:
    # Four different clients -> four HttpRecords (Telegram API calls are
    # filtered out, so the bot's own answer() does not appear here).
    async with httpx.AsyncClient(timeout=10) as client:
        await client.get("https://httpbin.org/get")

    async with aiohttp.ClientSession() as session:
        async with session.get("https://httpbin.org/uuid") as resp:
            await resp.read()

    # requests + urllib are blocking; run them off the event loop.
    await asyncio.to_thread(requests.get, "https://httpbin.org/user-agent", timeout=10)
    await asyncio.to_thread(_urllib_get, "https://httpbin.org/headers")

    await message.answer("Made 4 outbound calls (httpx, aiohttp, requests, urllib).")


def _urllib_get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=10) as resp:  # noqa: S310
        return resp.read()


# -- error flow --------------------------------------------------------------


@user_router.message(Command("boom"))
async def cmd_boom(message: Message) -> None:
    raise RuntimeError("Intentional explosion for the Errors tab")


# -- admin router (nested, gated by IsAdmin filter) --------------------------


@admin_router.message(Command("admin"), IsAdmin())
async def cmd_admin(message: Message) -> None:
    await message.answer("Welcome, admin. (IsAdmin filter passed)")


# ---------------------------------------------------------------------------
# Engine-injection middleware (so /db queries correlate to the update trace)
# ---------------------------------------------------------------------------


class EngineMiddleware(BaseMiddleware):
    def __init__(self, engine) -> None:
        self._engine = engine

    async def __call__(self, handler, event, data):
        data["engine"] = self._engine
        return await handler(event, data)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


async def main() -> None:
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise SystemExit(
            "Set BOT_TOKEN before running:\n"
            "  PowerShell: $env:BOT_TOKEN='<token>'; python examples\\demo_bot.py"
        )

    # A single in-memory SQLite engine shared across the process.
    engine = create_engine("sqlite:///demo_bot.db", future=True)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS visits (id INTEGER PRIMARY KEY, user_id INTEGER)"))

    bot = Bot(token, default=DefaultBotProperties(parse_mode="HTML"))
    dp = Dispatcher()

    # Middlewares: outer stamps request_id; inner injects db + engine.
    dp.update.outer_middleware(RequestIdMiddleware())
    user_router.message.middleware(FakeDbSessionMiddleware())
    user_router.message.middleware(EngineMiddleware(engine))

    # Wire the router tree: Dispatcher -> user_router -> admin_router.
    user_router.include_router(admin_router)
    dp.include_router(user_router)

    # Attach devtools (registers startup/shutdown hooks on the dispatcher).
    dt = setup_devtools(dp, bot)

    # Register the SQLAlchemy engine for SQL monitoring via the public API.
    # Listeners are installed automatically when devtools starts.
    dt.add_sqlalchemy_engine(engine)

    logger.info("Panel will be available at http://127.0.0.1:8001/")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
