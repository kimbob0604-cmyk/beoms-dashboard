"""shadow 중간 산출 4개를 입력으로 최종 모양 etf_flow.json을 만드는 빌더.

최종 모양은 work/build_etf_flow.py build 함수와 day_block 함수가 만드는 파일과 같다.
루트 as_of와 generated_at과 holdings_asof와 notes와 periods와 day를 가진다.
periods 구간마다 start와 end와 coverage 퍼센트 숫자와 n_etfs와 n_total과 rows를 가진다.
rows 행은 c와 n과 in 억원 소수 1자리와 pct와 tp와 ne와 top을 가진다.
day 블록은 date와 coverage와 n_etfs와 n_total과 holdings_asof와 n_stale와 th와 adv_n과
days와 first와 n_rows와 cnt와 hd와 rows를 가진다.

명시 규칙:
- pct는 퍼센트 단위 숫자이며 종목 거래대금 분모 입력이 연결된
  행만 숫자이고 없으면 None이다. tp는 단위와 분자 확인 전
  활성화 보류라 항상 None이다. 임의 값을 만들지 않는다.
  notes가 연결 상태와 보류 사유를 말한다.
- adv와 r과 rsi와 rp와 rd는 시장 거래대금과 종가 입력이 없으면 None이고 rh는 빈 목록,
  st는 모름을 뜻하는 u다. builder judge 규칙에서 ADV가 없으면 u인 것과 같다.
- c5는 hd 길이가 5 미만이면 None, c20은 20 미만이면 None이다. 이력 부족 표시다.
  hd가 충분하면 h 마지막 5개와 20개의 몫 합을 억원 소수 1자리로 낸다.
- day 행 집합은 builder와 같이 순유입 몫 절대값 상위 120개와 비율 절대값 0.02 이상 합집합이다.
  비율이 None이라 두 번째 조건은 걸리지 않는다.
- holdings_asof 정의는 queries HOLDINGS_ASOF_DEFINITION과 같고 notes에 남긴다.
- 쓰기는 guard_shadow_path를 통과한 shadow 경로에만 한다. 게시 경로는 차단한다.
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from pathlib import Path
from .config import guard_shadow_path
from .freshness import FreshnessError, atomic_write_json

KST = timezone(timedelta(hours=9))
TH = [0.05, 0.10]
ADV_N = 20
KEEP_R = 0.02
KEEP_TOP = 120
HIST = 30


def eok(v):
    return None if v is None else round(v / 1e8, 1)


def _period_row(r):
    return {"c": r["code"], "n": r.get("name"), "in": eok(r.get("inflow")),
            "pct": r.get("pct"), "tp": r.get("tp"), "ne": r.get("n_etfs"),
            "top": [[p.get("name") or p.get("etf"), eok(p.get("inflow"))]
                    for p in (r.get("parts") or [])]}


def build_final(periods_doc, days_doc, by_stock_doc=None, rebal_doc=None, generated_at=None):
    """중간 산출 사전 4개를 받아 최종 모양 사전을 돌려준다. 파일은 쓰지 않는다."""
    periods_doc = periods_doc or {}; days_doc = days_doc or {}
    basis = periods_doc.get("basis_date") or days_doc.get("basis_date")
    holdings_asof = (periods_doc.get("holdings_asof") or days_doc.get("holdings_asof")
                     or (rebal_doc or {}).get("holdings_asof"))
    periods = {}
    for key in ("1", "5", "20"):
        rows_in = (periods_doc.get("periods") or {}).get(key)
        if rows_in is None:
            continue
        meta = (periods_doc.get("period_meta") or {}).get(key) or {}
        coverage = meta.get("coverage")
        if coverage is None:
            cov_map = periods_doc.get("coverage")
            coverage = cov_map.get(key) if isinstance(cov_map, dict) else None
        periods[key] = {"start": meta.get("start"), "end": meta.get("end") or basis,
                        "coverage": coverage, "n_etfs": meta.get("n_etfs"),
                        "n_total": meta.get("n_total"),
                        "rows": [_period_row(r) for r in rows_in]}
    day = _day_block(days_doc, holdings_asof)
    pct_rows = [r for block in periods.values() for r in block["rows"]]
    tp_hold = "tp는 단위와 분자 확인 전 활성화 보류라 None이다."
    if pct_rows and all(r.get("pct") is not None for r in pct_rows):
        pct_note = ("pct는 종목별 구간 거래대금 합을 분모로 한 "
                    "퍼센트 단위 숫자다. " + tp_hold)
    elif any(r.get("pct") is not None for r in pct_rows):
        pct_note = ("pct는 종목 거래대금 입력이 있는 행만 퍼센트 "
                    "단위로 계산했고 나머지는 None이다. " + tp_hold)
    else:
        pct_note = ("pct는 종목 거래대금 분모 입력이 없어 None이다. "
                    + tp_hold)
    notes = [
        "shadow 빌더 산출. 게시 파일이 아니다.",
        "holdings_asof 정의: 집계에 쓴 ETF 티커별 최신 PDF 기준일의 최대값.",
        pct_note,
        "adv와 r과 rsi는 시장 입력이 없어 None이고 st는 u다.",
        "c5와 c20은 hd 이력이 모자라면 None이다.",
    ]
    return {"as_of": basis,
            "generated_at": generated_at or datetime.now(KST).isoformat(timespec="seconds"),
            "holdings_asof": holdings_asof, "notes": notes,
            "periods": periods, "day": day}


def _day_block(days_doc, holdings_asof):
    days_map = days_doc.get("days") or {}
    if not days_map:
        return None
    dates = sorted(days_map)
    last = dates[-1]
    meta = (days_doc.get("day_meta") or {}).get(last) or {}
    detail = meta.get("rows")
    if detail is None:
        detail = [{"code": c, "name": None, "inflow": v, "n_etfs": None, "parts": []}
                  for c, v in sorted(days_map[last].items())]
    stale = meta.get("stale") or {}
    hd = dates[-HIST:]
    rows = []
    for r in detail:
        rows.append({"c": r["code"], "n": r.get("name"), "in": eok(r.get("inflow")),
                     "adv": None, "r": None, "st": "u", "ne": r.get("n_etfs"),
                     "top": [[p.get("name") or p.get("etf"), eok(p.get("inflow")),
                              stale.get(p.get("etf"))] for p in (r.get("parts") or [])]})
    big = {x["c"] for x in sorted(rows, key=lambda x: -abs(x["in"] or 0))[:KEEP_TOP]}
    rows = [x for x in rows
            if (x["r"] is not None and abs(x["r"]) >= KEEP_R) or x["c"] in big]
    for x in rows:
        h = []
        for d in hd:
            v = (days_map.get(d) or {}).get(x["c"], 0)
            h.append([eok(v), None])
        x["h"] = h
        x["c5"] = round(sum(v for v, _ in h[-5:]), 1) if len(h) >= 5 else None
        x["c20"] = round(sum(v for v, _ in h[-20:]), 1) if len(h) >= 20 else None
        x["rsi"] = None; x["rp"] = None; x["rh"] = []; x["rd"] = None
    cnt = {}
    for x in rows:
        cnt[x["st"]] = cnt.get(x["st"], 0) + 1
    return {"date": last, "coverage": meta.get("coverage"),
            "n_etfs": meta.get("n_etfs"), "n_total": meta.get("n_total"),
            "holdings_asof": meta.get("holdings_asof") or holdings_asof,
            "n_stale": meta.get("n_stale", len(stale)), "th": list(TH),
            "adv_n": ADV_N, "days": len(dates), "first": dates[0],
            "n_rows": meta.get("n_rows", len(detail)), "cnt": cnt,
            "hd": hd, "rows": rows}


def write_final(out_dir, periods_doc, days_doc, by_stock_doc=None, rebal_doc=None,
                generated_at=None):
    """shadow 경로에만 etf_flow.json을 쓴다. 게시 경로는 guard가 막는다."""
    out = guard_shadow_path(Path(out_dir))
    final = build_final(periods_doc, days_doc, by_stock_doc, rebal_doc, generated_at)
    if not final.get("as_of"):
        raise FreshnessError("basis_date 없음 shadow 최종 파일 쓰기 중단 기존 산출물 보존")
    out.mkdir(parents=True, exist_ok=True)
    atomic_write_json(out / "etf_flow.json", final, basis_key="as_of")
    return final
