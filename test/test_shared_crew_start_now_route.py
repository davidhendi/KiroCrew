"""``POST /api/chat/slots/{slot}/start-now``: each answer, and that only the machine owner gets one."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from shared_crew_host_isolation import host_isolation  # noqa: F401
from test_shared_crew_entry_points import ALICE
from test_shared_crew_entry_points import service as _service
from test_shared_crew_teammate_owner_access import OWNER, TEAMMATES, _fresh, _publish  # noqa: F401

from kiro_crew.config.sections_shared_crew import START_NOW_EXTRA_MAX
from kiro_crew.shared_crew import admission_entry
from kiro_crew.shared_crew import admission_start_now as sn
from kiro_crew.shared_crew import routes_admission
from kiro_crew.shared_crew.admission import OperationKind
from kiro_crew.shared_crew.teammate_access import is_owner_only_for_teammates

pytestmark = pytest.mark.usefixtures("host_isolation")
service = _service
TAB = "tab-start-now"
PATH = f"/api/chat/slots/{TAB}/start-now"


@pytest.fixture(autouse=True)
def _roomy(_floor_monkeypatch):
    async def read():
        return 1.0, 64.0, ""

    _floor_monkeypatch.setattr(sn, "read_host_memory", read)
    yield
    admission_entry._PENDING_SLOTS.clear()
    admission_entry._RUNNING_SLOTS.clear()


def _request(who: str = "owner", slot: str = TAB) -> Any:
    app = web.Application()
    app["state"] = SimpleNamespace(owner_id=OWNER, _slots={TAB: SimpleNamespace(key=TAB)})
    request = make_mocked_request(
        "POST", f"/api/chat/slots/{slot}/start-now", app=app, match_info={"slot": slot}
    )
    if who == "internal":
        request["internal_auth"] = True
        request["user"] = OWNER
    elif who == "internal_with_owner_claims":
        # Token auth leaves the app claim absent for an internal caller today; the
        # route refuses one even if it ever carried the owner's dashboard claims.
        request["internal_auth"] = True
        request["app"] = ""
        request["user"] = OWNER
    elif who == "unknown":
        pass
    elif who == "app":
        request["app"] = "board-app"
        request["user"] = OWNER
    else:
        _publish(request, who)
    return request


async def _call(who: str = "owner", slot: str = TAB) -> tuple[int, dict]:
    resp = await routes_admission.api_slot_start_now(_request(who, slot))
    return resp.status, json.loads(resp.text)


async def _queue(service, n: int = 1) -> list[str]:
    await service.admit(
        budget_key=ALICE,
        session_key="dashboard:busy",
        operation=OperationKind.CHAT_TURN,
        idempotency_key="start-now-busy-01",
    )
    ids = []
    for i in range(n):
        admission = await service.admit(
            budget_key=ALICE,
            session_key=f"dashboard:wait{i}",
            operation=OperationKind.CHAT_TURN,
            idempotency_key=f"start-now-wait-{i:02d}",
        )
        assert admission.queued and admission.work
        ids.append(admission.work.work_id)
    return ids


def _pend(work_id: str) -> None:
    admission_entry.mark_admission_pending(TAB, True, work_id)


def test_the_path_is_owner_only_for_teammates():
    assert is_owner_only_for_teammates(SimpleNamespace(path=PATH, method="POST"))
    assert not is_owner_only_for_teammates(
        SimpleNamespace(path="/api/chat/slots/x/stop", method="POST")
    )


@pytest.mark.asyncio
async def test_the_owner_starts_the_queued_turn(service):
    (work_id,) = await _queue(service)
    _pend(work_id)
    status, body = await _call()
    assert status == 200
    assert body["started"] is True and body["forced"] is True
    assert body["over"] == ["principal"]
    assert body["start_now"] == {"in_use": 1, "max": START_NOW_EXTRA_MAX}
    assert body["work"]["work_id"] == work_id


@pytest.mark.asyncio
async def test_a_repeat_answers_started_without_forcing(service):
    (work_id,) = await _queue(service)
    _pend(work_id)
    assert (await _call())[1]["forced"] is True
    status, body = await _call()
    assert status == 200
    assert body["started"] is True and body["forced"] is False
    assert "over" not in body
    assert service.scheduler.forced_in_use() == 1


@pytest.mark.asyncio
async def test_no_waiting_turn_is_409_not_queued(service):
    status, body = await _call()
    assert (status, body["code"]) == (409, "not_queued")


@pytest.mark.asyncio
async def test_a_message_waiting_behind_a_running_turn_is_409(service):
    parked = await service.admit(
        budget_key=ALICE,
        session_key="dashboard:busy",
        operation=OperationKind.CHAT_TURN,
        idempotency_key="start-now-parked-1",
        park=True,
    )
    _pend(parked.work.work_id)
    status, body = await _call()
    assert (status, body["code"]) == (409, "not_queued")


@pytest.mark.asyncio
async def test_a_third_start_is_429_with_the_usage(service):
    cap = START_NOW_EXTRA_MAX
    *allowed, extra = await _queue(service, cap + 1)
    for work_id in allowed:
        _pend(work_id)
        assert (await _call())[0] == 200
    _pend(extra)
    status, body = await _call()
    assert (status, body["code"]) == (429, "start_now_limit")
    assert body["start_now"] == {"in_use": cap, "max": cap}


@pytest.mark.asyncio
async def test_low_memory_is_503(service, monkeypatch):
    async def low():
        return 4.0, 1.0, ""

    monkeypatch.setattr(sn, "read_host_memory", low)
    (work_id,) = await _queue(service)
    _pend(work_id)
    status, body = await _call()
    assert (status, body["code"]) == (503, "memory_floor")
    assert service.scheduler.is_queued(work_id)


@pytest.mark.asyncio
async def test_an_unknown_slot_is_the_uniform_404(service):
    status, body = await _call(slot="no-such-tab")
    assert (status, body["code"]) == (404, "slot_not_found")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "who", [*TEAMMATES, "internal", "internal_with_owner_claims", "other", "unknown"]
)
async def test_every_caller_but_the_machine_owner_is_403_owner_only(service, who):
    (work_id,) = await _queue(service)
    _pend(work_id)
    status, body = await _call(who)
    assert (status, body["code"]) == (403, "owner_only")
    assert service.scheduler.is_queued(work_id)


@pytest.mark.asyncio
async def test_an_app_token_is_403_app_token_not_allowed(service):
    (work_id,) = await _queue(service)
    _pend(work_id)
    status, body = await _call("app")
    assert (status, body["code"]) == (403, "app_token_not_allowed")
    assert service.scheduler.is_queued(work_id)


@pytest.mark.asyncio
async def test_the_capacity_answer_carries_start_now_usage(service):
    (work_id,) = await _queue(service)
    resp = await routes_admission.api_capacity(
        make_mocked_request("GET", "/api/shared-crew/capacity")
    )
    assert json.loads(resp.text)["start_now"] == {"in_use": 0, "max": START_NOW_EXTRA_MAX}
    _pend(work_id)
    await _call()
    resp = await routes_admission.api_capacity(
        make_mocked_request("GET", "/api/shared-crew/capacity")
    )
    body = json.loads(resp.text)
    assert body["start_now"] == {"in_use": 1, "max": START_NOW_EXTRA_MAX}


@pytest.mark.asyncio
@pytest.mark.parametrize("who", TEAMMATES)
async def test_a_teammate_is_refused_even_if_the_owner_only_table_drifts(service, monkeypatch, who):
    import re

    from kiro_crew.shared_crew import teammate_access

    monkeypatch.setattr(teammate_access, "START_NOW_PATHS", re.compile(r"\A(?!)"))
    (work_id,) = await _queue(service)
    _pend(work_id)
    status, body = await _call(who)
    assert (status, body["code"]) == (403, "owner_only")
    assert service.scheduler.is_queued(work_id)


@pytest.mark.asyncio
async def test_a_retry_after_the_turn_began_running_is_200_already_started(service):
    (work_id,) = await _queue(service)
    _pend(work_id)
    assert (await _call())[1]["forced"] is True
    admission_entry.mark_admission_pending(TAB, False)
    admission_entry._RUNNING_SLOTS[TAB] = work_id
    status, body = await _call()
    assert status == 200
    assert body["started"] is True and body["forced"] is False


@pytest.mark.asyncio
async def test_admitted_chat_turn_keeps_the_work_id_until_the_turn_settles():
    class _Admission:
        work = SimpleNamespace(work_id="w_running")

        async def run(self, turn, *, revalidate):
            assert admission_entry.current_work_id(TAB) == "w_running"
            assert await revalidate() is None
            return await turn

    async def turn():
        return admission_entry.pending_work_id(TAB), admission_entry.current_work_id(TAB)

    seen = await admission_entry.admitted_chat_turn(
        TAB, _Admission(), turn(), still_live=lambda: True, on_ended=lambda: None
    )
    assert seen == ("", "w_running")
    assert admission_entry.current_work_id(TAB) == ""


def _counted(monkeypatch) -> list[dict]:
    seen: list[dict] = []

    def record(**kw):
        seen.append(kw)

    monkeypatch.setattr(sn, "record_attempt", record)
    return seen


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("who", "caller"),
    [("app", sn.CALLER_APP), ("internal", sn.CALLER_INTERNAL), ("other", sn.CALLER_DASHBOARD)],
)
async def test_a_handler_refusal_is_recorded_once_with_the_caller_type(
    service, monkeypatch, who, caller
):
    seen = _counted(monkeypatch)
    await _call(who)
    assert [kw["caller"] for kw in seen] == [caller]


@pytest.mark.asyncio
async def test_an_unknown_slot_is_recorded_once(service, monkeypatch):
    seen = _counted(monkeypatch)
    status, _body = await _call(slot="no-such-tab")
    assert status == 404
    assert len(seen) == 1
    assert seen[0]["outcome"].reason is sn.ReasonCode.NOT_QUEUED
    assert seen[0]["caller"] == sn.CALLER_DASHBOARD


def _routed(canonical: str, **claims: Any) -> Any:
    request = make_mocked_request("POST", PATH, match_info={"slot": TAB})
    request.match_info.route.resource.canonical = canonical
    for key, value in claims.items():
        request[key] = value
    return request


@pytest.mark.parametrize(
    ("claims", "caller", "refusal"),
    [
        ({"app": "board-app"}, sn.CALLER_APP, sn.REASON_APP_TOKEN),
        ({"internal_auth": True}, sn.CALLER_INTERNAL, sn.REASON_OWNER_ONLY),
        ({}, sn.CALLER_DASHBOARD, sn.REASON_OWNER_ONLY),
    ],
)
def test_a_checkpoint_refusal_is_recorded_once(monkeypatch, claims, caller, refusal):
    seen = _counted(monkeypatch)
    routes_admission.record_checkpoint_refusal(_routed(routes_admission.START_NOW_PATH, **claims))
    assert len(seen) == 1
    assert (seen[0]["caller"], seen[0]["refusal"]) == (caller, refusal)


def test_a_checkpoint_refusal_on_another_route_is_not_recorded(monkeypatch):
    seen = _counted(monkeypatch)
    routes_admission.record_checkpoint_refusal(_routed("/api/chat/slots/{slot}/stop"))
    assert seen == []


@pytest.mark.asyncio
async def test_the_slot_ownership_checkpoint_records_its_refusal(monkeypatch):
    from kiro_crew.dashboard import slot_ownership

    refused = web.json_response({"code": "owner_only"}, status=403)

    async def deny(_request):
        return refused

    async def handler(_request):
        raise AssertionError("the handler must not run")

    monkeypatch.setattr(slot_ownership, "slot_route_denial", deny)
    seen: list[Any] = []
    monkeypatch.setattr(routes_admission, "record_checkpoint_refusal", seen.append)
    request = _routed(routes_admission.START_NOW_PATH)
    assert await slot_ownership.slot_ownership_middleware(request, handler) is refused
    assert seen == [request]
