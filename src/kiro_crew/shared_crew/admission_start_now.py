"""Start now: the machine owner starts one queued chat turn ahead of fair admission.

:func:`start_now` checks the memory floor, then asks :meth:`FairScheduler.force_admit`
for a slot above the limits holding the turn, and writes ``admitted`` with
``extra.forced`` so a restart keeps counting it (``AdmissionService._reconcile_one``).
The turn's own waiter then runs it as for a normal admission, through the session
start gate and the MCP spawn gate.

At most :data:`START_NOW_EXTRA_MAX` forced turns hold a slot at once, host-wide. A
forced turn counts in every active total, so the scope it went over admits nothing
new until it is back under its limit. Every attempt is audited
(``ActionType.START_NOW``) and counted; no prompt text reaches either.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from kiro_crew.config.sections_shared_crew import START_NOW_EXTRA_MAX
from kiro_crew.shared_crew.admission import (
    TERMINAL,
    AcceptedWork,
    InvalidTransition,
    OperationState,
    ReasonCode,
    StaleRevision,
)
from kiro_crew.shared_crew.contracts import ActionOutcome, ActionType, ActorContext
from kiro_crew.shared_crew.scheduler import Decision

if TYPE_CHECKING:
    from kiro_crew.shared_crew.admission_gate import AdmissionService

logger = logging.getLogger(__name__)

FORCED_KEY = "forced"
FORCED_OVER_KEY = "forced_over"

OUTCOME_STARTED = "started"
OUTCOME_ALREADY_STARTED = "already_started"
OUTCOME_REFUSED = "refused"
OUTCOME_FAILED = "failed"
REASON_NONE = "none"
REASON_NOT_QUEUED = "not_queued"
REASON_START_NOW_LIMIT = "start_now_limit"
REASON_MEMORY_FLOOR = "memory_floor"
REASON_OWNER_ONLY = "owner_only"
REASON_APP_TOKEN = "app_token"
REASON_RUNTIME_ERROR = "runtime_error"
OVER_NONE = "none"
OVER_PRINCIPAL = "principal"
OVER_CREW = "crew"
OVER_BOTH = "both"
CALLER_DASHBOARD = "dashboard"
CALLER_APP = "app"
CALLER_INTERNAL = "internal"
_CALLERS = frozenset({CALLER_DASHBOARD, CALLER_APP, CALLER_INTERNAL})

#: ``(floor_gb, available_gb, cause)``; available is negative when unmeasurable.
MemoryReader = Callable[[], Awaitable[tuple[float, float, str]]]


@dataclass(frozen=True)
class StartNowOutcome:
    """What one Start now call did."""

    started: bool
    forced: bool = False
    over: tuple[str, ...] = ()
    in_use: int = 0
    max: int = START_NOW_EXTRA_MAX
    work: AcceptedWork | None = None
    reason: ReasonCode | None = None
    detail: dict[str, Any] = field(default_factory=dict)

    def start_now_usage(self) -> dict[str, int]:
        return {"in_use": self.in_use, "max": self.max}


async def read_host_memory() -> tuple[float, float, str]:
    """The spawn floor and the host's free-memory reading, read in a worker thread."""
    from kiro_crew.subagent import _host_memory_reading_off_loop, _spawn_memory_floor_and_cost

    floor, _cost = await asyncio.to_thread(_spawn_memory_floor_and_cost)
    available, cause = await _host_memory_reading_off_loop(floor)
    return floor, available, cause


async def _memory_refusal(reader: MemoryReader) -> dict[str, Any] | None:
    """Why host memory refuses a forced start, or None when it allows one. Fails closed."""
    try:
        floor, available, cause = await reader()
    except Exception:  # noqa: BLE001 -- an unreadable reading refuses
        logger.debug("shared crew: start now memory read failed", exc_info=True)
        return {"memory": "unreadable"}
    if available < 0:
        return {"memory": "unreadable", "cause": str(cause or "")[:64]}
    if available < floor:
        return {"memory": "below_floor"}
    return None


def caller_of(request: Any) -> str:
    """The authenticated caller type of *request*: ``app``, ``internal`` or ``dashboard``."""
    getter = getattr(request, "get", None)
    if not callable(getter):
        return CALLER_DASHBOARD
    if getter("app"):
        return CALLER_APP
    if getter("internal_auth") is True:
        return CALLER_INTERNAL
    return CALLER_DASHBOARD


def forced_in_use(service: AdmissionService) -> dict[str, int]:
    return {"in_use": service.scheduler.forced_in_use(), "max": START_NOW_EXTRA_MAX}


async def start_now(
    service: AdmissionService,
    work_id: str,
    *,
    memory_reader: MemoryReader | None = None,
) -> StartNowOutcome:
    """Start queued chat turn *work_id* now. Safe to repeat: it leaves the queue once."""
    scheduler = service.scheduler
    if not service.enabled or not work_id:
        return StartNowOutcome(False, reason=ReasonCode.NOT_QUEUED)
    live = service._live.get(work_id)
    if live is None:
        return StartNowOutcome(False, reason=ReasonCode.NOT_QUEUED)
    if scheduler.is_active(work_id):
        return await _already_started(scheduler, live)
    if not scheduler.is_queued(work_id):
        return StartNowOutcome(
            False, reason=ReasonCode.NOT_QUEUED, in_use=scheduler.forced_in_use(), work=live.work
        )
    refused = await _memory_refusal(memory_reader or read_host_memory)
    if refused is not None:
        return StartNowOutcome(
            False,
            reason=ReasonCode.MEMORY_FLOOR,
            in_use=scheduler.forced_in_use(),
            detail=refused,
        )
    if (
        scheduler.is_queued(work_id)
        and service._clock() >= live.ticket.expires_at
        and not live.ticket.waits()
    ):
        # The same expiry check ``_promote`` makes: an expired turn ends, never runs.
        await service._end(live, OperationState.EXPIRED, reason=ReasonCode.QUEUE_EXPIRED)
        return StartNowOutcome(
            False,
            reason=ReasonCode.NOT_QUEUED,
            in_use=scheduler.forced_in_use(),
            work=live.work,
            detail={"queue": "expired"},
        )
    result = scheduler.force_admit(work_id, extra_max=START_NOW_EXTRA_MAX)
    if result.decision is Decision.REJECTED:
        return StartNowOutcome(False, reason=result.reason, in_use=result.in_use)
    if not result.forced:
        return await _already_started(scheduler, live)
    if not await _write_admitted(service, live, result.over):
        return StartNowOutcome(
            False,
            reason=ReasonCode.RUNTIME_ERROR,
            in_use=scheduler.forced_in_use(),
            work=live.work,
        )
    return StartNowOutcome(
        True, forced=True, over=result.over, in_use=result.in_use, work=live.work
    )


async def _already_started(scheduler: Any, live: Any) -> StartNowOutcome:
    """The answer for work already holding a slot, once its admission write has landed."""
    if await _admission_durable(live):
        return StartNowOutcome(True, in_use=scheduler.forced_in_use(), work=live.work)
    return StartNowOutcome(
        False, reason=ReasonCode.RUNTIME_ERROR, in_use=scheduler.forced_in_use(), work=live.work
    )


async def _admission_durable(live: Any) -> bool:
    """Whether *live*'s admission is in the store: an in-flight write is awaited first.

    A slot is reserved before its ``admitted`` write; a write that fails ends the
    work (``_fail_closed`` sets ``ended``), so only a stored, unended admission counts.
    """
    while live.work.state is OperationState.QUEUED and not live.ended.is_set():
        if live.admitted.is_set():
            break
        waiters = [
            asyncio.ensure_future(live.admitted.wait()),
            asyncio.ensure_future(live.ended.wait()),
        ]
        try:
            await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for waiter in waiters:
                waiter.cancel()
    state = live.work.state
    return not live.ended.is_set() and state is not OperationState.QUEUED and state not in TERMINAL


async def _write_admitted(service: AdmissionService, live: Any, over: tuple[str, ...]) -> bool:
    """Record the forced admission, as ``_promote`` does for a normal one, and wake the waiter.

    True once the store holds the admission; False when the write failed and the
    work was ended (``_fail_closed``) or a concurrent writer moved it elsewhere.
    """
    store = service._store
    assert store is not None
    try:
        live.work = await store.advance(
            live.work,
            OperationState.ADMITTED,
            deadline_at=service._deadline_for(live.ticket.work_class, service._clock()),
            extra={FORCED_KEY: True, FORCED_OVER_KEY: list(over)},
        )
    except (StaleRevision, InvalidTransition):
        current = await store.get(live.work.work_id)
        if current is not None:
            live.work = current
    except Exception:
        service._fail_closed(live, "start now")
        return False
    live.admitted.set()
    return await _admission_durable(live)


def over_label(over: tuple[str, ...]) -> str:
    """The metric's ``over`` value: ``none``, ``principal``, ``crew`` or ``both``."""
    if not over:
        return OVER_NONE
    if len(over) > 1:
        return OVER_BOTH
    return OVER_PRINCIPAL if over[0] == OVER_PRINCIPAL else OVER_CREW


def metric_reason(outcome: StartNowOutcome | None, refusal: str) -> str:
    """The metric's ``reason`` value, from a gate *refusal* or the outcome's code."""
    if refusal == REASON_APP_TOKEN:
        return REASON_APP_TOKEN
    if refusal:
        return REASON_OWNER_ONLY
    if outcome is None or outcome.started:
        return REASON_NONE
    if outcome.reason is ReasonCode.START_NOW_LIMIT:
        return REASON_START_NOW_LIMIT
    if outcome.reason is ReasonCode.MEMORY_FLOOR:
        return REASON_MEMORY_FLOOR
    if outcome.reason is ReasonCode.RUNTIME_ERROR:
        return REASON_RUNTIME_ERROR
    return REASON_NOT_QUEUED


def metric_outcome(outcome: StartNowOutcome | None) -> str:
    if outcome is not None and outcome.reason is ReasonCode.RUNTIME_ERROR:
        return OUTCOME_FAILED
    if outcome is None or not outcome.started:
        return OUTCOME_REFUSED
    return OUTCOME_STARTED if outcome.forced else OUTCOME_ALREADY_STARTED


def record_attempt(
    *,
    actor: ActorContext,
    caller: str,
    session_key: str,
    target: str,
    outcome: StartNowOutcome | None = None,
    refusal: str = "",
) -> None:
    """Audit, log and count one Start now attempt. *refusal* names a gate refusal. Never raises."""
    caller = caller if caller in _CALLERS else CALLER_DASHBOARD
    started = outcome is not None and outcome.started
    failed = metric_outcome(outcome) == OUTCOME_FAILED
    forced = outcome is not None and outcome.forced
    reason = metric_reason(outcome, refusal)
    over = over_label(outcome.over) if outcome is not None and forced else OVER_NONE
    in_use = outcome.in_use if outcome is not None else 0
    extra: dict[str, Any] = {
        "over": list(outcome.over) if outcome is not None else [],
        "in_use": in_use,
        "max": START_NOW_EXTRA_MAX,
        "code": reason,
        "forced": forced,
        "caller": caller,
    }
    if outcome is not None and outcome.detail:
        extra.update(outcome.detail)
    if started:
        logger.info(
            "shared crew: start now %s on %s (forced=%s, over=%s, in use %d/%d)",
            target,
            session_key,
            forced,
            over,
            in_use,
            START_NOW_EXTRA_MAX,
        )
    else:
        logger.info("shared crew: start now refused for %s on %s (%s)", target, session_key, reason)
    try:
        from kiro_crew.shared_crew.audit import schedule_action_audit

        schedule_action_audit(
            ActionType.START_NOW,
            session_key=session_key,
            initiator=actor,
            outcome=(
                ActionOutcome.APPLIED
                if started
                else ActionOutcome.FAILED if failed else ActionOutcome.REJECTED
            ),
            target=target,
            extra=extra,
        )
    except Exception:  # noqa: BLE001 -- the audit must not change the answer
        logger.debug("shared crew: start now audit failed", exc_info=True)
    from kiro_crew.metrics.events import SHARED_CREW_START_NOW, emit_counter

    emit_counter(
        SHARED_CREW_START_NOW,
        {
            "outcome": metric_outcome(outcome),
            "reason": reason,
            "over": over,
            "caller": caller,
        },
    )


__all__ = [
    "FORCED_KEY",
    "FORCED_OVER_KEY",
    "StartNowOutcome",
    "caller_of",
    "forced_in_use",
    "read_host_memory",
    "record_attempt",
    "start_now",
]
