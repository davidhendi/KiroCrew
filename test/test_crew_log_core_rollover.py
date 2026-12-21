"""A session unit's writer starts a new segment once the newest one is full.

The reader side (segments found, ordered and checked for continuity) was already here;
these pin the write side: where the next segment starts, that a second handle and a
repair follow it, and what a reader of the rolled unit sees.
"""

from __future__ import annotations

import errno
import json
from contextlib import contextmanager, suppress
from pathlib import Path

import crew_log_core_helpers
import pytest
from crew_log_core_helpers import SESSION, _crew, _raises, _session

from kiro_crew import crew_log as lg
from kiro_crew.crew_log import (
    CrewLog,
    checkpoint,
    projection,
    store,
    store_handle,
    store_paths,
    store_segment_writes,
)
from kiro_crew.crew_log.errors import IndeterminateAppend

_isolated_home = crew_log_core_helpers._isolated_home

#: Small enough that a few dozen entries cross it, large enough that the first segment
#: holds more than one entry.
_ROLL = 1500


def _fill(led: CrewLog, count: int, *, first_turn: int = 1) -> None:
    for n in range(first_turn, first_turn + count):
        led.append("turn/started", {"turn": n, "actor": "user", "depth": 0}, src="gateway")


def _lines(path) -> list[dict]:
    return [json.loads(raw) for raw in path.read_bytes().splitlines()]


def _replace_header_id(path: Path) -> None:
    header, entries = path.read_bytes().split(b"\n", 1)
    path.write_bytes(
        json.dumps({**json.loads(header), "id": "other-unit"}).encode() + b"\n" + entries
    )


def test_a_session_unit_rolls_to_a_new_segment_past_the_threshold(monkeypatch):
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", _ROLL)
    led = _session()
    _fill(led, 40)

    firsts = lg.segment_first_seqs(lg.KIND_SESSION, SESSION)
    assert len(firsts) > 2 and firsts[0] == 1
    paths = lg.segment_paths(lg.KIND_SESSION, SESSION)
    # Every segment repeats the unit's header and starts at the seq its name says.
    header = _lines(paths[0])[0]
    for first, path in zip(firsts, paths, strict=True):
        lines = _lines(path)
        assert lines[0] == header
        assert lines[1]["seq"] == first
    # A segment ends at most one write past the threshold.
    assert all(p.stat().st_size < _ROLL * 2 for p in paths[:-1])
    seen = [e.seq for e in CrewLog.open(lg.KIND_SESSION, SESSION).iter_from(1)]
    assert seen == list(range(1, 41))


def test_durable_segments_treats_a_vanished_newest_segment_as_empty(monkeypatch):
    led = _session()
    _fill(led, 1)
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    _fill(led, 1, first_turn=2)
    led.release_ownership()
    paths = lg.segment_paths(lg.KIND_SESSION, SESSION)
    _, newest = paths
    newest.unlink()
    monkeypatch.setattr(store_handle, "segment_paths", lambda kind, unit_id: paths)

    assert led._durable_segments() == (paths, 0)
    with suppress(lg.CrewLogError):
        list(led.iter_from(1))


def test_a_unit_below_the_threshold_stays_one_file():
    led = _session()
    _fill(led, 40)

    assert lg.segment_first_seqs(lg.KIND_SESSION, SESSION) == [1]


def test_only_a_session_unit_rolls(monkeypatch):
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", _ROLL)
    crew = _crew()
    for _ in range(40):
        crew.append("crew/finding", {}, src="crew:qa")
    led = _session()
    _fill(led, 40)

    assert len(lg.segment_first_seqs(lg.KIND_SESSION, SESSION)) > 1
    assert lg.segment_first_seqs(lg.KIND_CREW, "qa") == [1]
    assert lg.segment_first_seqs(lg.KIND_CREW, "qa") == [1]


def test_a_reopened_handle_and_a_stale_one_append_to_the_newest_segment(monkeypatch):
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", _ROLL)
    led = _session()
    stale = CrewLog.open(lg.KIND_SESSION, SESSION)
    _fill(led, 40)
    assert len(lg.segment_first_seqs(lg.KIND_SESSION, SESSION)) > 1
    assert stale.path.name == "log.jsonl"

    entry = stale.append("turn/started", {"turn": 41, "actor": "user", "depth": 0}, src="gateway")

    assert entry.seq == 41
    assert stale.path == lg.segment_paths(lg.KIND_SESSION, SESSION)[-1]
    fresh = CrewLog.open(lg.KIND_SESSION, SESSION)
    assert fresh.last_seq == 41
    assert fresh.path == stale.path


def test_append_fails_if_newest_segment_cannot_be_statted(monkeypatch, request):
    led = _session()
    request.addfinalizer(led.release_ownership)
    _fill(led, 1)
    with monkeypatch.context() as patch:
        patch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
        _fill(led, 1, first_turn=2)
    older, newest = lg.segment_paths(lg.KIND_SESSION, SESSION)
    before = {p: p.read_bytes() for p in (older, newest)}
    stat = Path.stat
    error = OSError(errno.EIO, "cannot stat newest segment")

    def fail_stat(path, *args, **kwargs):
        if path == newest:
            raise error
        return stat(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "stat", fail_stat)
        with pytest.raises(OSError) as exc:
            _fill(led, 1, first_turn=3)
    assert exc.value is error
    assert {p: p.read_bytes() for p in lg.segment_paths(lg.KIND_SESSION, SESSION)} == before
    _fill(led, 1, first_turn=3)
    assert older.read_bytes() == before[older]
    assert [line["seq"] for line in _lines(newest)[1:]] == [2, 3]


def test_newest_segment_can_disappear_after_listing(tmp_path, monkeypatch):
    older = tmp_path / "log.jsonl"
    older.write_bytes(b"header\n")
    missing = tmp_path / "log.2.jsonl"
    monkeypatch.setattr(Path, "iterdir", lambda directory: iter((older, missing)))
    assert store_paths.newest_nonempty_segment(tmp_path) == older


def test_a_grouped_append_lands_whole_in_one_segment(monkeypatch):
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", _ROLL)
    led = _session()
    _fill(led, 40)
    items = [
        {"type": "turn/started", "data": {"turn": 100 + n, "actor": "user", "depth": 0}}
        for n in range(5)
    ]

    written = led.append_many(items, src="gateway")

    newest = lg.segment_paths(lg.KIND_SESSION, SESSION)[-1]
    assert [e["seq"] for e in _lines(newest)[1:]][-5:] == [e.seq for e in written]
    assert [e.seq for e in CrewLog.open(lg.KIND_SESSION, SESSION).iter_from(1)] == list(
        range(1, 46)
    )


def test_a_thread_anchored_in_an_earlier_segment_is_accepted(monkeypatch):
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", _ROLL)
    led = _session()
    _fill(led, 40)
    assert lg.segment_first_seqs(lg.KIND_SESSION, SESSION)[1] > 2

    entry = led.append(
        "turn/started", {"turn": 41, "actor": "user", "depth": 0}, src="gateway", thread=2
    )

    assert entry.thread == 2


def test_thread_refuses_an_anchor_in_a_foreign_segment(monkeypatch, request):
    led = _session()
    request.addfinalizer(led.release_ownership)
    _fill(led, 1)
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    _fill(led, 2, first_turn=2)
    _, middle, _ = lg.segment_paths(lg.KIND_SESSION, SESSION)
    _replace_header_id(middle)

    with _raises(lg.CODE_BAD_THREAD):
        led.append(
            "turn/started", {"turn": 4, "actor": "user", "depth": 0}, src="gateway", thread=2
        )


@pytest.mark.parametrize("grouped", [False, True])
def test_roll_declines_a_foreign_newest_header(monkeypatch, request, grouped):
    led = _session()
    request.addfinalizer(led.release_ownership)
    _fill(led, 1)
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    _fill(led, 2, first_turn=2)
    paths = lg.segment_paths(lg.KIND_SESSION, SESSION)
    _, _, newest = paths
    _replace_header_id(newest)

    before = [path.read_bytes() for path in paths]
    item = {"type": "model/selected", "data": {"model": "m", "source": "config"}}
    with _raises(lg.CODE_BAD_SEGMENT):
        if grouped:
            led.append_many([item], src="gateway")
        else:
            led.append(**item, src="gateway")

    assert lg.segment_paths(lg.KIND_SESSION, SESSION) == paths
    assert [path.read_bytes() for path in paths] == before


def test_retention_ignores_a_close_in_a_foreign_newest_segment(monkeypatch):
    led = _session()
    _fill(led, 1)
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    _fill(led, 1, first_turn=2)
    led.append("session/closed", {"reason": "destroyed"}, src="gateway")
    led.release_ownership()
    _, _, newest = lg.segment_paths(lg.KIND_SESSION, SESSION)
    _replace_header_id(newest)

    directory = newest.parent
    assert store._newest_close(directory) is None
    assert not store.closed_for_good(directory)
    assert store.sweep_expired(0, now=4_102_444_800.0) == (0, 0)
    assert directory.is_dir()


@pytest.mark.parametrize("segment", [1, 2], ids=["middle", "newest"])
def test_retention_does_not_look_back_past_a_damaged_record(monkeypatch, segment):
    led = _session()
    led.append("session/closed", {"reason": "destroyed"}, src="gateway")
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    _fill(led, 2)
    led.release_ownership()
    path = lg.segment_paths(lg.KIND_SESSION, SESSION)[segment]
    intact = path.read_bytes()
    path.write_bytes(intact + b'{"type":"session/opened","seq":\n')

    directory = path.parent
    assert store._newest_close(directory) is None
    assert not store.closed_for_good(directory)
    assert store.sweep_expired(0, now=4_102_444_800.0) == (0, 0)
    assert directory.is_dir()

    path.write_bytes(intact)
    assert store.sweep_expired(0, now=4_102_444_800.0) == (1, 0)
    assert not directory.exists()


def test_retention_keeps_a_unit_with_a_foreign_middle_segment(monkeypatch):
    led = _session()
    led.append("session/closed", {"reason": "destroyed"}, src="gateway")
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    _fill(led, 2)
    led.release_ownership()
    _, middle, newest = lg.segment_paths(lg.KIND_SESSION, SESSION)
    intact = middle.read_bytes()
    _replace_header_id(middle)

    assert store._newest_close(newest.parent) is None
    assert not store.closed_for_good(newest.parent)
    assert store.sweep_expired(0, now=4_102_444_800.0) == (0, 0)
    assert newest.exists()

    middle.write_bytes(intact)
    assert store.closed_for_good(newest.parent)
    assert store.sweep_expired(0, now=4_102_444_800.0) == (1, 0)
    assert not newest.parent.exists()


def test_retention_keeps_a_unit_with_two_matching_foreign_segments(monkeypatch):
    led = _session()
    _fill(led, 1)
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    led.append("session/closed", {"reason": "destroyed"}, src="gateway")
    _fill(led, 1, first_turn=2)
    led.release_ownership()
    first, middle, newest = lg.segment_paths(lg.KIND_SESSION, SESSION)
    _replace_header_id(middle)
    _replace_header_id(newest)

    directory = first.parent
    assert store._newest_close(directory) is None
    assert not store.closed_for_good(directory)
    assert store.sweep_expired(0, now=4_102_444_800.0) == (0, 0)
    assert directory.is_dir()


def test_repair_closes_a_turn_opened_in_an_earlier_segment(monkeypatch):
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", _ROLL)
    led = _session()
    led.append("turn/started", {"turn": 1, "actor": "user", "depth": 0}, src="gateway")
    for n in range(40):
        led.append("model/selected", {"model": f"m{n}", "source": "config"}, src="gateway")
    assert len(lg.segment_first_seqs(lg.KIND_SESSION, SESSION)) > 1
    led.release_ownership()

    repaired = CrewLog.open(lg.KIND_SESSION, SESSION, repair=True)

    last = list(repaired.iter_from(1))[-1]
    assert last.type == "turn/completed" and last.data["turn"] == 1
    repaired.release_ownership()


@pytest.mark.parametrize("damage", ["foreign_header", "wrong_filename"])
def test_repair_refuses_a_middle_segment_with_bad_provenance(monkeypatch, caplog, damage):
    led = _session()
    _fill(led, 1)
    selection = {"model": "m", "source": "config"}
    led.append("model/selected", selection, src="gateway")
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    for _ in range(2):
        led.append("model/selected", selection, src="gateway")
    led.release_ownership()
    first, middle, newest = lg.segment_paths(lg.KIND_SESSION, SESSION)
    if damage == "foreign_header":
        _replace_header_id(middle)
    else:
        middle = middle.rename(middle.with_name("log.2.jsonl"))
    paths = (first, middle, newest)
    before = [path.read_bytes() for path in paths]

    CrewLog.open(lg.KIND_SESSION, SESSION, repair=True).release_ownership()

    assert [path.read_bytes() for path in paths] == before
    assert f"not repairing an interrupted turn -- segment {middle.name}" in caplog.text


def test_a_close_in_an_earlier_segment_still_reads_as_the_newest_close(monkeypatch):
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", _ROLL)
    led = _session()
    led.append("session/closed", {"reason": "destroyed"}, src="gateway")
    for n in range(40):
        led.append("model/selected", {"model": f"m{n}", "source": "config"}, src="gateway")
    assert len(lg.segment_first_seqs(lg.KIND_SESSION, SESSION)) > 1
    led.release_ownership()

    directory = lg.crew_log_dir(lg.KIND_SESSION, SESSION)
    assert store.closed_for_good(directory)


def test_retention_keeps_a_unit_with_a_close_before_a_segment_gap(monkeypatch):
    from crew_log_projection_helpers import _opened

    led = _session()
    led.append("session/closed", {"reason": "destroyed"}, src="gateway")
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    _opened(led, resumed=True)
    _fill(led, 1)
    led.release_ownership()
    _, middle, newest = lg.segment_paths(lg.KIND_SESSION, SESSION)
    middle.unlink()

    assert not store.closed_for_good(newest.parent)
    assert store._newest_close(newest.parent) is None


def test_repair_refuses_a_turn_opened_before_a_segment_gap(monkeypatch, caplog):
    from crew_log_projection_helpers import _turn_items

    led = _session()
    _fill(led, 1)
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    led.append(**_turn_items(1)[-1], src="gateway")
    led.append("model/selected", {"model": "m", "source": "config"}, src="gateway")
    led.release_ownership()
    _, middle, newest = lg.segment_paths(lg.KIND_SESSION, SESSION)
    middle.unlink()
    before = newest.read_bytes()

    repaired = CrewLog.open(lg.KIND_SESSION, SESSION, repair=True)
    repaired.release_ownership()
    assert newest.read_bytes() == before
    assert "not repairing an interrupted turn" in caplog.text
    assert "segment starts at seq 3 after seq 1" in caplog.text


def test_a_repair_given_a_stale_segment_writes_its_closers_to_the_newest(monkeypatch):
    """A roll between the caller's listing and the repair's lock must not reuse seqs."""
    from kiro_crew.crew_log.store_tail_repair import _close_interrupted_tail

    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", _ROLL)
    led = _session()
    led.append("turn/started", {"turn": 1, "actor": "user", "depth": 0}, src="gateway")
    for n in range(40):
        led.append("model/selected", {"model": f"m{n}", "source": "config"}, src="gateway")
    stale = lg.segment_paths(lg.KIND_SESSION, SESSION)[0]
    assert len(lg.segment_paths(lg.KIND_SESSION, SESSION)) > 1

    written = _close_interrupted_tail(lg.KIND_SESSION, SESSION, stale)

    assert written
    assert [e.seq for e in CrewLog.open(lg.KIND_SESSION, SESSION).iter_from(1)] == list(
        range(1, 42 + written)
    )


def test_failed_directory_sync_removes_the_segment_before_retry(monkeypatch):
    led = _session()
    _fill(led, 1)
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    sync_error = OSError(errno.EIO, "directory sync failed")
    calls = []

    def fail_sync(path, *, best_effort=False):
        calls.append(best_effort)
        if len(calls) == 1:
            raise sync_error

    with monkeypatch.context() as patch:
        patch.setattr(store_segment_writes, "fsync_dir", fail_sync)
        with pytest.raises(OSError) as error:
            _fill(led, 1, first_turn=2)
    assert error.value is sync_error
    assert calls == [False, False]
    assert lg.segment_first_seqs(lg.KIND_SESSION, SESSION) == [1]
    _fill(led, 1, first_turn=2)
    assert [e.seq for e in led.iter_from(1)] == [1, 2]
    led.release_ownership()


@pytest.mark.parametrize("grouped", [False, True])
def test_failed_segment_unlink_reports_the_indeterminate_bytes_and_retries_once(
    monkeypatch, grouped
):
    monkeypatch.setattr(
        store_handle, "now_ms", lambda: 1000
    )  # flake-ok: clock stub, not a wait bound
    led = _session()
    reference = _session("s-reference")
    _fill(reference, 1)
    _fill(led, 1)
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    target = led.path.with_name("log.2.jsonl")
    sync_error = OSError(errno.EIO, "directory sync failed")
    original_unlink = Path.unlink
    item = {"type": "turn/started", "data": {"turn": 2, "actor": "user", "depth": 0}}

    def append():
        if grouped:
            led.append_many([item], src="gateway")
        else:
            led.append(**item, src="gateway")

    def fail_sync(path, **kwargs):
        raise sync_error

    def fail_unlink(path, *args, **kwargs):
        if path == target:
            raise OSError(errno.EACCES, "unlink failed")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(
        store_handle, "now_ms", lambda: 2000
    )  # flake-ok: clock stub, not a wait bound
    with monkeypatch.context() as patch:
        patch.setattr(store_segment_writes, "fsync_dir", fail_sync)
        patch.setattr(Path, "unlink", fail_unlink)
        with pytest.raises(
            IndeterminateAppend, match="directory sync failed.*unlink failed"
        ) as error:
            append()
    assert error.value.__cause__ is sync_error
    assert error.value.written == target.read_bytes()
    cuts = led.cuts()
    assert cuts is not None
    monkeypatch.setattr(checkpoint, "MIN_ADVANCE_ENTRIES", 1)
    before = projection.fold_session(SESSION, ("timeline",))
    assert before.saved_seq == 2
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", _ROLL)
    monkeypatch.setattr(
        store_handle, "now_ms", lambda: 3000
    )  # flake-ok: clock stub, not a wait bound
    _fill(reference, 1, first_turn=2)
    reference.release_ownership()
    append()
    led.release_ownership()
    assert [(e.seq, e.data["turn"]) for e in led.iter_from(1)] == [(1, 1), (2, 2)]
    assert not target.exists()
    assert led.cuts() != cuts
    warm = projection.fold_session(SESSION, ("timeline",))
    once = projection.fold_session("s-reference", ("timeline",))
    assert warm.projection("timeline").value == once.projection("timeline").value


@pytest.mark.parametrize("operation", ["open", "iter_from"])
def test_readers_list_segments_under_the_append_lock(monkeypatch, operation):
    led = _session()
    _fill(led, 1)
    led.release_ownership()
    open_lock = store_handle._open_lock
    segment_paths = store_handle.segment_paths
    held = False
    listings = []

    @contextmanager
    def track_lock(path):
        nonlocal held
        with open_lock(path):
            held = True
            try:
                yield
            finally:
                held = False

    def listed(kind, unit_id):
        listings.append(held)
        return segment_paths(kind, unit_id)

    monkeypatch.setattr(store_handle, "_open_lock", track_lock)
    monkeypatch.setattr(store_handle, "segment_paths", listed)
    if operation == "open":
        assert CrewLog.open(lg.KIND_SESSION, SESSION).last_seq == 1
    else:
        assert [entry.seq for entry in led.iter_from(1)] == [1]
    assert listings == [True]


@pytest.mark.parametrize("repair", [False, True])
def test_append_and_repair_use_last_nonempty_segment(monkeypatch, repair):
    led = _session()
    _fill(led, 1)
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    led.append("model/selected", {"model": "m", "source": "config"}, src="gateway")
    _, newest = lg.segment_paths(lg.KIND_SESSION, SESSION)
    empty = newest.with_name("log.3.jsonl")
    empty.touch()
    led.release_ownership()

    reopened = CrewLog.open(lg.KIND_SESSION, SESSION, repair=repair)
    if not repair:
        _fill(reopened, 1, first_turn=2)
    reopened.release_ownership()
    last = _lines(newest)[-1]
    assert (last["seq"], last["type"]) == (3, "turn/completed" if repair else "turn/started")
    assert reopened.last_seq == 3
    assert empty.read_bytes() == b""


def test_the_sweep_collects_a_rolled_unit_closed_in_an_earlier_segment(monkeypatch):
    """The sweep's own path, not just the helper under it, follows the close back."""
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", _ROLL)
    led = _session()
    led.append("session/closed", {"reason": "destroyed"}, src="gateway")
    for n in range(40):
        led.append("model/selected", {"model": f"m{n}", "source": "config"}, src="gateway")
    assert len(lg.segment_first_seqs(lg.KIND_SESSION, SESSION)) > 1
    led.release_ownership()

    assert store.sweep_expired(0, now=4_102_444_800.0) == (1, 0)


def test_tail_records_of_a_stale_handle_read_the_newest_segment(monkeypatch):
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", _ROLL)
    led = _session()
    stale = CrewLog.open(lg.KIND_SESSION, SESSION)
    _fill(led, 40)
    assert len(lg.segment_first_seqs(lg.KIND_SESSION, SESSION)) > 1

    ((entry, _offset),) = stale.tail_records(1)

    assert entry.seq == 40


def test_roll_with_unsynced_unlink_reports_indeterminate(monkeypatch, request):
    led = _session()
    request.addfinalizer(led.release_ownership)
    _fill(led, 1)
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    target = led.path.with_name("log.2.jsonl")
    publish_error = OSError(errno.EIO, "sync after publish")
    written = []

    def fail_sync(path, *, best_effort=False):
        if target.exists():
            written.append(target.read_bytes())
            raise publish_error
        if not best_effort:
            raise OSError(errno.EIO, "sync after unlink")

    monkeypatch.setattr(store_segment_writes, "fsync_dir", fail_sync)
    with pytest.raises(IndeterminateAppend, match="sync after publish.*sync after unlink") as exc:
        _fill(led, 1, first_turn=2)
    assert exc.value.__cause__ is publish_error
    assert written == [exc.value.written]
    assert not target.exists()


@pytest.mark.parametrize("operation", ["open", "repair_interrupted_turn"])
def test_repair_waits_for_sync_of_unlinked_rollover(monkeypatch, request, operation):
    led = _session()
    request.addfinalizer(led.release_ownership)
    led.append("model/selected", {"model": "m", "source": "config"}, src="gateway")
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    _fill(led, 1)
    newest = led.path
    before = newest.read_bytes()
    target = newest.with_name("log.3.jsonl")

    def fail_sync(path):
        raise OSError(errno.EIO, "sync after publish" if target.exists() else "sync after unlink")

    with monkeypatch.context() as patch:
        patch.setattr(store_segment_writes, "fsync_dir", fail_sync)
        with pytest.raises(IndeterminateAppend, match="sync after publish.*sync after unlink"):
            _fill(led, 1, first_turn=2)
        assert not target.exists()
        if operation == "open":
            led.release_ownership()
            led = CrewLog.open(lg.KIND_SESSION, SESSION, repair=True)
            request.addfinalizer(led.release_ownership)
        else:
            assert led.repair_interrupted_turn() == 0
        assert newest.read_bytes() == before
    _fill(led, 1, first_turn=2)
    assert [(e.seq, e.type, e.data.get("turn")) for e in led.iter_from(1)] == [
        (1, "model/selected", None),
        (2, "turn/started", 1),
        (3, "turn/started", 2),
    ]


@pytest.fixture
def failed_roll(monkeypatch):
    led = _session()
    led.append("model/selected", {"model": "m", "source": "config"}, src="gateway")
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 1)
    target = led.path.with_name("log.2.jsonl")
    unlink = Path.unlink

    def fail_unlink(path, *args, **kwargs):
        if path == target:
            raise OSError(errno.EACCES, "unlink failed")
        return unlink(path, *args, **kwargs)

    def fail_sync(path):
        raise OSError(errno.EIO, "directory sync failed")

    with monkeypatch.context() as patch:
        patch.setattr(store_segment_writes, "fsync_dir", fail_sync)
        patch.setattr(Path, "unlink", fail_unlink)
        with pytest.raises(IndeterminateAppend, match="unlink failed"):
            _fill(led, 1)
    assert target.exists()
    yield led, target
    led.release_ownership()


def test_roll_retries_unsynced_residue_removal(monkeypatch, failed_roll):
    led, target = failed_roll
    syncs = []

    def fail_sync(path, *, best_effort=False):
        syncs.append(target.exists())
        if not best_effort:
            raise OSError(errno.EIO, "sync after unlink")

    with monkeypatch.context() as patch:
        patch.setattr(store_segment_writes, "fsync_dir", fail_sync)
        for _ in range(2):
            with pytest.raises(IndeterminateAppend, match=target.name) as exc:
                _fill(led, 1)
            assert exc.value.written == b"" and exc.value.offset == 0
            assert not target.exists()
        assert syncs == [False, False]
    _fill(led, 1)
    _fill(led, 1, first_turn=2)
    assert [(e.seq, e.data.get("turn")) for e in led.iter_from(1)] == [(1, None), (2, 1), (3, 2)]


@pytest.mark.parametrize("operation", ["open", "repair_interrupted_turn"])
def test_repair_settles_failed_roll_before_closing_turn(failed_roll, operation, request):
    led, target = failed_roll
    if operation == "open":
        led.release_ownership()
        led = CrewLog.open(lg.KIND_SESSION, SESSION, repair=True)
        request.addfinalizer(led.release_ownership)
    else:
        assert led.repair_interrupted_turn() == 0
    assert not target.exists()
    _fill(led, 1)
    assert [(e.seq, e.type) for e in led.iter_from(1)] == [
        (1, "model/selected"),
        (2, "turn/started"),
    ]
