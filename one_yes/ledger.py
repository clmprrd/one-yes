"""SQLite ledger. Every state change happens inside one write transaction."""

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS actions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session TEXT NOT NULL,
  fingerprint TEXT NOT NULL,
  summary TEXT NOT NULL,
  salt BLOB NOT NULL,
  code_hash BLOB NOT NULL,
  state TEXT NOT NULL,          -- pending, approved, running, done, failed, revoked
  created REAL NOT NULL,
  expires REAL NOT NULL,
  tool_use TEXT
);
CREATE INDEX IF NOT EXISTS actions_lookup ON actions(session, fingerprint);
CREATE TABLE IF NOT EXISTS events(at REAL NOT NULL, event TEXT NOT NULL, action INTEGER, detail TEXT);
"""
CODE_LENGTH = 6
ITERATIONS = 100_000  # slows down anyone who reads the ledger and tries to guess a code


def _hash(code, salt):
    return hashlib.pbkdf2_hmac("sha256", code.encode(), salt, ITERATIONS)


class Ledger:
    def __init__(self, path, clock=time.time):
        self.clock = clock
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=10, isolation_level=None)
        with self.write():
            for statement in SCHEMA.split(";\n"):
                if statement.strip():
                    self.db.execute(statement)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass

    def close(self):
        self.db.close()

    @contextmanager
    def write(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def note(self, event, action=None, detail=""):
        self.db.execute("INSERT INTO events VALUES(?,?,?,?)", (self.clock(), event, action, detail))

    def request(self, session, fingerprint, summary, tool_use, ttl):
        """Consume a waiting yes, otherwise issue a new code.

        Returns ("run", id) or ("ask", id, code, previous) where previous is
        None or (state, time) of an earlier release of the same action.
        """
        code = secrets.token_hex(CODE_LENGTH // 2)
        salt = secrets.token_bytes(16)
        code_hash = _hash(code, salt)  # outside the transaction: it is slow on purpose
        with self.write():
            now = self.clock()
            row = self.db.execute(
                "SELECT id FROM actions WHERE session=? AND fingerprint=? AND state='approved'"
                " AND expires>? ORDER BY id LIMIT 1",
                (session, fingerprint, now),
            ).fetchone()
            if row:
                self.db.execute("UPDATE actions SET state='running', tool_use=? WHERE id=?", (tool_use, row[0]))
                self.note("released", row[0])
                return ("run", row[0])
            previous = self.db.execute(
                "SELECT state, created FROM actions WHERE session=? AND fingerprint=?"
                " AND state IN ('running','done','failed') ORDER BY id DESC LIMIT 1",
                (session, fingerprint),
            ).fetchone()
            cursor = self.db.execute(
                "INSERT INTO actions(session,fingerprint,summary,salt,code_hash,state,created,expires)"
                " VALUES(?,?,?,?,?,'pending',?,?)",
                (session, fingerprint, summary, salt, code_hash, now, now + ttl),
            )
            self.note("held", cursor.lastrowid)
            return ("ask", cursor.lastrowid, code, previous)

    def approve(self, session, code, ttl):
        """Approve the pending action that matches this code. Returns (id, summary) or None."""
        with self.write():
            now = self.clock()
            rows = self.db.execute(
                "SELECT id, fingerprint, summary, salt, code_hash FROM actions"
                " WHERE session=? AND state='pending' AND expires>? ORDER BY id DESC LIMIT 20",
                (session, now),
            ).fetchall()
            for action, fingerprint, summary, salt, code_hash in rows:
                if hmac.compare_digest(_hash(code, salt), code_hash):
                    # One yes per action: retire every other request for the same thing.
                    self.db.execute(
                        "UPDATE actions SET state='revoked' WHERE session=? AND fingerprint=?"
                        " AND state IN ('pending','approved') AND id<>?",
                        (session, fingerprint, action),
                    )
                    self.db.execute("UPDATE actions SET state='approved', expires=? WHERE id=?", (now + ttl, action))
                    self.note("approved", action)
                    return (action, summary)
            self.note("bad-code")
            return None

    def finish(self, session, tool_use, state):
        with self.write():
            row = self.db.execute(
                "SELECT id FROM actions WHERE session=? AND tool_use=? AND state='running'", (session, tool_use)
            ).fetchone()
            if row:
                self.db.execute("UPDATE actions SET state=? WHERE id=?", (state, row[0]))
                self.note(state, row[0])

    def revoke(self, action=None):
        with self.write():
            query = "UPDATE actions SET state='revoked' WHERE state IN ('pending','approved')"
            args = ()
            if action is not None:
                query, args = query + " AND id=?", (action,)
            count = self.db.execute(query, args).rowcount
            self.note("revoked", action, "%d request(s)" % count)
            return count

    def history(self, limit=20):
        rows = self.db.execute(
            "SELECT e.at, e.event, e.action, COALESCE(a.summary, e.detail) FROM events e"
            " LEFT JOIN actions a ON a.id=e.action ORDER BY e.rowid DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return rows[::-1]
