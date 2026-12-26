"""Read-only evaluation of fresh extraction against a separate reviewed CSV."""
import argparse
import csv
import json
from decimal import Decimal
from pathlib import Path


def evaluate(folder, reference, period):
    meta = json.loads((folder/"manifest.json").read_text(encoding="utf-8"))
    expected = {}
    with reference.open(encoding="utf-8-sig",newline="") as source:
        for row in csv.DictReader(source):
            if not row["date"].startswith(period) or row.get("type","ipo") != "ipo":
                continue
            key = row["date"],row["code"]
            if key in expected or not row["units"] or row["date"] > meta["as_of"]:
                raise ValueError(f"duplicate, unlabelled or out-of-window reference: {key}")
            expected[key] = row
    if not expected:
        raise ValueError("no benchmark rows")
    records = json.loads((folder/"allotments.json").read_text(encoding="utf-8"))
    observed = {}
    for row in records:
        if row["date"].startswith(period):
            key = row["date"],row["code"]
            if key in observed or key not in expected:
                raise ValueError(f"duplicate or unexpected observation: {key}")
            observed[key] = row
    wrong, pending = [], []
    approved = 0
    for key, gold in expected.items():
        result = observed.get(key,{})
        if result.get("status") != "VERIFIED":
            pending.append(dict(date=key[0], code=key[1], reason=result.get("reason","no fresh extraction")))
            continue
        approved += 1
        if result["units"] != int(gold["units"]) or Decimal(result["price"]) != Decimal(gold["price"]):
            wrong.append(key)
    n = len(expected)
    return dict(period=period, total=n, approved=approved, matched=approved-len(wrong),
                precision=(approved-len(wrong))/approved if approved else None,
                coverage=approved/n, review_rate=len(pending)/n, errors=wrong, pending=pending)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--reference",type=Path,required=True)
    parser.add_argument("--period",required=True)
    args = parser.parse_args()
    report = evaluate(args.folder,args.reference,args.period)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    raise SystemExit(4 if report["errors"] else (2 if report["coverage"] < .95 else 0))
