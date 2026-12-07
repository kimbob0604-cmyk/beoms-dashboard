"""
공부 리스트 사후 점검 (docs/tier-list-plan.md 5단계): 티어에 '들어온' 날부터 20·60거래일 뒤 시총이 같은 시장 지수보다 얼마나 올랐는지를 티어별로 본다.
규칙을 고칠 근거를 보려는 것이지 매매 신호가 아니다. 과거 통계는 참고용.

- 들어온 날 = db/list.db tier_log 에서 직전 기록일과 티어가 달라진 날(새로 들어옴·다른 티어에서 옮겨 옴). 기록 첫날 종목은 '언제 들어왔는지' 모르니 표본에서 뺀다
- 자동 티어(규칙)만 센다. 사람이 고정한 티어는 보지 않는다 (규칙 점검이 목적)
- 시총 변화 = history.db hp 시총, 같은 시장 지수(hidx) 대비 초과 = (1 + 시총 변화) ÷ (1 + 지수 변화) − 1. 들어온 날의 가격 자료가 없으면 그 앞 가장 가까운 거래일
- 기록이 며칠 안 쌓였으면 표본이 0~몇 건이다: 건수 n 이 MIN_N 미만이면 '표본 부족'으로 보이게 하고, 아직 20·60거래일이 안 지난 건 wait 으로 센다
- 점수 합산 없음: 티어 × 기간마다 n · 초과수익 중앙값 · 시장 이긴 비율(적중률) · 시총 변화 중앙값

build_list.py 가 계산해 list.json 의 review 에 넣는다 (집계라 공개판에도 들어간다).  단독 실행: python3 list_review.py
"""

import bisect
import sqlite3
import sys
from pathlib import Path
from statistics import median
from typing import Callable, Dict, List, Optional

ROOT = Path(__file__).resolve().parent
LIST_DB = ROOT / 'db' / 'list.db'
HISTORY_DB = ROOT / 'db' / 'history.db'
HORIZONS = (20, 60)       # 거래일
MIN_N = 10                # 이 건수 미만이면 '표본 부족'
TIERS = (1, 2, 3)


def entries(log: Dict[str, Dict[str, int]]) -> List[tuple]:
    """log = {날짜: {코드: 티어}} → [(들어온 날, 코드, 들어간 티어)]. 첫 기록일은 기준선이라 뺀다"""
    days = sorted(log)
    out = []
    for prev, d in zip(days, days[1:]):
        for c, t in log[d].items():
            if log[prev].get(c) != t:
                out.append((d, c, t))
    return out


def fwd(dates: List[str], d: str, h: int, code: str, mk: Optional[str],
        mcap: Callable[[str, str], Optional[float]], idx: Callable[[str, str], Optional[float]]) -> Optional[dict]:
    """들어온 날(d) 기준 h 거래일 뒤 변화. 가격 자료가 아직 h 거래일만큼 안 쌓였으면 None. {'raw': 시총 변화, 'ex': 시장 대비 초과 | None}"""
    i = bisect.bisect_right(dates, d) - 1
    if i < 0 or i + h >= len(dates):
        return None
    d0, d1 = dates[i], dates[i + h]
    m0, m1 = mcap(code, d0), mcap(code, d1)
    if not m0 or not m1:
        return None
    raw = m1 / m0 - 1
    b0, b1 = (idx(mk, d0), idx(mk, d1)) if mk else (None, None)
    ex = (1 + raw) / (b1 / b0) - 1 if b0 and b1 else None
    return {'raw': raw, 'ex': ex}


def stats(samples: List[dict], waiting: int = 0) -> dict:
    """표본 목록 → n · 초과수익 중앙값 · 적중률(시장을 이긴 비율) · 시총 변화 중앙값. 초과수익을 못 잰 표본(지수 자료 없음)은 n 에서 뺀다"""
    ex = [s['ex'] for s in samples if s.get('ex') is not None]
    n = len(ex)
    return {'n': n, 'wait': waiting, 'ok': n >= MIN_N,
            'med': round(median(ex), 4) if ex else None,
            'hit': round(sum(1 for x in ex if x > 0) / n, 3) if n else None,
            'raw': round(median(s['raw'] for s in samples), 4) if samples else None}


def review(log: Dict[str, Dict[str, int]], dates: List[str], mk: Dict[str, str],
           mcap: Callable[[str, str], Optional[float]], idx: Callable[[str, str], Optional[float]]) -> dict:
    ent = entries(log)
    rows = []
    for t in TIERS:
        mine = [(d, c) for d, c, tt in ent if tt == t]
        for h in HORIZONS:
            got = [r for r in (fwd(dates, d, h, c, mk.get(c), mcap, idx) for d, c in mine) if r]
            rows.append(dict(stats(got, len(mine) - len(got)), tier=t, h=h, entered=len(mine)))
    days = sorted(log)
    return {'horizons': list(HORIZONS), 'min_n': MIN_N, 'log_days': len(days), 'first': days[0] if days else None,
            'last': days[-1] if days else None, 'entries': len(ent), 'rows': rows}


def load_log(path: Path = None) -> Dict[str, Dict[str, int]]:
    path = path or LIST_DB
    if not path.exists():
        return {}
    conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        if not conn.execute("select 1 from sqlite_master where name = 'tier_log'").fetchone():
            return {}
        log: Dict[str, Dict[str, int]] = {}
        for d, c, t in conn.execute('select d, c, tier from tier_log'):
            log.setdefault(d, {})[c] = t
        return log
    finally:
        conn.close()


def build_review(mk: Dict[str, str], list_db: Path = None, history_db: Path = None) -> dict:
    """실제 자료로 계산 (읽기만). history.db 가 없으면 날짜 없이 표본 0"""
    log = load_log(list_db)
    history_db = history_db or HISTORY_DB
    if not history_db.exists() or not log:
        return review(log, [], mk, lambda c, d: None, lambda m, d: None)
    conn = sqlite3.connect(f'file:{history_db}?mode=ro', uri=True)
    try:
        dates = [r[0] for r in conn.execute('select distinct date from hp order by date')]
        cache: dict = {}

        def mcap(c, d):
            k = ('m', c, d)
            if k not in cache:
                r = conn.execute('select mcap from hp where code = ? and date = ?', (c, d)).fetchone()
                cache[k] = r[0] if r and r[0] and r[0] > 0 else None
            return cache[k]

        def idx(m, d):
            k = ('i', m, d)
            if k not in cache:
                r = conn.execute('select close from hidx where code = ? and date = ?', (m, d)).fetchone()
                cache[k] = r[0] if r else None
            return cache[k]
        return review(log, dates, mk, mcap, idx)
    finally:
        conn.close()


def main() -> int:
    import json
    names = json.loads((ROOT / 'public' / 'data' / 'names.json').read_text(encoding='utf-8'))
    r = build_review({c: m for c, _, m in names})
    print(f"사후 점검: 티어 기록 {r['log_days']}일 ({r['first']} ~ {r['last']}), 새로 들어온 건 {r['entries']}건")
    for x in r['rows']:
        med = '–' if x['med'] is None else f"{x['med'] * 100:+.1f}%"
        hit = '–' if x['hit'] is None else f"{x['hit'] * 100:.0f}%"
        print(f"  {x['tier']}티어 {x['h']}거래일: 들어옴 {x['entered']} · 잰 것 n={x['n']} · 아직 안 지남 {x['wait']} · 초과 중앙값 {med} · 적중 {hit}"
              + ('' if x['ok'] else '  [표본 부족]'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
