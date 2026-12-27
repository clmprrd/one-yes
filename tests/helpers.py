"""Shared fixtures. Every test runs in a temporary directory, never in the real HOME."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(ROOT, "one_yes", "hook.py")
sys.path.insert(0, ROOT)

from one_yes.classify import Classifier  # noqa: E402

with open(os.path.join(ROOT, "one_yes", "rules", "default.json"), encoding="utf-8") as handle:
    RULES = json.load(handle)


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cwd = os.path.join(self.tmp, "work")
        self.gate = os.path.join(self.tmp, "gate")
        os.makedirs(self.cwd)
        os.makedirs(self.gate)

    def write(self, name, text):
        path = os.path.join(self.cwd, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def kind(self, command):
        return Classifier(RULES).classify("Bash", {"command": command}, self.cwd).kind


def run_hook(kind, gate, event, raw=None):
    data = raw if raw is not None else json.dumps(event).encode()
    return subprocess.run(
        [sys.executable, "-I", HOOK, kind, gate], input=data,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=40,
    )


class Flow(Temp):
    """Drives the real hook script the way Codex does: one process per event."""

    calls = 0

    def pre(self, command=None, tool="Bash", tool_input=None, session="s1", **extra):
        Flow.calls += 1
        self.tool_use = "call-%d" % Flow.calls
        event = {
            "hook_event_name": "PreToolUse", "tool_name": tool, "cwd": self.cwd,
            "tool_input": tool_input if tool_input is not None else {"command": command},
            "session_id": session, "tool_use_id": self.tool_use,
        }
        event.update(extra)
        result = run_hook("pre", self.gate, event)
        output = json.loads(result.stdout or b"{}")
        specific = output.get("hookSpecificOutput", {})
        decision = "deny" if result.returncode == 2 else specific.get("permissionDecision", "pass")
        reason = specific.get("permissionDecisionReason", result.stderr.decode())
        return decision, reason, output.get("systemMessage", "")

    def say(self, prompt, session="s1", **extra):
        event = {"hook_event_name": "UserPromptSubmit", "prompt": prompt, "session_id": session, "cwd": self.cwd}
        event.update(extra)
        return json.loads(run_hook("prompt", self.gate, event).stdout or b"{}")

    def done(self, session="s1", response="ok"):
        event = {"hook_event_name": "PostToolUse", "session_id": session,
                 "tool_use_id": self.tool_use, "tool_response": response}
        return run_hook("post", self.gate, event)

    @staticmethod
    def code(message):
        return message.split("reply exactly:  yes ")[1].split()[0]
