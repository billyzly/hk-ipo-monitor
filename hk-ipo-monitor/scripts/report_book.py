"""Generate the ten-sheet research workbook from sealed, checked snapshots only."""
import csv
import json
from datetime import date
from decimal import Decimal as D

import changes
import history
from check import check
from excel_xml import NAVY, RED, Sheet, col, save

TABS = ("月度总览","发行明细","保荐份额","基石获配","交易行情","申请进度","募资趋势","AH 溢价","历年发行","保荐人排名")
SCALE = D(100000000)
HKEX = "https://www.hkexnews.hk/"
INDEX = "https://www.hsi.com.hk/eng/indexes/all-indexes/ahpremium"
CSRC = "https://www.csrc.gov.cn/"
ROLE = dict(accountant="会计师",prc_law="内地律师",hk_law="香港律师",consultant="行业顾问")


def num(v):
    return D(v) if v not in ("",None) else None


def scaled(v):
    return num(v)/SCALE if v not in ("",None) else None


def day(v):
    return date.fromisoformat(v) if v else None


def key(v):
    return v["date"],v["code"]


def read_snapshot(folder):
    meta = json.loads((folder/"manifest.json").read_bytes())
    if (not meta.get("sealed") or meta.get("exit_code") not in (0,2)
            or set(meta["exports"])!=set(history.exports(meta)+history.DELTA)):
        raise ValueError("require a sealed successful or partial snapshot with a complete export index")
    check(folder,meta,quiet=True)
    tables = {}
    for name,expected in meta["exports"].items():
        data = (folder/name).read_bytes()
        if history.sha(data)!=expected:
            raise ValueError("snapshot changed while reading "+name)
        if name.endswith(".csv"):
            tables[name[:-4]] = list(csv.DictReader(data.decode("utf-8-sig").splitlines(keepends=True)))
        elif name=="changes.json":
            tables["delta"] = json.loads(data)
    if tables["delta"]["run_id"]!=meta["run_id"]:
        raise ValueError("change log belongs to a different snapshot")
    return meta,tables


def add_history(meta,rows,folders):
    """The current window owns every overlapping date, including any removed listings."""
    start = meta["periods"][0]
    year = int(meta["as_of"][:4])
    old = [r for r in rows if int(r["date"][:4])<year and r["type"]=="ipo"]
    previous = [read_snapshot(f) for f in folders]
    ends = [m["as_of"] for m,_ in previous]
    if len(ends)!=len(set(ends)):
        raise ValueError("choose one revision per historical cutoff")
    logs = []
    for m,data in sorted(previous,key=lambda v:v[0]["as_of"],reverse=True):
        if (m["as_of"]>=meta["as_of"] or m["periods"][0]>=start or
                history.instant(m["available_at"])>history.instant(meta["available_at"])):
            raise ValueError("history must extend coverage and be available by the selected snapshot")
        old.extend(r for r in data["listings"] if r["type"]=="ipo"
                   and year-3<=int(r["date"][:4]) and r["date"]<start)
        logs.append(m)
        start = m["periods"][0]
    return sorted(old,key=key),logs


def sheet(i,widths,meta,caption,pin=2,freeze=6):
    s = Sheet(TABS[i],widths,freeze,pin)
    n = min(8,len(widths))
    s.span(1,1,n-1,"HK IPO Monitor    /    "+s.name,"title")
    s.put(1,n,f"{i+1:02d}  /  10","badge")
    s.span(2,1,n,f"观察日  {meta['as_of']}     ·     金额以港元计     ·     蓝色为原数，绿色为跨表引用，深色为计算值。")
    s.span(3,1,n,caption)
    s.heights.update({1:34,2:23,3:32,4:22,5:8})
    if i:
        s.link(4,1,"返回总览","'月度总览'!A1",internal=True)
    for j,(title,url) in enumerate([("披露易",HKEX),("主板年表",source(meta,meta["as_of"][:4]+"Chi")),
            ("GEM 年表",source(meta,meta["as_of"][:4]+"tc")),("恒生指数",INDEX),("证监会",CSRC)],2):
        s.link(4,j,title,url)
    return s


def source(m,k):
    return m["sources"].get(k,{}).get("url")


def numbers(s,r,c,record,fields):
    for j,item in enumerate(fields.split(),c):
        field,fmt = item.split("/")
        s.put(r,j,num(record.get(field)),fmt)


def missing(s,r,text):
    s.span(r,1,min(7,len(s.widths)),text,"warn")
    s.heights[r] = 27


def issuance(m,t,deals,historical=False):
    items = {key(r):r for r in t.get("research",[])}
    profiles = {key(r):r for r in t.get("profiles",[])}
    returns = {key(r):r for r in t.get("market_returns",[])}
    sessions = {(key(v),"d"+v["session"]):i for i,v in enumerate(t.get("market_daily",[]),7) if v["session"]}
    firms = {(key(r),r["role"]):r["url"] for r in t.get("adviser_mandates",[])}
    widths = [16,12,42,12,17,14,20,17,15,15,13]
    labels = "上市日|代码|发行人|板块|行业|发行价|绿鞋前股数|募资额 · 亿|配发依据|上市年表|月份"
    if not historical:
        widths += [20,16,14,14,14,15,15,15,15,15,15,18,16,16,16,16,16,16,16,16,16,18]
        labels += ("|上市股本|市值 · 亿|下限|上限|定价位置|公开倍数|国际倍数|基石占比|分类状态|会计师|内地律师|香港律师"
                   "|行业顾问|招股书|D1 回报|D5 回报|D20 回报|发行条款|基石股数|D1 状态|D5 状态|D20 状态")
    s = sheet(8 if historical else 1,widths,m,
              "仅列已载入历史快照内的核心发行。按上市日归月，旧月份缺失时不补零。" if historical else
              "年内核心 IPO。募资按绿鞋前发售股数计算。行业建议待复核，顾问名称可点击回查。缺失项保留空白。")
    s.header(6,labels)
    for i,v in enumerate(deals,7):
        k = key(v)
        p,a,b = profiles.get(k,{}),items.get(k,{}),returns.get(k,{})
        s.put(i,1,day(v["date"]))
        s.put(i,2,v["code"],"id")
        s.put(i,3,v["issuer"])
        s.put(i,4,"主板" if v["board"]=="Main" else "GEM")
        s.put(i,5,p.get("sector") if not historical else None)
        numbers(s,i,6,v,"price/px units/int")
        s.put(i,8,scaled(v["hkd"]),"calcmoney",f'IF(COUNT(F{i}:G{i})=2,F{i}*G{i}/100000000,"")')
        s.link(i,9,"配发原文",v["allotment_url"])
        s.link(i,10,"第 "+v["row"]+" 行",v["source"])
        s.put(i,11,v["date"][:7],"text",f'TEXT(A{i},"yyyy-mm")')
        if historical:
            continue
        s.put(i,12,num(a.get("issued")),"int")
        s.put(i,13,scaled(a.get("market_cap_hkd")),"calcmoney",
              f'IF(COUNT(F{i},L{i})=2,F{i}*L{i}/100000000,"")')
        numbers(s,i,14,a,"low_hkd/px high_hkd/px")
        s.put(i,16,num(a.get("position")),"calcpct",
              f'IF(AND(COUNT(N{i}:O{i})=2,O{i}>N{i}),(F{i}-N{i})/(O{i}-N{i}),"")')
        numbers(s,i,17,a,"public_x/money international_x/money")
        s.put(i,19,num(a.get("cornerstone_share")),"calcpct",
              f'IF(AND(G{i}>0,ISNUMBER(AD{i})),AD{i}/G{i},"")')
        status = {"SUGGESTED":"建议待核","REVIEWED":"已复核","UNCLASSIFIED":"未分类"}.get(p.get("sector_status"),"未采集")
        s.put(i,20,status,"pass" if status=="已复核" else "warn")
        for j,role in enumerate(ROLE,21):
            if p.get(role):
                s.link(i,j,p[role],firms[k,role])
        s.link(i,25,"招股书",p.get("prospectus"))
        for j,n in enumerate(("d1","d5","d20")):
            observation = sessions.get((k,n))
            link = f"'交易行情'!L{observation}" if observation else None
            s.put(i,26+j,num(b.get(n+"_return")),"refpct",link)
            s.put(i,31+j,{"OBSERVED":"已观察","PENDING":"未届期","BLOCKED":"待核"}.get(
                b.get(n+"_status"),b.get(n+"_status","未采集")))
        s.put(i,29,"已核" if v["units"] else "待核","pass" if v["units"] else "warn")
        s.put(i,30,num(a.get("cornerstone_units")),"int")
    if deals:
        s.table(6,6+len(deals),len(widths))
        s.alerts.append((f"G7:H{6+len(deals)}",'NOT(ISNUMBER($G7))'))
    else:
        missing(s,7,"本期未载入相应发行明细。")
    return s


def allocations(m,t,lookup):
    s = sheet(2,[16,12,30,13,18,18,17,16,16,15],m,
              "核心 IPO 逐家均分。金额榜只用已核项目，完整市场份额须等全部项目和年表覆盖核准后显示。")
    s.header(6,"上市日|代码|保荐人|联席家数|发行额 · 亿|分摊额 · 亿|已核样本占比|全市场占比|来源|月份")
    rows = t["sponsor_deal_allocation"]
    last = len(rows)+6
    total = num(m["league"]["ytd"]["allocated_hkd"])
    links = {(key(d),d["sponsor"]):d for d in t["sponsors"]}
    for i,d in enumerate(rows,7):
        k = lookup[key(d)]
        s.put(i,1,day(d["date"]))
        s.put(i,2,d["code"],"id")
        s.put(i,3,d["sponsor"])
        s.put(i,4,int(d["sponsor_count"]),"int")
        s.put(i,5,scaled(d["gross_hkd"]),"refmoney",f"'发行明细'!H{k}")
        val = num(d["gross_hkd"])/int(d["sponsor_count"]) if d["gross_hkd"] else None
        s.put(i,6,scaled(val),"calcmoney",f'IF(AND(ISNUMBER(E{i}),D{i}>0),E{i}/D{i},"")')
        s.put(i,7,val/total if val else None,"calcpct",
              f'IF(AND(ISNUMBER(F{i}),SUM(F$7:F{last})>0),F{i}/SUM(F$7:F{last}),"")')
        if m["league"]["ytd"]["complete"]:
            s.put(i,8,val/total,"calcpct",f'IF(COUNT(F$7:F{last})={len(rows)},G{i},"")')
        src = links[key(d),d["sponsor"]]
        s.link(i,9,src["cn_cell"],src["cn_url"])
        s.put(i,10,d["date"][:7],"text",f'TEXT(A{i},"yyyy-mm")')
    s.table(6,last,10)
    if not rows:
        missing(s,7,"没有年内核心 IPO 保荐记录。")
    s.section(last+3,"核心 IPO 排名    /    按项目宗数及未舍入分摊金额分别排名")
    s.header(last+4,"窗口|宗数排名|保荐人|宗数|金额名次|已核金额 · 亿|样本占比|全市场占比|已核宗数|核心宗数")
    money = {(v["period"],v["sponsor"]):v for v in t["sponsor_rank_allocated_proceeds"]}
    for i,v in enumerate(t["sponsor_rank_core_ipo"],last+5):
        w = money.get((v["period"],v["sponsor"]),{})
        s.put(i,1,"当月" if v["period"]=="month" else "年内")
        s.put(i,2,int(v["rank"]),"int")
        s.put(i,3,v["sponsor"])
        s.put(i,4,int(v["mandates"]),"int")
        s.put(i,5,num(w.get("rank")),"int")
        s.put(i,6,scaled(w.get("allocated_hkd")),"money")
        numbers(s,i,7,w,"verified_share/pct market_share/pct")
        numbers(s,i,9,v,"covered_deals/int core_deals/int")
    return s


def cornerstone(m,t,lookup):
    s = sheet(3,[16,12,46,18,15,18,18,18,16,23],m,
              "按披露的投资者名称保留明细。占比以该宗绿鞋前股数为分母，名称及未披露总计的分配表仍需复核。")
    s.header(6,"上市日|代码|基石投资者|获配股数|发行价|金额 · 亿|占发售量|核对状态|配发依据|名称复核")
    rows = t.get("cornerstones",[])
    for i,v in enumerate(rows,7):
        k = lookup[key(v)]
        s.put(i,1,day(v["date"]))
        s.put(i,2,v["code"],"id")
        s.put(i,3,v["name"])
        s.put(i,4,int(v["units"]),"int")
        price = num(v["amount_hkd"])/int(v["units"])
        s.put(i,5,price,"refpx",f"'发行明细'!F{k}")
        s.put(i,6,scaled(v["amount_hkd"]),"calcmoney",f'IF(COUNT(D{i}:E{i})=2,D{i}*E{i}/100000000,"")')
        s.put(i,7,num(v["offer_share"]),"refpct",f"""IF('发行明细'!G{k}>0,D{i}/'发行明细'!G{k},"")""")
        ok = v["allocation_status"]=="TOTAL_MATCHED"
        s.put(i,8,"总数一致" if ok else "待核行和","pass" if ok else "warn")
        s.link(i,9,"第 "+v["page"]+" 页",v["url"])
        s.put(i,10,"名称待核" if v["name_status"] else "已记录","warn" if v["name_status"] else "text")
    s.table(6,len(rows)+6,10)
    if not rows:
        missing(s,7,"未取得基石明细。请检查研究范围及披露原件。")
    return s


def market(m,t,lookup):
    s = sheet(4,[16,12,16,12,15,14,14,17,20,17,14,14,15,15,15,15,13,13,13,13,13],m,
              "按实际交易日计数。换手率以发行后总股本为分母，超额回报以恒指为基准。单源与成交额冲突须复核。")
    s.header(6,"上市日|代码|交易日|第几日|核对状态|发行价|收盘价|成交股数|成交额 · 港元|上市股本|换手率|上市回报|恒指收盘|恒指基期|恒指回报|超额回报|行情一|行情二|行情三|金额来源一|金额来源二")
    prices = {key(r):num(r["price"]) for r in t.get("market_returns",[])}
    rows = t.get("market_daily",[])
    for i,v in enumerate(rows,7):
        s.put(i,1,day(v["date"]))
        s.put(i,2,v["code"],"id")
        s.put(i,3,day(v["day"]))
        s.put(i,4,num(v["session"]),"int")
        ok = v["status"]=="MATCHED"
        s.put(i,5,"多源一致" if ok else v["status"],"pass" if ok else "warn")
        k = lookup.get(key(v))
        s.put(i,6,prices[key(v)],"refpx" if k else "px",f"'发行明细'!F{k}" if k else None)
        numbers(s,i,7,v,"close/px volume/int amount/money issued/int")
        s.put(i,11,num(v["turnover"]),"calcpct",f'IF(AND(J{i}>0,ISNUMBER(H{i})),H{i}/J{i},"")')
        s.put(i,12,num(v["return"]),"calcpct",f'IF(AND(F{i}>0,ISNUMBER(G{i})),G{i}/F{i}-1,"")')
        numbers(s,i,13,v,"hsi/money hsi_base/money")
        s.put(i,15,num(v["benchmark_return"]),"calcpct",f'IF(AND(N{i}>0,ISNUMBER(M{i})),M{i}/N{i}-1,"")')
        s.put(i,16,num(v["excess"]),"calcpct",f'IF(COUNT(L{i},O{i})=2,L{i}-O{i},"")')
        for j,src in enumerate(v["sources"].split("|")[:3],17):
            s.link(i,j,"原文",source(m,src))
        for j,src in enumerate(v["amount_source"].split("|")[:2],20):
            s.link(i,j,"成交额",source(m,src))
    s.table(6,6+len(rows),21)
    if rows:
        s.alerts.append((f"I7:I{6+len(rows)}","AND(ISNUMBER($D7),NOT(ISNUMBER(I7)))"))
    if not rows:
        missing(s,7,"没有可用交易日，检查行情采集范围。")
    r = 9+len(rows)
    s.section(r,"各上市月份交易表现    /    仅按有效观察计算")
    s.header(r+1,"上市月|期限|上市宗数|有效|未届期|待核|破发|破发率|平均回报|多源一致")
    for i,v in enumerate(t.get("market_monthly",[]),r+2):
        s.put(i,1,v["month"])
        s.put(i,2,v["horizon"])
        numbers(s,i,3,v,"total/int valid/int pending/int blocked/int below/int")
        s.put(i,8,num(v["break_rate"]),"calcpct",f'IF(D{i}>0,G{i}/D{i},"")')
        numbers(s,i,9,v,"mean_return/pct matched_n/int")
    return s


def pipeline(m,t):
    s = sheet(5,[17,18,17,39,18,17,18,18,17,19,16,17,18],m,
              "月末存量取港交所报告。申请文件按可见样本统计，备案按公开日期。未到月末或未见官方报告时存量留空。",1)
    s.header(6,"期间|月末状态|官方截至日|主板在审|GEM 在审|合计在审|获批待挂牌|申请企业|重递候选|PHIP 企业|备案企业|新增上市|月报")
    monthly = {v["month"]:v for v in t.get("pipeline_monthly",[])}
    queue = t.get("pipeline_queue",[])
    for i,v in enumerate(queue,7):
        s.put(i,1,v["month"])
        s.put(i,2,{"REPORTED":"已披露","OPEN_MONTH":"未到月末"}.get(v["status"],v["status"]),
              "pass" if v["status"]=="REPORTED" else "warn")
        s.put(i,3,day(v["observed"]))
        numbers(s,i,4,v,"main_active/int gem_active/int active/int approved/int")
        numbers(s,i,8,monthly.get(v["month"],{}),"ap_issuers/int refile_candidates/int phip_issuers/int hk_issuers/int")
        s.put(i,12,num(v["new_listings"]),"int")
        s.link(i,13,"港交所",source(m,v["source"]))
    if not queue:
        missing(s,7,"未采集申请与备案。")
    r = 9+len(queue)
    docs = t.get("pipeline_documents",[])
    notices = t.get("pipeline_notices",[])
    s.section(r,"公开文件与备案    /    同一申请可有多个版本，未取得原文时链接至索引")
    s.header(r+1,"公开日|文件|申请或备案号|企业|板块或类别|里程碑|签发日|原文或索引|文件标题")
    for i,v in enumerate(docs+notices,r+2):
        s.put(i,1,day(v.get("day") or v.get("published")))
        s.put(i,2,v.get("kind","备案"))
        s.put(i,3,v.get("application_id") or v.get("notice_id"),"id")
        s.put(i,4,v["issuer"])
        s.put(i,5,v.get("board") or v.get("category"))
        s.put(i,6,v.get("milestone"))
        s.put(i,7,day(v.get("signed")))
        s.link(i,8,"原文" if v["url"] else "索引",v["url"] or source(m,v["source"]))
        s.put(i,9,v.get("label") or v.get("title"),"text")
    s.table(r+1,r+1+len(docs)+len(notices),9)
    r += 3+len(docs)+len(notices)
    s.section(r,"申请档案    /    状态以索引观察日为准")
    s.header(r+1,"递交日|板块|申请号|企业|前次申请号|前次递交日|分类|可见状态|状态观察日|首次 AP|首次 PHIP|索引")
    for i,v in enumerate(t.get("pipeline_applications",[]),r+2):
        for j,k in enumerate("posted board application_id issuer prior_id prior_posted classification status status_observed first_ap first_phip".split(),1):
            s.put(i,j,day(v[k]) if j in (1,6,9,10,11) else v[k])
        s.link(i,12,"来源",source(m,v["source"]))
    return s


def ranks(m,t):
    s = sheet(9,[15,29,17,16,16,25,16,16,20,18],m,
              "全口径覆盖有保荐人的上市项目。按滚动 24 个月席位降序，同数并列。下方附逐单来源和核心 IPO 中介榜。",1)
    s.header(6,"名次|保荐人|滚动 24 月|滚动 12 月|年初至今")
    ranking = t["sponsor_rank_all_mandates"]
    end = len(ranking)+6
    for i,v in enumerate(ranking,7):
        s.put(i,1,int(v["rank"]),"calcint",f"RANK(C{i},C$7:C{end},0)")
        s.put(i,2,v["sponsor"])
        first,stop = end+4,end+3+len(t["sponsors"])
        for j,(label,stamp) in enumerate(zip(("m24","m12","ytd"),m["periods"]),3):
            since = (day(stamp)-date(1899,12,30)).days
            s.put(i,j,int(v[label]),"calcint",
                  f'COUNTIFS(B{first}:B{stop},B{i},A{first}:A{stop},">="&{since})')
    s.section(end+2,"全口径席位明细    /    每名联席保荐人各计一席")
    s.header(end+3,"上市日|保荐人|代码|上市方式|中文原表|披露名称|英文原表|补充证据|发行人")
    issuers = {key(v):v["issuer"] for v in t["listings"]}
    for i,v in enumerate(t["sponsors"],end+4):
        s.put(i,1,day(v["date"]))
        s.put(i,2,v["sponsor"])
        s.put(i,3,v["code"],"id")
        s.put(i,4,v["type"])
        s.link(i,5,v["cn_cell"],v["cn_url"])
        s.put(i,6,v["filed_name"])
        s.link(i,7,v["en_cell"],v["en_url"])
        s.link(i,8,"补充原文",v["extra"])
        s.put(i,9,issuers[key(v)])
    s.table(end+3,end+3+len(t["sponsors"]),9)
    r = end+len(t["sponsors"])+5
    s.section(r,"核心 IPO 中介榜    /    发行人首列一般法律顾问，按法域分别计数")
    s.header(r+1,"窗口|角色|名次|机构|项目数|已识别宗数|核心宗数|样本占比|核心覆盖率")
    for i,v in enumerate(t.get("adviser_rank_core_ipo",[]),r+2):
        s.put(i,1,"年内" if v["period"]=="ytd" else "当月")
        s.put(i,2,ROLE[v["role"]])
        s.put(i,3,int(v["rank"]),"int")
        s.put(i,4,v["firm"])
        numbers(s,i,5,v,"deals/int covered/int core/int share_of_covered/pct coverage_of_core/pct")
    return s


def premium(m,t):
    s = sheet(7,[17,17,18,18,15,15,14,15,14,15,15,15],m,
              "A 股溢价为指数除以 100 减 1，H 股隐含折价为 1 减 100 除以指数。两者的比较基准不同。",1)
    s.header(6,"交易日|HSAHP|A 股溢价|H 股隐含折价|数据源|横轴标签")
    rows = t["hsahp"]
    for i,v in enumerate(rows,7):
        x = num(v["close"])
        if not x or x<0:
            raise ValueError("invalid HSAHP level")
        s.put(i,1,day(v["date"]))
        s.put(i,2,x,"money")
        s.put(i,3,x/100-1,"calcpct",f'IF(B{i}>0,B{i}/100-1,"")')
        s.put(i,4,1-100/x,"calcpct",f'IF(B{i}>0,1-100/B{i},"")')
        s.link(i,5,"恒生指数",source(m,"hsahp") or INDEX)
        # Sparse labels keep the axis legible without dropping daily observations.
        interval = max(1,(len(rows)+5)//6)
        if (i-7)%interval==0:
            s.put(i,6,v["date"][5:])
    if rows:
        s.charts.append(((6,6,12,22),7,6+len(rows),[("HSAHP",6,2,NAVY)]))
    else:
        missing(s,7,"指数缺失，未计算溢价或折价。")
    return s


def trends(m,t,deals,old,logs):
    s = sheet(6,[15]+[17]*8,m,
              "单位为亿港元。按快照中已核股数计算。累计为已核小计，年份覆盖不足时不作完整市场比较。空白表示缺数或尚未到期。",1)
    current = int(m["as_of"][:4])
    yrs = list(range(current-3,current+1))
    s.header(6,"月份|"+"|".join(f"{y} 单月" for y in yrs)+"|"+"|".join(f"{y} 累计" for y in yrs))
    for r in range(7,19):
        s.put(r,1,f"{r-6:02d} 月")
    series = []
    for j,year in enumerate(yrs):
        items,tab = (deals,TABS[1]) if year==current else (old,TABS[8])
        last = max(7,len(items)+6)
        months = f"'{tab}'!K7:K{last}"
        amounts = f"'{tab}'!H7:H{last}"
        running = None
        for i in range(1,13):
            r = i+6
            stamp = f"{year}-{i:02d}"
            active = next((b for b in [m]+logs if b["periods"][0][:7]<=stamp<=b["as_of"][:7]),None)
            if not active:
                continue
            rows = [v for v in items if v["date"].startswith(stamp)]
            values = [scaled(v["hkd"]) for v in rows if v["hkd"]]
            empty = not rows and year not in active["unconfirmed_years"]
            if values or empty:
                val = sum(values,D(0))
                running = (running or 0)+val
                formula = f'SUMIF({months},"{stamp}",{amounts})'
                if not empty:
                    formula = f'IF(COUNTIFS({months},"{stamp}",{amounts},">0")>0,{formula},"")'
                s.put(r,2+j,val,"refmoney",formula)
            if running is not None:
                c = col(2+j)
                s.put(r,6+j,running,"calcmoney",f'IF(COUNT({c}7:{c}{r})>0,SUM({c}7:{c}{r}),"")')
        if running is not None:
            series.append((str(year),1,6+j,("7F95AF","109388",NAVY,RED)[j]))
    if series:
        s.charts.append(((0,20,9,36),7,18,series))
    s.section(20,"年内累计募资    /    亿港元，已核样本")
    s.section(38,"行业分布    /    样本份额按各项已核金额分别计算")
    s.header(39,"期间|行业|项目数|家数占比|金额宗数|募资额 · 亿|样本份额|市值宗数|市值 · 亿")
    for i,v in enumerate(t.get("industry_summary",[]),40):
        s.put(i,1,"当月" if v["period"]=="month" else "年内")
        s.put(i,2,v["sector"])
        numbers(s,i,3,v,"deals/int count_share/pct proceeds_n/int")
        last = max(7,6+len(deals))
        criteria = f"'发行明细'!E7:E{last},B{i}"
        if v["period"]=="month":
            month = m["as_of"][:7]
            criteria += f",'发行明细'!K7:K{last}," + f'"{month}"'
        for j,field,c in ((6,"proceeds_hkd","H"),(9,"cap_hkd","M")):
            field_range = f"'发行明细'!{c}7:{c}{last}"
            s.put(i,j,scaled(v[field]),"refmoney",f'IF({col(j-1)}{i}>0,SUMIFS({field_range},{criteria}),"")')
        numbers(s,i,7,v,"proceeds_sample_share/pct cap_n/int")

    return s


def diagnostics(m,t,logs):
    for name in ("market_issues","profile_issues","pipeline_issues"):
        for v in t.get(name,[]):
            yield ({"market_issues":"交易行情","profile_issues":"发行明细","pipeline_issues":"申请进度"}[name],
                   v.get("code",v.get("detail","")),v.get("day",v.get("date","")),
                   v.get("field","")+" "+v["reason"]+"  "+v.get("detail",v.get("source","")))
    for v in m["problems"]:
        yield "采集核对",v["source"],m["as_of"],v["message"]
    for v in t["excluded"]:
        yield "范围剔除",v["code"],v["date"],v["reason"]
    for v in [m]+logs:
        yield "快照",v["as_of"],v["status"],f"{v['run_id']}   /   {v['available_at']}   /   覆盖待核年份 {v['unconfirmed_years']}"


def overview(m,t,deals,logs,gaps):
    s = sheet(0,[18,18,18,18,18,18,18,18],m,"",0,3)
    end = m["as_of"]
    month = end[:7]
    yearly = m["stats"]["ytd"]
    known = yearly["core"]-yearly["missing"]
    a = m["stats"]["month"]
    last = max(len(deals)+6,7)
    amount = f"'发行明细'!H7:H{last}"
    dates = f"'发行明细'!K7:K{last}"
    total = scaled(yearly["verified_subtotal_hkd"])
    now = scaled(a["verified_subtotal_hkd"])
    alloc = f"'保荐份额'!F7:F{max(7,6+len(t['sponsor_deal_allocation']))}"
    shares = alloc.replace("!F","!G").replace(":F",":G")
    points = t["hsahp"]
    quote = points[-1] if points else None
    status = "待核" if gaps else "已核"
    s.rows[3][1] = (f"{status}    /    年内 {known} 宗已核金额，{yearly['missing']} 宗待补。"
                    "金额仅含已核样本。下列导航可跳转至各表，空白不代表零。","warn" if gaps else "pass",None)
    s.link(4,1,"来源索引","'月度总览'!A35",internal=True)
    s.link(4,7,"核对记录","'月度总览'!A29",8,True)
    s.heights[7] = 34
    kpis = [("当月已核募资  /  亿港元",now,"money",
             f'IF(COUNTIFS({dates},"{month}",{amount},">0")>0,SUMIF({dates},"{month}",{amount}),"")'),
            ("年内已核募资  /  亿港元",total,"money",f'IF(COUNT({amount})>0,SUM({amount}),"")'),
            ("年内核心 IPO  /  宗",yearly["core"],"int",f"COUNT('发行明细'!A7:A{last})"),
            ("H 股隐含折价",1-100/num(quote["close"]) if quote else None,"pct",
             f"""'AH 溢价'!D{6+len(points)}""" if quote else None)]
    for i,(label,value,fmt,formula) in enumerate(kpis):
        c = 1+i*2
        s.span(6,c,c+1,label,"header")
        s.span(7,c,c+1,value,"big"+fmt,formula)
    s.section(9,"01    /    质量检查    ·    左侧由明细重算，右侧为独立对照或快照原值")
    s.header(10,"检查项目|重算|对照|差额|状态|单位|口径|来源")
    tests = [
        ("年内募资","C7",total,None,total,"亿港元","发行清单",1),
        ("保荐人分摊",f'IF(COUNT({alloc})>0,SUM({alloc}),"")',scaled(m["league"]["ytd"]["allocated_hkd"]),
         "C7",total,"亿港元","已核项目",2),
        ("分摊份额",f'IF(COUNT({shares})>0,SUM({shares}),"")',1 if known else None,None,1,"占比","样本内",2),
        ("当月募资","A7",now,None,now,"亿港元","发行清单",1),
        ("已核金额宗数",f"COUNT({amount})",known,None,yearly["core"],"宗","全部核心",1),
        ("全口径席位",f"SUM('保荐人排名'!C7:C{6+len(t['sponsor_rank_all_mandates'])})",
         m["seats"][0],None,len(t["sponsors"]),"席","滚动 24 月",9)]
    for r,(label,f,x,g,y,unit,note,tab) in enumerate(tests,11):
        delta = x-y if x is not None and y is not None else None
        fmt = "pct" if unit=="占比" else "money" if unit=="亿港元" else "int"
        s.put(r,1,label)
        s.put(r,2,x,"ref"+fmt,f)
        s.put(r,3,y,("calc" if g else "")+fmt,g)
        s.put(r,4,delta,"calc"+fmt,f'IF(COUNT(B{r}:C{r})=2,B{r}-C{r},"")')
        result = "缺数" if delta is None else "一致" if abs(delta)<D("0.0000000001") else "待核"
        s.put(r,5,result,"pass" if result=="一致" else "warn",
              f'IF(ISNUMBER(D{r}),IF(ABS(D{r})<0.0000000001,"一致","待核"),"缺数")')
        s.put(r,6,unit)
        s.put(r,7,note)
        s.link(r,8,TABS[tab],f"'{TABS[tab]}'!A1",internal=True)
    s.alerts.append(("D11:E16",'$E11<>"一致"'))
    s.section(18,"02    /    当月交易表现    ·    各观察期只统计已取得收盘价的项目")
    s.header(19,"期限|总数|有效|未届期|待核|破发|破发率|平均回报")
    market_rows = [v for v in t.get("market_monthly",[]) if v["month"]==month]
    for i,v in enumerate(market_rows,20):
        s.put(i,1,v["horizon"])
        s.put(i,2,int(v["total"]),"int")
        c = {"D1":"Z","D5":"AA","D20":"AB"}[v["horizon"]]
        returns = f"'发行明细'!{c}7:{c}{last}"
        s.put(i,3,int(v["valid"]),"refint",f'COUNTIFS({dates},"{month}",{returns},"<>")')
        numbers(s,i,4,v,"pending/int blocked/int")
        s.put(i,6,int(v["below"]),"refint",f'COUNTIFS({dates},"{month}",{returns},"<0")')
        s.put(i,7,num(v["break_rate"]),"calcpct",f'IF(C{i}>0,F{i}/C{i},"")')
        s.put(i,8,num(v["mean_return"]),"refpct",f'IF(C{i}>0,AVERAGEIF({dates},"{month}",{returns}),"")')
    if not market_rows:
        missing(s,20,"没有当月行情样本。")
    s.section(24,"03    /    工作表导航    ·    共 10 张，点击表名跳转")
    for i,name in enumerate(TABS[1:]):
        c = (1,4,7)[i%3]
        s.link(25+i//3,c,f"{i+2:02d}    {name}",f"'{name}'!A1",min(8,c+2),True)
    s.section(29,"04    /    数据范围与版本")
    note = "  ·  ".join(gaps) or "当前采集及历史覆盖检查通过"
    s.span(30,1,8,note,"warn" if gaps else "pass")
    s.heights[30] = 36
    s.span(31,1,8,"当期批次    "+m["run_id"]+"     /     快照可用时间    "+m["available_at"])
    delta = t["delta"]
    base = delta.get("base_run_id")
    s.span(32,1,8,(f"对比批次   {base}    /    事件 {len(delta['events'])} 条，原件变动 {len(delta['source_changes'])} 份"
                   if base else "首次冻结，尚无上一期可比快照。"))
    coverage = m.get("aftermarket",{})
    s.span(33,1,8,"行情起点  "+coverage.get("start","未采集")+"    /    行业建议待审 "+
           str(m.get("profiles",{}).get("sectors",{}).get("SUGGESTED",0))+
           " 宗    /    修订及缺口列在来源表后。")
    s.section(35,"05    /    主要来源    ·    文件原始日期和观察日分列")
    r = 36
    for k in (end[:4]+"Chi",end[:4]+"tc","hsahp","hsi"):
        entry = m["sources"].get(k,{})
        stamp = {"hsahp":quote["date"] if quote else None,"hsi":m.get("aftermarket",{}).get("last_index_day")}.get(k,entry.get("data_through"))
        s.put(r,1,{"hsahp":"AH 指数","hsi":"恒生指数"}.get(k,"主板年表" if k.endswith("Chi") else "GEM 年表"))
        s.put(r,2,day(stamp))
        s.link(r,3,"原始文件",entry.get("url"))
        s.span(r,4,8,entry.get("sha256","未采集"),"text")
        r += 1
    s.section(41,"06    /    修订、来源差异与逐项待核记录")
    r = 42
    for v in delta["events"]:
        for field,pair in v["fields"].items():
            s.put(r,1,changes.NAMES.get(v["kind"],v["kind"]))
            s.put(r,2,v["date"])
            s.put(r,3,v["code"])
            s.span(r,4,8,field+"   "+json.dumps(pair,ensure_ascii=False)+"  "+v.get("reason",""),"wrap")
            s.heights[r] = 48
            r += 1
    for v in delta["source_changes"]:
        s.span(r,1,3,v["name"],"text")
        s.span(r,4,8,v["before"]+" → "+v["after"],"wrap")
        s.heights[r] = 45
        r += 1
    for topic,code,stamp,detail in diagnostics(m,t,logs):
        s.put(r,1,topic)
        s.put(r,2,code,"id")
        s.put(r,3,stamp)
        s.span(r,4,8,detail,"wrap")
        s.heights[r] = min(180,22+17*(len(detail)//64))
        r += 1
    return s


def export(folder,path,prior=()):
    if path.suffix.lower()!=".xlsx" or path.exists():
        raise ValueError("choose a new .xlsx file")
    m,t = read_snapshot(folder)
    year = m["as_of"][:4]
    deals = sorted((v for v in t["listings"] if v["date"][:4]==year and v["type"]=="ipo"),key=key)
    lookup = {key(r):i for i,r in enumerate(deals,7)}
    old,logs = add_history(m,t["listings"],prior)
    gaps = []
    if m["exit_code"]:
        gaps.append(f"当期有 {len(m['problems'])} 条采集提示")
    if logs and any(v["exit_code"] for v in logs):
        gaps.append("历史快照待核")
    if any(not v["units"] for v in old):
        gaps.append("历史股数缺失")
    intervals = [(v["periods"][0][:7],v["as_of"][:7]) for v in [m]+logs]
    if any(not any(a<=f"{y}-{i:02d}"<=b for a,b in intervals)
           for y in range(int(year)-3,int(year)) for i in range(1,13)):
        gaps.append("四年窗口未覆盖")
    for k,label in (("research","发行研究"),("profiles","行业中介"),("aftermarket","交易行情"),("pipeline","申请备案")):
        if k not in m:
            gaps.append(label+"未采集")
    if m.get("research_scope")=="month" or m.get("profiles",{}).get("scope")=="month":
        gaps.append("研究或行业仅限当月")
    sheets = [overview(m,t,deals,logs,gaps),issuance(m,t,deals),allocations(m,t,lookup),
              cornerstone(m,t,lookup),market(m,t,lookup),pipeline(m,t),trends(m,t,deals,old,logs),
              premium(m,t),issuance(m,t,old,True),ranks(m,t)]
    save(path,sheets)
    print("Workbook",path,"10 sheets",len(deals),"core IPOs",len(old),"historical IPOs",
          "PARTIAL" if gaps else "SUCCESS")
    return 2 if gaps else 0
