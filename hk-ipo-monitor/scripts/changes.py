"""Field-level deltas on frozen exports. Disappearance is not proof of cancellation."""
import csv
import io
import json
from collections import Counter


def facts(files):
    def rows(name):
        return csv.DictReader(io.StringIO(files[name+".csv"].decode("utf-8-sig")))
    deals = {}
    for row in rows("listings"):
        key = row["date"], row["code"]
        deals[key] = {k:row[k] for k in ("issuer","board","type","price","units","hkd",
                                        "accountant","allotment_url")}
        deals[key]["sponsors"] = []
    for row in rows("sponsors"):
        deals[row["date"], row["code"]]["sponsors"].append(row["sponsor"])
    for item in deals.values():
        item["sponsors"].sort()
    if "research.csv" in files:
        for r in rows("research"):
            deals[r["date"],r["code"]]["research"]={k:r[k] for k in
                ("public_x","international_x","issued","low_hkd","high_hkd","cornerstone_units")}
        for r in rows("cornerstones"):
            facts=deals[r["date"],r["code"]]["research"]
            facts.setdefault("investors",[]).append([r["name"],r["units"]])
    if "market_returns.csv" in files:
        for r in rows("market_returns"):
            deals[r["date"],r["code"]]["aftermarket"] = {k:v for k,v in r.items() if k.startswith("d") and k!="date"}
    if "profiles.csv" in files:
        for r in rows("profiles"):
            deals[r["date"],r["code"]]["profiles"] = {k:r[k] for k in
                ("sector","sector_status","accountant","prc_law","hk_law","consultant")}
    index = {r["date"]:r["close"] for r in rows("hsahp")}
    return deals, index


def pipeline_changes(old,prior,new,files):
    """Compare shared coverage. A missing document does not prove withdrawal."""
    if "pipeline" not in old or "pipeline" not in new:
        return
    start = max(m["pipeline"]["start"] for m in (old,new))

    def read(bundle,kind):
        data = bundle["pipeline_"+kind+".csv"].decode("utf-8-sig")
        return csv.DictReader(io.StringIO(data))

    def rows(bundle):
        result = {}
        for r in read(bundle,"applications"):
            if r["status"]!="UNKNOWN_AS_OF":
                result["status",r["board"]+"-"+r["application_id"]] = (
                    r["status_observed"],{k:r[k] for k in ("issuer","status")})
        for r in read(bundle,"documents"):
            if r["day"]>=start:
                key = (r["kind"],r["board"]+"-"+r["application_id"]+"-"+r["day"])
                result.setdefault(key,(r["day"],{"documents":[]}))[1]["documents"].append(r["label"]+" "+r["url"])
        for r in read(bundle,"notices"):
            if r["published"]>=start:
                result["notice",r["notice_id"]] = (r["published"],{k:r[k] for k in
                    ("issuer","category","signed","published","url")})
        for r in read(bundle,"queue"):
            if r["month"]>=start[:7]:
                result["queue",r["month"]] = (r["observed"] or r["month"],
                                             {k:v for k,v in r.items() if k not in ("month","source")})
        return result

    a,b = rows(prior),rows(files)
    for key in sorted(a.keys()|b.keys()):
        if key[0]=="status" and (key not in a or key not in b):
            continue
        stamp,after = b.get(key,(new["as_of"],{}))
        before = a.get(key,(None,{}))[1]
        fields = {k:[before.get(k),after.get(k)] for k in sorted(before.keys()|after.keys())
                  if before.get(k)!=after.get(k)}
        if fields:
            event = "pipeline_changed" if key in a and key in b else (
                "pipeline_missing" if key in a else "pipeline_added")
            yield dict(kind=event,date=stamp,code=":".join(key),fields=fields)


def compare(before, after):
    new, files = after
    result = dict(base_run_id=None, run_id=new["run_id"], as_of=new["as_of"],
                  status="initial", counts={}, events=[], source_changes=[])
    if not before:
        return result
    old, prior = before
    if old["as_of"] > new["as_of"] or old["run_id"] == new["run_id"]:
        raise ValueError("expected distinct runs in chronological report order")
    result.update(base_run_id=old["run_id"], base_as_of=old["as_of"], status="compared")
    left, a = facts(prior)
    right, b = facts(files)
    events = result["events"]
    reasons = {(r["day"],r["code"]):r.get("reason") for r in new.get("reused_terms",[])}
    for day, code in sorted(left.keys() | right.keys()):
        key = day, code
        if key not in left:
            kind = "added" if day > old["as_of"] else "late_addition"
        elif key not in right:
            if day < new["periods"][0]:
                kind = "window_exit"
            elif int(day[:4]) in new["unconfirmed_years"]:
                kind = "coverage_gap"
            else:
                kind = "removal_pending"
        else:
            kind = "revised"
        x, y = left.get(key, {}), right.get(key, {})
        for field in ("research","aftermarket","profiles"):
            if x and y and not (field in x and field in y):
                x.pop(field,None)
                y.pop(field,None)
        delta = {field:[x.get(field),y.get(field)] for field in sorted(x.keys() | y.keys())
                 if x.get(field) != y.get(field)}
        if delta:
            event = dict(kind=kind, date=day, code=code, fields=delta)
            if reasons.get(key) and "units" in delta:
                event["reason"] = reasons[key]
            events.append(event)
    for day in sorted(a.keys() & b.keys()):
        if a[day] != b[day]:
            events.append(dict(kind="index_revised", date=day, code="HSAHP",
                               fields={"close":[a[day],b[day]]}))
    events.extend(pipeline_changes(old,prior,new,files))
    for key in sorted(old["sources"].keys() & new["sources"].keys()):
        x, y = (m["sources"][key]["sha256"] for m in (old,new))
        if x != y:
            result["source_changes"].append(dict(name=key, before=x, after=y))
    result["counts"] = dict(Counter(e["kind"] for e in events))
    return result


NAMES = {"pipeline_changed":"申请或备案更新","pipeline_missing":"文件缺失待核","pipeline_added":"申请或备案新增",
         "added":"新增","late_addition":"补录","revised":"修订","index_revised":"指数修订",
         "removal_pending":"撤销待核","coverage_gap":"来源覆盖待核","window_exit":"窗口移出"}


def show(value):
    text = ", ".join(value) if isinstance(value, list) else str(value or "—")
    return text.replace("\n"," ").replace("\r"," ").replace("`","'").replace("<","＜")


def write(folder, report):
    lines = ["# 新增、撤销与修订记录", "", f"本期 {report['as_of']} · {report['run_id']}", ""]
    if report["base_run_id"]:
        lines.extend([f"基准 {report['base_as_of']} · {report['base_run_id']}", "",
                      "记录消失须核对撤销公告。字段变动可能来自补录或解析规则变化。", ""])
        if not report["events"]:
            lines.append("上市明细、保荐人和同日指数收盘值未发现变动。")
        for event in report["events"]:
            values = []
            for field, (a, b) in event["fields"].items():
                values.append(f"{field} `{show(a)}` → `{show(b)}`")
            if event.get("reason"):
                values.append(f"更正依据 `{show(event['reason'])}`")
            lines.append(f"- {NAMES[event['kind']]} {event['date']} {event['code']}　" + "，".join(values))
        lines += ["", f"同名来源中有 {len(report['source_changes'])} 份内容变动，详见 changes.json。"]
    else:
        lines.append("首次冻结，尚无同期或上期基准。")
    (folder/"changes.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    (folder/"changes.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
