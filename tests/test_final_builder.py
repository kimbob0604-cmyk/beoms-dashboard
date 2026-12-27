import json, sys, tempfile, unittest
from datetime import date, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from collectors.etf_shadow.db import ShadowDb
from collectors.etf_shadow.export_shadow import build_shadow
from collectors.etf_shadow.final_builder import build_final, write_final
from collectors.etf_shadow.issuers.kodex import Kodex
from collectors.etf_shadow.issuers.koact import KoAct
from collectors.etf_shadow.issuers.sol import Sol
from collectors.etf_shadow.issuers.timefolio import TimeFolio
from collectors.etf_shadow.models import EtfDay, Fund, HoldingRow, Quality
from collectors.etf_shadow import queries


def make_db(path, ndays=22):
    db = ShadowDb(Path(path) / "shadow.db"); db.init()
    start = date(2026, 11, 23)
    days = []
    d = start
    while len(days) < ndays:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    # 알려진 ETF 069500은 매일 좌수 증가, 모르는 ETF 999999는 마지막 날만 큰 증가
    for i, day in enumerate(days):
        shrs = 1000 + i * 100
        db.upsert_etf_days([EtfDay("069500", day, "KODEX 200", 40000, 40000, shrs,
                                   shrs * 40000, 100000000, 1, 1, "코스피200",
                                   "KRX:etp/etf_bydd_trd")])
        shrs2 = 1000 if i < len(days) - 1 else 2000
        db.upsert_etf_days([EtfDay("999999", day, "모르는 ETF", 10000, 10000, shrs2,
                                   shrs2 * 10000, 50000000, 1, 1, None,
                                   "KRX:etp/etf_bydd_trd")])
    db.upsert_funds([Fund("kodex:1", "kodex", "1", "069500", "KODEX 200", "시장대표",
                          False, "full", True, 0, "s"),
                     Fund("kodex:2", "kodex", "2", "123456", "다른 ETF", "시장대표",
                          False, "full", True, 0, "s")])
    db.put_holdings("kodex:1", days[-2],
                    [HoldingRow("005930", "삼성전자", 10, 50.0, 1000,
                                "ETF_ISSUERS:kodex", Quality.OK),
                     HoldingRow("000660", "SK하이닉스", 10, 50.0, 1000,
                                "ETF_ISSUERS:kodex", Quality.OK)])
    db.put_holdings("kodex:2", days[max(0, len(days) - 10)],
                    [HoldingRow("005930", "삼성전자", 10, 10.0, 1000,
                                "ETF_ISSUERS:kodex", Quality.OK)])
    return db, days


class FakeHttp:
    def __init__(self, payload=None, text_value=""):
        self.payload = payload; self.text_value = text_value
    def cap_rate(self, host, rate):
        pass
    def json(self, *a, **k):
        return self.payload
    def text(self, *a, **k):
        return self.text_value


class T(unittest.TestCase):
    def test_coverage_numeric_per_period_not_overwritten(self):
        with tempfile.TemporaryDirectory() as td:
            db, days = make_db(td)
            p = queries.periods(db)
            self.assertIsInstance(p["coverage"], dict)
            for key in ("1", "5", "20"):
                self.assertIsInstance(p["coverage"][key], (int, float))
                self.assertEqual(p["coverage"][key], p["period_meta"][key]["coverage"])
                self.assertEqual(p["period_meta"][key]["n_total"], 2)
                self.assertEqual(p["period_meta"][key]["n_etfs"], 1)
                self.assertEqual(p["period_meta"][key]["end"], str(days[-1]))
            # 1일은 모르는 ETF 유입이 커서 coverage가 낮고 20일은 다르다. 덮어쓰기가 아니다.
            self.assertNotEqual(p["coverage"]["1"], p["coverage"]["20"])
            self.assertEqual(p["period_meta"]["1"]["start"], str(days[-1]))
            self.assertEqual(p["period_meta"]["5"]["start"], str(days[-5]))
            self.assertEqual(p["period_meta"]["20"]["start"], str(days[-20]))

    def test_period_inflow_is_window_sum(self):
        with tempfile.TemporaryDirectory() as td:
            db, days = make_db(td)
            p = queries.periods(db, ns=(1, 5))
            one = {r["code"]: r["inflow"] for r in p["periods"]["1"]}
            five = {r["code"]: r["inflow"] for r in p["periods"]["5"]}
            # 알려진 ETF 하루 유입 100좌 곱하기 40000원, 비중 50퍼센트라 종목 몫 하루 200만원
            self.assertEqual(one["005930"], 2000000)
            self.assertEqual(five["005930"], 10000000)

    def test_holdings_asof_definition_max_latest_pdf(self):
        with tempfile.TemporaryDirectory() as td:
            db, days = make_db(td)
            p = queries.periods(db, ns=(1,))
            self.assertEqual(p["holdings_asof"], str(days[-2]))
            self.assertEqual(p["pdf_basis_dates"], sorted([str(days[-2]), str(days[-10])]))
            self.assertIn("max_latest_pdf", p["holdings_asof_definition"])

    def test_union_rows_three_sorts(self):
        rows = [{"code": f"{i:06d}", "inflow": i - 150, "pct": (300 - i) / 1000}
                for i in range(300)]
        picked = queries.union_rows(rows, top=100)
        codes = {r["code"] for r in picked}
        # 순유입 상위 100은 200부터 299, 순유출 상위 100은 0부터 99,
        # pct 상위 100은 0부터 99라 합집합은 200개다.
        self.assertEqual(len(picked), 200)
        self.assertIn("000299", codes); self.assertIn("000000", codes)
        self.assertNotIn("000150", codes)
        # pct가 전부 None이면 거래대금 대비 정렬은 비고 합집합은 두 정렬만으로 이뤄진다.
        rows2 = [dict(r, pct=None) for r in rows]
        self.assertEqual(len(queries.union_rows(rows2, top=100)), 200)
        # pct 정렬만으로 들어오는 행 확인
        rows3 = [{"code": f"{i:06d}", "inflow": 0, "pct": float(i)} for i in range(10)]
        rows3[5]["inflow"] = 100; rows3[6]["inflow"] = -100
        picked3 = {r["code"] for r in queries.union_rows(rows3, top=2)}
        self.assertIn("000009", picked3)

    def test_final_shape_and_history_rules(self):
        with tempfile.TemporaryDirectory() as td:
            db, days = make_db(td)
            p = queries.periods(db); d = queries.days(db)
            b = queries.by_stock(db); r = queries.rebal_inputs(db)
            final = build_final(p, d, b, r, generated_at="2026-12-22T15:00:00+09:00")
            self.assertEqual(final["as_of"], str(days[-1]))
            self.assertEqual(final["holdings_asof"], str(days[-2]))
            for key in ("1", "5", "20"):
                block = final["periods"][key]
                self.assertIsInstance(block["coverage"], (int, float))
                self.assertEqual(block["n_etfs"], 1); self.assertEqual(block["n_total"], 2)
                row = block["rows"][0]
                self.assertEqual(set(row), {"c", "n", "in", "pct", "tp", "ne", "top"})
                self.assertIsNone(row["pct"]); self.assertIsNone(row["tp"])
                self.assertEqual(row["in"], round(row["in"], 1))
            day = final["day"]
            self.assertEqual(day["date"], str(days[-1]))
            self.assertEqual(day["holdings_asof"], final["holdings_asof"])
            self.assertIsInstance(day["coverage"], (int, float))
            self.assertEqual(day["days"], len(days) - 1)
            self.assertEqual(day["n_rows"], 2)
            self.assertEqual(day["cnt"], {"u": 2})
            row = day["rows"][0]
            self.assertIsNone(row["adv"]); self.assertIsNone(row["r"])
            self.assertEqual(row["st"], "u"); self.assertIsNone(row["rsi"])
            self.assertEqual(row["rh"], []); self.assertIsNone(row["rd"])
            self.assertIsNotNone(row["c5"]); self.assertIsNotNone(row["c20"])
            self.assertEqual(len(row["h"]), len(day["hd"]))

    def test_history_insufficient_marks_none(self):
        with tempfile.TemporaryDirectory() as td:
            db, days = make_db(td, ndays=3)
            p = queries.periods(db); d = queries.days(db)
            final = build_final(p, d, None, None)
            row = final["day"]["rows"][0]
            self.assertIsNone(row["c5"]); self.assertIsNone(row["c20"])
            self.assertIsNone(row["rsi"])

    def test_build_shadow_writes_final_only_in_shadow(self):
        with tempfile.TemporaryDirectory() as td:
            db, days = make_db(td)
            out = Path(td) / "shadow" / "etf"
            code, manifest = build_shadow(db, out)
            self.assertEqual(code, 0)
            self.assertTrue((out / "etf_flow.json").exists())
            final = json.loads((out / "etf_flow.json").read_text())
            self.assertEqual(final["as_of"], str(days[-1]))
            self.assertIn("etf_flow.json", manifest["files"])
            self.assertIsInstance(manifest["coverage"], dict)

    def test_publish_path_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            db, days = make_db(td)
            with self.assertRaises(ValueError):
                build_shadow(db, Path(td) / "public" / "data")
            p = queries.periods(db); d = queries.days(db)
            with self.assertRaises(ValueError):
                write_final(Path(td) / "public" / "data", p, d)
            with self.assertRaises(ValueError):
                write_final(Path("/tmp/x/public/etf"), p, d)

    def test_fallback_four_adapters_empty_when_basis_missing(self):
        day = date(2026, 12, 21)
        # timefolio 표는 있으나 기준일 입력칸이 없다
        html = ('<table id="constituentItems"><tbody>'
                '<tr><td>005930</td><td>삼성전자</td><td>10</td><td>1000</td><td>50.0</td></tr>'
                '</tbody></table>')
        rows, real = TimeFolio(FakeHttp(text_value=html)).holdings("1", day)
        self.assertEqual(rows, {})
        # kodex와 koact gijunYMD 없음
        payload = {"pdf": {"list": [{"itmNo": "005930", "secNm": "삼성전자",
                                     "ratio": "50", "applyQ": "10", "evalA": "1000"}]}}
        self.assertEqual(Kodex(FakeHttp(payload)).holdings("1", day)[0], {})
        self.assertEqual(KoAct(FakeHttp(payload)).holdings("1", day)[0], {})
        # sol workDt 없음
        payload2 = {"items": [{"STOCK_CODE": "005930", "SEC_NM": "삼성전자",
                               "QTY": "10", "PRICE": "1000", "WT_DISP": "50%"}]}
        self.assertEqual(Sol(FakeHttp(payload2)).holdings("1", day)[0], {})

    def test_fallback_four_adapters_keep_real_basis(self):
        day = date(2026, 12, 21); real_day = date(2026, 12, 18)
        html = ('<input id="pdfDate" value="2026-12-18">'
                '<table id="constituentItems"><tbody>'
                '<tr><td>005930</td><td>삼성전자</td><td>10</td><td>1000</td><td>50.0</td></tr>'
                '</tbody></table>')
        rows, real = TimeFolio(FakeHttp(text_value=html)).holdings("1", day)
        self.assertIn("005930", rows); self.assertEqual(real, real_day)
        payload = {"pdf": {"gijunYMD": "2026.12.18",
                           "list": [{"itmNo": "005930", "secNm": "삼성전자",
                                     "ratio": "50", "applyQ": "10", "evalA": "1000"}]}}
        self.assertEqual(Kodex(FakeHttp(payload)).holdings("1", day)[1], real_day)
        self.assertEqual(KoAct(FakeHttp(payload)).holdings("1", day)[1], real_day)
        payload2 = {"workDt": "20261218",
                    "items": [{"STOCK_CODE": "005930", "SEC_NM": "삼성전자",
                               "QTY": "10", "PRICE": "1000", "WT_DISP": "50%"}]}
        self.assertEqual(Sol(FakeHttp(payload2)).holdings("1", day)[1], real_day)


if __name__ == "__main__":
    unittest.main()
