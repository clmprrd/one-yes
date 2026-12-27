"""Fingerprint of one exact action, and the text shown to the human."""

import hashlib
import json
import os
import re
import shutil
import subprocess

MAX_FILE = 50 * 1024 * 1024
MAX_TREE_FILES = 5000
MAX_TREE_BYTES = 200 * 1024 * 1024
SKIPPED = {".git", "node_modules", "target"}
MAX_SHOWN = 2000
SECRET = re.compile(
    r"""(?ix)
    ((?:authorization|x-api-key|api[_-]?key|token|password|passwd|secret)["']?\s*[:=]\s*["']?(?:bearer\s+|basic\s+)?)
    ([^\s"'&]{4,})
    | \b(sk-[A-Za-z0-9_-]{8,} | gh[pousr]_[A-Za-z0-9]{8,} | github_pat_\w{8,} | AKIA[0-9A-Z]{16} | xox[abp]-[\w-]{8,})
    | (://[^/\s:@]+:)([^@\s/]+)(?=@)
    """
)


def _file_hash(path):
    if os.path.getsize(path) > MAX_FILE:
        raise ValueError("file too large to fingerprint: " + path)
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def folder_state(folder):
    """Every file of a folder that is being published, except .git, node_modules and target.

    Wider than what the package manager will send, so any change asks again.
    Returns (count, hash), or None when the folder is too large to bind.
    """
    paths, size = [], 0
    for root, names, files in os.walk(folder):
        names[:] = sorted(n for n in names if n not in SKIPPED)
        for name in sorted(files):
            path = os.path.join(root, name)
            if os.path.isfile(path):
                size += os.path.getsize(path)
                paths.append(path)
        if len(paths) > MAX_TREE_FILES or size > MAX_TREE_BYTES:
            return None
    digest = hashlib.sha256()
    for path in paths:
        name = os.path.relpath(path, folder).encode("utf-8", "surrogateescape")
        digest.update(name + b"\0" + _file_hash(path).encode() + b"\0")
    return len(paths), digest.hexdigest()


def git_state(cwd):
    """Refs and remotes of a repository, so that new commits or a new remote void a yes."""
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    parts = []
    for args in (["show-ref", "--head"], ["config", "--get-regexp", r"^(remote|branch|push|url)\."]):
        result = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-C", cwd] + args,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3, env=env,
        )
        parts.append(result.stdout.decode("utf-8", "replace"))
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


def fingerprint(tool_name, tool_input, cwd, files):
    action = {
        "tool": tool_name,
        "input": tool_input,
        "cwd": os.path.realpath(cwd),
        "files": [[p, folder_state(p) if os.path.isdir(p) else _file_hash(p)] for p in sorted(files)],
    }
    # Every shell action, not only those that say "git": ./release.sh pushes too.
    if tool_name == "Bash" and shutil.which("git"):
        command = tool_input.get("command", "")
        moves = re.findall(r"""(?:\bcd|\bpushd|\s-C)\s+(?:"([^"]+)"|'([^']+)'|([^\s'";|&]+))""", command)
        repos = [cwd] + [os.path.join(cwd, os.path.expanduser("".join(m))) for m in moves]
        action["git"] = [git_state(repo) for repo in repos]
    blob = json.dumps(action, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def mask(text):
    def hide(match):
        if match.group(1):
            return match.group(1) + "***"
        if match.group(4):
            return match.group(4) + "***"
        return "***"

    return SECRET.sub(hide, text)


def printable(text):
    """Escape control and invisible characters so the shown action cannot be disguised."""
    return "".join(
        c if c.isprintable() or c == "\n" else c.encode("unicode_escape").decode("ascii") for c in text
    )


def describe(tool_name, tool_input, cwd, files):
    if tool_name == "Bash":
        body = tool_input.get("command", "")
    else:
        body = tool_name + " " + json.dumps(tool_input, ensure_ascii=False, sort_keys=True, default=str)
    body = printable(mask(body)).replace("\n", "\n  ")
    if len(body) > MAX_SHOWN:
        hidden = len(body) - MAX_SHOWN
        body = body[: MAX_SHOWN // 2] + " [... %d characters NOT SHOWN ...] " % hidden + body[-MAX_SHOWN // 2 :]
    lines = ["  " + body, "in " + printable(cwd)]
    for path in sorted(files):
        if not os.path.isdir(path):
            lines.append("with the current content of " + printable(path))
            continue
        state = folder_state(path)
        if state:
            lines.append("with the current content of the %d files in %s (not .git, node_modules, target)"
                         % (state[0], printable(path)))
        else:
            lines.append("WARNING: %s is too large to bind. Its files may change after your yes." % printable(path))
    return "\n".join(lines)
