import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "install_signal_hooks", PROJECT / "mac" / "install_signal_hooks.py"
)
hooks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hooks)


class HookInstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.device = self.root / "project with spaces" / "device.py"
        self.python = str(self.root / "Python with spaces" / "python3")

    def install(self, agent):
        with contextlib.redirect_stdout(io.StringIO()):
            hooks.install(agent, self.device, self.python)

    def test_codex_matches_both_question_tools(self):
        config_dir = self.root / "custom codex"
        with patch.dict(os.environ, {"CODEX_HOME": str(config_dir)}):
            self.install("codex")
        settings = json.loads((config_dir / "hooks.json").read_text())
        groups = settings["hooks"]["PreToolUse"]
        for tool in ("request_user_input", "request_user_input_async"):
            with self.subTest(tool=tool):
                self.assertEqual(sum(bool(re.search(g["matcher"], tool)) for g in groups), 1)
        self.assertFalse(re.search(groups[0]["matcher"], "request_user_input_other"))
        self.assertEqual(len(settings["hooks"]["PermissionRequest"]), 1)

    def test_codex_installation_preserves_settings_and_is_idempotent(self):
        config_dir = self.root / "codex"
        config_dir.mkdir()
        config = config_dir / "hooks.json"
        existing = {
            "description": "Keep this metadata",
            "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "existing"}]}]},
        }
        config.write_text(json.dumps(existing))
        with patch.dict(os.environ, {"CODEX_HOME": str(config_dir)}):
            self.install("codex")
            first_install = config.read_bytes()
            self.install("codex")
        self.assertEqual(config.read_bytes(), first_install)
        settings = json.loads(first_install)
        self.assertEqual(settings["description"], existing["description"])
        self.assertEqual(settings["hooks"]["Stop"], existing["hooks"]["Stop"])

    def test_claude_preserves_settings_and_quotes_paths(self):
        config = self.root / ".claude" / "settings.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"model": "existing-model"}))
        with patch.object(hooks.Path, "home", return_value=self.root):
            self.install("claude")
            first_install = config.read_bytes()
            self.install("claude")
        self.assertEqual(config.read_bytes(), first_install)
        settings = json.loads(first_install)
        self.assertEqual(settings["model"], "existing-model")
        self.assertEqual(set(settings["hooks"]), {"PreToolUse", "PermissionRequest", "Elicitation"})
        command = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        self.assertTrue(command.startswith(hooks.shlex.join([str(self.python), str(self.device), "signal"])))
        self.assertTrue(command.endswith(" >/dev/null 2>&1 || true"))

    def test_codex_uses_the_default_user_directory(self):
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(hooks.Path, "home", return_value=self.root):
            self.install("codex")
        self.assertTrue((self.root / ".codex" / "hooks.json").is_file())

    def test_codex_upgrades_old_matcher_without_duplicate_notifications(self):
        config_dir = self.root / "codex"
        config_dir.mkdir()
        config = config_dir / "hooks.json"
        command = hooks.shlex.join([self.python, str(self.device), "signal"]) + " >/dev/null 2>&1 || true"
        unrelated = {"type": "command", "command": "keep-this-hook"}
        config.write_text(json.dumps({"hooks": {"PreToolUse": [{
            "matcher": "^request_user_input$",
            "hooks": [unrelated, {"type": "command", "command": command, "timeout": 3}],
        }]}}))
        with patch.dict(os.environ, {"CODEX_HOME": str(config_dir)}):
            self.install("codex")
            first_install = config.read_bytes()
            self.install("codex")
        self.assertEqual(config.read_bytes(), first_install)
        groups = json.loads(first_install)["hooks"]["PreToolUse"]
        self.assertEqual(groups[0], {"matcher": "^request_user_input$", "hooks": [unrelated]})
        for tool in ("request_user_input", "request_user_input_async"):
            with self.subTest(tool=tool):
                matches = [h for g in groups if re.search(g["matcher"], tool)
                           for h in g["hooks"] if h.get("command") == command]
                self.assertEqual(len(matches), 1)

    def test_invalid_json_is_not_overwritten(self):
        config_dir = self.root / "codex"
        config_dir.mkdir()
        config = config_dir / "hooks.json"
        config.write_text("{broken")
        with patch.dict(os.environ, {"CODEX_HOME": str(config_dir)}), \
                self.assertRaises(json.JSONDecodeError):
            self.install("codex")
        self.assertEqual(config.read_text(), "{broken")


if __name__ == "__main__":
    unittest.main()
