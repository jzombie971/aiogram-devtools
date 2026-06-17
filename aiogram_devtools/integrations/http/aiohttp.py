"""aiohttp adapter — injects a TraceConfig into every new ClientSession.

Patching __init__ is the official aiohttp way to instrument sessions without
touching internals, and it works even for sessions created after install().
"""

from __future__ import annotations

import importlib.util
import time
from typing import Callable
from urllib.parse import urlparse

from aiogram_devtools.records import HttpRecord, RecordKind
from aiogram_devtools.trace import current_trace_id


class AiohttpAdapter:
    name = "aiohttp"

    def __init__(self) -> None:
        self._emit: Callable[[HttpRecord], None] | None = None
        self._orig_init = None
        self._installed = False

    def available(self) -> bool:
        return importlib.util.find_spec("aiohttp") is not None

    def install(self, emit: Callable[[HttpRecord], None]) -> None:
        if not self.available() or self._installed:
            return

        import aiohttp

        self._emit = emit
        self._orig_init = aiohttp.ClientSession.__init__
        adapter = self
        orig_init = self._orig_init

        def _patched_init(session_self, *args, **kwargs):
            configs: list = list(kwargs.pop("trace_configs", None) or [])
            configs.append(_make_trace_config(adapter))
            orig_init(session_self, *args, trace_configs=configs, **kwargs)

        aiohttp.ClientSession.__init__ = _patched_init  # type: ignore[method-assign]
        self._installed = True

    def uninstall(self) -> None:
        if not self._installed:
            return
        import aiohttp
        if self._orig_init is not None:
            aiohttp.ClientSession.__init__ = self._orig_init  # type: ignore[method-assign]
        self._emit = self._orig_init = None
        self._installed = False


def _make_trace_config(adapter: AiohttpAdapter):
    import aiohttp

    tc = aiohttp.TraceConfig()

    async def _on_start(session, ctx, params):
        ctx.start = time.monotonic()

    async def _on_end(session, ctx, params):
        url_str = str(params.url)
        if adapter._emit:
            adapter._emit(HttpRecord(
                kind=RecordKind.HTTP, trace_id=current_trace_id() or "",
                ts=time.time(), seq=0, client="aiohttp",
                method=params.method, url=url_str,
                host=urlparse(url_str).hostname or "",
                status=params.response.status,
                duration_ms=(time.monotonic() - ctx.start) * 1000,
            ))

    async def _on_error(session, ctx, params):
        url_str = str(params.url)
        if adapter._emit:
            adapter._emit(HttpRecord(
                kind=RecordKind.HTTP, trace_id=current_trace_id() or "",
                ts=time.time(), seq=0, client="aiohttp",
                method=params.method, url=url_str,
                host=urlparse(url_str).hostname or "",
                status=None,
                duration_ms=(time.monotonic() - ctx.start) * 1000,
            ))

    tc.on_request_start.append(_on_start)
    tc.on_request_end.append(_on_end)
    tc.on_request_exception.append(_on_error)
    return tc
