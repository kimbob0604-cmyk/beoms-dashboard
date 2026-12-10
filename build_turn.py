"""
정점·빈 수급 데이터: 정점 주의(공시 × 52주 고점·셀온 후보)와 소외주 → public/data/turn.json (계획 docs/memo-roadmap.md S5, 규칙 turn.py)

- 가격: db/history.db hp 마지막 LOAD_DAYS 거래일(수정 종가는 등락률 chg 로 이음, 시총·거래대금은 열 그대로) +
  hp 보다 새 날은 db/dashboard.db ohlc_daily·price_daily. 거래대금 열(tv, 억원)이 비면 종가 × 거래량으로 계산한다.
- 공시: db/dashboard.db dart_event (공시 탭이 받는 것과 같은 표). 종류 rights·cb·eb·bw·holder 만 쓴다.
- 업종 w·이름: public/data/flow 최신 파일, public/data/names.json. 내년 영업이익 추정: public/data/growth 최신 (k.y0.op: n 추정 억원, m1 1개월 변화).
- 맨 위 목록 peak·empty 는 공부 리스트가 읽는 {c, d, k, t}·{c, d, t} 이다. 화면용 자세한 줄은 watch·sellon·empty_rows.

  python3 build_turn.py
"""

import json
import sqlite3
import sys
from pathlib import Path

import turn as T

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'public' / 'data'
OUT = DATA / 'turn.json'
HISTORY_DB = ROOT / 'db' / 'history.db'
DASH_DB = ROOT / 'db' / 'dashboard.db'
LOAD_DAYS = 300            # 1년(252) + 여유
DISC_LOAD_DAYS = 60        # 공시 읽는 달력일 (창은 turn.DISC_DAYS)
DISC_KINDS = ('rights', 'cb', 'eb', 'bw', 'holder')


def load_prices(hist_path: Path = HISTORY_DB, dash_path: Path = DASH_DB) -> dict:
    """{코드: turn.analyze 입력}. 마지막 LOAD_DAYS 거래일"""
    h = sqlite3.connect(f'file:{hist_path}?mode=ro', uri=True)
    days = [r[0] for r in h.execute('SELECT DISTINCT date FROM hp ORDER BY date DESC LIMIT ?', (LOAD_DAYS,))][::-1]
    rows = list(h.execute('SELECT code, date, open, high, low, close, volume, chg, mcap, tv FROM hp WHERE date >= ? AND close IS NOT NULL '
                          'ORDER BY code, date', (days[0],)))
    h.close()
    last = days[-1]
    d = sqlite3.connect(f'file:{dash_path}?mode=ro', uri=True)
    extra = list(d.execute('SELECT o.code, o.date, o.open, o.high, o.low, o.close, o.volume, o.chg, p.mcap, p.trd_val '
                           'FROM ohlc_daily o JOIN price_daily p ON p.date = o.date AND p.code = o.code '
                           'WHERE o.date > ? AND o.close IS NOT NULL ORDER BY o.code, o.date', (last,)))
    d.close()
    out = {}
    for code, dt, o, hi, lo, c, v, chg, mc, tv in rows + extra:
        s = out.setdefault(code, {k: [] for k in ('d', 'o', 'h', 'l', 'c', 'v', 'chg', 'mc', 'tv')})
        for k, x in zip(('d', 'o', 'h', 'l', 'c', 'v', 'chg', 'mc', 'tv'), (dt, o, hi, lo, c, v, chg, mc, tv)):
            s[k].append(x)
    return out


def load_discs(asof: str, dash_path: Path = DASH_DB) -> list:
    from datetime import date, timedelta
    y, m, dd = map(int, asof.split('-'))
    cut = (date(y, m, dd) - timedelta(days=DISC_LOAD_DAYS)).isoformat()
    d = sqlite3.connect(f'file:{dash_path}?mode=ro', uri=True)
    q = ','.join('?' * len(DISC_KINDS))
    rows = d.execute(f'SELECT code, date, kind, title FROM dart_event WHERE date >= ? AND kind IN ({q})', (cut, *DISC_KINDS)).fetchall()
    d.close()
    return [{'c': c, 'd': dt, 'k': k, 't': t or ''} for c, dt, k, t in rows]


def latest(folder: str) -> tuple:
    f = sorted(p for p in (DATA / folder).glob('20*.json'))[-1]
    return f.stem, json.loads(f.read_text(encoding='utf-8'))


def load_meta() -> tuple:
    """(meta {코드: n·mk·w}, rev {코드: m1·op}, 날짜들)"""
    meta = {c: {'n': n, 'mk': mk} for c, n, mk in json.loads((DATA / 'names.json').read_text(encoding='utf-8'))}
    fd, flow = latest('flow')
    for s in flow['stocks']:
        meta.setdefault(s['c'], {'n': s['n'], 'mk': s['mk']})['w'] = s.get('w')
    gd, g = latest('growth')
    rev = {}
    for s in g['stocks']:
        if s.get('w') and not (meta.get(s['c']) or {}).get('w'):      # 수급 파일에 없는 종목은 이익 성장 쪽 업종으로 채운다
            meta.setdefault(s['c'], {'n': s['n'], 'mk': s['mk']})['w'] = s['w']
        op = ((s.get('k') or {}).get('y0') or {}).get('op') or {}
        rev[s['c']] = {'m1': op.get('m1'), 'op': op.get('n')}
    return meta, rev, {'flow': fd, 'growth': g.get('cns_date') or gd}


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')


def main() -> int:
    stocks = load_prices()
    asof = max(s['d'][-1] for s in stocks.values())
    meta, rev, src = load_meta()
    discs = load_discs(asof)
    r = T.analyze(stocks, discs, meta, rev)
    tv_null = sum(1 for s in stocks.values() for x in s['tv'][-T.YEAR:] if x is None)
    # 셀온 후보를 날짜별로 세는 차트의 x 축: 최근 SCAN_DAYS 거래일 (자료가 가장 많은 날짜 모음 기준)
    days = sorted({d for s in stocks.values() for d in s['d'][-T.SCAN_DAYS:]})[-T.SCAN_DAYS:]
    out = {'date': r['asof'], 'n': r['n'], 'tv_calc': tv_null, 'days': days,
           'src': dict(src, price=r['asof'], disc=max((x['d'] for x in discs), default=None)),
           'params': {k: getattr(T, k) for k in ('MIN_MCAP', 'NEAR_HIGH', 'DISC_DAYS', 'RUN_DAYS', 'RUN_MIN', 'TV_BASE', 'TV_X', 'TAIL_MIN',
                                                 'SCAN_DAYS', 'EMPTY_DD', 'EMPTY_TV', 'TV_SHORT', 'TURN_X', 'TURN_SHORT', 'REV_MIN', 'NEW_HIGH_DAYS', 'YEAR')},
           'kinds': T.KIND_NAME, 'signs': T.SIGN_LABEL, 'uncollected': T.UNCOLLECTED, 'counts': r['counts'], 'disc_stat': r['disc_stat'],
           'halted': r['halted'], 'peak': r['peak'], 'empty': r['empty'], 'watch': r['watch'], 'sellon': r['sellon'], 'empty_rows': r['empty_rows']}
    write_json(OUT, out)
    c = r['counts']
    print(f"turn/{r['asof']}: 대상 보통주 {r['n']}종목 · 정점 주의 {c['watch']}종목 · 셀온 후보 {c['sellon']}건 · "
          f"소외주 {c['empty']}종목(조짐 {c['empty_turn']}) · 공시 마지막 {out['src']['disc']} · 거래대금 열 빈 칸 {tv_null}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
