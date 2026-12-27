import json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from collectors.etf_shadow import cli
from collectors.etf_shadow.db import ShadowDb

FUND = [{"fund_id": "kodex:1", "issuer": "kodex", "fund_key": "1", "ticker": "069500",
         "name": "KODEX 200", "theme": "시장대표", "is_active": True, "depth": "full",
         "track": True, "empty_streak": 2, "source": "seed"},
        {"fund_id": "tiger:2", "issuer": "tiger", "fund_key": "2", "ticker": None,
         "name": "TIGER 예시", "theme": None, "is_active": False, "depth": "top10",
         "track": False, "empty_streak": 3, "source": "seed"}]
META = [{"code": "069500", "name": "KODEX 200", "issuer": "kodex", "brand": "KODEX",
         "theme": "시장대표", "etf_type": "kr_index", "leverage": 1.0,
         "base_index": "코스피200", "listed_on": "2002-10-14", "delisted_on": None,
         "source": "seed"}]
HOLDING = [{"fund_id": "kodex:1", "basis_date": "2026-10-20", "code": "005930",
            "name": "삼성전자", "qty": 10, "wt": 25.0, "val": 1000,
            "quality": "ok", "source": "ETF_ISSUERS:kodex"},
           {"fund_id": "kodex:1", "basis_date": "2026-12-21", "code": "005930",
            "name": "삼성전자", "qty": 12, "wt": 26.0, "val": 1300,
            "quality": "ok", "source": "ETF_ISSUERS:kodex"}]
DAILY = [{"code": "069500", "date": "2026-10-20", "name": "KODEX 200", "close": 40000,
          "nav": 40000, "list_shrs": 1000, "net_asset": 40000000, "turnover": 1,
          "volume": 1, "mktcap": 40000000, "base_index": "코스피200",
          "source": "KRX:etp/etf_bydd_trd", "venue": "KRX", "quality": "ok"},
         {"code": "069500", "date": "2026-12-21", "name": "KODEX 200", "close": 41000,
          "nav": 41000, "list_shrs": 1100, "net_asset": 45100000, "turnover": 1,
          "volume": 1, "mktcap": 45100000, "base_index": "코스피200",
          "source": "KRX:etp/etf_bydd_trd", "venue": "KRX", "quality": "ok"}]
# manual이 파일에서 먼저 와도 detected가 덮지 못해야 한다.
SPLIT = [{"code": "069500", "effective_date": "2026-11-02", "ratio": 10,
          "origin": "manual", "note": "수기", "source": "seed"},
         {"code": "069500", "effective_date": "2026-11-02", "ratio": 2,
          "origin": "detected", "note": "감지", "source": "seed"}]
CHANGE = [{"run_date": "2026-12-21", "fund_id": "kodex:1", "code": "005930",
           "kind": "ADD", "name": "삼성전자", "asof": "2026-12-21",
           "prev_asof": "2026-10-20", "gap_days": 62, "prev_qty": 10, "cur_qty": 12,
           "prev_wt": 25.0, "cur_wt": 26.0, "qty_pct": 20.0, "qty_pct_adj": 20.0}]

def write_seed_dir(root):
    d = Path(root) / "seed-20261222-160000"
    d.mkdir()
    for name, rows in (("fund", FUND), ("meta", META), ("holding", HOLDING),
                       ("etf_daily", DAILY), ("split_event", SPLIT), ("change_log", CHANGE)):
        (d / f"{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    (d / "fund_meta.json").write_text(
        json.dumps({"fund": FUND, "meta": META}, ensure_ascii=False), encoding="utf-8")
    (d / "manifest.json").write_text(json.dumps({"status": "ok"}), encoding="utf-8")
    return d

class T(unittest.TestCase):
    def test_seed_dir_loads_history_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            seed_dir = write_seed_dir(td)
            db = ShadowDb(Path(td) / "shadow" / "etf_shadow.db"); db.init()
            code, detail = cli.seed(db, str(seed_dir))
            self.assertEqual(code, 0)
            self.assertEqual(detail["fund_rows"], 2)
            self.assertEqual(detail["meta_rows"], 1)
            self.assertEqual(detail["holding_rows"], 2)
            self.assertEqual(detail["etf_daily_rows"], 2)
            self.assertEqual(detail["split_event_rows"], 2)
            self.assertEqual(detail["split_skipped_manual_priority"], 1)
            self.assertEqual(detail["change_log_rows"], 1)
            self.assertEqual(detail["tracked"], 1)
            self.assertEqual(detail["no_ticker"], 1)
            self.assertEqual(detail["ranges"]["holding_basis_date"], ["2026-10-20", "2026-12-21"])
            self.assertEqual(detail["ranges"]["etf_daily_date"], ["2026-10-20", "2026-12-21"])
            counts1 = db.counts()
            self.assertEqual(counts1["holding"], 2)
            self.assertEqual(counts1["split_event"], 1)
            ev = db.split_events()["069500"][0]
            self.assertEqual((ev.ratio, ev.origin), (10, "manual"))
            last = db.con.execute(
                "SELECT last_basis_date FROM fund WHERE fund_id='kodex:1'").fetchone()[0]
            self.assertEqual(last, "2026-12-21")
            code2, _ = cli.seed(db, str(seed_dir))
            self.assertEqual(code2, 0)
            self.assertEqual(db.counts(), counts1)
            db.close()

    def test_legacy_single_file_fund_meta_only(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "seed.json"
            f.write_text(json.dumps({"fund": FUND, "meta": META}, ensure_ascii=False),
                         encoding="utf-8")
            db = ShadowDb(Path(td) / "etf_shadow.db"); db.init()
            code, detail = cli.seed(db, str(f))
            self.assertEqual(code, 0)
            self.assertEqual((detail["fund_rows"], detail["meta_rows"], detail["holding_rows"]),
                             (2, 1, 0))
            db.close()

    def test_bad_row_aborts_without_partial_load(self):
        with tempfile.TemporaryDirectory() as td:
            seed_dir = write_seed_dir(td)
            bad = dict(HOLDING[0]); bad["quality"] = "unknown_quality"
            (seed_dir / "holding.jsonl").write_text(
                json.dumps(bad, ensure_ascii=False) + "\n", encoding="utf-8")
            db = ShadowDb(Path(td) / "etf_shadow.db"); db.init()
            code, detail = cli.seed(db, str(seed_dir))
            self.assertEqual(code, 2)
            self.assertIn("holding", detail["error"])
            self.assertEqual(db.counts()["fund"], 0)
            self.assertEqual(db.counts()["holding"], 0)
            db.close()

    def test_publish_path_still_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                ShadowDb(Path(td) / "public" / "data" / "etf_shadow.db")
            with self.assertRaises(ValueError):
                ShadowDb(Path(td) / "db" / "etf_flow.db")

if __name__ == "__main__":
    unittest.main()
