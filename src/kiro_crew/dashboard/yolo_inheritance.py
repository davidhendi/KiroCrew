"""A chat's own YOLO keeps the sessions it created on Trust for as long as it lives.

The grant (``chat_yolo``) stays that one chat's, so a worker's deny-rule override cards
still ask. The worker gets what a Trust on the chat gives it (``approval_inheritance``),
marked with the session whose YOLO it rests on (``approval_posture.rest_trust_on``).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from kiro_crew.dashboard import approval_posture, chat_yolo
from kiro_crew.dashboard.approval_inheritance import plan_descendant_postures
from kiro_crew.dashboard.background_tasks import running_asks_nobody, wake_follows_chat_mode
from kiro_crew.dashboard.card_send import card_turn_running
from kiro_crew.dashboard.chat_utils_slots import effective_session_key
from kiro_crew.dashboard.deny_override import slot_is_owners, turn_follows_chat_mode
from kiro_crew.dashboard.effective_mode import _from_channel, chat_yolo_reaches
from kiro_crew.sel import sel

logger = logging.getLogger(__name__)


def _give(child: Any, session: str) -> None:
    child._trust = True
    child._trust_owner_set = False
    child._trust_card_scoped = False
    child._posture_inherited = True
    approval_posture.rest_trust_on(child, session)  # last: a ``_trust`` write drops the mark


def _passes_on(worker: Any) -> bool:
    """Whether a turn in *worker* may pass on the YOLO its Trust rests on.

    As ``chat_yolo_reaches`` for the YOLO's own chat, or where only the verified creator
    wrote besides the owner and no teammate can (``wake_follows_chat_mode``).
    """
    if not slot_is_owners(worker) or _from_channel(worker, False):
        return False
    if not getattr(worker, "running", False) or turn_follows_chat_mode(worker):
        return True
    return wake_follows_chat_mode(worker)


def carry_to_new(child: Any, creator: Any) -> None:
    """Give a just-made *child* the Trust that *creator*'s live YOLO stands for.

    The creator's own YOLO, else the one its Trust rests on, on a turn that YOLO reaches
    (never a cron delivery's or a channel's, nor a Dashboard card's, whose words a page
    chose). A child that already took a Trust of the creator's own keeps that one.
    """
    if getattr(child, "_trust", False) or card_turn_running(effective_session_key(creator)):
        return
    if chat_yolo_reaches(creator) and not running_asks_nobody(creator):
        _give(child, effective_session_key(creator))
    elif approval_posture.trust_reaches_subagents(creator) and _passes_on(creator):
        if session := approval_posture.yolo_session(creator):
            _give(child, session)


def hand_down(state: Any, slot: Any, audit_caller: Callable[[str], str]) -> list[Any]:
    """Put the sessions *slot* already created on Trust while its own YOLO is live.

    The walk, and what it may raise, is a Trust pick's (``plan_descendant_postures``).
    Returns the slots it raised, whose waiting cards the caller answers.
    """
    session = effective_session_key(slot)
    if not chat_yolo.live(session) or not slot_is_owners(slot):
        return []
    plan = plan_descendant_postures(state._slots.values(), slot, may_raise=True, carried="trust")
    for change in plan:
        _give(change.slot, session)
    raised = [change.slot for change in plan if change.slot._trust]
    if raised:
        try:
            sel().log_api_access(
                caller=audit_caller("dashboard:mode"),
                operation="mode_change:inherited",
                outcome="changed",
                resources=",".join(f"{s.key}=trust" for s in raised) + f"|from_yolo:{slot.key}",
            )
        except Exception:
            logger.warning("SEL audit failed for inherited YOLO trust", exc_info=True)
    return raised


def hand_down_restored(state: Any) -> None:
    """At boot, once the chats are back: every kept per-chat YOLO reaches its workers again."""
    for slot in list(state._slots.values()):
        try:
            hand_down(state, slot, lambda _label: "dashboard:kept_after_restart")
        except Exception:
            logger.warning("Could not hand a kept YOLO to the workers of %s", slot.key)


def drop_ended(state: Any) -> None:
    """Clear each Trust whose YOLO ended, so no reader of the held flag counts it as standing."""
    for slot in list(state._slots.values()):
        session = approval_posture.yolo_session(slot)
        if session and not chat_yolo.held(session):
            slot._trust = False
