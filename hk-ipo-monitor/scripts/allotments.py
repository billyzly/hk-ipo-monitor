"""Find HKEX allotment evidence for missing deals. Suggestions require document review."""
import argparse
import csv
import json
import re
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from monitor import dump
from sources import download, LIMIT

HOST = "https://www1.hkexnews.hk"


def proposals(text):
    found = set()
    for i, pg in enumerate(text.split("\f"),1):
        t = re.sub(r"\s+", "", pg).replace("，",",")
        numbers = list(re.finditer(r"\d{1,3}(?:,\d{3})+|\d{6,}",t))
        for a,b,c in zip(numbers,numbers[1:],numbers[2:]):
            total,hk,international = [int(n[0].replace(",","")) for n in (a,b,c)]
            if min(hk,international)>0 and total==hk+international and total>=100000:
                found.add((i,total,hk,international,t[max(0,a.start()-36):a.end()+35]))
    return sorted(found)


def run(folder,history=False,limit=LIMIT):
    def fetch(path, url):
        if not path.is_file():
            download(url, path, limit)

    failures = []
    end=date.fromisoformat(json.loads((folder/"manifest.json").read_text(encoding="utf-8"))["as_of"])
    start=date(end.year,1,1) if history else end.replace(day=1)
    raw=folder/"allotments"
    raw.mkdir(exist_ok=True)
    with (folder/"listings.csv").open(encoding="utf-8-sig") as stream:
        targets=[r for r in csv.DictReader(stream) if r["type"]=="ipo" and not r["units"]
                 and start.isoformat()<=r["date"]<=str(end)]
    results=[]
    for board in sorted({r["board"] for r in targets}):
        params=dict(sortDir=0,sortByOptions="DateTime",category=0,market="GEM" if board=="GEM" else "SEHK",
                    stockId=-1,documentType=-1,fromDate=(start-timedelta(days=14)).strftime("%Y%m%d"),
                    toDate=end.strftime("%Y%m%d"),title="配發結果",searchType=1,rowRange=3000,lang="ZH")
        url=HOST+"/search/titleSearchServlet.do?"+urlencode(params)
        search=raw/(board+params["fromDate"]+".json")
        fetch(search,url)
        payload=json.loads(search.read_bytes())
        if payload.get("hasNextRow"):
            raise ValueError("Split the search into shorter date intervals")
        docs=json.loads(payload["result"]) or []
        for row in targets:
            if row["board"]!=board:
                continue
            code=row["code"]
            day=date.fromisoformat(row["date"])
            before=len(results)
            matches=[d for d in docs if d["STOCK_CODE"].strip().zfill(5)==code]
            if not matches:
                prev=day-timedelta(days=1)
                while prev.weekday()>4:
                    prev-=timedelta(days=1)
                stamp=prev.strftime("%Y%m%d")
                daily=raw/(board+stamp+"-day.json")
                query=dict(params,fromDate=stamp,toDate=stamp,title="")
                dayurl=HOST+"/search/titleSearchServlet.do?"+urlencode(query)
                fetch(daily,dayurl)
                page=json.loads(daily.read_bytes())
                matches=[d for d in (json.loads(page["result"]) or [])
                         if "配發結果" in (d["TITLE"]+d["LONG_TEXT"])]
            for doc in matches:
                dt=datetime.strptime(doc["DATE_TIME"][:10],"%d/%m/%Y").date()
                path=doc["FILE_LINK"]
                if doc["STOCK_CODE"].strip().zfill(5)!=code or not 0<=(day-dt).days<=14:
                    continue
                if not re.fullmatch(r"/listedco/listconews/[A-Za-z0-9_./-]+\.pdf",path,re.I):
                    continue
                link=HOST+path
                pdf=raw/(code+"-"+Path(path).name)
                try:
                    fetch(pdf,link)
                    text=subprocess.check_output(["pdftotext","-layout","-l","12",str(pdf),"-"],timeout=30)
                    options=proposals(text.decode("utf-8","replace"))
                except (OSError,subprocess.SubprocessError) as exc:
                    failures.append({"code":code, "url":link, "error":str(exc)})
                    results.append([str(day),code,link,None,None,None,None,"FAILED"])
                    continue
                for pg,total,hk,intl,excerpt in options:
                    results.append([str(day),code,link+"#page="+str(pg),total,hk,intl,excerpt,"review"])
                if not options:
                    results.append([str(day),code,link,None,None,None,None,"read PDF"])
            if len(results)==before:
                results.append([str(day),code,url,None,None,None,None,"search by code"])
    dump(folder/"candidates.csv",["date","code","url","units","hk","international","context","status"],results)
    (folder/"allotment_errors.json").write_text(json.dumps(failures, ensure_ascii=False, indent=2),
                                               encoding="utf-8")
    print(len(targets),"offers,",len(results),"evidence rows")
    return 3 if failures else (2 if targets else 0)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--ytd",action="store_true")
    p.add_argument("--max-bytes",type=int,default=LIMIT)
    a=p.parse_args()
    if a.max_bytes <= 0:
        p.error("Choose a positive download limit")
    try:
        raise SystemExit(run(a.folder,a.ytd,a.max_bytes))
    except (OSError,subprocess.SubprocessError) as e:
        print("Source failed:",e)
        raise SystemExit(3)
    except (KeyError,ValueError,TypeError) as e:
        print("Invalid allotment data:",e)
        raise SystemExit(4)
