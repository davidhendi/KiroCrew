"""Build the personal macOS app from an unpacked public Kiro Crew release."""

import argparse
import json
import os
import platform
import plistlib
import shutil
import subprocess
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
APP_NAME = "David's KiroCrew"  # brand-ok: exact display name of the personal application


def build(released_app: Path, destination: Path, model: str) -> None:
    if platform.system() != "Darwin":
        raise ValueError("This launcher requires macOS.")
    if destination.exists() or destination.is_symlink() or destination.suffix != ".app":
        raise ValueError("Choose a new .app path for --destination.")
    contents = released_app / "Contents"
    with (contents / "Info.plist").open("rb") as file:
        donor = plistlib.load(file)
    if donor["CFBundleIdentifier"] != "com.amazon.kiro.crew":
        raise ValueError("Use KiroCrew.app from the public macOS release.")
    subprocess.run(["codesign", "--verify", "--strict", released_app], check=True)
    dist = contents / "Resources" / "backend-dist"
    arch = {"arm64": "arm64", "x86_64": "x64"}[platform.machine()]
    runtime = dist / f"kirocrew-backend-{arch}"
    if not runtime.is_dir():
        runtime = dist / "kirocrew-backend"
    subprocess.run(
        ["lipo", runtime / "bin" / "python3.12", "-verify_arch", platform.machine()], check=True
    )
    kas = dist / "kas"
    version = (kas / "BUNDLED-VERSION").read_text().strip()
    if not version or version in {".", ".."} or Path(version).name != version:
        raise ValueError("Invalid Kiro Agent bundle version.")
    record = json.loads((kas / version / "install.json").read_text())
    node = (kas / version / record["node_bin"]).resolve(strict=True)
    relative_node = node.relative_to(kas.resolve())
    node_version = subprocess.check_output([node, "--version"], encoding="utf-8").strip()
    if int(node_version.removeprefix("v").split(".")[0]) < 22:
        raise ValueError("This Claude adapter requires a release with bundled Node 22 or newer.")

    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        app = Path(scratch) / destination.name
        resources = app / "Contents" / "Resources"
        macos = app / "Contents" / "MacOS"
        resources.mkdir(parents=True)
        macos.mkdir()
        for source, name in [(runtime, "runtime"), (kas, "kas")]:
            subprocess.run(["ditto", source, resources / name], check=True)
        # Gateway startup can import pip in a child interpreter that ignores the
        # environment. Seal its bytecode with the rest of the app before the first run.
        staged_runtime = resources / "runtime"
        subprocess.run(
            [
                staged_runtime / "bin/python3.12",
                "-I",
                "-B",
                "-m",
                "compileall",
                "-q",
                "-f",
                "--invalidation-mode",
                "checked-hash",
                "-s",
                staged_runtime,
                staged_runtime / "lib/python3.12/site-packages/pip",
            ],
            check=True,
        )
        for name in ["gateway.py", "harness-picker.js"]:
            shutil.copyfile(SOURCE / name, resources / name)
        shutil.copyfile(contents / "Resources" / "icon.icns", resources / "icon.icns")
        (resources / "bin").mkdir()
        (resources / "bin" / "node").symlink_to(Path("..") / "kas" / relative_node)

        adapter = resources / "claude-acp"
        adapter.mkdir()
        for name in ["package.json", "package-lock.json"]:
            shutil.copyfile(SOURCE / name, adapter / name)
        env = {**os.environ, "PATH": os.pathsep.join([str(node.parent), os.environ["PATH"]])}
        subprocess.run(
            ["npm", "ci", "--ignore-scripts", "--omit=dev", "--no-audit", "--no-fund"],
            cwd=adapter,
            env=env,
            check=True,
        )
        package = adapter / "node_modules" / "@agentclientprotocol" / "claude-agent-acp"
        subprocess.run(
            ["patch", "-p1", "-i", SOURCE / "claude-models.patch"], cwd=package, check=True
        )

        info = {
            "CFBundleDisplayName": APP_NAME,
            "CFBundleName": APP_NAME,
            "CFBundleIdentifier": "io.github.davidhendi.kirocrew",
            "CFBundleExecutable": "Launcher",
            "CFBundleIconFile": "icon.icns",
            "CFBundlePackageType": "APPL",
            "CFBundleVersion": donor["CFBundleVersion"],
            "CFBundleShortVersionString": donor["CFBundleShortVersionString"],
            "LSMinimumSystemVersion": "13.0",
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
            "CrewKiroModel": model,
        }
        with (app / "Contents" / "Info.plist").open("wb") as file:
            plistlib.dump(info, file)
        subprocess.run(
            [
                "xcrun",
                "swiftc",
                "-O",
                "-target",
                f"{platform.machine()}-apple-macosx13.0",
                "-module-cache-path",
                Path(scratch) / "swift-modules",
                SOURCE / "main.swift",
                "-o",
                macos / "Launcher",
            ],
            check=True,
        )
        subprocess.run(["codesign", "--sign", "-", "--timestamp=none", app], check=True)
        subprocess.run(["codesign", "--verify", "--strict", app], check=True)
        app.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--released-app", required=True, type=Path)
    parser.add_argument("--destination", required=True, type=Path)
    parser.add_argument(
        "--kiro-model", default="", help="Optional model ID from your Kiro Agent catalog"
    )
    args = parser.parse_args()
    build(args.released_app.absolute(), args.destination.absolute(), args.kiro_model)
