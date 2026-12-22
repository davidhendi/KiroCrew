"""kiro-cli 3.x's per-process protocol logs, ``<kiro home>/logs/<stamp>-<pid>/``.

kiro-cli 3.x writes each process's logs to a folder of its own under the Kiro home
(``<stamp>-<pid>``; earlier 3.x builds name it ``<stamp>`` alone, and any name is
read), which none of the shared ``kiro-log`` folders ``diagnostics._kiro_log_dirs``
lists reaches, so a host can hold an empty ``kiro-log`` copy of ``mcp.log`` while the
populated one sits here. :func:`protocol_logs` adds these to
``diagnostics._kiro_cli_extra_logs``, the one source list behind both the
``kiro_cli_logs`` tool and the bundle, so every guard that list's readers apply
covers them unchanged. Only ``mcp.log`` is taken; nothing else a folder holds
(``kiro.log``, ``powers.log``) is ever returned. Every folder's log has the same name,
so :func:`folder_of` gives each one its folder's name to be labelled by. Its lines are
JSON events, and :func:`json_event_timestamp` reads the timestamp that makes one a log
record.

Each start of the engine deletes all but its newest few folders, so a runtime's own
folder can be gone soon after the runtime exits. :func:`hold` opens the ``mcp.log`` of
each folder a runtime's processes write, from its descendant passes on, and
:func:`keep_exited` copies it through that descriptor under the data home's ``logs/``
when the runtime exits, so a folder deleted after the death is still copied.
:func:`protocol_logs` reads those copies after the live folders.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import logging
import os
import threading
import time
from collections.abc import Callable, Collection
from pathlib import Path
from typing import BinaryIO

from kiro_crew import platform_compat
from kiro_crew.config.paths import config_dir, kiro_home

logger = logging.getLogger(__name__)

#: How many per-process folders are read, newest first: the last few processes
#: are the ones a failure report is about, and the tool's response budget is
#: divided among its sources. The kept copies are counted apart from the live folders.
MAX_FOLDERS = 3

#: A kept copy is swept once its log is older than this, or once it and the newer
#: copies would hold more than :data:`KEEP_MAX_BYTES`; each copy holds at most the newest
#: :data:`KEEP_LOG_BYTES` of its log, and a longer log's copy the tail reader's
#: truncation marker (under 64 bytes) on top.
KEEP_SECS = 24 * 3600
KEEP_MAX_BYTES = 4 * 1024 * 1024
KEEP_LOG_BYTES = 1024 * 1024

#: FAT stores an mtime to 2 s and HFS+ to 1 s, so a log written just after the
#: spawn can read as written before it.
MTIME_SLACK_SECS = 2.0

#: Serializes :func:`hold` and :func:`keep_exited` across this process's workers, so one
#: thread at a time changes the kept root or a held map.
_KEEP_LOCK = threading.Lock()

#: The mark :func:`keep_exited` leaves in a runtime's held map (no folder name is empty).
_KEPT = ""


def _root() -> Path:
    return kiro_home() / "logs"


def _kept_root() -> Path:
    return config_dir() / "logs" / "exited-runtimes"


def _kept_root_is_linked() -> bool:
    """True when ``logs`` or ``logs/exited-runtimes`` is a symlink or junction.

    Such a directory points off the data home, so nothing is read, written or swept there.
    """
    kept = _kept_root()
    return any(platform_compat.is_link_or_junction(p) for p in (kept.parent, kept))


def _newest(root: Path, *, with_empty: bool = False) -> list[tuple[float, str, Path]]:
    """Each folder of *root* holding a non-empty ``mcp.log``, newest log first.

    With *with_empty* an empty ``mcp.log`` counts too: the engine writes one at its
    start and fills it only after a session starts.

    The root and each folder must pass ``diagnostics._usable_dir`` and each log
    ``diagnostics._usable_log``, so a linked (symlink or junction) root, folder or log
    is never followed.
    """
    # Imported here: diagnostics imports this module, and the guards stay one definition.
    from kiro_crew.diagnostics import _usable_dir, _usable_log

    try:
        # Inside the try: on Python 3.12 `is_dir()` raises for an unsearchable Kiro home.
        if not _usable_dir(root):
            return []
        children = list(root.iterdir())
    except OSError:
        return []
    found: list[tuple[float, str, Path]] = []
    for child in children:
        try:
            log = child / "mcp.log"
            if _usable_dir(child) and _usable_log(log) and (with_empty or log.stat().st_size):
                found.append((log.stat().st_mtime, child.name, log))
        except OSError:
            continue
    found.sort(reverse=True)
    return found


def protocol_logs(*, every_kept: bool = False) -> list[Path]:
    """The non-empty ``mcp.log`` of the :data:`MAX_FOLDERS` newest folders, then the kept copies.

    A folder counts only when it holds one, and the newest is the one whose
    ``mcp.log`` was written last. A kept copy follows, newest first, unless its
    folder is one of those already listed or it is past :data:`KEEP_SECS` (the sweep
    runs only at a runtime exit); the :data:`MAX_FOLDERS` newest are taken, or all of
    them with *every_kept* (the bundle, which the size cap bounds). None is taken
    through a linked ``logs`` or ``logs/exited-runtimes``.
    """
    live = _newest(_root())[:MAX_FOLDERS]
    listed = {name for _, name, _ in live}
    now = time.time()
    kept = [
        log
        for mtime, name, log in ([] if _kept_root_is_linked() else _newest(_kept_root()))
        if name not in listed and now - mtime <= KEEP_SECS
    ]
    return [log for _, _, log in live] + (kept if every_kept else kept[:MAX_FOLDERS])


def hold(held: dict[str, BinaryIO], pids: Collection[int], since: float) -> None:
    """Open into *held* the ``mcp.log`` of each folder a runtime's processes wrote.

    A folder whose name ends in ``-<pid>`` for one of *pids* (the root and its recorded
    descendants) is taken when its log was written at or after *since*, the spawn, so not one an
    older process of that number left: each pid's newest, none of a pid *held* holds, and none
    once :func:`keep_exited` ran on *held*. It is opened even while empty, past the live reader's
    sensitive-path check, link guards and checked open. Event-loop callers: :func:`hold_off_loop`.
    """
    with _KEEP_LOCK:
        if _KEPT not in held:
            _hold_locked(held, pids, since)


def _hold_locked(held: dict[str, BinaryIO], pids: Collection[int], since: float) -> None:
    from kiro_crew.diagnostics import _open_log_checked, is_sensitive_path

    # The newest folder of each pid: a process writes one, so the holds stay one per pid.
    owners = {name.rpartition("-")[2] for name in held}
    for mtime, name, log in _newest(_root(), with_empty=True):
        owner = name.rpartition("-")[2]
        if mtime < since or owner in owners or not owner.isascii() or not owner.isdigit():
            continue
        if int(owner) not in pids:
            continue
        try:
            # The live reader's check, applied as it applies it: a log it refuses is never held.
            if is_sensitive_path(str(log)):
                continue
        except OSError:
            continue
        if (fd := _open_log_checked(log)) is not None:
            # A file object: a hold whose runtime reaches no exit path closes when collected.
            held[name] = os.fdopen(fd, "rb")
            owners.add(owner)


def keep_exited(held: dict[str, BinaryIO], pids: Collection[int], since: float) -> None:
    """Copy each log *held* holds, after holding *pids* as :func:`hold` does, then sweep.

    Each copy is read through its held descriptor and keeps the folder's name and the newest
    :data:`KEEP_LOG_BYTES` of the log (the tail reader's marker on top when it is longer); a
    folder copied already is left as it is. *held* ends holding only :data:`_KEPT`, its files
    closed, and a later call with it, or :func:`hold`, returns at once, so no number another
    process reused is looked up again. The sweep drops a copy past :data:`KEEP_SECS`, then the
    oldest once the newer ones hold :data:`KEEP_MAX_BYTES`. Nothing is written or swept through
    a linked ``logs`` or ``logs/exited-runtimes``. Event-loop callers: :func:`keep_exited_off_loop`.
    """
    # One exit at a time: no other exit may change the ranking a sweep deletes by.
    with _KEEP_LOCK:
        _keep_exited_locked(held, pids, since)


def _keep_exited_locked(held: dict[str, BinaryIO], pids: Collection[int], since: float) -> None:
    if _KEPT in held:
        return
    from kiro_crew.atomic_write import atomic_write
    from kiro_crew.diagnostics import _tail_fd, _usable_dir

    kept_root = _kept_root()
    _hold_locked(held, pids, since)
    taken = list(held.items())
    held.clear()
    held[_KEPT] = io.BytesIO()
    try:
        for name, log in taken:
            dest = kept_root / name
            made = False
            try:
                raw = _tail_fd(log.fileno(), KEEP_LOG_BYTES)
                # Checked before anything is made: a linked `logs` or root is never followed.
                if not raw or _kept_root_is_linked():
                    continue
                kept_root.mkdir(parents=True, exist_ok=True)
                if not _usable_dir(kept_root):
                    continue
                try:
                    dest.mkdir()
                except FileExistsError:
                    # Copied once already; the `finally` below still closes its hold.
                    continue
                made = True
                if _usable_dir(dest):
                    atomic_write(dest / "mcp.log", raw)
            except OSError:
                # Only the empty folder this attempt made goes: the sweep below never reaches one.
                if made:
                    with contextlib.suppress(OSError):
                        dest.rmdir()
    finally:
        for _, log in taken:
            log.close()
    if _kept_root_is_linked():
        return
    total = 0
    now = time.time()
    for mtime, _, kept in _newest(kept_root):
        with contextlib.suppress(OSError):
            total += kept.stat().st_size
            if now - mtime > KEEP_SECS or total > KEEP_MAX_BYTES:
                kept.unlink()
                kept.parent.rmdir()


async def _off_loop(
    work: Callable[[dict[str, BinaryIO], Collection[int], float], None],
    held: dict[str, BinaryIO],
    pids: Collection[int],
    spawned_at: float | None,
) -> None:
    """*work* on a worker thread; a failure is logged at debug, never raised.

    *spawned_at* is the runtime's spawn on the ``time.time()`` clock, or None when
    unknown, which bounds nothing. It is moved back :data:`MTIME_SLACK_SECS` for file
    systems that store a coarse mtime.
    """
    since = 0.0 if spawned_at is None else spawned_at - MTIME_SLACK_SECS
    try:
        await asyncio.to_thread(work, held, frozenset(pids), since)
    except Exception:
        logger.debug("%r for runtime %s failed", work, sorted(pids), exc_info=True)


async def hold_off_loop(
    held: dict[str, BinaryIO], pids: Collection[int], spawned_at: float | None
) -> None:
    """:func:`hold` from the runtime's spawn, through :func:`_off_loop`."""
    await _off_loop(hold, held, pids, spawned_at)


async def keep_exited_off_loop(
    held: dict[str, BinaryIO], pids: Collection[int], spawned_at: float | None
) -> None:
    """:func:`keep_exited` from the runtime's spawn, through :func:`_off_loop`."""
    await _off_loop(keep_exited, held, pids, spawned_at)


def json_event_timestamp(line: str) -> str | None:
    """The ``timestamp`` of a line that is one whole kiro-cli 3.x JSON event; else None.

    3.x's ``mcp.log`` writes one JSON object per line, ``{"timestamp": ...}`` first, so
    such a line starts a record exactly as a date-led text line does. It counts only
    when ``{`` is the line's first character (an indented object is nested in a
    frame) and the WHOLE line parses as an object whose ``timestamp`` is a string
    ``diagnostics._RECORD_START`` matches: a pretty-printed frame's ``{`` or
    ``"key": {`` line does not parse alone, and a JSON-RPC envelope has no such field.
    """
    from kiro_crew.diagnostics import _RECORD_START

    if not line.startswith("{"):
        return None
    try:
        event = json.loads(line)
    except (ValueError, RecursionError):
        # RecursionError: a planted line of deep nesting must read as a continuation.
        return None
    stamp = event.get("timestamp") if isinstance(event, dict) else None
    return stamp if isinstance(stamp, str) and _RECORD_START.match(stamp) else None


def folder_of(log: Path) -> str | None:
    """The folder name of a log :func:`protocol_logs` returned; None for any other log."""
    return log.parent.name if log.parent.parent in (_root(), _kept_root()) else None
