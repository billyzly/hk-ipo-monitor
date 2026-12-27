"""Evaluate raw suggestions, before any human sector override, against a labelled CSV."""
import argparse
import csv
import json
from datetime import date
from pathlib import Path

FIELDS = ("sector","accountant","prc_law","hk_law","consultant")


def keyed(path,start,end):
    data = {}
    with path.open(encoding="utf-8-sig",newline="") as f:
        for r in csv.DictReader(f):
            day,code = date.fromisoformat(r["date"]),r["code"]
            if not start<=day<=end:
                continue
            key = day.isoformat(),code
            if len(code)!=5 or not code.isdigit() or key in data:
                raise ValueError("bad or duplicate profile key")
            data[key] = r
    return data


def evaluate(folder,reference,start=date.min,end=date.max):
    gold = keyed(reference,start,end)
    data = keyed(folder/"profiles.csv",start,end)
    if not gold:
        raise ValueError("empty reference interval")
    result = dict(labelled_deals=len(gold),missing=sorted(gold.keys()-data.keys()),
                  unexpected=sorted(data.keys()-gold.keys()),fields={})
    for field in FIELDS:
        stats = dict(labelled=0,matched=0,missing=[],differences=[],extra=[])
        for key,r in gold.items():
            expected = r[field].strip()
            value = data.get(key,{}).get("suggested_sector" if field=="sector" else field,"")
            if expected in ("","—"):
                if value:
                    stats["extra"].append(key)
                continue
            stats["labelled"] += 1
            if not value:
                stats["missing"].append(key)
            elif value==expected:
                stats["matched"] += 1
            else:
                stats["differences"].append(dict(key=key,expected=expected,actual=value))
        result["fields"][field] = stats
    return result


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("reference",type=Path)
    parser.add_argument("--start",type=date.fromisoformat,default=date.min)
    parser.add_argument("--end",type=date.fromisoformat,default=date.max)
    args = parser.parse_args()
    result = evaluate(args.folder,args.reference,args.start,args.end)
    print(json.dumps(result,indent=2,ensure_ascii=False))
    if result["missing"] or result["unexpected"] or any(
            r["missing"] or r["differences"] or r["extra"] for r in result["fields"].values()):
        raise SystemExit(2)
