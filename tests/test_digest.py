import shutil
import subprocess
import unittest

from helpers import Temp

from one_yes.digest import describe, fingerprint, mask


class Fingerprint(Temp):
    def mark(self, command, files=(), tool="Bash"):
        return fingerprint(tool, {"command": command}, self.cwd, files)

    def test_same_action_same_mark(self):
        self.assertEqual(self.mark("npm publish"), self.mark("npm publish"))

    def test_one_character_changes_the_mark(self):
        self.assertNotEqual(self.mark("npm publish"), self.mark("npm publish "))
        self.assertNotEqual(self.mark("x"), self.mark("x", tool="mcp__a__send"))

    def test_folder_is_part_of_the_action(self):
        self.assertNotEqual(self.mark("npm publish"), fingerprint("Bash", {"command": "npm publish"}, self.tmp, ()))

    def test_file_content_is_part_of_the_action(self):
        path = self.write("body.md", "hello")
        before = self.mark("gh pr comment 1 -F body.md", [path])
        self.write("body.md", "something else")
        self.assertNotEqual(before, self.mark("gh pr comment 1 -F body.md", [path]))

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_a_new_commit_changes_what_a_push_means(self):
        def git(*args):
            subprocess.run(["git", "-C", self.cwd, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
                           + list(args), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        git("init")
        git("commit", "--allow-empty", "-m", "one")
        before = self.mark("git push")
        self.assertEqual(before, self.mark("git push"))
        git("commit", "--allow-empty", "-m", "two")
        self.assertNotEqual(before, self.mark("git push"))


class Shown(Temp):
    def test_secrets_are_masked(self):
        for text, secret in (
            ("curl -H 'Authorization: Bearer abcdef123456'", "abcdef123456"),
            ("x --token=abcdef123456", "abcdef123456"),
            ("push https://user:hunter2pass@example.com/r", "hunter2pass"),
            ("echo ghp_abcdefgh12345678", "ghp_abcdefgh12345678"),
        ):
            self.assertNotIn(secret, mask(text))

    def test_invisible_characters_are_escaped(self):
        shown = describe("Bash", {"command": "git push\x1b[2K\u202eevil"}, self.cwd, ())
        self.assertNotIn("\x1b", shown)
        self.assertNotIn("\u202e", shown)

    def test_long_actions_say_what_is_hidden(self):
        self.assertIn("NOT SHOWN", describe("Bash", {"command": "a" * 9000}, self.cwd, ()))


if __name__ == "__main__":
    unittest.main()
