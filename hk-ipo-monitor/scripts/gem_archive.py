"""Confirm an empty GEM year only from an identified HKEX year-end report."""
import json
import re
from datetime import date, timedelta
from html import unescape
from pathlib import Path

ARCHIVES = json.loads((Path(__file__).resolve().parents[1]/"references/gem-archives.json").read_text())


def read_empty_year(path, year, meta):
    archive = ARCHIVES[str(year)]
    through = date.fromisoformat(archive["date"])
    end = date(year, 12, 31)
    if meta["url"] != archive["url"] or not 0 <= (end-through).days <= 2 or any(
            (through + timedelta(days=i)).weekday() < 5 for i in range(1, (end-through).days+1)):
        raise ValueError("unconfirmed GEM year-end report")
    doc = path.read_text(encoding="utf-8")
    stamp = f"{through.day} December {year}"
    if stamp not in doc or "Report on Initial Public Offering Applications" not in doc:
        raise ValueError("incorrect year or report topic")
    tables = re.findall(r"<table\b.*?</table>", doc, re.S | re.I)
    found = []
    previous = ""
    for table in tables:
        text = " ".join(unescape(re.sub(r"<[^>]*>", " ", table)).split())
        if not text:
            continue
        heading = "Main Board GEM Total "
        summary = (text.startswith(heading + "Number of listed companies") and
                   f"As at 1 January {year}" in text and f"As at {stamp}" in text)
        continuation = (previous.startswith(heading+"New Applications Accepted") and
                        text.startswith("Inactive applications") and
                        f"No. of new listings (since 1 January {year})" in text)
        if summary or continuation:
            found += re.findall(r"Newly listed companies (?:\(\d+\) )?(\d+) (\d+) (\d+)(?= \d+\.)", text)
        previous = text
    if len(found) != 1:
        raise ValueError("missing or ambiguous GEM statistics")
    main, gem, total = map(int, found[0])
    if gem != 0 or main <= 0 or total != main + gem:
        raise ValueError("no evidence of an empty GEM year")
    meta.update(kind="hkex_year_end_zero", data_through=str(through), in_window=0,
                publication_date=archive["date"], main_count=main, gem_count=gem, total_count=total)
    return {}
