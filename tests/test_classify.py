import unittest

from helpers import RULES, Classifier, Temp

HELD = [
    "git push", "git push origin main", "git -C repo push", "git send-email a.patch",
    "git remote set-url origin x", "git config alias.p push", "git p",
    "gh pr comment 12 --body hello", "gh pr create --fill", "gh pr merge 3", "gh release create v1",
    "gh api repos/o/r/issues -f title=x", "gh -R o/r issue create --title t",
    "npm publish", "npm --silent publish", "pnpm publish", "yarn npm publish", "cargo publish",
    "twine upload dist/x", "python -m twine upload dist/x", "docker push me/image",
    "curl -X POST https://example.com", "curl -d a=1 https://example.com", "curl -sSd @f https://example.com",
    "curl -F f=@x https://example.com", "wget --post-data=a https://example.com",
    "ssh host ls", "scp a host:b", "rsync -a . host:/srv", "sendmail someone",
    "kubectl apply -f x.yaml", "terraform apply", "bash", "python3", "tmux capture-pane -p",
]
PASSES = [
    "ls -la", "cat README.md", "git status", "git diff HEAD~1", "git commit -m 'push the button'",
    "git log --oneline", "git pull --rebase", "git config --get user.name", "git remote -v",
    "gh pr view 12", "gh pr list", "gh run watch 1", "npm install", "npm ci", "cargo build",
    "curl https://example.com", "curl -s -o out https://example.com", "echo 'git push'",
    "grep -r 'npm publish' .", "python3 -c 'print(1)'", "python3 --version", "codex --version",
    "mkdir -p a/b && cd a/b", "cat > notes.md <<'EOF'\nrun git push later\nEOF", "rsync -a a/ b/",
]


class Shell(Temp):
    def test_outward_commands_are_held(self):
        for command in HELD:
            with self.subTest(command=command):
                self.assertEqual(self.kind(command), "ask")

    def test_everyday_commands_pass(self):
        for command in PASSES:
            with self.subTest(command=command):
                self.assertEqual(self.kind(command), "pass")


class Tools(Temp):
    def kind_of(self, tool, value=None):
        return Classifier(RULES).classify(tool, value or {}, self.cwd).kind

    def test_mcp_writes_are_held(self):
        for tool in ("mcp__mail__send_email", "mcp__gh__add_issue_comment", "mcp__slack__postMessage",
                     "mcp__db__execute_sql", "mcp__x__get_or_create_user", "mcp__x__frobnicate"):
            with self.subTest(tool=tool):
                self.assertEqual(self.kind_of(tool), "ask")

    def test_mcp_reads_pass(self):
        for tool in ("mcp__mail__list_messages", "mcp__gh__get_issue", "mcp__docs__search"):
            with self.subTest(tool=tool):
                self.assertEqual(self.kind_of(tool), "pass")

    def test_unknown_function_tool_is_held(self):
        self.assertEqual(self.kind_of("frobnicate"), "ask")
        self.assertEqual(self.kind_of("update_plan"), "pass")

    def test_sub_agent_tools_pass_under_their_namespace(self):
        for tool in ("multi_agent_v1wait_agent", "multi_agent_v1send_input", "collaborationfollowup_task"):
            with self.subTest(tool):
                self.assertEqual(self.kind_of(tool), "pass")
        self.assertEqual(self.kind_of("multi_agent_v1frobnicate"), "ask")

    def test_patches(self):
        patch = "*** Begin Patch\n*** Add File: %s\n+git push\n*** End Patch"
        self.assertEqual(self.kind_of("apply_patch", {"command": patch % "src/a.py"}), "pass")
        self.assertEqual(self.kind_of("apply_patch", {"command": patch % ".git/hooks/pre-commit"}), "ask")
        self.assertEqual(self.kind_of("apply_patch", {"command": patch % "/home/u/.codex/hooks.json"}), "never")
        self.assertEqual(self.kind_of("apply_patch", {"command": patch % "/home/u/.one-yes/rules.json"}), "never")


if __name__ == "__main__":
    unittest.main()
