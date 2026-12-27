# Threat model

**one-yes is a guardrail, not a sandbox.** It is built for an agent that is eager, confused, looping
or reading hostile text. It does not stop a program that is determined to get out and has the rights
to do so. Codex's own documentation calls tool hooks a guardrail, not a complete enforcement boundary.

## What it promises

When the hooks are installed **and trusted**, a call that one-yes recognises as outward does not run
until a person types the code for that exact call; the code releases it once.

## Can the agent make the yes itself?

This is the question that decides whether the idea holds. Source read: `openai/codex` at `rust-v0.180.0`.
Behaviour tried: Codex CLI 0.155.1.

| Way to forge a yes | Closed? | How |
|---|---|---|
| Read the code and repeat it | Yes, in the cases tried | The code is sent in `systemMessage`, which Codex shows to the person and does not put in the model's context or the session file. The ledger stores only a salted PBKDF2 hash. |
| Ask a sub-agent to say "yes" | Yes | A sub-agent's first message **does** fire `UserPromptSubmit`, under the parent's session id. It also carries `agent_id`, and one-yes ignores any prompt that has `agent_id` or `agent_type`. |
| Send itself a message (`codex queue`, `codex exec resume`, another thread) | Mostly | It needs the code, which it does not have. Calls to `codex` from the shell are refused outright (except `--version` and `--help`). |
| Write the approval into the ledger | By the Codex sandbox | Under `workspace-write`, the agent cannot write to `~/.one-yes` (tried). one-yes also refuses shell commands and patches that name `.one-yes` or `.codex`, and writing tools given such a path. Reading tools are not checked. |
| Edit the hooks or their settings | By the Codex sandbox and hook trust | Same as above. A changed hook also loses its trust and is skipped: that leaves no gate, not an open approval. |

So the answer is: **not through the normal paths, yes if it has unrestricted write access to your files.**

## Not covered

- **Untrusted hooks.** Until you accept them with `/hooks`, Codex skips them and nothing is protected. `doctor` cannot read Codex's trust list. It fails until the installed hooks have been run at least once since install. That proof is a marker file: running a hook by hand also writes it, and it stays if you later withdraw trust.
- **`danger-full-access`, or a workspace that contains your home folder.** The agent can then rewrite the ledger or the hooks. The name checks catch `.one-yes` written plainly, not a path built at run time.
- **Anything one-yes does not recognise.** It is a list of outward actions. An unknown program passes. A compiled binary passes. A script is scanned for a short list of signs (network libraries, push, publish), in the project files it imports too, and the literal command line of `os.system` or `subprocess` is read like a shell command. A command built from variables, a dynamic import, an installed package or a file changed by an earlier step still gets through.
- **Indirect execution**: git hooks already in the repository, build tools, test runners, what a test runner or build tool named in `package.json` does in turn, a program started earlier that keeps running.
- **Input typed into a running program** (`write_stdin`) is not checked by Codex hooks. one-yes holds the launch of bare shells and interpreters, not of every program that can read commands.
- **Data leaving in a read**: a `GET` URL, a DNS lookup, a search query.
- **Tools Codex does not send to hooks**: hosted web search, direct calls made by MCP Apps.
- **MCP tools judged by name.** A tool called `get_report` that writes is let through. Add it to your rules.
- **Screen reading.** An agent with a tool that reads your screen or terminal could see the code. `tmux` and `screen` are held; a computer-use MCP tool with a read-looking name is not.
- **Brute force.** A process that can read the ledger can try all 16 million codes. It is slowed by PBKDF2 and limited to 10 minutes, and it would still need a way to send the message.
- **What the command means on the other side.** A yes binds the call, the folder, the named files and, for shell commands, the local git refs and remotes. It cannot bind a remote server's state, an environment variable, a shell alias or function, or which program `git` resolves to on `PATH`.
- **The content of a package.** `publish` binds every file of the folder rather than computing the package manager's file list. `.git`, `node_modules` and `target` are left out (so bundled dependencies are not bound), as are symlinked folders and files outside the folder (workspaces). Above 5000 files or 200 MB the folder is not bound, and the request says so. Only `npm`, `pnpm`, `yarn`, `bun` and `cargo publish` bind a folder: `docker push`, `gem push`, `twine upload`, `poetry publish` and other senders bind only the files named.
- **Hook failures outside one-yes.** Codex lets a call through if a hook times out or cannot be started at all. one-yes blocks on its own errors, on a 20 s watchdog and on a missing Python, but not if your shell itself fails.
- **Very long actions** are shown cut in the middle, and say so.

## Fail closed

Unreadable input, broken rules, a command that cannot be parsed or whose program name is computed: refused.
A damaged ledger or a file too large to fingerprint refuses the calls that need a yes. A published folder
too large to bind is not refused: the request warns you.

## What is stored

In `~/.one-yes`, on your machine: the ledger (a summary of each held action with common secret shapes
masked, best effort, a fingerprint, a hashed code, times and states), a copy of the code, a backup of your
`hooks.json`, and markers showing that the hooks ran. No telemetry, no network.
