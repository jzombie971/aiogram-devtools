"""httpx adapter — patches Client.send and AsyncClient.send at class level."""

from __future__ import annotations

import importlib.util
import time
from typing import Callable
from urllib.parse import urlparse

from aiogram_devtools.records import HttpRecord, RecordKind
from aiogram_devtools.trace import current_trace_id


class HttpxAdapter:
    name = "httpx"

    def __init__(self) -> None:
        self._emit: Callable[[HttpRecord], None] | None = None
        self._orig_sync_send = None
        self._orig_async_send = None
        self._installed = False

    def available(self) -> bool:
        return importlib.util.find_spec("httpx") is not None

    def install(self, emit: Callable[[HttpRecord], None]) -> None:
        if not self.available() or self._installed:
            return

        import httpx

        self._emit = emit
        self._orig_sync_send = httpx.Client.send
        self._orig_async_send = httpx.AsyncClient.send

        adapter = self

        def _make_record(request, status, duration_ms):
            url_str = str(request.url)
            return HttpRecord(
                kind=RecordKind.HTTP, trace_id=current_trace_id() or "",
                ts=time.time(), seq=0, client="httpx",
                method=request.method, url=url_str,
                host=urlparse(url_str).hostname or "",
                status=status, duration_ms=duration_ms,
            )

        orig_sync = self._orig_sync_send

        def _sync_send(self_client, request, **kwargs):
            start = time.monotonic()
            try:
                resp = orig_sync(self_client, request, **kwargs)
                adapter._emit(_make_record(request, resp.status_code, (time.monotonic() - start) * 1000))  # type: ignore[misc]
                return resp
            except Exception:
                adapter._emit(_make_record(request, None, (time.monotonic() - start) * 1000))  # type: ignore[misc]
                raise

        orig_async = self._orig_async_send

        async def _async_send(self_client, request, **kwargs):
            start = time.monotonic()
            try:
                resp = await orig_async(self_client, request, **kwargs)
                adapter._emit(_make_record(request, resp.status_code, (time.monotonic() - start) * 1000))  # type: ignore[misc]
                return resp
            except Exception:
                adapter._emit(_make_record(request, None, (time.monotonic() - start) * 1000))  # type: ignore[misc]
                raise

        httpx.Client.send = _sync_send  # type: ignore[method-assign]
        httpx.AsyncClient.send = _async_send  # type: ignore[method-assign]
        self._installed = True

    def uninstall(self) -> None:
        if not self._installed:
            return
        import httpx
        if self._orig_sync_send is not None:
            httpx.Client.send = self._orig_sync_send  # type: ignore[method-assign]
        if self._orig_async_send is not None:
            httpx.AsyncClient.send = self._orig_async_send  # type: ignore[method-assign]
        self._emit = self._orig_sync_send = self._orig_async_send = None
        self._installed = False
