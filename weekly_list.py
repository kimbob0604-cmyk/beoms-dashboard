"""
위클리용 공부 리스트 표: 금요일 기준 이번 주 1티어 변화 (들어옴·나감·유지) 를 마크다운으로 출력한다 (docs/tier-list-plan.md 2-5, 4단계)

  python3 weekly_list.py                    # 가장 가까운 지난 금요일(오늘이 금요일이면 오늘) 기준
  python3 weekly_list.py --date 2026-12-04  # 이 날짜(금요일) 기준
  python3 weekly_list.py --all              # 유지 종목도 전부 (기본은 시총 상위 15개)

db/list.db tier_log(자동 티어 기록)에서 기준일 이하 가장 늦은 기록일(이번)과 한 주 전 금요일 이하 가장 늦은 기록일(지난주)을 견준다.
지난주 기록이 없으면(기준 금요일 이전 기록이 아예 없으면 가장 최근 기록일로) 이번 주 1티어를 '기록 시작'으로 나열만 한다 (들어옴·나감은 비교할 수 없음). 사람이 고정한 티어는 쓰지 않는다 — 규칙이 바꾼 것만 본다.
시총은 tier_log 에 적힌 값(억원)이고, 신호·업종은 public/data/list.json 이 그 기록일 것일 때만 붙는다.
"""

import argparse
import json
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent
LIST_DB = ROOT / 'db' / 'list.db'
LIST_JSON = ROOT / 'public' / 'data' / 'list.json'
NAMES = ROOT / 'public' / 'data' / 'names.json'
KEEP_TOP = 15
WD = '월화수목금토일'


def friday_on_or_before(d: date) -> date:
    return d - timedelta(days=(d.weekday() - 4) % 7)


def pick_days(days: List[str], ref: str) -> Tuple[Optional[str], Optional[str]]:
    """(이번 기록일, 지난주 기록일). 이번 = ref 이하 가장 늦은 기록일, 지난주 = ref − 7일 이하 가장 늦은 기록일 (이번과 같으면 없음)"""
    prev_ref = (date.fromisoformat(ref) - timedelta(days=7)).isoformat()
    now = max((d for d in days if d <= ref), default=None)
    prev = max((d for d in days if d <= prev_ref), default=None)
    return now, (prev if prev != now else None)


def diff(now: Dict[str, tuple], prev: Optional[Dict[str, tuple]]) -> dict:
    """now·prev = {코드: (티어, 시총)} 전체 기록. 1티어만 들어옴·나감·유지로 가른다"""
    t1 = lambda m: {c for c, (t, _) in m.items() if t == 1}  # noqa: E731
    a = t1(now)
    if prev is None:
        return {'start': True, 'in': [], 'out': [], 'keep': [], 'now': sorted(a, key=lambda c: -(now[c][1] or 0))}
    b = t1(prev)
    order = lambda s, m: sorted(s, key=lambda c: -(m[c][1] or 0))  # noqa: E731
    return {'start': False, 'in': order(a - b, now), 'out': order(b - a, prev), 'keep': order(a & b, now), 'now': order(a, now)}


def eok(v) -> str:
    if v is None:
        return '–'
    return f'{int(v // 10000)}조 {v % 10000:,.0f}억' if v >= 10000 else f'{v:,.0f}억'


def md(d: str) -> str:
    return f'{int(d[5:7])}/{int(d[8:10])}'


def render(ref: str, d_now: str, d_prev: Optional[str], now: Dict[str, tuple], prev: Optional[Dict[str, tuple]],
           names: Dict[str, str], extra: Dict[str, dict], keep_top: Optional[int] = KEEP_TOP) -> str:
    """extra[코드] = {'w': 업종, 'sig': [칩 글…]} (list.json 이 이번 기록일 것일 때만)"""
    df = diff(now, prev)
    nm = lambda c: names.get(c, c)  # noqa: E731
    wd = WD[date.fromisoformat(ref).weekday()]
    out = [f'## 공부 리스트 — 이번 주 1티어 변화 ({md(ref)} {wd} 기준)']
    if df['start']:
        out += [f'- 티어 기록은 {md(d_now)} 부터라 지난주와 견줄 수 없음',
                f"- {md(d_now)} 1티어 {len(df['now'])}종목 (기록 시작, 다음 주부터 들어옴·나감 표시)", '']
    else:
        out += [f"- 기록일 {md(d_prev)} → {md(d_now)}: 1티어 {len([c for c, (t, _) in prev.items() if t == 1])} → {len(df['now'])}종목 "
                f"(들어옴 {len(df['in'])} · 나감 {len(df['out'])} · 유지 {len(df['keep'])})", '']

    def sigs(c):
        s = (extra.get(c) or {}).get('sig') or []
        return ' / '.join(s[:2]) or '–'

    def tier_of(m, c):
        t = (m or {}).get(c, (None,))[0]
        return f'{t}티어' if t else '리스트 밖'

    if df['start']:
        out += ['| 종목 | 업종 | 시총 | 신호 |', '|---|---|---|---|']
        out += [f"| {nm(c)} | {(extra.get(c) or {}).get('w') or '–'} | {eok(now[c][1])} | {sigs(c)} |" for c in df['now'][:keep_top or None]]
        if keep_top and len(df['now']) > keep_top:
            out.append(f"외 {len(df['now']) - keep_top}종목")
        return '\n'.join(out)

    out += [f"### 들어옴 ({len(df['in'])})"]
    if df['in']:
        out += ['| 종목 | 업종 | 시총 | 지난주 | 신호 |', '|---|---|---|---|---|']
        out += [f"| {nm(c)} | {(extra.get(c) or {}).get('w') or '–'} | {eok(now[c][1])} | {tier_of(prev, c)} | {sigs(c)} |" for c in df['in']]
    else:
        out.append('없음')
    out += ['', f"### 나감 ({len(df['out'])})"]
    if df['out']:
        out += ['| 종목 | 시총 | 이번 주 |', '|---|---|---|']
        out += [f"| {nm(c)} | {eok(prev[c][1])} | {tier_of(now, c)} |" for c in df['out']]
    else:
        out.append('없음')
    keep = df['keep'][:keep_top or None]
    out += ['', f"### 유지 ({len(df['keep'])})"]
    if keep:
        out += ['| 종목 | 시총 | 한 주 시총 변화 |', '|---|---|---|']
        for c in keep:
            a, b = now[c][1], prev[c][1]
            ch = f'{(a / b - 1) * 100:+.1f}%' if a and b else '–'
            out.append(f'| {nm(c)} | {eok(a)} | {ch} |')
        if len(df['keep']) > len(keep):
            out.append(f"외 {len(df['keep']) - len(keep)}종목 (--all 로 전부)")
    else:
        out.append('없음')
    return '\n'.join(out)


def load_days(path: Path = None) -> List[str]:
    path = path or LIST_DB
    if not path.exists():
        return []
    conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        if not conn.execute("select 1 from sqlite_master where name = 'tier_log'").fetchone():
            return []
        return [r[0] for r in conn.execute('select distinct d from tier_log order by d')]
    finally:
        conn.close()


def load_day(d: str, path: Path = None) -> Dict[str, tuple]:
    conn = sqlite3.connect(f'file:{path or LIST_DB}?mode=ro', uri=True)
    try:
        return {c: (t, mc) for c, t, mc in conn.execute('select c, tier, mc from tier_log where d = ?', (d,))}
    finally:
        conn.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='위클리용 공부 리스트 1티어 변화 표')
    ap.add_argument('--date', help='기준 금요일 YYYY-MM-DD (기본: 가장 가까운 지난 금요일)')
    ap.add_argument('--all', action='store_true', help='유지 종목도 전부')
    a = ap.parse_args(argv)
    ref = a.date or friday_on_or_before(date.today()).isoformat()
    days = load_days()
    d_now, d_prev = pick_days(days, ref)
    if not d_now and days:
        d_now = days[-1]                  # 기준 금요일보다 기록이 늦게 시작했으면 가장 최근 기록으로 '기록 시작' 표
    if not d_now:
        print('티어 기록이 없습니다 (build_list.py 가 daily 에서 돌면 쌓입니다)', file=sys.stderr)
        return 1
    try:
        names = {c: n for c, n, _ in json.loads(NAMES.read_text(encoding='utf-8'))}
    except (OSError, ValueError):
        names = {}
    extra = {}
    try:
        lj = json.loads(LIST_JSON.read_text(encoding='utf-8'))
        if lj.get('date') == d_now:
            extra = {r['c']: {'w': r.get('w'), 'sig': [s['t'] for s in r.get('sig', []) if s['k'] != 'ir']} for r in lj['stocks']}
    except (OSError, ValueError, KeyError):
        pass
    print(render(ref, d_now, d_prev, load_day(d_now), load_day(d_prev) if d_prev else None, names, extra, None if a.all else KEEP_TOP))
    return 0


if __name__ == '__main__':
    sys.exit(main())
