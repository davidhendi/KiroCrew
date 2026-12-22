"""A probe reads every page of a server's ``tools/list``, not only the first.

MCP lets a server split its list and name the next page in ``nextCursor``. The MCP Servers
page counts what the probe stored, so a probe that stops at the first page shows fewer
tools than a chat has.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from mcp_discovery_helpers import (  # noqa: F401 -- the autouse fixtures register by import
    _clear_cache,
    _passthrough_sandbox,
    _stub_remote_probe_ssrf_vet,
)

from kiro_crew import mcp_discovery
from kiro_crew.mcp_discovery import McpServerInfo, list_every_page, probe_server

_CONFLUENCE = [f"confluence_{n}" for n in range(35)]
_JIRA = [f"jira_{n}" for n in range(63)]


@pytest.fixture(autouse=True)
def _empty_probe_cache():
    _clear_cache()
    yield
    _clear_cache()


def _page(names: list[str], cursor: Any = None) -> dict[str, Any]:
    result: dict[str, Any] = {"tools": [{"name": n, "annotations": {}} for n in names]}
    if cursor is not None:
        result["nextCursor"] = cursor
    return {"jsonrpc": "2.0", "id": 2, "result": result}


_REFUSED = {"jsonrpc": "2.0", "id": 4, "error": {"code": -32602, "message": "bad cursor"}}
_MALFORMED = {"jsonrpc": "2.0", "id": 4, "result": {}}


async def _probe_stdio(replies: list[dict[str, Any]]) -> tuple[McpServerInfo, list[dict]]:
    init = {"jsonrpc": "2.0", "id": 1, "result": {"capabilities": {}}}
    proc = AsyncMock()
    proc.returncode = 0
    proc.stdin = MagicMock(drain=AsyncMock())
    proc.wait = AsyncMock(return_value=0)
    lines = [json.dumps(reply).encode() + b"\n" for reply in [init, *replies]]
    proc.stdout.readline = AsyncMock(side_effect=[*lines, b""])
    proc.stderr = MagicMock(read=AsyncMock(return_value=b""))
    with (
        patch("kiro_crew.mcp_discovery.asyncio.create_subprocess_exec", return_value=proc),
        patch("kiro_crew.mcp_discovery.shutil.which", return_value="/usr/bin/srv"),
    ):
        server = await probe_server(McpServerInfo(name="mcp-atlassian", command="srv"))
    return server, [json.loads(call.args[0]) for call in proc.stdin.write.call_args_list]


async def _probe_http(replies: list[dict[str, Any]]) -> tuple[McpServerInfo, list[dict]]:
    def response(body: dict[str, Any]) -> MagicMock:
        resp = MagicMock(status=200, headers={}, content_type="application/json")
        resp.json = AsyncMock(return_value=body)
        resp.__aenter__ = AsyncMock(return_value=resp)
        resp.__aexit__ = AsyncMock(return_value=False)
        return resp

    init = {"jsonrpc": "2.0", "id": 1, "result": {}}
    session = MagicMock()
    session.post = MagicMock(side_effect=[response(body) for body in [init, {}, *replies]])
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)
    with patch("kiro_crew.mcp_discovery.aiohttp.ClientSession", return_value=session):
        server = await probe_server(
            McpServerInfo(name="mcp-atlassian", url="https://example.com/mcp")
        )
    return server, [call.kwargs["json"] for call in session.post.call_args_list]


_both_probes = pytest.mark.parametrize("probe", [_probe_stdio, _probe_http], ids=["stdio", "http"])


@pytest.mark.asyncio
@_both_probes
async def test_a_probe_lists_the_tools_of_every_page(probe: Any) -> None:
    server, sent = await probe([_page(_CONFLUENCE, "p2"), _page(_JIRA)])

    assert (server.status, server.error) == ("ok", "")
    assert server.tools == _CONFLUENCE + _JIRA
    lists = [frame for frame in sent if frame["method"] == "tools/list"]
    assert [frame["params"] for frame in lists] == [{}, {"cursor": "p2"}]
    assert len({frame["id"] for frame in lists}) == 2


@pytest.mark.asyncio
@_both_probes
@pytest.mark.parametrize(
    ("second", "error"),
    [(_REFUSED, "tools/list: bad cursor"), (_MALFORMED, "tools/list: malformed response")],
    ids=["refused", "malformed"],
)
async def test_a_later_page_that_fails_fails_the_probe(
    probe: Any, second: dict[str, Any], error: str
) -> None:
    server, _sent = await probe([_page(_CONFLUENCE, "p2"), second])

    assert server.status == "error"
    assert server.error.startswith(error)


@pytest.mark.asyncio
@_both_probes
@pytest.mark.parametrize(
    ("cursors", "why"),
    [
        (["same", "same"], "repeated a page cursor"),
        (["a", "b", "c"], "more than 3 pages"),
        (["a", 35], "not text"),
        ([0], "not text"),
        ([{}], "not text"),
    ],
    ids=["repeated-cursor", "page-limit", "number", "zero", "object"],
)
async def test_a_list_cut_short_is_an_error_not_a_count(
    probe: Any, cursors: list[Any], why: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mcp_discovery, "_MAX_TOOL_PAGES", 3)
    server, sent = await probe([_page([f"t_{c}"], c) for c in cursors])

    assert (server.status, server.tools, server.probe_mode) == ("error", [], "refused")
    assert server.error.startswith("tools/list: incomplete list") and why in server.error
    assert [frame["method"] for frame in sent].count("tools/list") == len(cursors)


@pytest.mark.asyncio
@_both_probes
async def test_the_pages_share_one_size_limit(probe: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    whole = len(json.dumps(_page(_JIRA, "p2")["result"])) + len(json.dumps(_page(_JIRA)["result"]))
    for limit, status, count in [(whole, "ok", 126), (whole - 1, "error", 0)]:
        monkeypatch.setattr(mcp_discovery, "_MAX_TOOL_PAGES_CHARS", limit)
        server, _sent = await probe([_page(_JIRA, "p2"), _page(_JIRA)])
        assert (server.status, len(server.tools)) == (status, count)
    assert server.probe_mode == "refused" and f"more than {limit} characters" in server.error


@pytest.mark.asyncio
@pytest.mark.parametrize(("step", "in_time"), [(4, True), (6, False)])
async def test_the_pages_share_one_deadline(
    step: int, in_time: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each page takes *step* of the 10 seconds; two of 6 fit only if each had its own."""
    loop = asyncio.get_running_loop()
    start, passed, cancelled = loop.time(), 0, []
    monkeypatch.setattr(loop, "time", lambda: start + passed)  # real time never counts

    async def ask(request: dict[str, Any]) -> dict[str, Any]:
        nonlocal passed
        passed += step
        try:
            for _ in range(5):  # turns of the loop, in which an expired deadline fires
                await asyncio.sleep(0)
        except asyncio.CancelledError:
            cancelled.append(request["params"])
            raise
        return _page(_JIRA) if request["params"] else _page(_CONFLUENCE, "p2")

    if in_time:
        reply = await list_every_page(ask, 10)
        assert len(reply["result"]["tools"]) == 98
    else:
        with pytest.raises(asyncio.TimeoutError):
            await list_every_page(ask, 10)
    assert cancelled == ([] if in_time else [{"cursor": "p2"}])


@pytest.mark.asyncio
@_both_probes
async def test_an_empty_cursor_names_a_page_like_any_other(probe: Any) -> None:
    server, sent = await probe([_page(_CONFLUENCE, ""), _page(_JIRA)])

    assert (server.status, server.tools) == ("ok", _CONFLUENCE + _JIRA)
    assert sent[-1]["params"] == {"cursor": ""}
