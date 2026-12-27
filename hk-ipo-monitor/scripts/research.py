"""Demand, offer valuation and cornerstone allocations in verified HKEX summaries."""
import csv
import json
import re
import shutil
import subprocess
from datetime import date
from decimal import Decimal as D
from urllib.parse import urlsplit

from offer_parser import AFTER, HEADER, NUMBER, PRICE, compact

EXPORTS = ("research.csv","cornerstones.csv","research.json")
METRICS = ("public_x","international_x","issued","low_hkd","high_hkd","position","cornerstone_units")
FIELDS = ["date","code","status","price","units","public_x","international_x","issued","market_cap_hkd",
          "pricing","low_hkd","high_hkd","position","cornerstone_units","cornerstone_hkd",
          "cornerstone_share","allocation_status","name_status","url","reason"]
DETAIL = ["date","code","name","units","amount_hkd","offer_share","page","url","allocation_status","name_status"]
SECTION = {"香港公開發售":"public_x","香港發售":"public_x","國際發售":"international_x",
           "國際配售":"international_x","hongkongpublicoffering":"public_x","internationaloffering":"international_x"}


def ratio(a,b):
    return format((D(a)/D(b)).quantize(D("0.000000000001")),"f")


def demand(lines):
    found = {}
    active = None
    for i,(page,raw,line) in enumerate(lines):
        label = re.sub(r"\(不包括[^)]*預留股份\)$","",line.rstrip(":"))
        if label in SECTION:
            active = SECTION[label],i
        elif re.match(r"^(?:.*優先發售$|基石投資者|禁售|preferentialoffering|cornerstoneinvestors)",label):
            active = None
        elif active and i-active[1] <= 12:
            m = re.fullmatch(r"(?:認購水平|認購倍數|認購額|levelofsubscription|subscriptionlevel)"
                             rf"(?:\([^)]{{1,35}}\))?:?({NUMBER}(?:\.\d+)?)(?:倍|times|x)",line)
            if m:
                found.setdefault(active[0],[]).append((str(D(m[1].replace(",",""))),page,raw))
    return {k:v[0] for k,v in found.items() if len(set(D(x[0]) for x in v))==1}


def capital(lines,units):
    matches=[]
    lines=[x for x in lines if not re.fullmatch(r"\(\d{1,2}\)",x[2])]
    for i,(page,raw,line) in enumerate(lines):
        if not re.match(r"^(?:(?:行使超額配股權前的)?於?上市[時後]的?已發行的?股份(?:數目|總數)|"
                        r"numberofissuedsharesuponlisting)",line):
            continue
        if not re.search(r"\d{1,3},\d{3}|\d{6}",line) and i and re.fullmatch(NUMBER,lines[i-1][2]):
            line+=lines[i-1][2]
            raw+=" "+lines[i-1][1]
        if not re.search(r"\d{1,3},\d{3}|\d{6}",line) and i+1 < len(lines):
            line+=lines[i+1][2]
            raw+=" "+lines[i+1][1]
        if line.count("(")>line.count(")") and i+1<len(lines) and re.match(r"^(?:之?前|後|之後)\)",lines[i+1][2]):
            line+=lines[i+1][2]
        if AFTER.search(line) or re.search(r"千股|萬股|億股|million|thousand|billion|超額配股權.{0,6}行使後",line):
            continue
        values=re.findall(r"(?<![\d,])(?:\d{1,3}(?:,\d{3})+|\d{6,})(?![\d,])",line)
        if len(values)==1 and int(values[0].replace(",",""))>=units:
            matches.append((int(values[0].replace(",","")),page,raw))
    return matches[0] if len({x[0] for x in matches})==1 else None


def band(lines,price):
    pairs=set()
    evidence=[]
    for i,(page,raw,line) in enumerate(lines):
        if re.match(r"^(?:發售價範圍|發售價區間|offerpricerange)",line):
            if line.endswith(("至","-","–","—","−")) and i+1<len(lines):
                line+=lines[i+1][2]
                raw+=" "+lines[i+1][1]
            m=re.fullmatch(rf"(?:發售價範圍|發售價區間):?({PRICE})港元(?:至|[-–—−])({PRICE})港元",line)
            if not m:
                m=re.fullmatch(rf"offerpricerange:?hk[$]({PRICE})(?:to|[-–—−])hk[$]({PRICE})",line)
            if m:
                pairs.add((D(m[1]),D(m[2])))
                evidence.append((page,raw))
        elif re.fullmatch(rf"(固定發售價{PRICE}港元|fixedofferpricehk[$]{PRICE})",line):
            pairs.add((price,price))
            evidence.append((page,raw))
        else:
            m=re.fullmatch(rf"最高發售價({PRICE})港元",line)
            if m:
                pairs.add((None,D(m[1])))
                evidence.append((page,raw))
    if len(pairs)>1:
        raise ValueError("conflicting price bands")
    return (*next(iter(pairs)),evidence) if pairs else (None,None,[])


def prospectus_band(text,code):
    matches=[]
    for page,raw in enumerate(text.split("\f"),1):
        s=compact(raw)
        codes={v.zfill(5) for v in re.findall(r"股份代號:?(\d{1,5})(?!\d)",s)}
        if codes!={code}:
            continue
        for m in re.finditer(rf"發售價(?:預期)?將?不會?(?:超過|高於)每股發售股份({PRICE})港元"
                             rf"[^。\d]{{0,18}}?(?:不會?低於每股發售股份|每股發售股份不少於)({PRICE})港元",s):
            matches.append((D(m[2]),D(m[1]),[(page,m[0])]))
        fixed=re.search(rf"(?<!最高)發售價:每股(?:發售股份|h股|股份)({PRICE})港元",s)
        cap=re.search(rf"最高發售價:每股(?:發售股份|h股|股份)({PRICE})港元",s)
        if fixed and not cap and not re.search("最高發售價|發售價範圍|發售價將不",s):
            matches.append((D(fixed[1]),D(fixed[1]),[(page,fixed[0])]))
        if cap and not matches and re.search(r"發售價將?不會?(?:高於|超過)每股發售股份",s):
            matches.append((None,D(cap[1]),[(page,cap[0])]))
    if len({x[:2] for x in matches})!=1:
        raise ValueError("missing or conflicting prospectus cover terms")
    return matches[0]


def prospectus(folder,fetch,rec):
    with (folder/"index.csv").open(encoding="utf-8-sig",newline="") as f:
        links=[r["url"] for r in csv.DictReader(f) if (r["date"],r["code"])==(rec["date"],rec["code"])]
    if len(links)!=1:
        raise ValueError("no unique prospectus")
    url=links[0]
    u=urlsplit(url)
    m=re.fullmatch(r"/listedco/listconews/(?:sehk|gem)/(\d{4})/(\d{4})/(\d{8})\d+_c\.(?:pdf|htm)",u.path)
    if not m or u.scheme!="https" or u.netloc!="www1.hkexnews.hk" or m[1]+m[2]!=m[3]:
        raise ValueError("invalid prospectus link")
    published=date(int(m[1]),int(m[2][:2]),int(m[2][2:]))
    if not 0 <= (date.fromisoformat(rec["date"])-published).days <= 60:
        raise ValueError("wrong prospectus date")
    key="prospectus-"+rec["code"]+".pdf"
    src=folder/(rec["code"]+".pdf")
    if src.stat().st_size>fetch.limit:
        raise ValueError("oversized prospectus")
    from allotments import archive
    path=fetch.raw/key
    shutil.copyfile(src,path)
    archive(fetch,key,url,None,False)
    text=subprocess.check_output(["pdftotext","-layout","-l","5",str(path),"-"],
                                 stderr=subprocess.PIPE,timeout=90).decode("utf-8")
    return (*prospectus_band(text,rec["code"]),key)


def set_price(row,price,low,high):
    if high is None:
        raise ValueError("missing price range")
    if price>high or (low is not None and not 0<low<=price):
        raise ValueError("price outside range")
    row["high_hkd"]=str(high)
    if low is None:
        row["pricing"]="cap_only"
        return
    row["low_hkd"]=str(low)
    row["pricing"]="fixed" if high==low else "range"
    if high!=low:
        row["position"]=ratio(price-low,high-low)


def add_name(parts):
    name=re.sub(r"\s+"," "," ".join(parts)).strip()
    name=re.sub(r"(?<=[\u3400-\u9fff]) (?=[\u3400-\u9fff])","",name)
    name=re.sub(r"(?:（?附\s*註\s*\d*）?|\(\d+\))$","",name).strip()
    return re.split(r"[（(]\s*「",name)[0].strip()


def corners(lines,offered,international):
    """Require a labelled allocation table and a printed total or row-level percentage corroboration."""
    for i,(_,_,line) in enumerate(lines):
        if re.fullmatch(r"基石投資者(?:\(附註\d*\))?",line):
            header="".join(t[2] for t in lines[i+1:i+13])
            if (re.search("獲(?:分配|配發)|配發發售|已分配",header) and "百分比" in header
                    and not re.search(r"禁售|認購承諾|擬認購|萬股|千股|單位:千",header[:90])):
                start=i
                break
    else:
        raise ValueError("no labelled cornerstone allocation table")
    entries=[]
    total=None
    boundary=False
    pending=[]
    seen_header=False
    matched=0
    group_start=0
    for page,raw,line in lines[start+1:start+241]:
        if re.match(r"^(?:附註[:：]|註[:：]|禁售承諾|獲同意的|取得豁免|其他獲配|其他投資者|其他承配人|配售指引)",line) and entries:
            if len(pending)==1 and re.match(r"^[a-z]+limited\(",compact(pending[0])):
                entries[-1]["name"]=add_name([entries[-1]["name"],pending[0]])
            boundary=True
            break
        if re.search("股份數目|份數目|獲配發|獲分配|百分比|聯繫人",line) and not re.search(r"\d%",line):
            seen_header=True
            pending=[]
            continue
        if not seen_header or re.fullmatch(r"[–—-]?\d{1,3}[–—-]?",line):
            continue
        m=re.search(r"(?<![\d,])(?:\d{1,3}(?:,\d{3})+|\d{5,})(?![\d,])",raw)
        if not m:
            if entries and not pending and re.match(r"^(?:[a-z.()]{1,15}(?:pte\.ltd\.|ltd\.)|[\u3400-\u9fff]{1,3}(?:有限公司))\(「",line):
                entries[-1]["name"]=add_name([entries[-1]["name"],raw.strip()])
                continue
            if entries and not pending and (line in ("司","management") or re.fullmatch(r"[a-z]+(?:spcsp\d+|ltd|fundlp)",line) or
                            line.startswith(("合夥基金(","公司(","有限公司(「"))):
                entries[-1]["name"]=add_name([entries[-1]["name"],raw.strip()])
                continue
            if entries and not pending and (re.match(r"^(?:ventureslimited|ltd\.?|limited|司)\(",line) or
                            re.match(r"^\(香港\)有限公",line)):
                entries[-1]["name"]=add_name([entries[-1]["name"],re.split(r"\s{3,}",raw.strip())[0]])
                continue
            if entries and (line.startswith(("(「","—","及","股份(","股h股")) or "」" in line or
                            re.fullmatch(r"(?:ventures)?limited|有限公司|ltd\.?|股",line)):
                if not pending and (line.endswith(("limited","有限公司","ltd.")) or "limited(" in line):
                    entries[-1]["name"]=add_name([entries[-1]["name"],raw.strip()])
                continue
            if not re.search(r"[%]|^股(?:份)?$|^附註|^投資者|基石投資者|^數目|^佔|^行使|^發售股份|^緊密",line):
                pending.append(raw.strip())
            continue
        left=raw[:m.start()].strip()
        qty=int(m[0].replace(",",""))
        if re.match(r"^(?:總計|合計|總數|總額|total)",compact(left)):
            total=qty
            break
        if compact(left).startswith("小計"):
            children=[]
            for previous in reversed(entries[group_start:]):
                if not previous["name"].startswith(("—","–","－")):
                    break
                children.append(previous)
            if not children or sum(x["units"] for x in children)!=qty:
                raise ValueError("unreconciled subtotal")
            group_start=len(entries)
            pending=[]
            continue
        if re.search("額外|國際配售|禁售",left):
            raise ValueError("ambiguous cornerstone allocation")
        if left:
            if pending and (len(pending)>3 or left.startswith(("—","–","－"))):
                pending=[]
            pending.append(left)
        if not pending or not qty:
            raise ValueError("missing investor or units")
        name=add_name(pending)
        name=re.sub(r"^\(i{1,3}\)\s*","—",name)
        if not name or re.match(r"^(?:是|否|股|佔|發售股份)$",name):
            raise ValueError("invalid investor")
        pct=re.search(r"([0-9]+(?:\.[0-9]+)?)\s*%",raw[m.end():])
        if pct and abs(D(pct[1])-D(qty)*100/offered)<=D("0.05"):
            matched+=1
        entries.append(dict(name=name,units=qty,page=page,raw=raw.strip()))
        pending=[]
    if total and sum(r["units"] for r in entries)>total:
        # An em-dash breakdown can repeat a parent allocation. Only drop a parent
        # when the contiguous children reconcile and the table still ties.
        kept=[]
        for i,row in enumerate(entries):
            children=[]
            for child in entries[i+1:]:
                if not child["name"].startswith(("—","–")):
                    break
                children.append(child)
            if not row["name"].startswith(("—","–")) and len(children)>1 and sum(c["units"] for c in children)==row["units"]:
                continue
            kept.append(row)
        entries=kept
    for item in entries:
        item["name"]=item["name"].lstrip("—–－ ")
    n=sum(r["units"] for r in entries)
    if not entries or n>international or len({compact(r["name"]) for r in entries})!=len(entries):
        raise ValueError("invalid or duplicate cornerstone rows")
    if total!=n and not (total is None and boundary and matched==len(entries)):
        raise ValueError(f"cornerstone total not reconciled: rows={n}, disclosed={total}")
    return entries,total


def analyse(text,record,load_band=None):
    r={k:record[k] for k in ("date","code","price")}
    r.update(url=record.get("url","").split("#")[0],source=record.get("source"),status="REVIEW_REQUIRED",
             evidence={},investors=[])
    if record["status"]!="VERIFIED" or record.get("ocr_pages"):
        r["reason"]=record.get("reason") or "unverified offer"
        return r
    price=D(r["price"])
    r["units"]=record["units"]
    lines=[(p,raw,compact(raw)) for p,body in enumerate(text.split("\f"),1) if p>=record["page"]-1
           for raw in body.splitlines() if raw.strip()]
    pos=next((i for i,(page,_,s) in enumerate(lines) if page==record["page"] and HEADER.fullmatch(s)),None)
    if pos is None:
        r["reason"]="missing verified summary"
        return r
    errors=[]
    evidence=r["evidence"]
    found=demand(lines[pos:])
    for key in ("public_x","international_x"):
        if key in found:
            r[key],page,raw=found[key]
            evidence[key]=[page,raw]
        else:
            errors.append("missing or ambiguous "+key)
    cap=capital(lines[pos+1:pos+17],r["units"])
    if cap:
        r["issued"],page,raw=cap
        r["market_cap_hkd"]=str(price*r["issued"])
        evidence["issued"]=[page,raw]
    else:
        errors.append("missing or ambiguous share capital")
    try:
        low,high,proof=band(lines[max(0,pos-16):pos],price)
        if low is None and load_band:
            try:
                lo,hi,other,key=load_band()
            except (ValueError,KeyError,OSError,subprocess.SubprocessError) as exc:
                if high is None:
                    raise ValueError("prospectus: "+str(exc)) from exc
            else:
                if high is not None and high!=hi:
                    raise ValueError("inconsistent price cap")
                low,high,proof=lo,hi,other
                r["band_source"]=key
        set_price(r,price,low,high)
        evidence["band"]=proof
    except ValueError as exc:
        errors.append(str(exc))
    try:
        investors,total=corners(lines[pos:],r["units"],record["international"])
        for item in investors:
            item.update(amount_hkd=str(price*item["units"]),offer_share=ratio(item["units"],r["units"]))
        n=sum(x["units"] for x in investors)
        r.update(investors=investors,cornerstone_units=n,cornerstone_hkd=str(price*n),
                 allocation_status="TOTAL_MATCHED" if total is not None else "ROW_SUM_REVIEW",
                 cornerstone_share=ratio(n,r["units"]),name_status="REVIEW_REQUIRED")
        evidence["reported_total"]=total
        if total is None:
            errors.append("no reported total; verify row sum")
    except ValueError as exc:
        errors.append(str(exc))
    r.update(status="PARTIAL" if errors else "RECONCILED",reason=" | ".join(errors))
    return r


def coverage(records):
    return dict(deals=len(records),investors=sum(len(r["investors"]) for r in records),
                **{key:sum(key in r for r in records) for key in METRICS})


def tables(records):
    main=[[r.get(k,"") for k in FIELDS] for r in records]
    details=[]
    for row in records:
        for x in row["investors"]:
            item={**row,**x,"url":row["url"]+"#page="+str(x["page"])}
            details.append([item[k] for k in DETAIL])
    return [(EXPORTS[0],FIELDS,main),(EXPORTS[1],DETAIL,details)]


def write(folder,records,dump):
    for name,fields,rows in tables(records):
        dump(folder/name,fields,rows)
    (folder/EXPORTS[2]).write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding="utf-8")


def validate(folder,meta,listings):
    records=json.loads((folder/EXPORTS[2]).read_text(encoding="utf-8"))
    def require(test):
        if not test:
            raise ValueError("inconsistent research results")
    length=7 if meta["research_scope"]=="month" else 4
    deals={(r["date"],r["code"]):r for r in listings if r["type"]=="ipo" and
           r["date"][:length]==meta["as_of"][:length] and r["price"]}
    require(coverage(records)==meta["research"])
    require(len(deals)==len(records) and set(deals)=={(r["date"],r["code"]) for r in records})
    for r in records:
        deal=deals[r["date"],r["code"]]
        require(r["price"]==deal["price"])
        if "units" not in r:
            require(not r["investors"] and not any(k in r for k in METRICS))
            continue
        px=D(r["price"])
        require(r["source"] in meta["sources"] and r["url"]==meta["sources"][r["source"]]["url"])
        require(str(r["units"])==deal["units"] and r["units"]>0)
        if "band_source" in r:
            require(r["band_source"] in meta["sources"])
        if "issued" in r:
            require(r["issued"]>=r["units"] and D(r["market_cap_hkd"])==px*r["issued"])
        if "pricing" in r:
            expected={}
            set_price(expected,px,D(r["low_hkd"]) if "low_hkd" in r else None,D(r["high_hkd"]))
            require(all(expected.get(k)==r.get(k) for k in ("low_hkd","high_hkd","position","pricing")))
        for k in ("public_x","international_x"):
            if k in r:
                require(D(r[k])>=0 and r["evidence"][k][0]>0)
        if r["investors"]:
            require(r["name_status"]=="REVIEW_REQUIRED")
            require(r["allocation_status"]==("TOTAL_MATCHED" if r["evidence"]["reported_total"] is not None else "ROW_SUM_REVIEW"))
            n=sum(x["units"] for x in r["investors"])
            require(n==r["cornerstone_units"]<=r["units"] and px*n==D(r["cornerstone_hkd"]))
            require(r["cornerstone_share"]==ratio(n,r["units"]) and r["evidence"]["reported_total"] in (n,None))
            for x in r["investors"]:
                require(x["units"]>0 and x["name"] and D(x["amount_hkd"])==px*x["units"]
                        and x["offer_share"]==ratio(x["units"],r["units"]) and x["page"]>0)
        else:
            require("cornerstone_units" not in r)
    for name,fields,rows in tables(records):
        def safe(v):
            return ("'" if str(v).lstrip().startswith(("=","+","-","@")) else "")+str(v)
        with (folder/name).open(encoding="utf-8-sig",newline="") as f:
            require(list(csv.reader(f))==[fields]+[[safe(x) for x in row] for row in rows])
