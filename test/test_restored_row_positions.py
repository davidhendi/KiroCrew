"""A chat's absolute positions survive a restart after its transcript rotated.

A slot's position base counts every durable row before its window, those a size
rotation moved to the archive included. Each load rebuilds the slot from the live
files, so each must add the archived rows back: a cursor saved before the restart
then names the same row, and the next turn takes no ordinal an earlier turn had.
"""

from __future__ import annotations

import asyncio
import json
from unittest.mock import MagicMock

import pytest
from chat_test_helpers import _make_state
from session_control_helpers import _enabled_fixture, _key, _slot  # noqa: F401 -- a fixture

from kiro_crew import history
from kiro_crew.dashboard import channel_slots
from kiro_crew.dashboard import chat_persistence as cp
from kiro_crew.dashboard import session_control as sc
from kiro_crew.dashboard.chat import _history_key_for, _save_slot_to_history
from kiro_crew.dashboard.chat_handlers import resume_slot_from_history
from kiro_crew.dashboard.state import durable_row_count
from kiro_crew.history import ConversationLog
from kiro_crew.history_archive_text import RECORD_DIR, rotated_segment_paths

ROWS = 800
WINDOW = 500


async def _recent(state):
    cp.restore_recent_sessions(state, window_minutes=9999)


async def _open_tab(state):
    await cp.restore_open_slots_async(state)


async def _open_tab_on_the_loop(state):
    cp.restore_open_slots(state)


async def _by_name(state):
    assert await cp.rehydrate_slot_from_history_async(state, "s1") is not None


async def _resume(state):
    outcome = await resume_slot_from_history(state, name="s1", history_key=_history_key_for("s1"))
    assert outcome.refusal is None


async def _sidebar_row(state):
    cp.EAGER_WINDOW_RESTORES = 0
    await cp.restore_open_slots_async(state)
    assert state._slots["s1"].window_pending


async def _sidebar_row_read_in_full(state):
    cp._window_tail.read_window_tail = lambda *_args: None
    await _sidebar_row(state)


LOADS = [
    _recent,
    _open_tab,
    _open_tab_on_the_loop,
    _by_name,
    _resume,
    _sidebar_row,
    _sidebar_row_read_in_full,
]
every_load = pytest.mark.parametrize("load", LOADS, ids=lambda f: f.__name__.strip("_"))


@pytest.fixture(autouse=True)
def home(tmp_path, _floor_monkeypatch):
    _floor_monkeypatch.setenv("KIROCREW_HOME", str(tmp_path))
    # The loads above set these two; registered here, they are put back after the test.
    _floor_monkeypatch.setattr(cp, "EAGER_WINDOW_RESTORES", cp.EAGER_WINDOW_RESTORES)
    _floor_monkeypatch.setattr(
        cp._window_tail, "read_window_tail", cp._window_tail.read_window_tail
    )
    (tmp_path / "open_slots.json").write_text(json.dumps({"keys": ["s1"], "ts": 0.0}))
    return tmp_path


def _boot(tmp_path):
    state = _make_state(tmp_path / "sessions")
    state.sessions._session_map.get = MagicMock(return_value="")
    return state


async def _rotated_chat(tmp_path, monkeypatch, transient: int = 0):
    """An open chat of ROWS turns whose own save archived every row before its window."""
    state = _boot(tmp_path)
    slot = state.get_or_create_slot("s1")
    for i in range(ROWS // 2):
        slot.append("user", f"question {i}")
        slot.append("assistant", f"answer {i}")
    slot.drain()
    await asyncio.to_thread(_save_slot_to_history, state, slot)
    key = _history_key_for("s1")
    log = state.conversation_log
    if transient:
        path = log._path(key)
        head, *rows = path.read_text().splitlines(keepends=True)
        extra = json.dumps({"role": "queued", "content": "waiting"}) + "\n"
        path.write_text(head + extra * transient + "".join(rows))
    state = _boot(tmp_path)
    log = state.conversation_log
    cp.restore_recent_sessions(state, window_minutes=9999)
    slot = state._slots["s1"]
    with monkeypatch.context() as patch:
        patch.setattr(history, "_SESSION_MAX_BYTES", log._path(key).stat().st_size // 2)
        await asyncio.to_thread(
            log.update_metadata, key, {"last_consolidated": len(log.read_messages(key))}
        )
        slot.append("user", "question new")
        await asyncio.to_thread(_save_slot_to_history, state, slot)
    assert slot._disk_older_count == 0 and log.rotation_generation(key) == 1
    return state, key


def _read(state, **kwargs):
    caller = state._slots.get("reader") or _slot(state, "reader")
    return sc.read_messages(state, caller_session_key=_key(caller), target="s1", **kwargs)


def _ordinal(slot) -> int:
    return slot._disk_older_durable_count + durable_row_count(slot.messages)


def _assert_adds_up(slot) -> None:
    assert slot._disk_older_count + slot._disk_older_rotated_rows == slot._disk_older_durable_count


@every_load
@pytest.mark.asyncio
async def test_positions_after_a_restart_are_those_before_it(home, monkeypatch, load):
    state, _ = await _rotated_chat(home, monkeypatch)
    before = _read(state)
    cursor = before["total"] - 5
    page = _read(state, since=cursor)["messages"]
    assert before["total"] == ROWS + 1 and page[-1]["content"] == "question new"
    turn = _ordinal(state._slots["s1"])

    state = _boot(home)
    await load(state)

    slot = state._slots["s1"]
    after = _read(state)
    assert after["total"] == before["total"]
    kept = _read(state, since=cursor)["messages"]
    assert [m["content"] for m in kept] == [m["content"] for m in page]
    _assert_adds_up(slot)
    assert slot._disk_older_rotated_rows == ROWS - WINDOW
    # The next turn is numbered from the same base, past every earlier one.
    assert _ordinal(slot) == turn
    slot.append("assistant", "answer new")
    assert [m["content"] for m in _read(state, since=before["total"])["messages"]] == ["answer new"]


@every_load
@pytest.mark.asyncio
async def test_archived_transient_rows_are_not_positions(home, monkeypatch, load):
    """The archive's own count takes in rows no durable read returns; the base must not."""
    await _rotated_chat(home, monkeypatch, transient=3)
    state = _boot(home)
    await load(state)
    slot = state._slots["s1"]
    assert _read(state)["total"] == ROWS + 1
    _assert_adds_up(slot)


@every_load
@pytest.mark.parametrize("record", ["missing", "without transient counts"])
@pytest.mark.asyncio
async def test_an_archive_the_record_does_not_vouch_for_is_counted(home, monkeypatch, load, record):
    """Its rows are counted once from the archive, and the count is kept for the next load."""
    _, key = await _rotated_chat(home, monkeypatch, transient=3)
    base = home / "sessions"
    (path,) = base.glob(f"**/{RECORD_DIR}/*.json")
    if record == "missing":
        path.unlink()
    else:
        data = json.loads(path.read_text())
        data["segments"] = {name: entry[:3] for name, entry in data["segments"].items()}
        path.write_text(json.dumps(data))
    state = _boot(home)
    await load(state)
    assert _read(state)["total"] == ROWS + 1
    _assert_adds_up(state._slots["s1"])
    assert cp._restored_rows._recorded(state.conversation_log, [key]) == ROWS - WINDOW


@pytest.mark.asyncio
async def test_a_record_without_transient_counts_parses_no_archive(home, monkeypatch):
    """A segment with no transient role is searched once; its record then says so."""
    _, key = await _rotated_chat(home, monkeypatch)
    (path,) = (home / "sessions").glob(f"**/{RECORD_DIR}/*.json")
    whole = json.loads(path.read_text())
    old = {name: entry[:3] for name, entry in whole["segments"].items()}
    path.write_text(json.dumps({**whole, "segments": old}))
    log = ConversationLog(base_dir=home / "sessions")
    projection = type(log._read_projection)
    monkeypatch.setattr(projection, "live_and_rotated", None)
    assert cp._restored_rows.read(log, key).archived == ROWS - WINDOW
    assert json.loads(path.read_text()) == whole
    monkeypatch.setattr(cp._window_tail, "may_hold_transient_role", None)
    assert cp._restored_rows.read(log, key).archived == ROWS - WINDOW


@every_load
@pytest.mark.asyncio
async def test_a_chat_that_never_rotated_reads_no_archive(home, monkeypatch, load):
    state = _boot(home)
    slot = state.get_or_create_slot("s1")
    for i in range(ROWS):
        slot.append("user", f"question {i}")
    slot.drain()
    await asyncio.to_thread(_save_slot_to_history, state, slot)
    state = _boot(home)

    def refuse(*_args):
        raise AssertionError("read the archive of a chat that has none")

    projection = type(state.conversation_log._read_projection)
    monkeypatch.setattr(projection, "live_and_rotated", refuse)
    await load(state)
    slot = state._slots["s1"]
    assert _read(state)["total"] == ROWS
    assert (slot._disk_older_count, slot._disk_older_rotated_rows) == (ROWS - WINDOW, 0)


@pytest.mark.asyncio
async def test_a_rotation_during_the_read_counts_each_row_once(home, monkeypatch):
    """A rotation between the live read and the archive count neither drops nor repeats rows."""
    state, key = await _rotated_chat(home, monkeypatch)
    log = state.conversation_log
    real = log.read_messages_chained

    def read_then_rotate(read_key):
        rows = real(read_key)
        monkeypatch.setattr(log, "read_messages_chained", real)
        with monkeypatch.context() as patch:
            patch.setattr(history, "_SESSION_MAX_BYTES", 1000)
            log.append(key, "assistant", "x" * 2000, mid="late")
        assert log.rotation_generation(key) == 2
        return rows

    monkeypatch.setattr(log, "read_messages_chained", read_then_rotate)
    rows = cp._restored_rows.read(log, key)
    assert rows.archived + durable_row_count(rows) == ROWS + 2
    assert rows[-1]["content"] == "x" * 2000


@pytest.mark.asyncio
async def test_an_append_during_the_read_needs_no_archive_read(home, monkeypatch):
    """The live file changed, so the count is taken again, and it is the same."""
    state, key = await _rotated_chat(home, monkeypatch)
    log = state.conversation_log
    real = log.read_messages_chained

    def read_then_append(read_key):
        rows = real(read_key)
        log.append(key, "assistant", "late", mid="late")
        return rows

    monkeypatch.setattr(log, "read_messages_chained", read_then_append)
    monkeypatch.setattr(type(log._read_projection), "live_and_rotated", None)
    rows = cp._restored_rows.read(log, key)
    assert (rows.archived, rows[-1]["content"]) == (ROWS - WINDOW, "question new")


@pytest.mark.asyncio
async def test_a_row_left_in_both_files_is_one_position(home, monkeypatch):
    """A rotation cut short after its segment landed leaves rows in both files."""
    _, key = await _rotated_chat(home, monkeypatch)
    log = ConversationLog(base_dir=home / "sessions")
    path = log._path(key)
    segment = rotated_segment_paths(log._dir, path.stem)[-1]
    archived = segment.read_text().splitlines(keepends=True)[1:]
    head, *rows = path.read_text().splitlines(keepends=True)
    path.write_text(head + "".join(archived[-50:]) + "".join(rows))
    restored = cp._restored_rows.read(ConversationLog(base_dir=home / "sessions"), key)
    assert restored.archived + durable_row_count(restored) == ROWS + 1


@pytest.mark.asyncio
async def test_a_damaged_archive_opens_the_chat_and_says_so(home, monkeypatch, caplog):
    """The rows that still read back are counted, and the shortfall is logged as an error."""
    _, key = await _rotated_chat(home, monkeypatch)
    log = ConversationLog(base_dir=home / "sessions")
    segment = rotated_segment_paths(log._dir, log._path(key).stem)[-1]
    lines = segment.read_bytes().splitlines(keepends=True)
    lines[10] = b'{"role": "user", "content": "cut\n'
    segment.write_bytes(b"".join(lines))
    state = _boot(home)
    await _recent(state)
    slot = state._slots["s1"]
    assert len(slot.messages) == WINDOW
    assert slot._disk_older_rotated_rows == ROWS - WINDOW - 1
    _assert_adds_up(slot)
    assert "archive of dashboard_s1 is damaged" in caplog.text


CHANNEL_KEY = "slack:1700000000.000100"


def _channel_rows(log, start: int, count: int) -> None:
    for i in range(start, start + count):
        log.append(CHANNEL_KEY, "user", f"row {i}", mid=f"m{i}")


async def _channel_tab(state):
    state.sessions.channel_key_for_stem = lambda stem: CHANNEL_KEY
    state.sessions.is_busy = lambda key: False
    await channel_slots.reconcile_channel_slots(state, 30)
    slot = channel_slots.linked_channel_slot(state, CHANNEL_KEY)
    assert slot is not None
    return slot


def _rotate_channel(log, monkeypatch, row: int) -> int:
    with monkeypatch.context() as patch:
        patch.setattr(history, "_SESSION_MAX_BYTES", 1000)
        _channel_rows(log, row, 1)
    return len(log.read_messages(CHANNEL_KEY))


@pytest.mark.asyncio
async def test_a_channel_tab_counts_the_rows_its_transcript_archived(home, monkeypatch):
    """Both builds of a channel tab: the first surface, and the rebuild after a rotation."""
    state = _boot(home)
    log = state.conversation_log
    _channel_rows(log, 0, 700)
    live = _rotate_channel(log, monkeypatch, 700)
    assert live < 701

    slot = await _channel_tab(state)
    assert _ordinal(slot) == 701
    _assert_adds_up(slot)

    _channel_rows(log, 701, 300)
    live = _rotate_channel(log, monkeypatch, 1001)
    assert await channel_slots.refresh_linked_channel_slot(state, CHANNEL_KEY) == 0
    assert slot.messages[-1]["content"] == "row 1001"
    assert _ordinal(slot) == 1002
    assert slot._disk_older_rotated_rows == 1002 - live
    _assert_adds_up(slot)


@pytest.mark.asyncio
async def test_a_clean_channel_tab_rotates_its_unstamped_file(home, monkeypatch):
    """Only the channel appends: the flush rotates the file and the tab's positions stay."""
    state = _boot(home)
    log = state.conversation_log
    _channel_rows(log, 0, 900)
    saved = {"tab_id": "t1", "memory_mode": "persistent", "last_consolidated": 900}
    await asyncio.to_thread(log.update_metadata, CHANNEL_KEY, saved)
    slot = await _channel_tab(state)
    base = slot._disk_older_durable_count
    assert base == 400 and not slot._dirty

    monkeypatch.setattr(
        history, "_SESSION_MAX_BYTES", log._path(CHANNEL_KEY).stat().st_size * 9 // 10
    )
    _channel_rows(log, 900, 1)
    assert await channel_slots.refresh_linked_channel_slot(state, CHANNEL_KEY) == 1
    assert log.rotation_generation(CHANNEL_KEY) == 0 and not slot._dirty
    await asyncio.to_thread(state._flush_dirty_slots)
    assert log.rotation_generation(CHANNEL_KEY) == 1
    assert slot._disk_older_durable_count == base and _ordinal(slot) == 901
    _assert_adds_up(slot)

    _channel_rows(log, 901, 1)
    assert await channel_slots.refresh_linked_channel_slot(state, CHANNEL_KEY) == 1
    assert [m["content"] for m in slot.messages] == [f"row {i}" for i in range(400, 902)]
    assert slot._disk_older_durable_count == base
    on_disk = [
        json.loads(line)["content"]
        for path in [
            *rotated_segment_paths(log._dir, log._path(CHANNEL_KEY).stem),
            log._path(CHANNEL_KEY),
        ]
        for line in path.read_text(encoding="utf-8").splitlines()[1:]
    ]
    assert on_disk == [f"row {i}" for i in range(902)]


@pytest.mark.parametrize("floor", [False, True])
def test_a_reopened_cron_tab_counts_the_rows_its_transcript_archived(home, monkeypatch, floor):
    """With and without rows its display floor hides from the reopened tab."""
    from kiro_crew.dashboard import cron_inject

    state = _boot(home)
    log = state.conversation_log
    key = "cron:nightly"
    for i in range(400):
        log.append(key, "user", f"row {i}", mid=f"m{i}")
    with monkeypatch.context() as patch:
        patch.setattr(history, "_SESSION_MAX_BYTES", 1000)
        log.append(key, "user", "row 400", mid="m400")
    log.append(key, "user", "row 401", mid="m401")
    live = log.read_messages(key)
    archived = 402 - len(live)
    assert archived > 0
    if floor:
        monkeypatch.setattr(cron_inject, "read_display_floor", lambda *_args: live[-2]["ts"])
    rows, hidden = cron_inject.read_cron_tab_rows(log, key)
    slot = state.get_or_create_slot("cron-nightly")
    cron_inject.hydrate_slot_from_history(slot, rows, hidden)
    assert slot._disk_older_rotated_rows == archived
    assert slot._disk_older_count == hidden[0]
    _assert_adds_up(slot)
    assert _ordinal(slot) == 402
