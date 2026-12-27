"""Core IPO sector estimates and issuer-side adviser coverage."""
import csv
import io
import json
import shutil
from collections import Counter
from datetime import date
from decimal import Decimal as D
from urllib.parse import urlsplit

import league
import profile_sources
from allotments import archive
from profile_parser import RULES, ROLES, advisers, brand, classify

FIELDS = {
    "profiles.csv": ("date code issuer sector sector_status suggested_sector proceeds_hkd market_cap_hkd "
                     "accountant prc_law hk_law consultant prospectus sector_page sector_terms"),
    "adviser_mandates.csv": "date code role firm raw heading source locator url",
    "adviser_rank_core_ipo.csv": "period role rank firm deals covered core share_of_covered coverage_of_core",
    "industry_summary.csv": ("period sector deals core count_share proceeds_n proceeds_hkd proceeds_sample_share "
                             "proceeds_share cap_n cap_hkd cap_sample_share cap_share"),
    "profile_issues.csv": "date code field reason",
}
EVIDENCE = "profile_evidence.json"
EXPORTS = tuple(FIELDS)+(EVIDENCE,)
REVIEW = "profile-review.csv"


def render(tables):
    for name,fields in FIELDS.items():
        buf = io.StringIO(newline="")
        writer = csv.DictWriter(buf,fieldnames=fields.split())
        writer.writeheader()
        for row in tables[name]:
            writer.writerow({k:"'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@"))
                             else v for k,v in row.items()})
        yield name,buf.getvalue().encode("utf-8-sig")


def ratio(a,b):
    return round(D(a)/D(b),12) if b else None


def aggregate(rows,period,blocked):
    ranks,summary = [],[]
    n = len(rows)
    for role in ROLES:
        count = Counter(r[role] for r in rows if r.get(role))
        covered = sum(count.values())
        for rank,firm in league.ranks(count):
            ranks.append(dict(period=period,role=role,rank=rank,firm=firm,deals=count[firm],covered=covered,
                              core=n,share_of_covered=ratio(count[firm],covered),
                              coverage_of_core=ratio(count[firm],n)))
    for sector in sorted({r["sector"] for r in rows}):
        group = [r for r in rows if r["sector"]==sector]
        line = dict(period=period,sector=sector,deals=len(group),core=n,count_share=ratio(len(group),n))
        for name,field in (("proceeds","proceeds_hkd"),("cap","market_cap_hkd")):
            known = [D(r[field]) for r in rows if r.get(field)]
            amounts = [D(r[field]) for r in group if r.get(field)]
            share = ratio(sum(amounts),sum(known)) if amounts else None
            line[name+"_n"] = len(amounts)
            line[name+"_hkd"] = sum(amounts) if amounts else None
            line[name+"_sample_share"] = share
            line[name+"_share"] = share if not blocked and len(known)==n else None
        summary.append(line)
    return ranks,summary


def cohort(folder,start,end):
    return [r for r in league.read(folder,"listings") if r["type"]=="ipo" and start<=r["date"]<=end]


def reviews(folder,sources,rows):
    overrides = {}
    if REVIEW not in sources:
        return overrides
    keys = {(r["date"],r["code"]) for r in rows}
    with (folder/"raw"/REVIEW).open(encoding="utf-8-sig",newline="") as f:
        reader = csv.DictReader(f)
        required = {"date","code","sector","reason","reviewer","url"}
        if not required.issubset(reader.fieldnames or []) or len(set(reader.fieldnames))!=len(reader.fieldnames):
            raise ValueError("invalid sector review header")
        for row in reader:
            if None in row or any(not row[k] for k in required):
                raise ValueError("incomplete sector review")
            key = row["date"],row["code"]
            if (key not in keys or key in overrides or row["sector"] not in RULES["sectors"]
                    or not row["reason"].strip() or not row["reviewer"].strip()
                    or urlsplit(row["url"]).scheme!="https" or not urlsplit(row["url"]).hostname):
                raise ValueError("invalid, duplicate or out-of-scope sector review")
            overrides[key] = row["sector"]
    return overrides


def derive(folder,sources,rows,records,metrics,scope,end,blocked):
    if [(r["date"],r["code"]) for r in rows]!=[(r["date"],r["code"]) for r in records]:
        raise ValueError("profiles must match the core listing cohort")
    caps = {(r["date"],r["code"]):r["market_cap_hkd"] for r in metrics if r.get("issued")}
    overrides = reviews(folder,sources,rows)
    profiles,mandates,ranks,summary,issues = [],[],[],[],[]
    for deal,item in zip(rows,records):
        stamp,code = deal["date"],deal["code"]
        key = stamp,code
        base = dict(date=stamp,code=code)
        src = item.get("source")
        url = ""
        if src:
            if src!="prospectus-"+code+".pdf" or sources[src]["sha256"]!=item["sha256"]:
                raise ValueError("profile source mismatch")
            url = sources[src]["url"]
            profile_sources.link_date(url,deal["board"],date.fromisoformat(stamp))
        if item.get("error"):
            issues.append(dict(base,field="prospectus",reason=item["error"]))
            if "summary" in item or "parties" in item:
                raise ValueError("failed prospectus has derived evidence")
        elif not src:
            raise ValueError("missing profile source")
        suggestion,hits = classify(item.get("summary",[]))
        sector = overrides.get(key,suggestion or "未分类")
        status = "REVIEWED" if key in overrides else "SUGGESTED" if suggestion else "UNCLASSIFIED"
        evidence = hits.get(suggestion,{}).get("evidence",[])
        record = dict(base,issuer=deal["issuer"],sector=sector,sector_status=status,
                      suggested_sector=suggestion,proceeds_hkd=deal["hkd"],market_cap_hkd=caps.get(key),
                      prospectus=url,sector_page=evidence[0][0] if evidence else None,
                      sector_terms="|".join(dict.fromkeys(x[1] for x in evidence)))
        if status=="UNCLASSIFIED":
            issues.append(dict(base,field="sector",reason="insufficient or competing summary evidence"))
        for field in ("proceeds_hkd","market_cap_hkd"):
            if not record[field]:
                issues.append(dict(base,field=field,reason="missing verified terms"))
        firms = advisers(item.get("parties",[]))
        accountant = brand("accountant",deal["accountant"])
        if accountant:
            board = stamp[:4]+("tc" if deal["board"]=="GEM" else "Chi")
            col = sources[board]["columns"].get("accountant","")
            firms["accountant"] = dict(name=accountant,raw=deal["accountant"],
                                       heading="reporting accountant",page=col+deal["row"])
        for role in ROLES:
            if role not in firms:
                issues.append(dict(base,field=role,reason="no unambiguous mapped firm"))
                continue
            f = firms[role]
            record[role] = f["name"]
            annual = role=="accountant"
            mandates.append(dict(base,role=role,firm=f["name"],raw=f["raw"],heading=f["heading"],
                                 locator=f["page"],source=board if annual else src,
                                 url=deal["source"] if annual else url+"#page="+str(f["page"])))
        profiles.append(record)
    for period in (["month","ytd"] if scope=="ytd" else ["month"]):
        subset = [r for r in profiles if period=="ytd" or r["date"][:7]==end[:7]]
        ranked,grouped = aggregate(subset,period,blocked)
        ranks.extend(ranked)
        summary.extend(grouped)
    stats = dict(scope=scope,rules=RULES["version"],core=len(rows),
                 prospectuses=sum("error" not in r for r in records),
                 sectors=dict(Counter(r["sector_status"] for r in profiles)),
                 roles={role:sum(role in r for r in profiles) for role in ROLES},
                 issues=dict(Counter(r["field"] for r in issues)))
    return stats,dict(zip(FIELDS,(profiles,mandates,ranks,summary,issues)))


def severity(stats):
    if stats["core"] and not stats["prospectuses"]:
        return "SOURCE_FAILED"
    if stats["issues"] or stats["sectors"].get("SUGGESTED"):
        return "PARTIAL"


def collect(folder,fetch,end,metrics,blocked,scope,books,live,review):
    start = end.replace(day=1,month=1 if scope=="ytd" else end.month)
    rows = cohort(folder,str(start),str(end))
    if review:
        if not 0<review.stat().st_size<=fetch.limit:
            raise ValueError("invalid review size")
        shutil.copyfile(review,fetch.raw/REVIEW)
        archive(fetch,REVIEW,"local:reviewed-sectors",None,False)
    elif fetch.offline and fetch.previous and REVIEW in fetch.previous:
        fetch.get(REVIEW,"local:reviewed-sectors")
    records = profile_sources.extract(fetch,rows,start,end,books,live)
    (folder/EVIDENCE).write_text(json.dumps(records,ensure_ascii=False),encoding="utf-8")
    stats,tables = derive(folder,fetch.sources,rows,records,metrics or [],scope,str(end),blocked)
    for name,body in render(tables):
        (folder/name).write_bytes(body)
    return stats


def validate(folder,meta):
    end = meta["as_of"]
    scope = meta["profiles"]["scope"]
    if scope not in ("month","ytd"):
        raise ValueError("invalid profile scope")
    rows = cohort(folder,end[:7]+"-01" if scope=="month" else end[:4]+"-01-01",end)
    metrics = json.loads((folder/"research.json").read_bytes()) if "research" in meta else []
    records = json.loads((folder/EVIDENCE).read_bytes())
    stats,tables = derive(folder,meta["sources"],rows,records,metrics,scope,end,
                          int(end[:4]) in meta["unconfirmed_years"])
    expected = [severity(stats)] if severity(stats) else []
    if stats!=meta["profiles"] or [p["status"] for p in meta["problems"] if p["source"]=="profiles"]!=expected:
        raise ValueError("invalid profile coverage")
    for name,body in render(tables):
        if (folder/name).read_bytes()!=body:
            raise ValueError("profile replay mismatch: "+name)
