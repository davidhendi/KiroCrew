"""The Windows harness mask's refusal of the folders Kiro loads hooks, agents and settings from.

Kiro runs the hooks, agent specs and MCP servers it loads from ``~/.kiro`` (or
``KIRO_HOME``) outside the mask, and the Linux and macOS sandbox seal those folders
read-only. These tests pin which folders the plan names, that a project or a folder
the harness writes that is, holds or sits in one is refused, and that the refusal
comes before any label is written. The keeper stand-in is
``test_sandbox_windows_mask``'s.
"""

from __future__ import annotations

import os
import shutil

import pytest
from test_sandbox_windows_mask import _keeper

from kiro_crew import sandbox_windows
from kiro_crew import sandbox_windows_launcher as launcher
from kiro_crew.testing.links import make_dir_link


def test_the_plan_names_the_kiro_cli_folders_the_other_platforms_seal(
    monkeypatch, tmp_path
) -> None:
    """The plan's ``kiro_cli`` folders come from the resolvers the Linux and macOS plan
    seals them with, and the settings folder sits beside the default hooks folder. The
    MCP registry is a file, kept apart: a link at ``settings/mcp.json`` that leads into
    the user folder must not make the user folder a refused folder."""
    home = tmp_path / "home"
    kiro = home / ".kiro"
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.setattr(sandbox_windows, "_ensure_run_dir", lambda: str(run_dir))
    monkeypatch.setattr(sandbox_windows, "config_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(
        sandbox_windows, "_resolved_kiro_agents_targets", lambda: [str(kiro / "agents")]
    )
    monkeypatch.setattr(
        sandbox_windows, "_resolved_kiro_hooks_targets", lambda: [str(kiro / "hooks")]
    )
    monkeypatch.setattr(sandbox_windows, "_default_kiro_hooks_dirs", lambda: [str(kiro / "hooks")])
    registry = [str(kiro / "settings" / "mcp.json"), str(home / "mcp.json")]
    monkeypatch.setattr(sandbox_windows, "_resolved_kiro_mcp_registry_targets", lambda: registry)
    _argv, plan_path = sandbox_windows.mask_argv(
        ["codex"], mode="auto", hidden=[str(tmp_path / ".aws")], state=()
    )
    plan = launcher.load_plan(plan_path)
    spelled = [str(kiro / name) for name in ("agents", "hooks", "settings")]
    assert plan["kiro_cli"] == list(dict.fromkeys([*spelled, *map(os.path.realpath, spelled)]))
    assert plan["kiro_cli_files"] == list(
        dict.fromkeys([*registry, *map(os.path.realpath, registry)])
    )
    rules = {"kiro_cli": plan["kiro_cli"], "kiro_cli_files": plan["kiro_cli_files"]}
    work = os.path.realpath(str(home / "work"))
    data = str(tmp_path / "data")
    assert launcher.project_refusal(work, plan["home"], data, **rules) == ""
    assert "Kiro loads" in launcher.project_refusal(
        os.path.realpath(str(kiro / "settings")), plan["home"], data, **rules
    )


def test_a_folder_that_holds_or_sits_in_a_kiro_cli_folder_is_refused(tmp_path) -> None:
    """Kiro runs the hooks, agent specs and MCP servers it loads from these folders
    outside the mask, and the Linux and macOS sandbox seal them read-only. A Low label
    on one would let the masked harness write them, so a folder the harness is given
    that is, holds or sits in one is refused; the older sentences keep their order."""
    home = str(tmp_path / "home")
    data = str(tmp_path / "elsewhere" / "crew")
    kiro = tmp_path / "home" / ".kiro"
    kiro_cli = [str(kiro / "hooks"), str(kiro / "agents"), str(kiro / "settings")]
    for folder in (*kiro_cli, kiro / "agents" / "nested", kiro):
        assert "Kiro loads hooks, agents or settings" in launcher.project_refusal(
            str(folder), home, data, kiro_cli=kiro_cli
        )
    assert "user folder" in launcher.project_refusal(home, home, data, kiro_cli=kiro_cli)
    assert launcher.project_refusal(str(kiro / "work"), home, data, kiro_cli=kiro_cli) == ""
    assert launcher.project_refusal(str(kiro / "agents-x"), home, data, kiro_cli=kiro_cli) == ""
    # A registry file a link leads elsewhere refuses the folder that holds it, not its
    # neighbours.
    linked = tmp_path / "dotfiles" / "mcp.json"
    files = [str(linked)]
    for folder in (linked.parent, tmp_path / "dotfiles-x", linked.parent / "sub"):
        expected = "Kiro loads" if folder == linked.parent else ""
        reason = launcher.project_refusal(str(folder), home, data, kiro_cli_files=files)
        assert (expected in reason) if expected else reason == ""


def test_a_folder_that_holds_a_kiro_folder_link_is_refused(monkeypatch, tmp_path) -> None:
    """``~/.kiro/hooks`` may be a link to a folder elsewhere. The folder that holds the
    link is refused too, so a Low label there cannot let the harness swap the link for a
    folder of its own."""
    home = tmp_path / "home"
    hooks = str(home / ".kiro" / "hooks")
    elsewhere = str(tmp_path / "dotfiles" / "hooks")
    monkeypatch.setattr(sandbox_windows, "_resolved_kiro_agents_targets", lambda: [])
    monkeypatch.setattr(sandbox_windows, "_resolved_kiro_hooks_targets", lambda: [hooks])
    monkeypatch.setattr(sandbox_windows, "_default_kiro_hooks_dirs", lambda: [])
    with monkeypatch.context() as patch:
        patch.setattr(os.path, "realpath", {hooks: elsewhere}.get)
        kiro_cli = sandbox_windows._kiro_cli_folders()
    assert kiro_cli == [hooks, elsewhere]
    data = str(tmp_path / "data")
    for folder in (home / ".kiro", tmp_path / "dotfiles"):
        assert "Kiro loads" in launcher.project_refusal(
            str(folder), str(home), data, kiro_cli=kiro_cli
        )


@pytest.mark.parametrize("relative", [False, True])
def test_a_folder_that_holds_kiro_home_as_a_link_is_refused(
    monkeypatch, tmp_path, relative
) -> None:
    """``KIRO_HOME`` may name a link to a Kiro home elsewhere, and the Kiro home it
    reads is the resolved one. The folder that holds the link is refused too, so a Low
    label there cannot let the harness swap the link for a Kiro home of its own; a
    folder beside it is not. A relative ``KIRO_HOME`` is read from the working folder."""
    home, work, kiro = tmp_path / "home", tmp_path / "work", tmp_path / "kiro"
    for folder in (home, work, kiro / "settings"):
        folder.mkdir(parents=True)
    make_dir_link(work / "kirolink", kiro)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    if relative:
        monkeypatch.chdir(work)
    monkeypatch.setenv("KIRO_HOME", "kirolink" if relative else str(work / "kirolink"))
    files = sandbox_windows._kiro_cli_files()
    assert str(work / "kirolink" / "settings" / "mcp.json") in files
    data = str(tmp_path / "data")
    assert "Kiro loads" in launcher.project_refusal(
        str(work), str(home), data, kiro_cli_files=files
    )
    assert (
        launcher.project_refusal(str(tmp_path / "other"), str(home), data, kiro_cli_files=files)
        == ""
    )


def test_a_masked_start_in_a_kiro_cli_folder_writes_no_label(monkeypatch, tmp_path) -> None:
    """The project, however it was set (the picker or ``set_project``), and every state
    folder go through the same check in ``Mask.apply`` before any label is written."""
    agents = tmp_path / "home" / ".kiro" / "agents"
    hooks = tmp_path / "home" / ".kiro" / "hooks"
    kiro_cli = [str(agents), str(hooks)]
    mask, written, _home = _keeper(
        monkeypatch, tmp_path, refuse=set(), project=str(agents), kiro_cli=kiro_cli
    )
    with pytest.raises(launcher.Refusal, match="Kiro loads .*start the session in another folder"):
        mask.apply(b"user")
    assert written == []
    shutil.rmtree(tmp_path / "home")
    recipes = [{"env": "CODEX_HOME", "home": [".codex"], "leaf": ""}]
    mask, written, _home = _keeper(
        monkeypatch, tmp_path, refuse=set(), state=recipes, kiro_cli=kiro_cli
    )
    mask = launcher.Mask(mask._plan, None, None, {"CODEX_HOME": str(hooks / "state")})
    with pytest.raises(launcher.Refusal, match="a folder the harness writes holds, or is inside"):
        mask.apply(b"user")
    assert written == [] and not (hooks / "state").exists()
