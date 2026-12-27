"""Observed application status, dated disclosures, official stocks and filing flows."""
import csv
import io
from collections import Counter
from datetime import date, datetime, timedelta

import pipeline_sources as src

FIELDS = {
    "pipeline_applications.csv": "board application_id issuer scope posted prior_id prior_posted prior_status classification status status_observed first_ap first_phip source",
    "pipeline_documents.csv": "day board application_id issuer scope kind label milestone source url",
    "pipeline_queue.csv": ("month status observed main_active gem_active active other_active main_approved "
                           "gem_approved approved other_approved accepted listed_ytd new_listings median_days source"),
    "pipeline_notices.csv": "notice_id issuer category signed published lag_days title source url",
    "pipeline_monthly.csv": ("month ap_documents ap_issuers first_seen refile_candidates ap_revisions "
                             "phip_documents phip_issuers first_phip index_only hk_issuance hk_introduction "
                             "hk_notices hk_issuers filing_coverage application_coverage"),
    "pipeline_issues.csv": "source reason detail",
}
EXPORTS = tuple(FIELDS)


def render(tables):
    def safe(value):
        if isinstance(value,str) and value.lstrip().startswith(("=","+","-","@")):
            return "'"+value
        return value

    for name,columns in FIELDS.items():
        buf = io.StringIO(newline="")
        writer = csv.DictWriter(buf,fieldnames=columns.split())
        writer.writeheader()
        for row in tables[name]:
            writer.writerow({k:safe(v) for k,v in row.items()})
        yield name,buf.getvalue().encode("utf-8-sig")


def read_applications(raw,sources,start,end,issue):
    feeds,items,seen = {},[],set()
    for year in range(start.year-1,end.year+1):
        for board in src.BOARDS:
            key = src.application_key(board,year)
            if key not in sources:
                issue(key,"NO_INDEX")
                continue
            try:
                rows,meta = src.applications(raw/key,board,year,end)
                ids = {(r["board"],r["application_id"]) for r in rows}
                if ids & seen:
                    raise ValueError("same application in multiple annual feeds")
            except src.PARSE as e:
                issue(key,"INVALID_INDEX",str(e))
                continue
            if not rows:
                issue(key,"EMPTY_INDEX")
            if year==end.year and meta["generated"]<str(end):
                issue(key,"STALE_INDEX",meta["generated"])
            if meta["generated"]>str(end):
                issue(key,"STATUS_WITHHELD",meta["generated"])
            seen.update(ids)
            feeds[key] = meta
            items.extend(rows)

    documents,history = [],{}
    for r in sorted(items,key=lambda x:(x["posted"],x["board"],x["application_id"])):
        name = src.identity(r["issuer"])
        prior = history.get(name)
        r["prior_id"] = prior["application_id"] if prior else ""
        r["prior_posted"] = prior["posted"] if prior else ""
        r["prior_status"] = prior["status"] if prior else ""
        if prior and prior["posted"]==r["posted"]:
            issue(r["source"],"SAME_DAY_IDS",r["application_id"])
            r["classification"] = "REVIEW"
        else:
            r["classification"] = "REFILE_CANDIDATE" if prior else "FIRST_SEEN"
        history[name] = r
        first = {}
        for d in r.pop("docs"):
            kind = d["kind"]
            if kind in first or "修訂" in d["label"]:
                milestone = kind+"_REVISION"
            else:
                milestone = r["classification"] if kind=="AP" else "APPROVAL_EVIDENCE"
            first.setdefault(kind,d["day"])
            if d["day"]>=str(start):
                documents.append(dict(d,**{k:r[k] for k in ("board","application_id","issuer","scope","source")},
                                      milestone=milestone))
        r.update(first_ap=first.get("AP",""),first_phip=first.get("PHIP",""))
        if not r["first_ap"]:
            r["classification"] = "INDEX_ONLY"
            if r["posted"]>=str(start):
                issue(r["source"],"NO_PUBLIC_AP",r["application_id"])
    documents.sort(key=lambda x:(x["day"],x["board"],x["application_id"],x["kind"],x["label"],x["url"]))
    return feeds,sorted(items,key=lambda r:(r["posted"],r["board"],r["application_id"])),documents


def read_notices(raw,sources,start,end,issue):
    seen,records = set(),[]
    previous = None
    page = 1
    while True:
        key = src.notice_key(page)
        if key not in sources:
            issue(key,"MISSING_PAGE")
            return records,False
        try:
            rows,total,size = src.page_rows(raw/key,page)
            if page==1:
                shape = (total,size)
            if shape!=(total,size) or (previous and rows[0][0]>previous):
                raise ValueError("CSRC pagination changed")
            for day,r in rows:
                ident = str(r["manuscriptId"])
                if ident in seen:
                    raise ValueError("duplicate notice "+ident)
                seen.add(ident)
                if start<=day<=end:
                    item = src.notice(day,r,page)
                    if item["category"]=="REVIEW" or (item["category"].startswith("HK") and not item["signed"]):
                        issue(key,"CHECK_NOTICE",ident)
                    records.append(item)
            previous = rows[-1][0]
            if previous<start or page*size>=total:
                return records,True
        except src.PARSE as e:
            issue(key,"INVALID_PAGE",str(e))
            return records,False
        page += 1


def read_queue(raw,sources,start,end,issue):
    results = []
    previous = None
    first = src.month(start,-1) if start.month!=1 else start
    for period in src.months(first,end):
        key = src.queue_key(period)
        row = dict(month=period.isoformat()[:7],source=key)
        if src.month(period,1)-timedelta(days=1)>end:
            row["status"] = "OPEN_MONTH"
        elif key not in sources:
            row["status"] = "UNAVAILABLE"
            issue(key,"MISSING_REPORT")
        else:
            try:
                row.update(src.queue(raw/key,period),status="REPORTED")
            except src.PARSE as e:
                row["status"] = "INVALID"
                issue(key,"INVALID_REPORT",str(e))
        if period>=start:
            results.append(row)
            if row["status"]!="REPORTED":
                previous = None
                continue
            baseline = 0 if period.month==1 else (previous or {}).get("listed_ytd")
            if baseline is not None and row["listed_ytd"]>=baseline:
                row["new_listings"] = row["listed_ytd"]-baseline
            else:
                issue(key,"NO_COMPARABLE_BASE")
            if row["median_days"] is None or row["accepted"] is None:
                issue(key,"MISSING_SUPPLEMENT")
        previous = row if row["status"]=="REPORTED" else None
    return results


def summarize(period,apps,docs,notices,feeds,complete):
    key = period.isoformat()[:7]
    events = [d for d in docs if d["scope"]=="COMPANY" and d["day"].startswith(key)]
    ap,phip = ([d for d in events if d["kind"]==kind] for kind in ("AP","PHIP"))
    hk = [r for r in notices if r["published"].startswith(key) and r["category"].startswith("HK")]
    milestones = Counter(d["milestone"] for d in events)
    def issuers(rows):
        return len({src.identity(r["issuer"]) for r in rows})
    covered = all(feeds.get(src.application_key(b,period.year),{}).get("records") for b in src.BOARDS)
    history = all(feeds.get(src.application_key(b,period.year-1),{}).get("records") for b in src.BOARDS)
    index_only = sum(r["scope"]=="COMPANY" and r["posted"].startswith(key) and
                     r["classification"]=="INDEX_ONLY" for r in apps)
    row = dict(month=key,application_coverage="VISIBLE_ONLY" if covered else "INCOMPLETE",
               filing_coverage="PAGED" if complete else "INCOMPLETE")
    if covered:
        row.update(ap_documents=len(ap),ap_issuers=issuers(ap),first_seen=milestones["FIRST_SEEN"],
                   refile_candidates=milestones["REFILE_CANDIDATE"],ap_revisions=milestones["AP_REVISION"],
                   phip_documents=len(phip),phip_issuers=issuers(phip),first_phip=milestones["APPROVAL_EVIDENCE"],
                   index_only=index_only)
        if not history:
            row.update(first_seen=None,refile_candidates=None,application_coverage="MISSING_LOOKBACK")
    if any(r["published"].startswith(key) and r["category"]=="REVIEW" for r in notices):
        row["filing_coverage"] = "REVIEW"
    if row["filing_coverage"]=="PAGED":
        row.update(hk_issuance=sum(r["category"]=="HK" for r in hk),
                   hk_introduction=sum(r["category"]=="HK_INTRODUCTION" for r in hk),
                   hk_notices=len(hk),hk_issuers=issuers(hk))
    return row


def derive(folder,sources,start,end):
    raw = folder/"raw"
    issues = []
    def issue(source,reason,detail=""):
        issues.append(dict(source=source,reason=reason,detail=detail))
    feeds,apps,docs = read_applications(raw,sources,start,end,issue)
    notices,complete = read_notices(raw,sources,start,end,issue)
    queue = read_queue(raw,sources,start,end,issue)
    # The newest available CSRC page bounds coverage even when it contains no
    # publications in the selected month. Do not report zero from an old cache.
    retrieved = sources.get(src.notice_key(1),{}).get("retrieved_at")
    through = end
    if retrieved:
        stamp = datetime.fromisoformat(retrieved.replace("Z","+00:00"))
        if stamp.tzinfo is None:
            raise ValueError("CSRC observation time has no offset")
        through = stamp.astimezone(src.TZ).date()
        if through<end:
            issue(src.notice_key(1),"STALE_NOTICES",str(through))
    monthly = []
    for period in src.months(start,end):
        cutoff = min(end,src.month(period,1)-timedelta(days=1))
        reported = summarize(period,apps,docs,notices,feeds,complete and cutoff<=through)
        monthly.append(reported)
    stats = dict(start=str(start),indices=feeds,applications=len(apps),documents=len(docs),
                 current_indices=sum(bool(feeds.get(src.application_key(b,end.year),{}).get("records"))
                                     for b in src.BOARDS),
                 documents_without_link=sum(not d["url"] for d in docs),
                 statuses=dict(Counter(r["status"] for r in apps)),notice_pages_complete=complete,
                 notices=dict(Counter(r["category"] for r in notices)),
                 reports=sum(r["status"]=="REPORTED" for r in queue),
                 issues=dict(Counter(i["reason"] for i in issues)))
    return stats,{"pipeline_applications.csv":apps,"pipeline_documents.csv":docs,
                  "pipeline_queue.csv":queue,"pipeline_monthly.csv":monthly,
                  "pipeline_notices.csv":notices,"pipeline_issues.csv":issues}


def severity(stats):
    if any(k.startswith("INVALID_") for k in stats["issues"]):
        return "VALIDATION_FAILED"
    if not stats["current_indices"] or not stats["notice_pages_complete"]:
        return "SOURCE_FAILED"
    if stats["issues"]:
        return "PARTIAL"


def collect(folder,fetch,start,end,live):
    src.acquire(fetch,start,end,live)
    stats,tables = derive(folder,fetch.sources,start,end)
    for name,body in render(tables):
        (folder/name).write_bytes(body)
    return stats


def validate(folder,meta):
    end = date.fromisoformat(meta["as_of"])
    start = date.fromisoformat(meta["pipeline"]["start"])
    if start.day!=1 or not src.month(end,-23)<=start<=end:
        raise ValueError("invalid pipeline start")
    stats,tables = derive(folder,meta["sources"],start,end)
    flags = [p["status"] for p in meta["problems"] if p["source"]=="pipeline"]
    if stats!=meta["pipeline"] or flags!=([severity(stats)] if severity(stats) else []):
        raise ValueError("inconsistent pipeline coverage")
    for name,body in render(tables):
        if (folder/name).read_bytes()!=body:
            raise ValueError("pipeline replay mismatch: "+name)
