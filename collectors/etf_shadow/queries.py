"""빌더 입력 교체 지점. kbj 보조 스크립트 3개의 shadow 대체 조회.
periods와 days와 by_stock과 rebal_inputs를 shadow DB와 엔진 이식본으로 만든다.

4라운드 정의 (2026-12-22):
- coverage는 구간별 퍼센트 숫자다. 루트 coverage는 구간 키를 가진 사전이고
  period_meta에도 구간별로 들어간다. 배열로 내보내지 않고 뒤 구간이 앞 구간을 덮지 않는다.
- 행 집합은 정렬 3종 상위 top 합집합이다. 순유입 내림차순, 순유출 오름차순,
  거래대금 대비 pct 내림차순 순서로 넣고 코드 중복은 먼저 넣은 행을 유지한다.
  최종 파일 빌더 work/build_etf_flow.py build 함수의 행 집합 정의와 같다.
- pct 분모는 종목별 구간 거래대금 합이고 pct는 퍼센트 단위
  숫자다. stock_turnover 입력이 연결된 경우에만 계산하고, 없으면
  None으로 명시하며 period_meta pct_status에 사유를 남긴다.
  tp는 단위와 분자 확인 전 활성화 보류라 항상 None이고
  period_meta tp_status에 사유를 남긴다. 임의 값을 만들지 않는다.
  입력 계약과 결측 규칙은 stock_turnover.py 설명을 따른다.
  pct가 전부 None이면 거래대금 대비 정렬은 빈 집합이라 합집합은 순유입과 순유출만으로 이뤄진다.
- pdf_basis_dates는 보유 이력이 있는 전체 티커 기준일 집합이고,
  pdf_basis_by_ticker와 used_pdf_basis_range는 집계에 쓴 티커만으로
  좁힌 티커별 기준일과 그 최소값과 최대값이다. manifest가 이 둘을
  기록해 holdings_asof 정의 판정에 쓴다.
- holdings_asof 단일 날짜 정의: 집계에 쓴 ETF 티커마다 최신 PDF 스냅 기준일을 구하고
  그 최대값을 holdings_asof로 쓴다. pdf_basis_dates는 그 기준일 집합 목록으로 별도 유지한다.
  kbj 내보내기 원본 정의는 VM 자료에 없어 첫 정상 파일 대조 때 확정해야 한다.
"""
from __future__ import annotations
from collections import defaultdict
from datetime import timedelta
from .engine.flows import window_flows
from .engine.stock_flows import EtfSide, aggregate, coverage
from .stock_turnover import TP_STATUS_HOLD, denominator, pct_tp

PCT_STATUS = "stock_turnover_missing"
HOLDINGS_ASOF_DEFINITION = "max_latest_pdf_basis_date_of_used_etf_tickers"
STALE_DAYS = 7


def _latest_holdings(db):
    """티커별 최신 PDF 스냅 {ticker:{stock:(name,wt)}}, 기준일 집합, 티커별 기준일"""
    funds = db.funds(); dates = db.holding_dates(); out = {}; basis = set(); by_ticker = {}
    for fid, f in funds.items():
        if not f.ticker or fid not in dates:
            continue
        d = max(dates[fid]); basis.add(d); by_ticker[f.ticker] = d
        out[f.ticker] = {c: (h.name, h.wt) for c, h in db.holdings(fid, d).items()}
    return out, basis, by_ticker


def holdings_asof_of(basis_by_ticker, used_tickers=None):
    """holdings_asof 정의 본체. 쓴 티커들의 최신 PDF 기준일 최대값, 없으면 None."""
    vals = [d for t, d in basis_by_ticker.items() if used_tickers is None or t in used_tickers]
    return str(max(vals)) if vals else None


def pdf_basis_by_ticker_of(basis_by_ticker, used_tickers):
    """집계에 쓴 티커만 남긴 {티커: 기준일 문자열} 사전."""
    return {t: str(basis_by_ticker[t]) for t in sorted(used_tickers or ())
            if t in basis_by_ticker}


def used_basis_range(basis_by_ticker, used_tickers):
    """집계에 쓴 티커 기준일의 최소값과 최대값과 티커 수. 없으면 None 쌍."""
    vals = [basis_by_ticker[t] for t in (used_tickers or ())
            if t in basis_by_ticker]
    return {"min": str(min(vals)) if vals else None,
            "max": str(max(vals)) if vals else None,
            "n_tickers": len(vals)}


def _window(db, n):
    """구간 n거래일 ETF별 순유입 합과 거래대금 합. 반환 (etfs, tdays, meta, start, end)"""
    by = db.etf_days(); tdays = sorted({d.date for rows in by.values() for d in rows})
    meta = db.meta(); events = db.split_events(); out = {}
    window = tdays[-n:] if tdays else []
    window_set = set(window)
    for code, rows in by.items():
        rows = sorted(rows, key=lambda d: d.date)
        fl = window_flows(rows, n, trading_days=tdays, splits=events.get(code, ()))
        counted = [f for f in fl if f.net_inflow is not None]
        if not counted:
            continue
        turnover_vals = [r.turnover for r in rows if r.date in window_set and r.turnover is not None]
        out[code] = EtfSide(
            code,
            (meta.get(code).name if meta.get(code) else None),
            sum(f.net_inflow for f in counted),
            float(sum(turnover_vals)) if turnover_vals else None,
        )
    start = str(window[0]) if window else None
    end = str(window[-1]) if window else None
    return out, tdays, meta, start, end


def union_rows(rows, top=100):
    """정렬 3종 상위 top 합집합. rows는 inflow와 pct 키를 가진 사전 목록이다.

    넣는 순서는 순유입, 순유출, 거래대금 대비이며 코드가 겹치면 먼저 넣은 행을 유지한다.
    pct가 None인 행은 거래대금 대비 정렬에서 제외한다.
    """
    picked = {}
    sorts = [
        sorted((r for r in rows if r.get("inflow") is not None),
               key=lambda r: (-r["inflow"], r["code"]))[:top],
        sorted((r for r in rows if r.get("inflow") is not None),
               key=lambda r: (r["inflow"], r["code"]))[:top],
        sorted((r for r in rows if r.get("pct") is not None),
               key=lambda r: (-r["pct"], r["code"]))[:top],
    ]
    for group in sorts:
        for r in group:
            picked.setdefault(r["code"], r)
    return list(picked.values())


def _agg_row(a, denom_won=None):
    pct, tp = pct_tp(a.inflow, a.turnover, denom_won)
    return {"code": a.code, "name": a.name,
            "inflow": round(a.inflow) if a.inflow is not None else None,
            "turnover": round(a.turnover) if a.turnover is not None else None,
            "stock_turnover": round(denom_won) if denom_won is not None else None,
            "pct": pct, "tp": tp,
            "n_etfs": a.n_etfs, "weight_sum": round(a.weight_sum, 4),
            "parts": [{"etf": c, "name": nm, "inflow": round(v)} for c, nm, v in a.top()]}


def periods(db, ns=(1, 5, 20), top=100, stock_turnover=None,
            stock_turnover_source=None):
    holdings, basis, by_ticker = _latest_holdings(db)
    result = {"periods": {}, "period_meta": {}, "coverage": {}}
    used_first = None
    for n in ns:
        etfs, tdays, meta, start, end = _window(db, n)
        used = set(holdings) & set(etfs)
        if used_first is None:
            used_first = used
        agg = aggregate(etfs, holdings)
        window_dates = [str(d) for d in tdays[-n:]] if tdays else []
        all_rows = []
        pct_missing = 0
        for a in agg.values():
            if a.inflow is None:
                continue
            denom = denominator(stock_turnover, a.code, window_dates)
            if denom is None:
                pct_missing += 1
            all_rows.append(_agg_row(a, denom))
        if stock_turnover is None:
            pct_status = PCT_STATUS
        elif pct_missing:
            pct_status = "stock_turnover_partial"
        else:
            pct_status = "stock_turnover_connected"
        result["periods"][str(n)] = union_rows(all_rows, top=top)
        known, cov_pct = coverage(etfs, holdings.keys())
        cov_value = round(cov_pct, 4) if cov_pct is not None else None
        result["coverage"][str(n)] = cov_value
        result["period_meta"][str(n)] = {
            "start": start, "end": end, "coverage": cov_value,
            "n_etfs": known, "n_total": len(etfs),
            "pct_status": pct_status, "pct_missing_rows": pct_missing,
            "tp_status": TP_STATUS_HOLD,
            "stock_turnover_source": stock_turnover_source,
            "used_tickers": len(used),
            "pdf_basis_range": used_basis_range(by_ticker, used),
            "row_set": "union_in_out_pct_top100",
        }
        if "basis_date" not in result:
            result["basis_date"] = str(tdays[-1]) if tdays else None
    result["holdings_asof"] = holdings_asof_of(by_ticker, used_first or set())
    result["holdings_asof_definition"] = HOLDINGS_ASOF_DEFINITION
    result["pdf_basis_dates"] = sorted(str(d) for d in basis)
    result["pdf_basis_by_ticker"] = pdf_basis_by_ticker_of(
        by_ticker, used_first or set())
    result["used_pdf_basis_range"] = used_basis_range(
        by_ticker, used_first or set())
    result["stock_turnover_source"] = stock_turnover_source
    return result


def days(db):
    """날짜별 전 종목 1일 순유입 몫. 누적 시작점은 보유 이력이 정한다.

    days 사전은 기존 모양인 날짜별 코드 대 inflow 원 단위를 유지하고,
    day_meta에 날짜별 coverage 숫자와 n_etfs와 n_total과 holdings_asof와 stale과
    상세 행을 함께 넣는다. 최종 파일 day 블록은 이 상세로 만든다.
    """
    holdings, basis, by_ticker = _latest_holdings(db); by = db.etf_days()
    tdays = sorted({d.date for rows in by.values() for d in rows}); meta = db.meta(); events = db.split_events()
    per_day = defaultdict(dict)
    for code, rows in by.items():
        rows = sorted(rows, key=lambda d: d.date)
        for f in window_flows(rows, max(len(tdays), 1), trading_days=tdays, splits=events.get(code, ())):
            if f.net_inflow is not None:
                per_day[f.date][code] = f
    out = {}; day_meta = {}; last_used = set()
    for d in sorted(per_day):
        etfs = {}
        for c, f in per_day[d].items():
            turnover = next((r.turnover for r in by.get(c, []) if r.date == d), None)
            etfs[c] = EtfSide(c, (meta.get(c).name if meta.get(c) else None), f.net_inflow,
                              float(turnover) if turnover is not None else None)
        agg = aggregate(etfs, holdings)
        detail = [_agg_row(a) for a in agg.values() if a.inflow is not None]
        out[str(d)] = {r["code"]: r["inflow"] for r in detail}
        known, cov_pct = coverage(etfs, holdings.keys())
        used_day = set(holdings) & set(etfs); last_used = used_day
        stale = {t: str(bd) for t, bd in sorted(by_ticker.items())
                 if t in used_day and bd < d - timedelta(days=STALE_DAYS)}
        day_meta[str(d)] = {
            "date": str(d),
            "coverage": round(cov_pct, 4) if cov_pct is not None else None,
            "n_etfs": known, "n_total": len(etfs),
            "holdings_asof": holdings_asof_of(by_ticker, used_day),
            "n_stale": len(stale), "stale": stale,
            "used_tickers": len(used_day),
            "pdf_basis_range": used_basis_range(by_ticker, used_day),
            "n_rows": len(detail), "rows": detail,
        }
    last_meta = day_meta[sorted(day_meta)[-1]] if day_meta else {}
    return {"basis_date": str(tdays[-1]) if tdays else None, "days": out,
            "day_meta": day_meta, "history_dates": sorted(out),
            "holdings_asof": last_meta.get("holdings_asof"),
            "holdings_asof_definition": HOLDINGS_ASOF_DEFINITION,
            "pdf_basis_dates": sorted(str(x) for x in basis),
            "pdf_basis_by_ticker": pdf_basis_by_ticker_of(by_ticker, last_used),
            "used_pdf_basis_range": last_meta.get("pdf_basis_range")}


def by_stock(db, days_n=20):
    by = db.etf_days(); tdays = sorted({d.date for rows in by.values() for d in rows})[-days_n:]
    meta = db.meta(); events = db.split_events(); holdings, basis, by_ticker = _latest_holdings(db)
    etfs = {}
    for code, rows in by.items():
        rows = sorted(rows, key=lambda d: d.date); m = meta.get(code)
        fl = {str(f.date): f.net_inflow for f in window_flows(rows, max(len({d.date for r in by.values() for d in r}), 1), trading_days=sorted({d.date for r in by.values() for d in r}), splits=events.get(code, ()))}
        etfs[code] = {"name": m.name if m else None, "leverage": m.leverage if m else None,
          "base_index": m.base_index if m else None,
          "daily": [{"date": str(r.date), "close": r.close, "nav": r.nav, "listed_shares": r.list_shrs,
                    "net_assets": r.net_asset, "net_inflow": fl.get(str(r.date))}
                   for r in rows if r.date in set(tdays)],
          "holdings": {c: {"name": nm, "weight_pct": wt} for c, (nm, wt) in holdings.get(code, {}).items()}}
    return {"basis_date": str(tdays[-1]) if tdays else None, "etfs": etfs,
            "holdings_asof": holdings_asof_of(by_ticker, set(holdings)),
            "pdf_basis_dates": sorted(str(d) for d in basis)}


def rebal_inputs(db):
    holdings, basis, by_ticker = _latest_holdings(db); meta = db.meta(); by = db.etf_days()
    latest = {}
    for code, rows in by.items():
        r = max(rows, key=lambda d: d.date); latest[code] = r
    return {"basis_date": str(max((r.date for r in latest.values()), default="")) or None,
      "holdings_asof": holdings_asof_of(by_ticker, set(holdings)),
      "pdf_basis_dates": sorted(str(d) for d in basis),
      "holdings": {t: {c: {"name": nm, "weight_pct": wt} for c, (nm, wt) in h.items()} for t, h in holdings.items()},
      "etf_daily": {c: {"date": str(r.date), "net_assets": r.net_asset, "nav": r.nav, "listed_shares": r.list_shrs}
                   for c, r in latest.items()},
      "meta": {c: {"name": m.name, "base_index": m.base_index, "leverage": m.leverage,
                 "etf_type": m.etf_type.value if m.etf_type else None, "theme": m.theme} for c, m in meta.items()}}
