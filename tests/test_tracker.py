"""Synthetic HKEX and CSRC snapshots. No third-party datasets or network."""
import csv
import json
import unittest
from datetime import date, datetime
from unittest.mock import patch

import test_pipeline as fixtures
import monitor
import pipeline
import pipeline_sources as src
import sources
from check import check


def document(day,kind="申請版本",version="第一次呈交"):
    return dict(d=day,nF=kind+"（"+version+"）",u1="#")


def application(i,day,name="Issuer A",state="A",docs=None):
    return dict(id=i,d=day,a=name,s=state,ls=[document(day)] if docs is None else docs,ps=[])


def notice(i=1,day="2025-12-11",destination="香港联合交易所"):
    return dict(manuscriptId=str(i),url=f"//www.csrc.gov.cn/csrc/c105984/c{i}/content.shtml",
                publishedTimeStr=day+" 12:30:00",title="关于甲股份有限公司境外发行上市备案通知书",
                content=f"你公司拟发行100股并在{destination}上市。&ensp;２０２５年１１月１日")


def report(m,listed=20):
    def tr(*xs):
        return "<tr>"+"".join(f"<td>{x}</td>" for x in xs)+"</tr>"
    return (f"<title>有關首次公開招股申請、除牌和停牌公司之報告（2025年{m}月）</title>"
            +tr("","GEM","主板","其他(1)","總數")
            +tr(f"於2025年{m}月28日的申請狀況(2)")
            +tr("1.已上市(6)",0,listed,1,listed+1)
            +tr("2.已獲上市委員會批准，待上市",2,6,1,9)
            +tr("3.處理中",5,7,2,14)
            +tr("(5)",f"於2025年{m}月受理之上市申請包括7家主板、1家GEM")
            +tr("3.由上市申請受理至發出聆訊文件函之間所需總營業日數的中位數",90))


class TrackerTests(unittest.TestCase):
    csv = fixtures.PipelineTests.csv

    def setUp(self):
        fixtures.PipelineTests.setUp(self)
        self.first = date(2025,12,1)
        self.end = date(2025,12,31)
        for b in src.BOARDS:
            self.feed(b,2024,[application(1,"01/11/2024","Issuer A" if b=="sehk" else "B","LP")])
        self.feed("gem",2025,[application(3,"07/12/2025","Example")])
        self.feed("sehk",2025,[application(2,"04/12/2025")])
        self.page([notice()])
        for m in (11,12):
            (self.cache/f"queue-2025-{m}.html").write_text(report(m,m*2))

    def feed(self,b,y,items,stamp="2025-12-31"):
        now = datetime.fromisoformat(stamp).replace(tzinfo=src.TZ)
        record = dict(genDate=str(int(now.timestamp()*1000)),uDate=now.strftime("%d/%m/%Y"),app=items)
        (self.cache/src.application_key(b,y)).write_text(json.dumps(record))

    def page(self,records,n=1,total=None):
        data = dict(page=n,total=total or len(records),rows=len(records),results=records,channelId=src.CHANNEL)
        (self.cache/src.notice_key(n)).write_text(json.dumps(dict(data=data)))

    def collect(self,name="out",end=None):
        return monitor.run(end or self.end,self.cache,self.root/name,True,self.file,self.db,
                           track=dict(start=self.first,live=False))

    def read(self,kind,name="out"):
        with (self.root/name/("pipeline_"+kind+".csv")).open(encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))

    def test_prior_ids_revisions_issuer_and_document_counts(self):
        r = application(2,"01/12/2025","Issuer　A")
        r["ps"] = [document(r["d"]),document("02/12/2025",version="修訂版"),
                   document("11/12/2025","聆訊後資料集"),dict(d=r["d"],nS1="整體協調人公告")]
        self.feed("sehk",2025,[r,application(9,"11/12/2025","甲開放式基金型公司")])
        self.collect()
        m = self.read("monthly")[0]
        self.assertEqual([m[k] for k in ("ap_documents","ap_issuers","first_seen","refile_candidates",
                                          "ap_revisions","phip_documents")],["3","2","1","1","1","1"])
        self.assertEqual(len(self.read("documents")),5)
        self.assertEqual(next(a for a in self.read("applications") if a["application_id"]=="2")["prior_id"],"1")

    def test_no_invented_filing_or_lapse_date(self):
        self.feed("sehk",2025,[application(4,"01/12/2025",state="LT",docs=[]),
                               application(5,"02/12/2025","Other","LP")])
        self.collect()
        m = self.read("monthly")[0]
        self.assertEqual((m["index_only"],m["ap_documents"]),("1","2"))
        rows = {r["application_id"]:r for r in self.read("applications")}
        self.assertEqual(rows["4"]["first_ap"],"")
        self.assertEqual((rows["5"]["status"],rows["5"]["status_observed"]),("LAPSED","2025-12-31"))

    def test_cutoff_masks_current_status_and_future_documents(self):
        self.feed("sehk",2025,[application(2,"01/12/2025",state="W",
            docs=[document("01/12/2025"),document("28/12/2025","聆訊後資料集")])])
        self.collect(end=date(2025,12,10))
        self.assertEqual({r["status"] for r in self.read("applications")},{"UNKNOWN_AS_OF"})
        self.assertEqual(self.read("notices"),[])
        self.assertEqual(self.read("monthly")[0]["phip_documents"],"0")
        self.assertEqual(self.read("queue")[0]["status"],"OPEN_MONTH")
        self.assertEqual(self.read("queue")[0]["active"],"")

    def test_queue_column_reorder_separate_other_and_ytd(self):
        self.collect()
        q = self.read("queue")[0]
        self.assertEqual([q[k] for k in ("main_active","gem_active","active","approved","other_active",
                                         "new_listings","accepted","median_days")],
                         ["7","5","12","8","2","2","8","90"])

    def test_no_missing_month_as_zero(self):
        (self.cache/"queue-2025-11.html").unlink()
        self.collect()
        self.assertEqual(self.read("queue")[0]["new_listings"],"")
        self.assertIn("NO_COMPARABLE_BASE",{r["reason"] for r in self.read("issues")})

    def test_wrong_month_or_broken_total(self):
        path = self.cache/"queue-2025-12.html"
        path.write_text(report(11))
        self.assertEqual(self.collect()["exit_code"],4)
        path.write_text(report(12).replace(">14<",">16<"))
        self.assertFalse(self.collect("bad")["sealed"])

    def test_reroute_unrelated_market_announcement(self):
        def download(url,path,limit):
            if path.name.startswith("queue") and "251231news" in url:
                path.write_text("<title>Another bulletin</title>")
            else:
                path.write_bytes((self.cache/path.name).read_bytes())
        with patch("sources.download",side_effect=download):
            m = monitor.run(self.end,self.cache,self.root/"out",True,self.file,self.db,
                            track=dict(start=self.first,live=True))
        self.assertIn("2512312news",m["sources"]["queue-2025-12.html"]["url"])
        self.assertEqual(self.read("queue")[0]["active"],"12")

    def test_notice_scope_dates_and_actual_page_size(self):
        circulation = dict(notice(2),title="关于甲境内未上市股份“全流通”备案通知书")
        intro = dict(notice(4),content="你公司以介绍方式在香港联合交易所上市。2025年12月1日")
        self.page([notice(),circulation],total=4)
        self.page([notice(3,destination="台湾证券交易所"),intro],2,4)
        self.collect()
        m = self.read("monthly")[0]
        self.assertEqual((m["hk_issuance"],m["hk_introduction"],m["hk_issuers"]),("1","1","1"))
        n = self.read("notices")[0]
        self.assertEqual((n["signed"],n["published"],n["lag_days"]),("2025-11-01","2025-12-11","40"))

    def test_page_gap_or_duplicate_cannot_seal(self):
        self.page([notice()],total=2)
        m = self.collect()
        self.assertEqual(m["exit_code"],3)
        self.assertFalse(m["sealed"])
        self.assertEqual(self.read("monthly")[0]["hk_issuance"],"")
        self.page([notice()],2,2)
        self.assertEqual(self.collect("duplicate")["exit_code"],4)

    def test_ambiguous_signature(self):
        row = notice()
        row["content"] += "2025年10月31日"
        self.page([row])
        self.collect()
        self.assertEqual(self.read("notices")[0]["signed"],"")
        self.assertEqual(self.read("notices")[0]["lag_days"],"")
        self.assertIn("CHECK_NOTICE",{r["reason"] for r in self.read("issues")})

    def test_unknown_feed_status_and_duplicate_id(self):
        self.feed("gem",2025,[application(3,"11/12/2025",state="NEW_CODE")])
        self.assertEqual(self.collect()["exit_code"],4)
        self.feed("gem",2025,[application(3,"11/12/2025")]*2)
        self.assertEqual(self.collect("dup")["exit_code"],4)

    def test_historical_restore_diff_and_replay(self):
        first = self.collect()
        self.feed("sehk",2025,[application(2,"04/12/2025",state="LP")])
        self.collect("later")
        delta = json.loads((self.root/"later"/"changes.json").read_bytes())
        self.assertEqual(delta["events"][0]["fields"]["status"],["ACTIVE","LAPSED"])
        with patch("sources.download",side_effect=AssertionError):
            monitor.main(["pit","--db",str(self.db),"--as-of",first["as_of"],
                          "--known-at",first["available_at"],"--out",str(self.root/"restored")])
        for f in pipeline.EXPORTS:
            self.assertEqual((self.root/"out"/f).read_bytes(),(self.root/"restored"/f).read_bytes())
        (self.root/"out"/"pipeline_queue.csv").write_text("modified")
        with self.assertRaisesRegex(ValueError,"pipeline replay"):
            check(self.root/"out",dict(first,sealed=False))

    def test_flags(self):
        for args in (["pit","--pipeline","recent"],["update","--fetch-pipeline"],
                     ["update","--month","2025-12","--pipeline","2026-01"]):
            with self.assertRaises(SystemExit):
                monitor.main(args)

    def test_incomplete_lookback_is_not_first_filing(self):
        (self.cache/src.application_key("sehk",2024)).unlink()
        self.collect()
        row = self.read("monthly")[0]
        self.assertEqual(row["first_seen"],"")
        self.assertEqual(row["application_coverage"],"MISSING_LOOKBACK")

    def test_no_current_index_is_source_failure(self):
        for board in src.BOARDS:
            (self.cache/src.application_key(board,2025)).unlink()
        self.assertEqual(self.collect()["exit_code"],3)
        self.assertEqual(self.read("monthly")[0]["ap_documents"],"")

    def test_missing_destination_is_not_zero(self):
        self.page([dict(notice(),content="拟发行股份。2025年12月1日")])
        self.collect()
        self.assertEqual(self.read("monthly")[0]["hk_notices"],"")
        self.assertEqual(self.read("notices")[0]["category"],"REVIEW")

    def test_board_and_external_links(self):
        r = application(3,"05/12/2025")
        r["w"] = "sehk/2025/3/documents/warning.pdf"
        self.feed("gem",2025,[r])
        self.assertEqual(self.collect()["exit_code"],4)
        self.page([dict(notice(),url="https://invalid.example/csrc/c105984/c1/content.shtml")])
        self.assertEqual(self.collect("fake")["pipeline"]["issues"]["INVALID_PAGE"],1)

    def test_stale_cache_cannot_claim_complete_notice_counts(self):
        m = self.collect()
        m["sources"]["csrc-1.json"]["retrieved_at"] = "2025-12-12T00:00:00+08:00"
        stats,tables = pipeline.derive(self.root/"out",m["sources"],self.first,self.end)
        self.assertIn("STALE_NOTICES",stats["issues"])
        self.assertNotIn("hk_notices",tables["pipeline_monthly.csv"][0])
