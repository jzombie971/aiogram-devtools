"""In-process publish/subscribe event bus."""

from __future__ import annotations

import logging
import threading
from typing import Callable

from aiogram_devtools.records import Record

logger = logging.getLogger(__name__)

_seq_lock = threading.Lock()
_seq_counter = 0


def _next_seq() -> int:
    """Thread-safe monotonically increasing sequence number."""
    global _seq_counter
    with _seq_lock:
        _seq_counter += 1
        return _seq_counter


class EventBus:
    """Delivers records to all subscribers synchronously.

    - A failing subscriber is logged but never stops delivery to the rest.
    - subscribe() returns an idempotent unsubscribe callable.
    """

    def __init__(self) -> None:
        self._subscribers: list[tuple[int, Callable[[Record], None]]] = []
        self._next_id = 0
        self._lock = threading.Lock()

    def publish(self, record: Record) -> None:
        """Stamp seq on record and fan out to all subscribers. Never raises."""
        record.seq = _next_seq()
        with self._lock:
            snapshot = list(self._subscribers)
        for sub_id, callback in snapshot:
            try:
                callback(record)
            except Exception:
                logger.exception("EventBus: subscriber %d raised", sub_id)

    def subscribe(self, callback: Callable[[Record], None]) -> Callable[[], None]:
        """Register callback and return an idempotent unsubscribe callable."""
        with self._lock:
            sub_id = self._next_id
            self._next_id += 1
            self._subscribers.append((sub_id, callback))

        def unsubscribe() -> None:
            with self._lock:
                for i, (sid, _) in enumerate(self._subscribers):
                    if sid == sub_id:
                        del self._subscribers[i]
                        return

        return unsubscribe
