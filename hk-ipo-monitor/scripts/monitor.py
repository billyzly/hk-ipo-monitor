"""Prepare public-source evidence for an HK IPO Monitor issue. Python 3.10+."""
import argparse
import csv
import hashlib
import json
import re
import subprocess
import unicodedata
import zipfile
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as ET

BASE = "https://www2.hkexnews.hk/-/media/HKEXnews/Homepage/New-Listings/New-Listing-Information/New-Listing-Report/"
HSI = ("https://www.hsi.com.hk/api/wsit-hsi-ddoc-ea-public-website-proxy/v1/"
       "product-data/pub/indexes/metadata/v2?data=valueHistoryPub&language=zh-cn&indexCodes=01044.00")
JOYSON = "https://www1.hkexnews.hk/listedco/listconews/sehk/2025/1028/2025102800058_c.pdf#page=130"
TZ = timezone(timedelta(hours=8))
ALIASES = json.loads((Path(__file__).resolve().parents[1]/"references/aliases.json").read_text(encoding="utf-8"))


def month(d, shift=0):
    y, m = divmod(d.year * 12 + d.month - 1 + shift, 12)
    return date(y, m + 1, 1)


def last(d):
    return month(d, 1) - timedelta(days=1)


def excel_date(s):
    return date(1899, 12, 30) + timedelta(days=int(float(s)))


def clean(s):
    return " ".join(unicodedata.normalize("NFKC", s).split())


def table(path, sheet=1):
    """Read cached cell values without executing macros, formulas or links."""
    with zipfile.ZipFile(path) as z:
        if sum(f.file_size for f in z.infolist()) > 128_000_000:
            raise ValueError("Oversized workbook")
        def xml(name):
            return ET.fromstring(z.read("xl/" + name + ".xml"))
        strings = (["".join(v.itertext()) for v in xml("sharedStrings")]
                   if "xl/sharedStrings.xml" in z.namelist() else [])
        for row in xml(f"worksheets/sheet{sheet}").findall(".//{*}row"):
            cells = {}
            for c in row.findall("{*}c"):
                v = c.findtext("{*}v")
                if c.get("t") == "inlineStr":
                    v = "".join(c.find("{*}is").itertext())
                if v is not None:
                    cells[c.get("r").rstrip("0123456789")] = strings[int(v)] if c.get("t") == "s" else v
            yield int(row.get("r")), cells


def read_board(path, gem, start, end):
    result = {}
    for i, r in table(path):
        if not r.get("B", "").strip().isdigit():
            continue
        day = excel_date(r["A" if gem else "E"])
        if start <= day <= end:
            key = (day, r["B"].strip().zfill(5))
            if key in result:
                raise ValueError(f"Duplicate {key}")
            result[key] = (i, r)
    return result


def classify(name, issue, s, gem=False):
    if "轉往主板" in issue or "轉板" in issue:
        return "transfer"
    if "介紹" in issue:
        return "introduction"
    if "併購" in issue or "SPAC" in issue.upper():
        return "de-spac"
    if re.search(r"\bDRS?\b|預托證券|第二上市|-\s*S(?:W|B)?\s*$", name, re.I):
        return "secondary/dr"
    if (gem and any(x in issue for x in ("發售", "配售", "認購"))) or (not gem and re.match(r"^\d", issue)):
        return "ipo"
    return "review"


def prices(payload, end):
    block = payload["data"][0]
    if block["indexCode"] != "01044.00":
        raise ValueError("Unexpected HSI series")
    pts = {}
    for x in block["valueHistory"]:
        d = date.fromisoformat(x["date"])
        if month(end, -12) <= d <= end:
            v = float(x["close"])
            if not 0 < v < 10000 or d in pts:
                raise ValueError(f"Bad HSAHP point {d}")
            pts[d] = v
    def closing(offset):
        subset = [d for d in pts if month(d) == month(end, offset)]
        if not subset:
            raise ValueError(f"No HSAHP close for {month(end, offset)}")
        return max(subset)
    now, prev, year = [closing(i) for i in (0, -1, -12)]
    ytd = [d for d in pts if d.year == end.year]
    hi, lo = max(ytd, key=pts.get), min(ytd, key=pts.get)
    v = pts[now]
    out = {"as_of": str(now), "close": v, "a_premium": v/100-1, "h_discount": 1-100/v}
    for label, d in (("mom", prev), ("yoy", year), ("high", hi), ("low", lo)):
        out[label] = {"date": str(d), "close": pts[d], "points": v-pts[d],
                      "change": v/pts[d]-1, "discount_pp": (100/pts[d]-100/v)*100}
    return out, [[str(d), pts[d]] for d in sorted(pts) if d >= year]


def get(cache, key, url, offline, sources):
    p = cache/key
    if not offline:
        tmp = p.with_suffix(".partial")
        subprocess.run(["curl", "-fsSL", "--proto", "=https", "--compressed", "--retry", "2",
                        "--max-time", "50", "--max-filesize", "16000000", url, "-o", str(tmp)], check=True)
        if not (zipfile.is_zipfile(tmp) if key != "hsahp" else json.loads(tmp.read_bytes()).get("data")):
            raise ValueError("Invalid response for " + key)
        tmp.replace(p)
    sources[key] = dict(url=url, sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
                        file_time=datetime.fromtimestamp(p.stat().st_mtime, TZ).isoformat())
    return p


def dump(path, header, rows):
    def safe(x):
        return "'" + x if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@")) else x
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows([safe(x) for x in row] for row in rows)


def carry(path):
    """Reuse only source-linked offer units for exact matches in known layouts."""
    verified = {}
    if not path:
        return verified
    for sheet in (2, 9):
        data = list(table(path, sheet))
        if sheet == 2 and any(r.get("G") == "发售单位数" and r.get("W") == "配发原表" for _, r in data):
            cols = ("D", "B", "F", "G", "W")
        elif sheet == 2 and any(r.get("G") == "发售股数" and r.get("AK") == "配发结果" for _, r in data):
            cols = ("D", "B", "F", "G", "AK")
        elif sheet == 9 and any(r.get("G") in {"绿鞋前股数", "发售股数"} and "配发" in r.get("K", "") for _, r in data):
            cols = ("B", "C", "F", "G", "K")
        else:
            raise ValueError(f"Check sheet {sheet} layout")
        with zipfile.ZipFile(path) as z:
            rels = ET.fromstring(z.read(f"xl/worksheets/_rels/sheet{sheet}.xml.rels"))
            targets = {t.get("Id"):t.get("Target") for t in rels}
            t = ET.fromstring(z.read(f"xl/worksheets/sheet{sheet}.xml"))
            links = {x.get("ref"):targets.get(x.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"),"")
                     for x in t.findall(".//{*}hyperlink")}
        for i,r in data:
            d,code,px,n,ref = (r.get(c,"") for c in cols)
            url = links.get(cols[-1]+str(i),"")
            if code.isdigit() and d.isdigit() and n.isdigit() and int(n)>0 and re.match(r"https://(?:www[12]?\.)?hkexnews\.hk/",url):
                key = (excel_date(d),code.zfill(5),Decimal(px).quantize(Decimal("0.000001")))
                if key in verified and verified[key][0] != int(n):
                    raise ValueError(f"Conflicting units {code}")
                verified[key] = (int(n),url)
    return verified


def run(end, cache, out, offline=False, prior=None):
    cache.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    sources, issues, seats, deals = {}, [], [], []
    start = month(end,-23)
    ytd = date(end.year,1,1)
    if end > datetime.now(TZ).date():
        issues.append("Month is still open. Do not label this snapshot final.")
    units = carry(prior)
    def load(key, url):
        return get(cache,key,url,offline,sources)
    for y in range(start.year,end.year+1):
        boards = {}
        for lng in ("Chi","Eng","tc"):
            key = str(y)+lng
            stub = f"GEM/tc_newlistings{y}.xlsx" if lng=="tc" else f"Main/NLR{y}_{lng}.xlsx"
            try:
                path = load(key,BASE+stub)
                boards[lng] = read_board(path,lng=="tc",start,end)
                if not boards[lng] and lng=="Chi":
                    issues.append(f"{key}: no main-board records, confirm coverage")
            except (OSError, subprocess.CalledProcessError, ValueError, KeyError, zipfile.BadZipFile,ET.ParseError) as e:
                issues.append(f"{key}: {e}")
                boards[lng] = {}
        if set(boards["Chi"]) != set(boards["Eng"]):
            issues.append(f"{y}: reconcile main board language versions by date and code")
        for lng in ("Chi","tc"):
            gem = lng=="tc"
            for key,(i,r) in boards[lng].items():
                day,code = key
                name = clean(r["C"])
                raw = clean(r["T" if gem else "F"])
                typ = classify(name,clean(r.get("R" if gem else "I","")),raw,gem)
                loc = sources[str(y)+lng]["url"]
                if typ=="transfer" and raw=="不適用":
                    continue
                if typ in ("review","transfer") or raw in ("","不適用"):
                    issues.append(f"{key}: confirm method and sponsors")
                    continue
                names = [s.strip() for s in raw.replace("有限公司 海通","有限公司/海通").split("/")]
                en_row,eng = (None,{}) if gem else boards["Eng"].get(key,(None,{}))
                english = clean(eng.get("F",""))
                if (str(day),code)==("2025-11-06","00699") and "UBS" not in raw and "UBS" in english:
                    names.append("UBS Securities Hong Kong Limited")
                if not gem and len(names) != len(english.split("/")):
                    issues.append(f"{key}: sponsor count disagreement")
                labels = []
                for n in names:
                    label = ALIASES.get(n,n)
                    if n not in ALIASES:
                        issues.append(f"{key}: check new sponsor {n}")
                    if label in labels:
                        issues.append(f"{key}: duplicate sponsor {label}")
                        continue
                    labels.append(label)
                    seats.append([str(day),code,label,n,typ,loc,("T" if gem else "F")+str(i),
                                  sources.get(str(y)+"Eng",{}).get("url","") if not gem else "",
                                  "F"+str(en_row) if en_row else "",english,
                                  JOYSON if key==(date(2025,11,6),"00699") else ""])
                px = Decimal(r["F" if gem else "J"]).quantize(Decimal("0.000001")) if typ=="ipo" else None
                n,url = units.get((day,code,px),(None,""))
                if typ=="ipo" and not n:
                    issues.append(f"{day} {code}: verify allotment shares before greenshoe")
                deals.append([str(day),code,name,"GEM" if gem else "Main",typ,px,n,
                              px*n if n else None,url,loc,i,clean(r.get("V" if gem else "G",""))])
    if len({(r[0],r[1]) for r in deals}) != len(deals):
        raise ValueError("Non-unique listing")
    ah,series = None,[]
    try:
        ah,series = prices(json.loads(load("hsahp",HSI).read_bytes()),end)
        if (end-date.fromisoformat(ah["as_of"])).days>4:
            issues.append("HSAHP: check last session")
    except (OSError,subprocess.CalledProcessError,KeyError,ValueError,IndexError) as e:
        issues.append(f"HSAHP: {e}")
    spans = [str(start),str(month(end,-11)),str(ytd)]
    counts = [Counter(s[2] for s in seats if s[0]>=d) for d in spans]
    ranked = sorted(counts[0],key=lambda k:(-counts[0][k],-counts[1][k],-counts[2][k],k))
    if not any(r[0]>=str(month(end)) for r in deals):
        issues.append("No new listings in this month. Confirm publication coverage before reporting zero.")
    if not ranked:
        issues.append("No verified sponsor records")
    ranking = [[1+sum(n>counts[0][k] for n in counts[0].values()),k,*[c[k] for c in counts]] for k in ranked]
    dump(out/"rank.csv",["rank","sponsor","m24","m12","ytd"],ranking)
    dump(out/"sponsors.csv",["date","code","sponsor","filed_name","type","cn_url","cn_cell","en_url","en_cell","english_list","extra"],sorted(seats))
    dump(out/"listings.csv",["date","code","issuer","board","type","price","units","hkd","allotment_url","source","row","accountant"],sorted(deals))
    dump(out/"hsahp.csv",["date","close"],series)
    stats = {}
    incomplete = any("Chi:" in s or "tc:" in s or "confirm method" in s or
                     "reconcile main board" in s for s in issues)
    for label,begin in (("month",month(end)),("ytd",ytd)):
        v = [r for r in deals if r[0]>=str(begin) and r[4]=="ipo"]
        stats[label] = dict(core=len(v), missing=sum(not x[6] for x in v),
                            hkd=str(sum(x[7] for x in v)) if not incomplete and v and all(x[6] for x in v) else None)
    manifest = dict(as_of=str(end),run_at=datetime.now(TZ).isoformat(),status="NEEDS_REVIEW",
                    periods=spans,companies=[sum(x[0]>=d for x in deals) for d in spans],
                    seats=[sum(c.values()) for c in counts],stats=stats,hsahp=ah,
                    issues=issues,sources=sources)
    (out/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    print(end,stats,manifest["seats"],len(issues),"items to check")
    return manifest


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--month",help="YYYY-MM in UTC+8")
    p.add_argument("--out",type=Path,required=True,help="New directory per snapshot")
    p.add_argument("--cache",type=Path)
    p.add_argument("--prior",type=Path)
    p.add_argument("--offline",action="store_true")
    p.add_argument("--month-end-only",action="store_true")
    args=p.parse_args()
    today=datetime.now(TZ).date()
    if args.month_end_only and today!=last(today):
        raise SystemExit(0)
    cutoff=last(date.fromisoformat(args.month+"-01") if args.month else today)
    if args.out.exists() and any(args.out.iterdir()):
        p.error("Choose an empty output directory")
    run(cutoff,args.cache or args.out/"raw",args.out,args.offline,args.prior)
