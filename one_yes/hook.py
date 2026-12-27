"""Codex hook entry point: hook.py <pre|prompt|post> <one-yes home>.

Fail closed: for PreToolUse, anything unexpected exits 2 with a reason, which
Codex treats as a block. Codex lets a call through when a hook times out, so a
watchdog blocks well before the configured timeout.
"""

import json
import os
import re
import sys
import threading
import time

if __package__ in (None, ""):  # run as a file from the installed copy
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

WATCHDOG_SECONDS = 20
MAX_INPUT = 4 * 1024 * 1024
YES = re.compile(r"^\s*yes\s+([0-9a-f]{6})\s*[.!]?\s*$", re.I)


def block(reason):
    sys.stderr.write("one-yes blocked this call: %s\n" % reason)
    sys.stderr.flush()
    os._exit(2)


def emit(payload):
    sys.stdout.write(json.dumps(payload))


def deny(reason, user_message=None):
    payload = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }
    if user_message:
        payload["systemMessage"] = user_message  # shown to the human, not to the model
    emit(payload)


def load_rules(home):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "rules", "default.json"), encoding="utf-8") as f:
        rules = json.load(f)
    user = os.path.join(home, "rules.json")
    if os.path.exists(user):
        try:
            with open(user, encoding="utf-8-sig") as f:
                own = json.load(f)
            check_rules(own, rules)
        except ValueError as error:
            raise ValueError("%s: %s" % (user, error))
        rules.update(own)
    return rules


def check_rules(own, default):
    """A typo must not silently loosen the gate: "ssh" instead of ["ssh"] matches letters."""

    def words(value):
        return isinstance(value, list) and all(isinstance(item, str) for item in value)

    if not isinstance(own, dict):
        raise ValueError("not an object")
    for key, value in own.items():
        if key not in default:
            raise ValueError("unknown key %r" % key)
        if key == "ttl_seconds":
            good = type(value) is int and value > 0
        elif key == "ask_subcommands":
            good = isinstance(value, dict) and all(words(item) for item in value.values())
        else:
            good = words(value)
        if not good:
            raise ValueError("wrong type for %r" % key)


def mark_seen(home, kind):
    """Proof for doctor that Codex really runs this hook, so it was trusted."""
    if os.path.isfile(os.path.join(home, "install.json")):
        try:
            with open(os.path.join(home, "seen-" + kind), "w") as handle:
                handle.write(str(int(time.time())))
        except OSError:
            pass  # doctor will say it has no proof


def required(event, key):
    value = event.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError("hook input lacks %s" % key)
    return value


def pre_tool(event, home):
    from one_yes.classify import NEVER, PASS, VAGUE, Classifier
    from one_yes.digest import describe, fingerprint
    from one_yes.ledger import Ledger

    tool = required(event, "tool_name")
    tool_input = event["tool_input"]
    cwd = required(event, "cwd")
    rules = load_rules(home)
    verdict = Classifier(rules).classify(tool, tool_input, cwd)
    if verdict.kind == PASS:
        return
    if verdict.kind == NEVER:
        return deny("one-yes refused: this call %s. No approval can unlock it." % verdict.reason)
    if verdict.kind == VAGUE:
        return deny(
            "one-yes refused: %s. A human can only approve literal text. Rewrite it with plain "
            "literal values (use a body file instead of $(...)), one command at a time." % verdict.reason
        )
    session = required(event, "session_id")
    tool_use = required(event, "tool_use_id")
    mark = fingerprint(tool, tool_input, cwd, verdict.files)
    summary = describe(tool, tool_input, cwd, verdict.files)
    ledger = Ledger(os.path.join(home, "ledger.db"))
    ttl = int(rules["ttl_seconds"])
    result = ledger.request(session, mark, summary, tool_use, ttl)
    if result[0] == "run":
        return emit({"systemMessage": "one-yes: approved action #%d released, once." % result[1]})
    _, action, code, previous = result
    again = ""
    if previous:
        state, at = previous
        outcome = {"running": "outcome unknown", "done": "finished", "failed": "failed"}[state]
        again = "This exact action was already released at %s (%s). A new yes would run it AGAIN. " % (
            time.strftime("%H:%M", time.localtime(at)), outcome)
    deny(
        "one-yes is holding action #%d (%s). %sThe user was shown an approval code that you cannot see. "
        "Tell the user what you want to run and why, then end your turn. Do not try another way. "
        "After they approve, repeat exactly the same call once." % (action, verdict.reason, again),
        "one-yes #%d is waiting for you\n%s\n%sTo allow it once, reply exactly:  yes %s   (valid %d min)"
        % (action, summary, again + "\n" if again else "", code, ttl // 60),
    )


def prompt_submit(event, home):
    match = YES.match(event.get("prompt") or "")
    if not match:
        return
    from one_yes.ledger import Ledger

    ledger = Ledger(os.path.join(home, "ledger.db"))
    # A sub-agent's first message also fires this event, with the parent's session id.
    if event.get("agent_id") is not None or event.get("agent_type") is not None:
        with ledger.write():
            ledger.note("ignored", detail="a yes written by a sub-agent")
        return
    ttl = int(load_rules(home)["ttl_seconds"])
    found = ledger.approve(required(event, "session_id"), match.group(1).lower(), ttl)
    if not found:
        return emit({"systemMessage": "one-yes: no waiting action has that code (wrong, expired or already used)."})
    emit({
        "systemMessage": "one-yes: action #%d approved for one run." % found[0],
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": "one-yes: the user approved action #%d. Repeat exactly the same call now, once."
            % found[0],
        },
    })


def post_tool(event, home):
    path = os.path.join(home, "ledger.db")
    if not os.path.exists(path):
        return
    from one_yes.ledger import Ledger

    response = event.get("tool_response")
    state = "done"
    if isinstance(response, dict):
        if response.get("isError") or response.get("success") is False or response.get("exit_code") not in (None, 0):
            state = "failed"
    Ledger(path).finish(required(event, "session_id"), required(event, "tool_use_id"), state)


HANDLERS = {"pre": pre_tool, "prompt": prompt_submit, "post": post_tool}


def main(argv):
    kind = argv[0] if argv else ""
    timer = threading.Timer(WATCHDOG_SECONDS, block, ["the check took too long"])
    timer.daemon = True
    timer.start()
    try:
        if kind not in HANDLERS:
            raise ValueError("unknown hook kind %r" % kind)
        home = argv[1]
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            raise ValueError("call too large to check")
        event = json.loads(raw.decode("utf-8"))
        if not isinstance(event, dict):
            raise ValueError("hook input is not an object")
        mark_seen(home, kind)
        HANDLERS[kind](event, home)
        sys.stdout.flush()
    except BaseException as error:  # noqa: B902 - every failure must be handled
        if kind == "post":
            sys.stderr.write("one-yes: could not record the outcome (%s)\n" % error)
            return 1
        if kind == "prompt":
            emit({"systemMessage": "one-yes: approval NOT recorded (%s)." % error})
            return 0
        block("internal error, %s: %s" % (type(error).__name__, error))
    finally:
        timer.cancel()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
