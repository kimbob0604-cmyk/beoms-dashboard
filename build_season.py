"""
계절성 판 JSON: public/data/season.json (season.py 의 순수 함수로 계산). 계획 docs/memo-roadmap.md S1

- 가격: db/history.db hp 를 한 번에 월 단위로 모은다 (SQL 에서 코드 × 달 묶음 → Σln(1+chg)·월말 시총, 약 46만 줄)
- 지수: hidx KOSPI·KOSDAQ 종가 → 월 수익률. 마지막 달은 '진행 중'
- 업종: 수급 JSON 최신 파일의 w (지금 WICS 구성 — 생존 편향), 로봇 바구니는 season_calendar.json
- H1 실적: 실적 발표 덱과 같은 정의로 db/earn.db 글 → 이벤트·판정·일봉 반응을 다시 계산한다
  (덱의 날짜별 JSON 은 최근 1년 카드만, stats.json 은 달별로 나뉘어 있지 않아서). 계산 함수는 build_earn·earn 것을 그대로 쓴다
- H6 IPO: ~/Beom's IPO/public/data/stats.json 을 읽기만. 없으면 '자료 없음'

  python3 build_season.py
"""

import json
import sqlite3
import sys
import time
from bisect import bisect_left
from datetime import date, datetime, timedelta
from pathlib import Path

import season as S

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'public' / 'data'
HISTORY_DB = ROOT / 'db' / 'history.db'
CAL = ROOT / 'season_calendar.json'
IPO_STATS = ROOT.parent / "Beom's IPO" / 'public' / 'data' / 'stats.json'
OUT = DATA / 'season.json'
IDX_NAME = {'KOSPI': '코스피', 'KOSDAQ': '코스닥'}


def read(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def latest(folder: str):
    ps = sorted((DATA / folder).glob('20*.json'))
    return (read(ps[-1]), ps[-1].stem) if ps else (None, None)


def load_prices(path: Path = HISTORY_DB) -> tuple:
    """(코드 × 달 묶음 행, 지수 일봉 행, 코드 → 시장, 가격 마지막 날). 월말 시총은 그달 마지막 거래일 값 (sqlite: max() 하나와 같은 줄의 열)"""
    conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        rows = conn.execute(
            'SELECT code, substr(date, 1, 7) AS ym, mcap, SUM(ln(1 + max(chg, -99.9) / 100.0)), COUNT(*), '
            'SUM(abs(chg) > ?), max(date) FROM hp GROUP BY code, ym', (S.CHG_MAX,)).fetchall()
        idx = conn.execute("SELECT code, date, close FROM hidx WHERE date >= ? AND code IN ('KOSPI', 'KOSDAQ') ORDER BY date",
                           (f'{S.START_YEAR - 1}-12-01',)).fetchall()
        market_of = dict(conn.execute('SELECT code, market FROM hname'))
        last = conn.execute('SELECT max(date) FROM hp').fetchone()[0]
    finally:
        conn.close()
    return [r[:6] for r in rows], idx, market_of, last


def earn_events() -> list:
    """실적 발표 덱 이벤트 (2021~): [{c, rd, case, x5, x20}] — build_earn.build 와 같은 단계에서 분봉만 뺐다"""
    try:
        import earn
        import build_earn as BE
        from collect_earn import connect, trading_days, DB
    except Exception as e:                       # noqa: BLE001 — 덱 모듈이 없으면 H1 은 '자료 없음'
        print(f'  실적 덱 모듈을 못 읽음: {e}')
        return []
    if not DB.exists():
        return []
    conn = connect()
    days = trading_days()
    posts = [dict(r) for r in conn.execute('SELECT * FROM earn_post ORDER BY ts')]
    conn.close()
    evs = BE.pick_events(posts)
    if not evs:
        return []
    codes = sorted({e['code'] for e in evs})
    since = (date.fromisoformat(evs[0]['ts'][:10]) - timedelta(days=10)).isoformat()
    daily, idx = BE.load_daily(codes, since)
    top = max((max(v[0]) for v in daily.values() if v[0]), default='')
    hdays = [d for d in days if d <= top] or days
    out = []
    for e in evs:
        case = earn.case_of(earn.tag(e['s'], e['se'], earn.SALES_T), earn.tag(e['o'], e['oe'], earn.OP_T))
        rd, _ = earn.reaction_day(e['ts'], days)
        if not case or not rd:
            continue
        adj, op, cl, mk = daily.get(e['code'], ({}, {}, {}, None))
        dr = earn.daily_reaction(adj, op, cl, idx.get(mk or 'KOSPI', {}), hdays, rd)
        out.append({'c': e['code'], 'rd': rd, 'case': case, 'x5': dr.get('x5'), 'x20': dr.get('x20')})
    return out


def build(today: str = None) -> dict:
    t0 = time.time()
    today = today or date.today().isoformat()
    rows, idx_rows, market_of, last = load_prices()
    print(f'  가격 묶음 {len(rows):,}줄 ({time.time() - t0:.0f}초)')
    im = S.index_months(idx_rows)
    idx_last = max(r[1] for r in idx_rows)
    partial = idx_last[:7]
    idx_full = S.ym_add(partial, -1)
    stock_full = S.ym_add(last[:7], -1)          # 종목 통계: 가격 마지막 날이 든 달은 뺀다
    sm = S.stock_months(rows)
    dropped = sum(1 for r in rows if r[5])

    flow, flow_day = latest('flow')
    sector_of, now_count = {}, {}
    for s in (flow or {}).get('stocks', []):
        if s.get('w'):
            sector_of[s['c']] = s['w']
            if (s.get('mc') or 0) >= S.MIN_MC:
                now_count[s['w']] = now_count.get(s['w'], 0) + 1
    panel = S.excess_panel(sm, im, market_of, S.MIN_MC, stock_full)
    sectors = S.sector_table(panel, sector_of, now_count)
    print(f'  종목-달 {sum(len(v) for v in sm.values()):,} · 업종 {len(sectors)}개 ({time.time() - t0:.0f}초)')

    cal = read(CAL) or {}
    robots = [c for c, _ in (cal.get('robots') or {}).get('codes', [])]
    bio = [c for c, w in sector_of.items() if w in S.BIO_SECTORS]
    evs = earn_events()
    print(f'  실적 이벤트 {len(evs):,}건 ({time.time() - t0:.0f}초)')
    ipo = read(IPO_STATS)

    hyp = [
        S.h1_earn(evs) if evs else {'id': 'H1', 'na': '자료 없음', 'tests': [S.test('5월 상회 − 8월 상회', [], [], S.EFF_EVT, '%p')]},
        S.h2_q3(im, idx_full),
        S.h3_rotation(sm, im, market_of, stock_full),
        S.h4_size(sm, market_of, stock_full),
        S.h5_bio_robot(panel, {'바이오': bio, '로봇': robots}, stock_full),
        S.h6_ipo(ipo),
    ]
    this_year = int(idx_last[:4])
    return {
        'date': last, 'idx_date': idx_last, 'built': datetime.now().isoformat(timespec='seconds'), 'today': today,
        'start': S.START_YEAR, 'idx_full': idx_full, 'stock_full': stock_full, 'partial': partial, 'year': this_year,
        'flow_day': flow_day,
        'cfg': {'min_mc': S.MIN_MC, 'min_members': S.MIN_MEMBERS, 'chg_max': S.CHG_MAX, 'clip': S.EXCESS_CLIP,
                'h3_min_mc': S.H3_MIN_MC, 'h3_q': S.H3_Q, 'h4_kq_min_mc': S.H4_KQ_MIN_MC, 'h4_top': S.H4_TOP,
                'ipo_big': S.IPO_BIG_AMT, 'hit_min': S.HIT_MIN, 'n_min': S.N_MIN, 'bio': list(S.BIO_SECTORS),
                'eff': {'month': S.EFF_MONTH, 'win': S.EFF_WIN, 'evt': S.EFF_EVT, 'ipo': S.EFF_IPO}},
        'n': {'stock_months': sum(len(v) for v in sm.values()), 'dropped_months': dropped, 'codes': len(sm),
              'sector_codes': len(sector_of), 'bio': len(bio), 'robots': len(robots), 'earn': len(evs)},
        'market': S.market_calendar(im, idx_full, partial, this_year),
        'idx_name': IDX_NAME,
        'sectors': sectors,
        'hyp': hyp,
        'calendar': cal.get('items', []),
        'robots': (cal.get('robots') or {}).get('codes', []),
    }


def main() -> int:
    t0 = time.time()
    data = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')))
    print(f"계절성 판 {data['date']} (지수 {data['idx_date']}): 업종 {len(data['sectors'])}개 · {OUT.stat().st_size // 1024}KB · {time.time() - t0:.0f}초")
    for h in data['hyp']:
        for t in h['tests']:
            e = '–' if t['e'] is None else f"{t['e'] * 100:+.1f}{t['unit']}"
            hit = '–' if t['h'] is None else f"{t['h'] * 100:.0f}%"
            print(f"  {h['id']} {t['label']}: 효과 {e} · 적중 {hit} · n {t['n']} → {t['v']}{' (' + h['na'] + ')' if h.get('na') else ''}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
