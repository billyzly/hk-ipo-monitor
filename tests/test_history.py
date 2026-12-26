"""Regression tests for observation cutoffs, evidence and change classification."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"hk-ipo-monitor"/"scripts"))
import test_pipeline as fixtures
from test_pipeline import report, write_book
import changes
import gem_archive
import history
import monitor
import sources
import storage
from check import check


class HistoryTests(unittest.TestCase):
    setUp = fixtures.PipelineTests.setUp
    collect = fixtures.PipelineTests.collect
    csv = fixtures.PipelineTests.csv

    def connection(self):
        db = storage.connect(self.db)
        self.addCleanup(db.close)
        return db

    def test_no_leak_after_import_and_exact_boundary(self):
        first = self.collect()
        later = self.collect("revised", self.file)
        db = self.connection()
        old = self.root/"old"
        cutoff = datetime.fromisoformat(first["available_at"]).astimezone(timezone(timedelta(hours=8)))
        with patch("sources.download",side_effect=AssertionError), patch("storage.terms",side_effect=AssertionError):
            status = monitor.main(["pit","--db",str(self.db),"--as-of",first["as_of"],
                                   "--known-at",cutoff.isoformat(),"--out",str(old)])
        self.assertEqual(status,2)
        self.assertTrue(check(old,quiet=True)["stats"]["ytd"]["missing"])
        self.assertEqual(check(self.root/"revised",quiet=True)["stats"]["ytd"]["hkd"],"1000.000000")
        self.assertEqual(len(later["reused_terms"]),1)
        self.assertEqual(later["revision"],2)
        self.assertEqual(later["comparison"]["counts"],{"revised":1})
        self.assertEqual(later["comparison"]["base_run_id"],first["run_id"])
        for name in first["exports"]:
            self.assertEqual((old/name).read_bytes(), (self.root/"out"/name).read_bytes())
        res = history.select(db,first["as_of"],later["available_at"])[0]
        self.assertEqual(res["revision"],2)
        with self.assertRaises(ValueError):
            history.select(db,first["as_of"],first["available_at"],later["run_id"])
        self.assertEqual(history.select(db,first["as_of"],later["available_at"],first["run_id"])[0],first)

    def test_no_lookahead_or_nearest_date(self):
        m = self.collect()
        db = self.connection()
        for day,cutoff in [(m["as_of"],"2025-12-31T23:59:59+08:00"),
                           ("2025-12-30",m["available_at"]), (m["as_of"],"2099-01-01T00:00Z"),
                           (m["as_of"],"2025-12-31T23:59:59")]:
            with self.subTest(day=day,cutoff=cutoff), self.assertRaises(ValueError):
                history.export(db,day,cutoff,self.root/"invalid")
            self.assertFalse((self.root/"invalid").exists())
        with self.assertRaises(SystemExit):
            monitor.main(["update","--known-at",m["available_at"]])

    def test_future_metadata_rolls_back(self):
        db=self.connection()
        with patch("history.now", return_value="2020-01-01T00:00:00.000000+00:00"):
            with self.assertRaisesRegex(ValueError,"future"):
                self.collect()
        self.assertEqual(db.execute("SELECT count(*) FROM runs").fetchone()[0],0)
        self.assertEqual(db.execute("SELECT count(*) FROM snapshot_files").fetchone()[0],0)

    def test_failure_never_sealed(self):
        first = self.collect()
        (self.cache/"2025tc").unlink()
        m = self.collect("failed")
        self.assertFalse(m["sealed"])
        db = self.connection()
        self.assertEqual(db.execute("SELECT count(*) FROM snapshots").fetchone()[0],1)
        with self.assertRaises(ValueError):
            history.read(db,m["run_id"])
        self.assertEqual(history.select(db,first["as_of"],history.now())[0],first)

    def test_legacy_run_not_retroactively_frozen(self):
        db = self.connection()
        db.execute("INSERT INTO runs VALUES('old','2025-12-31','SUCCESS','{}')")
        db.commit()
        with self.assertRaises(ValueError):
            history.read(db,"old")
        self.assertEqual(self.collect()["revision"],1)

    def test_hashes_verified_before_publication(self):
        m = self.collect()
        db = self.connection()
        for sql in ["UPDATE snapshot_files SET body=x'01' WHERE name='listings.csv'",
                    "UPDATE runs SET manifest='{}'", "UPDATE objects SET body=x'00'",
                    "DELETE FROM source_documents WHERE name='2024Chi'"]:
            with self.subTest(sql=sql):
                db.execute(sql)
                with self.assertRaises((ValueError,KeyError,FileNotFoundError)):
                    history.export(db,m["as_of"],m["available_at"],self.root/"bad")
                self.assertFalse((self.root/"bad").exists())
                db.rollback()
        (self.root/"out/changes.md").write_text("changed")
        with self.assertRaises(ValueError):
            check(self.root/"out",quiet=True)

    def test_no_change_and_manual_diff(self):
        m = self.collect(prior=self.file)
        later = self.collect("again")
        dest = self.root/"comparison"
        db = self.connection()
        self.assertEqual(history.diff(db,m["run_id"],later["run_id"],dest),0)
        self.assertEqual((dest/"changes.json").read_bytes(),(self.root/"again/changes.json").read_bytes())
        self.assertEqual(later["comparison"]["counts"],{})
        with self.assertRaises(ValueError):
            history.diff(db,later["run_id"],m["run_id"],self.root/"reverse")

    def test_amendment_preserves_past_and_rejects_stale_values(self):
        old = self.collect(prior=self.file)
        db = self.connection()
        correction = self.root/"correction.csv"
        correction.write_text("date,code,price,units,allotment_url,status,previous_units,reason\n"
                              "2025-12-01,00123,2.5,450,https://www1.hkexnews.hk/revision.pdf,VERIFIED,400,notice\n")
        self.assertEqual(monitor.main(["amend-csv","--file",str(correction),"--db",str(self.db)]),0)
        with self.assertRaises(ValueError):
            storage.amend(db,correction)
        with self.assertRaises(ValueError):
            storage.import_terms(db,self.file)
        later=self.collect("amended")
        self.assertEqual(later["stats"]["month"]["hkd"],"1125.000000")
        self.assertEqual(db.execute("SELECT units FROM offer_terms").fetchone(),(400,))
        self.assertEqual(history.select(db,old["as_of"],old["available_at"])[0]["stats"]["month"]["hkd"],
                         "1000.000000")
        event=json.loads((self.root/"amended/changes.json").read_text())["events"][0]
        self.assertEqual(event["fields"]["units"],["400","450"])
        self.assertEqual(event["reason"],"notice")

    def test_failed_amendment_batch_is_atomic(self):
        self.collect(prior=self.file)
        db=self.connection()
        self.file.write_text("date,code,price,units,allotment_url,status,previous_units,reason\n"
                             "2025-12-01,00123,2.5,450,https://www1.hkexnews.hk/a.pdf,VERIFIED,400,test\n"
                             "2025-12-01,00124,2.5,460,https://www1.hkexnews.hk/b.pdf,VERIFIED,400,test\n")
        with self.assertRaises(ValueError):
            storage.amend(db,self.file)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM amendments").fetchone()[0],0)
        self.assertEqual(db.execute("SELECT units FROM current_terms").fetchone(),(400,))

    def test_source_replacement_and_price_revision(self):
        first=self.collect(prior=self.file)
        for lang in ("Chi","Eng"):
            write_book(self.cache/("2025"+lang),report(2025,lang,"2.70"))
        m = self.collect("second")
        report_json=json.loads((self.root/"second/changes.json").read_text())
        self.assertEqual({r["name"] for r in report_json["source_changes"]},{"2025Chi","2025Eng"})
        self.assertEqual(report_json["events"][0]["fields"]["units"],["400",""])
        self.assertEqual(m["stats"]["ytd"]["missing"],1)
        self.assertEqual(history.read(self.connection(),first["run_id"])[0]["stats"]["ytd"]["missing"],0)

    def test_cross_period_diff(self):
        def view(start,end,days,blocked=()):
            meta = dict(as_of=end,run_id=end,periods=[start],unconfirmed_years=blocked,sources={})
            facts = {(day,"00001"):{"sponsors":[s]} for day,s in days}
            return meta, (facts, {"2025-12-01":end})
        old=view("2024-01-01","2025-12-31",[("2024-01-03","A"),("2024-05-01","A"),
                   ("2025-12-04","B"),("2025-12-05","X")])
        new=view("2024-02-01","2026-01-31",[("2025-12-04","C"),("2025-12-06","T"),
                   ("2026-01-04","D")],[2024])
        with patch("changes.facts", side_effect=lambda x:x):
            result=changes.compare(old,new)
        self.assertEqual(result["counts"],dict(window_exit=1,coverage_gap=1,removal_pending=1,
                         late_addition=1,added=1,revised=1,index_revised=1))


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.url=gem_archive.ARCHIVES["2023"]["url"]
        self.content="""Report on Initial Public Offering Applications
        <table>Main Board GEM Total Number of listed companies 1. As at 1 January 2023
        2. Newly listed companies&nbsp; 73 0 73 3. Delisted companies 4. As at 29 December 2023</table>"""

    def test_fallback_requires_official_zero(self):
        def fake(url,path,limit):
            if path.name.startswith("index"):
                path.write_text('<a href="/Main/NLR2023_Chi.xlsx">link</a>')
            else:
                self.assertEqual(url,self.url)
                path.write_text(self.content)
        with patch("sources.download",side_effect=fake):
            collector=sources.Collector(self.root,self.root,False)
            p=collector.board(2023,"tc")
        meta=collector.sources["2023tc"]
        self.assertEqual(gem_archive.read_empty_year(p,2023,meta),{})
        self.assertEqual(meta["gem_count"],0)
        self.assertEqual(meta["publication_date"],"2023-12-29")

    def test_old_layout_requires_matching_heading(self):
        p = self.root/"2022tc"
        content = """Report on Initial Public Offering Applications 30 December 2022
        <table>Main Board GEM Total New Applications Accepted</table>
        <table>Inactive applications No. of new listings (since 1 January 2022)
        1. Newly listed companies (6) 89 0 89 2. Investment vehicles</table>"""
        p.write_text(content)
        meta = gem_archive.ARCHIVES["2022"].copy()
        self.assertEqual(gem_archive.read_empty_year(p,2022,meta),{})
        p.write_text(content.replace("Main Board GEM","GEM Main Board"))
        with self.assertRaises(ValueError):
            gem_archive.read_empty_year(p,2022,meta)

    def test_refuse_false_zeros(self):
        p=self.root/"2023tc"
        for content in ["404",self.content*2,self.content.replace("73 0 73","73 1 74"),
                        self.content.replace("73 0 73","73 0 74"),self.content.replace("2023","2022"),
                        self.content.replace("Main Board GEM","GEM Main Board")]:
            p.write_text(content)
            with self.assertRaises(ValueError):
                gem_archive.read_empty_year(p,2023,dict(url=self.url))
