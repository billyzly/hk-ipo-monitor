import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"hk-ipo-monitor/scripts"))
import monitor as m
from allotments import proposals
from check import check


class MonitorTests(unittest.TestCase):
    def test_calendar(self):
        self.assertEqual(m.last(date(2028,2,1)), date(2028,2,29))
        self.assertEqual(m.last(date(2027,2,1)), date(2027,2,28))
        self.assertEqual(m.month(date(2027,1,31),-23), date(2025,2,1))
        self.assertEqual(m.month(date(2027,1,31),-11), date(2026,2,1))

    def test_methods(self):
        for issue,expected in [('由GEM轉往主板上市','transfer'),('介紹上市','introduction'),
                               ('特殊目的收購公司併購','de-spac'),('100000','ipo'),('未知','review')]:
            self.assertEqual(m.classify('Company',issue,'A'),expected)
        self.assertEqual(m.classify('Example - DRS','3000','A'),'secondary/dr')

    def test_ah(self):
        data={'data':[{'indexCode':'01044.00','valueHistory':[
            {'date':d,'close':v} for d,v in [('2024-02-29',100),('2025-01-31',120),
                                             ('2025-02-28',125),('2025-03-03',150)]]}]}
        a,s=m.prices(data,date(2025,2,28))
        self.assertAlmostEqual(a['h_discount'],0.2)
        self.assertAlmostEqual(a['yoy']['change'],0.25)
        self.assertEqual(a['high']['close'],125)
        self.assertEqual(len(s),3)
        with self.assertRaises(ValueError):
            m.prices(data,date(2025,4,30))

    def test_candidate(self):
        self.assertEqual(proposals('total 1,000,000 HK 120,000 global 880,000')[0][1],1000000)
        self.assertFalse(proposals('total 1,000,000 HK 120,000 global 880,001'))

    def test_missing_sources(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)
            r=m.run(date(2025,1,31),p/'cache',p,True)
            self.assertTrue(r['issues'])
            self.assertIsNone(r['stats']['month']['hkd'])
            with self.assertRaises(ValueError):
                check(p)

    def test_prior_layouts(self):
        from zipfile import ZipFile
        from xml.etree import ElementTree as ET
        u = "https://www1.hkexnews.hk/example.pdf"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "prior.xlsx"
            for col, label, source in [("W", "发售单位数", "配发原表"), ("AK", "发售股数", "配发结果")]:
                with ZipFile(path, "w") as z:
                    for sheet in (2, 9):
                        c = col if sheet == 2 else "K"
                        headers = {"G": label, c: source} if sheet == 2 else {"G": "发售股数", "K": "配发依据"}
                        data = {"D": "46000", "B": "01234", "F": "2.5", "G": "1000"} if sheet == 2 else {}
                        root = ET.Element("worksheet")
                        for i, cells in enumerate((headers, data), 1):
                            row = ET.SubElement(root, "row", r=str(i))
                            for key, value in cells.items():
                                ET.SubElement(ET.SubElement(row, "c", r=key+str(i)), "v").text = value
                        rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
                        ET.SubElement(root, "hyperlink", {"ref": c+"2", rid: "src"})
                        z.writestr(f"xl/worksheets/sheet{sheet}.xml", ET.tostring(root))
                        z.writestr(f"xl/worksheets/_rels/sheet{sheet}.xml.rels",
                                   f'<Relationships><Relationship Id="src" Target="{u}"/></Relationships>')
                self.assertEqual(list(m.carry(path).values()), [(1000, u)])

    def test_normalization(self):
        self.assertEqual(m.ALIASES[m.clean('華泰金融控股（香 港）有限公司')],'华泰国际')

if __name__=='__main__':
    unittest.main()
