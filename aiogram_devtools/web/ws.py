"""WebSocketHub: broadcasts records to all connected browser sessions."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
from typing import TYPE_CHECKING

from aiogram_devtools.records import Record

if TYPE_CHECKING:
    from aiohttp import web

logger = logging.getLogger(__name__)

_SEND_TIMEOUT = 5.0  # seconds before a slow connection is dropped


def _record_to_json(record: Record) -> str:
    return json.dumps(dataclasses.asdict(record), default=str)


class WebSocketHub:
    """Fan-out broadcaster. Slow or broken connections are dropped silently."""

    def __init__(self) -> None:
        self._connections: set[web.WebSocketResponse] = set()

    def register(self, ws: "web.WebSocketResponse") -> None:
        self._connections.add(ws)

    def unregister(self, ws: "web.WebSocketResponse") -> None:
        self._connections.discard(ws)

    async def broadcast(self, record: Record) -> None:
        snapshot = list(self._connections)
        if not snapshot:
            return
        json_data = _record_to_json(record)
        for ws in snapshot:
            try:
                await asyncio.wait_for(ws.send_str(json_data), timeout=_SEND_TIMEOUT)
            except Exception:
                logger.debug("WebSocketHub: dropping connection %r", ws)
                self.unregister(ws)
