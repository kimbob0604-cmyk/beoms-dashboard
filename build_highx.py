"""
신고가 보강 데이터: 섹터 동반·업종 상대강도·하락일 버팀 → public/data/highx/{거래일}.json (계획 docs/memo-roadmap.md S2, 규칙 highx.py)

- 가격 행렬은 신고가 탭과 같은 것(build_newhigh.load_base + matrix: 수정 종가, 마지막 날은 장중이면 잠정 시세)이다.
  신고가 판정도 newhigh.history 를 그대로 쓴다 → high/{날짜}.json 의 종목과 같다. 대상 = 보통주, 시총 1,000억 이상.
- 시장 지수: db/history.db hidx (KOSPI·KOSDAQ 종가). 종목은 자기 시장(mk) 지수와 비교한다.
- 상대강도: 국내 섹터 ETF 일봉이 이 컴퓨터 DB 에 없다(history.db·dashboard.db·etf_flow.db 모두 확인) → 업종 시총 가중 지수 ÷ 코스피로 대신한다.
  JSON 의 rs_basis = 'sector_index'. ETF 일봉이 생기면 build_rs 한 곳만 바꾸면 된다.
- 신고가 탭 날짜 목록(public/data/high/dates.json)의 가장 최근 날을 만든다. --backfill N 은 그 앞 N 거래일도 만든다.

신고가 빌드(build_newhigh.py·build_naver.py) 뒤에 돌린다.

  python3 build_highx.py                  # 가장 최근 날
  python3 build_highx.py --backfill 20    # 그 앞 20 거래일도
"""

import json
import sqlite3
import sys
from pathlib import Path

import numpy as np

import build_newhigh as B
import db
import highx as X
import newhigh as N
from universe import is_common

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'public' / 'data'
OUT = DATA / 'highx'
HISTORY_DB = ROOT / 'db' / 'history.db'
MARKETS = ('KOSPI', 'KOSDAQ')
TOP = N.RANK['w52']          # 라벨이 이 값 이하(역사적·52주)면 '52주 이상 신고가'


def load_index(days, path: Path = HISTORY_DB) -> dict:
    """{KOSPI|KOSDAQ: 종가 배열(날짜 축에 맞춤, 없는 날 nan)}"""
    pos = {d: i for i, d in enumerate(days)}
    out = {m: np.full(len(days), np.nan) for m in MARKETS}
    h = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    for code, d, close in h.execute('SELECT code, date, close FROM hidx WHERE date >= ? AND code IN (?, ?)',
                                    (days[0], *MARKETS)):
        if d in pos and close:
            out[code][pos[d]] = close
    h.close()
    return out


def build_rs(R, sec, W, kospi_tail):
    """업종 상대강도 [행]. kospi_tail = 코스피 종가 마지막 span+1 일(앞이 nan 이면 못 만든다 → 빈 목록)"""
    span = max(X.RS_WINDOWS)
    if len(kospi_tail) < span + 1 or np.isnan(kospi_tail).any():
        return []
    idx = X.sector_index(R, sec, W, span)
    return X.relative_strength(idx, kospi_tail / kospi_tail[0])


def build_one(conn, m: dict, T: int, kidx: dict, info: dict = None) -> dict:
    """행렬 m 의 T 번째 날(0부터) 기준 JSON. T 뒤의 날은 쓰지 않는다."""
    days = m['days'][:T + 1]
    d = days[-1]
    info = info or B.stock_info(conn, d)
    C = m['C'][:, :T + 1]
    uni = [c for c in m['codes'] if is_common(c) and (info.get(c) or {}).get('mc', 0) >= B.MIN_MCAP
           and not np.isnan(C[m['idx'][c], -1])]
    rows = np.array([m['idx'][c] for c in uni], dtype=int)
    Cu, pre, pb = C[rows], m['pre'][rows], m['pre_bars'][rows]
    W = np.array([info[c]['mc'] for c in uni], dtype=float)
    sec = [info[c].get('w') for c in uni]
    mk = [info[c]['mk'] for c in uni]
    R = X.returns(Cu)                                           # R[:, j] = 날짜 j+1 의 일간 수익률
    span = X.HISTORY_DAYS + X.FIRST_LOOKBACK
    L = N.history(Cu, days, span, pre, pb)                      # 마지막 span 일 라벨
    k0 = len(days) - span                                       # L 의 열 j 는 날짜 칸 k0+j
    per_day = []
    for j in range(L.shape[1]):
        hit = (L[:, j] >= 0) & (L[:, j] <= TOP)
        a = k0 + j
        per_day.append(X.sector_day(hit, sec, W, R[:, a - 1] if a >= 1 else np.full(len(uni), np.nan)))

    def pack(t, name, v, firsts):
        return {'w': name, 'n': v['n'], 'tot': v['tot'], 'share': v['share'], 'chg': v['chg'], 'kind': v['kind'],
                'first': name in firsts}

    hist = []
    for j in range(X.FIRST_LOOKBACK, span):
        firsts = X.mark_first(per_day, j)
        sc = [pack(j, n, v, firsts) for n, v in per_day[j].items() if v['kind'] == 'sector']
        hist.append({'d': days[k0 + j], 'top': int(sum(v['n'] for v in per_day[j].values())),
                     'sectors': sorted(sc, key=lambda x: (-x['n'], x['w']))})
    last = span - 1
    firsts = X.mark_first(per_day, last)
    topcode = {}
    hit_now = (L[:, -1] >= 0) & (L[:, -1] <= TOP)
    for k in np.flatnonzero(hit_now):
        topcode.setdefault(sec[k], []).append((info[uni[k]]['mc'], uni[k]))
    today = []
    for n, v in per_day[last].items():
        row = pack(last, n, v, firsts)
        row['cs'] = [c for _, c in sorted(topcode.get(n, []), reverse=True)]
        today.append(row)
    today.sort(key=lambda x: (x['kind'] != 'sector', -x['n'], x['w']))

    # 하락일 버팀: 오늘 신고가 낸 종목(축 무관) × 최근 HOLD_DAYS
    H = min(X.HOLD_DAYS, R.shape[1])
    mret = {}
    for mname, close in kidx.items():
        c = close[:T + 1]
        with np.errstate(divide='ignore', invalid='ignore'):
            mret[mname] = c[1:] / c[:-1] - 1
    stocks = {}
    for k in np.flatnonzero(L[:, -1] >= 0):
        mr = mret.get(mk[k])
        if mr is None:
            continue
        stocks[uni[k]] = X.hold_stats(R[k, -H:], mr[-H:])
    rs = build_rs(R, sec, W, kidx['KOSPI'][T + 1 - (max(X.RS_WINDOWS) + 1):T + 1])
    sector_today = {r['w'] for r in today if r['kind'] == 'sector'}
    for r in rs:
        r['sector'] = r['w'] in sector_today
    return {'date': d, 'prov': m['prov'] and T == len(m['days']) - 1, 'universe': len(uni),
            'rs_basis': 'sector_index', 'rs_bench': 'KOSPI',
            'params': {'sector_min_n': X.SECTOR_MIN_N, 'sector_min_share': X.SECTOR_MIN_SHARE, 'sector_min_pair': X.SECTOR_MIN_PAIR,
                       'first_lookback': X.FIRST_LOOKBACK, 'hold_days': X.HOLD_DAYS, 'down_day': X.DOWN_DAY, 'up_day': X.UP_DAY,
                       'corr_min': X.CORR_MIN, 'down_cap': X.DOWN_CAP, 'up_cap': X.UP_CAP, 'min_down_days': X.MIN_DOWN_DAYS, 'rs_windows': list(X.RS_WINDOWS),
                       'min_rs_n': X.MIN_RS_N, 'spark_days': X.SPARK_DAYS},
            'top': int(hit_now.sum()), 'today': today, 'hist': hist, 'rs': rs, 'stocks': stocks}


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')


def main() -> int:
    backfill = int(sys.argv[sys.argv.index('--backfill') + 1]) if '--backfill' in sys.argv else 0
    conn = db.connect()
    cut = conn.execute('SELECT MIN(date) FROM price_daily').fetchone()[0]
    m = B.matrix(conn, B.load_base(cut))
    days = m['days']
    try:
        want = json.loads((DATA / 'high' / 'dates.json').read_text(encoding='utf-8'))[0]
    except (OSError, ValueError, IndexError):
        want = days[-1]
    last = days.index(want) if want in days else len(days) - 1
    kidx = load_index(days)
    first = None
    for T in range(last, max(last - backfill, 0) - 1, -1):
        data = build_one(conn, m, T, kidx)
        write_json(OUT / f"{data['date']}.json", data)
        first = first or data
    dates = sorted((p.stem for p in OUT.glob('20*.json')), reverse=True)
    write_json(OUT / 'dates.json', dates)
    d = first
    sec = [r for r in d['today'] if r['kind'] == 'sector']
    print(f"highx/{d['date']}: 52주 이상 {d['top']}종목 · 섹터 동반 {len(sec)}개 · 파일 {last - max(last - backfill, 0) + 1}개")
    for r in sec:
        print(f"  {r['w']} {r['n']}/{r['tot']} ({r['share']:.0%}) {r['chg']:+.2f}%{' 첫날' if r['first'] else ''}")
    tags = [v['tag'] for v in d['stocks'].values()]
    print(f"  신고가 {len(tags)}종목 중 버티며 오름 {tags.count(X.TAG_HOLD)} · 반대로 오름 {tags.count(X.TAG_COUNTER)}")
    for r in d['rs'][:3]:
        print(f"  상대강도 {r['w']} 20일 {r['r20']:+.2f}% 60일 {r['r60']:+.2f}%")
    return 0


if __name__ == '__main__':
    sys.exit(main())
