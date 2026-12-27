# Examples

Each JSON file is one call as Codex hands it to a `PreToolUse` hook.
Feed one to the hook and read what you would see:

```sh
python3 one_yes/hook.py pre "$(mktemp -d)" < examples/npm-publish.json
```

| File | The agent wants to |
|---|---|
| `git-push.json` | push a branch |
| `pr-comment.json` | comment on a pull request |
| `mcp-send-email.json` | send a mail through an MCP tool |
| `npm-publish.json` | publish a package |

`demo.py` plays the whole story: held, approved, run once, held again.
