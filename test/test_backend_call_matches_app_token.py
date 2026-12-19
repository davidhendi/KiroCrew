"""A session-less call from an app's backend is answered as that app's own token is.

Token auth handles the call as the app's, and the handler must then see the marks an app
token's request carries. A handler reads ``internal_auth`` in two ways: to skip an app
check (the backend would read more than its app may) and to refuse an internal caller
(dropping the mark must not lift the refusal). Each test sends both credentials through
the real middleware to the real handler.
"""

from __future__ import annotations

import importlib
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from kiro_crew.dashboard import token_auth, token_auth_tokens, ws_event_scope
from kiro_crew.dashboard.handlers import source_providers
from kiro_crew.dashboard.slot_ownership import slot_ownership_middleware
from kiro_crew.dashboard.state import SlotOrigin

APP = "probe-app"
SECRET = "s3cret"
#: The requests token auth admitted, so an answer is never the middleware's own refusal.
REACHED = web.AppKey("reached", list)
MODES = pytest.mark.parametrize("mode", ["log", "enforce"])
#: One path carrying every route parameter a handler below reads.
PROBE = (
    "/api/probe/{slot}/{name}/{task_id}/{job_id}/{id}/{action}/{user_id}/{server}/{card_id}"
    "/{frame}/{file}/{point}/{point_id}"
)
PROBE_URL = "/api/probe/person/n/t/j/i/approve/u/s/c/1/f/p/q"


@pytest.fixture(autouse=True)
def _app_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(token_auth, "_caller_placement", lambda _r: APP)
    monkeypatch.setattr(token_auth, "app_token_path_allowed", lambda *_a: True)
    monkeypatch.setattr(token_auth_tokens, "_app_token_live", lambda *_a: True)
    monkeypatch.setattr(ws_event_scope, "_declared_cache", {})
    monkeypatch.setattr(
        ws_event_scope, "_read_declared_events_checked", lambda _app: (True, frozenset())
    )

    async def _noop() -> None:
        return None

    monkeypatch.setattr(source_providers, "ensure_gitlab_hosts_loaded", _noop)


def _slot(key: str, app: str, origin: str) -> SimpleNamespace:
    return SimpleNamespace(key=key, _app=app, _origin=origin)


def _state() -> MagicMock:
    state = MagicMock()
    state.owner_id = ""
    state._slots = {
        "own": _slot("own", APP, SlotOrigin.APP),
        "person": _slot("person", "", SlotOrigin.USER),
    }
    state.crons._jobs = []
    state.slot_list_held_keys = lambda: []
    state.slot_list_hold_channels = lambda: False
    state.serialize_slots = lambda **_k: [{"key": k, "title": k} for k in state._slots]
    state.subagents._agents = {}
    return state


def _app(
    route_handler: Any, method: str, route: str, state: Any, *middlewares: Any
) -> web.Application:
    reached: list[str] = []

    @web.middleware
    async def _admitted(request: web.Request, handler: Any) -> web.StreamResponse:
        reached.append(request.path)
        return await handler(request)

    auth = token_auth.token_auth_middleware(
        internal_paths=frozenset(),
        mixed_internal_paths=frozenset({"/api"}),
        internal_secret=SECRET,
    )
    app = web.Application(middlewares=[auth, _admitted, *middlewares])
    app["state"] = state
    app[REACHED] = reached
    app.router.add_route(method, route, route_handler)
    return app


async def _both(
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    app: web.Application,
    method: str,
    url: str,
    body: Any = None,
) -> tuple[tuple[int, Any], tuple[int, Any]]:
    """``(app token's answer, session-less backend's answer)``."""
    monkeypatch.setattr(token_auth, "sessionless_internal_call_mode", lambda: mode)
    answers = []
    async with TestClient(TestServer(app)) as client:
        token = token_auth.generate_token(APP, app=APP)
        cookie = f"mc_token_{client.port}={token}"
        for headers in ({"Cookie": cookie}, {"X-Internal-Secret": SECRET}):
            resp = await client.request(method, url, headers=headers, json=body)
            text = await resp.text()
            try:
                answers.append((resp.status, json.loads(text)))
            except ValueError:
                answers.append((resp.status, text))
    assert len(app[REACHED]) == 2, answers
    return answers[0], answers[1]


@pytest.mark.asyncio
@MODES
async def test_the_handler_sees_the_marks_an_app_token_carries(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    seen: list[dict[str, Any]] = []

    async def _handler(request: web.Request) -> web.Response:
        seen.append(dict(request.items()))
        return web.json_response({})

    await _both(
        monkeypatch,
        mode,
        _app(_handler, "GET", "/api/chat/slots", _state()),
        "GET",
        "/api/chat/slots",
    )
    by_token, by_backend = seen
    actor = token_auth.publish_actor.__globals__["ACTOR_REQUEST_KEY"]
    assert by_backend[actor].principal == by_token[actor].principal
    # The one difference: the backend presented no token, so none is published.
    assert by_token.pop("auth_token") and by_backend.pop("auth_token") == ""
    by_token.pop(actor), by_backend.pop(actor)
    assert by_backend == by_token
    assert (by_backend["app"], by_backend["user"]) == (APP, APP)
    assert by_backend["is_dashboard_user"] is False
    assert "internal_auth" not in by_backend


@pytest.mark.asyncio
@MODES
async def test_the_apps_own_paths_still_see_an_internal_call(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    seen: list[dict[str, Any]] = []

    async def _handler(request: web.Request) -> web.Response:
        seen.append(dict(request.items()))
        return web.json_response({})

    path = f"/api/apps/{APP}/state"
    await _both(monkeypatch, mode, _app(_handler, "GET", path, _state()), "GET", path)
    assert seen[1]["internal_auth"] is True
    assert (seen[1]["app"], seen[1]["is_dashboard_user"]) == (APP, False)


@pytest.mark.asyncio
@MODES
async def test_the_slot_list_shows_the_backend_only_its_apps_slots(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    from kiro_crew.dashboard.chat_handlers import api_chat_slots

    app = _app(api_chat_slots, "GET", "/api/chat/slots", _state())
    by_token, by_backend = await _both(monkeypatch, mode, app, "GET", "/api/chat/slots")
    assert by_backend == by_token
    assert by_backend[0] == 200
    assert [row["key"] for row in by_backend[1]] == ["own"]


@pytest.mark.asyncio
@MODES
async def test_another_sessions_slot_is_not_found_for_the_backend(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    from kiro_crew.dashboard.chat_handlers import api_chat_slot_detail

    app = _app(
        api_chat_slot_detail, "GET", "/api/chat/slots/{slot}", _state(), slot_ownership_middleware
    )
    by_token, by_backend = await _both(monkeypatch, mode, app, "GET", "/api/chat/slots/person")
    assert by_backend == by_token
    assert (by_backend[0], by_backend[1]["code"]) == (404, "slot_not_found")


@pytest.mark.asyncio
@MODES
async def test_the_spawn_list_shows_the_backend_only_its_apps_runs(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    from kiro_crew.dashboard.handlers.messaging import api_spawn_list

    state = _state()
    # One run no session started, recorded under no app: an internal caller with no
    # session was shown it, an app never is.
    state.subagents.all_agents = [
        SimpleNamespace(id="r1", app="", parent_session_key="", done=False)
    ]
    state.subagents.persisted_runs = AsyncMock(return_value=[])
    app = _app(api_spawn_list, "GET", "/api/spawn", state)
    by_token, by_backend = await _both(monkeypatch, mode, app, "GET", "/api/spawn")
    assert by_backend == by_token
    assert by_backend[0] == 200 and by_backend[1]["agents"] == []


#: Every handler that refuses an internal caller by its mark, and answers an app the same
#: way: ``module:handler``, its method and a body that reaches the refusal.
_REFUSED_BOTH: list[tuple[str, str, Any]] = [
    ("apps.browser_recipes_routes:handle_watch_off", "POST", {}),
    ("apps.browser_sites_routes:handle_change_site", "POST", {}),
    ("apps.app_frame:handle_app_frame_mint", "POST", {}),
    ("apps.owner_ceilings_routes:handle_read_ceilings", "GET", None),
    ("apps.owner_ceilings_routes:handle_write_ceiling", "POST", {}),
    ("dashboard.handlers.change_cards:api_cards_pending", "GET", None),
    ("dashboard.handlers.change_cards:api_cards_cancel", "POST", {}),
    ("dashboard.handlers.change_cards:api_members_import", "POST", {}),
    ("dashboard.handlers.crewmate_import_files:api_member_import_files", "POST", {}),
    ("dashboard.handlers.cron_secret_grants:api_cron_secret_grant", "POST", {}),
    ("dashboard.handlers.browser_ask:api_browser_ask_answer", "POST", {}),
    ("dashboard.handlers.browser_ask:api_browser_ask_poll", "POST", {}),
    ("dashboard.handlers.browser_recordings:api_browser_recordings_list", "GET", None),
    ("dashboard.handlers.browser_harness_status:api_browser_harness_status", "GET", None),
    ("dashboard.handlers.browser_harness_status:api_browser_harness_install", "POST", {}),
    ("dashboard.handlers.computer_use_desktop_agent:api_desktop_agent_read", "GET", None),
    ("dashboard.chat_api.slot_effort:api_chat_slot_approve_for_me", "POST", {}),
    ("dashboard.mode_scope:api_all_chats_mode", "POST", {}),
    ("dashboard.mode_scope:api_yolo_scope", "POST", {}),
    ("dashboard.handlers.redacted_reveal:api_owner_value_reveal", "POST", {}),
    ("dashboard.handlers.job_deny_rules:api_cron_deny_rules", "POST", {}),
    ("dashboard.messaging_api.feishu_settings:api_feishu_sdk_install", "POST", {}),
    ("dashboard.handlers.template_server_request:api_template_mcp_addition_add", "POST", {}),
    ("dashboard.slack_shared_access:api_shared_access_put", "PUT", {}),
    ("dashboard.handlers.discover:api_skills_discover_install", "POST", {}),
    ("dashboard.handlers.chat_elicitation:api_chat_slot_elicitation", "POST", {}),
    ("dashboard.handlers.memory_provider:api_memory_provider_conformance", "POST", {}),
    ("dashboard.handlers.member_dashboard:api_member_dashboard_preview_apply", "POST", {}),
    ("dashboard.handlers.pinned_memory_panel:api_chat_slot_pinned_memory", "GET", None),
]


@pytest.mark.asyncio
@MODES
@pytest.mark.parametrize("target,method,body", _REFUSED_BOTH, ids=[t[0] for t in _REFUSED_BOTH])
async def test_a_route_that_refuses_an_internal_caller_refuses_both(
    monkeypatch: pytest.MonkeyPatch, mode: str, target: str, method: str, body: Any
) -> None:
    module, name = target.split(":")
    handler = getattr(importlib.import_module(f"kiro_crew.{module}"), name)
    app = _app(handler, method, PROBE, _state())
    by_token, by_backend = await _both(monkeypatch, mode, app, method, PROBE_URL, body)
    assert by_token[0] in (401, 403, 404), by_token
    assert by_backend[0] in (401, 403, 404), by_backend
    if name != "api_member_dashboard_preview_apply":
        # That route names an internal caller ``human_only`` before it looks the page up.
        assert by_backend[0] == by_token[0], (by_token, by_backend)


# What an internal caller is refused and an app token is allowed. The call still came on
# the internal transport, so the backend keeps the refusal; the token keeps its reach.


@pytest.mark.asyncio
@MODES
@pytest.mark.parametrize("body", [{}, {"task_id": "by-name"}], ids=["all", "by-name"])
async def test_the_backend_still_cancels_no_run_but_an_exact_one(
    monkeypatch: pytest.MonkeyPatch, mode: str, body: dict[str, str]
) -> None:
    from kiro_crew.dashboard.handlers.taskrunner import api_taskrunner_cancel

    state = _state()
    state.task_runner._runs = {}
    app = _app(api_taskrunner_cancel, "POST", "/api/taskrunner/cancel", state)
    by_token, by_backend = await _both(
        monkeypatch, mode, app, "POST", "/api/taskrunner/cancel", body
    )
    assert by_token[0] == 200
    assert by_backend[1]["code"] == "task_scope_denied"
    state.task_runner.cancel.assert_called_once()


@pytest.mark.asyncio
@MODES
async def test_the_backend_still_cancels_no_shared_plan(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    from kiro_crew.dashboard.handlers.taskrunner import api_taskrunner_plan_cancel

    state = _state()
    app = _app(api_taskrunner_plan_cancel, "POST", "/api/taskrunner/plan/cancel", state)
    by_token, by_backend = await _both(
        monkeypatch, mode, app, "POST", "/api/taskrunner/plan/cancel", {}
    )
    assert by_token[0] == 200
    assert (by_backend[0], by_backend[1]["code"]) == (403, "task_scope_denied")
    state.task_runner.cancel_plan.assert_called_once()


@pytest.mark.asyncio
@MODES
async def test_the_backend_still_starts_no_run_that_approves_itself(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    from kiro_crew.dashboard.handlers.messaging import _granted_approval_mode

    async def _handler(request: web.Request) -> web.Response:
        state = request.app["state"]
        state.subagents._sessions.get_approval_policy = lambda _key: ""
        return web.json_response(_granted_approval_mode(request, state, "", "auto"))

    app = _app(_handler, "POST", "/api/spawn", _state())
    by_token, by_backend = await _both(monkeypatch, mode, app, "POST", "/api/spawn", {})
    assert (by_token, by_backend) == ((200, "auto"), (200, ""))


@pytest.mark.asyncio
@MODES
async def test_the_backend_still_answers_no_session_approval(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    from kiro_crew.dashboard import chat_handlers
    from kiro_crew.dashboard.handlers import slot_question

    async def _granted(*_a: Any, **_k: Any) -> bool:
        return True

    monkeypatch.setattr(chat_handlers, "session_grant", _granted)
    monkeypatch.setattr(slot_question, "session_grant", _granted)

    async def _approve(request: web.Request) -> web.Response:
        denied = await chat_handlers.deny_session_approval_caller(request, "chat_slot_approve")
        return denied or web.json_response({})

    async def _question(request: web.Request) -> web.Response:
        denied = await slot_question._read_caller_refusal(request, "chat_slot_question")
        return denied or web.json_response({})

    for handler in (_approve, _question):
        app = _app(handler, "GET", "/api/chat/slots/{slot}/x", _state())
        by_token, by_backend = await _both(monkeypatch, mode, app, "GET", "/api/chat/slots/own/x")
        assert (by_token[0], by_backend[0]) == (200, 403), handler.__name__
