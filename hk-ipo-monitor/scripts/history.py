"""Observation-time snapshots: never reconstruct a past view from today's terms."""
import hashlib
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import changes
import research
import aftermarket
import pipeline
import profiles
from check import check

EXPORTS = ("listings.csv", "sponsors.csv", "excluded.csv", "hsahp.csv", "review.csv",
           "sponsor_rank_all_mandates.csv", "sponsor_rank_core_ipo.csv",
           "sponsor_rank_allocated_proceeds.csv", "sponsor_deal_allocation.csv",
           "candidates.csv", "allotments.json", "allotment_errors.json")
DELTA = ("changes.json","changes.md")


def instant(value):
    stamp = datetime.fromisoformat(value[:-1]+"+00:00" if value.endswith("Z") else value)
    if stamp.tzinfo is None:
        raise ValueError("time zone required, e.g. 2026-12-27T12:00:00+08:00")
    return stamp.astimezone(timezone.utc).isoformat(timespec="microseconds")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(meta):
    return sha(json.dumps(meta,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode())


def exports(meta):
    return (EXPORTS + (research.EXPORTS if "research" in meta else ())
            + (aftermarket.EXPORTS if "aftermarket" in meta else ())
            + (pipeline.EXPORTS if "pipeline" in meta else ())
            + (profiles.EXPORTS if "profiles" in meta else ()))


def read(db, run):
    row = db.execute("""SELECT manifest, digest, available_at, s.as_of, revision
                         FROM snapshots s JOIN runs r ON r.id=s.run_id WHERE run_id=?""",(run,)).fetchone()
    if not row:
        raise ValueError("no sealed v2.2 snapshot for this run")
    meta = json.loads(row[0])
    if (fingerprint(meta),meta["available_at"],meta["as_of"],meta["revision"],meta["run_id"]) != (*row[1:],run):
        raise ValueError("snapshot manifest integrity error")
    files = dict(db.execute("SELECT name, body FROM snapshot_files WHERE run_id=?", (run,)))
    if set(files) != set(exports(meta) + DELTA) or {n:sha(body) for n,body in files.items()} != meta["exports"]:
        raise ValueError("snapshot export integrity error")
    return meta, files


def prepare(db, meta, folder):
    """Called under the same writer lock as source and fact persistence."""
    day = meta["as_of"]
    row = db.execute("""SELECT run_id FROM snapshots WHERE as_of<=?
                        ORDER BY as_of DESC, revision DESC LIMIT 1""", (day,)).fetchone()
    before = read(db, row[0]) if row else None
    revision = before[0]["revision"]+1 if before and before[0]["as_of"] == day else 1
    files = {name:(folder/name).read_bytes() for name in exports(meta)}
    report = changes.compare(before, (meta,files))
    changes.write(folder, report)
    files.update({name:(folder/name).read_bytes() for name in DELTA})
    meta.update(revision=revision, comparison={k:v for k,v in report.items()
                if k not in ("events","source_changes")}, exports={n:sha(b) for n,b in files.items()})
    return files


def seal(db, meta, files):
    run = meta["run_id"]
    db.executemany("INSERT INTO snapshot_files VALUES(?,?,?)", [(run,k,v) for k,v in files.items()])
    observed = now()
    times = [observed, instant(meta["run_at"])]
    for item in meta["sources"].values():
        for key in ("retrieved_at","published_at"):
            if item.get(key):
                times.append(instant(item[key]))
    for term in meta["reused_terms"]:
        times.append(instant(term["imported_at"]))
    if max(times) > observed:
        raise ValueError("source or import time is in the future")
    meta.update(available_at=observed, time_basis="observed", sealed=True)
    db.execute("UPDATE runs SET manifest=? WHERE id=?", (json.dumps(meta,ensure_ascii=False),run))
    db.execute("INSERT INTO snapshots VALUES(?,?,?,?,?)",
               (run, meta["as_of"], meta["revision"], observed, fingerprint(meta)))


def select(db, as_of, known_at, run=None):
    cutoff = instant(known_at)
    if cutoff > now():
        raise ValueError("future knowledge cutoff")
    if run is None:
        result = db.execute("""SELECT run_id FROM snapshots WHERE as_of=? AND available_at<=?
                             ORDER BY available_at DESC, revision DESC LIMIT 1""",
                            (str(as_of),cutoff)).fetchone()
        if not result:
            raise ValueError("no snapshot for the exact report date at the requested cutoff")
        run = result[0]
    meta, files = read(db,run)
    if meta["available_at"] > cutoff or meta["as_of"] != str(as_of) or meta["exit_code"] >= 3:
        raise ValueError("run was unavailable for that report date or knowledge cutoff")
    return meta, files


def export(db, as_of, known_at, dest, run=None):
    from storage import restore
    meta, files = select(db,as_of,known_at,run)
    if dest.exists():
        raise ValueError("choose a new destination")
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)/"snapshot"
        restore(db,meta["run_id"],stage/"raw")
        for key,body in files.items():
            (stage/key).write_bytes(body)
        (stage/"manifest.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding="utf-8")
        check(stage, quiet=True)
        (stage/"query.json").write_text(json.dumps(dict(known_at=instant(known_at),
            run_id=meta["run_id"],available_at=meta["available_at"],revision=meta["revision"],
            manifest_digest=fingerprint(meta)),indent=2),encoding="utf-8")
        stage.rename(dest)
    print("Frozen run",meta["run_id"],"revision",meta["revision"],meta["status"],meta["available_at"])
    return meta["exit_code"]


def diff(db, base, run, dest):
    before, after = read(db,base), read(db,run)
    if before[0]["available_at"] > after[0]["available_at"]:
        raise ValueError("baseline was captured later")
    report = changes.compare(before,after)
    dest.mkdir(parents=True,exist_ok=False)
    changes.write(dest,report)
    print(report["counts"])
    return max(before[0]["exit_code"],after[0]["exit_code"])
