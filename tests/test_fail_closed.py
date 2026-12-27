"""In doubt, refuse. Codex blocks on exit code 2 with a reason on stderr."""

import os
import unittest

from helpers import Flow, run_hook

GOOD = {"tool_name": "Bash", "tool_input": {"command": "git push"}, "session_id": "s", "tool_use_id": "t"}


class FailClosed(Flow):
    def assert_blocked(self, result):
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn(b"one-yes blocked", result.stderr)

    def test_garbage_input(self):
        for raw in (b"", b"not json", b"[1,2]", b"\xff\xfe", b"null"):
            self.assert_blocked(run_hook("pre", self.gate, None, raw=raw))

    def test_missing_fields(self):
        event = dict(GOOD, cwd=self.cwd)
        for key in ("tool_name", "tool_input", "cwd", "session_id", "tool_use_id"):
            broken = dict(event)
            del broken[key]
            with self.subTest(key):
                self.assert_blocked(run_hook("pre", self.gate, broken))

    def test_huge_input(self):
        self.assert_blocked(run_hook("pre", self.gate, None, raw=b" " * (5 * 1024 * 1024)))

    def test_broken_ledger(self):
        with open(os.path.join(self.gate, "ledger.db"), "wb") as handle:
            handle.write(b"this is not a database" * 100)
        self.assert_blocked(run_hook("pre", self.gate, dict(GOOD, cwd=self.cwd)))

    def test_broken_user_rules(self):
        with open(os.path.join(self.gate, "rules.json"), "w") as handle:
            handle.write("{oops")
        self.assert_blocked(run_hook("pre", self.gate, dict(GOOD, cwd=self.cwd)))

    def test_unknown_hook_kind(self):
        self.assert_blocked(run_hook("nope", self.gate, GOOD))

    def test_a_broken_prompt_hook_approves_nothing(self):
        _, _, message = self.pre("git push")
        code = self.code(message)
        result = run_hook("prompt", self.gate, {"prompt": "yes " + code})  # no session id
        self.assertIn(b"NOT recorded", result.stdout)
        self.assertEqual(self.pre("git push")[0], "deny")


if __name__ == "__main__":
    unittest.main()
