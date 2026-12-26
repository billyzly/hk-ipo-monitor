"""Check an evidence folder without publishing it."""
import csv
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
import argparse


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check(folder):
    def load(name):
        with (folder/name).open(encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    meta = json.loads((folder/"manifest.json").read_text(encoding="utf-8"))
    a, s, r, h = [load(k+".csv") for k in ["listings","sponsors","rank","hsahp"]]
    start = meta["periods"][0]
    end = meta["as_of"]
    keys = {(v["date"],v["code"]) for v in a}
    require(len(keys)==len(a) and keys,"Missing or duplicate listings")
    require(all(start<=d<=end and len(c)==5 and c.isdigit() for d,c in keys),"Key outside coverage")
    require({(v["date"],v["code"]) for v in s}==keys,"Unmatched sponsors")
    require(len({(v["date"],v["code"],v["sponsor"]) for v in s})==len(s),"Duplicate seat")
    require({v["sponsor"] for v in r}=={v["sponsor"] for v in s} and
            len({v["sponsor"] for v in r})==len(r),"Ranking population differs")
    for i,(d,col) in enumerate(zip(meta["periods"],["m24","m12","ytd"])):
        cnt=Counter(v["sponsor"] for v in s if v["date"]>=d)
        require(sum(cnt.values())==meta["seats"][i],f"Bad {col} total")
        require(sum(k[0]>=d for k in keys)==meta["companies"][i],"Bad company count")
        for v in r:
            n = cnt[v["sponsor"]]
            require(int(v[col])==n,"Bad sponsor count")
            if i==0:
                require(int(v["rank"])==1+sum(k>n for k in cnt.values()),"Bad rank")
    for label, length in (("month",7),("ytd",4)):
        z=[v for v in a if v["date"][:length]==end[:length] and v["type"]=="ipo"]
        summary=meta["stats"][label]
        require(len(z)==summary["core"],"Bad IPO total")
        if summary["hkd"] is not None:
            require(all(v["allotment_url"] and v["units"] for v in z),"Missing source")
            amount = sum(Decimal(v["price"])*int(v["units"]) for v in z)
            require(amount==Decimal(summary["hkd"]),"Wrong proceeds")
    if meta["hsahp"]:
        require(bool(h) and h[-1]["date"]<=end and float(h[-1]["close"])==meta["hsahp"]["close"],"Check HSAHP")
    print("Reconciled",len(a),"listings,",len(s),"seats,",len(r),"sponsors,",len(h),"closes")
    print("Open items:",len(meta["issues"]),"- document review still required")
    return meta


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--strict",action="store_true",help="Exit nonzero on outstanding items")
    args=parser.parse_args()
    status=check(args.folder)
    if args.strict and status["issues"]:
        raise SystemExit(2)
