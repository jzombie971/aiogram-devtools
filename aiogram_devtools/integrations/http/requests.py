"""requests adapter — patches Session.send at class level."""

from __future__ import annotations

import importlib.util
import time
from typing import Callable
from urllib.parse import urlparse

from aiogram_devtools.records import HttpRecord, RecordKind
from aiogram_devtools.trace import current_trace_id


class RequestsAdapter:
    name = "requests"

    def __init__(self) -> None:
        self._emit: Callable[[HttpRecord], None] | None = None
        self._orig_send = None
        self._installed = False

    def available(self) -> bool:
        return importlib.util.find_spec("requests") is not None

    def install(self, emit: Callable[[HttpRecord], None]) -> None:
        if not self.available() or self._installed:
            return

        import requests

        self._emit = emit
        self._orig_send = requests.Session.send
        adapter = self
        orig_send = self._orig_send

        def _patched_send(session_self, request, **kwargs):
            start = time.monotonic()
            url_str = request.url or ""
            host = urlparse(url_str).hostname or ""
            method = request.method or ""
            try:
                resp = orig_send(session_self, request, **kwargs)
                if adapter._emit:
                    adapter._emit(HttpRecord(
                        kind=RecordKind.HTTP, trace_id=current_trace_id() or "",
                        ts=time.time(), seq=0, client="requests",
                        method=method, url=url_str, host=host,
                        status=resp.status_code,
                        duration_ms=(time.monotonic() - start) * 1000,
                    ))
                return resp
            except Exception:
                if adapter._emit:
                    adapter._emit(HttpRecord(
                        kind=RecordKind.HTTP, trace_id=current_trace_id() or "",
                        ts=time.time(), seq=0, client="requests",
                        method=method, url=url_str, host=host,
                        status=None,
                        duration_ms=(time.monotonic() - start) * 1000,
                    ))
                raise

        requests.Session.send = _patched_send  # type: ignore[method-assign]
        self._installed = True

    def uninstall(self) -> None:
        if not self._installed:
            return
        import requests
        if self._orig_send is not None:
            requests.Session.send = self._orig_send  # type: ignore[method-assign]
        self._emit = self._orig_send = None
        self._installed = False
