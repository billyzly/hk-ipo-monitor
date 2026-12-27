"""Transparent classification suggestions and role-bound intermediary attribution."""
import json
import re
from pathlib import Path
from offer_parser import compact

RULES = json.loads((Path(__file__).resolve().parents[1]/"references/profile_rules.json").read_text(encoding="utf-8"))
ROLES = ("accountant","prc_law","hk_law","consultant")


def brand(role,line):
    group = "law" if role.endswith("_law") else role
    text = re.sub("[·•‧・]","",compact(line))
    matches = [(m.start(),name) for name,rule in RULES[group].items()
               if (m:=re.search(rule,text))]
    if not matches:
        return ""
    if group=="law":
        if not re.search(r"律師|事務所|法律|^[a-z]|^諾頓羅氏",text):
            return ""
        return min(matches)[1]
    return matches[0][1] if len(matches)==1 else ""


def classify(summary):
    # Score terms close to the start of the business summary above later use cases.
    hits = {}
    for name,rule in RULES["sectors"].items():
        score,examples,counts = 0,[],{}
        for j,(page,text) in enumerate(summary):
            for m in re.finditer(rule,text):
                term = m[0]
                if counts.get(term,0)>=4:
                    continue
                counts[term] = counts.get(term,0)+1
                weight = 6 if j==0 and m.start()<550 else 3 if j==0 else 1
                # Prefer an issuer's own description over mentions of customers.
                prefix = text[max(0,m.start()-28):m.start()]
                if j==0 and re.search(r"我們(?:是|專注於|主要從事)[^。,]{0,22}$",prefix):
                    weight += 6
                # Products outrank the adjacent industries they serve.
                if term in ("專用生產設備","直接成像設備","光刻設備","手術機器人","無機粉體","粉體技術"):
                    weight *= 2
                score += weight
                if len(examples)<3:
                    examples.append([page,term,text[max(0,m.start()-25):m.end()+35]])
        if score:
            hits[name] = dict(score=score,evidence=examples)
    ranking = sorted(hits,key=lambda k:-hits[k]["score"])
    if not ranking:
        return "",hits
    top = hits[ranking[0]]["score"]
    runner = hits[ranking[1]]["score"] if len(ranking)>1 else 0
    return (ranking[0] if top>=6 and top-runner>=3 else ""),hits


ISSUER = re.compile(r"^(?:本公司|公司|我們|發行人|本集團)(?:的|之)?法律顧問")
OTHER = re.compile("保薦人|包銷商|承銷商|協調人|核數師|申報會計師|合規顧問|行業顧問|收款銀行|估值師")
SPECIAL = re.compile("制裁|出口管制|數據|網絡安全|稅務|知識產權|專項|合規|關稅")


def advisers(parties):
    result,seen = {},set()
    lines = []
    for page,group in parties:
        right = False
        for raw in group[1:]:
            cells = re.split(r"\s{3,}",raw)
            if len(cells)==2 and ISSUER.match(compact(cells[1])) and "保薦" in cells[0]:
                right = True
            if right:
                if "包銷商" in raw or "承銷商" in raw:
                    right = False
                elif len(cells)==2:
                    raw = cells[1]
            lines.append((page,compact(raw),raw))
    issuer = False
    for i,(page,label,raw) in enumerate(lines):
        if label.endswith("行業顧問") and "會計師" in label and i+1<len(lines):
            peers = re.split(r"\s{3,}",lines[i+1][2])
            if len(peers)==2:
                name = brand("consultant",peers[1])
                if name:
                    result["consultant"] = dict(name=name,page=page,raw=peers[1],heading=raw)
        if re.match(r"^(?:獨立)?行業顧問",label):
            line = raw
            if label in ("行業顧問","獨立行業顧問","行業顧問物業估值師") and i+1<len(lines):
                page,_,line = lines[i+1]
                if "會計師" in line and i+2<len(lines):
                    page,_,line = lines[i+2]
                line = re.split(r"\s{2,}",line)[0]
            name = brand("consultant",line)
            if name:
                result["consultant"] = dict(name=name,page=page,raw=line,heading=raw)
        if OTHER.search(label):
            issuer = False
        if ISSUER.match(label) and not OTHER.search(label):
            issuer = True
        if not issuer:
            continue
        if not re.search("法例|法律",label.replace("法律顧問","")):
            continue
        hk = "香港" in label
        prc = bool(re.search(r"中國(?!香港)|內地",label))
        if hk and prc and i+1<len(lines):
            # Horizontal tables need independent column anchors and firm names.
            heads = re.split(r"\s{2,}",raw)
            p,_,names = lines[i+1]
            firms = re.split(r"\s+",names)
            if len(heads)>=2 and len(firms)>=2 and compact(heads[0]).rstrip(":") in ("有關香港法律","有關香港法例","有關香港及美國法律") and compact(heads[1]).rstrip(":")=="有關中國法律":
                for role,firm,head in zip(("hk_law","prc_law"),firms,heads):
                    name = brand(role,firm)
                    if name and role not in seen:
                        result[role] = dict(name=name,page=p,raw=firm,heading=head)
                    seen.add(role)
            continue
        if hk==prc:
            continue
        if SPECIAL.search(label) and "中國及中國數據合規法律" not in label and not re.search(r"(?:中國|香港)(?:法律|法例)(?:以及|及|和|、|[(]包括)",label):
            continue
        role = "hk_law" if hk else "prc_law"
        if role in seen:
            continue
        seen.add(role)
        for p,s,line in lines[i+1:i+3]:
            if s in ("事宜:","事宜):") or s.startswith("(包括") or (label.endswith("及") and s.endswith("法律:")):
                continue
            if OTHER.search(s) or SPECIAL.search(s) or re.match(r"(?:有關|關於)",s):
                break
            name = brand(role,s)
            if name:
                result[role] = dict(name=name,page=p,raw=line,heading=raw)
                break
            if s not in ("法律顧問","方面:","法律:"):
                break
    return result
