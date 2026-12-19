"""The live rows a slot is built from, with how many archived rows come before them.

A slot's absolute positions (a session-control cursor, a turn's crew-log ordinal)
count every durable row the chat ever wrote (``_disk_older_durable_count``). A
size rotation moves the oldest rows into ``sessions/archive/``, and every load
builds the slot from the live files alone, so the load adds the archived rows
back: otherwise a restart moves each position down by the rows a rotation took.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from itertools import islice
from typing import TYPE_CHECKING, Any, TypeVar

from kiro_crew.dashboard.state import durable_row_count
from kiro_crew.history_archive_text import readable_rotated_count, rotated_durable_count

if TYPE_CHECKING:
    from kiro_crew.dashboard.state import _ChatSlot
    from kiro_crew.history import ConversationLog

logger = logging.getLogger(__name__)

T = TypeVar("T")


class RestoredRows(list[dict[str, Any]]):
    """Live rows, oldest first, that follow *archived* durable rows of the same chat."""

    def __init__(self, rows: list[dict[str, Any]], archived: int) -> None:
        super().__init__(rows)
        self.archived = archived


def read(conv_log: ConversationLog, key: str, *, chained: bool = True) -> RestoredRows:
    """*key*'s live rows (*chained*: of its whole tab chain) and their archived count. BLOCKING.

    The two describe one state of the chat, whatever rotation runs meanwhile.
    """
    reader = conv_log.read_messages_chained if chained else conv_log.read_messages
    keys = (conv_log.chained_keys(key) if chained else None) or [key]
    rows, archived = with_archived(conv_log, keys, lambda: reader(key))
    if archived is not None:
        return RestoredRows(rows, archived)
    # The record does not vouch for an archive: count its rows against the very
    # live rows returned, so a row found in both files counts once.
    live: list[dict[str, Any]] = []
    total = 0
    for one in keys:
        try:
            part, rotated, fresh = conv_log._read_projection.live_and_rotated(one)
            count = durable_row_count(rotated) - durable_row_count(part) + durable_row_count(fresh)
        except OSError:
            # A segment that cannot be read. The chat still opens, as its live rows
            # do; its positions then count only the archived rows that read back.
            part = conv_log.read_messages(one)
            count = readable_rotated_count(conv_log._dir, conv_log._path(one).stem)
            logger.error(
                "The archive of %s is damaged: its message positions count %d archived row(s)",
                one,
                count,
                exc_info=True,
            )
        live.extend(part)
        total += count
    return RestoredRows(live, total)


def with_archived(
    conv_log: ConversationLog, keys: list[str], read_live: Callable[[], T]
) -> tuple[T, int | None]:
    """``read_live()`` and the durable archived rows of *keys* before what it read. BLOCKING.

    The count is ``None`` when the records do not vouch for it, or when a rotation
    ran during the read. A rotation always rewrites the live file, so files that did
    not change rule one out. When one did (an append), the count is taken again: a
    rotation writes its segment first and records it last, so the same vouched count
    on both sides of the read means none ran.
    """
    files = _live_stats(conv_log, keys)
    before = _recorded(conv_log, keys)
    live = read_live()
    if before is None or files == _live_stats(conv_log, keys):
        return live, before
    return live, before if before == _recorded(conv_log, keys) else None


def _live_stats(conv_log: ConversationLog, keys: list[str]) -> list[tuple[int, int, int] | None]:
    """The inode, size and mtime of each of *keys*' live files; ``None`` for one absent."""
    stats: list[tuple[int, int, int] | None] = []
    for key in keys:
        try:
            st = conv_log._path(key).stat()
        except OSError:
            stats.append(None)
        else:
            stats.append((st.st_ino, st.st_size, st.st_mtime_ns))
    return stats


def _recorded(conv_log: ConversationLog, keys: list[str]) -> int | None:
    from kiro_crew.dashboard import slot_window_tail  # call-time: it imports this module

    total = 0
    for key in keys:
        try:
            count = rotated_durable_count(
                conv_log._dir, conv_log._path(key), slot_window_tail.may_hold_transient_role
            )
        except OSError:
            return None
        if count is None:
            return None
        total += count
    return total


def set_position_base(slot: _ChatSlot, older_durable: int, archived: int) -> None:
    """Point *slot*'s positions past *older_durable* live rows and *archived* ones before them.

    ``_disk_older_rotated_rows`` takes the same count, so the live-file count, which
    stays relative to the live file, still adds up to the base.
    """
    slot._disk_older_durable_count = older_durable + archived
    slot._disk_older_rotated_rows = archived


def set_frozen_prefix(slot: _ChatSlot, rows: list[dict[str, Any]], older: int) -> None:
    """Record the first *older* of *rows* as what *slot* leaves on disk, ahead of its window.

    *rows* is what :func:`read` returned, or a plain list for a chat being written
    for the first time (an import), which has no archive. ``islice``, not a slice:
    this runs on the event loop, and a slice would copy the whole prefix.
    """
    slot._disk_older_count = older
    archived = rows.archived if isinstance(rows, RestoredRows) else 0
    set_position_base(slot, durable_row_count(islice(rows, older)), archived)


__all__ = ["RestoredRows", "read", "set_frozen_prefix", "set_position_base", "with_archived"]
