"""Check an evidence folder without publishing it."""
import csv
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
import argparse
import league
from sources import digest
from status import CODES, outcome


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check(folder, meta=None, quiet=False):
    def load(name):
        with (folder/name).open(encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    meta = meta or json.loads((folder/"manifest.json").read_text(encoding="utf-8"))
    if meta.get("sealed"):
        for name, expected in meta["exports"].items():
            require(Path(name).name == name and digest(folder/name) == expected, "Changed export "+name)
    rank = "rank" if "version" not in meta else "sponsor_rank_all_mandates"
    if "version" in meta:
        require(meta["status"] == outcome(meta["problems"]), "Invalid status")
        if meta["status"] == "SUCCESS":
            expected = {str(y)+lang for y in range(int(meta["periods"][0][:4]),int(meta["as_of"][:4])+1)
                        for lang in ("Chi","Eng","tc")}
            require(expected | {"hsahp"} <= meta["sources"].keys(), "Missing required sources")
            require(not meta["issues"] and not meta["stats"]["ytd"]["missing"], "Unresolved gaps")
        require(meta["exit_code"] == CODES[meta["status"]], "Inconsistent exit code")
        for key, entry in meta["sources"].items():
            require(Path(key).name == key and digest(folder/"raw"/key) == entry["sha256"],
                    f"Changed source {key}")
    a, s, r, h = [load(k+".csv") for k in ["listings","sponsors",rank,"hsahp"]]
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
        if "version" in meta:
            known = [v for v in z if v["units"]]
            require(summary["missing"] == len(z)-len(known), "Wrong missing count")
            for row in known:
                require(row["allotment_url"] and int(row["units"])>0 and
                        Decimal(row["hkd"]) == Decimal(row["price"])*int(row["units"]), "Bad offer")
            subtotal = sum(Decimal(v["hkd"]) for v in known) if known else None
            require(summary["verified_subtotal_hkd"] == (str(subtotal) if known else None), "Wrong subtotal")
            if int(end[:4]) in meta["unconfirmed_years"]:
                require(summary["hkd"] is None, "Coverage incomplete")
        if summary["hkd"] is not None:
            require(all(v["allotment_url"] and v["units"] for v in z),"Missing source")
            amount = sum(Decimal(v["price"])*int(v["units"]) for v in z)
            require(amount==Decimal(summary["hkd"]),"Wrong proceeds")
    if meta["hsahp"]:
        require(bool(h) and h[-1]["date"]<=end and float(h[-1]["close"])==meta["hsahp"]["close"],"Check HSAHP")
    if "league" in meta:
        league.validate(folder, meta)
        evidence = json.loads((folder/"allotments.json").read_text(encoding="utf-8"))
        require(Counter(r["status"] for r in evidence) == meta["extraction"], "Wrong verification counts")
        lookup = {(x["date"], x["code"]): x for x in a}
        for item in evidence:
            deal = lookup[item["date"], item["code"]]
            if item["status"] == "VERIFIED":
                require(item["units"] == item["hk"]+item["international"]+item.get("reserved",0)
                        and str(item["units"]) == deal["units"] and item["price"] == deal["price"]
                        and item["url"] == deal["allotment_url"] and not item["ocr_pages"]
                        and item["source"] in meta["sources"], "Bad PDF approval")
            else:
                require(not deal["units"], "Unverified units imported")
    if "research" in meta:
        import research
        research.validate(folder,meta,a)
    if "aftermarket" in meta:
        import aftermarket
        aftermarket.validate(folder,meta)
    if "pipeline" in meta:
        import pipeline
        pipeline.validate(folder,meta)
    if "profiles" in meta:
        import profiles
        profiles.validate(folder,meta)
    if not quiet:
        print("Reconciled",len(a),"listings,",len(s),"seats,",len(r),"sponsors,",len(h),"closes")
        print("Open items:",len(meta["issues"]))
    return meta


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--strict",action="store_true",help="Compatibility flag, nonzero on outstanding items is the default")
    args=parser.parse_args()
    try:
        state = json.loads((args.folder/"manifest.json").read_text(encoding="utf-8"))
        if state.get("exit_code") in (3, 4, 5):
            print(state["status"], *state["issues"][:5], sep="\n")
            raise SystemExit(state["exit_code"])
        meta = check(args.folder)
    except (OSError, ValueError, KeyError, ArithmeticError, IndexError) as e:
        print("Validation failed:", e)
        raise SystemExit(4)
    raise SystemExit(meta.get("exit_code", 2 if meta["issues"] else 0))
