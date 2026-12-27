"""Discover and verify one offer summary per listing, retaining the original evidence."""
import argparse
import csv
import json
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import research
from offer_parser import parse, read_pdf
from sources import LIMIT, digest, download

HOST = "https://www1.hkexnews.hk"
PDF = re.compile(r"([0-9]{8})[0-9]{4,8}(?:_c)?\.pdf", re.I)
FIELDS = ["date","code","price","status","units","hk","international","reserved",
          "reported_gross_hkd","url","source","page","reason","ocr_pages"]


def proposals(text):
    """Compatibility for the labelled arithmetic example only. Never used for approval."""
    m = re.fullmatch(r"(?:total|总发售) ([\d,]+) (?:HK|香港) ([\d,]+) (?:global|国际) ([\d,]+)",
                     text.strip(), re.I)
    if m:
        n,h,g = (int(x.replace(",","")) for x in m.groups())
        if n == h+g and min(h,g)>0:
            return [(1,n,h,g,text)]
    return []


def local_documents(folder, code, board, day):
    for path in sorted(folder.glob(code+"-*.pdf")):
        basename = path.name[6:]
        m = PDF.fullmatch(basename)
        if not m:
            continue
        published = datetime.strptime(m[1], "%Y%m%d").date()
        if 0 <= (day-published).days <= 14:
            segment = "gem" if board == "GEM" else "sehk"
            yield (HOST+f"/listedco/listconews/{segment}/{m[1][:4]}/{m[1][4:]}/{basename}", path, None)


class Search:
    def __init__(self, collector, start, end):
        self.collector = collector
        self.start, self.end = start, end
        self.cache = {}

    def index(self, board, start, end, title):
        label = {"全球發售":"global","股份發售":"shares","招股章程":"prospectus"}.get(
            title, "title" if title else "day")
        key = f"index-{board}-{start}-{end}-{label}.json"
        if key not in self.cache:
            params = dict(sortDir=0, sortByOptions="DateTime", category=0,
                          market="GEM" if board=="GEM" else "SEHK", stockId=-1, documentType=-1,
                          fromDate=start.strftime("%Y%m%d"), toDate=end.strftime("%Y%m%d"),
                          title=title, searchType=1, rowRange=3000, lang="ZH")
            url = HOST+"/search/titleSearchServlet.do?"+urlencode(params)
            path = self.collector.raw/key
            download(url, path, self.collector.limit)
            archive(self.collector, key, url, None, True)
            payload = json.loads(path.read_bytes())
            if payload.get("hasNextRow"):
                if start == end:
                    raise ValueError("truncated daily HKEX index")
                mid = start + (end-start)//2
                docs = self.index(board,start,mid,title)+self.index(board,mid+timedelta(days=1),end,title)
            else:
                raw = payload["result"]
                docs = json.loads(raw) if isinstance(raw,str) else raw
                if docs is None:
                    docs = []
                if not isinstance(docs,list):
                    raise ValueError("invalid HKEX index result")
            self.cache[key] = docs
        return self.cache[key]

    def matches(self, board, code, day):
        def candidates(docs):
            result = {}
            for d in docs:
                if d["STOCK_CODE"].strip().zfill(5) != code:
                    continue
                text = d["TITLE"] + (d.get("LONG_TEXT") or "")
                if not re.search("配發結果|分配結果", text):
                    continue
                stamp = datetime.strptime(d["DATE_TIME"][:16], "%d/%m/%Y %H:%M")
                if not 0 <= (day-stamp.date()).days <= 14:
                    continue
                link = d["FILE_LINK"]
                if not re.fullmatch(r"/listedco/listconews/(?:sehk|gem)/\d{4}/\d{4}/[0-9]+_c\.pdf",link):
                    continue
                published = stamp.replace(tzinfo=timezone(timedelta(hours=8))).isoformat()
                result[link] = (HOST+link, None, published)
            return list(result.values())
        found = candidates(self.index(board,self.start-timedelta(days=14),self.end,"配發結果"))
        if not found:
            for offset in range(1, 8):
                previous = day-timedelta(days=offset)
                if previous.weekday() < 5:
                    found = candidates(self.index(board,previous,previous,""))
                    if found:
                        break
        return found


def archive(collector, key, url, published, online):
    path = collector.raw/key
    sha = digest(path)
    collector.sources[key] = dict(url=url, sha256=sha, version=sha, size=path.stat().st_size,
                                  retrieved_at=datetime.now(timezone.utc).isoformat() if online else None,
                                  published_at=published, origin="live" if online else "local")


def extract(deals, end, fetch, scope, documents, ocr, metrics=None, prospectuses=None):
    """Research rechecks existing terms. Only missing terms qualify for promotion."""
    start = end.replace(day=1, month=1 if scope=="ytd" else end.month)
    search = Search(fetch, start, end)
    out = []
    for row in deals:
        stamp, code, _, board, typ, px, n = row[:7]
        day = date.fromisoformat(stamp)
        if typ != "ipo" or (n and metrics is None) or not px or day < start:
            continue
        record = dict(date=stamp,code=code,price=str(px),status="REVIEW_REQUIRED")
        if not n:
            out.append(record)
        text=""
        try:
            paths = (list(local_documents(documents,code,board,day)) if documents is not None
                     else search.matches(board,code,day))
            if len(paths) != 1:
                record["reason"] = "multiple filings" if paths else "no matching filing"
                record["links"] = [item[0] for item in paths]
                continue
            url, local, published = paths[0]
            key = code+"-"+url.rsplit("/",1)[1]
            pdf = fetch.raw/key
            record.update(source=key,url=url)
            if local:
                if documents == fetch.cache and fetch.previous is None:
                    raise ValueError("unreadable snapshot index")
                if local.stat().st_size > fetch.limit:
                    raise OSError("oversized PDF")
                shutil.copyfile(local,pdf)
                if documents == fetch.cache and fetch.previous:
                    known = fetch.previous[key]
                    if digest(pdf) != known["sha256"]:
                        raise ValueError("snapshot checksum mismatch")
                    if url != known["url"]:
                        raise ValueError("unexpected PDF URL in snapshot")
                    published = known["published_at"]
            else:
                download(url,pdf,fetch.limit)
            archive(fetch,key,url,published,not local)
            text, pages = read_pdf(pdf,ocr)
            result = parse(text,code,stamp,px,pages)
            record.update(result)
            if result.get("page"):
                record["url"] = url+"#page="+str(result["page"])
            if n and result["status"]=="VERIFIED" and result["units"]!=n:
                record.update(status="REVIEW_REQUIRED",reason="stored and published offer units differ")
            if not n and result["status"] == "VERIFIED":
                row[6:9] = [result["units"], result["units"]*px, record["url"]]
        except (OSError,subprocess.SubprocessError,ValueError,KeyError,TypeError,AttributeError) as exc:
            record.update(status="FAILED",reason=str(exc))
        finally:
            if metrics is not None:
                def load():
                    return research.prospectus(prospectuses,fetch,record)
                metrics.append(research.analyse(text,record,load if prospectuses else None))
    return out


def write_review(folder, records):
    with (folder/"candidates.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(records)
    (folder/"allotments.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    (folder/"allotment_errors.json").write_text(json.dumps([r for r in records if r["status"]=="FAILED"],
                                                          ensure_ascii=False,indent=2),encoding="utf-8")


if __name__=="__main__":
    from monitor import main
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--ytd", action="store_true")
    parser.add_argument("--max-bytes", type=int, default=LIMIT)
    parser.add_argument("--documents", type=Path)
    parser.add_argument("--db", default=".hkipo/monitor.sqlite3")
    parser.add_argument("--ocr", default="auto")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    meta = json.loads((args.folder/"manifest.json").read_text(encoding="utf-8"))
    command = ["update","--as-of",meta["as_of"],"--offline","--cache",str(args.folder/"raw"),
               "--allotments","ytd" if args.ytd else "month","--db",args.db,"--ocr",args.ocr,
               "--max-bytes",str(args.max_bytes)]
    if args.documents:
        command.extend(["--documents",str(args.documents)])
    else:
        command.append("--fetch-pdfs")
    if args.out:
        command.extend(["--out",str(args.out)])
    raise SystemExit(main(command))
