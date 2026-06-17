"""FsmProbe: proxies FSM storage to record state transitions and data diffs."""

from __future__ import annotations

import time
from typing import Any, Dict

from aiogram import Dispatcher
from aiogram.fsm.storage.base import BaseStorage, StateType, StorageKey

from aiogram_devtools.bus import EventBus
from aiogram_devtools.config import DevToolsConfig
from aiogram_devtools.records import FsmRecord, RecordKind
from aiogram_devtools.redaction import Redactor
from aiogram_devtools.trace import current_trace_id


def _state_to_str(state: StateType) -> str | None:
    if state is None:
        return None
    if isinstance(state, str):
        return state
    try:
        return state.as_()  # type: ignore[union-attr]
    except Exception:
        return str(state)


def _diff_data(prev: dict[str, Any], curr: dict[str, Any], redactor: Redactor) -> dict[str, Any]:
    """Compute added/changed/removed keys between prev and curr (values redacted)."""
    added_raw: dict[str, Any] = {}
    changed_old: dict[str, Any] = {}
    changed_new: dict[str, Any] = {}
    removed_raw: dict[str, Any] = {}

    for k, new_val in curr.items():
        if k not in prev:
            added_raw[k] = new_val
        else:
            try:
                equal = prev[k] == new_val
            except Exception:
                equal = False
            if not equal:
                changed_old[k] = prev[k]
                changed_new[k] = new_val

    for k, old_val in prev.items():
        if k not in curr:
            removed_raw[k] = old_val

    return {
        "added": redactor.redact(added_raw),
        "changed": {
            k: {"old": redactor.redact(changed_old)[k], "new": redactor.redact(changed_new)[k]}
            for k in changed_old
        },
        "removed": redactor.redact(removed_raw),
    }


class RecordingFSMStorage(BaseStorage):
    """Transparent proxy over BaseStorage that emits FsmRecords on writes.

    Reads pass through silently. On exception from the wrapped storage,
    no record is emitted and the snapshot is left unchanged.
    """

    def __init__(self, wrapped: BaseStorage, bus: EventBus, redactor: Redactor) -> None:
        self._wrapped = wrapped
        self._bus = bus
        self._redactor = redactor
        self._last_data: dict[StorageKey, dict[str, Any]] = {}

    async def get_state(self, key: StorageKey) -> StateType:
        return await self._wrapped.get_state(key)

    async def get_data(self, key: StorageKey) -> Dict[str, Any]:
        return await self._wrapped.get_data(key)

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        old_state = _state_to_str(await self._wrapped.get_state(key))
        await self._wrapped.set_state(key, state)
        self._bus.publish(FsmRecord(
            kind=RecordKind.FSM, trace_id=current_trace_id() or "", ts=time.time(), seq=0,
            user_id=key.user_id, chat_id=key.chat_id,
            kind_of_change="state", old_state=old_state, new_state=_state_to_str(state),
        ))

    async def set_data(self, key: StorageKey, data: Dict[str, Any]) -> None:
        await self._wrapped.set_data(key, data)
        prev = self._last_data.get(key, {})
        self._bus.publish(FsmRecord(
            kind=RecordKind.FSM, trace_id=current_trace_id() or "", ts=time.time(), seq=0,
            user_id=key.user_id, chat_id=key.chat_id,
            kind_of_change="data", data=self._redactor.redact(data),
            data_diff=_diff_data(prev, data, self._redactor),
        ))
        self._last_data[key] = dict(data)

    async def update_data(self, key: StorageKey, data: Dict[str, Any]) -> Dict[str, Any]:
        result = await self._wrapped.update_data(key, data)
        prev = self._last_data.get(key, {})
        self._bus.publish(FsmRecord(
            kind=RecordKind.FSM, trace_id=current_trace_id() or "", ts=time.time(), seq=0,
            user_id=key.user_id, chat_id=key.chat_id,
            kind_of_change="data", data=self._redactor.redact(result),
            data_diff=_diff_data(prev, result, self._redactor),
        ))
        self._last_data[key] = dict(result)
        return result

    async def close(self) -> None:
        await self._wrapped.close()


class FsmProbe:
    """Swaps the dispatcher's FSM storage with RecordingFSMStorage on install."""

    name = "fsm"

    def __init__(self, bus: EventBus, config: DevToolsConfig, redactor: Redactor) -> None:
        self._bus = bus
        self._config = config
        self._redactor = redactor
        self._original_storage: BaseStorage | None = None
        self._dispatcher: Dispatcher | None = None

    def install(self, dispatcher: Dispatcher) -> None:
        fsm_mw = getattr(dispatcher, "fsm", None)
        if fsm_mw is None:
            return
        existing: BaseStorage | None = getattr(fsm_mw, "storage", None)
        if existing is None:
            return
        self._original_storage = existing
        self._dispatcher = dispatcher
        fsm_mw.storage = RecordingFSMStorage(wrapped=existing, bus=self._bus, redactor=self._redactor)

    def uninstall(self) -> None:
        if self._original_storage is not None and self._dispatcher is not None:
            fsm_mw = getattr(self._dispatcher, "fsm", None)
            if fsm_mw is not None:
                fsm_mw.storage = self._original_storage
        self._original_storage = None
        self._dispatcher = None
