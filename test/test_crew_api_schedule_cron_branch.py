"""The gateway's cron callback hands a Crew API schedule to its own run path.

The callback is the real one ``_init_cron`` builds, through the harness of
``test_cron_host_sign_in_hold``: only the fire-time gate's pool and the generic turn
(session acquire, stream) are stand-ins. ``crew_api_schedule_runs.fire`` is replaced, so
these tests show which jobs reach it and which gates run first; what a run does is
``test_crew_api_schedules``'s.
"""

from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest
from cron_gateway_integration_helpers import _make_gw_for_llm, _make_llm_job
from test_crew_api_responses import _hermetic_home  # noqa: F401 -- autouse fixture
from test_crew_api_schedules import (  # noqa: F401
    BOT,
    GRANT,
    _call,
    _create,
    _item,
    _settled,
    client,
    grants,
)
from test_cron_host_sign_in_hold import (  # noqa: F401
    _EXPIRED,
    _fire,
    _gateway_callback,
    _Identity,
    install_identity,
)

from kiro_crew.cron import CronService
from kiro_crew.dashboard import crew_api_schedule_runs as runs
from kiro_crew.dashboard import local_authorization as la
from kiro_crew.dashboard.crew_api_schedules import served
from kiro_crew.slack import gateway
from kiro_crew.testing.wait import async_wait_until, default_timeout, finished


async def _execute(gw, job, tmp_path) -> None:
    service = CronService(base_dir=tmp_path)
    async with _gateway_callback(gw) as (on_job, _stream, _command):
        service._on_job = on_job
        await service._execute(job)


async def _drain(schedule_runs) -> None:
    # A grant read that finds the grant ended starts the removal from its own task.
    while schedule_runs._tasks:
        await finished(asyncio.gather(*schedule_runs._tasks), "the grant read and its removal")


@pytest.mark.asyncio
async def test_a_schedule_of_the_crew_api_runs_as_its_own_turn() -> None:
    gw, job = _make_gw_for_llm(), _make_llm_job()
    job.created_by = runs.owner_tag("grt_0123456789abcdef")
    fire = AsyncMock(return_value="Done.")
    with patch.object(runs, "fire", fire):
        result, stream, _ = await _fire(gw, job)
    assert result == "Done."
    fire.assert_awaited_once_with(gw.dashboard_state, job, gw.cron_svc)
    # The generic cron turn did not run.
    gw.sessions.get_or_create.assert_not_awaited()
    stream.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_failed_schedule_turn_tells_the_owner_and_a_skip_does_not() -> None:
    gw, job = _make_gw_for_llm(), _make_llm_job()
    job.created_by = runs.owner_tag(None)
    gw._alert_cron_failure = AsyncMock(return_value=True)

    async def failed(_state, job, _svc):
        job.last_status, job.last_error = "error", "the engine failed"
        job.record_failure()

    with patch.object(runs, "fire", failed):
        result, _, _ = await _fire(gw, job)
    assert result is None
    gw._alert_cron_failure.assert_awaited_once_with(job, "the engine failed")

    gw, job = _make_gw_for_llm(), _make_llm_job()
    job.created_by = runs.owner_tag(None)
    gw._alert_cron_failure = AsyncMock(return_value=True)
    with patch.object(runs, "fire", AsyncMock(return_value=runs.GRANT_PAUSED_SKIP)):
        await _fire(gw, job)
    gw._alert_cron_failure.assert_not_awaited()


@pytest.mark.asyncio
async def test_any_other_job_keeps_the_generic_turn() -> None:
    gw, job = _make_gw_for_llm(), _make_llm_job()
    job.created_by = "app:notely"
    fire = AsyncMock(return_value="Done.")
    with patch.object(runs, "fire", fire):
        await _fire(gw, job)
    fire.assert_not_awaited()


@pytest.mark.asyncio
async def test_an_expired_host_sign_in_holds_a_schedule_too(
    install_identity, tmp_path  # noqa: F811
) -> None:
    install_identity(_Identity(_EXPIRED))
    gw, job = _make_gw_for_llm(), _make_llm_job()
    job.created_by = runs.owner_tag(None)
    job.crew_api_response = "resp_old"
    job.crew_api_run_at = 1234.0
    job.crew_api_status = job.last_status = "ok"
    previous = served(job)["last_run"]
    assert previous == {"at": 1234, "status": "ok", "response": "resp_old"}
    fire = AsyncMock(return_value="Done.")
    with patch.object(runs, "fire", fire):
        await _execute(gw, job, tmp_path)
    fire.assert_not_awaited()
    assert served(job)["last_run"] == previous
    # A run that never started, not a skip: its history row reads why.
    assert job.run_never_started and not job.run_skipped


@pytest.mark.asyncio
async def test_a_fire_time_refusal_clears_the_previous_response(tmp_path) -> None:
    gw, job = _make_gw_for_llm(), _make_llm_job()
    job.created_by = runs.owner_tag(None)
    job.crew_api_response = "resp_old"
    job.crew_api_run_at = 1234.0
    job.crew_api_status = job.last_status = "ok"
    previous = served(job)["last_run"]
    assert previous == {"at": 1234, "status": "ok", "response": "resp_old"}
    fire = AsyncMock(return_value="Done.")
    with (
        patch.object(runs, "fire", fire),
        patch(
            "kiro_crew.slack.gateway._await_cron_fire_time_gate",
            AsyncMock(return_value=("refused", False)),
        ),
    ):
        await _execute(gw, job, tmp_path)
    fire.assert_not_awaited()
    assert job.crew_api_response == ""
    assert job.crew_api_run_at > previous["at"]
    assert served(job)["last_run"] == {"at": int(job.crew_api_run_at), "status": "error"}


@pytest.mark.asyncio
async def test_a_fire_time_refusal_of_a_manual_run_names_no_response(tmp_path) -> None:
    gw, job = _make_gw_for_llm(), _make_llm_job()
    job.created_by = runs.owner_tag(None)
    job.crew_api_response = "resp_old"
    schedule_runs = runs.ScheduleRuns(store=MagicMock(), conversations=MagicMock())
    setattr(gw.dashboard_state, runs.RUNS_ATTR, schedule_runs)
    promised = schedule_runs.expect(job.id)
    fire = AsyncMock(return_value="Done.")
    with (
        patch.object(runs, "fire", fire),
        patch(
            "kiro_crew.slack.gateway._await_cron_fire_time_gate",
            AsyncMock(return_value=("refused", False)),
        ),
    ):
        await _execute(gw, job, tmp_path)
    fire.assert_not_awaited()
    # No Response exists under the promised id yet, so last_run names none.
    assert served(job)["last_run"] == {"at": int(job.crew_api_run_at), "status": "error"}
    # Left for the route's settle, which keeps the failed Response under it.
    assert schedule_runs.promised == {job.id: promised}


@pytest.mark.asyncio
async def test_a_fire_time_refusal_writes_a_denied_audit_row(tmp_path) -> None:
    gw, job = _make_gw_for_llm(), _make_llm_job()
    job.created_by = runs.owner_tag(None)
    service = CronService(base_dir=tmp_path)
    with (
        patch.object(runs, "fire", AsyncMock(return_value="Done.")),
        patch(
            "kiro_crew.slack.gateway._await_cron_fire_time_gate",
            AsyncMock(return_value=("refused", False)),
        ),
    ):
        async with _gateway_callback(gw) as (on_job, _stream, _command):
            # The harness stands in the gateway's SEL; this test reads what it got.
            audit = gateway.sel.return_value
            service._on_job = on_job
            await service._execute(job)
    denied = [
        c.kwargs
        for c in audit.log_tool_invocation.call_args_list
        if c.kwargs.get("tool_name") == "cron_message_dispatch"
    ]
    assert denied == [
        {
            "session_key": f"cron:{job.id}",
            "tool_name": "cron_message_dispatch",
            "tool_kind": "cron_message",
            "outcome": "denied",
        }
    ]


@pytest.mark.asyncio
async def test_a_paused_bot_preserves_the_last_completed_run(tmp_path) -> None:
    gw, job = _make_gw_for_llm(), _make_llm_job()
    job.created_by = runs.owner_tag(None)
    job.crew_api_response = "resp_old"
    job.crew_api_run_at = 1234.0
    job.crew_api_status = job.last_status = "ok"
    previous = served(job)["last_run"]
    assert previous == {"at": 1234, "status": "ok", "response": "resp_old"}
    fire = AsyncMock(return_value="Done.")
    with (
        patch.object(runs, "fire", fire),
        patch(
            "kiro_crew.slack.gateway._skips_for_paused_bot",
            AsyncMock(return_value=True),
        ),
    ):
        await _execute(gw, job, tmp_path)
    fire.assert_not_awaited()
    assert job.run_skipped
    assert served(job)["last_run"] == previous


@pytest.mark.asyncio
@pytest.mark.parametrize("gate", ["governance deny", "starved gate", "host sign-in", "paused Bot"])
@pytest.mark.parametrize("grant", ["ended", "paused", "refused", "working"])
async def test_a_gate_that_stops_the_run_still_removes_an_ended_grants_schedule(
    tmp_path, grants, gate, grant  # noqa: F811
) -> None:
    # Without the removal the stopped schedule stays: a one-shot parks or retries.
    gw, job = _make_gw_for_llm(), _make_llm_job(agent_id=BOT)
    job.created_by = runs.owner_tag(GRANT)
    if grant == "ended":
        del grants.rows[GRANT]  # the app gave up its own access
    elif grant == "paused":
        grants.rows[GRANT]["status"] = la.PAUSED
    elif grant == "refused":
        grants.rows[GRANT]["scopes"] = []
    judged = grants.grant = Mock(wraps=grants.grant)
    schedule_runs = runs.ScheduleRuns(store=MagicMock(), conversations=MagicMock())
    setattr(gw.dashboard_state, runs.RUNS_ATTR, schedule_runs)
    crons = gw.dashboard_state.crons = MagicMock()
    crons.is_running = MagicMock(return_value=False)
    crons.remove_job_async = AsyncMock(return_value=True)
    stops = {
        "governance deny": patch(
            "kiro_crew.slack.gateway._await_cron_fire_time_gate",
            AsyncMock(return_value=("refused", False)),
        ),
        "starved gate": patch(
            "kiro_crew.slack.gateway._await_cron_fire_time_gate",
            AsyncMock(return_value=(None, True)),
        ),
        "host sign-in": patch(
            "kiro_crew.preflight.expired_host_credential", AsyncMock(return_value=_EXPIRED)
        ),
        "paused Bot": patch(
            "kiro_crew.slack.gateway._skips_for_paused_bot", AsyncMock(return_value=True)
        ),
    }[gate]
    fire = AsyncMock(return_value="Done.")
    with patch.object(runs, "fire", fire), stops:
        await _execute(gw, job, tmp_path)
        await _drain(schedule_runs)
    fire.assert_not_awaited()
    judged.assert_called_once_with(GRANT)
    if grant == "ended":
        crons.remove_job_async.assert_awaited_once_with(
            job.id, actor=runs.OPERATION, source="crew_api"
        )
    else:
        crons.remove_job_async.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("grant", ["ended", "working"])
async def test_a_deadline_in_the_sign_in_notice_still_removes_an_ended_grants_schedule(
    grants, grant  # noqa: F811
) -> None:
    # The run's deadline cancels the hold's notice, after the run was held.
    gw, job = _make_gw_for_llm(), _make_llm_job(agent_id=BOT)
    job.created_by = runs.owner_tag(GRANT)
    if grant == "ended":
        del grants.rows[GRANT]  # the app gave up its own access
    judged = grants.grant = Mock(wraps=grants.grant)
    schedule_runs = runs.ScheduleRuns(store=MagicMock(), conversations=MagicMock())
    setattr(gw.dashboard_state, runs.RUNS_ATTR, schedule_runs)
    crons = gw.dashboard_state.crons = MagicMock()
    crons.is_running = MagicMock(return_value=False)
    crons.remove_job_async = AsyncMock(return_value=True)
    gw._alert_cron_failure = AsyncMock(side_effect=asyncio.CancelledError)
    fire = AsyncMock(return_value="Done.")
    with (
        patch.object(runs, "fire", fire),
        patch("kiro_crew.preflight.expired_host_credential", AsyncMock(return_value=_EXPIRED)),
    ):
        # The callback itself: the service's run would take the cancel as its stop.
        with pytest.raises(asyncio.CancelledError):
            await _fire(gw, job)
        await _drain(schedule_runs)
    fire.assert_not_awaited()
    gw._alert_cron_failure.assert_awaited_once()
    judged.assert_called_once_with(GRANT)
    if grant == "ended":
        crons.remove_job_async.assert_awaited_once_with(
            job.id, actor=runs.OPERATION, source="crew_api"
        )
    else:
        crons.remove_job_async.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_stop_returns_before_its_grant_read_and_the_schedule_still_goes(
    grants, monkeypatch  # noqa: F811
) -> None:
    # A run's deadline cancels what its stop awaits: the read must not be one of those.
    from kiro_crew import bot_pause

    gw, job = _make_gw_for_llm(), _make_llm_job(agent_id=BOT)
    job.created_by = runs.owner_tag(GRANT)
    del grants.rows[GRANT]  # the app gave up its own access
    entered, release = threading.Event(), threading.Event()
    judge = runs._judge_grant

    def held(*args):
        entered.set()
        # Held past finished()'s bound, so a stop that awaits the read fails there.
        release.wait(2 * default_timeout())
        return judge(*args)

    monkeypatch.setattr(runs, "_judge_grant", held)
    schedule_runs = runs.ScheduleRuns(store=MagicMock(), conversations=MagicMock())
    setattr(gw.dashboard_state, runs.RUNS_ATTR, schedule_runs)
    crons = gw.dashboard_state.crons = MagicMock()
    crons.is_running = MagicMock(return_value=False)
    crons.remove_job_async = AsyncMock(return_value=True)
    try:
        with (
            patch.object(runs, "fire", AsyncMock(return_value="Done.")),
            patch("kiro_crew.slack.gateway._skips_for_paused_bot", AsyncMock(return_value=True)),
        ):
            result, _, _ = await finished(_fire(gw, job), "the paused-Bot stop")
        assert result == bot_pause.PAUSED_SKIP
        await async_wait_until(entered.is_set)
        assert schedule_runs._tasks
        crons.remove_job_async.assert_not_awaited()
    finally:
        release.set()
    await _drain(schedule_runs)
    crons.remove_job_async.assert_awaited_once_with(job.id, actor=runs.OPERATION, source="crew_api")


@pytest.mark.asyncio
async def test_a_message_no_turn_takes_still_removes_an_ended_grants_schedule(
    client,  # noqa: F811
) -> None:
    _, created = await _create(client)
    job_id = created["id"].removeprefix("sch_")
    del client.grants.rows[GRANT]  # the app gave up its own access
    job = client.state.crons.get_job(job_id)
    job.message = "\ud800"  # changed elsewhere into text no turn takes
    assert await runs.fire(client.state, job, client.state.crons) is None
    assert client.turn.entered == []
    assert job.last_error == "input must be valid Unicode text"
    await async_wait_until(lambda: client.state.crons.get_job(job_id) is None)


@pytest.mark.asyncio
async def test_a_grant_that_ends_before_dispatch_still_loses_its_schedule(
    client, monkeypatch  # noqa: F811
) -> None:
    _, created = await _create(client)
    job_id = created["id"].removeprefix("sch_")
    checks = runs._last_checks

    def ended_first(*args):
        client.grants.rows.pop(GRANT, None)  # the app gives up its access while the run waits
        return checks(*args)

    monkeypatch.setattr(runs, "_last_checks", ended_first)
    job = client.state.crons.get_job(job_id)
    assert await runs.fire(client.state, job, client.state.crons) is None
    assert client.turn.entered == []
    assert job.last_error.endswith("the app's access changed before the run")
    await async_wait_until(lambda: client.state.crons.get_job(job_id) is None)


@pytest.mark.asyncio
async def test_a_bot_paused_in_the_admission_wait_still_removes_an_ended_grants_schedule(
    client, monkeypatch  # noqa: F811
) -> None:
    from kiro_crew import bot_pause, crew_pause
    from kiro_crew.shared_crew import admission_gate

    _, created = await _create(client)
    job_id = created["id"].removeprefix("sch_")

    async def admit(coro, **_kwargs):
        # The app gives up its access and the owner pauses the Bot while the run waits.
        client.grants.rows.pop(GRANT, None)
        monkeypatch.setattr(crew_pause, "paused_roots", lambda: ["member-reviewer"])
        monkeypatch.setattr(bot_pause, "paused_bot_for_job", lambda _job, _cfg: BOT)
        return await coro

    gate = SimpleNamespace(
        **{name: getattr(admission_gate, name) for name in dir(admission_gate)},
    )
    gate.admit_and_run = admit
    monkeypatch.setattr(runs, "admission_gate", gate)
    job = client.state.crons.get_job(job_id)
    assert await runs.fire(client.state, job, client.state.crons) == bot_pause.PAUSED_SKIP
    assert client.turn.entered == []
    await async_wait_until(lambda: client.state.crons.get_job(job_id) is None)


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", ["gate timeout", "deadline"])
async def test_a_run_stopped_in_the_admission_wait_still_removes_an_ended_grants_schedule(
    client, monkeypatch, stop  # noqa: F811
) -> None:
    from kiro_crew import executors
    from kiro_crew.shared_crew import admission_gate

    _, created = await _create(client)
    job_id = created["id"].removeprefix("sch_")

    async def starved(*_args, **_kwargs):
        raise executors.CronQueueTimeout(300.0)

    async def admit(coro, **_kwargs):
        client.grants.rows.pop(GRANT, None)  # the app gives up its access while the run waits
        if stop == "gate timeout":
            # The fire-time gate the run repeats after the wait never gets a worker.
            monkeypatch.setattr(executors, "run_in_cron_gate_pool", starved)
            return await coro
        # The cron deadline cancels the run while it waits.
        coro.close()
        raise asyncio.CancelledError

    gate = SimpleNamespace(
        **{name: getattr(admission_gate, name) for name in dir(admission_gate)},
    )
    gate.admit_and_run = admit
    monkeypatch.setattr(runs, "admission_gate", gate)
    job = client.state.crons.get_job(job_id)
    if stop == "gate timeout":
        assert await runs.fire(client.state, job, client.state.crons) is None
        # Kept as a run that never started, so a one-shot is not consumed.
        assert job.run_never_started
        assert "fire-time gate" in job.last_error
    else:
        with pytest.raises(asyncio.CancelledError):
            await runs.fire(client.state, job, client.state.crons)
    assert client.turn.entered == []
    await async_wait_until(lambda: client.state.crons.get_job(job_id) is None)


@pytest.mark.asyncio
async def test_a_starved_gate_preserves_the_last_completed_run(tmp_path) -> None:
    gw, job = _make_gw_for_llm(), _make_llm_job()
    job.created_by = runs.owner_tag(None)
    job.crew_api_response = "resp_old"
    job.crew_api_run_at = 1234.0
    job.crew_api_status = job.last_status = "ok"
    previous = served(job)["last_run"]
    assert previous == {"at": 1234, "status": "ok", "response": "resp_old"}

    async def starved(job, **_kwargs):
        job.last_status = "error"
        job.run_never_started = True
        return None, True

    fire = AsyncMock(return_value="Done.")
    with (
        patch.object(runs, "fire", fire),
        patch("kiro_crew.slack.gateway._await_cron_fire_time_gate", starved),
    ):
        await _execute(gw, job, tmp_path)
    fire.assert_not_awaited()
    assert served(job)["last_run"] == previous
    # A run that never started, not a skip: its history row reads why.
    assert job.run_never_started and not job.run_skipped


@pytest.mark.asyncio
async def test_a_run_that_raises_keeps_a_failed_response_under_its_id(
    client, monkeypatch  # noqa: F811
) -> None:
    async def broken_judge(job):
        raise RuntimeError("boom")

    monkeypatch.setattr(runs, "_judge", broken_judge)
    _, created = await _create(client)
    response, started = await _call(client, "POST", _item(created["id"], run=True))
    assert response.status == 202, started
    schedule = await _settled(client, created["id"])
    assert schedule["last_run"]["response"] == started["response"]
    assert schedule["last_run"]["status"] == "error"
    response, kept = await _call(client, "GET", f"/v1/responses/{started['response']}")
    assert response.status == 200, kept
    assert (kept["status"], kept["error"]["message"]) == ("failed", runs.RUN_FAILED)
