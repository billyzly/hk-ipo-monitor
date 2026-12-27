"""Append-only source history and run-scoped facts. All changes commit together."""
import csv
import json
import sqlite3
from datetime import date
from decimal import Decimal

import history
from sources import digest
from workbooks import add_term, carry


def readonly(path):
    db = sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=30)
    db.execute("BEGIN")
    return db


def connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS runs(
        id TEXT PRIMARY KEY, as_of TEXT NOT NULL, status TEXT NOT NULL, manifest TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS snapshots(
        run_id TEXT PRIMARY KEY REFERENCES runs, as_of TEXT NOT NULL, revision INTEGER NOT NULL,
        available_at TEXT NOT NULL, digest TEXT NOT NULL, UNIQUE(as_of,revision));
    CREATE INDEX IF NOT EXISTS known_time ON snapshots(as_of,available_at);
    CREATE TABLE IF NOT EXISTS snapshot_files(
        run_id TEXT REFERENCES runs, name TEXT, body BLOB NOT NULL, PRIMARY KEY(run_id,name));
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
    CREATE TABLE IF NOT EXISTS amendments(
        id INTEGER PRIMARY KEY, day TEXT, code TEXT, price TEXT,
        previous_units INTEGER NOT NULL, units INTEGER NOT NULL CHECK(units>0),
        url TEXT NOT NULL, evidence_hash TEXT NOT NULL, reason TEXT NOT NULL,
        imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(day,code,price) REFERENCES offer_terms);
    CREATE INDEX IF NOT EXISTS amendment_key ON amendments(day,code,price,id);
    CREATE VIEW IF NOT EXISTS current_terms AS
        SELECT t.day,t.code,t.price,coalesce(a.units,t.units) units,coalesce(a.url,t.url) url,
               coalesce(a.evidence_hash,t.evidence_hash) evidence_hash,
               coalesce(a.imported_at,t.imported_at) imported_at, a.reason
        FROM offer_terms t LEFT JOIN amendments a ON a.id=(
            SELECT max(v.id) FROM amendments v
            WHERE v.day=t.day AND v.code=t.code AND v.price=t.price);
    """)
    return db


def import_terms(db, path):
    facts = carry(path)
    sha = digest(path)
    with db:
        db.execute("BEGIN IMMEDIATE")
        for (day, code, px), (units, url) in facts.items():
            key = str(day), code, str(px)
            row = db.execute("SELECT units FROM current_terms WHERE day=? AND code=? AND price=?", key).fetchone()
            if row and row[0] != units:
                raise ValueError(f"conflicting offer terms for {day} {code}, existing record preserved")
            db.execute("INSERT OR IGNORE INTO offer_terms(day,code,price,units,url,evidence_hash) VALUES(?,?,?,?,?,?)",
                       (*key, units, url, sha))
    return len(facts)


def amend(db, path):
    """Append reviewed corrections only if each expected prior value still matches."""
    seen = set()
    evidence = digest(path)
    with db, path.open(encoding="utf-8-sig", newline="") as stream:
        db.execute("BEGIN IMMEDIATE")
        for row in csv.DictReader(stream):
            reason = row["reason"].strip()
            if row["status"] != "VERIFIED" or not reason:
                raise ValueError("each amendment needs VERIFIED status and a reason")
            facts = {}
            add_term(facts, *(row[k].strip() for k in ("date","code","price","units","allotment_url")))
            ((day, code, price), (units, url)), = facts.items()
            key = str(day), code, str(price)
            previous = int(row["previous_units"])
            actual = db.execute("SELECT units FROM current_terms WHERE day=? AND code=? AND price=?",key).fetchone()
            if actual != (previous,) or previous == units or key in seen:
                raise ValueError(f"missing, stale, unchanged or repeated amendment for {day} {code}")
            db.execute("""INSERT INTO amendments(day,code,price,previous_units,units,url,evidence_hash,reason)
                          VALUES(?,?,?,?,?,?,?,?)""", (*key,previous,units,url,evidence,reason))
            seen.add(key)
        if not seen or digest(path) != evidence:
            raise ValueError("missing amendments or input changed during review")
    return len(seen)


def terms(db):
    return {(date.fromisoformat(d), c, Decimal(p)): (n, u) for d,c,p,n,u in
            db.execute("SELECT day,code,price,units,url FROM current_terms")}


def provenance(db, deals):
    expected = {(day,code,str(price)):(units,url) for day,code,_,_,_,price,units,_,url,*_ in deals if units}
    result = []
    for d,c,p,h,t,n,url,reason in db.execute("""SELECT day,code,price,evidence_hash,imported_at,units,url,reason
                                              FROM current_terms ORDER BY day,code,price"""):
        if (d,c,p) in expected:
            if expected.pop((d,c,p)) != (n,url):
                raise ValueError("terms changed during collection")
            result.append(dict(day=d, code=c, price=p, evidence_hash=h, imported_at=t.replace(" ","T")+"Z",
                               reason=reason))
    if expected:
        raise ValueError("missing terms during collection")
    return result


def save(db, meta, raw, deals, seats, series, evidence=()):
    run = meta["run_id"]
    with db:
        db.execute("BEGIN IMMEDIATE")
        meta["sealed"] = False
        files = history.prepare(db, meta, raw.parent) if meta["exit_code"] < 3 else None
        db.execute("INSERT INTO runs VALUES(?,?,?,?)",
                   (run, meta["as_of"], meta["status"], json.dumps(meta, ensure_ascii=False)))
        for key, item in meta["sources"].items():
            sha = item["sha256"]
            previous = db.execute("SELECT body FROM objects WHERE sha256=?", (sha,)).fetchone()
            body = previous[0] if previous else (raw/key).read_bytes()
            if history.sha(body) != sha:
                raise ValueError("source integrity error")
            if not previous:
                db.execute("INSERT INTO objects VALUES(?,?)", (sha, body))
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
                if db.execute("SELECT units FROM current_terms WHERE day=? AND code=? AND price=?",key).fetchone()[0] != item["units"]:
                    raise ValueError("conflicting concurrent offer import")
        db.executemany("INSERT INTO listings VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       [(run, *(str(v) if isinstance(v, Decimal) else v for v in row)) for row in deals])
        db.executemany("INSERT INTO listing_sponsors VALUES(?,?,?,?,?,?,?)",
                       [(run, *row[:4], *row[5:7]) for row in seats])
        db.executemany("INSERT INTO index_prices VALUES(?,?,?)", [(run, *row) for row in series])

        if files is not None:
            history.seal(db, meta, files)


def restore(db, run, dest):
    if not db.execute("SELECT 1 FROM source_documents WHERE run_id=?", (run,)).fetchone():
        raise ValueError("no stored sources for run")
    dest.mkdir(parents=True, exist_ok=False)
    meta = json.loads(db.execute("SELECT manifest FROM runs WHERE id=?", (run,)).fetchone()[0])
    # Stream large prospectuses one at a time, independent of report length.
    rows = db.execute("""SELECT name,body FROM source_documents JOIN objects USING(sha256)
                         WHERE run_id=?""", (run,))
    for key, body in rows:
        if key not in meta["sources"] or "/" in key or "\\" in key:
            raise ValueError("unexpected source key")
        path = dest / key
        path.write_bytes(body)
        if digest(path) != meta["sources"][key]["sha256"]:
            raise ValueError("corrupt snapshot")
    (dest / "index.json").write_text(json.dumps(meta["sources"], ensure_ascii=False, indent=2), encoding="utf-8")
