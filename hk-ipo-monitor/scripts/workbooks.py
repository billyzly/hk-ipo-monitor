"""Read HKEX and optional legacy workbooks by header, without executing formulas."""
import csv
import re
import unicodedata
import zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal
from xml.etree import ElementTree as ET


class SchemaError(ValueError):
    pass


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


BOARD = {
    "day": r"上市日期|dateoflisting|listingdate",
    "code": r"股份代號|股票代碼|stockcode",
    "name": r"上市時公司名稱|公司名稱|公司$|companyname",
    "sponsor": r"保薦人|sponsor",
    "accountant": r"申報會計師|reportingaccountant",
    "price": r"上市發售價|發售價|iposubscriptionprice|offerprice",
    "amount": r"集資額|fundsraised",
    "method": r"上市方法|methodoflisting"
}
PRIOR = {
    "day": r"上市日|listingdate|date$",
    "code": r"(?:股份|股票)?(?:代码|代號)|(?:stock)?code$",
    "price": r"发行价|發售價|offerprice|price$",
    "units": r"发售单位数|发售股数|绿鞋前股数|發售股數|units$",
    "url": r"配发(?:原表|原文|结果|依据)|配發結果|allotmenturl|url$"
}


def columns(row, patterns):
    result = {}
    for col, label in row.items():
        label = re.sub(r"[\s_]", "", clean(label)).lower()
        for field, pattern in patterns.items():
            if re.match(pattern, label):
                if field in result:
                    raise SchemaError(f"ambiguous header: {field}")
                result[field] = col
    return result


def read_board(path, gem, start, end, year, meta):
    rows = list(table(path))
    required = {"day", "code", "name", "sponsor", "price", "method" if gem else "amount"}
    prev = {}
    for i, row in rows[:40]:
        title = " ".join(row.values())
        match = re.search(r"(?:年份\s*[:：]\s*|Year\s+|^)(20\d\d)(?:年|\s)", title, re.I)
        if match and int(match[1]) != year:
            raise SchemaError(f"unexpected report year {match[1]}")
        stamp = re.search(r"截至\s*(\d{4})年\s*(\d+)月\s*(\d+)日", title)
        en = re.search(r"up to (\d+ [A-Za-z]+ \d{4})", title, re.I)
        if stamp:
            meta["data_through"] = str(date(*map(int, stamp.groups())))
        if en:
            meta["data_through"] = str(datetime.strptime(en[1], "%d %B %Y").date())
        merged = {k: prev.get(k, "") + row.get(k, "") for k in prev.keys() | row.keys()}
        cols = columns(row, BOARD)
        if not required <= cols.keys():
            cols = columns(merged, BOARD)
        if required <= cols.keys():
            break
        prev = row
    else:
        raise SchemaError("unrecognized or incomplete HKEX headers")
    meta.update(columns=cols, header_row=i)
    result = {}
    for line, raw in rows:
        if line <= i:
            continue
        data = {k: clean(raw.get(c, "")) for k, c in cols.items()}
        code = data["code"]
        if not re.fullmatch(r"[0-9]{1,5}", code):
            if data["day"].isdigit():
                raise SchemaError(f"invalid code at row {line}")
            continue
        day = excel_date(data["day"])
        if day.year != year:
            raise SchemaError(f"unexpected listing year at row {line}")
        if not start <= day <= end:
            continue
        key = day, code.zfill(5)
        if key in result or not data["name"]:
            raise ValueError(f"duplicate listing or blank name at row {line}")
        result[key] = line, data
    meta["in_window"] = len(result)
    return result


def add_term(verified, day, code, px, n, url):
    if not re.fullmatch(r"[0-9]{1,5}", code):
        raise ValueError(f"invalid code {code}")
    if not re.fullmatch(r"https://(?:www[12]?\.)?hkexnews\.hk/[^\s]+", url, re.I):
        raise ValueError(f"missing HKEX evidence for {code}")
    day = excel_date(day) if day.isdigit() else date.fromisoformat(day)
    price = Decimal(px).quantize(Decimal("0.000001"))
    units = int(n)
    if not price.is_finite() or price <= 0 or units <= 0:
        raise ValueError(f"invalid offer terms for {code}")
    key = day, code.zfill(5), price
    if key in verified and verified[key][0] != units:
        raise ValueError(f"conflicting units {code}")
    verified[key] = (units, url)


def carry(path):
    """Import reviewed facts only. Raw candidate files have no accepted status."""
    verified = {}
    if not path:
        return verified
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if row["status"] == "VERIFIED":
                    add_term(verified, *(row[k].strip() for k in
                                         ("date", "code", "price", "units", "allotment_url")))
    else:
        with zipfile.ZipFile(path) as z:
            for filename in z.namelist():
                m = re.fullmatch(r"xl/worksheets/sheet(\d+).xml", filename)
                if not m:
                    continue
                rows = list(table(path, int(m[1])))
                if not any(re.fullmatch(PRIOR["units"], x) for _, row in rows for x in row.values()):
                    continue
                rel = f"xl/worksheets/_rels/sheet{m[1]}.xml.rels"
                targets = {t.get("Id"): t.get("Target") for t in ET.fromstring(z.read(rel))} if rel in z.namelist() else {}
                rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
                links = {x.get("ref"): targets.get(x.get(rid))
                         for x in ET.fromstring(z.read(filename)).findall(".//{*}hyperlink")}
                cols = None
                for j, row in rows:
                    if any(re.fullmatch(PRIOR["units"], x) for x in row.values()):
                        cols = columns(row, PRIOR)
                        if set(cols) == {"units", "url"} and cols["units"] == "G":
                            # Compatibility with early sheets lacking key labels.
                            if (m[1], cols["url"]) in {("2", "W"), ("2", "AK"), ("9", "K")}:
                                cols.update(day="D" if m[1] == "2" else "B",
                                            code="B" if m[1] == "2" else "C", price="F")
                        if set(cols) != set(PRIOR):
                            cols = None
                        continue
                    if not cols or not row.get(cols["code"], "").strip().isdigit():
                        continue
                    day, code, px, n = (row.get(cols[k], "").strip() for k in ("day","code","price","units"))
                    url = links.get(cols["url"] + str(j)) or row.get(cols["url"], "")
                    if n and url.startswith("https://"):
                        add_term(verified, day, code, px, n, url)
    if not verified:
        raise ValueError("no verified terms with HKEX evidence found")
    return verified
