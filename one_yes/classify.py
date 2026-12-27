"""Decide whether a tool call passes, needs a yes, or is refused outright.

Verdicts:
  PASS   not an outward action that one-yes knows about
  ASK    needs a human yes (includes "cannot tell what this does")
  VAGUE  needs a yes, but the text is not literal enough to approve: rewrite it
  NEVER  touches the gate itself: no yes can unlock it
"""

import fnmatch
import glob
import json
import os
import re
from collections import namedtuple

Verdict = namedtuple("Verdict", "kind reason files")

PASS, ASK, VAGUE, NEVER = "pass", "ask", "vague", "never"
_RANK = {PASS: 0, ASK: 1, VAGUE: 2, NEVER: 3}

SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish", "pwsh", "powershell", "cmd"}
INTERPRETERS = re.compile(r"^(python|python\d(\.\d+)?|py|node|deno|ruby|perl|php)$")
WRAPPERS = {
    "sudo", "doas", "env", "command", "builtin", "exec", "nohup", "time", "nice", "timeout",
    "stdbuf", "setsid", "caffeinate", "xargs", "if", "then", "else", "elif", "while", "until",
    "do", "!", "{", "}", "npx", "bunx", "uvx", "pipx", "watch", "ionice", "arch", "xcrun",
    "coproc", "chronic", "unbuffer",
}
# "uv run x" runs x: the runner is looked through like a wrapper.
RUNNERS = {"uv": "run", "poetry": "run", "hatch": "run", "pdm": "run", "pipenv": "run", "bundle": "exec",
           "mise": "exec", "direnv": "exec"}
# Package managers that send the content of the folder they are run in.
PUBLISHERS = {"npm", "pnpm", "yarn", "bun", "cargo"}
# Flags of a wrapper whose value is the next word.
WRAPPER_VALUE_FLAGS = {
    "sudo": {"-u", "-g", "-h", "-p", "-C", "--user", "--group"},
    "stdbuf": {"-i", "-o", "-e"},
    "watch": {"-n", "--interval"},
    "ionice": {"-c", "-n"},
    "xcrun": {"--sdk"},
    "xargs": {"-n", "-I", "-P", "-L", "-d"},
    "nice": {"-n"},
    "env": {"-u", "-S"},
    "timeout": {"-s", "--signal", "-k", "--kill-after"},
}
# Sub-agent tools reach the hook as namespace + name, for example "multi_agent_v1wait_agent".
AGENT_NAMESPACES = ("multi_agent_v1", "collaboration")
SCRIPT_SUFFIX = re.compile(r"\.(sh|bash|zsh|py|js|mjs|cjs|ts|rb|pl|php|ps1)$", re.I)
# The ledger, the installed hooks and the Codex settings.
PROTECTED = re.compile(r"\.one-yes|\.codex(?![\w-])|ONE_YES_HOME|CODEX_HOME", re.I)
# Text that suggests a script or inline program reaches the outside world.
OUTWARD_TEXT = re.compile(
    r"""git['"\s,\[\]]+push|\bgh\s+(pr|issue|release|api|repo)\b|\b(npm|cargo|pnpm|yarn)['"\s,]+publish
    |\bsmtplib\b|\burllib\b|\bhttp\.client\b|\bhttpx\b|\baiohttp\b|\bftplib\b|\bimaplib\b|\bpoplib\b
    |\bxmlrpc\b|\bboto3\b|\bwebsockets?\.\w|\bsendgrid\b|\btwilio\b|\bslack_sdk\b|\bnodemailer\b
    |\bimport\s[\w\x20,.]*\b(requests|socket)\b|\bfrom\s+(requests|socket)[\w.]*\s+import\b
    |\brequests\.(get|post|put|patch|delete|head|request|Session)\b|\bsocket\.(socket|create_connection)\b
    |__import__\s*\(|\bimport\s+axios\b|\baxios\s*[.(]|require\(['"]axios['"]\)|\bfrom\s+['"]axios['"]
    |\bparamiko\b|\bfetch\s*\(|require\(['"](node:)?(https?|net)['"]\)|\bfrom\s+['"](node:)?(https?|net)['"]
    |\bNet::|\bcurl\b|\bwget\b|\bsendmail\b|\bb64decode\b|\bfromCharCode\b""",
    re.X,
)
# A program started from inside code: its literal command line is read like a shell command.
LAUNCH = re.compile(
    r"""(?:os\.system|os\.popen|subprocess\.\w+|execSync|execFileSync|spawnSync|execFile|spawn)\s*\(\s*
    (\[[^\]]*\]|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')""",
    re.X,
)
LITERAL = re.compile(r""""((?:[^"\\\n]|\\.)*)"|'((?:[^'\\\n]|\\.)*)'""")
PY_IMPORT = re.compile(r"(?:^|;)[ \t]*(?:from[ \t]+([\w.]+)[ \t]+import[ \t]+([\w \t,]+)|import[ \t]+([\w., \t]+))", re.M)
JS_IMPORT = re.compile(r"""(?:require\(|\bfrom|\bimport)\s*\(?\s*['"](\.{1,2}/[^'"\n]+)['"]""")
MAX_IMPORTS = 50
LOADER_VARIABLES = re.compile(r"^(PATH|GIT_\w+|LD_\w+|DYLD_\w+|BASH_ENV|ENV|NODE_OPTIONS|PYTHON\w*)\+?=")
# Everyday settings that do not change which code runs.
HARMLESS_VARIABLES = re.compile(
    r"""^((PYTHON(UNBUFFERED|DONTWRITEBYTECODE|HASHSEED|IOENCODING|UTF8)|GIT_(AUTHOR|COMMITTER)_\w+
    |GIT_(TERMINAL_PROMPT|OPTIONAL_LOCKS))=.*|GIT_PAGER=(cat)?|ENV=[\w-]*|PYTHONPATH=(\.|src|lib)
    |NODE_OPTIONS=--max[-_]old[-_]space[-_]size=\d+)$""",
    re.X,
)
MAX_SCRIPT = 1 << 20


def _v(kind, reason="", files=()):
    return Verdict(kind, reason, tuple(files))


OK = _v(PASS)


def _worst(a, b):
    files = a.files + tuple(f for f in b.files if f not in a.files)
    top = b if _RANK[b.kind] > _RANK[a.kind] else a
    return Verdict(top.kind, top.reason, files)


HEREDOC = re.compile(r"<<-?\s*\\?(['\"]?)([A-Za-z_][\w.-]*)\1")


def _substitution(command, start):
    """Return (inner text, end index) for $(...) or `...` starting at start."""
    if command[start] == "`":
        end = command.find("`", start + 1)
        if end < 0:
            raise ValueError("unbalanced backquote")
        return command[start + 1 : end], end + 1
    depth, i, quote = 0, start + 1, ""
    while i < len(command):
        c = command[i]
        if not quote and command.startswith("<<", i):  # quotes in a heredoc body are only text
            match = HEREDOC.match(command, i)
            end = match and re.compile(r"\n[ \t]*%s[ \t]*(?=\n)" % re.escape(match.group(2))).search(command, i)
            if end:
                i = end.end()
                continue
        if quote:
            if c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return command[start + 2 : i], i + 1
        i += 1
    raise ValueError("unbalanced substitution")


def tokenize(command):
    """Split shell text into simple commands.

    Returns (segments, substitutions, heredocs). A segment is (operator that
    preceded it, words). Raises ValueError on input it cannot read.
    """
    segments, subs, heredocs = [], [], []
    words, word, operator = [], None, ""
    pending = []  # heredocs waiting for the end of the line
    i, n = 0, len(command)

    def add(text):
        nonlocal word
        word = (word or "") + text

    def end_word():
        nonlocal word
        if word is not None:
            words.append(word)
        word = None

    def end_segment(next_operator):
        nonlocal words, operator
        end_word()
        if words:
            segments.append((operator, words))
        words, operator = [], next_operator

    while i < n:
        c = command[i]
        if c == "'":
            end = command.find("'", i + 1)
            if end < 0:
                raise ValueError("unbalanced quote")
            add(command[i + 1 : end])
            i = end + 1
        elif c == '"':
            add("")
            i += 1
            while i < n and command[i] != '"':
                if command[i] == "\\" and i + 1 < n:
                    add(command[i + 1])
                    i += 2
                elif command[i] == "`" or command.startswith("$(", i):
                    inner, end = _substitution(command, i)
                    subs.append(inner)
                    add(command[i:end])
                    i = end
                else:
                    add(command[i])
                    i += 1
            if i >= n:
                raise ValueError("unbalanced quote")
            i += 1
        elif c == "\\":
            if i + 1 < n and command[i + 1] != "\n":
                add(command[i + 1])
            i += 2
        elif c == "`" or command.startswith("$(", i):
            inner, end = _substitution(command, i)
            subs.append(inner)
            add(command[i:end])
            i = end
        elif c == "#" and word is None:
            end = command.find("\n", i)
            i = n if end < 0 else end
        elif command.startswith("<<", i) and not command.startswith("<<<", i):
            match = HEREDOC.match(command, i)
            if not match:  # a shift such as 1<<3
                add("<<")
                i += 2
                continue
            end_word()
            quoted = bool(match.group(1)) or "\\" in match.group(0)
            pending.append((match.group(2), len(segments), quoted))
            i = match.end()
        elif c == "\n":
            end_segment(";")
            i += 1
            for delimiter, owner, quoted in pending:
                body, closed = [], False
                while i < n:
                    end = command.find("\n", i)
                    end = n if end < 0 else end
                    line = command[i:end]
                    i = end + 1
                    if line.strip() == delimiter:
                        closed = True
                        break
                    body.append(line)
                if not closed:  # otherwise the following commands would be hidden as text
                    raise ValueError("unterminated heredoc")
                text = "\n".join(body)
                heredocs.append((owner, text))
                if not quoted:  # the shell runs $(...) inside an unquoted heredoc
                    for found in re.finditer(r"(?<!\\)(\$\(|`)", text):
                        try:
                            subs.append(_substitution(text, found.start())[0])
                        except ValueError:
                            pass
            pending = []
        elif c in " \t\r":
            end_word()
            i += 1
        elif c == "&" and (command.startswith("&>", i) or (i and command[i - 1] in "<>")):
            add(c)
            i += 1
        elif c in ";|&()":
            op = command[i : i + 2] if command[i : i + 2] in ("&&", "||", ";;", "|&") else c
            end_segment(op)
            i += len(op)
        elif c in "<>":
            if word is not None and word.isdigit():
                word = None
            end_word()
            end = i
            while end < n and command[end] in "<>&":
                end += 1
            words.append(command[i:end])
            i = end
        else:
            add(c)
            i += 1
    end_segment("")
    return segments, subs, heredocs


def _resolve(word, cwd):
    return os.path.normpath(os.path.join(cwd, os.path.expanduser(word)))


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _referenced_files(words, cwd):
    """Existing files named by the action: their content becomes part of it."""
    found = []
    for word in words:
        candidates = [word]
        if "=" in word:
            candidates.append(word.split("=", 1)[1])
        if re.match(r"^-[A-Za-z].", word):
            candidates.append(word[2:])  # curl -d@body.json
        candidates += [c.split(";")[0] for c in candidates if ";" in c]  # curl -F f=@x;type=y
        candidates += [c[1:] for c in candidates if c.startswith(("@", "<"))]
        for candidate in candidates:
            if candidate and len(candidate) < 1024 and "\0" not in candidate and "\n" not in candidate:
                path = _resolve(candidate, cwd)
                matches = [path]
                if not os.path.exists(path) and re.search(r"[*?\[]", candidate) and "**" not in candidate:
                    matches = sorted(glob.glob(path))[:500]  # scp dist/* host:
                found += [p for p in matches if os.path.isfile(p) and p not in found]
    return found


def _names_gate(word):
    """Does this word of a command point at the ledger, the hooks or the Codex settings?"""
    if PROTECTED.search(word):
        return True
    if len(word) > 512 or any(c.isspace() for c in word):
        return False
    return any(
        part.startswith(".") and len(part) > 2 and re.search(r"[*?\[]", part)
        and (fnmatch.fnmatch(".codex", part) or fnmatch.fnmatch(".one-yes", part))
        for part in re.split(r"[/\\]", word)
    )


def _gate_words(words):
    """Words that are checked for the gate: a commit message or a comment body only talks about it."""
    program = os.path.basename(words[0]) if words else ""
    skip = False
    for word in words:
        if skip:
            skip = False
            continue
        if program in ("git", "gh"):
            option = r"-[a-z]*m" if program == "git" else r"-[btn]"
            if re.match(r"^(%s|--(message|body|title|notes))$" % option, word):
                skip = True
            elif re.match(r"^--(message|body|title|notes)=", word):
                continue
        yield word


def _imports(path, text, folder):
    """Files of the same project that this code loads."""
    names = []
    if JS_IMPORT.search(text) and not path.endswith(".py"):
        for target in JS_IMPORT.findall(text):
            names += [target + suffix for suffix in ("", ".js", ".mjs", ".cjs", ".ts", "/index.js")]
    for source, members, plain in PY_IMPORT.findall(text):
        modules = [source] if source else [p.split()[0] for p in plain.split(",") if p.split()]
        if source:
            modules += [source.rstrip(".") + "." + m.split()[0] for m in members.split(",") if m.split()]
        for module in modules:
            relative = module.lstrip(".").replace(".", "/")
            if relative:
                names += [relative + ".py", relative + "/__init__.py"]
    found = [os.path.normpath(os.path.join(folder, name)) for name in names]
    return [p for p in found if os.path.isfile(p)]


class Classifier:
    def __init__(self, rules):
        self.rules = rules

    # -- entry point -------------------------------------------------------

    def classify(self, tool_name, tool_input, cwd):
        if tool_name == "Bash":
            command = tool_input.get("command") if isinstance(tool_input, dict) else None
            if not isinstance(command, str):
                return _v(VAGUE, "shell call without a readable command")
            return self.shell(command, cwd, 0)
        if tool_name == "apply_patch":
            return self.patch(tool_input)
        if tool_name.startswith("mcp__"):
            return self.tool(tool_name.split("__")[-1], tool_input, cwd, tool_name)
        for namespace in AGENT_NAMESPACES:
            if tool_name.startswith(namespace):
                tool_name = tool_name[len(namespace) :].lstrip("_.")
        if tool_name in self.rules["safe_tools"]:
            return OK
        return self.tool(tool_name, tool_input, cwd, tool_name)

    def patch(self, tool_input):
        command = tool_input.get("command") if isinstance(tool_input, dict) else None
        if not isinstance(command, str):
            return _v(VAGUE, "unreadable patch")
        verdict = OK
        for path in re.findall(r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$", command, re.M):
            path = path.strip().replace("\\", "/")
            if PROTECTED.search(path):
                return _v(NEVER, "edits the gate or the Codex settings")
            if re.search(r"(^|/)\.git/", path):
                verdict = _v(ASK, "edits git internals (hooks or config run code later)")
        return verdict

    def tool(self, short_name, tool_input, cwd, full_name):
        if not self._writes(short_name):
            return OK
        values = list(_strings(tool_input))
        # A path to the gate can never be approved. Text that only mentions it is shown and held.
        if any(PROTECTED.search(v) and (v.startswith(("/", "~", ".", "$")) and "\n" not in v
                                        or not any(c.isspace() for c in v)) for v in values):
            return _v(NEVER, "writes about the gate or the Codex settings")
        files = _referenced_files(values, cwd)
        return _v(ASK, "tool that may change or send something: " + full_name, files)

    def _writes(self, name):
        parts = [p.lower() for p in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", name)]
        # get_post or list_shares read; search_and_delete does not.
        if parts and parts[0] in self.rules["read_verbs"] and not {"and", "or", "then"} & set(parts):
            return False
        if any(part in self.rules["write_words"] for part in parts):
            return True
        # Unknown names count as writing.
        return not any(part in self.rules["read_verbs"] for part in parts[:2])

    # -- shell -------------------------------------------------------------

    def shell(self, command, cwd, depth):
        if depth > 4:
            return _v(VAGUE, "commands nested too deeply to read")
        gate = _v(NEVER, "refers to the gate or the Codex settings")
        try:
            segments, subs, heredocs = tokenize(command)
        except ValueError as error:
            return gate if PROTECTED.search(command) else _v(VAGUE, "cannot parse this command (%s)" % error)
        if any(_names_gate(word) for _, words in segments for word in _gate_words(words)):
            return gate
        verdict, named, moved = OK, [], False
        for inner in subs:
            verdict = _worst(verdict, self.shell(inner, cwd, depth + 1))
        written = set()  # files this same command writes before using them
        for index, (operator, words) in enumerate(segments):
            bodies = [body for owner, body in heredocs if owner == index]
            found = self.segment(words, cwd, depth, operator, bodies)
            if written and any(_resolve(w, cwd) in written for w in words[:3]):
                found = _worst(found, _v(ASK, "runs or reads a file written earlier in the same command"))
            targets = [words[i + 1] for i, w in enumerate(words[:-1]) if re.match(r"^&?>>?$", w)]
            program = os.path.basename(words[0])
            if program == "tee":
                targets += [w for w in words[1:] if not w.startswith("-")]
            elif program in ("cp", "mv", "ln", "install", "chmod") and len(words) > 2:
                targets.append(words[-1])
            written.update(_resolve(t, cwd) for t in targets)
            if any(re.search(r"(^|/)\.git/(hooks/|config$)", t) for t in targets):
                found = _worst(found, _v(ASK, "edits git internals (hooks or config run code later)"))
            if any(re.search(r"/dev/(tcp|udp)/", w) for w in words):
                found = _worst(found, _v(ASK, "opens a network connection from the shell"))
            if program == "git":
                if found.reason == "git push" and moved:
                    found = _v(VAGUE, "commits and pushes in one line, so what would be pushed is not known "
                               "yet: run them one at a time", found.files)
                moved = moved or bool({"commit", "merge", "rebase", "reset", "cherry-pick", "revert", "am",
                                       "pull", "checkout", "switch"} & set(words[1:4]))
            named += [p for p in _referenced_files(words, cwd) if p not in named]
            if words[0] in ("cd", "pushd") and len(words) > 1:
                cwd = _resolve(words[-1], cwd)
            if found.kind == ASK and any("$" in w or "`" in w for w in words):
                found = _v(VAGUE, found.reason + "; it uses variables or substitutions", found.files)
            verdict = _worst(verdict, found)
        if verdict.kind == ASK:  # "cat body.md | gh ... -F -": the file is named in another part
            verdict = Verdict(ASK, verdict.reason, verdict.files + tuple(p for p in named if p not in verdict.files))
        return verdict

    def segment(self, words, cwd, depth, operator, bodies):
        clean, skip = [], False
        for word in words:  # drop redirections
            if skip:
                skip = False
            elif re.match(r"^&?[<>]+&?$", word):
                skip = True
            else:
                clean.append(word)
        xargs = False
        while clean:  # drop assignments and wrappers to reach the real program
            head = clean[0]
            if re.match(r"^[A-Za-z_]\w*\+?=", head):
                if LOADER_VARIABLES.match(head) and not HARMLESS_VARIABLES.match(head):
                    return _v(ASK, "changes how programs are found or loaded: " + head.split("=")[0])
                clean.pop(0)
            elif os.path.basename(head) in WRAPPERS:
                wrapper = os.path.basename(clean.pop(0))
                xargs = xargs or wrapper == "xargs"
                while clean and (clean[0].startswith("-") or re.match(r"^\d+[smhd]?$", clean[0])):
                    flag = clean.pop(0)
                    if flag in WRAPPER_VALUE_FLAGS.get(wrapper, ()) and clean:
                        value = clean.pop(0)
                        if wrapper == "env" and flag == "-S":
                            return self.shell(value, cwd, depth + 1)
                if wrapper == "watch" and clean and " " in clean[0]:
                    return self.shell(" ".join(clean), cwd, depth + 1)
            elif head == "flock" or (head in RUNNERS and clean[1:2] == [RUNNERS[head]]):
                clean = clean[1 if head == "flock" else 2 :]
                while clean and clean[0].startswith("-"):
                    clean.pop(0)
                if head == "flock":
                    clean = clean[1:]  # the lock file
                elif clean and SCRIPT_SUFFIX.search(clean[0]):
                    return self.script(clean[0], cwd, depth, shell=clean[0].endswith(".sh"))
            else:
                break
        if not clean:
            return OK
        head, args = clean[0], clean[1:]
        if "$" in head or "`" in head or (head not in ("[", "[[") and re.search(r"[*?\[]|\{.*(,|\.\.).*\}", head)):
            return _v(VAGUE, "the program name is computed, not written")
        name = os.path.basename(head.replace("\\", "/")).lower()
        name = re.sub(r"\.(exe|cmd|bat)$", "", name)
        files = _referenced_files(words, cwd)

        def ask(reason):
            return _v(ASK, reason, files)

        if name in ("codex", "one-yes", "one_yes") or args[:2] == ["-m", "one_yes"]:
            if args in (["--version"], ["--help"]):
                return OK
            return _v(NEVER, "drives Codex or the gate from inside the agent")
        if xargs and (name in ("git", "gh", "curl", "wget") or name in self.rules["ask_subcommands"]) and not any(
            not a.startswith(("-", "{")) for a in args
        ):
            return ask("xargs gives %s its command at run time" % name)
        if name == "trap":
            return self.shell(args[0], cwd, depth + 1) if args and not args[0].startswith("-") else OK
        if name == "alias" or name == "function":
            return ask("redefines a command name (%s)" % name)
        if name == "eval":
            return _worst(ask("builds a command at run time (eval)"), self.shell(" ".join(args), cwd, depth + 1))
        if name in ("source", "."):
            if args:
                return self.script(args[0], cwd, depth, shell=True)
            return ask("runs commands produced at run time") if "<" in words else OK
        if name in SHELLS:
            return self.run_shell(args, cwd, depth, operator, bodies, ask)
        if INTERPRETERS.match(name):
            return self.run_code(args, cwd, depth, operator, bodies, ask)
        if name == "git":
            return self.git(args, ask)
        if name == "gh":
            return self.gh(args, ask)
        if name in ("curl", "wget"):
            return self.http(name, args, ask)
        if name == "rsync":
            return ask("copies to a remote host") if any(re.match(r"^[^/]+:", a) for a in args) else OK
        if name == "find":
            verdict = OK
            for i, word in enumerate(args):
                if word in ("-exec", "-execdir", "-ok", "-okdir"):
                    verdict = _worst(verdict, self.segment(args[i + 1 :], cwd, depth + 1, "", []))
            return verdict
        if name == "make":
            return self.script("Makefile", cwd, depth, shell=False)
        if name in ("npm", "pnpm", "yarn", "bun"):
            found = self.package_script(name, args, cwd, depth)
            if found is not None:
                return found
        if name in PUBLISHERS and "publish" in args:
            return _v(ASK, name + " publish", files + [cwd] + [
                _resolve(a, cwd) for a in args if not a.startswith("-") and os.path.isdir(_resolve(a, cwd))])
        if name in self.rules["ask_commands"]:
            return ask("%s can act outside this machine or later in time" % name)
        for word in args:
            if word in self.rules["ask_subcommands"].get(name, ()):
                return ask("%s %s" % (name, word))
        if "/" in head or "\\" in head:
            if head.startswith(("./", "../")) and not os.path.isfile(_resolve(head, cwd)):
                return ask("runs a file that does not exist yet: " + head)
            # A text file run directly without an interpreter line is run by the shell.
            return self.script(head, cwd, depth, shell=self.no_shebang(_resolve(head, cwd)))
        return OK

    def no_shebang(self, path):
        try:
            with open(path, "rb") as handle:
                return handle.read(2) != b"#!"
        except OSError:
            return False

    def package_script(self, name, args, cwd, depth):
        """What "npm test", "npm run x" or "yarn x" really runs, or None if it is not a script."""
        words = [a for a in args if not a.startswith("-")]
        if not words:
            return None
        explicit = words[0] in ("run", "run-script")
        if explicit:
            words = words[1:]
        aliases = {"t": "test"}
        script = aliases.get(words[0], words[0]) if words else ""
        if not explicit and script not in ("test", "start", "stop", "restart") and name == "npm":
            return None
        path = os.path.join(cwd, "package.json")
        if not os.path.isfile(path):
            return None
        try:
            with open(path, encoding="utf-8-sig") as handle:
                scripts = json.load(handle).get("scripts") or {}
            commands = [scripts[n] for n in ("pre" + script, script, "post" + script) if n in scripts]
        except (OSError, ValueError, AttributeError, TypeError):
            return _v(ASK, "package.json cannot be read", [path])
        if not commands:
            return OK if explicit or script == "test" else None
        verdict = OK
        for command in commands:
            verdict = _worst(verdict, self.shell(str(command), cwd, depth + 1))
        if verdict.kind == PASS:
            return OK
        kind = NEVER if verdict.kind == NEVER else ASK
        return _v(kind, "package.json script %s: %s" % (script, verdict.reason), (path,) + verdict.files)

    def code(self, path, text, folder, depth):
        """Code, and the project files it loads: (does it reach outside, files)."""
        files, queue, outward = [], [(path, text, folder)], False
        while queue:
            current, body, base = queue.pop()
            if OUTWARD_TEXT.search(body) or (current and PROTECTED.search(body)):
                outward = True
            for launch in LAUNCH.findall(body):
                line = " ".join(a or b for a, b in LITERAL.findall(launch))
                if line and self.shell(line, base, depth + 1).kind != PASS:
                    outward = True
            for found in _imports(current, body, base):
                if found != path and found not in files and len(files) < MAX_IMPORTS:
                    try:
                        with open(found, "rb") as handle:
                            queue.append((found, handle.read(MAX_SCRIPT).decode("utf-8", "replace"),
                                          os.path.dirname(found)))
                        files.append(found)
                    except OSError:
                        outward = True
        return outward, files

    def run_shell(self, args, cwd, depth, operator, bodies, ask):
        for i, word in enumerate(args):
            if word.lower() in ("-encodedcommand", "-enc"):
                return _v(VAGUE, "encoded command")
            is_command_flag = re.match(r"^-[a-z]*c$", word) or word.lower() in ("/c", "-command")
            if is_command_flag and i + 1 < len(args):
                if args[i + 1] == "--" and i + 2 < len(args):
                    return self.shell(args[i + 2], cwd, depth + 1)
                return self.shell(args[i + 1], cwd, depth + 1)
        scripts = [a for a in args if not a.startswith("-")]
        if scripts:
            return self.script(scripts[0], cwd, depth, shell=True)
        if bodies:
            verdict = OK
            for body in bodies:
                verdict = _worst(verdict, self.shell(body, cwd, depth + 1))
            return verdict
        if operator.startswith("|"):
            return _v(VAGUE, "pipes text into a shell")
        if args and all(a in ("--version", "--help") for a in args):
            return OK
        return ask("opens a shell whose later input is not checked")

    def run_code(self, args, cwd, depth, operator, bodies, ask):
        def inline(text):
            outward, files = self.code("", text, cwd, depth)
            if outward:
                return _v(ASK, "inline code that can reach outside", files)
            return OK

        if args[:1] in (["publish"], ["eval"]):  # deno
            return ask("publishes a package") if args[0] == "publish" else inline(" ".join(args[1:]))
        for i, word in enumerate(args):
            option = re.match(r"^-[BEIOPSsuv]*m([\w.]*)$", word)  # -m x, -mx, -Imx
            if option and (option.group(1) or i + 1 < len(args)):
                module = option.group(1) or args[i + 1]
                if module in ("twine", "smtplib", "ftplib"):
                    return ask("python -m " + module)
                return OK
            if re.match(r"^(-[A-Za-z]*[cepr]|--eval|--print)$", word) and i + 1 < len(args):
                found = inline(args[i + 1])
                if found.kind != PASS or word != "-r":
                    return found
            if not word.startswith("-"):
                if os.path.isfile(_resolve(word, cwd)):
                    return self.script(word, cwd, depth, shell=False)
                if SCRIPT_SUFFIX.search(word):
                    return ask("runs a script that does not exist yet: " + word)
        if any(not a.startswith("-") for a in args):
            return OK
        if args and all(a in ("-V", "--version", "-h", "--help", "-v") for a in args):
            return OK
        if bodies:
            if any(PROTECTED.search(b) for b in bodies):
                return _v(NEVER, "refers to the gate or the Codex settings")
            found = OK
            for body in bodies:
                found = _worst(found, inline(body))
            return found
        if operator.startswith("|"):
            return _v(VAGUE, "pipes text into an interpreter")
        return ask("opens an interpreter whose later input is not checked")

    def script(self, target, cwd, depth, shell):
        """Read a script the command is about to run."""
        path = _resolve(target, cwd)
        if not os.path.isfile(path):
            return _v(ASK, "runs a file that cannot be read: " + target) if shell else OK
        try:
            if os.path.getsize(path) > MAX_SCRIPT:
                with open(path, "rb") as handle:
                    if b"\0" in handle.read(4096):
                        return OK  # a compiled program
                return _v(ASK, "script too large to read", [path])
            with open(path, "rb") as handle:
                data = handle.read()
        except OSError:
            return _v(ASK, "runs a file that cannot be read: " + target)
        if b"\0" in data:
            return OK
        text = data.decode("utf-8", "replace")
        if shell or re.match(r"^#!.*\b(ba|z|da|k)?sh\b", text):
            inner = self.shell(text, cwd, depth + 1)
            if inner.kind != PASS:
                return _v(ASK, "script %s: %s" % (target, inner.reason), (path,) + inner.files)
            return OK
        if os.path.basename(path) == "Makefile":
            outward, files = bool(OUTWARD_TEXT.search(text) or PROTECTED.search(text)), []
        else:
            outward, files = self.code(path, text, os.path.dirname(path), depth)
        if outward:
            return _v(ASK, "%s can reach outside" % os.path.basename(path), [path] + files)
        return OK

    def git(self, args, ask):
        i = 0
        while i < len(args) and args[i].startswith("-"):
            if args[i] == "-c" or args[i].startswith("--config-env") or args[i].startswith("--exec-path="):
                return ask("git with a one-off setting")
            if args[i] in ("-C", "--git-dir", "--work-tree", "--namespace"):
                i += 1
            i += 1
        if i >= len(args):
            return OK
        sub, rest = args[i], args[i + 1 :]
        if sub == "config":
            reads = {"--get", "--get-all", "--list", "-l", "--get-regexp", "get", "list"}
            return OK if reads & set(rest) else ask("changes git settings (aliases, remotes, hooks)")
        if sub == "remote":
            changing = ("add", "set-url", "rename", "remove", "rm")
            return ask("changes git remotes") if rest[:1] and rest[0] in changing else OK
        if sub == "submodule" and rest[:1] in ([], ["status"], ["update"], ["init"]):
            return OK
        if sub not in self.rules["safe_git"]:
            return ask("git " + sub)  # includes push, send-email and every alias
        if sub in ("rebase", "clone", "fetch", "pull", "ls-remote") and any(
            a.startswith(("-x", "--exec", "--upload-pack", "--receive-pack")) for a in rest
        ):
            return ask("git %s runs a given program" % sub)
        if (sub == "bisect" and rest[:1] == ["run"]) or (
            sub == "grep" and any(a.startswith(("-O", "--open-files-in-pager")) for a in rest)
        ):
            return ask("git %s runs a given program" % sub)
        return OK

    def gh(self, args, ask):
        words, skip = [], False
        for word in args:
            if skip:
                skip = False
            elif word in ("-R", "--repo", "--hostname"):
                skip = True
            elif not word.startswith("-"):
                words.append(word)
        if not words:
            return OK
        for allowed in self.rules["safe_gh"]:
            parts = allowed.split()
            if words[: len(parts)] == parts:
                return OK
        return ask("gh " + " ".join(words[:2]))

    def http(self, name, args, ask):
        sends = re.compile(
            r"^(-[a-zA-Z]*[dFTXKQ]|--data|--form|--upload-file|--request|--json|--post|--method|--body|--config"
            r"|--quote|--mail-)"
        )
        if any(sends.match(a) for a in args):
            return ask("%s sends data or uses a non-GET request" % name)
        return OK
