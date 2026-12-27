"""Install, uninstall and check the Codex hooks. Reversible byte for byte."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

from .hook import load_rules

PACKAGE = os.path.dirname(os.path.abspath(__file__))
EVENTS = {"PreToolUse": "pre", "UserPromptSubmit": "prompt", "PostToolUse": "post"}
MARKER = "one-yes"


def codex_home():
    return os.path.abspath(os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex"))


def gate_home():
    return os.path.abspath(os.environ.get("ONE_YES_HOME") or os.path.join(os.path.expanduser("~"), ".one-yes"))


def _quote(text):
    return "'" + text.replace("'", "'\\''") + "'"


def entries(home, python):
    script = os.path.join(home, "lib", "one_yes", "hook.py")
    result = {}
    for event, kind in EVENTS.items():
        posix = "%s -I %s %s %s" % (_quote(python), _quote(script), kind, _quote(home))
        windows = '"%s" -I "%s" %s "%s"' % (python, script, kind, home)
        if kind == "pre":  # if Python itself is gone, still block
            posix += " || { echo 'one-yes blocked this call: the hook could not run' >&2; exit 2; }"
            windows += " || (echo one-yes blocked this call: the hook could not run 1>&2 & exit /b 2)"
        handler = {"type": "command", "command": posix, "commandWindows": windows,
                   "timeout": 30, "statusMessage": MARKER}
        group = {"hooks": [handler]}
        if kind != "prompt":
            group = {"matcher": ".*", "hooks": [handler]}
        result[event] = group
    return result


def _ours(group):
    return any(h.get("statusMessage") == MARKER for h in group.get("hooks", []) if isinstance(h, dict))


def _strip(settings):
    """Remove our handlers only: a hook someone added next to ours stays."""
    hooks = settings.get("hooks", {})
    for event in list(hooks):
        kept = []
        for group in hooks[event]:
            if _ours(group):
                others = [h for h in group["hooks"] if not (isinstance(h, dict) and h.get("statusMessage") == MARKER)]
                if not others:
                    continue
                group = dict(group, hooks=others)
            kept.append(group)
        if kept:
            hooks[event] = kept
        elif event in EVENTS:
            del hooks[event]
    return settings


def _forget_proof(home):
    for kind in EVENTS.values():
        if os.path.exists(os.path.join(home, "seen-" + kind)):
            os.remove(os.path.join(home, "seen-" + kind))


def _dump(settings):
    return (json.dumps(settings, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


def _write_atomic(path, data, mode=None):
    path = os.path.realpath(path)  # a symlinked hooks.json (dotfiles) stays a link
    fd, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".oy-")
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    if mode is not None:
        os.chmod(temporary, mode)
    os.replace(temporary, path)


def install(assume_yes=False, out=print):
    home, codex = gate_home(), codex_home()
    hooks_path = os.path.join(codex, "hooks.json")
    original = _read_bytes(hooks_path) if os.path.exists(hooks_path) else None
    added = entries(home, sys.executable)
    try:
        settings = json.loads(original.decode("utf-8")) if original is not None else {}
        if not isinstance(settings, dict) or not isinstance(settings.get("hooks", {}), dict):
            raise ValueError("unexpected structure")
        _strip(settings)
        for event, group in added.items():
            settings.setdefault("hooks", {}).setdefault(event, []).append(group)
    except (ValueError, AttributeError, TypeError) as error:
        out("Nothing changed: %s is not readable hooks JSON (%s)." % (hooks_path, error))
        return 1
    new = _dump(settings)

    out("one-yes will:")
    out("  copy its code to   %s" % os.path.join(home, "lib"))
    out("  back up and write  %s" % hooks_path)
    out("adding these hooks:")
    out(json.dumps({"hooks": {e: [g] for e, g in added.items()}}, indent=2))
    if not assume_yes:
        if not sys.stdin.isatty():
            out("Nothing changed: run it in a terminal, or add --yes.")
            return 1
        if input("Write it? [y/N] ").strip().lower() not in ("y", "yes"):
            out("Nothing changed.")
            return 1

    manifest_path = os.path.join(home, "install.json")
    if os.path.exists(manifest_path):  # reinstall: keep the very first backup
        manifest = json.loads(_read_bytes(manifest_path).decode("utf-8"))
    else:
        manifest = {"hooks_path": hooks_path, "existed": original is not None,
                    "created_codex_dir": not os.path.isdir(codex),
                    "created_home": not os.path.isdir(home),
                    "mode": os.stat(hooks_path).st_mode & 0o777 if original is not None else None}
    if manifest["hooks_path"] != hooks_path:
        out("Nothing changed: already installed for %s. Uninstall that first." % manifest["hooks_path"])
        return 1
    os.makedirs(home, mode=0o700, exist_ok=True)
    os.makedirs(codex, exist_ok=True)
    backup = os.path.join(home, "hooks.json.orig")
    if manifest["existed"] and not os.path.exists(backup):
        _write_atomic(backup, original, manifest["mode"])
    target = os.path.join(home, "lib", "one_yes")
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(PACKAGE, target, ignore=shutil.ignore_patterns("__pycache__"))
    # Edited between two installs: the old backup must not overwrite those edits.
    previous = manifest.get("installed_sha256")
    if previous and (original is None or hashlib.sha256(original).hexdigest() != previous):
        manifest["edited"] = True
    manifest["installed_sha256"] = hashlib.sha256(new).hexdigest()
    _write_atomic(manifest_path, json.dumps(manifest, indent=2).encode())
    _forget_proof(home)
    _write_atomic(hooks_path, new, manifest["mode"] or 0o644)
    out("\nFiles written. YOU ARE NOT PROTECTED YET.")
    out("  1. Open Codex, type /hooks, and trust the three one-yes hooks. Codex skips untrusted hooks.")
    out("  2. In Codex, send any message and let it run one command, for example ls.")
    out("  3. Run: python3 -m one_yes doctor. It fails until it has proof that Codex ran the hooks.")
    return 0


def uninstall(keep_log=False, out=print):
    home = gate_home()
    manifest_path = os.path.join(home, "install.json")
    if not os.path.exists(manifest_path):
        out("Nothing to do: no one-yes installation in %s." % home)
        return 1
    manifest = json.loads(_read_bytes(manifest_path).decode("utf-8"))
    hooks_path = manifest["hooks_path"]
    if os.path.exists(hooks_path):
        current = _read_bytes(hooks_path)
        if hashlib.sha256(current).hexdigest() == manifest["installed_sha256"] and not manifest.get("edited"):
            if manifest["existed"]:
                _write_atomic(hooks_path, _read_bytes(os.path.join(home, "hooks.json.orig")), manifest["mode"])
                out("Restored %s exactly as it was." % hooks_path)
            else:
                os.remove(hooks_path)
                out("Removed %s (it did not exist before)." % hooks_path)
        else:
            try:
                settings = _strip(json.loads(current.decode("utf-8")))
            except (ValueError, AttributeError, TypeError, KeyError) as error:
                out("Nothing changed: %s is no longer readable (%s). Fix it, or delete the one-yes entries "
                    "by hand, then run uninstall again." % (hooks_path, error))
                return 1
            _write_atomic(hooks_path, _dump(settings), os.stat(hooks_path).st_mode & 0o777)
            out("%s changed since install: removed only the one-yes hooks, kept the rest." % hooks_path)
    if manifest["created_codex_dir"]:
        try:
            os.rmdir(os.path.dirname(hooks_path))
        except OSError:
            pass
    shutil.rmtree(os.path.join(home, "lib"), ignore_errors=True)
    _forget_proof(home)
    names = ["install.json", "hooks.json.orig"] + ([] if keep_log else ["ledger.db", "ledger.db-journal"])
    for name in names:
        if os.path.exists(os.path.join(home, name)):
            os.remove(os.path.join(home, name))
    if manifest["created_home"]:
        try:
            os.rmdir(home)
        except OSError:
            out("Kept %s: it still holds files." % home)
    return 0


def doctor(out=print):
    """Check the files, then really run the installed hook on a harmless fake push."""
    home, problems = gate_home(), []
    hooks_path = os.path.join(codex_home(), "hooks.json")
    script = os.path.join(home, "lib", "one_yes", "hook.py")
    try:
        settings = json.loads(_read_bytes(hooks_path).decode("utf-8"))
        for event in EVENTS:
            if not any(_ours(g) for g in settings["hooks"].get(event, [])):
                problems.append("%s has no one-yes hook for %s" % (hooks_path, event))
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as error:
        problems.append("cannot read %s: %s" % (hooks_path, error))
    if not os.path.exists(script):
        problems.append("missing %s" % script)
    else:
        with tempfile.TemporaryDirectory() as scratch:
            event = {"tool_name": "Bash", "tool_input": {"command": "git push"}, "cwd": scratch,
                     "session_id": "doctor", "tool_use_id": "doctor"}
            result = subprocess.run([sys.executable, "-I", script, "pre", scratch],
                                    input=json.dumps(event).encode(), stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, timeout=25)
            if b'"deny"' not in result.stdout:
                problems.append("the installed hook did not hold a test push")
    here = os.path.realpath(os.getcwd())
    if here in (os.path.realpath(os.path.dirname(home)), os.path.realpath(home)):
        problems.append("you are in a folder that contains %s: an agent started here could write to it" % home)
    for temporary in ("/tmp", os.environ.get("TMPDIR")):
        if temporary and os.path.realpath(home).startswith(os.path.realpath(temporary) + os.sep):
            out("WARN  %s is in a temporary folder, which the Codex sandbox lets agents write to." % home)
            break
    if os.path.exists(os.path.join(home, "rules.json")):
        try:
            load_rules(home)
        except (OSError, ValueError) as error:
            problems.append("every call is blocked until this is fixed: %s" % error)
    if not problems:
        out("OK    hooks written, installed code holds a test push.")
    missing = [name for name, kind in EVENTS.items()
               if kind != "post" and not os.path.exists(os.path.join(home, "seen-" + kind))]
    if missing:
        problems.append("NOT PROVEN PROTECTED: no sign that Codex has run %s since install. In Codex: type "
                        "/hooks, trust the one-yes hooks, send a message, let it run ls, then run doctor again."
                        % " or ".join(missing))
    else:
        stamp = time.localtime(os.path.getmtime(os.path.join(home, "seen-pre")))
        out("OK    Codex ran the hooks, last tool call checked %s. If you change them or withdraw trust, "
            "check /hooks." % time.strftime("%Y-%m-%d %H:%M", stamp))
    for problem in problems:
        out("FAIL  " + problem)
    return 1 if problems else 0
