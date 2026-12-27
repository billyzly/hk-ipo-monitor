"""Source discovery and page-level evidence for issuer profiles."""
import csv
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

from allotments import HOST, Search, archive
from offer_parser import compact
from sources import digest


def link_date(url,board,stamp):
    u = urlsplit(url)
    segment = "gem" if board=="GEM" else "sehk"
    m = re.fullmatch(rf"/listedco/listconews/{segment}/(\d{{4}})/(\d{{4}})/(\d{{8}})\d+_c\.(?:pdf|htm)",u.path)
    if (not m or u.netloc!="www1.hkexnews.hk" or u.scheme!="https" or m[1]+m[2]!=m[3]
            or u.query or u.fragment):
        raise ValueError("invalid prospectus URL or board")
    day = datetime.strptime(m[3],"%Y%m%d").date()
    if not 0<=(stamp-day).days<=60:
        raise ValueError("prospectus date outside listing window")
    return day


def discover(search,row):
    board,stamp = row["board"],date.fromisoformat(row["date"])
    title = "股份發售" if board=="GEM" else "全球發售"
    matches = {}
    # Title search can return an empty result for an otherwise visible listing.
    # Search the complete daily feed in a bounded window before giving up.
    periods = [(search.start-timedelta(days=60),search.end,title),
               (stamp-timedelta(days=16),stamp-timedelta(days=4),"")]
    for start,stop,label in periods:
        try:
            docs = search.index(board,start,stop,label)
        except (OSError,subprocess.SubprocessError) as exc:
            if not label:
                raise
            search.collector.notes.append(f"{row['code']} title search failed, trying daily feed: {exc}")
            continue
        for item in docs:
            if (item["STOCK_CODE"].strip().zfill(5)!=row["code"] or
                    not (item.get("LONG_TEXT") or "").startswith("上市文件") or
                    not re.fullmatch(r"(?:全球發售|股份發售|招股章程)(?:\s*[-－]\s*招股章程)?",item["TITLE"].strip())):
                continue
            stamp_time = datetime.strptime(item["DATE_TIME"][:16],"%d/%m/%Y %H:%M")
            if not 0<=(stamp-stamp_time.date()).days<=60:
                continue
            url = HOST+item["FILE_LINK"]
            if link_date(url,board,stamp)!=stamp_time.date():
                raise ValueError("inconsistent publication date")
            matches[url] = stamp_time.replace(tzinfo=timezone(timedelta(hours=8))).isoformat()
        if matches:
            break
    if len(matches)!=1:
        raise ValueError("missing or ambiguous HKEX prospectus")
    url,published = next(iter(matches.items()))
    if not url.endswith(".pdf"):
        raise ValueError("prospectus index requires a local PDF")
    return url,published


def acquire(fetch,search,row,folder,live):
    code,board,stamp = row["code"],row["board"],date.fromisoformat(row["date"])
    key = "prospectus-"+code+".pdf"
    path = fetch.raw/key
    if key in fetch.sources:
        url = fetch.sources[key]["url"]
    elif folder:
        with (folder/"index.csv").open(encoding="utf-8-sig",newline="") as f:
            urls = [v["url"] for v in csv.DictReader(f) if
                    (v["date"],v["code"])==(row["date"],code)]
        if len(urls)!=1:
            raise ValueError("no unique dated prospectus")
        url = urls[0]
        link_date(url,board,stamp)
        src = folder/(code+".pdf")
        if not 0<src.stat().st_size<=fetch.limit:
            raise ValueError("invalid prospectus size")
        shutil.copyfile(src,path)
        archive(fetch,key,url,None,False)
    elif fetch.offline and not live:
        if not fetch.previous or key not in fetch.previous:
            raise ValueError("no indexed prospectus in offline cache")
        url = fetch.previous[key]["url"]
        fetch.get(key,url)
    else:
        url,published = discover(search,row)
        fetch.get(key,url,live=live)
        fetch.sources[key]["published_at"] = published
    link_date(url,board,stamp)
    if digest(path)!=fetch.sources[key]["sha256"]:
        raise ValueError("changed prospectus")
    return path


def sections(text,code):
    pages = text.split("\f")
    cover = "".join(compact(p) for p in pages[:5])
    codes = {v.zfill(5) for v in re.findall(r"股份代號:?(\d{1,5})(?!\d)",cover)}
    if codes!={code}:
        raise ValueError("missing or conflicting cover stock code")
    summaries,parties = [],[]
    for i,p in enumerate(pages,1):
        head = compact(p[:100])
        if head.startswith(("概要","摘要")) and len(summaries)<4:
            summaries.append([i,compact(p)[:3200]])
        if re.match(r"^董事.{0,14}參與(?:全球|股份)發售的?各方",head):
            parties.append([i,[s.strip() for s in p.splitlines() if s.strip()]])
    return dict(summary=summaries,parties=parties)


def extract(fetch,rows,start,end,folder,live):
    search = Search(fetch,start,end)
    records = []
    for row in rows:
        code = row["code"]
        item = dict(date=row["date"],code=code)
        try:
            path = acquire(fetch,search,row,folder,live)
            item.update(source=path.name,sha256=fetch.sources[path.name]["sha256"])
            text = subprocess.check_output(["pdftotext","-layout","-l","200",str(path),"-"],
                                           stderr=subprocess.PIPE,timeout=120).decode("utf-8")
            item.update(sections(text,code))
        except (OSError,subprocess.SubprocessError,ValueError,KeyError,TypeError,AttributeError) as exc:
            item["error"] = str(exc)[:240]
        records.append(item)
    return records
