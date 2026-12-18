"""The pool's resident cap never sits below the number of stubbed servers.

On a real host 71 stubbed servers met the default ``max_backends`` of 64, and the
servers past it were refused for capacity in every chat. The cap is counted
without each key's build, so a server's older builds never take its new build's
slot.
"""

from __future__ import annotations

import asyncio
import os
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from test_mcp_gateway_exclusive_backend import _make_mock_backend
from test_subagent_memory_bounds_concurrency import host_gb  # noqa: F401 -- fixture by import

from kiro_crew.config.loader import KiroCrewConfig
from kiro_crew.mcp_gateway.admission import derive_resident_ceiling
from kiro_crew.mcp_gateway.backend import Backend
from kiro_crew.mcp_gateway.daemon import connection, identity
from kiro_crew.mcp_gateway.host_budget import HostBudget, HostBudgetExhausted, HostBudgetLimits
from kiro_crew.mcp_gateway.pool import BackendPool, PoolAtCapacity, PoolKey
from kiro_crew.testing.ids import UNALLOCATABLE_PID

pytestmark = pytest.mark.xdist_group("mcp_gateway")


def test_the_resident_ceiling_is_the_larger_of_the_cap_and_the_stub_count() -> None:
    assert derive_resident_ceiling(64, 71) == 71
    assert derive_resident_ceiling(64, 3) == 64
    assert derive_resident_ceiling(0, 0) == 1


def test_the_max_backends_help_says_the_stub_count_raises_it() -> None:
    from dataclasses import fields

    from kiro_crew.config.integration_sections import McpGatewayConfig

    (field,) = [f for f in fields(McpGatewayConfig) if f.name == "max_backends"]
    assert "raises it to the number of stub_servers" in field.metadata["help"]
    # The sentence holds only while the derivation is a floor at the stub count.
    assert derive_resident_ceiling(8, 40) == 40


@pytest.mark.asyncio
async def test_the_daemon_gets_a_slot_for_every_stubbed_server(
    tmp_path, host_gb, caplog  # noqa: F811 -- the fixture imported above
) -> None:
    from kiro_crew.slack import gateway as gw

    host_gb(40.0)
    caplog.set_level("INFO")
    cfg = KiroCrewConfig()
    cfg.mcp_gateway.stub_servers = [f"s{i:02d}" for i in range(71)]
    assert cfg.mcp_gateway.max_backends < 71
    with patch.object(cfg, "load_credentials", return_value={"KIROCREW_OWNER_ID": "U_OWNER"}):
        orch = gw.GatewayOrchestrator(cfg, no_dashboard=True, no_crons=True, no_open=True)
    manager = MagicMock()
    manager.start = AsyncMock(return_value=False)
    with (
        patch("kiro_crew.slack.gateway.is_gateway_supported", return_value=True),
        patch(
            "kiro_crew.slack.gateway.rewrite_kwargs",
            side_effect=lambda _cfg, stubs: {
                "socket_path": tmp_path / "gw.sock",
                "stub_servers": stubs,
            },
        ),
        patch("kiro_crew.slack.gateway.rewrite_agents", return_value=(None, {})),
        patch("kiro_crew.slack.gateway.GatewayManager", return_value=manager) as mgr_cls,
    ):
        await orch._init_mcp_gateway()
    # The False start leaves a start retry and the background tasks behind.
    leftover = [orch._mcp_resolve_prefetch, orch._mcp_gateway_start_retry]
    leftover.extend(orch._background_tasks)
    for task in leftover:
        task.cancel()
    await asyncio.gather(*leftover, return_exceptions=True)
    assert mgr_cls.call_args.args[0].max_backends == 71
    assert f"max_backends {cfg.mcp_gateway.max_backends} raised to 71" in caplog.text


# --- a server's newest build takes the slot its older builds hold -------------


def _key(server: str, version: str = "v1") -> PoolKey:
    return PoolKey(
        server_name=server,
        command_args_hash="cmd",
        effective_env_hash="env",
        work_dir="/w",
        binary_version=version,
        os_uid=1000,
    )


def _register(
    pool: BackendPool,
    key: PoolKey,
    *,
    chose_build: bool = True,
    rehashed: bool = False,
    replaces: Optional[str] = None,
) -> None:
    """An admitted pooled Register under ``key``, as the connection handler tells
    the pool: by default a new chat choosing that build. Looked up rather than
    called directly so these tests still run, and fail on their assertions,
    against a pool without the record (prove.py)."""
    note = getattr(pool, "note_registration", None)
    if note is not None:
        note(key, chose_build=chose_build, rehashed=rehashed, replaces=replaces)


def _fresh(pool: BackendPool, key: PoolKey) -> None:
    """A new chat's Register choosing ``key``'s build."""
    _register(pool, key)


async def _attached(pool: BackendPool, key: PoolKey, *, fresh: bool = True) -> Backend:
    """Add and attach a backend under ``key``; ``fresh`` is a new chat choosing
    that build. A respawn is not."""
    if fresh:
        _fresh(pool, key)
    backend = _make_mock_backend(key)
    await pool.add(key, backend)
    await backend.attach_stub(f"stub-{key.server_name}-{key.binary_version}")
    return backend


async def _admitted(pool: BackendPool, key: PoolKey) -> bool:
    """Add and attach a backend under ``key``; False when the pool refuses it."""
    try:
        await _attached(pool, key)
    except PoolAtCapacity:
        return False
    return True


async def _slot_refused(pool: BackendPool, key: PoolKey) -> bool:
    try:
        await pool.reserve_resident_slot(key)
    except PoolAtCapacity:
        return True
    return False


@pytest.mark.asyncio
async def test_a_new_build_is_admitted_while_its_older_builds_hold_slots() -> None:
    """The 12-18 shape: a binary upgrade re-keys a server (``binary_version``)
    while long-lived stubs stay attached to the old backend. With every slot
    attached, the new build was refused and new chats lost the server's tools.
    """
    pool = BackendPool(max_backends=derive_resident_ceiling(1, 2))
    await _attached(pool, _key("a", "v1"))
    await _attached(pool, _key("b"))

    assert not await _slot_refused(pool, _key("a", "v2"))
    assert pool.stats()["capacity_rejects"] == 0


@pytest.mark.asyncio
async def test_older_builds_do_not_lock_out_another_server() -> None:
    pool = BackendPool(max_backends=derive_resident_ceiling(1, 3))
    await _attached(pool, _key("a", "v1"))
    await _attached(pool, _key("a", "v2"))
    await _attached(pool, _key("b"))

    assert not await _slot_refused(pool, _key("c"))
    assert pool.stats()["capacity_rejects"] == 0


@pytest.mark.asyncio
async def test_a_new_build_spawning_takes_no_second_slot() -> None:
    """A pending slot for a server's new build counts as that server, so it
    does not cost another server its first backend."""
    pool = BackendPool(max_backends=derive_resident_ceiling(1, 2))
    await _attached(pool, _key("a", "v1"))
    await pool.reserve_resident_slot(_key("a", "v2"))

    fresh = _make_mock_backend(_key("b"))
    try:
        got = await pool.get_or_create(_key("b"), lambda: _resolved(fresh))
    except PoolAtCapacity:
        got = None

    assert got is fresh


async def _resolved(backend):  # type: ignore[no-untyped-def]
    return backend


@pytest.mark.asyncio
async def test_a_new_server_past_the_cap_is_still_refused() -> None:
    """Older builds take no slot, but the slots still bound the servers: with
    ``max_backends`` servers attached, one more is refused."""
    pool = BackendPool(max_backends=2)
    await _attached(pool, _key("a", "v1"))
    await _attached(pool, _key("b"))
    assert await _admitted(pool, _key("a", "v2"))  # a new build, past the cap
    assert len(pool) == 3

    assert await _slot_refused(pool, _key("c"))
    assert pool.stats()["capacity_rejects"] == 1


@pytest.mark.asyncio
async def test_another_env_of_a_held_server_still_takes_its_own_slot() -> None:
    """Only the build is left out of the count: the same server declared with
    another env is another process and needs a slot of its own."""
    pool = BackendPool(max_backends=2)
    await _attached(pool, _key("a"))
    await _attached(pool, _key("b"))
    other_env = replace(_key("a"), effective_env_hash="env2")

    assert await _slot_refused(pool, other_env)


@pytest.mark.asyncio
async def test_evicting_an_idle_older_build_frees_no_slot_for_a_new_server() -> None:
    """An older build whose chats closed is reclaimed by the LRU as on main, so
    builds a keep-alive server leaves behind (the idle sweep skips them) do not
    pile up. Its server still holds its slot through the newer build, so a new
    server stays refused while a new build of a counted server is admitted."""
    pool = BackendPool(max_backends=2)
    v1 = await _attached(pool, _key("a", "v1"))
    await _attached(pool, _key("a", "v2"))
    assert await _admitted(pool, _key("b"))  # past the cap: older builds take no slot
    await v1.detach_stub("stub-a-v1")

    assert await _slot_refused(pool, _key("c"))
    assert await _slot_refused(pool, replace(_key("a", "v3"), effective_env_hash="env2"))

    assert await pool.get(_key("a", "v1")) is None
    assert pool.stats()["evictions_lru"] == 1
    assert not await _slot_refused(pool, _key("a", "v3"))
    assert not await _slot_refused(pool, _key("b", "v2"))
    await asyncio.gather(*pool._shutdown_tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_a_pool_past_its_cap_shrinks_back_once_its_builds_go_idle() -> None:
    pool = BackendPool(max_backends=2)
    v1 = await _attached(pool, _key("a", "v1"))
    v2 = await _attached(pool, _key("a", "v2"))
    assert await _admitted(pool, _key("b"))  # past the cap: older builds take no slot
    await v1.detach_stub("stub-a-v1")
    await v2.detach_stub("stub-a-v2")

    assert not await _slot_refused(pool, _key("c"))

    assert len(pool) == 1  # b; both idle builds of a were evicted
    assert pool.stats()["evictions_lru"] == 2
    await asyncio.gather(*pool._shutdown_tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_an_idle_older_build_goes_before_another_servers_warm_backend() -> None:
    """Reclaiming an older build must not cost another server its warm backend,
    and with it any sign-in that server holds only in memory."""
    pool = BackendPool(max_backends=2)
    v1 = await _attached(pool, _key("a", "v1"))
    b = await _attached(pool, _key("b"))
    assert await _admitted(pool, _key("a", "v2"))  # past the cap: a is counted
    await v1.detach_stub("stub-a-v1")
    await b.detach_stub("stub-b-v1")

    assert not await _slot_refused(pool, _key("a", "v3"))

    assert await pool.get(_key("a", "v1")) is None
    assert await pool.get(_key("b")) is b
    assert pool.stats()["evictions_lru"] == 1
    await asyncio.gather(*pool._shutdown_tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_a_refused_request_does_not_shut_down_a_newer_idle_build() -> None:
    """Two-slot cap, ``a`` v1 and ``b`` attached, ``a`` v2 idle: ``a`` v1 still
    holds ``a``'s slot, so evicting ``a`` v2 frees nothing. A ``b`` request
    with another env is refused and ``a`` v2 keeps running, with any sign-in it
    holds."""
    pool = BackendPool(max_backends=2)
    await _attached(pool, _key("a", "v1"))
    await _attached(pool, _key("b"))
    v2 = _key("a", "v2")
    _fresh(pool, v2)  # a chat chose v2, then closed
    await pool.add(v2, _make_mock_backend(v2))  # idle: refcount 0

    assert await _slot_refused(pool, replace(_key("b"), effective_env_hash="env2"))

    assert await pool.get(v2) is not None
    assert pool.stats()["evictions_lru"] == 0


async def _spawned(pool: BackendPool, budget: HostBudget, key: PoolKey) -> Backend:
    """Charge the host budget, then take the slot, in gatewayd's order; the
    charge is released when the backend is shut down, as its reaper does."""
    charge = budget.reserve(label=key.human_readable())
    backend = await _attached(pool, key)
    backend.shutdown = AsyncMock(side_effect=lambda *_a, **_k: charge.release())  # type: ignore[method-assign]
    return backend


def _fits(budget: HostBudget) -> bool:
    try:
        budget.reserve(label="next spawn")
    except HostBudgetExhausted:
        return False
    return True


@pytest.mark.asyncio
async def test_an_older_build_frees_its_process_when_its_last_chat_closes() -> None:
    """Pool cap 2, process cap 3: ``a`` v1 and ``b`` v1 attached, and ``a`` v2
    takes the last process. Once ``a`` v1's last chat closes, ``b`` v2 is
    charged and admitted at once, with no idle sweep, which spares a kept-alive
    server's backends."""
    budget = HostBudget(HostBudgetLimits(max_procs=3))
    pool = BackendPool(max_backends=2)
    v1 = await _spawned(pool, budget, _key("a", "v1"))
    await _spawned(pool, budget, _key("b", "v1"))
    await _spawned(pool, budget, _key("a", "v2"))  # past the pool cap: a is counted
    conn = identity._StubConn("stub-a-v1", [UNALLOCATABLE_PID], "test", None)

    await connection._teardown_connection(conn, None, v1, None, pool, "stub-a-v1")
    await asyncio.gather(*pool._shutdown_tasks, return_exceptions=True)

    assert await pool.get(_key("a", "v1")) is None
    assert _fits(budget)
    assert not await _slot_refused(pool, _key("b", "v2"))


@pytest.mark.asyncio
async def test_an_older_build_detached_another_way_is_gone_after_one_sweep() -> None:
    """A detach that does not come through the connection teardown (a
    replacement, an app call) leaves the older build to the idle sweep, which
    takes it on its next pass even for a kept-alive server."""
    pool = BackendPool(max_backends=3)
    v1 = await _attached(pool, _key("a", "v1"))
    v2 = await _attached(pool, _key("a", "v2"))
    b = await _attached(pool, _key("b"))
    await v1.detach_stub("stub-a-v1")
    await b.detach_stub("stub-b-v1")
    assert not await pool.release_if_superseded(v2)  # attached
    assert not await pool.release_if_superseded(b)  # idle, but b's newest build

    assert await pool.evict_idle(300, keep_alive_servers=frozenset({"a", "b"})) == 1

    assert await pool.get(_key("a", "v1")) is None
    assert await pool.get(_key("a", "v2")) is v2
    assert await pool.get(_key("b")) is b


async def _never_spawned() -> Backend:
    raise AssertionError("the pool spawned where it should reuse")


@pytest.mark.asyncio
async def test_a_rollback_keeps_the_build_new_chats_chose() -> None:
    """``a`` v1 and v2 each serve a chat; the operator rolls back, so a new chat
    registers v1 and the pool reuses the resident v1 backend. v1 is then the
    build new chats use: when its chats close it stays, kept alive, and v2 is
    the older build that goes."""
    pool = BackendPool(max_backends=4)
    k1, k2 = _key("a", "v1"), _key("a", "v2")
    v1 = await _attached(pool, k1)
    v2 = await _attached(pool, k2)
    _fresh(pool, k1)
    assert await pool.get_or_create(k1, _never_spawned) is v1
    await v1.attach_stub("stub-a-v1-after-rollback")
    pool.unreserve(k1)

    await v2.detach_stub("stub-a-v2")
    assert await pool.release_if_superseded(v2)
    await v1.detach_stub("stub-a-v1")
    await v1.detach_stub("stub-a-v1-after-rollback")

    assert not await pool.release_if_superseded(v1)
    assert await pool.evict_idle(300, keep_alive_servers=frozenset({"a"})) == 0
    assert await pool.get(k1) is v1
    await asyncio.gather(*pool._shutdown_tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_a_respawned_older_build_does_not_supersede_the_newer_one() -> None:
    """``a`` v2 is the build new chats use while an old chat keeps v1. v1 dies
    and its stub's transparent respawn re-adds v1 to the pool. v2 is still the
    newer build: once its chat closes it is not released, swept or evicted to
    admit another server."""
    pool = BackendPool(max_backends=2)
    k1, k2 = _key("a", "v1"), _key("a", "v2")
    await _attached(pool, k1)
    v2 = await _attached(pool, k2)
    await pool.evict(k1)  # v1's process died
    await _attached(pool, k1, fresh=False)  # the old stub's respawn, not a new chat

    await v2.detach_stub("stub-a-v2")

    assert not await pool.release_if_superseded(v2)
    assert await pool.evict_idle(300, keep_alive_servers=frozenset({"a"})) == 0
    assert not await _slot_refused(pool, _key("c"))
    assert await pool.get(k2) is v2


@pytest.mark.asyncio
async def test_another_servers_register_keeps_a_record_whose_backend_is_still_to_come() -> None:
    """On a cold pool a new chat registers ``a`` v2, and ``b`` registers before
    ``a``'s backend has a slot. ``a`` then gets v2, and a resource holder replays
    a stored v1 Register. v2 is still the build new chats chose: v1 is released
    once the holder detaches."""
    pool = BackendPool(max_backends=4)
    k1, k2 = _key("a", "v1"), _key("a", "v2")
    _fresh(pool, k2)
    _fresh(pool, _key("b"))
    v2 = await _attached(pool, k2, fresh=False)
    _register(pool, k1, chose_build=False)  # the holder's replay
    v1 = await _attached(pool, k1, fresh=False)

    await v1.detach_stub("stub-a-v1")

    assert await pool.release_if_superseded(v1)
    assert await pool.get(k2) is v2
    await asyncio.gather(*pool._shutdown_tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_a_record_goes_only_once_nothing_under_its_key_is_live() -> None:
    """A record outlives its backend while a connection under its key is live,
    and is dropped once the last one ends and nothing else of the key remains,
    so the map stays bounded by the live keys."""
    pool = BackendPool(max_backends=4)
    ka = _key("a", "v2")
    _fresh(pool, ka)
    _fresh(pool, _key("b"))
    assert pool._current_builds == {ka.without_build(): "v2", _key("b").without_build(): "v1"}

    pool.end_registration(ka)
    pool.end_registration(ka)  # one end too many changes nothing
    _fresh(pool, _key("c"))

    assert ka.without_build() not in pool._current_builds
    assert pool._live_registrations == {
        _key("b").without_build(): 1,
        _key("c").without_build(): 1,
    }


@pytest.mark.asyncio
async def test_a_reconnect_onto_a_new_build_makes_it_the_current_one() -> None:
    """A kept-alive ``a`` upgrades from v1 to v2 while the daemon runs, and a
    chat's stub reconnects: its rehash names v2 and it marks the build it moved
    from. When that chat closes v2 stays, and v1 goes once its chat closes."""
    pool = BackendPool(max_backends=4)
    k1, k2 = _key("a", "v1"), _key("a", "v2")
    v1 = await _attached(pool, k1)
    _register(pool, k2, chose_build=False, rehashed=True, replaces="v1")
    v2 = await _attached(pool, k2, fresh=False)

    await v2.detach_stub("stub-a-v2")
    assert not await pool.release_if_superseded(v2)
    await v1.detach_stub("stub-a-v1")
    assert await pool.release_if_superseded(v1)
    assert await pool.evict_idle(300, keep_alive_servers=frozenset({"a"})) == 0
    assert await pool.get(k2) is v2
    await asyncio.gather(*pool._shutdown_tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_a_reconnect_never_overwrites_a_later_choice() -> None:
    """A stub's reconnect from v1 to v2 is recorded, then a new chat chooses v3.
    A retry of that v1-to-v2 payload, and a plain reconnect on v2, leave v3
    current."""
    pool = BackendPool(max_backends=4)
    k2, k3 = _key("a", "v2"), _key("a", "v3")
    _fresh(pool, _key("a", "v1"))
    _register(pool, k2, chose_build=False, rehashed=True, replaces="v1")
    assert pool._current_builds[k2.without_build()] == "v2"
    _fresh(pool, k3)

    _register(pool, k2, chose_build=False, rehashed=True, replaces="v1")
    _register(pool, k2, chose_build=False, rehashed=True)

    assert pool._current_builds[k2.without_build()] == "v3"


@pytest.mark.asyncio
async def test_a_build_its_stub_could_not_read_never_becomes_current() -> None:
    """Mid-install a stub hashes ``unknown``: neither a new chat nor a reconnect
    on that token replaces the record, so no real build is taken for older."""
    pool = BackendPool(max_backends=4)
    k1 = _key("a", "v1")
    v1 = await _attached(pool, k1)
    _fresh(pool, _key("a", "unknown"))
    _register(pool, _key("a", "unknown+fp"), chose_build=False, rehashed=True, replaces="v1")

    await v1.detach_stub("stub-a-v1")

    assert not await pool.release_if_superseded(v1)
    assert await pool.evict_idle(300, keep_alive_servers=frozenset({"a"})) == 0


@pytest.mark.asyncio
async def test_an_unreadable_script_keeps_the_last_readable_build_current(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``python server.py`` mid-update: the script is there but cannot be read.
    Its stub registers the unreadable token, not a digest that looks like a new
    build, so the record stays on the build that ran and that idle kept-alive
    backend is not swept."""
    from kiro_crew.mcp_gateway import is_readable_build, stub_register

    script = tmp_path / "server.py"
    script.write_text("print('v1')\n", encoding="utf-8")
    readable, _ = stub_register._pool_binary_identity(sys.executable, ["server.py"], str(tmp_path))
    real = stub_register._binary_version
    unreadable_path = os.path.abspath(str(script))
    monkeypatch.setattr(
        stub_register,
        "_binary_version",
        lambda path: "unknown" if path == unreadable_path else real(path),
    )
    unreadable, _ = stub_register._pool_binary_identity(
        sys.executable, ["server.py"], str(tmp_path)
    )
    assert is_readable_build(readable)
    assert not is_readable_build(unreadable)

    pool = BackendPool(max_backends=4)
    k1 = _key("a", readable)
    v1 = await _attached(pool, k1)
    await v1.detach_stub(f"stub-a-{readable}")
    _fresh(pool, _key("a", unreadable))

    assert await pool.evict_idle(300, keep_alive_servers=frozenset({"a"})) == 0
    assert await pool.get(k1) is v1


def _make_missing(work: Path) -> None:
    (work / "server.py").unlink()


def _make_dangling(work: Path) -> None:
    (work / "server.py").unlink()
    try:
        (work / "server.py").symlink_to(work / "gone.py")
    except OSError:
        pytest.skip("this host cannot create a symlink")


@pytest.mark.parametrize(
    "break_script", [_make_missing, _make_dangling], ids=["missing", "dangling-link"]
)
@pytest.mark.asyncio
async def test_a_script_gone_mid_update_keeps_the_last_readable_build_current(
    tmp_path: Path, break_script: Any
) -> None:
    """``python server.py`` mid-update: the script is gone, or is a link to
    nothing yet. Its stub registers an unreadable token, not the interpreter's
    token alone, so the record stays on the build that ran and that idle
    kept-alive backend is not swept, released or evicted for room."""
    from kiro_crew.mcp_gateway import is_readable_build, stub_register

    (tmp_path / "server.py").write_text("print('v1')\n", encoding="utf-8")
    readable, _ = stub_register._pool_binary_identity(sys.executable, ["server.py"], str(tmp_path))
    break_script(tmp_path)
    gone, _ = stub_register._pool_binary_identity(sys.executable, ["server.py"], str(tmp_path))
    assert is_readable_build(readable)
    assert not is_readable_build(gone)

    pool = BackendPool(max_backends=1)
    k1 = _key("a", readable)
    v1 = await _attached(pool, k1)
    await v1.detach_stub(f"stub-a-{readable}")
    _fresh(pool, _key("a", gone))

    assert not await pool.release_if_superseded(v1)
    assert await pool.evict_idle(300, keep_alive_servers=frozenset({"a"})) == 0
    assert not await _slot_refused(pool, _key("a", gone))
    assert await pool.get(k1) is v1


def test_a_command_with_no_script_or_a_remote_one_keeps_its_readable_token(
    tmp_path: Path,
) -> None:
    """Only an argument that would be a file under the server's directory can be
    a missing script: ``python -m pkg``, ``node -e`` and a URL or specifier
    script keep the command's own token, as before."""
    from kiro_crew.mcp_gateway import is_readable_build, stub_register

    plain = stub_register._binary_version(sys.executable)
    for args in (
        ["-m", "pkg"],
        ["-e", "console.log(1)"],
        ["run", "-A", "https://example.invalid/srv/mod.ts"],
        ["run", "jsr:@std/http/file-server.ts"],
    ):
        token, _ = stub_register._pool_binary_identity(sys.executable, args, str(tmp_path))
        assert token == plain and is_readable_build(token), args


@pytest.mark.asyncio
async def test_after_a_gatewayd_restart_a_reconnect_names_the_current_build() -> None:
    """A restarted gatewayd has no record. The first reconnect, plain, records
    the build its stub hashed again; a holder replaying v1 does not. v1 is then
    the older build and goes when the holder detaches."""
    pool = BackendPool(max_backends=4)
    k1, k2 = _key("a", "v1"), _key("a", "v2")
    _register(pool, k2, chose_build=False, rehashed=True)
    v2 = await _attached(pool, k2, fresh=False)
    _register(pool, k1, chose_build=False)  # the holder's replay
    v1 = await _attached(pool, k1, fresh=False)

    await v1.detach_stub("stub-a-v1")

    assert await pool.release_if_superseded(v1)
    assert await pool.get(k2) is v2
    await asyncio.gather(*pool._shutdown_tasks, return_exceptions=True)
