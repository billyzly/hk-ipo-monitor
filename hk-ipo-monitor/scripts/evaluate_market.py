"""Score listing-session observations against a separate, private CSV of labels."""
import argparse
import csv
import json
from decimal import Decimal as D
from pathlib import Path


def observations(path, reference=False):
    rows = {}
    with path.open(encoding="utf-8-sig",newline="") as f:
        for r in csv.DictReader(f):
            if not reference and not r["session"]:
                continue
            key = r["date"],r["code"],int(r["session"])
            if (key in rows or not 1<=key[2]<=20 or len(key[1])!=5 or not key[1].isdigit()
                    or not all(r[k] for k in ("day","volume","close","return"))):
                raise ValueError(f"duplicate or invalid label: {key}")
            rows[key] = r
    return rows


def evaluate(folder,reference):
    gold = observations(reference,True)
    actual = observations(folder/"market_daily.csv")
    if not gold:
        raise ValueError("empty labels")
    result = dict(labelled=len(gold),produced=len(actual),missing=sorted(gold.keys()-actual.keys()),
                  unexpected=sorted(actual.keys()-gold.keys()),fields={})
    for field in ("day","close","volume","amount","return","turnover","excess"):
        tol = D("1e-10") if field in ("return","turnover","excess") else D(0)
        stats = dict(labelled=0,produced=0,matched=0,unlabelled=0,missing=[],conflicts=[])
        result["fields"][field] = stats
        for k,r in gold.items():
            expected,value = r.get(field),actual.get(k,{}).get(field)
            stats["produced"] += bool(value)
            if not expected:
                stats["unlabelled"] += bool(value)
                continue
            stats["labelled"] += 1
            if not value:
                stats["missing"].append(k)
            elif (value==expected if field=="day" else abs(D(expected)-D(value))<=tol):
                stats["matched"] += 1
            else:
                stats["conflicts"].append(k)
    return result


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("reference",type=Path)
    args = parser.parse_args()
    result = evaluate(args.folder,args.reference)
    print(json.dumps(result,indent=2))
    if result["missing"] or result["unexpected"] or any(
            s["missing"] or s["conflicts"] for s in result["fields"].values()):
        raise SystemExit(2)
