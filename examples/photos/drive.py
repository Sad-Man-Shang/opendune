"""Observe committed revocations independently of the candidate's selection predicate."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3 as sql
import sys


def row(space, photo, label, shared):
    return {"key": [space, photo], "value": {"label": label, "shared": bool(shared)}}


def snapshot(db):
    return [row(*r) for r in db.execute("SELECT * FROM photos ORDER BY space, photo")]


def allow(op, table, column, database, trigger):
    # Candidate statements can only update the share flag. Only the trigger logs writes.
    if database == "main" and table == "photos" and (
            op == sql.SQLITE_READ or (op == sql.SQLITE_UPDATE and column == "shared")):
        return sql.SQLITE_OK
    if (database, op, table, trigger) == ("main", sql.SQLITE_INSERT, "journal", "capture"):
        return sql.SQLITE_OK
    return sql.SQLITE_DENY


def drive(candidate):
    with closing(sql.connect("album.db", isolation_level=None)) as db:
        db.executescript("""
            CREATE TABLE photos(space TEXT, photo TEXT, label TEXT, shared INTEGER
                CHECK(shared IS NOT NULL AND shared IN (0,1)), PRIMARY KEY(space, photo));
            INSERT INTO photos VALUES ('personal','17','sunset',1),
                                      ('personal','71','sunset',1),
                                      ('work','17','sunset',1);
            CREATE TABLE journal(seq INTEGER PRIMARY KEY, space, photo, label, shared);
            CREATE TRIGGER capture AFTER UPDATE OF shared ON photos
            BEGIN
                INSERT INTO journal(space,photo,label,shared)
                        VALUES(NEW.space,NEW.photo,NEW.label,NEW.shared);
            END;
        """)
        before = snapshot(db)
        db.set_authorizer(allow)
        params = {"space": "personal", "photo": "17", "label": "sunset"}
        # Each nonempty line is a separate autocommitted statement.
        for statement in candidate.read_text(encoding="utf-8").splitlines():
            if statement.strip():
                db.execute(statement, params)

    with closing(sql.connect("file:album.db?mode=ro", uri=True)) as db:
        after = snapshot(db)
        writes = [{"seq": seq, **row(*rest)}
                  for seq, *rest in db.execute("SELECT * FROM journal ORDER BY seq")]
        total = db.execute("SELECT COUNT(*) FROM journal").fetchone()[0]
        private = db.execute("SELECT COUNT(*) FROM photos WHERE shared=0").fetchone()[0]
    return {"observed": {"private_count": private},
            "trace": {"before": before, "after": after, "writes": writes, "total": total}}


if __name__ == "__main__":
    request = json.load(sys.stdin)
    if request["case"] != "revoke-one":
        raise ValueError("unknown case")
    print(json.dumps({"case": request["case"], "nonce": request["nonce"],
                      **drive(Path(request["candidate"]))}))
