"""Every example must be held, and the demo must run."""

import glob
import json
import os
import subprocess
import sys
import unittest

from helpers import ROOT, Flow, run_hook


class Examples(Flow):
    def test_every_example_is_held(self):
        files = glob.glob(os.path.join(ROOT, "examples", "*.json"))
        self.assertEqual(len(files), 4)
        for path in files:
            with self.subTest(os.path.basename(path)), open(path, "rb") as handle:
                result = run_hook("pre", self.gate, None, raw=handle.read())
                self.assertEqual(json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_demo_runs_once(self):
        result = subprocess.run([sys.executable, os.path.join(ROOT, "examples", "demo.py")],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        counts = [line.strip() for line in result.stdout.decode().splitlines() if "really sent" in line]
        self.assertEqual(counts, ["[messages really sent: %d]" % n for n in (0, 1, 1)])


if __name__ == "__main__":
    unittest.main()
