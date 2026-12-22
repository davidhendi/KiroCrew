"""A Crew API schedule run refused before its turn is dispatched counts no failure.

The harness is ``test_crew_api_schedules``'s: each schedule names a conversation that is
deleted after the create, so every run is refused (404) before a turn starts.
"""

from __future__ import annotations

import asyncio
import copy
import time
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from test_crew_api_responses import _hermetic_home  # noqa: F401 -- autouse fixture
from test_crew_api_schedules import (  # noqa: F401 -- client and grants are fixtures
    ASK,
    _call,
    _create,
    client,
    grants,
)

from kiro_crew.cron import CronJob, CronSchedule, CronService
from kiro_crew.cron_service.model import _AUTO_PAUSE_THRESHOLD
from kiro_crew.cron_service.settlement import apply_settlement_record, freeze_terminal_record
from kiro_crew.dashboard.crew_api_schedule_runs import fire


async def _schedule_in_a_deleted_conversation(
    client, schedule: dict[str, Any]  # noqa: F811 -- the fixture's value
) -> str:
    """The job id of a schedule whose named conversation was then deleted."""
    _, conversation = await _call(client, "POST", "/v1/conversations", {})
    named = {**ASK, "schedule": schedule, "conversation": conversation["id"]}
    _, created = await _create(client, named)
    response, body = await _call(client, "DELETE", f"/v1/conversations/{conversation['id']}")
    assert response.status == 200, body
    return created["id"].removeprefix("sch_")


@pytest.mark.asyncio
async def test_timer_runs_refused_for_a_deleted_conversation_pause_it_at_its_limit(
    client,  # noqa: F811
) -> None:
    # Refused before dispatch (404: no conversation), so no turn ran and no failure counts,
    # until a retry has met the same refusal on as many runs in a row as the schedule's
    # auto-pause limit (the default): that run hands the streak to the failure count,
    # which pauses it with the usual notice. Sub-hourly, so a timer run waits out no jitter.
    job_id = await _schedule_in_a_deleted_conversation(client, {"every_secs": 60})
    crons = client.state.crons
    notice = Mock()
    crons.set_auto_pause_alert(notice)
    for run in range(1, _AUTO_PAUSE_THRESHOLD + 1):
        await crons._run_claimed_manual(job_id, crons._claim_run(job_id, "scheduled"))
        job = crons.get_job(job_id)
        assert job.last_status == "error"
        paused = run == _AUTO_PAUSE_THRESHOLD
        counted = _AUTO_PAUSE_THRESHOLD if paused else 0
        assert (job.consecutive_failures, job.enabled, job.auto_paused) == (
            counted,
            not paused,
            paused,
        )
    notice.assert_called_once()
    _, streak, reason = notice.call_args.args
    assert (streak, reason) == (_AUTO_PAUSE_THRESHOLD, job.last_error)
    # A resume gives the schedule fresh attempts: the next refusal alone counts nothing.
    assert crons.enable_job(job_id)
    await crons._run_claimed_manual(job_id, crons._claim_run(job_id, "scheduled"))
    job = crons.get_job(job_id)
    assert (job.consecutive_failures, job.enabled, job.auto_paused) == (0, True, False)
    assert client.turn.entered == []


@pytest.mark.asyncio
async def test_a_never_pause_schedule_refused_run_after_run_backs_off_unpaused(
    client,  # noqa: F811
) -> None:
    # Its owner chose never to auto-pause (0): from the default limit on, each refusal
    # counts one failure, so the schedule backs off as a failing one does, and stays
    # enabled.
    job_id = await _schedule_in_a_deleted_conversation(client, {"every_secs": 60})
    crons = client.state.crons
    assert crons.update_job(job_id, auto_pause_after_failures=0) is not None
    for run in range(1, _AUTO_PAUSE_THRESHOLD + 3):
        await crons._run_claimed_manual(job_id, crons._claim_run(job_id, "scheduled"))
        job = crons.get_job(job_id)
        counted = run if run >= _AUTO_PAUSE_THRESHOLD else 0
        assert (job.consecutive_failures, job.enabled, job.auto_paused) == (counted, True, False)
    assert job.failure_backoff_until() is not None
    assert client.turn.entered == []


@pytest.mark.asyncio
async def test_a_one_shot_refused_for_a_deleted_conversation_is_parked_with_no_failure(
    client,  # noqa: F811
) -> None:
    # A retry meets the same refusal, so the one-shot is not left due on every timer pass.
    job_id = await _schedule_in_a_deleted_conversation(client, {"at": int(time.time()) + 3600})
    crons = client.state.crons
    await crons._run_claimed_manual(job_id, crons._claim_run(job_id, "scheduled"))
    job = crons.get_job(job_id)
    assert (job.last_status, job.consecutive_failures, job.enabled) == ("error", 0, False)
    assert client.turn.entered == []


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [1, 3, 20])
async def test_refused_runs_count_failures_from_the_schedule_s_own_limit(
    client, limit: int  # noqa: F811
) -> None:
    # The streak hands over at the schedule's own auto-pause limit, never below 2 (one
    # refusal can clear) nor above the default, and that limit then pauses it.
    job_id = await _schedule_in_a_deleted_conversation(client, {"every_secs": 60})
    crons = client.state.crons
    assert crons.update_job(job_id, auto_pause_after_failures=limit) is not None
    bound = max(2, min(limit, _AUTO_PAUSE_THRESHOLD))
    for run in range(1, _AUTO_PAUSE_THRESHOLD + 2):
        await crons._run_claimed_manual(job_id, crons._claim_run(job_id, "scheduled"))
        job = crons.get_job(job_id)
        counted = run if run >= bound else 0
        paused = counted >= limit
        assert (job.consecutive_failures, job.enabled, job.auto_paused) == (
            counted,
            not paused,
            paused,
        )
        if paused:
            break
    assert job.auto_paused == (limit < _AUTO_PAUSE_THRESHOLD)
    assert client.turn.entered == []


@pytest.mark.asyncio
async def test_a_plain_pause_and_resume_keeps_the_refusal_streak(
    client,  # noqa: F811
) -> None:
    # A pause and resume that lift no auto-pause keep the streak, as they keep the failure
    # count: one refusal short of the bound, the next refused run pauses the schedule.
    job_id = await _schedule_in_a_deleted_conversation(client, {"every_secs": 60})
    crons = client.state.crons
    for _ in range(_AUTO_PAUSE_THRESHOLD - 1):
        await crons._run_claimed_manual(job_id, crons._claim_run(job_id, "scheduled"))
    assert crons.enable_job(job_id, False)
    assert crons.enable_job(job_id)
    await crons._run_claimed_manual(job_id, crons._claim_run(job_id, "scheduled"))
    job = crons.get_job(job_id)
    assert (job.consecutive_failures, job.enabled, job.auto_paused) == (
        _AUTO_PAUSE_THRESHOLD,
        False,
        True,
    )
    assert client.turn.entered == []


@pytest.mark.asyncio
async def test_a_run_whose_turn_was_dispatched_ends_the_refusal_streak(
    client,  # noqa: F811
) -> None:
    # One refusal short of the bound, a run whose turn is dispatched ends the streak.
    _, conversation = await _call(client, "POST", "/v1/conversations", {})
    named = {**ASK, "schedule": {"every_secs": 60}, "conversation": conversation["id"]}
    _, created = await _create(client, named)
    job = client.state.crons.get_job(created["id"].removeprefix("sch_"))
    job.crew_api_refused = _AUTO_PAUSE_THRESHOLD - 1
    assert await fire(client.state, job, client.state.crons) == "Done."
    assert (job.crew_api_refused, job.consecutive_failures) == (0, 0)


@pytest.mark.asyncio
async def test_the_refusal_streak_is_kept_with_the_job_across_a_restart(
    client,  # noqa: F811
) -> None:
    # Kept in the cron store with the job, so a gateway restart does not start it again.
    job_id = await _schedule_in_a_deleted_conversation(client, {"every_secs": 60})
    crons = client.state.crons
    for _ in range(_AUTO_PAUSE_THRESHOLD - 1):
        await crons._run_claimed_manual(job_id, crons._claim_run(job_id, "scheduled"))
    restarted = CronService(base_dir=crons._dir)
    restarted._load()
    job = restarted.get_job(job_id)
    assert (job.crew_api_refused, job.consecutive_failures) == (_AUTO_PAUSE_THRESHOLD - 1, 0)


@pytest.mark.parametrize("resumed", [True, False])
def test_a_held_run_record_moves_the_refusal_streak_with_the_failure_count(
    resumed: bool,
) -> None:
    # A pause or resume after the record froze keeps the job's streak, as it keeps the
    # job's failure count; otherwise the record's streak lands with the record's count.
    record = CronJob(id="refused", name="refused", message="go", run_generation=1)
    record.crew_api_refused = _AUTO_PAUSE_THRESHOLD - 1
    target = CronJob(id="refused", name="refused", message="go")
    target.user_pause_generation = 1 if resumed else 0
    apply_settlement_record(target, record)
    assert target.crew_api_refused == (0 if resumed else _AUTO_PAUSE_THRESHOLD - 1)


@pytest.mark.parametrize(
    ("run_s", "copy_s", "paused_since", "frozen"),
    [(0, 4, False, 0), (0, 4, True, 0), (4, 0, True, 0), (3, 2, False, 3)],
    ids=["dispatched", "dispatched-then-paused", "auto-pause-lifted", "refused"],
)
def test_a_record_frozen_after_a_reload_carries_the_run_s_refusal_streak(
    run_s: int, copy_s: int, paused_since: bool, frozen: int
) -> None:
    # A cancel or reap after a store reload freezes the store's copy: the record takes the
    # run's streak, or the lower one when a pause or resume came since the run started.
    job = CronJob(id="refused", name="refused", message="go")
    ran = copy.copy(job)
    ran.crew_api_refused, job.crew_api_refused = run_s, copy_s
    job.user_pause_generation = 1 if paused_since else 0
    record = freeze_terminal_record(
        job,
        ran=ran,
        last_status="error",
        last_error="stopped",
        last_run_ts=1.0,
        run_generation=1,
        result_produced=False,
        count_failure=False,
        park_one_shot=False,
        auto_paused_at_start=False,
        dispatched=True,
    )
    assert record.crew_api_refused == frozen


def _reloaded_during_a_run(base_dir: Path) -> tuple[CronService, CronJob, CronJob]:
    """A service, the job its run executes on, and the disk copy a reload then lists."""
    service = CronService(base_dir=base_dir)
    ran = CronJob(
        id="refused",
        name="refused",
        message="go",
        schedule=CronSchedule(kind="cron", cron_expr="* * * * *"),
    )
    ran.crew_api_refused = _AUTO_PAUSE_THRESHOLD - 1
    service._jobs = [ran]
    service._save()
    other = CronService(base_dir=base_dir)
    other._load()
    other._jobs[0].name = "renamed"
    other._save()
    with service._file_lock():
        service._sync()
    listed = service.get_job("refused")
    assert listed is not None and listed is not ran
    return service, ran, listed


def _stored_job(base_dir: Path) -> CronJob | None:
    stored = CronService(base_dir=base_dir)
    stored._load()
    return stored.get_job("refused")


@pytest.mark.asyncio
@pytest.mark.parametrize("scheduled", [True, False], ids=["timer-run", "hand-run"])
async def test_a_run_cancelled_after_a_reload_saves_the_streak_its_dispatch_ended(
    tmp_path: Path, scheduled: bool
) -> None:
    # Another writer's save makes the store reload a disk copy during the run, and the
    # run is then cancelled: the store keeps the streak the run's dispatch ended, whether
    # the cancel froze a record (a timer run) or wrote onto the copy (a hand run).
    service, ran, listed = await asyncio.to_thread(_reloaded_during_a_run, tmp_path)
    ran.crew_api_refused = 0  # ``_turn`` ends it on the run's object at dispatch
    await service._merge_terminal_state_with_retry(
        listed,
        "refused",
        scheduled=scheduled,
        last_status="error",
        last_error="cancelled",
        last_run_ts=time.time(),
        run_generation=1,
        dispatched=True,
        ran=ran,
    )
    job = await asyncio.to_thread(_stored_job, tmp_path)
    assert job is not None
    assert (job.name, job.crew_api_refused) == ("renamed", 0)
