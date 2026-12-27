"""Score only independently labelled cells. Extra predictions and omissions are separate."""
import argparse
import csv
import json
import unicodedata
from collections import Counter, defaultdict
from decimal import Decimal as D
from pathlib import Path

FIELDS={"public_x":"public","international_x":"international","issued":"issued",
        "market_cap_hkd":"market_100m","low_hkd":"low","high_hkd":"high","position":"position",
        "cornerstone_units":"cornerstone","cornerstone_hkd":"cornerstone_hkd","cornerstone_share":"ratio"}


def read(path):
    with path.open(encoding="utf-8-sig",newline="") as f:
        return list(csv.DictReader(f))


def normalize(name):
    return "".join(unicodedata.normalize("NFKC",name).casefold().split())


def evaluate(folder,reference,investors,period):
    records={}
    for r in json.loads((folder/"research.json").read_text(encoding="utf-8")):
        key=r["date"],r["code"]
        if key in records:
            raise ValueError("duplicate output")
        records[key]=r
    ref={}
    for r in read(reference):
        if not r["date"].startswith(period):
            continue
        key=r["date"],r["code"]
        if key in ref or len(r["code"])!=5:
            raise ValueError("invalid reference key")
        ref[key]=r
    if not ref or any(key not in ref for key in records if key[0].startswith(period)):
        raise ValueError("empty gold or unexpected observation")
    names=defaultdict(list)
    if investors:
        for row in read(investors):
            names[row["date"],row["code"]].append((normalize(row["name"]),int(row["units"])))
    conflicts=[]
    stats={k:dict(labelled=0,produced=0,matched=0,errors=[],missing=[]) for k in FIELDS}
    group=dict(labelled=0,produced=0,qty_match=0,name_and_qty_match=0,unmatched_codes=[])
    for key,gold in ref.items():
        observed=records.get(key,{})
        if key in names:
            expected=Counter(names[key])
            actual=Counter((normalize(x["name"]),x["units"]) for x in observed.get("investors",[]))
            group["labelled"]+=sum(expected.values())
            group["produced"]+=sum(actual.values())
            group["name_and_qty_match"]+=sum((expected & actual).values())
            if expected!=actual:
                group["unmatched_codes"].append(key[1])
            qty=Counter(x[1] for x in expected.elements())
            group["qty_match"]+=sum((qty & Counter(x[1] for x in actual.elements())).values())
            total=sum(qty.elements())
            if gold.get("cornerstone") and int(gold["cornerstone"])!=total:
                conflicts.append(key[1])
                gold["cornerstone"]=""
            else:
                gold["cornerstone"]=str(total)
        if gold.get("cornerstone"):
            gold["cornerstone_hkd"]=str(D(gold["price"])*D(gold["cornerstone"]))
        for field,label in FIELDS.items():
            if not gold.get(label):
                continue
            m=stats[field]
            m["labelled"]+=1
            if field not in observed:
                m["missing"].append(key[1])
                continue
            m["produced"]+=1
            value=D(gold[label])
            tol=D("0")
            if field=="market_cap_hkd":
                value*=10**8
                tol=D("0.01")
            if field in ("position","cornerstone_share"):
                tol=D("0.000000001")
            if abs(D(observed[field])-value)<=tol:
                m["matched"]+=1
            else:
                m["errors"].append(key[1])
    return dict(reference_conflicts=conflicts,period=period,deals=len(ref),fields=stats,investors=group)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--reference",type=Path,required=True)
    parser.add_argument("--investors",type=Path)
    parser.add_argument("--period",required=True)
    args=parser.parse_args()
    result=evaluate(args.folder,args.reference,args.investors,args.period)
    print(json.dumps(result,indent=2,ensure_ascii=False))
    scores=result["fields"].values()
    if result["reference_conflicts"] or any(s["errors"] for s in scores):
        raise SystemExit(4)
    raise SystemExit(2 if any(s["missing"] for s in scores) or result["investors"]["unmatched_codes"] else 0)
