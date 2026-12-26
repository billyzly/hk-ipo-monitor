"""Read labelled summary rows. Arithmetic can veto a match, never create one."""
import re
import csv
import io
import subprocess
import tempfile
import unicodedata
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

NUMBER = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)"
PRICE = r"[0-9]+(?:\.[0-9]+)?"
HEADER = re.compile(r"^(?:發售股份(?:及|與|和)股本|offersharesandsharecapital)[*#]?$")
STOP = re.compile(r"^(?:於?上市[時後]|已發行|禁售|基石|超額分配|超額配股的|所得款項|"
                  r"numberofissued|issuedshares|over-allocation|proceeds|lock-up|cornerstone)")
INVALID = re.compile(r"初步|初始|最高|申請|禁售|承諾|基石|已發行|超額分配|"
                     r"initial|maximum|issued|lock-?up|cornerstone|over-?allocated|applications?")
AFTER = re.compile(r"超額配股權.{0,8}行使(?:之|以)?後|行使超額配股權(?:之|以)?後|"
                   r"悉數行使超額配股權|after(?:the)?exerciseof(?:the)?over-?allotment|"
                   r"including(?:the)?over-?allotment|包括超額配股")
UNITS = re.compile(r"萬|万|千|億|亿|百萬|million|billion|thousand|港元|元|\$|%|手|\blots?\b|hkd|人民幣")
CATEGORIES = [
    ("hk", r"(?:最終)?(?:香港)?公開發售|香港發售|numberof(?:the)?hongkong|.*hongkongpublicoffering"),
    ("international", r"(?:最終)?國際(?:發售|配售)|配售(?:的?發售)?股份|numberof(?:the)?(?:international|placing)|.*internationaloffering"),
    ("reserved", r"(?:最終[一-龥]{0,6}|員工|僱員)?優先發售"),
    ("units", r"行使超額配股權前的發售股份|(?:最終)?發售股份|全球發售|(?:於)?超額配股權.{0,6}行使前|"
              r"(?:total)?numberof(?:the)?(?:final)?offershares"),
]


def compact(line):
    line = re.sub(r"附註\s*\d{1,2}(?=\s{2,})", "", line)
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", line)).lower()


def normalized_date(value):
    value = re.sub(r"\(星期.\)$", "", value.removesuffix("附註").rstrip("*#"))
    def chinese(m):
        part = m[0].translate(str.maketrans("零〇一二三四五六七八九","00123456789"))
        if "十" in part:
            tens, ones = part.split("十")
            return str(int(tens or 1)*10 + int(ones or 0))
        return part
    value = re.sub("[零〇一二三四五六七八九十]+", chinese, value)
    m = re.fullmatch(r"(\d{4})年(\d{1,2})月(\d{1,2})日", value)
    if m:
        return str(date(*map(int, m.groups())))
    for fmt in ("%Y-%m-%d", "%d%B%Y", "%B%d,%Y", "%d/%m/%Y"):
        try:
            return str(datetime.strptime(value, fmt).date())
        except ValueError:
            continue
    raise ValueError("unrecognized trading date")


def identity(lines):
    codes, dates, prices = set(), set(), set()
    for i, line in enumerate(lines):
        if line == "股份代號" and i and lines[i-1].isdigit():
            line += lines[i-1]
        line = line.replace("發售價*", "發售價")
        line = re.sub(r"港幣([\d.]+)元$", r"\1港元", line)
        code = re.fullmatch(r"(?:股份代號|stockcode):?(\d{1,5})", line)
        if code:
            codes.add(code[1].zfill(5))
        day = re.match(r"(?:開始買賣日期?|買賣開始日期?|dealingscommencementdate|"
                       r"dateofcommencementofdealings|commencementofdealings):?(.+)", line)
        if day:
            dates.add(normalized_date(day[1]))
        price = re.fullmatch(r"(?:(?:最終|固定)?發售價|最終公開發售價及國際發售價\(「發售價」\)|"
                             r"(?:final|fixed)?offerprice(?:pershare)?):?"
                             rf"(?:({PRICE})港元|(?:hk\$|hkd|港元|港幣)({PRICE}))", line)
        if price:
            prices.add(Decimal(price[1] or price[2]))
    if any(len(items) != 1 for items in (codes, dates, prices)):
        raise ValueError("missing or ambiguous code, trading day or HKD price")
    return codes.pop(), dates.pop(), prices.pop()


def split_shares(lines):
    fields, labels = {}, {}
    initial = None
    lines = [l for l in lines if not re.fullmatch(r"\(\d{1,2}\)", l)]
    # Some PDFs put the entire value column slightly above the label baseline.
    reversed_rows = bool(lines and re.fullmatch(NUMBER, lines[0]))
    for i, line in enumerate(lines):
        if re.match(r"^(?:單位|unit|inmillions|inthousands)", line) and UNITS.search(line):
            raise ValueError("scaled summary units")
        if STOP.match(line):
            break
        original = re.fullmatch(rf"(?:初步(?:提呈)?發售股份|發售股份初步)數目(?:\(在?超額(?:分配|配售)前\))?({NUMBER})", line)
        if original:
            initial = int(original[1].replace(",", ""))
        if not line or INVALID.search(line):
            continue
        kind = next((k for k, pattern in CATEGORIES if re.match(pattern, line)), None)
        if not kind or not re.search(r"股份|股數|shares", line):
            continue
        if not re.search(r"\d", line) and i+1 < len(lines):
            following = lines[i+1]
            if reversed_rows and i and re.fullmatch(NUMBER, lines[i-1]):
                line += lines[i-1]
            elif re.fullmatch(rf"(?:\([^()]*\)|[^()\d]*\))?{NUMBER}股?", following):
                line += following
        if "不多於" in line or "upto" in line:
            raise ValueError("maximum tranche, final allocation unclear")
        if AFTER.search(line) or UNITS.search(line):
            raise ValueError("wrong unit or post-greenshoe shares")
        match = re.fullmatch(rf"([^0-9]+?)({NUMBER})(?:股(?:h股|股份)?|h?shares)?[*#]?", line)
        if not match:
            continue
        n = int(match[2].replace(",", ""))
        if n > 2**63-1:
            raise ValueError("share count outside database range")
        if kind in fields and fields[kind] != n:
            raise ValueError(f"conflicting {kind} labels")
        fields[kind], labels[kind] = n, match[1]
    if initial and "units" not in fields and all(
            re.search("最終|重新分配後", labels.get(k, "")) for k in ("hk","international")):
        # An initial figure alone is never evidence of final size.
        fields["units"] = sum(fields.values())
        if fields["units"] != initial:
            raise ValueError("initial size differs from final tranche sum")
        labels["units"] = "sum of reallocated tranches"
    if not {"units","hk","international"} <= fields.keys():
        raise ValueError("incomplete labelled offer split")
    if "reserved" in fields and "不包括" not in labels["international"]:
        raise ValueError("unclear reserved tranche")
    if min(fields.values()) <= 0 or fields["units"] != fields["hk"] + fields["international"] + fields.get("reserved",0):
        raise ValueError("offer split does not reconcile")
    return fields, labels


def gross_check(lines, calculated):
    for line in lines:
        line = re.sub(r"港幣([\d,.]+)百萬元$", r"\1百萬港元", line)
        match = re.fullmatch(r"(?:所得款項總額|grossproceeds)(?:\([^)]*\))?:?(hk\$)?"
                             rf"({NUMBER}(?:\.\d+)?)(百萬港元|港元|million)?", line)
        if not match or not (match[1] or match[3] in ("百萬港元", "港元")):
            continue
        reported = Decimal(match[2].replace(",", ""))
        factor = 10**6 if match[3] in ("百萬港元", "million") else 1
        quantum = Decimal(1).scaleb(reported.as_tuple().exponent) * factor
        if abs(reported * factor - calculated) > quantum / 2:
            raise ValueError("gross proceeds differ beyond rounding")
        return str(reported * factor)
    return None


def parse(text, code, day, price, ocr_pages=()):
    pages = [[compact(line) for line in p.splitlines() if line.strip()] for p in text.split("\f")]
    records, reasons = [], []
    for page, lines in enumerate(pages, 1):
        for pos, line in enumerate(lines):
            if not HEADER.fullmatch(line):
                continue
            try:
                prefix = lines[:pos]
                if page > 1 and not any("股份代號" in x or "stockcode" in x for x in prefix):
                    prefix = pages[page-2] + prefix
                actual = identity(prefix)
                if actual != (code, str(day), Decimal(price)) or actual[2] <= 0:
                    raise ValueError("listing identity or price mismatch")
                block = lines[pos+1:] + (pages[page] if page < len(pages) else [])
                if not block:
                    raise ValueError("empty offer section")
                if AFTER.search("".join(block[:5])):
                    raise ValueError("after greenshoe")
                fields, labels = split_shares(block)
                try:
                    gross = gross_check(block, fields["units"] * actual[2])
                except ValueError as exc:
                    reasons.append(f"p{page}: {exc}")
                    gross = None
                if labels["units"] == "sum of reallocated tranches" and gross is None:
                    reasons.append("derived total lacks corroborating gross proceeds")
                records.append(dict(**fields, page=page, labels=labels, reported_gross_hkd=gross))
            except ValueError as exc:
                reasons.append(f"p{page}: {exc}")
    if not records:
        reasons.append("no complete offer summary")
    if len({(r["units"], r["hk"], r["international"]) for r in records}) > 1:
        reasons.append("conflicting summaries")
    if ocr_pages:
        reasons.append("OCR evidence requires review")
    return dict(records[0] if records else {}, status="REVIEW_REQUIRED" if reasons else "VERIFIED",
                reason=" | ".join(reasons), ocr_pages=list(ocr_pages))


def ocr_rows(tsv):
    """Reassemble independent OCR regions by baseline before reading table labels."""
    words = []
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row["level"] == "5" and row["text"]:
            height = int(row["height"])
            words.append((int(row["top"])+height/2, int(row["left"]), height, row["text"]))
    groups = []
    for y, x, h, word in sorted(words):
        if not groups or abs(y-groups[-1][0]) > max(7, h*0.65):
            groups.append((y, []))
        groups[-1][1].append((x, word))
    return "\n".join(" ".join(w for _, w in sorted(row)) for _,row in groups)


def read_pdf(path, language="auto"):
    """Preserve page/row boundaries. OCR is optional and never silently trusted."""
    def output(cmd, timeout=90):
        return subprocess.check_output(cmd, timeout=timeout, stderr=subprocess.PIPE).decode("utf-8")
    text = output(["pdftotext","-layout",str(path),"-"])
    pages = text.removesuffix("\f").split("\f")
    if language == "off" or any(HEADER.fullmatch(compact(l)) for l in text.splitlines()):
        return text, []
    blank = [i for i,p in enumerate(pages,1) if len(compact(p)) < 50]
    if not blank:
        return text, []
    if language == "auto":
        available = output(["tesseract","--list-langs"]).splitlines()
        language = "chi_tra+eng" if "chi_tra" in available else "eng"
    with tempfile.TemporaryDirectory() as tmp:
        root = str(Path(tmp)/"page")
        for i in blank:
            output(["pdftoppm","-f",str(i),"-l",str(i),"-scale-to","3000","-singlefile",
                    "-png",str(path),root])
            cmd = ["tesseract",root+".png","stdout","-l",language,"--psm"]
            rows = ocr_rows(output(cmd+["11","tsv"]))
            if not any(HEADER.fullmatch(compact(l)) for l in rows.splitlines()):
                headings = output(cmd+["6"]).splitlines()
                title = next((l for l in headings if HEADER.fullmatch(compact(l))), None)
                if title:
                    rows = re.sub(r"(?im)^(?=number of offer shares|發售股份數[量目])",
                                  title+"\n", rows, count=1)
            pages[i-1] = rows
    return "\f".join(pages), blank
