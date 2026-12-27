import hashlib, json, sqlite3, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from collectors.etf_shadow import queries
from collectors.etf_shadow.export_shadow import build_shadow
from collectors.etf_shadow.final_builder import build_final
from collectors.etf_shadow.stock_turnover import (
    denominator, load_turnover_json, load_turnover_sqlite, pct_tp)
from test_final_builder import make_db


def turnover_for(days, value=200_000_000, codes=("005930", "000660")):
    return {c: {str(d): value for d in days} for c in codes}


class T(unittest.TestCase):
    def test_denominator_strict_missing_and_zero(self):
        m = {"005930": {"2026-12-21": 100.0, "2026-12-22": 0.0}}
        self.assertEqual(
            denominator(m, "005930", ["2026-12-21", "2026-12-22"]), 100.0)
        # 하루라도 없으면 부분 합을 쓰지 않는다
        self.assertIsNone(
            denominator(m, "005930", ["2026-12-18", "2026-12-21"]))
        self.assertIsNone(denominator(m, "000660", ["2026-12-21"]))
        self.assertIsNone(denominator(None, "005930", ["2026-12-21"]))
        self.assertIsNone(denominator(
            {"005930": {"2026-12-21": 0.0}}, "005930", ["2026-12-21"]))
        # pct는 퍼센트 단위다. 200만원 나누기 2억원은 1.0퍼센트다.
        # tp는 단위와 분자 확인 전 보류라 후보값 25.0을 내보내지 않는다.
        self.assertEqual(pct_tp(2_000_000, 50_000_000, 200_000_000),
                         (1.0, None))
        self.assertEqual(pct_tp(-2_000_000, 50_000_000, 200_000_000),
                         (-1.0, None))
        # 소수 4자리 반올림은 종전 비율 소수 6자리와 같은 정밀도다.
        self.assertEqual(pct_tp(12_345, None, 100_000_000), (0.0123, None))
        self.assertEqual(pct_tp(1, 1, None), (None, None))
        self.assertEqual(pct_tp(None, 50_000_000, 200_000_000),
                         (None, None))

    def test_periods_pct_tp_connected(self):
        with tempfile.TemporaryDirectory() as td:
            db, days = make_db(td)
            p = queries.periods(db, stock_turnover=turnover_for(days),
                                stock_turnover_source="synthetic")
            # 1일 몫 200만원, ETF 거래대금 몫 5000만원, 분모 2억원
            row = {r["code"]: r for r in p["periods"]["1"]}["005930"]
            self.assertEqual(row["pct"], 1.0)
            self.assertIsNone(row["tp"])
            self.assertEqual(row["stock_turnover"], 200_000_000)
            # 5일 몫 1000만원, 거래대금 몫 2.5억원, 분모 10억원
            row5 = {r["code"]: r for r in p["periods"]["5"]}["005930"]
            self.assertEqual(row5["pct"], 1.0)
            self.assertIsNone(row5["tp"])
            for key in ("1", "5", "20"):
                self.assertEqual(p["period_meta"][key]["pct_status"],
                                 "stock_turnover_connected")
                self.assertEqual(p["period_meta"][key]["pct_missing_rows"], 0)
                self.assertEqual(
                    p["period_meta"][key]["tp_status"],
                    "tp_activation_hold_unit_and_numerator_unverified")
            final = build_final(p, queries.days(db))
            self.assertEqual(final["periods"]["1"]["rows"][0]["pct"], 1.0)
            self.assertIsNone(final["periods"]["1"]["rows"][0]["tp"])
            self.assertIn("퍼센트 단위", final["notes"][2])
            self.assertIn("tp는 단위와 분자 확인 전 활성화 보류",
                          final["notes"][2])

    def test_periods_partial_missing_keeps_none(self):
        with tempfile.TemporaryDirectory() as td:
            db, days = make_db(td)
            m = turnover_for(days)
            del m["005930"][str(days[-3])]  # 5일 구간 안 하루 결측
            p = queries.periods(db, stock_turnover=m,
                                stock_turnover_source="synthetic")
            row1 = {r["code"]: r for r in p["periods"]["1"]}["005930"]
            row5 = {r["code"]: r for r in p["periods"]["5"]}["005930"]
            self.assertEqual(row1["pct"], 1.0)
            self.assertIsNone(row1["tp"])
            self.assertIsNone(row5["pct"]); self.assertIsNone(row5["tp"])
            self.assertEqual(p["period_meta"]["1"]["pct_status"],
                             "stock_turnover_connected")
            self.assertEqual(p["period_meta"]["5"]["pct_status"],
                             "stock_turnover_partial")
            self.assertEqual(p["period_meta"]["5"]["pct_missing_rows"], 1)

    def test_no_input_keeps_none_and_status(self):
        with tempfile.TemporaryDirectory() as td:
            db, days = make_db(td)
            p = queries.periods(db)
            row = p["periods"]["1"][0]
            self.assertIsNone(row["pct"]); self.assertIsNone(row["tp"])
            self.assertIsNone(row["stock_turnover"])
            self.assertEqual(p["period_meta"]["1"]["pct_status"],
                             "stock_turnover_missing")

    def test_json_contract_validation(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "turnover.json"
            path.write_text(json.dumps({
                "source": "synthetic", "unit": "KRW", "as_of": "2026-12-22",
                "rows": {"005930": {"2026-12-22": 100}}}))
            m, source = load_turnover_json(path)
            self.assertEqual(m["005930"]["2026-12-22"], 100.0)
            self.assertEqual(source, "synthetic")
            for bad in ({"unit": "eok", "rows": {}},
                        {"unit": "KRW", "rows": {"005930": {"2026-12-22": -1}}},
                        {"unit": "KRW", "rows": {"005930": {"2026-12-22": True}}}):
                path.write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    load_turnover_json(path)

    def test_sqlite_readonly_and_unit_explicit(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "dashboard.db"
            con = sqlite3.connect(path)
            con.execute("CREATE TABLE price_daily (code TEXT, date TEXT, trd_val REAL)")
            con.execute("CREATE TABLE ohlc_daily (code TEXT, date TEXT, close REAL, volume REAL)")
            # price_daily 실값 2억원, ohlc 어림은 덮여야 한다
            con.execute("INSERT INTO price_daily VALUES ('005930','2026-12-22',2.0)")
            con.execute("INSERT INTO ohlc_daily VALUES ('005930','2026-12-22',70000,1000)")
            # price_daily 없는 날은 종가 곱하기 거래량 어림
            con.execute("INSERT INTO ohlc_daily VALUES ('005930','2026-12-21',70000,2000)")
            con.commit(); con.close()
            before = hashlib.sha256(path.read_bytes()).hexdigest()
            m, source = load_turnover_sqlite(path, "eok")
            self.assertEqual(m["005930"]["2026-12-22"], 200_000_000.0)
            self.assertEqual(m["005930"]["2026-12-21"], 140_000_000.0)
            self.assertIn("unit=eok", source)
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),
                             before)
            with self.assertRaises(ValueError):
                load_turnover_sqlite(path, None)
            m2, _ = load_turnover_sqlite(path, "won")
            self.assertEqual(m2["005930"]["2026-12-22"], 2.0)

    def test_manifest_used_basis_range_and_turnover_source(self):
        with tempfile.TemporaryDirectory() as td:
            db, days = make_db(td)
            out = Path(td) / "shadow" / "etf"
            code, manifest = build_shadow(
                db, out, stock_turnover=turnover_for(days),
                stock_turnover_source="synthetic")
            self.assertEqual(code, 0)
            # 쓴 티커는 069500뿐이라 범위가 하루로 좁혀진다.
            # 전체 pdf_basis_dates에는 안 쓴 123456의 옛 기준일도 있다.
            self.assertEqual(manifest["used_pdf_basis_range"],
                             {"min": str(days[-2]), "max": str(days[-2]),
                              "n_tickers": 1})
            self.assertEqual(manifest["pdf_basis_by_ticker"],
                             {"069500": str(days[-2])})
            self.assertEqual(sorted(manifest["pdf_basis_dates"]),
                             sorted([str(days[-2]), str(days[-10])]))
            self.assertEqual(manifest["stock_turnover_source"], "synthetic")
            self.assertEqual(manifest["period_meta"]["1"]["pdf_basis_range"],
                             manifest["used_pdf_basis_range"])
            saved = json.loads((out / "manifest.json").read_text())
            self.assertEqual(saved["used_pdf_basis_range"],
                             manifest["used_pdf_basis_range"])
            final = json.loads((out / "etf_flow.json").read_text())
            self.assertEqual(final["periods"]["1"]["rows"][0]["pct"], 1.0)
            self.assertIsNone(final["periods"]["1"]["rows"][0]["tp"])
            self.assertEqual(
                manifest["period_meta"]["1"]["tp_status"],
                "tp_activation_hold_unit_and_numerator_unverified")

    def test_used_basis_range_empty(self):
        self.assertEqual(queries.used_basis_range({}, set()),
                         {"min": None, "max": None, "n_tickers": 0})
        self.assertEqual(queries.pdf_basis_by_ticker_of({}, {"069500"}), {})


if __name__ == "__main__":
    unittest.main()
