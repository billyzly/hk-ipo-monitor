"""Append-only source history and run-scoped facts. All changes commit together."""
import json
import sqlite3
from datetime import date
from decimal import Decimal

from sources import digest
from workbooks import carry


def connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS runs(
        id TEXT PRIMARY KEY, as_of TEXT NOT NULL, status TEXT NOT NULL, manifest TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS objects(
        sha256 TEXT PRIMARY KEY, body BLOB NOT NULL);
    CREATE TABLE IF NOT EXISTS source_documents(
        run_id TEXT REFERENCES runs, name TEXT, url TEXT, sha256 TEXT REFERENCES objects,
        retrieved_at TEXT, published_at TEXT, data_through TEXT, PRIMARY KEY(run_id,name));
    CREATE TABLE IF NOT EXISTS listings(
        run_id TEXT REFERENCES runs, day TEXT, code TEXT, issuer TEXT, board TEXT, type TEXT,
        price TEXT, units INTEGER, hkd TEXT, allotment_url TEXT, source TEXT, source_row INTEGER,
        accountant TEXT, PRIMARY KEY(run_id,day,code));
    CREATE TABLE IF NOT EXISTS listing_sponsors(
        run_id TEXT, day TEXT, code TEXT, sponsor TEXT, filed_name TEXT, source TEXT, cell TEXT,
        PRIMARY KEY(run_id,day,code,sponsor),
        FOREIGN KEY(run_id,day,code) REFERENCES listings);
    CREATE TABLE IF NOT EXISTS index_prices(
        run_id TEXT REFERENCES runs, day TEXT, close REAL, PRIMARY KEY(run_id,day));
    CREATE TABLE IF NOT EXISTS offer_reviews(
        run_id TEXT REFERENCES runs, day TEXT, code TEXT, status TEXT, details TEXT,
        PRIMARY KEY(run_id,day,code));
    CREATE TABLE IF NOT EXISTS offer_terms(
        day TEXT, code TEXT, price TEXT, units INTEGER CHECK(units>0), url TEXT NOT NULL,
        evidence_hash TEXT NOT NULL, imported_at TEXT DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(day,code,price));
    """)
    return db


def import_terms(db, path):
    facts = carry(path)
    sha = digest(path)
    with db:
        for (day, code, px), (units, url) in facts.items():
            key = str(day), code, str(px)
            row = db.execute("SELECT units FROM offer_terms WHERE day=? AND code=? AND price=?", key).fetchone()
            if row and row[0] != units:
                raise ValueError(f"conflicting offer terms for {day} {code}, existing record preserved")
            db.execute("INSERT OR IGNORE INTO offer_terms(day,code,price,units,url,evidence_hash) VALUES(?,?,?,?,?,?)",
                       (*key, units, url, sha))
    return len(facts)


def terms(db):
    return {(date.fromisoformat(d), c, Decimal(p)): (n, u) for d,c,p,n,u in
            db.execute("SELECT day,code,price,units,url FROM offer_terms")}


def save(db, meta, raw, deals, seats, series, evidence=()):
    run = meta["run_id"]
    with db:
        db.execute("INSERT INTO runs VALUES(?,?,?,?)",
                   (run, meta["as_of"], meta["status"], json.dumps(meta, ensure_ascii=False)))
        for key, item in meta["sources"].items():
            sha = item["sha256"]
            if not db.execute("SELECT 1 FROM objects WHERE sha256=?", (sha,)).fetchone():
                db.execute("INSERT INTO objects VALUES(?,?)", (sha, (raw / key).read_bytes()))
            db.execute("INSERT INTO source_documents VALUES(?,?,?,?,?,?,?)",
                       (run, key, item["url"], sha, item["retrieved_at"], item["published_at"],
                        item.get("data_through")))
        for item in evidence:
            key = item["date"], item["code"], item["price"]
            db.execute("INSERT INTO offer_reviews VALUES(?,?,?,?,?)",
                       (run, *key[:2], item["status"], json.dumps(item, ensure_ascii=False)))
            if item["status"] == "VERIFIED" and meta["exit_code"] < 3:
                sha = meta["sources"][item["source"]]["sha256"]
                db.execute("INSERT OR IGNORE INTO offer_terms(day,code,price,units,url,evidence_hash) VALUES(?,?,?,?,?,?)",
                           (*key, item["units"], item["url"], sha))
                if db.execute("SELECT units FROM offer_terms WHERE day=? AND code=? AND price=?",key).fetchone()[0] != item["units"]:
                    raise ValueError("conflicting concurrent offer import")
        db.executemany("INSERT INTO listings VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       [(run, *(str(v) if isinstance(v, Decimal) else v for v in row)) for row in deals])
        db.executemany("INSERT INTO listing_sponsors VALUES(?,?,?,?,?,?,?)",
                       [(run, *row[:4], *row[5:7]) for row in seats])
        db.executemany("INSERT INTO index_prices VALUES(?,?,?)", [(run, *row) for row in series])


def restore(db, run, dest):
    rows = db.execute("""SELECT name,body FROM source_documents JOIN objects USING(sha256)
                         WHERE run_id=?""", (run,)).fetchall()
    if not rows:
        raise ValueError("no stored sources for run")
    dest.mkdir(parents=True, exist_ok=False)
    meta = json.loads(db.execute("SELECT manifest FROM runs WHERE id=?", (run,)).fetchone()[0])
    for key, body in rows:
        if key not in meta["sources"] or "/" in key or "\\" in key:
            raise ValueError("unexpected source key")
        path = dest / key
        path.write_bytes(body)
        if digest(path) != meta["sources"][key]["sha256"]:
            raise ValueError("corrupt snapshot")
    (dest / "index.json").write_text(json.dumps(meta["sources"]), encoding="utf-8")
