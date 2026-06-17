"""CaptureProbe: opens a trace for each update and emits UpdateRecords."""

from __future__ import annotations

import time
import traceback as tb_module
import uuid
from typing import Any

from aiogram import Dispatcher
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.types import CallbackQuery, Message, Update

from aiogram_devtools.bus import EventBus
from aiogram_devtools.config import DevToolsConfig
from aiogram_devtools.records import ErrorRecord, RecordKind, UpdateRecord
from aiogram_devtools.redaction import Redactor
from aiogram_devtools.trace import _current_trace

_SUMMARY_MAX = 200


def _summarize(event: Any, event_type: str) -> str:
    try:
        if isinstance(event, Message):
            text = event.text or event.caption or ""
            user_label = f" from {event.from_user.id}" if event.from_user else ""
            return f'Message: "{text[:100] or "(no text)"}{user_label}'[:_SUMMARY_MAX]
        if isinstance(event, CallbackQuery):
            return f"CallbackQuery: {(event.data or '')[:100]}"[:_SUMMARY_MAX]
    except Exception:
        pass
    return event_type[:_SUMMARY_MAX]


def _extract_user_chat(event: Any) -> tuple[int | None, int | None]:
    user_id = chat_id = None
    try:
        if isinstance(event, Message):
            user_id = event.from_user.id if event.from_user else None
            chat_id = event.chat.id if event.chat else None
        elif isinstance(event, CallbackQuery):
            user_id = event.from_user.id if event.from_user else None
            chat_id = event.message.chat.id if event.message and hasattr(event.message, "chat") else None
        else:
            user = getattr(event, "from_user", None)
            user_id = getattr(user, "id", None)
            chat = getattr(event, "chat", None)
            chat_id = getattr(chat, "id", None)
    except Exception:
        pass
    return user_id, chat_id


class CaptureOuterMiddleware:

    def __init__(self, bus: EventBus, config: DevToolsConfig, redactor: Redactor) -> None:
        self._bus = bus
        self._config = config
        self._redactor = redactor

    async def __call__(self, handler: Any, event: Any, data: dict[str, Any]) -> Any:
        trace_id = str(uuid.uuid4())
        token = _current_trace.set(trace_id)
        start = time.monotonic()
        ts = time.time()

        # at the update observer level, event IS the Update object.
        update: Update | None = event if isinstance(event, Update) else data.get("event_update")
        update_id = update.update_id if update else 0

        # unwrap to the concrete sub-event (Message, CallbackQuery, …)
        inner_event: Any = event
        event_type = ""
        if update is not None:
            try:
                event_type = update.event_type
            except Exception:
                for field_name in update.model_fields_set:
                    if field_name != "update_id":
                        event_type = field_name
                        break
            try:
                inner_event = update.event
            except Exception:
                pass

        raw: dict | None = None
        if self._config.capture_update_json and update is not None:
            raw = self._redactor.redact(update.model_dump(exclude_none=True))

        summary = _summarize(inner_event, event_type)
        user_id, chat_id = _extract_user_chat(inner_event)

        self._bus.publish(UpdateRecord(
            kind=RecordKind.UPDATE, trace_id=trace_id, ts=ts, seq=0,
            update_id=update_id, event_type=event_type, summary=summary,
            raw=raw, user_id=user_id, chat_id=chat_id,
        ))

        outcome = "unhandled"
        try:
            result = await handler(event, data)
            outcome = "unhandled" if result is UNHANDLED else "handled"
            return result
        except Exception as exc:
            outcome = "error"
            self._bus.publish(ErrorRecord(
                kind=RecordKind.ERROR, trace_id=trace_id, ts=time.time(), seq=0,
                exc_type=type(exc).__name__,
                message=self._redactor.redact(str(exc)),
                traceback=self._redactor.redact(
                    "".join(tb_module.format_exception(type(exc), exc, exc.__traceback__))
                ),
                handler=None,
                user_id=_extract_user_chat(inner_event)[0],
            ))
            raise
        finally:
            duration_ms = int((time.monotonic() - start) * 1000)
            self._bus.publish(UpdateRecord(
                kind=RecordKind.UPDATE, trace_id=trace_id, ts=time.time(), seq=0,
                update_id=update_id, event_type=event_type, summary=summary,
                raw=None, user_id=user_id, chat_id=chat_id,
                duration_ms=duration_ms, outcome=outcome,
            ))
            _current_trace.reset(token)


class CaptureProbe:
    """Registers the capture middleware only on the root update observer.

    One trace per update — all downstream records (routing, filters, FSM, etc.)
    share that single trace_id.
    """

    name = "capture"

    def __init__(self, bus: EventBus, config: DevToolsConfig, redactor: Redactor) -> None:
        self._bus = bus
        self._config = config
        self._redactor = redactor
        self._installed: list[tuple[Any, CaptureOuterMiddleware]] = []

    def install(self, dispatcher: Dispatcher) -> None:
        observer = dispatcher.update
        mw = CaptureOuterMiddleware(self._bus, self._config, self._redactor)
        observer.outer_middleware.register(mw)
        self._installed.append((observer, mw))

    def uninstall(self) -> None:
        for observer, mw in reversed(self._installed):
            observer.outer_middleware.unregister(mw)
        self._installed.clear()
