"""A config file that is not UTF-8 is reported once, by line and with a fix.

Contract under test:
- the line and column are those of the first byte that does not decode, whatever the
  line ends, and no text of the file, codec or exception name is in the report;
- every reader's error carries that report, and repeated loads log it once;
- the gateway's terminal gets the start report alone, ``gateway.log`` the rest, and any
  other command's terminal the logged line.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from kiro_crew import history_index_worker
from kiro_crew.agent import _load_crew_config, _load_json
from kiro_crew.cli_logging import _setup_cli_logging, _stop_log_queue_listener
from kiro_crew.config import live, loosening_provenance, syntax_report
from kiro_crew.config.loader import (
    ConfigReadError,
    KiroCrewConfig,
    config_local_path,
    config_path,
    read_config_for_update,
)
from kiro_crew.notifications import config_syntax_note

NOT_UTF8 = b'{\n  "agent": {},\n  "secret": "caf\xe9"\n}\n'
AT = "is not UTF-8 text at line 3, column 17."
RAW = ("codec", "0xe9", "UnicodeDecodeError", "caf", "secret")


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, _floor_monkeypatch: pytest.MonkeyPatch) -> None:
    _floor_monkeypatch.setenv("KIROCREW_HOME", str(tmp_path))
    # The host's sandbox verdict decides whether an endorsed copy is served; pin it off.
    _floor_monkeypatch.setattr(loosening_provenance, "enforcement_active", lambda: False)


@pytest.mark.parametrize("bom", [b"", b"\xef\xbb\xbf"], ids=["plain", "bom"])
@pytest.mark.parametrize("line_end", [b"\n", b"\r\n", b"\r"], ids=["lf", "crlf", "cr"])
def test_the_report_names_the_line_and_the_fix_and_quotes_nothing(
    bom: bytes, line_end: bytes
) -> None:
    config_path().write_bytes(bom + NOT_UTF8.replace(b"\n", line_end))

    (err,) = syntax_report.find_config_syntax_errors()

    text = err.explain()
    assert f"{config_path()} {AT}" in text
    assert "running on default settings" in text
    assert "choose UTF-8 as the encoding" in text
    assert not [word for word in RAW if word in text]
    # The refused save's fields describe a JSON position, which this file has none of.
    assert syntax_report.config_unreadable_fields() == {"path": str(config_path())}


def test_the_note_title_says_which_files_are_not_utf8() -> None:
    config_path().write_bytes(NOT_UTF8)
    config_local_path().write_bytes(NOT_UTF8)
    base, local = syntax_report.find_config_syntax_errors()
    config_local_path().write_text("{", encoding="utf-8")
    _, broken = syntax_report.find_config_syntax_errors()

    title = config_syntax_note._title
    assert title([base]) == "config.json is not UTF-8 text and is ignored"
    assert title([base, local]) == (
        "config.json and config.local.json are not UTF-8 text and are ignored"
    )
    assert title([base, broken]) == (
        "config.json and config.local.json cannot be read and are ignored"
    )


def test_all_readers_together_log_each_file_once(caplog: pytest.LogCaptureFixture) -> None:
    config_path().write_bytes(NOT_UTF8)
    config_local_path().write_bytes(NOT_UTF8)

    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            KiroCrewConfig.load()
            assert _load_json(config_path()) == {}
            assert _load_crew_config(config_path()) == {}

    readers = ("kiro_crew.config.loader", "kiro_crew.agent")
    logged = [r.getMessage() for r in caplog.records if r.name in readers]
    (base,) = [text for text in logged if str(config_path()) in text]
    (local,) = [text for text in logged if str(config_local_path()) in text]
    assert f"{config_path()} {AT}" in base and "runs on default settings" in base
    assert f"{config_local_path()} {AT}" in local and "runs on config.json alone" in local
    assert not [word for word in RAW if word in base + local]


def test_a_refused_save_and_the_live_watcher_name_the_line() -> None:
    config_path().write_bytes(NOT_UTF8)

    with pytest.raises(ConfigReadError) as refused:
        read_config_for_update()
    (tear,) = live.ConfigWatch._document_tear()

    for text in (str(refused.value), tear):
        assert f"{config_path()} {AT} To fix it: " in text
        assert not [word for word in RAW if word in text]


def _log_a_failed_boot_step() -> None:
    try:
        read_config_for_update()
    except ConfigReadError:
        logging.getLogger("kiro_crew.boot").warning("boot step failed", exc_info=True)


@pytest.fixture
def terminal(_floor_monkeypatch: pytest.MonkeyPatch):
    """A foreground command's logging on stderr, with every handler put back after."""
    loggers = (logging.getLogger(), logging.getLogger("kiro_crew"))
    saved = [(lgr, lgr.level, list(lgr.handlers)) for lgr in loggers]
    factory = logging.getLogRecordFactory()
    _floor_monkeypatch.setattr("kiro_crew.cli._fd_targets_file", lambda fd, path: False)
    # pytest's own root handlers make the real basicConfig a no-op.
    _floor_monkeypatch.setattr(
        logging, "basicConfig", lambda **_kw: loggers[0].addHandler(logging.StreamHandler())
    )
    try:
        yield
    finally:
        _stop_log_queue_listener()
        for lgr, level, handlers in saved:
            for handler in lgr.handlers:
                if handler not in handlers:
                    handler.close()
            lgr.handlers = handlers
            lgr.setLevel(level)
        logging.setLogRecordFactory(factory)


@pytest.mark.parametrize(
    ("command", "verbose", "shown"),
    [("gateway", 0, False), ("gateway", 1, True), ("cron", 0, True)],
)
@pytest.mark.usefixtures("terminal")
def test_only_the_gateway_terminal_leaves_the_file_to_the_start_report(
    capsys: pytest.CaptureFixture[str], command: str, verbose: int, shown: bool
) -> None:
    config_path().write_bytes(NOT_UTF8)

    _setup_cli_logging(command, verbose)
    KiroCrewConfig.load()
    _log_a_failed_boot_step()
    logging.getLogger("kiro_crew.boot").warning("another failure")
    _stop_log_queue_listener()

    console = capsys.readouterr().err
    assert (AT in console) is shown
    assert ("boot step failed" in console) is shown
    assert "another failure" in console
    log = (config_path().parent / "gateway.log").read_text(encoding="utf-8")
    assert "boot step failed" in log
    if command == "gateway":
        assert log.count("Failed to load config: ") == 1


@pytest.mark.usefixtures("terminal")
def test_the_index_child_leaves_the_file_to_the_start_report(
    capsys: pytest.CaptureFixture[str],
) -> None:
    config_path().write_bytes(NOT_UTF8)

    logging.getLogger().handlers = []  # a spawned child inherits none
    history_index_worker._configure_child_logging(logging.WARNING)
    KiroCrewConfig.load()
    logging.getLogger("kiro_crew.boot").warning("another failure")

    console = capsys.readouterr().err
    assert AT not in console
    assert "another failure" in console
