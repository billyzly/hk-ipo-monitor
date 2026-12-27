"""Synthetic prices only. No network, user workbooks or licensed data."""
import csv
import json
import unittest
from datetime import date, timedelta
from decimal import Decimal as D
from unittest.mock import patch

import test_pipeline as fixtures
import aftermarket as market
import market_sources as feeds
import monitor
import sources
from check import check


class MarketTests(unittest.TestCase):
    csv = fixtures.PipelineTests.csv

    def setUp(self):
        fixtures.PipelineTests.setUp(self)
        self.first = date(2025,12,1)
        self.days = [self.first+timedelta(days=i) for i in range(31)
                     if (self.first+timedelta(days=i)).weekday()<5]
        self.end = self.days[19]
        self.start = str(self.first)
        self.src = self.cache/"tencent-00123-2025-12-01.json"
        self.index()
        self.prices()

    def index(self,skip=None):
        points = [{"date":"2025-11-28","close":100}]
        points.extend({"date":str(d),"close":101+i} for i,d in enumerate(self.days) if d!=skip)
        (self.cache/"hsi").write_text(json.dumps({"data":[dict(indexCode="00001.00",valueHistory=points)]}))

    def prices(self,skip=(),price="2.00"):
        data = [[str(d),"2",price if i==0 else "2.50","3","1","100"] for i,d in enumerate(self.days)
                if i not in skip]
        self.src.write_text(json.dumps({"data":{"hk00123":{"day":data}}}))

    def report(self,i=0,body=None,gem=False):
        board = "GEM" if gem else "Main"
        name = "GROWTH ENTERPRISE MARKET" if gem else "MAIN BOARD"
        day = self.days[i]
        path = self.cache/feeds.daily_key(board,day)
        body = body or "2 2 3 100\n</font></pre><pre><font size='1'> 2 2 1 196"
        path.write_text(f'{name} DATE: {day.day} DEC 2025\nHANG SENG INDEX {101+i} - {100+i}\n'
                        '<a name="quotations">PRV.CLO./ SHARES TRADED/\nCLOSING BID LOW TURNOVER\n'
                        f'  123 EXAMPLE HKD {body}\n<a name="sales_all">')
        return path

    def collect(self,name="out",end=None):
        return monitor.run(end or self.end,self.cache,self.root/name,True,self.file,self.db,
                           market=dict(start=self.start,live=False))

    def read(self,table="returns",name="out"):
        with (self.root/name/("market_"+table+".csv")).open(encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))

    def test_pending_not_zero_and_exact_break(self):
        m = self.collect(end=self.days[4])
        self.assertEqual(m["exit_code"],2)
        self.assertEqual(m["aftermarket"]["sessions"],5)
        r = self.read()[0]
        self.assertEqual(D(r["d1_return"]),D("-.2"))
        self.assertEqual(D(r["d1_excess"]),D("-.21"))
        self.assertEqual(D(r["d1_to_d5"]),D(".25"))
        self.assertEqual(r["d5_below"],"0")
        self.assertEqual(r["d20_status"],"PENDING")
        self.assertEqual(r["d20_return"],"")
        a,b,c = self.read("summary")
        self.assertEqual((a["below"],b["below"],c["break_rate"]),("1","0",""))
        self.assertEqual(a["matched_n"],"0")
        self.assertEqual((c["pending"],c["valid"]),("1","0"))
        self.assertEqual(self.read("daily")[0]["amount"],"")
        self.assertEqual(self.read("daily")[0]["turnover"],"")

    def test_official_halt_and_no_trade_extend_window(self):
        self.report(0,"TRADING SUSPENDED")
        self.report(1,"- - - -\n- - - -")
        self.prices(skip={0,1})
        self.collect(end=self.days[21])
        self.assertEqual(self.read()[0]["d20_day"],str(self.days[21]))
        self.assertEqual(self.read()[0]["d1_day"],str(self.days[2]))
        self.assertEqual([r["status"] for r in self.read("daily")[:2]],["SUSPENDED","NO_TRADE"])

    def test_missing_date_blocks_later_ordinals(self):
        self.prices(skip={2})
        self.collect()
        r = self.read()[0]
        self.assertEqual((r["d1_status"],r["d5_status"],r["d20_status"]),("OBSERVED","GAP","GAP"))
        self.assertEqual(self.read("summary")[1]["blocked"],"1")

    def test_vendor_date_outside_calendar(self):
        self.index(skip=self.days[2])
        self.collect()
        self.assertEqual(self.read()[0]["d5_status"],"GAP")
        self.assertEqual(self.read("issues")[0]["detail"],"hsi")

    def test_cannot_promote_conflicting_quotes(self):
        self.report()
        self.prices(price="2.01")
        m = self.collect()
        self.assertFalse(m["sealed"])
        self.assertEqual(m["exit_code"],4)
        self.assertEqual(self.read()[0]["d1_status"],"CONFLICT")
        self.assertEqual(self.read("summary")[0]["break_rate"],"")

    def test_page_break_half_day_and_issued_denominator(self):
        self.report()
        m = self.collect()
        self.assertEqual(self.read("summary")[0]["matched_n"],"1")
        folder = self.root/"out"
        _,tables = market.derive(folder,market.cohort(folder,self.start,self.end),m["sources"],
                                 self.end,self.start,[dict(date=self.start,code="00123",issued=2000)])
        first = tables["market_daily.csv"][0]
        self.assertEqual((first["amount"],first["turnover"]),(196,D(".05")))
        self.assertEqual(first["status"],"MATCHED")
        self.assertEqual(first["hsi"],101)

    def test_quote_section_required_and_board_bound(self):
        path = self.report(gem=True)
        self.assertEqual(feeds.hkex(path,"GEM",self.first,{"00123"})[0]["00123"][2],100)
        with self.assertRaises(ValueError):
            feeds.hkex(path,"Main",self.first,{"00123"})
        path.write_text(path.read_text().split("sales_all")[0])
        with self.assertRaises(ValueError):
            feeds.hkex(path,"GEM",self.first,{"00123"})

    def test_missing_benchmark_cannot_seal(self):
        (self.cache/"hsi").unlink()
        m = self.collect()
        self.assertEqual(m["exit_code"],3)
        self.assertFalse(m["sealed"])

    def test_invalid_or_adjusted_data(self):
        for bad in ("1,00","0","100.1","Infinity","NaN"):
            with self.assertRaises(ValueError):
                feeds.num(bad,True)
        self.src.write_text(self.src.read_text().replace('"day"','"qfqday"'))
        self.assertEqual(self.collect()["exit_code"],3)

    def test_amount_conflict_keeps_price_and_volume(self):
        self.report()
        (self.cache/"east-00123-2025-12-01.json").write_text(json.dumps(
            {"data":{"market":116,"code":"00123","klines":["2025-12-01,2,2,3,1,100,198"]}}))
        self.collect()
        self.assertEqual(self.read("daily")[0]["amount"],"")
        self.assertEqual(self.read("issues")[0]["reason"],"AMOUNT_CONFLICT")
        self.assertEqual(self.read()[0]["d1_status"],"OBSERVED")

    def test_pit_replay_and_diff(self):
        m = self.collect()
        self.prices(price="2.60")
        self.collect("later")
        changes = json.loads((self.root/"later"/"changes.json").read_text())
        self.assertIn("aftermarket",changes["events"][0]["fields"])
        with patch("sources.download",side_effect=AssertionError):
            monitor.main(["pit","--db",str(self.db),"--as-of",m["as_of"],
                          "--known-at",m["available_at"],"--out",str(self.root/"pit")])
        self.assertEqual(self.read(name="pit"),self.read())
        self.assertNotEqual(self.read(name="later"),self.read())
        (self.root/"out"/"market_daily.csv").write_text("edited")
        with self.assertRaisesRegex(ValueError,"market replay mismatch"):
            check(self.root/"out",dict(m,sealed=False))

    def test_offline_and_explicit_live_only(self):
        with patch("sources.download",side_effect=AssertionError):
            self.collect()
        with self.assertRaises(SystemExit):
            monitor.main(["pit","--aftermarket","month"])
        with self.assertRaises(SystemExit):
            monitor.main(["update","--fetch-quotes"])
        cache = sources.Collector(self.root/"new",self.cache,True)
        with patch("sources.download",side_effect=lambda url,path,limit: path.write_bytes(b"new")):
            self.assertEqual(cache.get("hsi",feeds.INDEX,live=True).read_bytes(),b"new")
            self.assertEqual(cache.sources["hsi"]["origin"],"live")

    def test_label_coverage_and_monthly_counts(self):
        from evaluate_market import evaluate
        self.report()
        self.collect(end=self.first)
        row = self.read("monthly")[0]
        self.assertEqual((row["month"],row["valid"],row["below"]),("2025-12","1","1"))
        f = self.root/"labels.csv"
        line = "2025-12-01,00123,1,2025-12-01,2,100,-0.2\n"
        f.write_text("date,code,session,day,close,volume,return\n"+line)
        stats = evaluate(self.root/"out",f)["fields"]
        self.assertEqual(stats["return"]["matched"],1)
        self.assertEqual(stats["amount"]["unlabelled"],1)
        f.write_text(f.read_text()+line)
        with self.assertRaises(ValueError):
            evaluate(self.root/"out",f)

    def test_live_fallback_when_link_exists_but_download_fails(self):
        def download(url,path,limit,prefix=None):
            if path.name=="calendar-main":
                path.write_text("/d251201e.htm")
            elif path.name.startswith("hkex"):
                self.assertEqual(prefix,4194304)
                raise OSError("gone")
            elif path.name.startswith("east"):
                path.write_text(json.dumps({"data":{"market":116,"code":"00123",
                                                   "klines":["2025-12-01,2,2,3,1,100,196"]}}))
            else:
                path.write_bytes((self.cache/path.name).read_bytes())
        with patch("sources.download",side_effect=download):
            monitor.run(self.first,self.cache,self.root/"out",True,self.file,self.db,
                        market=dict(start=self.start,live=True))
        self.assertEqual(self.read("daily")[0]["status"],"MATCHED")
        self.assertEqual(self.read("daily")[0]["amount"],"196")
