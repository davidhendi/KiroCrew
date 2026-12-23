import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from runpy import run_path
from unittest.mock import patch

gateway = run_path(str(Path(__file__).resolve().parents[1] / "packaging/personal-macos/gateway.py"))
configure_runtime = gateway["configure_runtime"]
prepare_profile = gateway["prepare_profile"]


@unittest.skipUnless(sys.platform == "darwin", "personal macOS launcher")
class ProfileTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)

    def test_concurrent_harnesses_have_separate_configurations(self):
        homes = [prepare_profile(profile, "", self.root) for profile in ("claude", "codex")]
        self.assertNotEqual(*homes)
        for home in homes:
            config = json.loads((home / "config.local.json").read_text())
            self.assertEqual(config["agent"], {"acp_backend": home.name})
            self.assertEqual(home.stat().st_mode & 0o777, 0o700)
        self.assertEqual(os.environ["KIROCREW_BIND"], "127.0.0.1")

    def test_finder_launch_discovers_tools_on_the_destination_mac(self):
        home = self.root / "user"
        tools = home / ".local/bin"
        resources = self.root / "App Resources"
        tools.mkdir(parents=True)
        (resources / "bin").mkdir(parents=True)
        for binary in [tools / name for name in ("claude", "codex", "codex-acp")] + [
            resources / "bin/node"
        ]:
            binary.touch(mode=0o700)
        with patch.dict(os.environ, {"HOME": str(home), "PATH": os.defpath}, clear=True):
            prepare_profile("claude", "", home / "profiles")
            configure_runtime("claude", resources)
            for name in ("claude", "codex", "codex-acp"):
                self.assertEqual(shutil.which(name), str(tools / name))
            self.assertEqual(shutil.which("node"), str(resources / "bin/node"))
            self.assertEqual(os.environ["PYTHONDONTWRITEBYTECODE"], "1")

    def test_reopening_preserves_existing_settings(self):
        home = prepare_profile("kiro", "first-model", self.root)
        config = home / "config.local.json"
        contents = json.loads(config.read_text())
        self.assertEqual(
            contents["agent"], {"acp_backend": "kas", "kas_bundle": True, "model": "first-model"}
        )
        contents["agent"]["model"] = "user-choice"
        config.write_text(json.dumps(contents))
        prepare_profile("kiro", "second-model", self.root)
        self.assertEqual(json.loads(config.read_text()), contents)


if __name__ == "__main__":
    unittest.main()
