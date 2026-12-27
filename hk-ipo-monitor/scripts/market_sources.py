"""Unadjusted HKD prices. Parse only the dated HKEX quotations table."""
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal as D, InvalidOperation

ROOT = "https://www.hkex.com.hk/eng/stat/smstat/dayquot/"
INDEX = ("https://www.hsi.com.hk/api/wsit-hsi-ddoc-ea-public-website-proxy/v1/"
         "product-data/pub/indexes/metadata/v2?data=valueHistoryPub&language=zh-cn&indexCodes=00001.00")
ERRORS = (ValueError, TypeError, InvalidOperation, KeyError, IndexError, AttributeError,
          OSError, subprocess.SubprocessError, OverflowError)


def num(value, integral=False):
    text = str(value)
    if not re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", text):
        raise ValueError("invalid market number")
    v = D(text.replace(",", ""))
    if v <= 0 or (integral and v != int(v)):
        raise ValueError("nonpositive price/turnover or fractional share volume")
    return int(v) if integral else v


def index(path, end):
    data = json.loads(path.read_bytes())["data"][0]
    if data["indexCode"] != "00001.00":
        raise ValueError("wrong benchmark")
    points = {}
    for row in data["valueHistory"]:
        day = date.fromisoformat(row["date"])
        if day > end:
            continue
        if day in points or day.weekday() >= 5:
            raise ValueError("invalid HSI date")
        points[day] = num(row["close"])
    if not points:
        raise ValueError("empty HSI history")
    return dict(sorted(points.items()))


def hkex(path, board, day, codes):
    text = path.read_bytes().decode("latin1")
    start = re.search(r'<a name\s*=\s*"quotations">', text, re.I)
    stop = re.search(r'<a name\s*=\s*"sales_all">', text, re.I)
    if not start or not stop or start.start() >= stop.start():
        raise ValueError("missing or truncated HKEX quotation section")
    header = text[:start.start()]
    title = "GROWTH ENTERPRISE MARKET" if board=="GEM" else "MAIN BOARD"
    stamp = re.search(r"DATE:\s*(\d{1,2} [A-Z]{3} \d{4})",header)
    if title not in header or not stamp or datetime.strptime(stamp[1],"%d %b %Y").date()!=day:
        raise ValueError("wrong board or date")
    benchmark = None
    if board=="Main":
        found = re.search(r"(?m)^\s*HANG SENG INDEX\s+([\d.]+)\s+([\d.]+|-)\s+([\d.]+)",header)
        if found:
            benchmark = (num(found[1] if found[2]=="-" else found[2]),num(found[3]))
    table = text[start.end():stop.start()]
    if not re.search(r"PRV\.CLO\./.*SHARES TRADED/\s+CLOSING\s+BID\s+LOW\s+TURNOVER",table):
        raise ValueError("HKEX header changed")
    lines = re.sub(r"</?(?:font|pre)\b[^>]*>", "", table, flags=re.I).splitlines()
    matches = {}
    for i,line in enumerate(lines):
        row = re.match(r"^\s*(\d{1,5})\s+.{1,36}?\s+HKD\s+(.+)",line)
        if not row or row[1].zfill(5) not in codes:
            continue
        code = row[1].zfill(5)
        if code in matches:
            raise ValueError("duplicate HKD quotation "+code)
        tail = row[2].strip()
        if tail in ("TRADING SUSPENDED","TRADING HALTED"):
            matches[code] = ("SUSPENDED",None,None,None)
            continue
        top, bottom = tail.split(), lines[i+1].split()
        if len(top)!=4 or len(bottom)!=4:
            raise ValueError("unexpected quotation row "+code)
        if top[-1] in ("-","0") and bottom[-1] in ("-","0"):
            matches[code] = ("NO_TRADE",None,0,0)
            continue
        matches[code] = ("TRADED",num(bottom[0]),num(top[-1],True),num(bottom[-1]))
    return matches,benchmark


def secondary(path, provider, code, start, end):
    data = json.loads(path.read_bytes())["data"]
    if provider=="tencent":
        # 'qfqday' and 'hfqday' must never be substituted for raw day.
        rows = data["hk"+code]["day"]
    else:
        if data["code"]!=code or data["market"]!=116:
            raise ValueError("wrong Eastmoney listing")
        rows = [row.split(",") for row in data["klines"]]
    result = {}
    for row in rows:
        day = date.fromisoformat(row[0])
        if not start<=day<=end:
            continue
        if day in result:
            raise ValueError("duplicate vendor date")
        if D(row[5])==0:
            # A vendor's carried price is not sufficient to prove a suspension.
            continue
        close, volume = num(row[2]),num(row[5],True)
        if not num(row[4])<=close<=num(row[3]):
            raise ValueError("close outside daily range")
        amount = num(row[6]) if provider=="east" else None
        result[day] = ("TRADED",close,volume,amount)
    return result


def daily_key(board,day):
    return f"hkex-{board.lower()}-{day:%Y%m%d}.htm"


def daily_url(board,day):
    return ROOT+(f"GEM/e_G{day:%y%m%d}.htm" if board=="GEM" else f"d{day:%y%m%d}e.htm")


def vendor_key(provider,code,stamp):
    return f"{provider}-{code}-{stamp}.json"


def vendor_url(provider,code,stamp,end):
    if provider=="tencent":
        return ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?"
                f"param=hk{code},day,{stamp},{min(end,stamp+timedelta(days=90))},120,")
    return ("https://push2his.eastmoney.com/api/qt/stock/kline/get?"
            f"secid=116.{code}&fields1=f1,f2,f3,f4,f5,f6&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
            f"&klt=101&fqt=0&end={min(end,stamp+timedelta(days=90)):%Y%m%d}&lmt=120")


def fetch_market(fetch, deals, end, live=False):
    """Batch by trading date. Add another session when an official suspension is seen."""
    if not deals:
        return
    offline = fetch.offline and not live
    def acquire(pair):
        key,url = pair
        if key in fetch.sources:
            return fetch.raw/key
        if offline and not (fetch.cache/key).is_file():
            return None
        try:
            return fetch.get(key,url,live=live)
        except ERRORS as exc:
            fetch.notes.append(f"{key}: {exc}")
            return None

    hsi = acquire(("hsi",INDEX))
    try:
        sessions = list(index(hsi,end)) if hsi else []
    except ERRORS:
        return
    if not sessions:
        return
    boards = {d["board"] for d in deals}
    links = {}
    if not offline:
        for board in boards:
            path = acquire(("calendar-"+board.lower(), ROOT+("gem/" if board=="GEM" else "")+"qtn.asp"))
            if path:
                ids = re.findall(r"(?:e_G|/d)(\d{6})e?\.htm",path.read_text(errors="replace"),re.I)
                if ids:
                    links[board]=set(ids)
    jobs = set()
    needed = {}
    for d in deals:
        stamp,code,b = date.fromisoformat(d["date"]),d["code"],d["board"]
        dates = [dt for dt in sessions if dt>=stamp]
        needed[stamp,code]=dates
        jobs.add((vendor_key("tencent",code,stamp),vendor_url("tencent",code,stamp,end)))
    # A date shared by multiple IPOs is downloaded once per board.
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(acquire,sorted(jobs)))
        codes = {b:{d["code"] for d in deals if d["board"]==b} for b in boards}
        halted, covered = {}, {}
        while True:
            jobs = set()
            for d in deals:
                stamp,code,b = date.fromisoformat(d["date"]),d["code"],d["board"]
                count = 0
                for dt in needed[stamp,code]:
                    if (b,dt) not in halted and (b not in links or dt.strftime("%y%m%d") in links[b]):
                        jobs.add((b,dt))
                    if code not in halted.get((b,dt),set()):
                        count += 1
                    if count == 20:
                        break
            if not jobs:
                break
            list(pool.map(acquire,[(daily_key(b,dt),daily_url(b,dt)) for b,dt in sorted(jobs)]))
            for b,dt in jobs:
                key = daily_key(b,dt)
                halted[b,dt] = set()
                if key in fetch.sources:
                    try:
                        quotes,_ = hkex(fetch.raw/key,b,dt,codes[b])
                        covered[b,dt] = set(quotes)
                        halted[b,dt] = {c for c,row in quotes.items() if row[0]!="TRADED"}
                    except ERRORS:
                        continue  # derive records the invalid file in the audit table

        # Retrieve a second vendor if an archive, an issuer row or a vendor day is missing.
        fallback = set()
        for d in deals:
            stamp,code,b = date.fromisoformat(d["date"]),d["code"],d["board"]
            key = vendor_key("tencent",code,stamp)
            dates = [dt for dt in needed[stamp,code] if code not in halted.get((b,dt),set())][:20]
            try:
                quotes = secondary(fetch.raw/key,"tencent",code,stamp,end) if key in fetch.sources else {}
            except ERRORS:
                quotes = {}
            if offline or any(dt not in quotes or code not in covered.get((b,dt),set()) for dt in dates):
                fallback.add((vendor_key("east",code,stamp),vendor_url("east",code,stamp,end)))
        list(pool.map(acquire,sorted(fallback)))
