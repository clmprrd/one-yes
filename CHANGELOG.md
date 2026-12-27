# Changelog

## 0.1.0 (2026-12-27)

First version.

- Codex hooks: `PreToolUse`, `UserPromptSubmit`, `PostToolUse`.
- One yes, one exact action, one run: command or tool arguments, folder, referenced file contents, git refs and remotes, published folder.
- `doctor` fails until there is proof that Codex ran the hooks. A badly typed rules file blocks and says why.
- The approval code is shown to the human only; sub-agent messages can never approve.
- SQLite ledger, `install` / `uninstall` (byte for byte when `hooks.json` was not edited in between) / `doctor` / `log` / `revoke`.
- Rules in JSON, overridable in `~/.one-yes/rules.json`.
