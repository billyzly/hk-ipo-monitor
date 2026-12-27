"""Listing-to-session returns, with replayable evidence and explicit denominators."""
import csv
import io
import json
from collections import Counter
from datetime import date
from decimal import Decimal as D

import market_sources as feeds

HORIZONS = (1, 5, 20)
DAILY = ("date code day session status close volume amount issued turnover return "
         "hsi hsi_base benchmark_return excess sources amount_source").split()
RETURNS = ["date","code","price"] + [
    f"d{n}_{field}" for n in HORIZONS
    for field in ("status","day","close","return","excess","below","quality")
] + ["d1_to_d5","d1_to_d20"]
SUMMARY = ("horizon total valid pending blocked below break_rate mean_return "
           "matched_n matched_below matched_break_rate excess_n mean_excess").split()
FIELDS = {"market_daily.csv": DAILY, "market_returns.csv": RETURNS,
          "market_summary.csv": SUMMARY, "market_monthly.csv": ["month"] + SUMMARY,
          "market_issues.csv": ["date","code","day","reason","detail"]}
EXPORTS = tuple(FIELDS)


def ratio(a,b):
    return round(D(a)/D(b),12) if b else None


def cohort(folder,start,end):
    with (folder/"listings.csv").open(encoding="utf-8-sig") as f:
        return [r for r in csv.DictReader(f) if r["type"]=="ipo" and start<=r["date"]<=str(end)]


def summary(rows,n):
    p = f"d{n}_"
    valid = [r for r in rows if r[p+"status"]=="OBSERVED"]
    matched = [r for r in valid if r[p+"quality"]=="MATCHED"]
    pending = sum(r[p+"status"]=="PENDING" for r in rows)
    below = sum(r[p+"below"] for r in valid)
    both = sum(r[p+"below"] for r in matched)
    excess = [r[p+"excess"] for r in valid if r[p+"excess"] is not None]
    return dict(horizon="D"+str(n),total=len(rows),valid=len(valid),pending=pending,
                blocked=len(rows)-pending-len(valid),below=below,break_rate=ratio(below,len(valid)),
                mean_return=ratio(sum(r[p+"return"] for r in valid),len(valid)),
                matched_n=len(matched),matched_below=both,matched_break_rate=ratio(both,len(matched)),
                excess_n=len(excess),mean_excess=ratio(sum(excess),len(excess)))


def derive(folder,deals,sources,end,start,metrics):
    raw = folder/"raw"
    daily,returns,issues = [],[],[]
    capital = {(r["date"],r["code"]):r["issued"] for r in metrics if r.get("issued")}
    def issue(reason,detail,stamp="",code="",day=""):
        issues.append(dict(date=stamp,code=code,day=day,reason=reason,detail=detail))

    points = {}
    if deals:
        try:
            if "hsi" not in sources:
                raise ValueError("missing index")
            points = feeds.index(raw/"hsi",end)
        except feeds.ERRORS:
            issue("INVALID_INDEX","hsi")
    sessions = list(points)
    previous = dict(zip(sessions[1:],sessions))
    if points and (end-sessions[-1]).days>4:
        issue("STALE_INDEX","hsi",day=sessions[-1])
    codes = {r["code"] for r in deals}
    reports = {}
    for deal in deals:
        stamp,code,board = deal["date"],deal["code"],deal["board"]
        first = date.fromisoformat(stamp)
        issued = capital.get((stamp,code))
        price = feeds.num(deal["price"]) if deal["price"] else None
        record = dict(date=stamp,code=code,price=price)
        returns.append(record)
        vendors = {}
        for provider in ("tencent","east"):
            key = feeds.vendor_key(provider,code,first)
            if key in sources:
                try:
                    vendors[key] = feeds.secondary(raw/key,provider,code,first,end)
                except feeds.ERRORS:
                    issue("INVALID_FEED",key,stamp,code)
        dates = {dt for dt in sessions if dt>=first} | {first}
        for quotes in vendors.values():
            dates.update(quotes)
        base = points.get(previous.get(first))
        if base is None:
            issue("MISSING_BASE","hsi",stamp,code,first)
        observed = []
        blocked = "PENDING"
        for day in sorted(dates):
            key = feeds.daily_key(board,day)
            if key in sources and key not in reports:
                try:
                    reports[key] = feeds.hkex(raw/key,board,day,codes)
                except feeds.ERRORS:
                    issue("INVALID_FEED",key,day=day)
                    reports[key] = ({},None)
            quotes,benchmark = reports.get(key,({},None))
            data = {key:quotes[code]} if code in quotes else {}
            data.update((k,v[day]) for k,v in vendors.items() if day in v)
            row = dict(date=stamp,code=code,day=day,sources="|".join(data))
            daily.append(row)
            if day not in points or not data or not price:
                blocked = "GAP"
                issue(blocked,"hsi" if day not in points else "price" if not price else key,stamp,code,day)
            elif len({q[:3] for q in data.values()})!=1:
                blocked = "CONFLICT"
                detail = " | ".join(f"{k} {q[0]} {q[1]} {q[2]}" for k,q in data.items())
                issue(blocked,detail,stamp,code,day)
            elif benchmark and (benchmark[0]!=points[day] or
                                (day in previous and benchmark[1]!=points[previous[day]])):
                blocked = "CONFLICT"
                issue(blocked,key+" vs hsi",stamp,code,day)
            if blocked!="PENDING":
                row.update(status=blocked)
                break  # No ordinal can be assigned beyond an unresolved date.
            status,close,volume,_ = next(iter(data.values()))
            if status!="TRADED":
                row.update(status=status,volume=volume)
                continue
            amounts = {k:q[3] for k,q in data.items() if q[3] is not None}
            if len(set(amounts.values()))>1:
                issue("AMOUNT_CONFLICT"," | ".join(f"{k} {v}" for k,v in amounts.items()),stamp,code,day)
                amounts.clear()
            ret = ratio(close,price)-1
            bench = ratio(points[day],base)-1 if base else None
            row.update(session=len(observed)+1,status="MATCHED" if len(data)>1 else "SINGLE",
                       close=close,volume=volume,amount=next(iter(amounts.values()),None),
                       amount_source="|".join(amounts),issued=issued,turnover=ratio(volume,issued),
                       hsi=points[day],hsi_base=base,benchmark_return=bench,
                       excess=ret-bench if bench is not None else None)
            row["return"] = ret
            observed.append(row)
            if len(observed)==20:
                break
        for n in HORIZONS:
            prefix = f"d{n}_"
            if len(observed)<n:
                record[prefix+"status"] = blocked
                continue
            point = observed[n-1]
            record[prefix+"status"] = "OBSERVED"
            record[prefix+"below"] = int(point["close"]<price)
            record[prefix+"quality"] = point["status"]
            for field in ("day","close","return","excess"):
                record[prefix+field] = point[field]
            if n>1:
                record["d1_to_d"+str(n)] = ratio(point["close"],observed[0]["close"])-1
    valid = [row for row in daily if row.get("session")]
    stats = dict(start=start,last_index_day=str(sessions[-1]) if sessions else None,core=len(deals),
                 sessions=len(valid),statuses=dict(Counter(r["status"] for r in daily)),
                 missing_amount=sum(r["amount"] is None for r in valid),
                 missing_turnover=sum(r["turnover"] is None for r in valid),
                 issues=dict(Counter(r["reason"] for r in issues)))
    totals = [summary(returns,n) for n in HORIZONS]
    monthly = []
    for month in sorted({r["date"][:7] for r in returns}):
        group = [r for r in returns if r["date"].startswith(month)]
        monthly.extend(dict(month=month,**summary(group,n)) for n in HORIZONS)
    return stats,{"market_daily.csv":daily, "market_returns.csv":returns, "market_summary.csv":totals,
                  "market_monthly.csv":monthly, "market_issues.csv":issues}


def render(tables):
    for name,fields in FIELDS.items():
        buf = io.StringIO(newline="")
        writer = csv.DictWriter(buf,fieldnames=fields)
        writer.writeheader()
        writer.writerows(tables[name])
        yield name,buf.getvalue().encode("utf-8-sig")


def severity(stats):
    if stats["core"] and not stats["sessions"] and not (
            stats["statuses"].get("NO_TRADE") or stats["statuses"].get("SUSPENDED")):
        return "VALIDATION_FAILED" if "CONFLICT" in stats["issues"] else "SOURCE_FAILED"
    if stats["issues"] or stats["statuses"].get("SINGLE") or stats["missing_amount"] or stats["missing_turnover"]:
        return "PARTIAL"


def collect(folder,fetch,end,metrics,start,live):
    deals = cohort(folder,start,end)
    feeds.fetch_market(fetch,deals,end,live)
    stats,tables = derive(folder,deals,fetch.sources,end,start,metrics or [])
    for name,body in render(tables):
        (folder/name).write_bytes(body)
    return stats


def validate(folder,meta):
    end = date.fromisoformat(meta["as_of"])
    start = meta["aftermarket"]["start"]
    if not meta["periods"][0]<=start<=str(end):
        raise ValueError("invalid aftermarket cohort")
    metrics = json.loads((folder/"research.json").read_bytes()) if "research" in meta else []
    stats,tables = derive(folder,cohort(folder,start,end),meta["sources"],end,start,metrics)
    if stats!=meta["aftermarket"] or (severity(stats) and not any(
            p["source"]=="aftermarket" and p["status"]==severity(stats) for p in meta["problems"])):
        raise ValueError("inconsistent aftermarket coverage")
    for name,body in render(tables):
        if (folder/name).read_bytes()!=body:
            raise ValueError("market replay mismatch: "+name)
