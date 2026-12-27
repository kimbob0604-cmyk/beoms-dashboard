"""종목 거래대금 분모 입력. pct와 tp의 분모 원천 연결 지점.

정의 (5라운드 확정, 6라운드 pct 단위 보정, 첫 kbj 정상 파일로
검증 전에는 기본 꺼짐):
- 분모는 종목별 기간 거래대금 합이다. 구간 거래일마다 그 종목의
  거래대금(원)을 더한다. 1일은 하루, 5일과 20일은 구간 거래일 합이다.
- pct는 순유입 몫(원) 나누기 분모에 100을 곱한 퍼센트 단위
  숫자다. 거래대금 대비 2.3퍼센트이면 pct 값은 2.3이다. 화면
  flow.js가 100을 곱하지 않고 퍼센트로 찍는 것으로 확인됐다.
  소수 4자리로 반올림하는데, 이는 종전 소수 비율 소수 6자리와
  같은 절대 정밀도다. 비율 0.000001은 0.0001퍼센트포인트다.
- tp는 활성화 보류다. tp 후보식은 ETF 거래대금 몫(원) 나누기
  분모이지만, 화면 사용처가 없어 출력 단위를 확인할 수 없고
  분자 정의도 확인되지 않았다. 단위와 분자가 첫 kbj 정상
  파일로 확인되기 전에는 tp를 숫자로 내보내지 않고 None으로
  둔다. 후보값은 중간 산출의 turnover와 stock_turnover로
  역산해 대조할 수 있다.
- 구간 거래일 중 하루라도 입력이 없으면 그 종목 분모는 None이고
  pct도 None이다. tp는 보류라 분모 유무와 무관하게 None이다.
  부분 합으로 나누면 비율이 부풀려진다.
  입력 행이 있는데 거래대금이 0인 날은 0으로 더한다. 합이 0이면
  나눌 수 없어 None이다. 임의 값을 만들지 않는다.

입력 계약 두 가지:
1. JSON 파일. 모양은 아래와 같고 unit은 KRW만 받는다.
   {"source": "설명", "unit": "KRW", "as_of": "2026-12-22",
    "rows": {"005930": {"2026-12-22": 123456789000}}}
   rows 값은 원 단위 숫자, 음수와 bool은 거부한다.
2. 범스보드 dashboard.db SQLite 읽기 전용.
   work/build_etf_flow.py turnover_series가 쓰는 price_daily(code,
   date, trd_val)와 ohlc_daily(code, date, close, volume)를 읽는다.
   날짜별로 price_daily를 먼저 쓰고 없으면 종가 곱하기 거래량으로
   어림한다. trd_val 단위는 VM 자료로 확정할 수 없어 호출자가
   eok(억원) 또는 won(원)을 명시해야 한다. turnover_series는
   trd_val을 억원으로 취급하므로 맥북 검증에서 그 가정을 확인한다.
   파일은 mode=ro로 열어 쓰지 않는다.

범스보드 etf_flow.db의 etf_stock_day.stock_turnover는 kbj가 준 값이라
이관 독립성을 위해 분모 원천으로 쓰지 않는다. 대조 참고용으로만 둔다.
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import date
from pathlib import Path

# {종목코드: {날짜 문자열: 거래대금 원}}
TurnoverMap = dict

# tp 활성화 보류 사유. period_meta tp_status에 그대로 기록한다.
# 첫 kbj 정상 파일에서 tp 단위와 분자가 확인되면 이 보류를 푼다.
TP_STATUS_HOLD = "tp_activation_hold_unit_and_numerator_unverified"


def _check_value(code, day, value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"거래대금이 숫자가 아님: {code} {day} {value!r}")
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"거래대금이 음수이거나 유한하지 않음: {code} {day} {value!r}")
    return float(value)


def _check_day(day):
    # date.fromisoformat이 형식을 검증한다. 반환은 원래 문자열이다.
    date.fromisoformat(str(day))
    return str(day)


def load_turnover_json(path):
    """JSON 입력 계약을 읽어 (TurnoverMap, source 설명)을 돌려준다."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("unit") != "KRW":
        raise ValueError("종목 거래대금 JSON unit은 KRW여야 함")
    rows = raw.get("rows")
    if not isinstance(rows, dict):
        raise ValueError("종목 거래대금 JSON rows가 사전이 아님")
    out = {}
    for code, by_day in rows.items():
        if not isinstance(by_day, dict):
            raise ValueError(f"종목 거래대금 rows 값이 사전이 아님: {code}")
        out[str(code)] = {_check_day(d): _check_value(code, d, v)
                          for d, v in by_day.items()}
    return out, str(raw.get("source") or f"json:{Path(path).name}")


def load_turnover_sqlite(path, trd_val_unit, since=None, until=None):
    """dashboard.db를 읽기 전용으로 열어 TurnoverMap을 만든다.

    trd_val_unit은 eok 또는 won 중 하나를 명시해야 한다. 기본값을 두지
    않는 이유는 단위를 틀리면 분모가 1e8배 어긋나기 때문이다.
    since와 until은 ISO 날짜 문자열이며 둘 다 포함 범위다.
    """
    if trd_val_unit not in ("eok", "won"):
        raise ValueError("trd_val_unit은 eok 또는 won을 명시해야 함")
    scale = 1e8 if trd_val_unit == "eok" else 1.0
    uri = Path(path).expanduser().resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        tables = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        missing = {"price_daily", "ohlc_daily"} - tables
        if missing:
            raise ValueError(f"dashboard.db에 필요한 표가 없음: {sorted(missing)}")
        where = []
        params = []
        if since:
            where.append("date >= ?")
            params.append(_check_day(since))
        if until:
            where.append("date <= ?")
            params.append(_check_day(until))
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        out = {}
        # ohlc 어림을 먼저 넣고 price_daily 실값이 덮는다.
        # turnover_series와 같은 우선순위다. 단 0인 실값도 덮는다.
        for code, day, close, volume in con.execute(
                f"SELECT code, date, close, volume FROM ohlc_daily{clause}",
                params):
            if close is None or volume is None:
                continue
            value = _check_value(code, day, float(close) * float(volume))
            out.setdefault(str(code), {})[_check_day(day)] = value
        for code, day, trd_val in con.execute(
                f"SELECT code, date, trd_val FROM price_daily{clause}",
                params):
            if trd_val is None:
                continue
            value = _check_value(code, day, float(trd_val) * scale)
            out.setdefault(str(code), {})[_check_day(day)] = value
        return out, f"dashboard.db price_daily trd_val unit={trd_val_unit}"
    finally:
        con.close()


def denominator(turnover_map, code, window_dates):
    """구간 거래일 거래대금 합(원). 하루라도 없거나 합이 0이면 None."""
    if not turnover_map or not window_dates:
        return None
    by_day = turnover_map.get(str(code))
    if not by_day:
        return None
    total = 0.0
    for day in window_dates:
        value = by_day.get(str(day))
        if value is None:
            return None
        total += float(value)
    return total if total > 0 else None


def pct_tp(inflow_won, turnover_won, denom_won):
    """(pct, tp)를 돌려준다. pct는 퍼센트 단위 숫자, tp는 보류라 None.

    pct는 순유입 몫 나누기 분모 곱하기 100이며 소수 4자리로
    반올림한다. 분모가 없거나 순유입 몫이 None이면 pct는 None이다.
    turnover_won은 tp 후보 분자이나 단위와 분자 정의가 확인되기
    전에는 tp를 숫자로 내보내지 않는다. 인자는 확인 뒤 활성화와
    호출부 호환을 위해 유지한다.
    """
    if denom_won is None or denom_won <= 0 or inflow_won is None:
        return None, None
    pct = round(inflow_won / denom_won * 100, 4)
    return pct, None
