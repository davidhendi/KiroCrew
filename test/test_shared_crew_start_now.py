"""Start now on a real admission service: the forced write, the memory floor, restart, audit."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest
from shared_crew_host_isolation import host_isolation  # noqa: F401
from test_shared_crew_admission import A, S, _admit, _Gate, _open, _service

from kiro_crew.config.sections_shared_crew import START_NOW_EXTRA_MAX
from kiro_crew.shared_crew import admission_start_now as sn
from kiro_crew.shared_crew.admission import Liveness, ReasonCode, RuntimeOwnershipRef
from kiro_crew.shared_crew.contracts import ActionOutcome, ActionType
from kiro_crew.shared_crew.identity import unknown_actor
from kiro_crew.testing.clock import ManualClock

pytestmark = pytest.mark.usefixtures("host_isolation")
BOUND = 30.0


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock(start=20_000.0)


def _memory(available: float, floor: float = 1.0, cause: str = ""):
    async def read():
        return floor, available, cause

    return read


_ROOMY = _memory(64.0)


async def _queued_turn(svc, who=A):
    gate = _Gate()
    running = await _admit(svc, who=who, session="busy", digest="busy")
    queued = await _admit(svc, who=who, session="waiting", digest="waiting")
    assert running.admitted and queued.queued
    task = asyncio.ensure_future(queued.run(gate.body()))
    return queued, gate, task


@pytest.mark.asyncio
async def test_a_forced_start_writes_admitted_and_the_waiter_runs(tmp_path, clock):
    svc = _service(_open(tmp_path / "t.db", clock), clock, principal_concurrency=1)
    queued, gate, task = await _queued_turn(svc)
    outcome = await sn.start_now(svc, queued.work.work_id, memory_reader=_ROOMY)
    assert outcome.started and outcome.forced and outcome.over == ("principal",)
    assert outcome.in_use == 1
    await asyncio.wait_for(gate.started.wait(), BOUND)
    record = await svc.current_work(queued.work.work_id)
    assert record.extra[sn.FORCED_KEY] is True
    assert record.extra[sn.FORCED_OVER_KEY] == ["principal"]
    assert record.deadline_at is not None
    gate.release.set()
    assert await asyncio.wait_for(task, BOUND) == "done"
    assert svc.scheduler.forced_in_use() == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("available", "cause", "refused"),
    [
        (0.5, "", True),
        (1.0, "", False),
        (2.0, "", False),
        (-1.0, "host_read_unanswered", True),
        (-1.0, "", True),
    ],
)
@pytest.mark.parametrize("floor", [1.0, 0.0])
async def test_the_memory_floor_refuses_below_and_when_unreadable(
    tmp_path, clock, available, cause, refused, floor
):
    svc = _service(_open(tmp_path / "t.db", clock), clock, principal_concurrency=1)
    queued, gate, task = await _queued_turn(svc)
    outcome = await sn.start_now(
        svc, queued.work.work_id, memory_reader=_memory(available, floor=floor, cause=cause)
    )
    refused = refused if floor else available < 0
    assert outcome.started is (not refused)
    if refused:
        assert outcome.reason is ReasonCode.MEMORY_FLOOR
        assert outcome.detail["memory"] == ("unreadable" if available < 0 else "below_floor")
        assert svc.scheduler.is_queued(queued.work.work_id)
        assert svc.live_work(queued.work.work_id).state is S.QUEUED
    task.cancel()
    gate.release.set()
    await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_a_reader_that_raises_refuses(tmp_path, clock):
    svc = _service(_open(tmp_path / "t.db", clock), clock, principal_concurrency=1)
    queued, gate, task = await _queued_turn(svc)

    async def broken():
        raise OSError("no reading")

    outcome = await sn.start_now(svc, queued.work.work_id, memory_reader=broken)
    assert outcome.reason is ReasonCode.MEMORY_FLOOR
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_the_memory_is_read_only_for_a_turn_that_would_be_forced(tmp_path, clock):
    svc = _service(_open(tmp_path / "t.db", clock), clock, principal_concurrency=1)
    running = await _admit(svc, session="busy", digest="busy")
    calls: list[int] = []

    async def counting():
        calls.append(1)
        return 1.0, 64.0, ""

    assert (await sn.start_now(svc, running.work.work_id, memory_reader=counting)).started
    assert (await sn.start_now(svc, "w_unknown", memory_reader=counting)).reason is (
        ReasonCode.NOT_QUEUED
    )
    assert calls == []


@pytest.mark.asyncio
async def test_a_parked_message_is_not_queued(tmp_path, clock):
    svc = _service(_open(tmp_path / "t.db", clock), clock, principal_concurrency=2)
    parked = await _admit(svc, session="busy", digest="p", park=True)
    assert parked.queued
    outcome = await sn.start_now(svc, parked.work.work_id, memory_reader=_ROOMY)
    assert outcome.reason is ReasonCode.NOT_QUEUED


@pytest.mark.asyncio
async def test_admission_off_answers_not_queued(tmp_path, clock):
    svc = _service(_open(tmp_path / "t.db", clock), clock, admission_enabled=False)
    outcome = await sn.start_now(svc, "w_any", memory_reader=_ROOMY)
    assert outcome.reason is ReasonCode.NOT_QUEUED


@pytest.mark.asyncio
async def test_two_concurrent_calls_force_exactly_once(tmp_path, clock):
    svc = _service(_open(tmp_path / "t.db", clock), clock, principal_concurrency=1)
    queued, gate, task = await _queued_turn(svc)
    both = await asyncio.gather(
        sn.start_now(svc, queued.work.work_id, memory_reader=_ROOMY),
        sn.start_now(svc, queued.work.work_id, memory_reader=_ROOMY),
    )
    assert sorted(o.forced for o in both) == [False, True]
    assert all(o.started for o in both)
    assert svc.scheduler.forced_in_use() == 1
    gate.release.set()
    await asyncio.wait_for(task, BOUND)


@pytest.mark.asyncio
async def test_a_failed_admission_write_is_not_reported_started(tmp_path, clock, monkeypatch):
    svc = _service(_open(tmp_path / "t.db", clock), clock, principal_concurrency=1)
    queued, gate, task = await _queued_turn(svc)
    store = svc._store
    real = store.advance
    entered = asyncio.Event()
    release = asyncio.Event()

    async def failing(work, state, **kw):
        if state is S.ADMITTED and work.work_id == queued.work.work_id:
            entered.set()
            await release.wait()
            raise OSError("disk full")
        return await real(work, state, **kw)

    monkeypatch.setattr(store, "advance", failing)
    first = asyncio.ensure_future(sn.start_now(svc, queued.work.work_id, memory_reader=_ROOMY))
    await asyncio.wait_for(entered.wait(), BOUND)
    second = asyncio.ensure_future(sn.start_now(svc, queued.work.work_id, memory_reader=_ROOMY))
    await asyncio.sleep(0)
    assert not second.done()
    release.set()
    for outcome in await asyncio.gather(first, second):
        assert not outcome.started
        assert outcome.reason is ReasonCode.RUNTIME_ERROR
    gate.release.set()
    await asyncio.gather(task, return_exceptions=True)
    assert not gate.started.is_set()


@pytest.mark.asyncio
async def test_an_expired_background_turn_ends_instead_of_starting(tmp_path, clock):
    svc = _service(_open(tmp_path / "t.db", clock), clock, principal_concurrency=1)
    queued, gate, task = await _queued_turn(svc)
    live = svc._live[queued.work.work_id]
    clock.advance(live.ticket.expires_at - clock.time() + 1)
    outcome = await sn.start_now(svc, queued.work.work_id, memory_reader=_ROOMY)
    assert not outcome.started
    assert outcome.reason is ReasonCode.NOT_QUEUED
    assert outcome.detail == {"queue": "expired"}
    assert svc.scheduler.forced_in_use() == 0
    assert (await svc.current_work(queued.work.work_id)).state is S.EXPIRED
    await asyncio.gather(task, return_exceptions=True)
    assert not gate.started.is_set()


@pytest.mark.asyncio
async def test_an_expired_turn_whose_sender_waits_still_starts(tmp_path, clock):
    svc = _service(_open(tmp_path / "t.db", clock), clock, principal_concurrency=1)
    queued, gate, task = await _queued_turn(svc)
    live = svc._live[queued.work.work_id]
    live.ticket.wait_while = lambda: True
    clock.advance(live.ticket.expires_at - clock.time() + 1)
    outcome = await sn.start_now(svc, queued.work.work_id, memory_reader=_ROOMY)
    assert outcome.started and outcome.forced
    gate.release.set()
    await asyncio.wait_for(task, BOUND)


@pytest.mark.asyncio
async def test_a_third_start_is_refused_while_two_forced_turns_run(tmp_path, clock):
    svc = _service(
        _open(tmp_path / "t.db", clock), clock, principal_concurrency=1, crew_concurrency=8
    )
    await _admit(svc, session="busy", digest="busy")
    cap = START_NOW_EXTRA_MAX
    waiting = [await _admit(svc, session=f"w{i}", digest=f"w{i}") for i in range(cap + 1)]
    *allowed, extra = (w.work.work_id for w in waiting)
    for work_id in allowed:
        assert (await sn.start_now(svc, work_id, memory_reader=_ROOMY)).forced
    refused = await sn.start_now(svc, extra, memory_reader=_ROOMY)
    assert refused.reason is ReasonCode.START_NOW_LIMIT
    assert refused.start_now_usage() == {"in_use": cap, "max": cap}


@pytest.mark.asyncio
async def test_a_restart_with_one_forced_turn_running_keeps_in_use_at_one(tmp_path, clock):
    path = tmp_path / "t.db"
    store = _open(path, clock)
    svc = _service(store, clock, principal_concurrency=1)
    await _admit(svc, session="busy", digest="busy")
    queued = await _admit(svc, session="waiting", digest="waiting")
    assert (await sn.start_now(svc, queued.work.work_id, memory_reader=_ROOMY)).forced
    forced = store.get_sync(queued.work.work_id)
    ref = RuntimeOwnershipRef(forced.work_id, containment_unit="kirocrew-rt-forced.scope")
    store.advance_sync(forced, S.RUNNING, runtime=ref)
    store.tasks.close()
    store2 = _open(path, clock)
    svc2 = _service(
        store2,
        clock,
        principal_concurrency=1,
        liveness=lambda r: Liveness.ALIVE if r.containment_unit else Liveness.STOPPED,
    )
    await svc2.ensure_ready()
    assert store2.get_sync(forced.work_id).state is S.RECONCILING
    assert sn.forced_in_use(svc2) == {"in_use": 1, "max": START_NOW_EXTRA_MAX}


@pytest.mark.asyncio
async def test_a_restart_does_not_count_a_normally_admitted_turn(tmp_path, clock):
    path = tmp_path / "t.db"
    store = _open(path, clock)
    svc = _service(store, clock, principal_concurrency=1)
    running = await _admit(svc, session="busy", digest="busy")
    ref = RuntimeOwnershipRef(running.work.work_id, containment_unit="kirocrew-rt-x.scope")
    store.advance_sync(running.work, S.RUNNING, runtime=ref)
    store.tasks.close()
    store2 = _open(path, clock)
    svc2 = _service(
        store2,
        clock,
        principal_concurrency=1,
        liveness=lambda r: Liveness.ALIVE if r.containment_unit else Liveness.STOPPED,
    )
    await svc2.ensure_ready()
    assert svc2.scheduler.forced_in_use() == 0


def _recorded(outcome=None, refusal="", caller=sn.CALLER_DASHBOARD):
    with (
        patch("kiro_crew.shared_crew.audit.schedule_action_audit") as audit,
        patch("kiro_crew.metrics.events.emit_counter") as counter,
    ):
        sn.record_attempt(
            actor=unknown_actor(None),
            caller=caller,
            session_key="dashboard:waiting",
            target="w_1",
            outcome=outcome,
            refusal=refusal,
        )
    return audit, counter


_CLOSED = {
    "outcome": {"started", "already_started", "refused", "failed"},
    "reason": {
        "none",
        "not_queued",
        "start_now_limit",
        "memory_floor",
        "owner_only",
        "app_token",
        "runtime_error",
    },
    "over": {"none", "principal", "crew", "both"},
    "caller": {"dashboard", "app", "internal"},
}


@pytest.mark.parametrize(
    ("outcome", "refusal", "expected"),
    [
        (
            sn.StartNowOutcome(True, forced=True, over=("principal", "crew"), in_use=1),
            "",
            ("started", "none", "both", ActionOutcome.APPLIED),
        ),
        (sn.StartNowOutcome(True), "", ("already_started", "none", "none", ActionOutcome.APPLIED)),
        (
            sn.StartNowOutcome(False, reason=ReasonCode.START_NOW_LIMIT, in_use=2),
            "",
            ("refused", "start_now_limit", "none", ActionOutcome.REJECTED),
        ),
        (
            sn.StartNowOutcome(False, reason=ReasonCode.MEMORY_FLOOR, detail={"memory": "x"}),
            "",
            ("refused", "memory_floor", "none", ActionOutcome.REJECTED),
        ),
        (
            sn.StartNowOutcome(False, reason=ReasonCode.NOT_QUEUED),
            "",
            ("refused", "not_queued", "none", ActionOutcome.REJECTED),
        ),
        (None, sn.REASON_OWNER_ONLY, ("refused", "owner_only", "none", ActionOutcome.REJECTED)),
        (None, sn.REASON_APP_TOKEN, ("refused", "app_token", "none", ActionOutcome.REJECTED)),
        (
            sn.StartNowOutcome(False, reason=ReasonCode.RUNTIME_ERROR),
            "",
            ("failed", "runtime_error", "none", ActionOutcome.FAILED),
        ),
    ],
)
def test_each_attempt_is_one_audit_row_and_one_closed_set_count(outcome, refusal, expected):
    audit, counter = _recorded(outcome, refusal)
    metric_outcome, reason, over, audit_outcome = expected
    assert audit.call_count == 1 and counter.call_count == 1
    args, kwargs = audit.call_args
    assert args == (ActionType.START_NOW,)
    assert kwargs["outcome"] is audit_outcome
    assert kwargs["target"] == "w_1"
    assert kwargs["extra"]["code"] == reason
    name, attrs = counter.call_args.args
    assert name == "kirocrew.shared_crew.start_now"
    assert attrs == {
        "outcome": metric_outcome,
        "reason": reason,
        "over": over,
        "caller": "dashboard",
    }
    for key, value in attrs.items():
        assert value in _CLOSED[key]


def test_the_audit_row_carries_no_free_text():
    audit, _counter = _recorded(sn.StartNowOutcome(True, forced=True, over=("principal",)))
    extra = audit.call_args.kwargs["extra"]
    assert set(extra) == {"over", "in_use", "max", "code", "forced", "caller"}


@pytest.mark.parametrize("caller", [sn.CALLER_DASHBOARD, sn.CALLER_APP, sn.CALLER_INTERNAL])
def test_the_caller_type_reaches_the_audit_and_the_count(caller):
    audit, counter = _recorded(None, sn.REASON_OWNER_ONLY, caller=caller)
    assert audit.call_args.kwargs["extra"]["caller"] == caller
    assert counter.call_args.args[1]["caller"] == caller


def test_an_unknown_caller_type_counts_as_dashboard():
    _audit, counter = _recorded(None, sn.REASON_OWNER_ONLY, caller="mystery")
    assert counter.call_args.args[1]["caller"] == sn.CALLER_DASHBOARD


@pytest.mark.parametrize(
    ("claims", "expected"),
    [
        ({"app": "board-app"}, sn.CALLER_APP),
        ({"internal_auth": True}, sn.CALLER_INTERNAL),
        ({"internal_auth": True, "app": ""}, sn.CALLER_INTERNAL),
        ({}, sn.CALLER_DASHBOARD),
    ],
)
def test_caller_of_reads_the_authenticated_claims(claims, expected):
    assert sn.caller_of(claims) == expected
