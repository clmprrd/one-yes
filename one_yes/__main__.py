import argparse
import os
import sqlite3
import sys
import time

from . import __version__
from .digest import printable
from .install import doctor, gate_home, install, uninstall
from .ledger import Ledger


def main(argv=None):
    parser = argparse.ArgumentParser(prog="one_yes", description="Your agent asks. You say yes once. It runs once.")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("install", help="show, back up and write the Codex hooks")
    p.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    p = sub.add_parser("uninstall", help="put the settings back as they were")
    p.add_argument("--keep-log", action="store_true")
    sub.add_parser("doctor", help="check the installation")
    p = sub.add_parser("log", help="what was held, approved and released")
    p.add_argument("-n", type=int, default=20)
    p = sub.add_parser("revoke", help="cancel waiting requests and unused approvals")
    p.add_argument("id", nargs="?", type=int)
    p.add_argument("--all", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "install":
        return install(args.yes)
    if args.command == "uninstall":
        return uninstall(args.keep_log)
    if args.command == "doctor":
        return doctor()
    if args.command == "revoke" and args.id is None and not args.all:
        parser.error("revoke needs an action id or --all")
    path = os.path.join(gate_home(), "ledger.db")
    if not os.path.exists(path):
        print("No action recorded yet.")
        return 0
    try:
        ledger = Ledger(path)
        if args.command == "log":
            for at, event, action, summary in ledger.history(args.n):
                first = printable((summary or "").split("\n")[0].strip())
                stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at))
                print("%s  %-9s %-4s %s" % (stamp, event, "#%d" % action if action else "", first))
        else:
            print("Revoked %d request(s)." % ledger.revoke(None if args.all else args.id))
        ledger.close()
    except sqlite3.Error as error:
        print("The ledger %s is damaged (%s). Held actions stay blocked. Move the file away to start a new one."
              % (path, error))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
