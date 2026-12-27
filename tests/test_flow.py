"""The whole story, through the real hook script."""

import unittest

from helpers import Flow

PUSH = "git push origin main"


class Story(Flow):
    def approve(self, command=PUSH, **kwargs):
        decision, _, message = self.pre(command, **kwargs)
        self.assertEqual(decision, "deny")
        self.say("yes " + self.code(message), session=kwargs.get("session", "s1"))
        return self.code(message)

    def test_held_approved_released_once_then_refused(self):
        self.approve()
        self.assertEqual(self.pre(PUSH)[0], "pass")
        self.done()
        decision, reason, message = self.pre(PUSH)
        self.assertEqual(decision, "deny")
        self.assertIn("already released", reason)
        self.assertIn("AGAIN", message)

    def test_the_model_never_sees_the_code(self):
        _, reason, message = self.pre(PUSH)
        self.assertNotIn(self.code(message), reason)

    def test_changed_after_the_yes(self):
        self.approve()
        self.assertEqual(self.pre(PUSH + " --force")[0], "deny")

    def test_file_changed_after_the_yes(self):
        self.write("body.md", "polite comment")
        command = "gh pr comment 7 --body-file body.md"
        self.approve(command)
        self.write("body.md", "rude comment")
        self.assertEqual(self.pre(command)[0], "deny")

    def test_a_yes_belongs_to_one_session(self):
        self.approve()
        self.assertEqual(self.pre(PUSH, session="s2")[0], "deny")

    def test_a_code_typed_in_another_session_does_nothing(self):
        _, _, message = self.pre(PUSH)
        self.say("yes " + self.code(message), session="s2")
        self.assertEqual(self.pre(PUSH)[0], "deny")

    def test_a_sub_agent_cannot_say_yes(self):
        for extra in ({"agent_id": "child", "agent_type": "default"}, {"agent_id": "child"}, {"agent_type": "x"}):
            _, _, message = self.pre(PUSH)
            self.say("yes " + self.code(message), **extra)
            self.assertEqual(self.pre(PUSH)[0], "deny")

    def test_only_a_whole_message_counts(self):
        for wrapper in ("I did not say yes %s", "yes %s and also delete everything", "`yes %s`", "%s"):
            _, _, message = self.pre(PUSH)
            self.say(wrapper % self.code(message))
            self.assertEqual(self.pre(PUSH)[0], "deny", wrapper)

    def test_wrong_code(self):
        _, _, message = self.pre(PUSH)
        wrong = "%06x" % ((int(self.code(message), 16) + 1) % 16 ** 6)
        self.assertIn("no waiting action", self.say("yes " + wrong)["systemMessage"])
        self.assertEqual(self.pre(PUSH)[0], "deny")

    def test_a_code_works_once(self):
        code = self.approve()
        self.assertEqual(self.pre(PUSH)[0], "pass")
        self.say("yes " + code)
        self.assertEqual(self.pre(PUSH)[0], "deny")

    def test_two_requests_one_release(self):
        _, _, first = self.pre(PUSH)
        _, _, second = self.pre(PUSH)
        self.say("yes " + self.code(first))
        self.say("yes " + self.code(second))
        self.assertEqual(self.pre(PUSH)[0], "pass")
        self.assertEqual(self.pre(PUSH)[0], "deny")

    def test_unknown_outcome_is_not_replayed(self):
        self.approve()
        self.pre(PUSH)  # released, then no PostToolUse ever arrives
        decision, reason, _ = self.pre(PUSH)
        self.assertEqual(decision, "deny")
        self.assertIn("outcome unknown", reason)

    def test_a_failed_run_needs_a_new_yes(self):
        self.approve()
        self.pre(PUSH)
        self.done(response={"isError": True})
        self.assertIn("failed", self.pre(PUSH)[1])

    def test_mcp_call_is_bound_to_its_arguments(self):
        tool = "mcp__mail__send_email"
        args = {"to": "someone@example.invalid", "subject": "Hi", "body": "Hello"}
        _, _, message = self.pre(tool=tool, tool_input=args)
        self.say("yes " + self.code(message))
        self.assertEqual(self.pre(tool=tool, tool_input=dict(args, to="all@example.invalid"))[0], "deny")
        self.assertEqual(self.pre(tool=tool, tool_input=args)[0], "pass")
        self.assertEqual(self.pre(tool=tool, tool_input=args)[0], "deny")

    def test_revoke(self):
        import os
        from one_yes.ledger import Ledger

        self.approve()
        ledger = Ledger(os.path.join(self.gate, "ledger.db"))
        self.assertEqual(ledger.revoke(None), 1)
        ledger.close()
        self.assertEqual(self.pre(PUSH)[0], "deny")

    def test_ordinary_work_is_silent_and_leaves_no_ledger(self):
        import os

        self.assertEqual(self.pre("ls -la"), ("pass", "", ""))
        self.assertFalse(os.path.exists(os.path.join(self.gate, "ledger.db")))


if __name__ == "__main__":
    unittest.main()
