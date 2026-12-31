"""
종목 패널 차트 JSON: public/data/chart/{code}.json (보통주 전부, 최근 CHART_DAYS 거래일 일봉)
+ 헤더 검색용 종목 목록 public/data/names.json

{"code": 코드, "d": [20261104, …], "o": [...], "h": [...], "l": [...], "c": [...], "v": [...]}
- 열 단위 배열이라 파일이 작다 (종목당 10KB 안팎).
- KRX 공개 전 네이버로 채운 날은 o·h·l·v 가 null (화면에서 종가만 점으로 그린다).
- 거래정지일은 원본의 시가, 고가, 저가가 0 이라 종가로 채운다 (52주 최저가 0 이 되지 않게).
- 분할, 병합, 무상증자 전의 값은 KRX 등락률의 기준가에 맞춰 지금 주식 기준으로 고친다 (거래량은 반대로).

  python3 build_charts.py
"""

from collections import defaultdict

import db
from build_naver import DATA, write_json
from universe import is_common

CHART_DAYS = 260
OUT = DATA / 'chart'


STEP_MIN = 0.005   # 기준가와 전날 종가가 이만큼 넘게 다를 때만 조정 (등락률 반올림 오차는 넘긴다)


def clean(rows):
    """한 종목의 날짜순 일봉(dict: open, high, low, close, volume, chg) → 거래정지와 분할을 고친 일봉"""
    out = [dict(r) for r in rows]
    for r in out:
        if not r['open'] and not r['high'] and not r['low'] and r['open'] is not None:
            r['open'] = r['high'] = r['low'] = r['close']
    k = 1.0   # 뒤에서부터 곱해 가는 조정 배수 (마지막 날 = 1)
    for i in range(len(out) - 1, -1, -1):
        r = out[i]
        step = 1.0
        if i and r['chg'] is not None and r['chg'] > -100:
            step = r['close'] / (1 + r['chg'] / 100) / out[i - 1]['close']
        if k != 1.0:
            for f in ('open', 'high', 'low', 'close'):
                if r[f] is not None:
                    r[f] = round(r[f] * k)
            if r['volume'] is not None:
                r['volume'] = round(r['volume'] / k)
        if abs(step - 1) > STEP_MIN:
            # 앞날 종가(아직 고치기 전 값)를 기준가에 맞춘다
            k *= step
    return out


def build(conn) -> int:
    dates = [r[0] for r in conn.execute(
        'SELECT DISTINCT date FROM ohlc_daily ORDER BY date DESC LIMIT ?', (CHART_DAYS,))]
    if not dates:
        return 0
    latest = conn.execute('SELECT MAX(date) FROM price_daily').fetchone()[0]
    codes = {r[0] for r in conn.execute('SELECT code FROM price_daily WHERE date = ?', (latest,)) if is_common(r[0])}
    rows = defaultdict(list)
    for r in conn.execute('SELECT * FROM ohlc_daily WHERE date >= ? ORDER BY code, date', (dates[-1],)):
        if r['code'] not in codes or not r['close']:
            continue
        rows[r['code']].append(r)
    cols = defaultdict(lambda: {k: [] for k in 'dohlcv'})
    for code, rs in rows.items():
        x = cols[code]
        for r in clean(rs):
            x['d'].append(int(r['date'].replace('-', '')))
            for k, f in (('o', 'open'), ('h', 'high'), ('l', 'low'), ('c', 'close'), ('v', 'volume')):
                v = r[f]
                x[k].append(None if v is None else (int(v) if v == int(v) else v))
    # 헤더 검색용 종목 목록 [[코드, 이름, 시장]] (시총 큰 순 → 같은 검색어면 큰 종목이 먼저)
    names = [[r['code'], r['name'], r['market']] for r in conn.execute(
        'SELECT code, name, market FROM price_daily WHERE date = ? ORDER BY mcap DESC', (latest,)) if is_common(r['code'])]
    write_json(DATA / 'names.json', names)
    OUT.mkdir(parents=True, exist_ok=True)
    for code, x in cols.items():
        write_json(OUT / f'{code}.json', {'code': code, **x})
    for p in OUT.glob('*.json'):   # 상장폐지 등으로 빠진 종목
        if p.stem not in cols:
            p.unlink()
    return len(cols)


def main():
    n = build(db.connect())
    print(f'chart: {n}종목')


if __name__ == '__main__':
    main()
