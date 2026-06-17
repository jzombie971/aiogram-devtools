"""aiohttp web server: panel UI, REST API and WebSocket feed."""

from __future__ import annotations

import asyncio
import dataclasses
import ipaddress
import json
import logging
import pathlib
from typing import Any

from aiohttp import web

from aiogram_devtools.bus import EventBus
from aiogram_devtools.config import DevToolsConfig
from aiogram_devtools.records import RecordKind
from aiogram_devtools.store import Store
from aiogram_devtools.web.ws import WebSocketHub

logger = logging.getLogger(__name__)

STATIC_DIR = pathlib.Path(__file__).parent / "static"
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def _is_loopback(host: str) -> bool:
    if host in _LOOPBACK:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _json_response(obj: Any) -> web.Response:
    data = dataclasses.asdict(obj) if dataclasses.is_dataclass(obj) and not isinstance(obj, type) else obj
    return web.Response(text=json.dumps(data, default=str), content_type="application/json")


class WebServer:

    def __init__(self, store: Store, bus: EventBus,
                 config: DevToolsConfig, dispatcher=None) -> None:
        self._store = store
        self._bus = bus
        self._config = config
        self._dispatcher = dispatcher
        self._hub = WebSocketHub()
        self._app = self._build_app()
        self._runner: web.AppRunner | None = None
        self._unsubscribe = None

    async def start(self) -> None:
        if not _is_loopback(self._config.host):
            logger.warning(
                "aiogram-devtools panel is accessible from the network (host=%r). "
                "Restrict access in production.", self._config.host,
            )

        loop = asyncio.get_event_loop()
        self._unsubscribe = self._bus.subscribe(
            lambda r: asyncio.run_coroutine_threadsafe(self._hub.broadcast(r), loop)
        )

        self._runner = web.AppRunner(self._app, access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, host=self._config.host, port=self._config.port)
        try:
            await site.start()
            logger.info("aiogram-devtools panel at http://%s:%d/", self._config.host, self._config.port)
        except OSError as exc:
            # Port already in use — log and continue without the panel
            logger.warning(
                "aiogram-devtools: can't bind %s:%d — %s. Bot will continue without the panel.",
                self._config.host, self._config.port, exc,
            )
            await self._runner.cleanup()
            self._runner = None
            if self._unsubscribe:
                self._unsubscribe()
                self._unsubscribe = None

    async def stop(self) -> None:
        if self._unsubscribe:
            self._unsubscribe()
            self._unsubscribe = None
        if self._runner:
            await self._runner.cleanup()
            self._runner = None

    def _build_app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/", self._handle_index)
        app.router.add_get("/api/history", self._handle_history)
        app.router.add_get("/api/router-tree", self._handle_router_tree)
        app.router.add_get("/api/stats", self._handle_stats)
        app.router.add_get("/api/update/{trace_id}", self._handle_update_detail)
        app.router.add_get("/ws", self._handle_ws)
        app.router.add_static("/static", STATIC_DIR, name="static")
        return app

    async def _handle_index(self, request: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC_DIR / "index.html")

    async def _handle_history(self, request: web.Request) -> web.Response:
        raw_type = request.rel_url.query.get("type")
        if raw_type is None:
            return web.Response(status=400, text="Missing required query parameter: type")
        try:
            kind = RecordKind(raw_type)
        except ValueError:
            return web.Response(status=400, text=f"Invalid type {raw_type!r}. Must be one of: "
                                                  f"{', '.join(k.value for k in RecordKind)}")

        raw_limit = request.rel_url.query.get("limit")
        limit: int | None = None
        if raw_limit not in (None, "0", ""):
            try:
                limit = int(raw_limit)  # type: ignore[arg-type]
            except ValueError:
                return web.Response(status=400, text=f"Invalid limit {raw_limit!r}.")
            if limit < 0:
                return web.Response(status=400, text=f"limit must be non-negative.")

        records = self._store.history(kind, limit or None)
        payload = [dataclasses.asdict(r) for r in reversed(records)]
        return web.Response(text=json.dumps(payload, default=str), content_type="application/json")

    async def _handle_router_tree(self, request: web.Request) -> web.Response:
        if self._dispatcher is None:
            return web.Response(status=503, text="Dispatcher not available")
        from aiogram_devtools.introspect import RouterIntrospector
        return _json_response(RouterIntrospector.build_tree(self._dispatcher))

    async def _handle_stats(self, request: web.Request) -> web.Response:
        return _json_response(self._store.stats())

    async def _handle_update_detail(self, request: web.Request) -> web.Response:
        trace_id = request.match_info["trace_id"]
        update_record = self._store.get_update(trace_id)
        if update_record is None:
            return web.Response(status=404, text=f"No update for trace_id={trace_id!r}")

        correlated = sorted(
            (dataclasses.asdict(r) for kind in RecordKind for r in self._store.history(kind)
             if r.trace_id == trace_id),
            key=lambda r: r.get("seq", 0),
        )
        return web.Response(
            text=json.dumps({"update": dataclasses.asdict(update_record), "records": correlated}, default=str),
            content_type="application/json",
        )

    async def _handle_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self._hub.register(ws)
        try:
            async for _ in ws:
                pass
        finally:
            self._hub.unregister(ws)
        return ws
