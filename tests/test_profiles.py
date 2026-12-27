"""Synthetic prospectuses and labelled comparisons, including failure paths."""
import json
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import Mock, patch

import test_pipeline as fixtures
import evaluate_profiles
import monitor
import profile_sources
import profiles
from check import check
from profile_parser import advisers, brand, classify

DAY = date(2025,12,1)
URL = "https://www1.hkexnews.hk/listedco/listconews/sehk/2025/1124/2025112400008_c.pdf"
TEXT = ("股份代號：123\n\f概要\n我們是一家半導體公司，專注於芯片設計。\f董事及參與全球發售的各方\n"
        "本公司的法律顧問 有關香港法律：\n年利達律師事務所\n有關中國法律\n北京市金杜律師事務所\n"
        "聯席保薦人及包銷商的法律顧問\n有關中國法律\n海問律師事務所\n行業顧問 灼識行業諮詢有限公司")


class ProfileUnits(unittest.TestCase):
    def test_cover_and_sections(self):
        with self.assertRaises(ValueError):
            profile_sources.sections(TEXT,"00456")
        with self.assertRaises(ValueError):
            profile_sources.sections("股份代號：456\n"+TEXT,"00123")
        parts = profile_sources.sections(TEXT,"00123")
        self.assertEqual(classify(parts["summary"])[0],"半导体")
        firms = advisers(parts["parties"])
        self.assertEqual(firms["prc_law"]["name"],"金杜")
        self.assertEqual(firms["hk_law"]["name"],"年利达")
        self.assertEqual(firms["consultant"]["name"],"灼识咨询")

    def test_weak_and_tied_sectors(self):
        for pages in ([],[(1,"半導體零售商")],[(1,"概要"),(2,"芯片")]):
            self.assertFalse(classify(pages)[0])

    def test_aliases(self):
        self.assertEqual(brand("accountant","Ernst & Young"),"安永")
        self.assertFalse(brand("accountant","安永及德勤"))
        self.assertFalse(brand("consultant","未知行業研究院"))
        self.assertFalse(brand("prc_law","海問大廈"))

    def test_issuer_scope(self):
        first = ["董事及參與全球發售的各方","本公司法律顧問","有關中國數據合規法律","通商律師事務所"]
        second = ["董事及參與全球發售的各方","有關中國法律","北京市金杜律師事務所",
                  "包銷商法律顧問","有關香港法律","年利達律師事務所"]
        firms = advisers([(7,first),(8,second)])
        self.assertEqual(set(firms),{"prc_law"})
        self.assertEqual(firms["prc_law"]["page"],8)
        self.assertFalse(advisers([(8,second)]))
        self.assertFalse(advisers([(7,first+["有關中國法律","未知律師事務所"]),(8,second)]))

    def test_horizontal_jurisdictions(self):
        firms = advisers([(3,["各方","本公司之法律顧問","有關香港法律    有關中國法律",
                              "年利達律師事務所    北京市金杜律師事務所"])])
        self.assertEqual(firms["hk_law"]["name"],"年利达")
        self.assertEqual(firms["prc_law"]["name"],"金杜")

    def test_prospectus_date_and_host(self):
        self.assertEqual(profile_sources.link_date(URL,"Main",DAY),date(2025,11,24))
        for url,board,day in [(URL,"GEM",DAY),(URL,"Main",date(2025,11,23)),
                              (URL.replace("www1","fake"),"Main",DAY),(URL+"?x","Main",DAY)]:
            with self.assertRaises(ValueError):
                profile_sources.link_date(url,board,day)

    def test_title_fallback_and_ambiguity(self):
        search = Mock(start=DAY,end=DAY)
        row = dict(board="Main",date=str(DAY),code="00123")
        doc = dict(STOCK_CODE="123",LONG_TEXT="上市文件",TITLE="全球發售",
                   DATE_TIME="24/11/2025 10:00",FILE_LINK=URL[URL.index("/listedco"):])
        search.index.side_effect = [[],[dict(doc,TITLE="配發結果"),doc]]
        self.assertEqual(profile_sources.discover(search,row),(URL,"2025-11-24T10:00:00+08:00"))
        self.assertEqual(search.index.call_args.args[-1],"")
        search.index.side_effect = [OSError("no connection"),[doc]]
        self.assertEqual(profile_sources.discover(search,row)[0],URL)
        search.collector.notes.append.assert_called_once()
        search.index.side_effect = [[doc,dict(doc,FILE_LINK=doc["FILE_LINK"].replace("8_c","9_c"))]]
        with self.assertRaises(ValueError):
            profile_sources.discover(search,row)

    def test_ties_samples_and_missing_values(self):
        rows = [dict(sector="A",accountant="X",proceeds_hkd="2",market_cap_hkd="3"),
                dict(sector="B",accountant="Y",proceeds_hkd="8"),dict(sector="未分类",proceeds_hkd="10")]
        ranks,summary = profiles.aggregate(rows,"month",False)
        self.assertEqual([r["rank"] for r in ranks],[1,1])
        self.assertEqual(ranks[0]["share_of_covered"],Decimal(".5"))
        self.assertEqual(ranks[0]["coverage_of_core"],Decimal(".333333333333"))
        self.assertEqual(summary[0]["proceeds_share"],Decimal(".1"))
        self.assertEqual(summary[0]["cap_sample_share"],1)
        self.assertIsNone(summary[0]["cap_share"])
        self.assertIsNone(summary[2]["cap_hkd"])
        self.assertIsNone(profiles.aggregate(rows,"month",True)[1][0]["proceeds_share"])


class ProfileIntegration(unittest.TestCase):
    csv = fixtures.PipelineTests.csv

    def setUp(self):
        fixtures.PipelineTests.setUp(self)
        self.books = self.root/"books"
        self.books.mkdir()
        (self.books/"index.csv").write_text(f"date,code,url\n{DAY},00123,{URL}\n")
        (self.books/"00123.pdf").write_bytes(b"synthetic proxy")
        self.review = self.root/"sectors.csv"
        self.review.write_text(f"date,code,sector,reason,reviewer,url\n{DAY},00123,智能制造,products,AB,{URL}\n")

    def collect(self,name="out",review=None):
        with patch("profile_sources.subprocess.check_output",return_value=TEXT.encode()):
            return monitor.run(date(2025,12,31),self.cache,self.root/name,True,self.file,self.db,
                               profile=dict(scope="month",books=self.books,live=False,review=review))

    def test_review_diff_and_evaluation(self):
        m = self.collect()
        self.assertEqual(m["exit_code"],2)
        self.assertEqual(m["profiles"]["sectors"],{"SUGGESTED":1})
        second = self.collect("second",self.review)
        self.assertEqual(second["profiles"]["sectors"],{"REVIEWED":1})
        out = self.root/"second"
        check(out)
        row = profiles.league.read(out,"profiles")[0]
        self.assertEqual((row["sector"],row["suggested_sector"]),("智能制造","半导体"))
        self.assertIn("profiles",json.loads((out/"changes.json").read_bytes())["events"][0]["fields"])
        labels = self.root/"labels.csv"
        labels.write_text("date,code,sector,accountant,prc_law,hk_law,consultant\n"
                          f"{DAY},00123,智能制造,,金杜,年利达,灼识咨询\n")
        stats = evaluate_profiles.evaluate(out,labels)["fields"]
        self.assertEqual(stats["sector"]["matched"],0)
        self.assertEqual(stats["hk_law"]["matched"],1)
        labels.write_text(labels.read_text()+labels.read_text().splitlines()[1]+"\n")
        with self.assertRaises(ValueError):
            evaluate_profiles.evaluate(out,labels)

    def test_reject_malformed_review(self):
        self.review.write_text("date,code,sector\n")
        with self.assertRaisesRegex(ValueError,"header"):
            self.collect(review=self.review)

    def test_duplicate_review(self):
        self.review.write_text(self.review.read_text()+self.review.read_text().splitlines()[1]+"\n")
        with self.assertRaises(ValueError):
            self.collect(review=self.review)

    def test_pit_and_tamper(self):
        m = self.collect()
        pit = self.root/"pit"
        with patch("profile_sources.extract",side_effect=AssertionError):
            monitor.main(["pit","--db",str(self.db),"--as-of",m["as_of"],"--known-at",m["available_at"],
                          "--out",str(pit)])
        for name in profiles.EXPORTS:
            self.assertEqual((self.root/"out"/name).read_bytes(),(pit/name).read_bytes())
        (pit/"industry_summary.csv").write_bytes(b"invalid")
        with self.assertRaisesRegex(ValueError,"profile replay"):
            check(pit,dict(m,sealed=False))

    def test_failed_source_is_not_sealed(self):
        (self.books/"00123.pdf").unlink()
        m = self.collect()
        self.assertEqual(m["exit_code"],3)
        self.assertFalse(m.get("sealed"))

    def test_argument_guards(self):
        for args in [["pit","--profiles","month"],["update","--profiles","month","--fetch-profiles"]]:
            with self.assertRaises(SystemExit):
                monitor.main(args)
