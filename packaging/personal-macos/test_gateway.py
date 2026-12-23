import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gateway import prepare_profile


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
