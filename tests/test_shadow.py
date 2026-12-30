import sys, tempfile, unittest
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from collectors.etf_shadow.db import ShadowDb
from collectors.etf_shadow.freshness import FreshnessError, atomic_write_json
from collectors.etf_shadow.holdings_collect import _streaks, IssuerRun, accept
from collectors.etf_shadow.issuers import KEYS
from collectors.etf_shadow.issuers.base import is_kr_code, rows_from_table
from collectors.etf_shadow.krx_etf import parse_etf_daily
from collectors.etf_shadow.models import EtfDay, Fund, HoldingRow, Quality
from collectors.etf_shadow.rate_limit import LocalRateLimiter
from collectors.etf_shadow import queries

class T(unittest.TestCase):
    def test_registry_11_with_timefolio(self):
        self.assertEqual(len(KEYS),11); self.assertIn("timefolio",KEYS)
    def test_extra_ca_loads(self):
        """더한 중간 인증서가 깨지면 조용히 무시돼 키움, 하나를 못 받는다"""
        import ssl
        from collectors.etf_shadow.issuers.ca_extra import CA_EXTRA_PEM
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.load_verify_locations(cadata=CA_EXTRA_PEM)
        names = {dict(x[0] for x in c['subject'])['commonName'] for c in ctx.get_ca_certs()}
        self.assertEqual(names, {'Sectigo RSA Organization Validation Secure Server CA', 'DigiCert Global G2 TLS RSA SHA256 2020 CA1'})

    def test_cash_filtered(self):
        self.assertFalse(is_kr_code("KRD010010001")); self.assertTrue(is_kr_code("005930"))
        html="<tr><td>005930</td><td>삼성전자</td><td>10</td><td>1000</td><td>50.0</td></tr>" \
             "<tr><td>KRD010</td><td>현금</td><td>1</td><td>10</td><td>1</td></tr>"
        self.assertEqual(list(rows_from_table(html,"kodex")),["005930"])
    def test_accept(self):
        self.assertIsNotNone(accept("KODEX 200",None)); self.assertIsNone(accept("KODEX 미국S&P500",None))
    def test_rate_limit_reservation(self):
        now=[100.0]; slept=[]
        lim=LocalRateLimiter(rate=1.0,jitter=0,clock=lambda:now[0],sleep=slept.append)
        lim.acquire("h"); lim.acquire("h"); self.assertEqual(slept,[1.0])
        lim.cap_rate("h",0.5); lim.acquire("h"); self.assertEqual(slept[-1],2.0)
    def test_freshness_refuses_regress(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"shadow"/"x.json"; atomic_write_json(p,{"basis_date":"2026-12-18"})
            with self.assertRaises(FreshnessError): atomic_write_json(p,{"basis_date":"2026-12-17"})
    def test_publish_path_blocked(self):
        with self.assertRaises(ValueError):
            atomic_write_json(Path("/tmp/public/data/etf_flow.json"),{"basis_date":"2026-12-18"})
    def test_whole_empty_keeps_streak(self):
        f=Fund("kodex:1","kodex","1","069500","KODEX 200","시장대표",False,"full",True,2,"s")
        res=IssuerRun("kodex",funds={f.fund_id:f},empty={f.fund_id,"kodex:2"})
        out,dropped=_streaks(res); self.assertEqual(out[0].empty_streak,2); self.assertEqual(dropped,0)
    def test_krx_parse_and_queries(self):
        with tempfile.TemporaryDirectory() as d:
            db=ShadowDb(Path(d)/"shadow.db"); db.init()
            for day,shrs in ((date(2026,12,17),1000),(date(2026,12,18),1100)):
                db.upsert_etf_days([EtfDay("069500",day,"KODEX 200",40000,40000,shrs,shrs*40000,1,1,1,"코스피200","KRX:etp/etf_bydd_trd")])
            db.upsert_funds([Fund("kodex:1","kodex","1","069500","KODEX 200","시장대표",False,"full",True,0,"s")])
            db.put_holdings("kodex:1",date(2026,12,18),
              [HoldingRow("005930","삼성전자",10,50.0,1000,"ETF_ISSUERS:kodex",Quality.OK)])
            p=queries.periods(db,ns=(1,))
            self.assertEqual(p["periods"]["1"][0]["code"],"005930")
            self.assertEqual(p["periods"]["1"][0]["inflow"],2000000)
    def test_krx_payload(self):
        rows,bad=parse_etf_daily({"OutBlock_1":[{"BAS_DD":"20261218","ISU_SRT_CD":"069500","NAV":"1"}]},date(2026,12,18))
        self.assertEqual((len(rows),bad),(1,0))
if __name__=="__main__": unittest.main()
