"""shadow JSON 산출과 매니페스트. 게시 경로는 guard가 막는다.
중간 산출 4개와 최종 모양 etf_flow.json을 shadow 경로에만 쓴다.
manifest는 기존 키를 유지하고 집계에 쓴 티커 기준일 범위와 티커별
기준일과 종목 거래대금 입력 출처를 키 추가로 기록한다. 기존 소비자는
추가 키를 무시하면 되므로 모양 호환이 깨지지 않는다."""
from __future__ import annotations
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
from . import queries
from .config import OUT_DIR, guard_shadow_path
from .final_builder import build_final
from .freshness import FreshnessError, atomic_write_json
KST = timezone(timedelta(hours=9))


def build_shadow(db, out_dir=None, stock_turnover=None,
                 stock_turnover_source=None):
    out = guard_shadow_path(Path(out_dir or OUT_DIR)); out.mkdir(parents=True, exist_ok=True)
    run_id = db.start_run("build")
    try:
        p = queries.periods(db, stock_turnover=stock_turnover,
                            stock_turnover_source=stock_turnover_source); d = queries.days(db); b = queries.by_stock(db); r = queries.rebal_inputs(db)
        if not p.get("basis_date"):
            raise FreshnessError("etf_daily 이력 없음 shadow 빌드 중단 기존 산출물 보존")
        final = build_final(p, d, b, r)
        existing = out / "etf_flow.json"
        if existing.exists():
            try:
                old_basis = str(json.loads(existing.read_text()).get("as_of") or "")
            except Exception:
                old_basis = ""
            if old_basis and str(final.get("as_of") or "") < old_basis:
                raise FreshnessError(
                    f"기준일 후퇴 쓰기 거부 새 {final.get('as_of')} 기존 {old_basis} etf_flow.json")
        atomic_write_json(out / "etf_flow_periods.json", p)
        atomic_write_json(out / "etf_flow_days.json", d)
        atomic_write_json(out / "by_stock.json", b)
        atomic_write_json(out / "rebal_inputs.json", r)
        atomic_write_json(out / "etf_flow.json", final, basis_key="as_of")
        manifest = {"generated_at": datetime.now(KST).isoformat(), "basis_date": p["basis_date"],
          "holdings_asof": p.get("holdings_asof"),
          "pdf_basis_dates": p["pdf_basis_dates"],
          "pdf_basis_by_ticker": p.get("pdf_basis_by_ticker"),
          "used_pdf_basis_range": p.get("used_pdf_basis_range"),
          "stock_turnover_source": stock_turnover_source,
          "coverage": p.get("coverage"),
          "period_meta": p.get("period_meta"), "counts": db.counts(),
          "files": ["etf_flow.json", "etf_flow_periods.json", "etf_flow_days.json",
                    "by_stock.json", "rebal_inputs.json"]}
        atomic_write_json(out / "manifest.json", manifest)
        db.finish_run(run_id, "success", manifest); return 0, manifest
    except FreshnessError as e:
        detail = {"error": str(e)}; db.finish_run(run_id, "failed", detail); return 1, detail
