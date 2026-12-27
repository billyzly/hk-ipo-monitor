"""Synthetic, offline tests of research fields, freezing and independent grading."""
import json
import sys
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"hk-ipo-monitor"/"scripts"))
import test_offers as fixture
import evaluate_research
import history
import monitor
import research
import storage
from check import check
from offer_parser import parse

SUMMARY=fixture.SUMMARY.replace("發售股份及股本","發售價範圍 2.00港元至 3.00港元\n發售股份及股本")
SUMMARY=SUMMARY.replace("60,827,518 股股份（包括 60,708,999 股 H 股及 118,519 股非上市股份）","60,827,518 股股份")
BLOCK="""
香港公開發售
有效申請數目 12,000
認購水平 1,268.87 倍
國際發售（不包括優先發售項下的預留股份）
認購水平 0.84 倍
優先發售
認購水平 100.3 倍
基石投資者
投資者 獲分配的發售股份數目 百分比
Alpha Capital     90,000   9.00%
乙投資有限公司     30,000   3.00%
總計   120,000    12.00%
附註：
其他承配人
Alpha Capital 140,000 14%
"""

def extract(text=SUMMARY+BLOCK,ocr=()):
    r=dict(code="00123",date="2025-12-01",price="2.50")
    return research.analyse(text,dict(r,**parse(text,r["code"],r["date"],r["price"],ocr)))


class FieldTests(unittest.TestCase):
    def test_separate_tranches(self):
        d=extract()
        self.assertEqual((d["public_x"],d["international_x"]),("1268.87","0.84"))
        self.assertEqual((d["position"],d["market_cap_hkd"]),("0.500000000000","152068795.00"))
        self.assertEqual(d["cornerstone_hkd"],"300000.00")
        self.assertEqual(d["cornerstone_share"],"0.120000000000")
        self.assertEqual(d["name_status"],"REVIEW_REQUIRED")
        self.assertEqual(d["allocation_status"],"TOTAL_MATCHED")

    def test_ambiguous_or_unlabelled_multiple(self):
        for repl in ("認購水平 0.84%","認購水平 0.84 倍\n認購水平 2.00 倍","0.84倍"):
            d=extract(SUMMARY+BLOCK.replace("認購水平 0.84 倍",repl))
            self.assertNotIn("international_x",d)
            self.assertIn("public_x",d)

    def test_cap_only_fixed_price_and_out_of_band(self):
        for label,want in [("最高發售價 2.5港元","cap_only"),("固定發售價 2.50港元","fixed"),
                           ("發售價範圍 3港元至4港元",None)]:
            r=extract(SUMMARY.replace("發售價範圍 2.00港元至 3.00港元",label)+BLOCK)
            self.assertEqual(r.get("pricing"),want)
            self.assertNotIn("position",r)

    def test_no_inference_from_lockup_or_bad_totals(self):
        for txt in (BLOCK.replace("基石投資者","禁售承諾"),BLOCK.replace("120,000","120,050"),
                    BLOCK.replace("乙投資有限公司","Alpha Capital"),BLOCK.replace("股份數目","股份數目（千股）")):
            self.assertNotIn("cornerstone_units",extract(SUMMARY+txt))

    def test_no_printed_total(self):
        r=extract(SUMMARY+BLOCK.replace("總計   120,000    12.00%",""))
        self.assertEqual(r["allocation_status"],"ROW_SUM_REVIEW")
        self.assertNotIn("cornerstone_units",extract(SUMMARY))

    def test_parent_and_subtotals(self):
        lines=BLOCK.replace("Alpha Capital     90,000   9.00%",
            "集團 90,000 9%\n—基金甲 60,000 6%\n—基金乙 30,000 3%\n小計 90,000 9%")
        d=extract(SUMMARY+lines)
        self.assertEqual(len(d["investors"]),3)
        self.assertEqual(d["cornerstone_units"],120000)
        self.assertNotIn("cornerstone_units",extract(SUMMARY+lines.replace("小計 90,000","小計 91,000")))

    def test_ocr_and_invalid_approval(self):
        self.assertNotIn("issued",extract(ocr=[1]))
        self.assertNotIn("public_x",extract(SUMMARY.replace("900,000","905,000")+BLOCK))

    def test_capital_exclusions(self):
        for txt in ("於上市時已發行股份數目（超額配股權獲行使後）","已發行H股數目","禁售承諾"):
            self.assertNotIn("market_cap_hkd",extract(SUMMARY.replace("於上市時已發行股份數目（未行使超額配股權）",txt)+BLOCK))

    def test_prospectus_and_stock_code(self):
        text="股份代號：123 發售價將不會超過每股發售股份4港元，且預期將不低於每股發售股份2港元"
        self.assertEqual(research.prospectus_band(text,"00123")[:2],(2,4))
        with self.assertRaises(ValueError):
            research.prospectus_band(text,"00456")


class IntegratedTests(unittest.TestCase):
    setUp=fixture.IntegratedTests.setUp

    def collect(self,folder):
        with patch("allotments.read_pdf",return_value=(SUMMARY+BLOCK,[])):
            status=monitor.main(["update","--as-of","2025-12-31","--cache",str(self.cache),"--offline",
                                 "--db",str(self.db),"--research","month","--out",str(folder)])
        self.assertEqual(status,2)
        return check(folder,quiet=True)

    def test_review_terms_reuse_and_freeze(self):
        m=self.collect(self.out)
        second=self.collect(self.root/"next")
        self.assertEqual(m["research"],second["research"])
        self.assertEqual(m["research"]["investors"],2)
        self.assertEqual(second["extraction"],{})
        dest=self.root/"frozen"
        with closing(storage.readonly(self.db)) as db:
            history.export(db,m["as_of"],m["available_at"],dest)
        for name in research.EXPORTS:
            self.assertEqual((dest/name).read_bytes(),(self.out/name).read_bytes())
        (dest/"cornerstones.csv").write_text("tampered")
        with self.assertRaises(ValueError):
            check(dest,quiet=True)

    def test_independent_fields_and_reference_conflicts(self):
        self.collect(self.out)
        ref=self.root/"ref.csv"
        ref.write_text("date,code,price,public,international,cornerstone\n2025-12-01,00123,2.5,1268.87,3.0,120001\n")
        inv=self.root/"ref_inv.csv"
        inv.write_text("date,code,name,units\n2025-12-01,00123,Alpha Capital,90000\n2025-12-01,00123,乙投資有限公司,30000\n")
        score=evaluate_research.evaluate(self.out,ref,inv,"2025")
        self.assertEqual(score["reference_conflicts"],["00123"])
        self.assertEqual(score["fields"]["public_x"]["matched"],1)
        self.assertEqual(score["fields"]["international_x"]["errors"],["00123"])
        self.assertEqual(score["investors"]["name_and_qty_match"],2)

    def test_recheck_after_mismatch(self):
        self.collect(self.out)
        with patch("allotments.read_pdf",return_value=(SUMMARY.replace("1,000,000","1,000,001").replace(
                "900,000","900,001")+BLOCK,[])):
            rows=[]
            monitor.run(monitor.date(2025,12,31),self.cache,self.root/"later",True,db_path=self.db,
                        offers=dict(scope="month",documents=self.cache,ocr="off",metrics=rows))
            self.assertNotIn("issued",rows[0])
