"""Twelve processes fight over one yes. Exactly one may win."""

import os
import subprocess
import sys
import json
import unittest

from helpers import HOOK, ROOT, Flow

from one_yes.ledger import Ledger


class Race(Flow):
    def test_twelve_processes_one_winner(self):
        _, _, message = self.pre("git push")
        self.say("yes " + self.code(message))
        running = []
        for number in range(12):
            event = {"tool_name": "Bash", "tool_input": {"command": "git push"}, "cwd": self.cwd,
                     "session_id": "s1", "tool_use_id": "racer-%d" % number}
            process = subprocess.Popen([sys.executable, "-I", HOOK, "pre", self.gate],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            running.append((process, json.dumps(event).encode()))
        for process, data in running:  # feed them all before reading any
            process.stdin.write(data)
            process.stdin.close()
        outputs = []
        for process, _ in running:
            out = process.stdout.read()
            process.stderr.read()
            process.wait(timeout=60)
            process.stdout.close()
            process.stderr.close()
            outputs.append((process.returncode, json.loads(out)))
        released = [o for code, o in outputs if code == 0 and o.get("systemMessage", "").endswith("released, once.")]
        refused = [o for code, o in outputs
                   if o.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"]
        self.assertEqual((len(released), len(refused)), (1, 11), outputs)


class Store(Flow):
    def test_an_expired_yes_is_worthless(self):
        now = [1000.0]
        ledger = Ledger(os.path.join(self.gate, "l.db"), clock=lambda: now[0])
        _, _, code, _ = ledger.request("s", "f", "x", "t1", 600)
        self.assertIsNotNone(ledger.approve("s", code, 600))
        now[0] += 601
        self.assertEqual(ledger.request("s", "f", "x", "t2", 600)[0], "ask")
        ledger.close()

    def test_an_expired_code_cannot_be_approved(self):
        now = [1000.0]
        ledger = Ledger(os.path.join(self.gate, "l.db"), clock=lambda: now[0])
        _, _, code, _ = ledger.request("s", "f", "x", "t1", 600)
        now[0] += 601
        self.assertIsNone(ledger.approve("s", code, 600))
        ledger.close()

    def test_codes_are_not_stored_in_clear(self):
        _, _, message = self.pre("git push")
        with open(os.path.join(self.gate, "ledger.db"), "rb") as handle:
            self.assertNotIn(self.code(message).encode(), handle.read())


if __name__ == "__main__":
    unittest.main()
