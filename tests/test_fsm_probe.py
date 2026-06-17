"""Tests for RecordingFSMStorage and FsmProbe."""

from __future__ import annotations

import asyncio
import copy
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock

import pytest

from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage

from aiogram_devtools.bus import EventBus
from aiogram_devtools.config import DevToolsConfig
from aiogram_devtools.probes.fsm import FsmProbe, RecordingFSMStorage, _diff_data
from aiogram_devtools.records import FsmRecord, RecordKind
from aiogram_devtools.redaction import Redactor


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_key(user_id: int = 1, chat_id: int = 10, bot_id: int = 999) -> StorageKey:
    return StorageKey(user_id=user_id, chat_id=chat_id, bot_id=bot_id)


def _make_storage(
    config: DevToolsConfig | None = None,
    bot_token: str | None = None,
) -> tuple[RecordingFSMStorage, EventBus, List[FsmRecord]]:
    """Return (recording_storage, bus, collected_records)."""
    cfg = config or DevToolsConfig()
    redactor = Redactor(bot_token=bot_token, config=cfg)
    bus = EventBus()
    collected: List[FsmRecord] = []

    def _collect(record):
        if isinstance(record, FsmRecord):
            collected.append(record)

    bus.subscribe(_collect)
    wrapped = MemoryStorage()
    storage = RecordingFSMStorage(wrapped=wrapped, bus=bus, redactor=redactor)
    return storage, bus, collected


def _run(coro):
    """Run a coroutine synchronously."""
    return asyncio.get_event_loop().run_until_complete(coro)


# ---------------------------------------------------------------------------
# _diff_data unit tests
# ---------------------------------------------------------------------------


class TestDiffData:
    def _redactor(self) -> Redactor:
        return Redactor(bot_token=None, config=DevToolsConfig())

    def test_empty_to_empty(self):
        diff = _diff_data({}, {}, self._redactor())
        assert diff == {"added": {}, "changed": {}, "removed": {}}

    def test_added_keys(self):
        diff = _diff_data({}, {"a": 1, "b": 2}, self._redactor())
        assert diff["added"] == {"a": 1, "b": 2}
        assert diff["changed"] == {}
        assert diff["removed"] == {}

    def test_removed_keys(self):
        diff = _diff_data({"x": 10}, {}, self._redactor())
        assert diff["removed"] == {"x": 10}
        assert diff["added"] == {}

    def test_changed_keys(self):
        diff = _diff_data({"k": "old"}, {"k": "new"}, self._redactor())
        assert diff["changed"] == {"k": {"old": "old", "new": "new"}}
        assert diff["added"] == {}
        assert diff["removed"] == {}

    def test_unchanged_key_produces_no_diff(self):
        diff = _diff_data({"k": 42}, {"k": 42}, self._redactor())
        assert diff == {"added": {}, "changed": {}, "removed": {}}

    def test_mixed(self):
        prev = {"keep": 1, "change": "old", "drop": 99}
        curr = {"keep": 1, "change": "new", "added": "x"}
        diff = _diff_data(prev, curr, self._redactor())
        assert diff["added"] == {"added": "x"}
        assert diff["changed"] == {"change": {"old": "old", "new": "new"}}
        assert diff["removed"] == {"drop": 99}

    def test_redacts_values(self):
        cfg = DevToolsConfig(secret_keys=["password"])
        redactor = Redactor(bot_token=None, config=cfg)
        diff = _diff_data({}, {"password": "s3cr3t"}, redactor)
        assert diff["added"]["password"] == "[REDACTED]"

    def test_does_not_mutate_inputs(self):
        prev = {"a": [1, 2, 3]}
        curr = {"a": [1, 2, 3, 4]}
        prev_copy = copy.deepcopy(prev)
        curr_copy = copy.deepcopy(curr)
        _diff_data(prev, curr, self._redactor())
        assert prev == prev_copy
        assert curr == curr_copy


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------


class TestReadsEmitNothing:
    def test_get_state_emits_nothing(self):
        storage, bus, collected = _make_storage()
        key = _make_key()
        _run(storage.get_state(key))
        assert collected == []

    def test_get_data_emits_nothing(self):
        storage, bus, collected = _make_storage()
        key = _make_key()
        _run(storage.get_data(key))
        assert collected == []


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------


class TestForwardingBehavior:
    def test_get_state_returns_wrapped_value(self):
        storage, _, _ = _make_storage()
        key = _make_key()
        _run(storage.set_state(key, "MyStates:waiting"))
        result = _run(storage.get_state(key))
        assert result == "MyStates:waiting"

    def test_get_data_returns_written_data(self):
        storage, _, _ = _make_storage()
        key = _make_key()
        _run(storage.set_data(key, {"foo": "bar"}))
        result = _run(storage.get_data(key))
        assert result == {"foo": "bar"}

    def test_update_data_returns_merged_dict(self):
        storage, _, _ = _make_storage()
        key = _make_key()
        _run(storage.set_data(key, {"a": 1}))
        result = _run(storage.update_data(key, {"b": 2}))
        assert result == {"a": 1, "b": 2}

    def test_set_state_none_clears_state(self):
        storage, _, _ = _make_storage()
        key = _make_key()
        _run(storage.set_state(key, "MyStates:active"))
        _run(storage.set_state(key, None))
        result = _run(storage.get_state(key))
        assert result is None


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------


class TestSetStateEmitsRecord:
    def test_emits_one_record(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.set_state(key, "form:name"))
        assert len(collected) == 1

    def test_record_fields(self):
        storage, _, collected = _make_storage()
        key = _make_key(user_id=42, chat_id=99)
        _run(storage.set_state(key, "form:name"))
        rec = collected[0]
        assert rec.kind == RecordKind.FSM
        assert rec.kind_of_change == "state"
        assert rec.user_id == 42
        assert rec.chat_id == 99
        assert rec.new_state == "form:name"
        assert rec.data is None
        assert rec.data_diff is None

    def test_old_state_is_none_on_first_write(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.set_state(key, "s1"))
        assert collected[0].old_state is None

    def test_old_state_reflects_previous_state(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.set_state(key, "s1"))
        _run(storage.set_state(key, "s2"))
        assert collected[1].old_state == "s1"
        assert collected[1].new_state == "s2"

    def test_set_state_to_none_captures_old(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.set_state(key, "active"))
        _run(storage.set_state(key, None))
        assert collected[1].old_state == "active"
        assert collected[1].new_state is None

    def test_record_has_positive_ts(self):
        import time
        storage, _, collected = _make_storage()
        before = time.time()
        _run(storage.set_state(_make_key(), "s1"))
        assert collected[0].ts >= before


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------


class TestSetDataEmitsRecord:
    def test_emits_one_record(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.set_data(key, {"x": 1}))
        assert len(collected) == 1

    def test_record_kind_of_change(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.set_data(key, {"x": 1}))
        assert collected[0].kind_of_change == "data"

    def test_data_is_redacted_snapshot(self):
        cfg = DevToolsConfig(secret_keys=["token"])
        storage, _, collected = _make_storage(config=cfg)
        key = _make_key()
        _run(storage.set_data(key, {"token": "abc", "name": "bob"}))
        assert collected[0].data["token"] == "[REDACTED]"
        assert collected[0].data["name"] == "bob"

    def test_diff_all_added_on_first_write(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.set_data(key, {"a": 1, "b": 2}))
        diff = collected[0].data_diff
        assert set(diff["added"].keys()) == {"a", "b"}
        assert diff["changed"] == {}
        assert diff["removed"] == {}

    def test_diff_shows_changed_key(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.set_data(key, {"step": 1}))
        _run(storage.set_data(key, {"step": 2}))
        diff = collected[1].data_diff
        assert "step" in diff["changed"]
        assert diff["changed"]["step"] == {"old": 1, "new": 2}

    def test_diff_shows_removed_key(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.set_data(key, {"keep": 1, "drop": 2}))
        _run(storage.set_data(key, {"keep": 1}))
        diff = collected[1].data_diff
        assert "drop" in diff["removed"]
        assert diff["removed"]["drop"] == 2


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------


class TestUpdateDataEmitsRecord:
    def test_emits_one_record(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.update_data(key, {"new_key": "val"}))
        assert len(collected) == 1

    def test_diff_computed_against_merged_result(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.set_data(key, {"a": 1}))
        _run(storage.update_data(key, {"b": 2}))
        # Second record (from update_data) — diff vs snapshot of {"a":1}
        diff = collected[1].data_diff
        assert "b" in diff["added"]
        assert diff["added"]["b"] == 2
        # "a" is unchanged — must not appear in changed
        assert "a" not in diff["changed"]

    def test_full_merged_data_in_record(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.set_data(key, {"x": 10}))
        _run(storage.update_data(key, {"y": 20}))
        rec = collected[1]
        assert rec.data == {"x": 10, "y": 20}


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------


class TestUnchangedWriteEmitsEmptyDiff:
    def test_set_data_same_value_emits_empty_diff(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.set_data(key, {"k": "v"}))
        _run(storage.set_data(key, {"k": "v"}))  # identical
        rec = collected[1]
        assert rec.data_diff["added"] == {}
        assert rec.data_diff["changed"] == {}
        assert rec.data_diff["removed"] == {}

    def test_still_emits_record_on_noop(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.set_data(key, {"k": "v"}))
        count_before = len(collected)
        _run(storage.set_data(key, {"k": "v"}))
        assert len(collected) == count_before + 1


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------


class TestSnapshotUpdate:
    def test_snapshot_reflects_latest_data(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.set_data(key, {"step": 1}))
        _run(storage.set_data(key, {"step": 2}))
        # Third write: diff must be relative to step=2, not step=1
        _run(storage.set_data(key, {"step": 3}))
        diff = collected[2].data_diff
        assert diff["changed"]["step"] == {"old": 2, "new": 3}

    def test_update_data_snapshot_used_for_next_diff(self):
        storage, _, collected = _make_storage()
        key = _make_key()
        _run(storage.update_data(key, {"a": 1}))
        _run(storage.update_data(key, {"b": 2}))
        # Third op: prev snapshot should be {a:1, b:2}
        _run(storage.set_data(key, {"a": 1, "b": 2, "c": 3}))
        diff = collected[2].data_diff
        assert "c" in diff["added"]
        assert "a" not in diff["changed"]
        assert "b" not in diff["changed"]


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------


class TestExceptionPropagation:
    def test_set_state_write_exception_propagated(self):
        cfg = DevToolsConfig()
        redactor = Redactor(bot_token=None, config=cfg)
        bus = EventBus()
        collected: List[FsmRecord] = []
        bus.subscribe(lambda r: collected.append(r) if isinstance(r, FsmRecord) else None)

        broken = MagicMock()
        broken.get_state = AsyncMock(return_value=None)
        broken.set_state = AsyncMock(side_effect=RuntimeError("storage down"))

        storage = RecordingFSMStorage(wrapped=broken, bus=bus, redactor=redactor)
        key = _make_key()

        with pytest.raises(RuntimeError, match="storage down"):
            _run(storage.set_state(key, "some_state"))

        # No record must be emitted
        assert collected == []

    def test_set_data_exception_propagated_no_record(self):
        cfg = DevToolsConfig()
        redactor = Redactor(bot_token=None, config=cfg)
        bus = EventBus()
        collected: List[FsmRecord] = []
        bus.subscribe(lambda r: collected.append(r) if isinstance(r, FsmRecord) else None)

        broken = MagicMock()
        broken.set_data = AsyncMock(side_effect=IOError("disk full"))

        storage = RecordingFSMStorage(wrapped=broken, bus=bus, redactor=redactor)
        key = _make_key()

        with pytest.raises(IOError, match="disk full"):
            _run(storage.set_data(key, {"k": "v"}))

        assert collected == []

    def test_set_data_exception_leaves_snapshot_unchanged(self):
        cfg = DevToolsConfig()
        redactor = Redactor(bot_token=None, config=cfg)
        bus = EventBus()
        collected: List[FsmRecord] = []
        bus.subscribe(lambda r: collected.append(r) if isinstance(r, FsmRecord) else None)

        broken = MagicMock()
        broken.set_data = AsyncMock(side_effect=IOError("disk full"))

        storage = RecordingFSMStorage(wrapped=broken, bus=bus, redactor=redactor)
        key = _make_key()

        with pytest.raises(IOError):
            _run(storage.set_data(key, {"k": "v"}))

        # Snapshot should still be empty for this key
        assert storage._last_data.get(key, {}) == {}

    def test_update_data_exception_propagated_no_record(self):
        cfg = DevToolsConfig()
        redactor = Redactor(bot_token=None, config=cfg)
        bus = EventBus()
        collected: List[FsmRecord] = []
        bus.subscribe(lambda r: collected.append(r) if isinstance(r, FsmRecord) else None)

        broken = MagicMock()
        broken.update_data = AsyncMock(side_effect=ConnectionError("timeout"))

        storage = RecordingFSMStorage(wrapped=broken, bus=bus, redactor=redactor)
        key = _make_key()

        with pytest.raises(ConnectionError):
            _run(storage.update_data(key, {"x": 1}))

        assert collected == []


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------


class TestNoMutation:
    def test_get_data_returns_independent_from_snapshot(self):
        """our snapshot copy must be independent of data returned by get_data.

        we verify this by confirming that our internally stored snapshot is
        a separate copy — mutating the caller's original dict after set_data
        does not corrupt the snapshot used for the next diff.
        """
        storage, _, collected = _make_storage()
        key = _make_key()
        data = {"step": 1}
        _run(storage.set_data(key, data))

        # Mutate the caller's original dict after writing
        data["step"] = 999

        # The snapshot must still reflect {step:1} — not 999
        _run(storage.set_data(key, {"step": 2}))
        diff = collected[1].data_diff
        # old must be 1, not 999
        assert diff["changed"]["step"]["old"] == 1
        assert diff["changed"]["step"]["new"] == 2

    def test_snapshot_copy_is_independent_of_caller_dict(self):
        """Caller-side mutation after set_data must not affect our snapshot."""
        storage, _, collected = _make_storage()
        key = _make_key()
        data = {"step": 1}
        _run(storage.set_data(key, data))

        # Mutate the caller's dict
        data["step"] = 999

        # Second write with a fresh dict — diff should be relative to {step:1}
        _run(storage.set_data(key, {"step": 2}))
        diff = collected[1].data_diff
        assert diff["changed"]["step"] == {"old": 1, "new": 2}


# ---------------------------------------------------------------------------
# FsmProbe: install / uninstall
# ---------------------------------------------------------------------------


class TestFsmProbe:
    def _make_probe(self) -> FsmProbe:
        cfg = DevToolsConfig()
        bus = EventBus()
        redactor = Redactor(bot_token=None, config=cfg)
        return FsmProbe(bus=bus, config=cfg, redactor=redactor)

    def test_install_replaces_dispatcher_storage(self):
        from aiogram import Dispatcher

        dp = Dispatcher()
        original = dp.storage
        probe = self._make_probe()
        probe.install(dp)
        # dp.storage reads from dp.fsm.storage — now our proxy
        assert dp.storage is not original
        assert isinstance(dp.storage, RecordingFSMStorage)

    def test_uninstall_restores_original_storage(self):
        from aiogram import Dispatcher

        dp = Dispatcher()
        original = dp.storage
        probe = self._make_probe()
        probe.install(dp)
        probe.uninstall()
        assert dp.storage is original

    def test_install_no_fsm_middleware_is_noop(self):
        """If dispatcher has no fsm attribute, install does nothing."""
        from aiogram import Dispatcher

        dp = Dispatcher()
        # Remove the fsm attribute to simulate missing middleware
        del dp.fsm
        probe = self._make_probe()
        # Should not raise
        probe.install(dp)

    def test_uninstall_without_install_is_noop(self):
        probe = self._make_probe()
        # Should not raise even without prior install
        probe.uninstall()

    def test_double_uninstall_is_safe(self):
        from aiogram import Dispatcher

        dp = Dispatcher()
        probe = self._make_probe()
        probe.install(dp)
        probe.uninstall()
        probe.uninstall()  # second uninstall — must not raise

    def test_probe_name(self):
        probe = self._make_probe()
        assert probe.name == "fsm"

    def test_installed_storage_emits_records(self):
        """Integration: after install, FSM operations produce records on the bus."""
        from aiogram import Dispatcher

        cfg = DevToolsConfig()
        bus = EventBus()
        redactor = Redactor(bot_token=None, config=cfg)
        collected: List[FsmRecord] = []
        bus.subscribe(lambda r: collected.append(r) if isinstance(r, FsmRecord) else None)

        dp = Dispatcher()
        probe = FsmProbe(bus=bus, config=cfg, redactor=redactor)
        probe.install(dp)

        key = _make_key()
        _run(dp.storage.set_state(key, "step1"))
        assert len(collected) == 1
        assert collected[0].kind_of_change == "state"
