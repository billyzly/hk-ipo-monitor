"""Small offline fixtures, no private data or external services."""
import csv
import json
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"hk-ipo-monitor"/"scripts"))
import monitor
import sources
import storage
from check import check
from workbooks import carry


def write_book(path, rows, sheet=1):
    root = ET.Element("worksheet")
    for i, data in enumerate(rows, 1):
        row = ET.SubElement(root, "row", r=str(i))
        for col, value in data.items():
            ET.SubElement(ET.SubElement(row, "c", r=f"{col}{i}"), "v").text = str(value)
    with ZipFile(path, "w") as z:
        z.writestr(f"xl/worksheets/sheet{sheet}.xml", ET.tostring(root))


def report(year, lang, price="2.50"):
    title = {"A": f"{year}年 (截至 {year}年 12月31日)"}
    if lang == "tc":
        return [title, {"A":"上市日期","C":"股份","F":"發售價"},
                {"C":"代號","D":"公司","H":"上市方法","E":"保薦人"}]
    labels = {"A":"Stock Code","Z":"Date of Listing","H":"Company Name","R":"Sponsor(s)",
              "L":"Funds Raised (HK$)","M":"IPO Subscription Price (HK$)"}
    day = (date(year,12,1)-date(1899,12,30)).days
    row = {"A":"00123","Z":day,"H":"Example","R":"UBS Securities Hong Kong Limited",
           "L":"500","M":price}
    return [title, labels, row, {"A":'"',"Z":'"',"L":"500"}]


class PipelineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root/"originals"
        self.cache.mkdir()
        self.db = self.root/"test.sqlite"
        for year in (2024, 2025):
            for lang in ("Chi","Eng","tc"):
                write_book(self.cache/f"{year}{lang}", report(year, lang))
        history = [{"date":d,"close":"123"} for d in ("2024-12-31","2025-11-28","2025-12-31")]
        (self.cache/"hsahp").write_text(json.dumps({"data":[{"indexCode":"01044.00","valueHistory":history}]}))
        self.file = self.root/"review.csv"
        self.csv("400")

    def csv(self, units):
        self.file.write_text("date,code,price,units,allotment_url,status\n"
                             f"2025-12-01,00123,2.50,{units},https://www1.hkexnews.hk/test.pdf,VERIFIED\n")

    def collect(self, name="out", prior=None, cache=None, limit=sources.LIMIT):
        return monitor.run(date(2025,12,31), cache or self.cache, self.root/name,
                           True, prior, self.db, limit)

    def test_cold_start_and_review(self):
        meta = self.collect()
        self.assertEqual(meta["exit_code"], 2)
        self.assertIsNone(meta["stats"]["month"]["hkd"])
        self.assertEqual(meta["seats"], [2,1,1])
        self.assertEqual(check(self.root/"out")["stats"]["month"]["missing"], 1)
        second = self.collect("reviewed", self.file)
        self.assertEqual(second["exit_code"], 0)
        self.assertEqual(check(self.root/"reviewed")["stats"]["ytd"]["hkd"], "1000.000000")
        self.assertEqual(self.collect("again")["exit_code"], 0)
        with closing(storage.connect(self.db)) as db:
            for table, expected in [("runs",3),("offer_terms",1),("listings",6),("source_documents",21)]:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM "+table).fetchone()[0], expected)
            self.assertLess(db.execute("SELECT COUNT(*) FROM objects").fetchone()[0], 8)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_restore_and_tamper(self):
        meta = self.collect()
        restored = self.root/"restored"
        with closing(storage.connect(self.db)) as db:
            storage.restore(db, meta["run_id"], restored)
        self.assertEqual(self.collect("rerun", cache=restored)["stats"], meta["stats"])
        (restored/"2025Chi").write_bytes(b"tamper")
        self.assertEqual(self.collect("tampered", cache=restored)["exit_code"], 4)
        (self.root/"out/raw/2025tc").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            check(self.root/"out")

    def test_rollback_conflict(self):
        self.collect(prior=self.file)
        self.csv("401")
        with closing(storage.connect(self.db)) as db:
            with self.assertRaises(ValueError):
                storage.import_terms(db, self.file)
            self.assertEqual(next(iter(storage.terms(db).values()))[0], 400)

    def test_unreviewed_candidate_rejected(self):
        self.file.write_text(self.file.read_text().replace("VERIFIED","review"))
        with self.assertRaises(ValueError):
            carry(self.file)

    def test_missing_gem_blocks_total(self):
        (self.cache/"2025tc").unlink()
        meta = self.collect(prior=self.file)
        self.assertEqual(meta["exit_code"], 3)
        self.assertIsNone(meta["stats"]["ytd"]["hkd"])
        self.assertEqual(meta["stats"]["ytd"]["verified_subtotal_hkd"], "1000.000000")

    def test_schema_failure(self):
        rows = report(2025,"Chi")
        del rows[1]["M"]
        write_book(self.cache/"2025Chi", rows)
        self.assertEqual(self.collect()["exit_code"], 5)

    def test_price_conflict(self):
        write_book(self.cache/"2025Eng", report(2025,"Eng","2.51"))
        self.assertEqual(self.collect(prior=self.file)["exit_code"], 4)

    def test_stale_header(self):
        rows = report(2025, "tc")
        rows[0]["A"] = "2025年 (截至 2025年 07月08日)"
        write_book(self.cache/"2025tc", rows)
        meta = self.collect(prior=self.file)
        self.assertEqual(meta["unconfirmed_years"], [2025])
        self.assertIsNone(meta["stats"]["month"]["hkd"])

    def test_optional_source_failure(self):
        (self.cache/"hsahp").unlink()
        meta = self.collect(prior=self.file)
        self.assertEqual(meta["exit_code"], 2)
        self.assertEqual(meta["stats"]["month"]["hkd"], "1000.000000")

    def test_size_limit(self):
        meta = self.collect(limit=20)
        self.assertEqual(meta["exit_code"], 3)
        self.assertIn("exceeds", meta["issues"][0])

    def test_existing_snapshot_protected(self):
        self.collect()
        with self.assertRaises(ValueError):
            self.collect()

    def test_changed_headers_and_sheet_order(self):
        book = self.root/"moved.xlsx"
        h = {"P":"上市日","Q":"代码","A":"发行价","T":"发售股数","B":"配发结果"}
        row = {"P":"2025-12-01","Q":"00123","A":"2.5","T":"400","B":"https://www1.hkexnews.hk/test.pdf"}
        write_book(book, [h,row,{"Z":"配发原表",**{k:v for k,v in h.items() if k!="B"}},
                          {**row,"Q":"00124","Z":row["B"]}], 7)
        self.assertEqual(len(carry(book)), 2)

    def test_dynamic_index(self):
        parser = sources.Reports(sources.INDEX+"Main-Board?sc_lang=zh-hk")
        parser.feed('<span>新上市報告 - 2025</span><a href="/Main/renamed.xlsx">下載</a>'
                    '<a href="/GEM/new_2025.xlsx?rev=3">發行</a>'
                    '<a href="https://example.org/Main/2024.xlsx">bad</a>')
        self.assertEqual(set(parser.urls), {"2025Chi","2025tc"})

    def test_correction_requires_evidence(self):
        day = date(2025,11,6)
        self.assertEqual(len(monitor.sponsor_names("A","A",day,"00699")[0]), 1)
        names, src = monitor.sponsor_names("A","A / UBS",day,"00699")
        self.assertEqual(len(names), 2)
        self.assertIn("#page=", src)
        self.assertEqual(len(monitor.sponsor_names("A","A / UBS",day,"00700")[0]), 1)

    def test_two_month_backfill_fetches_once(self):
        def fake(url, path, limit):
            if path.name.startswith("index-"):
                path.write_text("<html></html>")
            else:
                path.write_bytes((self.cache/path.name).read_bytes())
        # Both months of a single batch must use the same annual vintage.
        write_book(self.cache/"2023Chi", report(2023,"Chi"))
        write_book(self.cache/"2023Eng", report(2023,"Eng"))
        write_book(self.cache/"2023tc", report(2023,"tc"))
        with patch("sources.download", side_effect=fake) as download:
            result = monitor.main(["backfill","--from","2025-11","--to","2025-12",
                                   "--db",str(self.db),"--out",str(self.root/"batch")])
        self.assertEqual(result, 2)
        self.assertEqual(download.call_count, 12)
        self.assertTrue((self.root/"batch/2025-12/manifest.json").exists())
