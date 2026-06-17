from __future__ import annotations

from typing import Callable, Protocol, runtime_checkable

from aiogram_devtools.records import HttpRecord


@runtime_checkable
class HttpAdapter(Protocol):
    name: str  # "httpx" | "aiohttp" | "requests" | "urllib"

    def available(self) -> bool: ...
    def install(self, emit: Callable[[HttpRecord], None]) -> None: ...
    def uninstall(self) -> None: ...
