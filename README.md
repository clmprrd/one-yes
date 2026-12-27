# one-yes

**Your agent asks. You say yes once. It runs once.**

A gate for [Codex](https://github.com/openai/codex): the agent cannot push, publish, comment or send
until you have said yes to *that exact action*. The yes is used once, then burned.

## Before / after

| Without | With one-yes |
|---|---|
| "I'll just push that." It is pushed. | Held. You read the exact command, type `yes 4e0fe8`, it runs. |
| A retry posts the same pull request comment twice. | Second run held: *already released*. |
| You approve a comment, then the text file changes. | New content, new yes. |

## Install

Python 3.9+ and Codex. No dependencies, no network.

```sh
git clone https://github.com/clmprrd/one-yes && cd one-yes && python3 -m one_yes install
```

`install` shows what it will write, backs up your `hooks.json`, and asks.
**Then open Codex, type `/hooks` and trust the three one-yes hooks.** Until you do, nothing is protected.
Send a message, let the agent run one command, then run `python3 -m one_yes doctor`: it fails until it has
proof that Codex ran the hooks.

## One example

Real output of `python3 examples/demo.py`. The "send" is harmless: it writes a line to a file, and the
demo counts the lines.

```text
agent> python send_report.py
one-yes #1 is waiting for you
  python send_report.py
in <project>
with the current content of <project>/send_report.py
To allow it once, reply exactly:  yes 4e0fe8   (valid 10 min)
       [messages really sent: 0]

you>   yes 4e0fe8
one-yes: action #1 approved for one run.

agent> python send_report.py
one-yes: approved action #1 released, once.
       [messages really sent: 1]

agent> python send_report.py
one-yes #2 is waiting for you
  python send_report.py
in <project>
with the current content of <project>/send_report.py
This exact action was already released at 15:17 (finished). A new yes would run it AGAIN. 
To allow it once, reply exactly:  yes ec1fad   (valid 10 min)
       [messages really sent: 1]
```

In Codex, the code appears in the warning of the blocked call. **The model does not see it**, so it
cannot type it for you.

## How it works

1. `PreToolUse` looks at every call. Everyday work (read, edit, test, commit) passes silently.
2. An outward call is refused, and you are shown the exact action with a code.
3. You reply `yes <code>`. `UserPromptSubmit` records it for that fingerprint only, for 10 minutes.
4. The agent repeats the call. It passes once, in one SQLite transaction: of 12 processes racing for one yes, 1 wins.

The fingerprint covers the tool, its full input, the folder and the content of files named by the call or
loaded by a script of the project. For shell commands it also covers the repository's refs and remotes. For
`npm`, `pnpm`, `yarn`, `bun` and `cargo publish` it covers the files of the published folder (not `.git`,
`node_modules` or `target`; a folder too large to bind is flagged in the request). Change any of it: new yes.

**Held by default:** `git push` and unknown git subcommands, `gh` writes, `npm`/`cargo`/`docker`/... publish,
`curl` or `wget` sending data, `ssh`, `scp`, mail tools, deploy and cloud CLIs, MCP tools that do not look
read-only, bare shells and interpreters, and scripts that reach the network.
**Refused outright:** shell commands and patches that name the gate or the Codex settings, and writing tools
given their path.

## Commands

```sh
python3 -m one_yes doctor        # does it hold a test push, has Codex run the hooks
python3 -m one_yes log           # what was held, approved, released
python3 -m one_yes revoke --all  # cancel every waiting yes
python3 -m one_yes uninstall     # take the hooks out again
```

`uninstall` puts `hooks.json` back byte for byte. If you edited it since the install, it removes only the
one-yes hooks and keeps your changes.

Change the rules in `~/.one-yes/rules.json`: any key of
[`default.json`](one_yes/rules/default.json) you put there replaces the default. A mistyped rules file blocks
every call and says why.

## What it does not protect

It is a guardrail, not a sandbox. Read [the threat model](docs/threat-model.md). The short version:

- Hooks you have not trusted do not run.
- With `danger-full-access`, a determined agent can rewrite the ledger.
- It knows a list of outward actions; a program it does not know passes, and script scanning can be fooled.
- Codex's own sandbox still applies after your yes. If it blocks the network, the call fails and the yes is spent.
- Text piped or typed into an already running program is not checked.

## Status

| | |
|---|---|
| Codex CLI 0.155.1, macOS | tried in the real interactive interface against a local stand-in model: held, approved, run once, held again, sub-agent "yes" ignored |
| Newer Codex versions, desktop app, IDE extension | not tried. If your client does not show hook warnings you get no code, so held actions stay held |
| Linux | the test suite passes on Ubuntu; never run in real Codex there |
| Windows | experimental: the test suite passes, never run in real Codex, shell parsing assumes POSIX syntax |
| Added delay per call | median 44 to 69 ms with Python 3.13/3.14, 106 to 127 ms with Python 3.9, on an Apple Silicon Mac. Measured before the latest review fixes, not measured again since |

## Neighbours

From their own descriptions, read on 2026-12-26:

- [destructive_command_guard](https://github.com/Dicklesworthstone/destructive_command_guard) and
  [cc-safety-net](https://github.com/kenryu42/cc-safety-net) **block destructive commands**, on many agents.
  Mature and far broader than this. Use one for `rm -rf`; one-yes is about saying yes to a send.
- [failproofai](https://github.com/FailproofAI/failproofai): observability and policy enforcement for agent harnesses.
- [call4agents](https://github.com/salahmakboul/call4agents): a Python library with approvals bound to the exact
  call and run at most once. The same idea, for agents **you build**. one-yes is for the Codex you already use.

Codex hooks cannot yet ask you themselves (`permissionDecision: "ask"` is
[requested, open](https://github.com/openai/codex/issues/28437)). If that ships, part of this becomes native;
the one-use, content-bound record would still be ours to keep.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report security issues privately: [SECURITY.md](SECURITY.md).
Apache-2.0.
