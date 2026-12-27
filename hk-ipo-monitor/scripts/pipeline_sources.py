"""Read official HKEX application indices, monthly tables and CSRC notices."""
import calendar
import html
import json
import re
import subprocess
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin, urlsplit

BASE = "https://www1.hkexnews.hk/"
CHANNEL = "6fad680f380e411a96e88dd0a6f3f36a"
TZ = timezone(timedelta(hours=8))
BOARDS = ("sehk","gem")
STATUS = {"A":"ACTIVE","LP":"LAPSED","W":"WITHDRAWN","LT":"LISTED","RJ":"REJECTED","RN":"RETURNED"}
PARSE = (KeyError, ValueError, TypeError, IndexError, AttributeError, OverflowError, OSError)


def clean(text):
    return unicodedata.normalize("NFKC",html.unescape(text)).strip()


def compact(text):
    return re.sub(r"\s+","",clean(text))


def identity(name):
    return compact(name).casefold()


def month(day,shift=0):
    y,m = divmod(day.year*12+day.month-1+shift,12)
    return date(y,m+1,1)


def months(start,end):
    while start<=end:
        yield start
        start = month(start,1)


def application_key(board,year):
    return f"app_{year}_{board}_c.json"


def queue_key(period):
    return f"queue-{period:%Y-%m}.html"


def notice_key(page):
    return f"csrc-{page}.json"


def notice_url(page):
    return (f"https://www.csrc.gov.cn/searchList/{CHANNEL}?_isAgg=true&_isJson=true"
            f"&_pageSize=50&_template=index&_rangeTimeGte=&_channelName=&page={page}")


def release_urls(period):
    close = period.replace(day=calendar.monthrange(period.year,period.month)[1])
    for n in range(7):
        d = close-timedelta(days=n)
        if d.weekday()<5:
            for suffix in ("","2","3","1"):
                yield f"https://www.hkex.com.hk/News/Market-Communications/{d.year}/{d:%y%m%d}{suffix}news?sc_lang=zh-HK"


def parse_date(value):
    return datetime.strptime(value,"%d/%m/%Y").date()


def applications(path,board,year,end):
    data = json.loads(path.read_bytes())
    updated = parse_date(data["uDate"])
    generated = datetime.fromtimestamp(int(data["genDate"])/1000,TZ).date()
    if updated>generated or not isinstance(data["app"],list):
        raise ValueError("invalid application snapshot")
    result = []
    ids = set()
    for r in data["app"]:
        ident,issuer,posted = str(r["id"]),r["a"].strip(),parse_date(r["d"])
        if (not ident.isdigit() or not issuer or ident in ids or posted.year!=year or
                posted>generated or r["s"] not in STATUS):
            raise ValueError("unexpected or duplicate application "+ident)
        if r.get("w") and not r["w"].startswith(f"{board}/{year}/{ident}/"):
            raise ValueError("application board/year mismatch "+ident)
        ids.add(ident)
        if posted>end:
            continue
        docs = {}
        for item in r["ls"]+r.get("ps",[]):
            label = item.get("nF","")
            if not label:
                continue  # e.g. overall coordinator announcements
            day = parse_date(item["d"])
            if day>end:
                continue
            if label.startswith("申請版本"):
                kind = "AP"
            elif label.startswith("聆訊後資料集"):
                kind = "PHIP"
            else:
                raise ValueError("unknown application document category")
            link = item.get("u1","")
            if link in ("","#"):
                link = ""
            elif not re.fullmatch(rf"{board}/\d{{4}}/{ident}/documents/[\w.-]+\.pdf",link,re.I):
                raise ValueError("unexpected application link")
            else:
                link = BASE+"app/"+link
            docs[day,kind,label,link] = dict(day=str(day),kind=kind,label=label,url=link)
        status = STATUS[r["s"]] if generated<=end else "UNKNOWN_AS_OF"
        investment = re.search(r"開放式基金型?公司|房地產投資信託基金|投資基金$|\bREIT\b",issuer,re.I)
        result.append(dict(board=board,application_id=ident,issuer=issuer,posted=str(posted),
                           scope="INVESTMENT" if investment else "COMPANY",status=status,
                           status_observed=str(generated) if generated<=end else "",
                           source=application_key(board,year),docs=[docs[k] for k in sorted(docs)]))
    return result,dict(updated=str(updated),generated=str(generated),records=len(result))


def correct_title(text,period):
    title = re.search(r"<title[^>]*>(.*?)</title>",text,re.I|re.S)
    return title and re.search(rf"首次公開招股申請.*{period.year}年{period.month}月",compact(title[1]))


def queue(path,period):
    text = path.read_text(encoding="utf-8-sig")
    if not correct_title(text,period):
        raise ValueError("wrong HKEX report month")
    rows = []
    for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>",text,re.I|re.S):
        row = [compact(re.sub(r"<[^>]+>","",cell)) for cell in
               re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>",tr,re.I|re.S)]
        if row:
            rows.append(row)

    def one(pattern):
        found = [r for r in rows if re.search(pattern,r[0])]
        if len(found)!=1:
            raise ValueError("missing or ambiguous row "+pattern)
        return found[0]

    stamp = one(r"^於\d+年\d+月\d+日的申請狀況")[0]
    day = datetime.strptime(stamp.split("的")[0],"於%Y年%m月%d日").date()
    if month(day)!=period:
        raise ValueError("wrong queue observation date")
    stop = next(i for i,r in enumerate(rows) if r[0]==stamp)
    header = [r for r in rows[:stop] if "主板" in r and "GEM" in r and "總數" in r]
    labels = [v.split("(")[0] for v in header[-1]]
    cols = [labels.index(v) for v in ("主板","GEM","其他","總數")]
    if len(labels)!=5 or len(set(cols))!=4:
        raise ValueError("queue headers changed")

    def counts(pattern):
        row = one(pattern)
        if len(row)!=len(labels):
            raise ValueError("queue row width changed")
        values = [int(row[i].replace(",","").strip("_")) for i in cols]
        if min(values)<0 or sum(values[:3])!=values[3]:
            raise ValueError("queue subtotals disagree")
        return values

    active = counts(r"^\d+\.處理中$")
    approved = counts(r"^\d+\.已獲上市委員會批准,待上市")
    accepted = re.search(rf"於{period.year}年{period.month}月受理之上市申請包括([\d,]+)家?主板、([\d,]+)家?GEM",
                         "".join("".join(r) for r in rows))
    median = [r[1] for r in rows if len(r)==2 and
              "由上市申請受理至發出聆訊文件函之間所需總營業日數的中位數" in r[0]]
    return dict(observed=str(day),main_active=active[0],gem_active=active[1],active=sum(active[:2]),
                other_active=active[2],main_approved=approved[0],gem_approved=approved[1],
                approved=sum(approved[:2]),other_approved=approved[2],
                accepted=sum(int(x.replace(",","")) for x in accepted.groups()) if accepted else None,
                listed_ytd=sum(counts(r"^\d+\.已上市(?:\(|$)")[:2]),
                median_days=int(median[0]) if len(median)==1 and median[0].isdigit() else None)


def page_rows(path,page):
    data = json.loads(path.read_bytes())["data"]
    rows,total,size = data["results"],int(data["total"]),int(data["rows"])
    if (data["channelId"]!=CHANNEL or int(data["page"])!=page or size<=0 or total<=0 or
            not isinstance(rows,list) or not rows or len(rows)!=min(size,total-(page-1)*size)):
        raise ValueError("invalid CSRC channel or page")
    dates = [datetime.strptime(r["publishedTimeStr"],"%Y-%m-%d %H:%M:%S").date() for r in rows]
    if dates!=sorted(dates,reverse=True):
        raise ValueError("CSRC publication order changed")
    return list(zip(dates,rows)),total,size


def notice(day,r,page):
    ident = str(r["manuscriptId"])
    url = urljoin("https://www.csrc.gov.cn/",r["url"])
    parts = urlsplit(url)
    if (not ident.isdigit() or parts.scheme!="https" or parts.netloc!="www.csrc.gov.cn"
            or parts.path!=f"/csrc/c105984/c{ident}/content.shtml"):
        raise ValueError("invalid CSRC notice URL")
    title = clean(r["title"])
    text = compact(r["content"])
    issuer = re.match(r"^关于(.+?)境外发行上市",title)
    if not issuer and "全流通" in title and "境外发行上市" not in title:
        kind = "FULL_CIRCULATION_ONLY"
    elif not issuer or "备案通知书" not in title:
        kind = "REVIEW"
    elif re.search(r"以介绍方式在香港联合交易所(?:有限公司)?上市",text):
        kind = "HK_INTRODUCTION"
    elif re.search(r"拟发行[^。；;]{0,220}在香港联合交易所(?:有限公司)?上市",text):
        kind = "HK"
    elif re.search(r"拟发行[^。；;]{0,220}在[^。；;]{1,40}交易所上市",text) and "香港" not in text:
        kind = "OTHER_MARKET"
    else:
        kind = "REVIEW"
    dates = set(re.findall(r"20\d{2}年\d{1,2}月\d{1,2}日",text))
    signed = None
    if len(dates)==1:
        signed = datetime.strptime(dates.pop(),"%Y年%m月%d日").date()
        if signed>day:
            signed = None
    return dict(notice_id=ident,issuer=issuer[1] if issuer else "",category=kind,
                published=str(day),signed=str(signed) if signed else "",
                lag_days=(day-signed).days if signed else None,title=title,url=url,source=notice_key(page))


def acquire(fetch,start,end,live):
    offline = fetch.offline and not live

    def get(key,url):
        if offline and not (fetch.cache/key).is_file():
            return None
        try:
            return fetch.get(key,url,live=live)
        except (OSError,subprocess.SubprocessError,ValueError) as exc:
            fetch.notes.append(f"{key}: {exc}")
            return None

    def annual(key):
        return get(key,BASE+"ncms/json/eds/"+key)

    def monthly(period):
        key = queue_key(period)
        for url in release_urls(period):
            path = get(key,url)
            if offline:
                break
            if path:
                if correct_title(path.read_text(errors="replace"),period):
                    break
                # Several market announcements may share a publication date.
                fetch.notes.append(f"{key}: unrelated bulletin {url}")
                fetch.sources.pop(key,None)
                fetch.batch.pop(key,None)
                path.unlink()

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(annual,[application_key(b,y) for y in range(start.year-1,end.year+1) for b in BOARDS]))
        first = month(start,-1) if start.month!=1 else start
        list(pool.map(monthly,[m for m in months(first,end) if month(m,1)-timedelta(days=1)<=end]))
    page = 1
    seen = set()
    while True:
        path = get(notice_key(page),notice_url(page))
        if not path:
            break
        try:
            records,total,size = page_rows(path,page)
        except PARSE:
            break
        ids = [str(row.get("manuscriptId","")) for _,row in records]
        if (not all(ids) or seen.intersection(ids) or len(set(ids))!=len(ids) or
                records[-1][0]<start or page*size>=total):
            break
        seen.update(ids)
        page += 1
