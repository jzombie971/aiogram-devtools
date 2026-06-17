"""urllib adapter — patches OpenerDirector.open, the single dispatch point for all urllib calls."""

from __future__ import annotations

import time
import urllib.request
from typing import Callable
from urllib.parse import urlparse

from aiogram_devtools.records import HttpRecord, RecordKind
from aiogram_devtools.trace import current_trace_id


class UrllibAdapter:
    name = "urllib"

    def __init__(self) -> None:
        self._emit: Callable[[HttpRecord], None] | None = None
        self._orig_open = None
        self._installed = False

    def available(self) -> bool:
        return True  # always in stdlib

    def install(self, emit: Callable[[HttpRecord], None]) -> None:
        if self._installed:
            return

        self._emit = emit
        self._orig_open = urllib.request.OpenerDirector.open
        adapter = self
        orig_open = self._orig_open

        def _patched_open(opener_self, fullurl, data=None, timeout=None):
            if isinstance(fullurl, urllib.request.Request):
                url_str = fullurl.full_url
                method = fullurl.get_method()
            else:
                url_str = str(fullurl)
                method = "POST" if data is not None else "GET"

            host = urlparse(url_str).hostname or ""
            start = time.monotonic()
            kw = {} if timeout is None else {"timeout": timeout}

            try:
                resp = orig_open(opener_self, fullurl, data, **kw)
                status: int | None = None
                try:
                    status = resp.status
                except AttributeError:
                    try:
                        status = resp.getcode()
                    except AttributeError:
                        pass
                if adapter._emit:
                    adapter._emit(HttpRecord(
                        kind=RecordKind.HTTP, trace_id=current_trace_id() or "",
                        ts=time.time(), seq=0, client="urllib",
                        method=method, url=url_str, host=host,
                        status=status, duration_ms=(time.monotonic() - start) * 1000,
                    ))
                return resp
            except Exception:
                if adapter._emit:
                    adapter._emit(HttpRecord(
                        kind=RecordKind.HTTP, trace_id=current_trace_id() or "",
                        ts=time.time(), seq=0, client="urllib",
                        method=method, url=url_str, host=host,
                        status=None, duration_ms=(time.monotonic() - start) * 1000,
                    ))
                raise

        urllib.request.OpenerDirector.open = _patched_open  # type: ignore[method-assign]
        self._installed = True

    def uninstall(self) -> None:
        if not self._installed:
            return
        if self._orig_open is not None:
            urllib.request.OpenerDirector.open = self._orig_open  # type: ignore[method-assign]
        self._emit = self._orig_open = None
        self._installed = False
