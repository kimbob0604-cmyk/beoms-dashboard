"""정기변경 계산이 ETF 저장소(etf_shadow.db)를 읽는 부분. 실제 DB 와 네트워크를 쓰지 않는다."""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build_rebal as R


class Source(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        db = Path(self.dir.name) / 'e.db'
        c = sqlite3.connect(db)
        c.executescript('CREATE TABLE fund(fund_id,name); CREATE TABLE holding(fund_id,basis_date,stock_code,stock_name,quantity,market_value);'
                        'CREATE TABLE etf_daily(ticker,trade_date,name,base_index,net_assets); CREATE TABLE meta(ticker,leverage);')
        c.execute("INSERT INTO fund VALUES('k','KODEX 200')")
        c.executemany('INSERT INTO holding VALUES(?,?,?,?,?,?)', [
            ('k', '2026-12-08', '000001', '작은', 10, 100.0), ('k', '2026-12-08', '000002', '큰', 10, 300.0),
            ('k', '2026-12-08', 'KRD010010001', '원화', 0, 50.0), ('k', '2026-12-08', '000003', '금액 없음', 5, None),
            ('k', '2026-12-09', '000001', '작은', 10, 100.0)])
        e = 1e8
        c.executemany('INSERT INTO etf_daily VALUES(?,?,?,?,?)', [
            ('A', '2026-12-08', 'KODEX 200', '코스피 200', 100 * e), ('B', '2026-12-08', 'X 200액티브', '코스피 200', 20 * e),
            ('C', '2026-12-08', 'X 200TR', '코스피 200 TR', 30 * e), ('D', '2026-12-08', 'X 레버리지', '코스피 200', 40 * e),
            ('A', '2026-12-09', 'KODEX 200', '코스피 200', 0)])
        c.executemany('INSERT INTO meta VALUES(?,?)', [('D', 2.0), ('B', None)])
        c.commit()
        c.close()
        R._pdf_cache.clear()
        self.p = mock.patch.object(R, 'ETF_DB', db)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        R._pdf_cache.clear()
        self.dir.cleanup()

    def test_pdf(self):
        """현금 행과 금액 없는 행은 빼고, 큰 종목부터"""
        self.assertEqual([(c, x['w']) for c, x in R.pdf('KODEX 200', '2026-12-08').items()], [('000002', 0.75), ('000001', 0.25)])
        self.assertEqual(R.pdf('KODEX 200', '2026-12-31'), {})

    def test_dates(self):
        self.assertEqual(R.pdf_dates({'KODEX 200', '없는 ETF'}), {'KODEX 200': ['2026-12-08', '2026-12-09']})

    def test_aum_skips_day_without_assets(self):
        """순자산이 아직 0 인 날은 앞날을 쓴다. 액티브, TR, 2배는 따로 센다"""
        self.assertEqual(R.aum({'etf1': ['코스피 200'], 'tr': ['코스피 200 TR']}, '2026-12-09'),
                         {'etf1': 100.0, 'tr': 30.0, 'act': 20.0, 'lev': 40.0, 'date': '2026-12-08'})

    def test_no_store(self):
        with mock.patch.object(R, 'ETF_DB', Path(self.dir.name) / 'none.db'):
            self.assertFalse(R.etf_ok())


if __name__ == '__main__':
    unittest.main()
