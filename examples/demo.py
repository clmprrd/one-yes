"""Replayable demo: the real hook, a real (harmless) command, a throwaway folder.

    python3 examples/demo.py

Nothing is installed, nothing is sent. The "send" writes one line to a file,
so you can count how many times it really ran.
"""

import json
import os
import subprocess
import sys
import tempfile

HOOK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "one_yes", "hook.py")
SEND = "python send_report.py"

with tempfile.TemporaryDirectory() as scratch:
    project = os.path.realpath(os.path.join(scratch, "project"))
    gate = os.path.join(scratch, "gate")
    os.makedirs(project)
    with open(os.path.join(project, "send_report.py"), "w") as handle:
        handle.write('import smtplib  # a real script would mail; this one only writes a line\n'
                     'open("outbox.txt", "a").write("sent\\n")\n')

    def hook(kind, **event):
        event.update(session_id="demo", cwd=project)
        result = subprocess.run([sys.executable, "-I", HOOK, kind, gate], input=json.dumps(event).encode(),
                                stdout=subprocess.PIPE, check=True)
        return json.loads(result.stdout or b"{}")

    def sent():
        path = os.path.join(project, "outbox.txt")
        if not os.path.exists(path):
            return 0
        with open(path) as handle:
            return len(handle.readlines())

    def agent_runs(number):
        call = dict(tool_name="Bash", tool_input={"command": SEND}, tool_use_id="call-%d" % number)
        answer = hook("pre", **call)
        print("agent> %s" % SEND)
        denied = answer.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"
        if denied:
            print(answer["systemMessage"].replace(project, "<project>"))
        else:
            print(answer["systemMessage"])
            subprocess.run([sys.executable, "send_report.py"], cwd=project, check=True)
            hook("post", tool_response="ok", **call)
        print("       [messages really sent: %d]\n" % sent())
        return answer.get("systemMessage", "")

    shown = agent_runs(1)
    yes = "yes " + shown.split("reply exactly:  yes ")[1].split()[0]
    print("you>   %s" % yes)
    print(hook("prompt", prompt=yes)["systemMessage"] + "\n")
    agent_runs(2)
    agent_runs(3)
