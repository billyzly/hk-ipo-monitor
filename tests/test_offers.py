import sys
import tempfile
import unittest
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"hk-ipo-monitor"/"scripts"))
from test_pipeline import report, write_book
import league
import monitor
import storage
from check import check
from evaluate import evaluate
from offer_parser import parse, ocr_rows
from allotments import Search, proposals

SUMMARY = """公司資料
股份代號 123
開始買賣日期 2025年12月1日*
最終發售價 2.50 港元
發售股份及股本
發售股份數目（於超額配股權獲行使前） 1,000,000
香港公開發售的最終發售股份數目 100,000
國際發售的最終發售股份數目 900,000
於上市時已發行股份數目（未行使超額配股權） 60,827,518 股股份（包括 60,708,999 股 H 股及 118,519 股非上市股份）
超額分配的發售股份數目 150,000
所得款項總額（附註） 2.5 百萬港元"""
ENGLISH = """Stock code 00123
Dealings commencement date December 1, 2025*
Final Offer Price HK$2.50
Offer Shares and Share Capital
Number of Offer Shares 1,000,000 Shares
Final Number of Offer Shares in Hong Kong Public Offering 100,000 Shares
Final Number of Offer Shares in International Offering 900,000 Shares
Gross proceeds (Note) HK$2.5 million"""


def result(text, ocr=()):
    return parse(text,"00123","2025-12-01","2.50",ocr)


class SummaryTests(unittest.TestCase):
    def test_long_document_and_lock_up(self):
        text = "禁售承諾 10,000,000 5,000,000 5,000,000\f"*14+SUMMARY
        r = result(text)
        self.assertEqual((r["status"],r["page"],r["units"]), ("VERIFIED",15,1000000))
        self.assertFalse(proposals("禁售承諾 10,000,000 5,000,000 5,000,000"))
        self.assertNotEqual(result(SUMMARY.split("發售股份及股本")[1])["status"],"VERIFIED")

    def test_english(self):
        self.assertEqual(result(ENGLISH)["status"],"VERIFIED")
        self.assertEqual(result(ENGLISH)["reported_gross_hkd"],"2500000.0")

    def test_reject_wrong_splits_and_identity(self):
        for old,new in [("900,000","900,001"),("2.50","2.51"),("港元","美元"),("123","456"),
                        ("12月1日","12月2日"),("2.5 百萬","2.1 百萬"),("100,000","100,000萬股"),
                        ("最終發售股份","初步發售股份"),("獲行使前","獲行使後"),
                        ("發售股份及股本","發售股份及股本\n單位：千股")]:
            with self.subTest(new=new):
                self.assertEqual(result(SUMMARY.replace(old,new))["status"],"REVIEW_REQUIRED")

    def test_reject_after_option_english(self):
        self.assertEqual(result(ENGLISH.replace("Shares 1,000,000",
                         "Shares after exercise of the Over-allotment Option 1,000,000"))["status"],
                         "REVIEW_REQUIRED")

    def test_duplicate_and_conflict(self):
        self.assertEqual(result(SUMMARY+"\f"+SUMMARY)["status"],"VERIFIED")
        other = ENGLISH.replace("900,000","850,000").replace("100,000","150,000")
        self.assertEqual(result(SUMMARY+"\f"+other)["status"],"REVIEW_REQUIRED")

    def test_preferential_tranche(self):
        sample = SUMMARY.replace("900,000","(不包括預留股份) 850,000\n優先發售的最終預留股份數目 50,000")
        self.assertEqual(result(sample)["reserved"],50000)
        self.assertEqual(result(sample)["status"],"VERIFIED")
        self.assertEqual(result(sample.replace(" 50,000"," 不多於50,000"))["status"],"REVIEW_REQUIRED")

    def test_old_layout_requires_independent_final_rows_and_gross(self):
        old = SUMMARY.replace("發售股份數目（於超額配股權獲行使前）", "發售股份初步數目（在超額配售前）")
        self.assertEqual(result(old)["status"],"VERIFIED")
        self.assertEqual(result(old.replace("最終",""))["status"],"REVIEW_REQUIRED")
        self.assertEqual(result(old.split("所得款項")[0])["status"],"REVIEW_REQUIRED")

    def test_wrapped_footnote(self):
        wrapped = SUMMARY.replace(" 1,000,000","\n(1)\n1,000,000")
        self.assertEqual(result(wrapped)["status"],"VERIFIED")

    def test_ocr_stays_in_review(self):
        self.assertEqual(result(ENGLISH,[1])["status"],"REVIEW_REQUIRED")
        header = "level\tleft\ttop\theight\ttext\n"
        self.assertEqual(ocr_rows(header+"5\t110\t20\t12\t9917\n5\t10\t19\t12\tCode\n"),"Code 9917")

    def test_page_break(self):
        split = SUMMARY.replace("發售股份及股本","\f發售股份及股本")
        self.assertEqual(result(split)["page"],2)

    def test_discovery_uses_board_and_date(self):
        search = Search(None,date(2025,12,1),date(2025,12,31))
        data = {"STOCK_CODE":"00123","TITLE":"配發結果","DATE_TIME":"28/11/2025 18:00",
                "FILE_LINK":"/listedco/listconews/sehk/2025/1128/2025112801000_c.pdf"}
        with patch.object(search,"index",side_effect=[[],[dict(data,STOCK_CODE="00222"),data]]):
            self.assertEqual(len(search.matches("Main","00123",date(2025,12,1))),1)


class IntegratedTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root/"db"
        self.cache = self.root/"cache"
        self.cache.mkdir()
        for year in [2024,2025]:
            for lang in ("Chi","Eng","tc"):
                write_book(self.cache/f"{year}{lang}", report(year,lang))
        self.pdf = self.cache/"00123-2025112801000_c.pdf"
        self.pdf.write_bytes(b"fixture")
        self.out = self.root/"run"

    def run_offer(self, text):
        with patch("allotments.read_pdf",return_value=(text,[])):
            return monitor.run(date(2025,12,31),self.cache,self.out,True,db_path=self.db,
                               offers=dict(scope="month",documents=self.cache,ocr="auto"))

    def test_sqlite_reuse_and_validation(self):
        m = self.run_offer(SUMMARY)
        self.assertEqual(m["extraction"],{"VERIFIED":1})
        check(self.out)
        with closing(storage.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT units FROM offer_terms").fetchone(),(1000000,))
            self.assertEqual(db.execute("SELECT status FROM offer_reviews").fetchone(),("VERIFIED",))
        replay = monitor.run(date(2025,12,31),self.cache,self.root/"again",True,db_path=self.db)
        self.assertEqual(replay["stats"],m["stats"])
        self.assertEqual(replay["extraction"],{})
        self.assertEqual(evaluate(self.out,self.out/"listings.csv","2025")["matched"],1)
        rank = self.out/"sponsor_rank_allocated_proceeds.csv"
        rank.write_text("wrong")
        with self.assertRaises(ValueError):
            check(self.out)

    def test_review_does_not_write_verified_fact(self):
        self.run_offer(SUMMARY.replace("900,000","900,001"))
        with closing(storage.connect(self.db)) as db:
            self.assertEqual(storage.terms(db),{})
        self.assertEqual(league.read(self.out,"sponsor_rank_allocated_proceeds"),[])

    def test_prior_year_source_failure_never_commits(self):
        (self.cache/"2024tc").write_bytes(b"<html>404</html>")
        meta = self.run_offer(SUMMARY)
        self.assertEqual(meta["exit_code"],4)
        self.assertEqual(meta["extraction"],{"VERIFIED":1})
        with closing(storage.connect(self.db)) as db:
            self.assertFalse(storage.terms(db))

    def test_current_year_corruption_blocks_extraction(self):
        (self.cache/"2025tc").write_bytes(b"bad")
        self.assertEqual(self.run_offer(SUMMARY)["extraction"],{})

    def test_conflicting_documents(self):
        (self.cache/"00123-2025112901111_c.pdf").write_bytes(b"revision")
        self.assertEqual(self.run_offer(SUMMARY)["extraction"],{"REVIEW_REQUIRED":1})

    def test_three_way_allocation_and_scope(self):
        self.out.mkdir()
        monitor.dump(self.out/"listings.csv",["date","code","type","hkd"],
                     [["2025-12-01","00123","ipo","10.000000"],["2025-12-02","00124","de-spac",""]])
        monitor.dump(self.out/"sponsors.csv",["date","code","sponsor"],
                     [["2025-12-01","00123",n] for n in "ABC"]+[["2025-12-02","00124","D"]])
        tables,stats = league.calculate(self.out,"2025-12-31",False)
        amounts = tables["sponsor_rank_allocated_proceeds"][:3]
        self.assertEqual([r[2] for r in amounts],[1,1,1])
        self.assertEqual(sum(Decimal(r[4]) for r in amounts),Decimal("10"))
        self.assertEqual(sum(Decimal(r[6]) for r in amounts), Decimal("1"))
        self.assertEqual(len(tables["sponsor_deal_allocation"]),3)
        self.assertTrue(stats["month"]["complete"])
        partial,_ = league.calculate(self.out,"2025-12-31",True)
        self.assertTrue(all(r[6]=="" for r in partial["sponsor_rank_allocated_proceeds"]))
