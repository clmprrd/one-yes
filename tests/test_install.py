"""Install then uninstall in a throwaway HOME: every file must come back byte for byte."""

import json
import os
import subprocess
import sys
import unittest

from helpers import ROOT, Temp


class Install(Temp):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.env = dict(os.environ, HOME=self.home, USERPROFILE=self.home)
        for name in ("CODEX_HOME", "ONE_YES_HOME"):
            self.env.pop(name, None)
        self.hooks = os.path.join(self.home, ".codex", "hooks.json")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "one_yes"] + list(args), cwd=ROOT, env=self.env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)

    def snapshot(self):
        tree = {}
        for folder, names, files in os.walk(self.home):
            for name in names:
                tree[os.path.relpath(os.path.join(folder, name), self.home)] = None
            for name in files:
                path = os.path.join(folder, name)
                with open(path, "rb") as handle:
                    tree[os.path.relpath(path, self.home)] = (handle.read(), os.stat(path).st_mode & 0o777)
        return tree

    def seed(self, text, mode=0o640):
        os.makedirs(os.path.dirname(self.hooks), exist_ok=True)
        with open(self.hooks, "wb") as handle:
            handle.write(text)
        os.chmod(self.hooks, mode)
        with open(os.path.join(self.home, ".codex", "config.toml"), "wb") as handle:
            handle.write(b'model = "x"\n')

    def codex_runs(self, kind):
        """What Codex does once the hooks are trusted."""
        gate = os.path.join(self.home, ".one-yes")
        script = os.path.join(gate, "lib", "one_yes", "hook.py")
        event = {"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": self.cwd, "prompt": "hi",
                 "session_id": "s", "tool_use_id": "t"}
        subprocess.run([sys.executable, "-I", script, kind, gate], input=json.dumps(event).encode(),
                       stdout=subprocess.PIPE, check=True)

    def round_trip(self):
        before = self.snapshot()
        self.assertEqual(self.cli("install", "--yes").returncode, 0)
        self.assertNotEqual(before, self.snapshot())
        self.assertEqual(self.cli("doctor").returncode, 1)  # nothing proves Codex ran a hook
        self.codex_runs("pre")
        self.codex_runs("prompt")
        self.assertEqual(self.cli("doctor").returncode, 0)
        self.assertEqual(self.cli("uninstall").returncode, 0)
        self.assertEqual(before, self.snapshot())

    def test_round_trip_on_an_empty_home(self):
        self.round_trip()

    def test_round_trip_keeps_odd_formatting(self):
        self.seed(b'{ "hooks":{"Stop":[{"hooks":[{"type":"command","command":"true"}]}],\r\n'
                  b'"PreToolUse":[{"matcher":"Bash","hooks":[{"type":"command","command":"x"}]}]}}')
        self.round_trip()

    def test_installing_twice_still_restores_the_original(self):
        self.seed(b'{"hooks": {}}')
        before = self.snapshot()
        self.cli("install", "--yes")
        self.cli("install", "--yes")
        with open(self.hooks) as handle:
            self.assertEqual(len(json.load(handle)["hooks"]["PreToolUse"]), 1)
        self.cli("uninstall")
        self.assertEqual(before, self.snapshot())

    def test_hooks_added_later_survive_uninstall(self):
        self.seed(b'{"hooks": {}}')
        self.cli("install", "--yes")
        with open(self.hooks) as handle:
            settings = json.load(handle)
        settings["hooks"]["Stop"] = [{"hooks": [{"type": "command", "command": "mine"}]}]
        with open(self.hooks, "w") as handle:
            json.dump(settings, handle)
        self.cli("uninstall")
        with open(self.hooks) as handle:
            self.assertEqual(json.load(handle), {"hooks": {"Stop": [{"hooks": [{"type": "command",
                                                                                   "command": "mine"}]}]}})

    def test_shows_the_change_and_writes_nothing_without_consent(self):
        result = self.cli("install")
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"PreToolUse", result.stdout)
        self.assertEqual(self.snapshot(), {})

    def test_unreadable_settings_are_left_alone(self):
        self.seed(b"{not json")
        before = self.snapshot()
        self.assertEqual(self.cli("install", "--yes").returncode, 1)
        self.assertEqual(before, self.snapshot())

    def installed_command(self):
        with open(self.hooks) as handle:
            return json.load(handle)["hooks"]["PreToolUse"][0]["hooks"][0]["command"]

    @unittest.skipIf(os.name == "nt", "POSIX shell command")
    def test_installed_command_holds_a_push_and_blocks_if_python_vanishes(self):
        self.assertEqual(self.cli("install", "--yes").returncode, 0)
        event = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git push"}, "cwd": self.cwd,
                            "session_id": "s", "tool_use_id": "t"}).encode()
        command = self.installed_command()
        held = subprocess.run(["/bin/sh", "-c", command], input=event, stdout=subprocess.PIPE, env=self.env)
        self.assertIn(b'"deny"', held.stdout)
        gone = command.replace(sys.executable, "/nonexistent/python")
        result = subprocess.run(["/bin/sh", "-c", gone], input=event, stderr=subprocess.PIPE, env=self.env)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"one-yes blocked", result.stderr)

    def test_log_and_revoke(self):
        self.assertIn(b"No action", self.cli("log").stdout)
        self.cli("install", "--yes")
        script = os.path.join(self.home, ".one-yes", "lib", "one_yes", "hook.py")
        event = json.dumps({"tool_name": "Bash", "tool_input": {"command": "npm publish"}, "cwd": self.cwd,
                            "session_id": "s", "tool_use_id": "t"}).encode()
        subprocess.run([sys.executable, "-I", script, "pre", os.path.join(self.home, ".one-yes")],
                       input=event, stdout=subprocess.PIPE, check=True)
        self.assertIn(b"npm publish", self.cli("log").stdout)
        self.assertIn(b"Revoked 1", self.cli("revoke", "--all").stdout)
        self.assertEqual(self.cli("uninstall").returncode, 0)
        self.assertEqual(self.snapshot(), {})


if __name__ == "__main__":
    unittest.main()
