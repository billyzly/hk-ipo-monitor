"""End-to-end workbook tests without Excel, network, third-party packages or private data."""
import json
import unittest
from decimal import Decimal
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import test_pipeline as fixtures
import excel_xml
import monitor
import report_book as book
from workbooks import carry, table


class WorkbookTests(unittest.TestCase):
    setUp = fixtures.PipelineTests.setUp
    csv = fixtures.PipelineTests.csv
    collect = fixtures.PipelineTests.collect

    def build(self,review=True):
        self.folder = self.root/"out"
        self.path = self.root/"book.xlsx"
        self.meta = self.collect(prior=self.file if review else None)
        return monitor.main(["workbook","--file",str(self.folder),"--out",str(self.path)])

    def test_round_trip_and_links(self):
        self.assertEqual(self.build(),2)  # optional research modules absent
        self.assertEqual(carry(self.path),carry(self.file))
        with ZipFile(self.path) as z:
            self.assertIsNone(z.testzip())
            for k in z.namelist():
                ET.fromstring(z.read(k))
            wb = ET.fromstring(z.read("xl/workbook.xml"))
            self.assertEqual(tuple(v.get("name") for v in wb.findall(".//{*}sheet")),book.TABS)
            self.assertEqual(len([n for n in z.namelist() if n.startswith("xl/charts/")]),2)
            links = ET.fromstring(z.read("xl/worksheets/sheet1.xml")).findall(".//{*}hyperlink")
            for title in book.TABS[1:]:
                self.assertIn(f"'{title}'!A1",[v.get("location") for v in links])
            self.assertIn(b"SUMIF",z.read("xl/worksheets/sheet7.xml"))
            self.assertIn(b"RANK(",z.read("xl/worksheets/sheet10.xml"))
        data = dict(table(self.path,2))[7]
        self.assertEqual(data["B"],"00123")
        self.assertEqual(Decimal(data["H"]),Decimal(".00001"))
        self.assertEqual(dict(table(self.path,1))[12]["E"],"一致")

    def test_missing_terms_stay_blank(self):
        self.assertEqual(self.build(False),2)
        self.assertFalse(dict(table(self.path,2))[7].get("H"))
        self.assertFalse(dict(table(self.path,1))[7].get("C"))
        self.assertEqual(dict(table(self.path,1))[15]["E"],"待核")
        self.assertFalse(dict(table(self.path,3))[7].get("H"))
        with self.assertRaises(ValueError):
            carry(self.path)

    def test_refuse_modified_source_or_output(self):
        self.build()
        previous = self.path.read_bytes()
        with self.assertRaises(ValueError):
            book.export(self.folder,self.path)
        self.assertEqual(previous,self.path.read_bytes())
        output = self.root/"other.xlsx"
        for k in ("raw/2025Chi","sponsors.csv","changes.json"):
            p = self.folder/k
            body = p.read_bytes()
            p.write_bytes(body+b"x")
            with self.assertRaises(ValueError):
                book.export(self.folder,output)
            self.assertFalse(output.exists())
            p.write_bytes(body)

    def test_fail_closed_manifest(self):
        self.build()
        for changes in (dict(sealed=False),dict(exit_code=3),dict(exports={})):
            (self.folder/"manifest.json").write_text(json.dumps(dict(self.meta,**changes)))
            with self.assertRaises(ValueError):
                book.export(self.folder,self.root/"test.xlsx")

    def test_change_log(self):
        self.collect("old")
        self.build()
        rows = dict(table(self.path,1))
        self.assertIn("对比批次",rows[32]["A"])
        self.assertIn("修订",[r.get("A") for r in rows.values()])

    def test_no_output_after_failure(self):
        self.build()
        dest = self.root/"interrupted.xlsx"
        with patch("excel_xml.chart",side_effect=ValueError("failed")):
            with self.assertRaises(ValueError):
                book.export(self.folder,dest)
        self.assertFalse(dest.exists())

    def test_invalid_flags(self):
        for args in [["workbook"],["workbook","--file",str(self.root),"--out","x.xlsx","--offline"],
                     ["update","--history",str(self.root)]]:
            with self.assertRaises(SystemExit):
                monitor.main(args)

    def test_no_interpreted_input(self):
        s = excel_xml.Sheet("Safe",[18,18])
        s.put(7,1,'=1+1 & <b>')
        for url in ("file:///tmp/x","javascript:alert(1)","https://x.test/evil\n"):
            s.link(8,1,"unsafe",url)
        xml = s.xml(1)
        self.assertFalse(xml.findall(".//{*}f"))
        self.assertFalse(s.links)
        self.assertEqual(xml.findtext(".//{*}t"),'=1+1 & <b>')

    def test_history_never_resurrects_or_uses_later_observations(self):
        m = self.collect()
        old = dict(m,as_of="2024-12-31",periods=["2023-01-01"])
        rows = [dict(date=d,code="00123",type="ipo") for d in ["2023-06-01","2024-01-01"]]
        with patch("report_book.read_snapshot",return_value=(old,dict(listings=rows))):
            data,_ = book.add_history(m,[],[self.root])
            self.assertEqual(data,rows[:1])
            with self.assertRaises(ValueError):
                book.add_history(m,[],[self.root,self.root])
            old["available_at"] = "2099-12-31T12:00:00Z"
            with self.assertRaises(ValueError):
                book.add_history(m,[],[self.root])

    def test_zero_sample_and_january(self):
        m = self.collect()
        m["as_of"] = "2025-01-31"
        s = book.trends(m,{},[],[],[])
        self.assertEqual(s.rows[7][5][0],0)
        self.assertNotIn(5,s.rows[8])
        m["unconfirmed_years"] = [2025]
        self.assertNotIn(5,book.trends(m,{},[],[],[]).rows[7])

    def test_actual_session_links_and_pending_horizon(self):
        import test_aftermarket
        market = test_aftermarket.MarketTests()
        market.setUp()
        self.addCleanup(market.doCleanups)
        market.collect(end=market.days[4])
        dest = self.root/"sessions.xlsx"
        self.assertEqual(book.export(market.root/"out",dest),2)
        row = dict(table(dest,2))[7]
        self.assertEqual(Decimal(row["Z"]),Decimal("-.2"))
        self.assertEqual(Decimal(row["AA"]),0)
        self.assertFalse(row.get("AB"))
        self.assertEqual(row["AG"],"未届期")
        self.assertFalse(dict(table(dest,1))[22].get("G"))
        with ZipFile(dest) as z:
            self.assertIn("'交易行情'!L7",z.read("xl/worksheets/sheet2.xml").decode())

    def test_queue_month_end_and_notices(self):
        import test_tracker
        tracker = test_tracker.TrackerTests()
        tracker.setUp()
        self.addCleanup(tracker.doCleanups)
        tracker.collect()
        dest = self.root/"queue.xlsx"
        book.export(tracker.root/"out",dest)
        row = dict(table(dest,6))[7]
        self.assertEqual(row["B"],"已披露")
        self.assertEqual(int(row["F"]),int(row["D"])+int(row["E"]))
        self.assertTrue(any(r.get("B")=="备案" for _,r in table(dest,6)))

    def test_old_snapshot_without_profile_module(self):
        self.build()
        with ZipFile(self.path) as z:
            xml = z.read("xl/worksheets/sheet2.xml").decode()
            self.assertIn("未采集",xml)
            self.assertNotIn("已复核",xml)
        self.assertFalse(dict(table(self.path,7))[7].get("B"))
