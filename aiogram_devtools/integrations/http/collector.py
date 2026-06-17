"""HttpCollector: auto-detects HTTP clients, filters Telegram traffic, deduplicates records."""

from __future__ import annotations

import logging
import time
from contextvars import ContextVar
from threading import Lock
from typing import Callable

from aiogram_devtools.bus import EventBus
from aiogram_devtools.config import DevToolsConfig
from aiogram_devtools.records import HttpRecord

logger = logging.getLogger(__name__)

# lower number = higher priority. When the same request is seen by multiple
# adapters (e.g. httpx wrapping urllib), only the highest-priority one wins.
_ADAPTER_PRIORITY: dict[str, int] = {
    "httpx": 0,
    "aiohttp": 1,
    "requests": 2,
    "urllib": 3,
}

# per-async-task dedup: (method, url) -> highest priority already seen
_http_seen: ContextVar[dict[tuple[str, str], int] | None] = ContextVar("_http_seen", default=None)

# fallback dedup window for sync/cross-thread calls
_DEDUP_WINDOW_S: float = 1.0


class HttpCollector:
    """Detects available HTTP clients, installs one adapter per library,
    and deduplicates so each logical request produces exactly one HttpRecord.
    """

    def __init__(self, bus: EventBus, config: DevToolsConfig) -> None:
        self._bus = bus
        self._config = config
        self._adapters: list = []
        self._installed = False
        self._lock = Lock()
        self._recent: dict[tuple[str, str], tuple[int, float]] = {}

    def install(self) -> None:
        if self._installed:
            return
        self._adapters = self._load_adapters()
        for adapter in self._adapters:
            if adapter.available():
                adapter.install(self._emit)
        self._installed = True

    def uninstall(self) -> None:
        for adapter in self._adapters:
            adapter.uninstall()
        self._adapters = []
        self._installed = False
        with self._lock:
            self._recent.clear()

    @staticmethod
    def instrument_client(client: object) -> None:
        """Instrument a specific client instance (httpx, aiohttp, requests).

        No-op for unsupported types — logs a warning instead.
        """
        for lib, types in [
            ("httpx", ("Client", "AsyncClient")),
            ("aiohttp", ("ClientSession",)),
            ("requests", ("Session",)),
        ]:
            try:
                mod = __import__(lib)
                if isinstance(client, tuple(getattr(mod, t) for t in types)):
                    return  # already covered by the class-level adapter
            except (ImportError, AttributeError):
                pass

        logger.warning(
            "HttpCollector.instrument_client: unsupported type %r — no instrumentation applied.",
            type(client).__name__,
        )

    def _load_adapters(self) -> list:
        adapters: list = []
        for module, cls in [
            ("aiogram_devtools.integrations.http.httpx", "HttpxAdapter"),
            ("aiogram_devtools.integrations.http.aiohttp", "AiohttpAdapter"),
            ("aiogram_devtools.integrations.http.requests", "RequestsAdapter"),
            ("aiogram_devtools.integrations.http.urllib", "UrllibAdapter"),
        ]:
            try:
                import importlib
                adapters.append(getattr(importlib.import_module(module), cls)())
            except (ImportError, AttributeError):
                pass
        return adapters

    def _emit(self, record: HttpRecord) -> None:
        """Filter Telegram traffic, deduplicate layered adapters, then publish."""
        # Drop Telegram Bot API calls
        host_lower = record.host.lower()
        for blocked in self._config.telegram_api_hosts:
            if host_lower == blocked.lower():
                return

        priority = _ADAPTER_PRIORITY.get(record.client, 99)
        dedup_key = (record.method, record.url)

        # Async-context dedup
        seen = _http_seen.get()
        if seen is None:
            seen = {}
            _http_seen.set(seen)
        if dedup_key in seen and seen[dedup_key] <= priority:
            return
        seen[dedup_key] = priority

        # Sync/cross-thread dedup fallback
        now = time.monotonic()
        with self._lock:
            self._recent = {k: v for k, v in self._recent.items() if now < v[1]}
            if dedup_key in self._recent and self._recent[dedup_key][0] <= priority:
                return
            self._recent[dedup_key] = (priority, now + _DEDUP_WINDOW_S)

        self._bus.publish(record)
