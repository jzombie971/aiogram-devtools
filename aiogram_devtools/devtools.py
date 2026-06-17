"""DevTools facade: wires together all components and manages the lifecycle."""

from __future__ import annotations

import logging

from aiogram import Bot, Dispatcher

from aiogram_devtools.bus import EventBus
from aiogram_devtools.config import DevToolsConfig
from aiogram_devtools.instrumentation import Instrumentation
from aiogram_devtools.integrations.http.collector import HttpCollector
from aiogram_devtools.integrations.sqlalchemy import SQLAlchemyCollector
from aiogram_devtools.redaction import Redactor
from aiogram_devtools.store import Store
from aiogram_devtools.web.server import WebServer

logger = logging.getLogger(__name__)


class DevTools:
    """Owns the complete devtools object graph for one bot/dispatcher pair.

    Typical usage:
        dt = setup_devtools(dp, bot)
        dt.add_sqlalchemy_engine(engine)  # optional
    """

    def __init__(self, dispatcher: Dispatcher, bot: Bot, config: DevToolsConfig | None = None) -> None:
        self._dispatcher = dispatcher
        self._bot = bot
        self._config = config or DevToolsConfig()

        self._bus = EventBus()
        self._store = Store(self._config.history_size)
        self._bus.subscribe(self._store.add)

        bot_token = bot.token if bot is not None else None
        self._redactor = Redactor(bot_token=bot_token, config=self._config)
        self._instrumentation = Instrumentation(self._bus, self._config, bot_token=bot_token)
        self._sql_collector = SQLAlchemyCollector(self._config, self._redactor, engines=[])
        self._http_collector = HttpCollector(self._bus, self._config)
        self._web_server = WebServer(
            self._store, self._bus, self._config, dispatcher=self._dispatcher,
        )

        self._started = False
        self._attached = False

    async def start(self) -> None:
        """Install probes and start the web server. Idempotent."""
        if self._started:
            return
        if not self._config.enabled:
            self._started = True
            return

        self._instrumentation.install(self._dispatcher)
        self._sql_collector.install(self._bus)
        if self._config.enable_http:
            self._http_collector.install()
        await self._web_server.start()
        self._started = True

    async def stop(self) -> None:
        """Uninstall probes and stop the web server. Idempotent."""
        if not self._started:
            return
        await self._web_server.stop()
        self._http_collector.uninstall()
        self._sql_collector.uninstall()
        self._instrumentation.uninstall()
        self._started = False

    def add_sqlalchemy_engine(self, engine) -> "DevTools":
        """Register a SQLAlchemy engine for SQL monitoring.

        Can be called before or after start(). Accepts both Engine and AsyncEngine
        (for AsyncEngine, uses the underlying sync_engine).
        Returns self for chaining.
        """
        target = getattr(engine, "sync_engine", engine)
        if target not in self._sql_collector._engines:
            self._sql_collector._engines.append(target)
        if self._started and self._config.enabled:
            self._sql_collector.install(self._bus)
        return self

    def attach(self) -> "DevTools":
        """Register startup/shutdown hooks on the dispatcher. Idempotent. Returns self."""
        if self._attached:
            return self

        async def _on_startup(*_args, **_kwargs) -> None:
            await self.start()

        async def _on_shutdown(*_args, **_kwargs) -> None:
            await self.stop()

        self._dispatcher.startup.register(_on_startup)
        self._dispatcher.shutdown.register(_on_shutdown)
        self._attached = True
        return self


def setup_devtools(dispatcher: Dispatcher, bot: Bot, **kwargs) -> DevTools:
    """One-liner setup. kwargs are forwarded to DevToolsConfig.

    Example:
        setup_devtools(dp, bot, history_size=500, enabled=True)
    """
    config = DevToolsConfig(**kwargs) if kwargs else DevToolsConfig()
    return DevTools(dispatcher, bot, config).attach()
