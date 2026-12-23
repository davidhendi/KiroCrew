"""Exercise the built launcher's bridge against two disposable local gateways."""

import argparse
import errno
import json
import os
import select
import shutil
import subprocess
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


def start(profile, contents, root, stack):
    resources = contents / "Resources"
    env = {**os.environ, "PATH": os.defpath}
    process = stack.enter_context(
        subprocess.Popen(
            [
                resources / "runtime/bin/python3.12",
                "-I",
                "-B",
                resources / "gateway.py",
                profile,
                "--profiles-root",
                root / "profiles",
            ],
            cwd=root,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=env,
            encoding="utf-8",
        )
    )
    stack.callback(process.stdin.close)
    return process


def request(process, profile, action):
    process.stdin.write(action + "\n")
    process.stdin.flush()
    if not select.select([process.stdout], [], [], 180)[0]:
        raise RuntimeError(f"{profile} timed out opening {action}")
    line = process.stdout.readline()
    if not line:
        raise RuntimeError(f"{profile} gateway bridge closed its pipe")
    result = json.loads(line)
    if "error" in result:
        raise RuntimeError(result["error"])
    url = urlsplit(result["url"])
    expected_path = "/sessions" if action == "sessions" else "/chat"
    if result["profile"] != profile or url.hostname != "localhost" or url.path != expected_path:
        raise RuntimeError(f"{profile} opened an unexpected dashboard")
    query = parse_qs(url.query)
    if len(query.get("token", [])) != 1:
        raise RuntimeError("Missing dashboard login")
    if action == "new" and (
        result["backend"] != profile or query.get("sid") != [result["session"]]
    ):
        raise RuntimeError("The new chat has the wrong backend or session ID")
    return url.port, result.get("session")


@contextmanager
def disposable_root():
    directory = tempfile.TemporaryDirectory()
    try:
        yield Path(directory.name).resolve()
    finally:
        try:
            directory.cleanup()
        except OSError as exc:
            if exc.errno != errno.ENOTEMPTY:
                raise
            # A final audit write can arrive while macOS removes the test profile.
            shutil.rmtree(directory.name)


def verify(app):
    with disposable_root() as root, ExitStack() as stack:
        bridges = {p: start(p, app / "Contents", root, stack) for p in ("claude", "codex")}
        first = {p: request(bridge, p, "sessions")[0] for p, bridge in bridges.items()}
        if first["claude"] == first["codex"]:
            raise RuntimeError("The two gateways share a port")
        for profile, bridge in bridges.items():
            port, _ = request(bridge, profile, "new")
            if port != first[profile]:
                raise RuntimeError(f"{profile} changed gateways during chat creation")
        bridges["codex"].stdin.close()
        bridges["codex"].wait(timeout=40)
        if request(bridges["claude"], "claude", "sessions")[0] != first["claude"]:
            raise RuntimeError("Closing Codex disrupted Claude Code")
    subprocess.run(["codesign", "--verify", "--strict", app], check=True)
    print(
        "Two distinct gateways opened chats and shut down independently. The app signature is valid."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    verify(parser.parse_args().app.resolve())
