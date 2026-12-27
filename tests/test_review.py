"""One test per fault found in review. Commands are only classified, never executed."""

import json
import os
import shutil
import subprocess
import sys
import unittest

from helpers import RULES, ROOT, Classifier, Flow, Temp
from test_install import Install

from one_yes.hook import check_rules

HIDDEN = [
    "stdbuf -o L git push", "sudo --user me git push", "watch 'git push'", "watch -n 5 git push",
    "trap 'git push' EXIT", "flock l git push", "arch -arm64 git push", "bash -c -- 'git push'",
    "echo push | xargs git", "{git,push} origin", "[g]it push",
    "git bisect run git push", "git rebase --exec='git push' HEAD~1", "git grep -Ovim x",
    "cat <<EOF\n$(git push)\nEOF", "((x=1<<n))\ngit push", "source <(echo git push)",
    "echo hi > /dev/tcp/example.invalid/80", "python3 -mtwine upload x", "https POST example.invalid a=b",
    "python3 -Imtwine upload x", "glab mr create", "docker buildx build --push .", "deno publish", "curl -Q 'DELE x' ftp://h/",
    "echo x > .git/hooks/pre-commit", "git commit -am wip && git push",
]
DAILY = [
    "PYTHONPATH=. pytest", "PYTHONUNBUFFERED=1 python3 -m pytest", "ENV=test pytest", "GIT_PAGER=cat git log",
    "NODE_OPTIONS=--max-old-space-size=4096 tsc", "echo $((1<<3))",
    "git commit -m \"$(cat <<'EOF'\nfix: don't crash (again\nEOF\n)\"",
    "git commit -m 'document the ~/.codex setup'", "ls src/.* dist",
]


class Commands(Temp):
    def test_hidden_actions_are_stopped(self):
        for command in HIDDEN:
            with self.subTest(command):
                self.assertNotEqual(self.kind(command), "pass")

    def test_daily_work_is_silent(self):
        for command in DAILY:
            with self.subTest(command):
                self.assertEqual(self.kind(command), "pass")

    def test_the_gate_named_in_disguise(self):
        for command in ("echo x > ~/.co''dex/hooks.json", "rm -rf ~/.one*", "python3 <<EOF\n~/.codex\nEOF",
                        "git clean -n ~/.codex"):
            with self.subTest(command):
                self.assertEqual(self.kind(command), "never")
        # Text piped into an interpreter is refused without a code, whatever it says.
        self.assertEqual(self.kind("cat <<EOF | python3\n~/.codex\nEOF"), "vague")

    def test_disguised_scripts(self):
        self.write("helper.py", "import smtplib\n")
        self.write("main.py", "import helper\nhelper.go()\n")
        self.write("system.py", "import os\nos.system('vercel deploy')\n")
        self.write("listed.py", "import subprocess\nsubprocess.run(['vercel', 'deploy'])\n")
        self.write("noshebang.sh", "vercel deploy\n")
        for command in ("python3 main.py", "python3 system.py", "python3 listed.py", "./noshebang.sh",
                        "uv run main.py", "python3 -c 'import helper'",
                        "echo 'git push' | tee noshebang.sh; sh noshebang.sh"):
            with self.subTest(command):
                self.assertEqual(self.kind(command), "ask")
        files = Classifier(RULES).classify("Bash", {"command": "python3 main.py"}, self.cwd).files
        self.assertIn(os.path.join(self.cwd, "helper.py"), files)

    def test_words_in_a_comment_are_not_a_network(self):
        self.write("tool.py", "# handles incoming requests on a socket\nimport subprocess\n"
                              "subprocess.run(['git', 'status'])\n")
        self.assertEqual(self.kind("python3 tool.py"), "pass")

    def test_package_scripts_are_read_for_what_they_run(self):
        self.write("package.json", json.dumps({
            "dependencies": {"axios": "1"},
            "scripts": {"test": "jest", "build": "tsc", "ship": "vercel deploy", "release": "npm publish"}}))
        for command in ("npm test", "npm run build", "yarn build"):
            with self.subTest(command):
                self.assertEqual(self.kind(command), "pass")
        for command in ("npm run ship", "yarn ship", "pnpm ship", "npm run release"):
            with self.subTest(command):
                self.assertEqual(self.kind(command), "ask")

    def test_tool_names(self):
        def kind(name, value=None):
            return Classifier(RULES).classify(name, value or {}, self.cwd).kind

        for name in ("mcp__g__get_post", "mcp__a__get_actor_run", "mcp__s__list_shares"):
            self.assertEqual(kind(name), "pass", name)
        for name in ("mcp__x__deploy_site", "mcp__x__submit_form", "mcp__x__search_and_replace",
                     "mcp__m__get_or_create_label"):
            self.assertEqual(kind(name), "ask", name)
        issue = {"body": "Please check ~/.codex/hooks.json on your side."}
        self.assertEqual(kind("mcp__gh__create_issue", issue), "ask")
        self.assertEqual(kind("mcp__fs__write_file", {"path": "/home/a b/.codex/hooks.json"}), "never")


class Bound(Flow):
    """What was shown is what runs: change it after the yes and the gate asks again."""

    def held_again_after(self, command, change):
        _, _, message = self.pre(command)
        self.say("yes " + self.code(message))
        change()
        self.assertEqual(self.pre(command)[0], "deny", command)

    def test_published_folder(self):
        self.write("index.js", "one")
        self.held_again_after("npm publish", lambda: self.write("index.js", "two"))

    def test_published_folder_unchanged_is_released(self):
        self.write("dossier été/index.js", "one")
        command = "cd 'dossier été' && npm publish"
        _, _, message = self.pre(command)
        self.assertIn("1 files in", message)
        self.say("yes " + self.code(message))
        self.assertEqual(self.pre(command)[0], "pass")

    def test_attached_flag_file(self):
        self.write("body.json", "1")
        self.held_again_after("curl -d@body.json https://example.invalid", lambda: self.write("body.json", "2"))

    def test_file_named_in_another_part_of_the_line(self):
        self.write("body.md", "1")
        self.held_again_after("cat body.md | gh issue create -F -", lambda: self.write("body.md", "2"))

    def test_glob(self):
        self.write("dist/a.tgz", "1")
        self.held_again_after("scp dist/* host:/srv", lambda: self.write("dist/a.tgz", "2"))

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_commits_behind_a_script(self):
        def git(*args):
            subprocess.run(["git", "-C", self.cwd, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
                           + list(args), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        git("init")
        git("commit", "--allow-empty", "-m", "one")
        self.write("go.sh", "git push\n")
        self.held_again_after("sh go.sh", lambda: git("commit", "--allow-empty", "-m", "two"))

    def test_bad_rules_block_and_name_the_file(self):
        with open(os.path.join(self.gate, "rules.json"), "w") as handle:
            handle.write('{"ask_commands": "ssh"}')
        decision, reason, _ = self.pre("ls")
        self.assertEqual(decision, "deny")
        self.assertIn("rules.json", reason)


class Rules(unittest.TestCase):
    def test_typos_are_refused(self):
        for bad in ([], {"ask_command": []}, {"safe_git": "status"}, {"ttl_seconds": -1},
                    {"ask_subcommands": {"npm": "publish"}}):
            with self.assertRaises(ValueError):
                check_rules(bad, RULES)
        check_rules({"ttl_seconds": 60, "ask_commands": ["mytool"]}, RULES)


class Settings(Install):
    """Install over an unusual or later edited hooks.json."""

    def read(self):
        with open(self.hooks, encoding="utf-8") as handle:
            return json.load(handle)

    def edit(self, change):
        settings = self.read()
        change(settings)
        with open(self.hooks, "w", encoding="utf-8") as handle:
            json.dump(settings, handle)

    def test_edits_between_two_installs_survive(self):
        self.seed(b'{"hooks": {}}')
        self.cli("install", "--yes")
        self.edit(lambda s: s["hooks"].update(Stop=[{"hooks": [{"type": "command", "command": "mine"}]}]))
        self.cli("install", "--yes")
        self.cli("uninstall")
        self.assertEqual(list(self.read()["hooks"]), ["Stop"])

    def test_a_hook_added_inside_our_group_survives(self):
        self.cli("install", "--yes")
        self.edit(lambda s: s["hooks"]["PreToolUse"][0]["hooks"].append({"type": "command", "command": "mine"}))
        self.cli("uninstall")
        self.assertEqual(self.read()["hooks"]["PreToolUse"][0]["hooks"], [{"type": "command", "command": "mine"}])

    def test_hooks_broken_by_hand_do_not_crash_uninstall(self):
        self.cli("install", "--yes")
        with open(self.hooks, "w") as handle:
            handle.write("{oops")
        result = self.cli("uninstall")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(b"Traceback", result.stderr)

    @unittest.skipIf(os.name == "nt", "needs symlinks")
    def test_symlinked_hooks_stay_a_link(self):
        real = os.path.join(self.home, "dotfiles.json")
        with open(real, "wb") as handle:
            handle.write(b'{"hooks": {}}')
        os.makedirs(os.path.dirname(self.hooks))
        os.symlink(real, self.hooks)
        self.cli("install", "--yes")
        self.assertTrue(os.path.islink(self.hooks))
        self.cli("uninstall")
        self.assertTrue(os.path.islink(self.hooks))
        with open(real, "rb") as handle:
            self.assertEqual(handle.read(), b'{"hooks": {}}')

    def test_install_says_it_is_not_protected_yet_and_reinstall_forgets_the_proof(self):
        self.assertIn(b"NOT PROTECTED YET", self.cli("install", "--yes").stdout)
        self.assertIn(b"NOT PROVEN", self.cli("doctor").stdout)
        self.codex_runs("pre")
        self.codex_runs("prompt")
        self.assertEqual(self.cli("doctor").returncode, 0)
        self.cli("install", "--yes")
        self.assertEqual(self.cli("doctor").returncode, 1)

    def test_doctor_reports_broken_rules(self):
        self.cli("install", "--yes")
        self.codex_runs("pre")
        self.codex_runs("prompt")
        with open(os.path.join(self.home, ".one-yes", "rules.json"), "w") as handle:
            handle.write("{")
        self.assertEqual(self.cli("doctor").returncode, 1)

    def test_damaged_ledger_is_a_message_not_a_crash(self):
        os.makedirs(os.path.join(self.home, ".one-yes"))
        with open(os.path.join(self.home, ".one-yes", "ledger.db"), "wb") as handle:
            handle.write(b"not a database" * 100)
        result = self.cli("log")
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"damaged", result.stdout)


# Run the install tests of the parent class once, in test_install only.
for name in [n for n in dir(Install) if n.startswith("test_")]:
    if name not in Settings.__dict__:
        setattr(Settings, name, None)
del Install


if __name__ == "__main__":
    unittest.main()
