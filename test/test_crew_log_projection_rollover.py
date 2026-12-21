"""A rolled session unit folds, and lists, exactly as the same unit in one file."""

from __future__ import annotations

import itertools
import os

import pytest
from crew_log_projection_helpers import (  # noqa: F401 -- fixtures are used by name
    GATEWAY,
    _isolated_home,
    _log,
    _opened,
    _tool,
    _turn,
)

from kiro_crew import crew_log as lg
from kiro_crew.crew_log import projection as crew_log
from kiro_crew.crew_log import read, store_handle, store_paths

_NAMES = (*crew_log.PROJECTION_NAMES, "outline")


def _write(unit_id: str, monkeypatch) -> None:
    """The same entries at the same times, whichever unit they are written to."""
    clock = itertools.count(1_700_000_000_000)
    monkeypatch.setattr(
        store_handle, "now_ms", lambda: next(clock)
    )  # flake-ok: clock stub, not a wait bound
    handle = _log(unit_id)
    _opened(handle)
    for turn in range(1, 9):
        _turn(handle, turn, credits=0.5 * turn)
        _tool(handle, turn, f"c{turn}", "shell")
    handle.append("session/closed", {"reason": "shutdown"}, src=GATEWAY)


def test_a_rolled_unit_folds_exactly_as_an_unrolled_one(monkeypatch):
    _write("s-flat", monkeypatch)
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 2000)
    _write("s-rolled", monkeypatch)

    assert lg.segment_first_seqs(lg.KIND_SESSION, "s-flat") == [1]
    assert len(lg.segment_first_seqs(lg.KIND_SESSION, "s-rolled")) > 2
    flat = crew_log.fold_session("s-flat", _NAMES)
    rolled = crew_log.fold_session("s-rolled", _NAMES)
    assert rolled.last_seq == flat.last_seq
    for name in _NAMES:
        assert rolled.projection(name).value == flat.projection(name).value, name
    # A second fold resumes from the savepoint the first one wrote, across the segments.
    again = crew_log.fold_session("s-rolled", _NAMES)
    for name in _NAMES:
        assert again.projection(name).value == flat.projection(name).value, name


def test_an_active_rolled_unit_is_listed_by_its_newest_segment(monkeypatch):
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 2000)
    _write("s-rolled", monkeypatch)
    directory = lg.crew_log_dir(lg.KIND_SESSION, "s-rolled")
    head, *rest = lg.segment_paths(lg.KIND_SESSION, "s-rolled")
    assert rest
    os.utime(head, (1_000, 1_000))
    os.utime(rest[-1], (2_000, 2_000))
    os.utime(directory, (1_500, 1_500))

    assert read._written_at(directory) == pytest.approx(2_000)


def test_a_fold_taken_before_a_roll_continues_across_it(monkeypatch):
    """The savepoint and the cached bundle both survive the writer starting a segment."""
    _write("s-flat", monkeypatch)
    monkeypatch.setattr(store_paths, "SEGMENT_ROLL_BYTES", 2000)
    clock = itertools.count(1_700_000_000_000)
    monkeypatch.setattr(
        store_handle, "now_ms", lambda: next(clock)
    )  # flake-ok: clock stub, not a wait bound
    handle = _log("s-rolled")
    _opened(handle)
    for turn in range(1, 4):
        _turn(handle, turn, credits=0.5 * turn)
        _tool(handle, turn, f"c{turn}", "shell")
    before = crew_log.fold_session("s-rolled", _NAMES)
    assert len(lg.segment_first_seqs(lg.KIND_SESSION, "s-rolled")) > 1
    for turn in range(4, 9):
        _turn(handle, turn, credits=0.5 * turn)
        _tool(handle, turn, f"c{turn}", "shell")
    handle.append("session/closed", {"reason": "shutdown"}, src=GATEWAY)

    flat = crew_log.fold_session("s-flat", _NAMES)
    later = crew_log.fold_session("s-rolled", _NAMES, since=before)
    cold = crew_log.fold_session("s-rolled", _NAMES)
    for name in _NAMES:
        assert later.projection(name).value == flat.projection(name).value, name
        assert cold.projection(name).value == flat.projection(name).value, name
