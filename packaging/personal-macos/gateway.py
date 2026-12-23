"""Run one loopback Kiro Crew gateway for a personal desktop harness."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import queue
import stat
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

PROFILES = {
    "claude": ("claude", "Claude Code"),
    "codex": ("codex", "Codex"),
    "kiro": ("kas", "Kiro Agent"),
}


class LaunchProblem(RuntimeError):
    """A local, credential-free explanation that can be displayed in the app."""


def prepare_profile(profile: str, model: str, profiles_root: Path) -> Path:
    backend, _ = PROFILES[profile]
    home = profiles_root / profile
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Publish first-run defaults atomically. Subsequent starts keep the user's settings.
    config = {"agent": {"acp_backend": backend}}
    if model:
        config["agent"]["model"] = model
    if backend == "kas":
        config["agent"]["kas_bundle"] = True
    target = home / "config.local.json"
    if not target.exists():
        with tempfile.NamedTemporaryFile(mode="w", dir=home, encoding="utf-8") as tmp:
            json.dump(config, tmp)
            tmp.flush()
            with contextlib.suppress(FileExistsError):
                os.link(tmp.name, target)
    os.environ.update(KIROCREW_HOME=str(home), KIROCREW_BIND="127.0.0.1")
    return home


def configure_runtime(profile: str, resources: Path) -> None:
    from kiro_crew.env import augmented_path

    # Python subprocesses also need to keep caches out of the signed app.
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    bundled_bin = str(resources / "bin")
    os.environ.setdefault("KIROCREW_NODE_BIN_DIR", bundled_bin)
    os.environ["PATH"] = augmented_path(
        os.pathsep.join([bundled_bin, os.environ.get("PATH", os.defpath)])
    )
    os.environ["KIROCREW_BUNDLED_KAS_DIR"] = str(resources / "kas")
    if profile == "claude":
        adapter = resources / "claude-acp/node_modules/@agentclientprotocol/claude-agent-acp"
        os.environ["CLAUDE_AGENT_ACP_BIN"] = str(adapter / "dist/index.js")


def receive_ready(gateway: subprocess.Popen, home: Path) -> dict:
    ready: queue.Queue = queue.Queue()

    def drain() -> None:
        assert gateway.stdout is not None
        try:
            for line in gateway.stdout:
                if line.startswith(b"KIROCREW_READY:"):
                    ready.put(json.loads(line.partition(b":")[2]))
        finally:
            ready.put(None)

    threading.Thread(target=drain, daemon=True).start()
    try:
        data = ready.get(timeout=150)
    except queue.Empty as exc:
        raise LaunchProblem(
            "The private gateway did not finish starting within 150 seconds."
        ) from exc
    if not data:
        raise LaunchProblem("The gateway closed its startup stream before reporting a port.")
    if (
        data.get("pid") != gateway.pid
        or Path(data.get("home", "")) != home
        or not isinstance(data.get("token"), str)
        or not data["token"]
        or not isinstance(data.get("port"), int)
        or not 0 < data["port"] < 65536
    ):
        raise LaunchProblem("The gateway reported an unexpected process, profile, or port.")
    return data


def open_chat(profile: str, port: int, model: str) -> tuple[str, str]:
    from kiro_crew.cli_chat_headless import GatewayClient
    from kiro_crew.config import KiroCrewConfig

    backend, title = PROFILES[profile]
    if KiroCrewConfig.load().agent.acp_backend != backend:
        raise LaunchProblem(
            f"Restore this private profile's Agent Harness to {backend} to start {title}."
        )
    client = GatewayClient(port)
    client.sign_in()
    catalog = client.call("GET", "/api/acp-backends")["backends"]
    choice = next((row for row in catalog if row["id"] == backend), None)
    if not choice or not choice["selectable"] or choice["installed"] != "installed":
        raise LaunchProblem(
            f"{title}'s harness is unavailable in this profile. Check its installation and policy."
        )
    if choice.get("restart_required") or choice.get("sandbox_refusal"):
        raise LaunchProblem(
            f"Crew cannot currently start the {title} harness. Check Settings → Agent Harness."
        )
    body = {"title": title}
    if model:
        # KAS advertises its account catalog during session initialization. An empty
        # profile must be able to open its first window and complete normal sign-in.
        body["model"] = model
    slot = client.call("POST", "/api/chat/slots", body)
    key = slot["key"]
    capability = client.call("GET", f"/api/chat/slots/{key}/selection-capabilities")
    if capability.get("backend") != backend or (model and slot.get("model") != model):
        raise LaunchProblem(f"Crew created {key} with a different selection. No message was sent.")
    return key, backend


def send(payload: dict) -> None:
    print(json.dumps(payload), flush=True)


def new_login_link(port: int) -> str:
    """Ask Kiro Crew for a fresh single-use link over its verified local transport."""
    command = [sys.executable, "-I", "-B", "-m", "kiro_crew", "token", "--port", str(port)]
    result = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        encoding="utf-8",
        timeout=60,
    )
    if result.returncode == 0:
        for line in result.stdout.splitlines():
            if not line.startswith("http://localhost:"):
                continue
            url = urlsplit(line)
            tokens = parse_qs(url.query).get("token", [])
            if url.hostname == "localhost" and url.port == port and len(tokens) == 1:
                return tokens[0]
    raise LaunchProblem("Crew could not issue a new dashboard link. Check your local sign-in.")


def run(profile: str, model: str, profiles_root: Path) -> None:
    # The ready record and dashboard login are passed only over the app's private pipe.
    if not stat.S_ISFIFO(os.fstat(sys.stdout.fileno()).st_mode):
        raise LaunchProblem("Open the personal app from Applications.")
    home = prepare_profile(profile, model, profiles_root)
    configure_runtime(profile, Path(__file__).resolve().parent)
    from kiro_crew.cli_chat_headless import NoGateway

    command = [
        sys.executable,
        "-I",
        "-B",
        "-m",
        "kiro_crew",
        "gateway",
        "--port",
        "auto",
        "--no-tunnel",
        "--no-open",
        "--no-crons",
        "--json-ready",
    ]
    with subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as gateway:
        try:
            ready = receive_ready(gateway, home)
            port = ready["port"]
            os.environ["KIROCREW_PORT"] = str(port)
            first_link = ready.pop("token")
            for line in sys.stdin:
                action = line.strip()
                if action not in {"new", "sessions"}:
                    continue
                try:
                    token = first_link or new_login_link(port)
                    first_link = None
                    if action == "sessions":
                        query = urlencode({"token": token})
                        send(
                            {"url": f"http://localhost:{port}/sessions?{query}", "profile": profile}
                        )
                        continue
                    key, backend = open_chat(profile, port, model)
                    query = urlencode({"sid": key, "token": token})
                    send(
                        {
                            "url": f"http://localhost:{port}/chat?{query}",
                            "profile": profile,
                            "backend": backend,
                            "session": key,
                        }
                    )
                except LaunchProblem as exc:
                    send({"error": str(exc)})
                except (
                    NoGateway,
                    OSError,
                    RuntimeError,
                    ValueError,
                    KeyError,
                    subprocess.TimeoutExpired,
                ):
                    send(
                        {
                            "error": "Crew could not open the session. Check sign-in and harness availability."
                        }
                    )
        finally:
            if gateway.poll() is None:
                gateway.terminate()
                gateway.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", choices=PROFILES)
    parser.add_argument("--model", default="", help="Optional Kiro Agent model ID")
    parser.add_argument(
        "--profiles-root",
        type=Path,
        default=(
            Path.home()
            / "Library"
            / "Application Support"
            / "io.github.davidhendi.kirocrew"
            / "profiles"
        ),
    )
    args = parser.parse_args()
    if args.model and args.profile != "kiro":
        parser.error("--model applies only to the Kiro Agent profile")
    try:
        run(args.profile, args.model, args.profiles_root.resolve())
    except (OSError, RuntimeError, ValueError) as error:
        if stat.S_ISFIFO(os.fstat(sys.stdout.fileno()).st_mode):
            message = (
                str(error)
                if isinstance(error, LaunchProblem)
                else "The private gateway failed to start."
            )
            send({"error": message})
        sys.exit(1)
