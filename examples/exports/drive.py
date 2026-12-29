"""The product supplies a recovery query. The observer owns both tables and simulates loss."""
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path


def step(db, op, user, file):
    allowed = db.execute("SELECT 1 FROM grants WHERE owner=?", (user,)).fetchone()
    with db:
        if allowed:
            db.execute("INSERT INTO copies VALUES(?,?,?)", (op, user, file))
        db.execute("INSERT INTO receipts VALUES(?,?,?,?)",
                   (op, user, file, "COPIED" if allowed else "LOCKED"))
    # The transport discards the response after commit.


def drive(name, path):
    file = "report.pdf"
    with closing(sqlite3.connect("journal.db")) as db:
        db.executescript("""
            CREATE TABLE copies(op TEXT PRIMARY KEY,owner TEXT,file TEXT);
            CREATE TABLE receipts(op TEXT PRIMARY KEY,owner TEXT,file TEXT,result TEXT);
            CREATE TABLE grants(owner TEXT PRIMARY KEY);
            INSERT INTO grants VALUES('a');
        """)
        step(db, "first", "a", file)
        op, user = "first", "a"
        if name in ("lost-refusal", "earlier-operation"):
            db.execute("DELETE FROM grants")
            step(db, "second", "a", file)
            if name == "lost-refusal":
                op = "second"
        elif name == "other-account":
            user = "b"
        elif name == "other-file":
            file = "notes.pdf"
        elif name != "granted":
            raise ValueError("unknown case")
    with closing(sqlite3.connect("file:journal.db?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        result = db.execute(path.read_text(encoding="utf-8"),
                            {"op": op, "user": user, "file": file}).fetchone()
        return {"shown": result[0] if result else "UNKNOWN",
                "copies": db.execute("SELECT count(*) FROM copies").fetchone()[0],
                "authorized": bool(db.execute("SELECT 1 FROM grants WHERE owner=?",
                                              (user,)).fetchone())}


if __name__ == "__main__":
    task = json.load(sys.stdin)
    observed = drive(task["case"], Path(task["candidate"]))
    print(json.dumps({"nonce": task["nonce"], "case": task["case"], "observed": observed}))
