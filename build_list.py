"""
공부 리스트 JSON: public/data/list.json (이 컴퓨터용) · list_pub.json (공개판 — 배포 때 list.json 으로 올라간다). 계획 docs/tier-list-plan.md

- 다른 탭이 만든 JSON 과 형제 폴더(범스 PQC·컨슈머·IPO)의 JSON 을 읽기만 해서 신호를 종목 코드로 모은다 (listsig.py)
- 날짜별 파일이 있는 것(신고가·수급·공시·실적)은 창 안의 파일을 매번 다시 읽는다 (규칙을 고치면 바로 반영)
- 신호 장부 db/list.db: 오늘 값만 있는 것(거래대금 급증·목표가·리비전·탐방·정기변경·업황·IPO)은 본 날 장부에 들어가 창이 지날 때까지 남는다
- 창 = 최근 WINDOW 거래일 (신고가 탭 날짜 목록 기준). 앞으로 올 일(편입일·보호예수 해제)은 그날까지 남는다
- 종목 정보: 수급 JSON(시총·업종·등락률) + 이익 성장 JSON(POR·내년 영업이익 성장률·추정치 1·3개월 변화) + 시총 3개월 변화(history.db hp)
- 내 메모·티어 고정(.private/list_notes.json, list_notes.py)은 list.json(이 컴퓨터용)에만 얹는다. 사람이 고정한 티어가 자동 티어를 이긴다 (listsig.apply_notes)
- 사후 점검(list_review.py)은 티어 기록으로 20·60거래일 뒤 시총 변화를 계산해 review 로 넣는다 (집계라 공개판에도 들어간다)
- 공개판: 메모·고정 티어를 전부 걷어 내고, 암호 배포 사이트(컨슈머·IPO·PQC)에서 온 신호는 숫자를 뺀 글로 바꾼다 (listsig.public_view)

홈 빌드 앞에서 돌린다 (다른 빌드가 끝난 뒤).

  python3 build_list.py
"""

import json
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

import list_notes as LN
import list_review as LR
import listsig as L

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'public' / 'data'
BOOK = ROOT / 'db' / 'list.db'
HISTORY_DB = ROOT / 'db' / 'history.db'
SIBLING = {
    'pqc': ROOT.parent / "Beom's PQC" / 'public' / 'data' / 'pqc.json',
    'consumer': ROOT.parent / "Beom's Consumer" / 'public' / 'data' / 'consumer.json',
    'ipo': ROOT.parent / "Beom's IPO" / 'public' / 'data' / 'ipo.json',
}
WINDOW = 20        # 거래일
MIN_MC = 1000      # 억원
MC3_DAYS = 63      # 시총 3개월 변화: 거래일


def read(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def dated(folder: str, cutoff: str) -> list:
    """창 안의 날짜별 파일 (오래된 것부터)"""
    out = []
    for p in sorted((DATA / folder).glob('20*.json')):
        if p.stem >= cutoff:
            d = read(p)
            if d:
                d.setdefault('date', p.stem)
                out.append(d)
    return out


def latest(folder: str):
    ps = sorted((DATA / folder).glob('20*.json'))
    return read(ps[-1]) if ps else None


def trading_days() -> list:
    ds = read(DATA / 'high' / 'dates.json') or []
    return sorted(ds)


def mc3_map(path: Path = HISTORY_DB) -> tuple:
    """(코드 → 시총 3개월(63거래일) 변화, 시장 → 지수 같은 기간 변화). 이력이 없으면 빈 dict 둘"""
    if not path.exists():
        return {}, {}
    conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        days = [r[0] for r in conn.execute('select distinct date from hp order by date desc limit ?', (MC3_DAYS + 1,))]
        if len(days) <= MC3_DAYS:
            return {}, {}
        now = dict(conn.execute('select code, mcap from hp where date = ? and mcap > 0', (days[0],)))
        old = dict(conn.execute('select code, mcap from hp where date = ? and mcap > 0', (days[-1],)))
        bench = {}
        for mk in ('KOSPI', 'KOSDAQ'):
            a = conn.execute('select close from hidx where code = ? and date <= ? order by date desc limit 1', (mk, days[0])).fetchone()
            b = conn.execute('select close from hidx where code = ? and date <= ? order by date desc limit 1', (mk, days[-1])).fetchone()
            if a and b and b[0]:
                bench[mk] = round(a[0] / b[0] - 1, 4)
    finally:
        conn.close()
    return {c: round(now[c] / old[c] - 1, 4) for c in now if c in old}, bench


def stock_info(flow: dict, growth: dict, names: list, extra: dict, mc3: dict, bench: dict) -> dict:
    """코드 → 화면 한 줄의 바탕 값"""
    info = {}
    for c, n, mk in names or []:
        info[c] = {'n': n, 'mk': mk}
    for c, x in extra.items():                       # 다른 사이트가 아는 시총 (수급 JSON 에 없는 신규상장 등)
        info.setdefault(c, {}).update({k: v for k, v in x.items() if v is not None})
    for s in (flow or {}).get('stocks', []):
        info.setdefault(s['c'], {}).update({'n': s['n'], 'mk': s['mk'], 'w': s.get('w'), 'mc': s.get('mc'), 'p': s.get('p'), 'ch': s.get('ch')})
    for s in (growth or {}).get('stocks', []):
        op = ((s.get('k') or {}).get('y0') or {}).get('op') or {}
        row = info.setdefault(s['c'], {'n': s['n'], 'mk': s['mk'], 'w': s.get('w'), 'mc': s.get('mc'), 'p': s.get('p'), 'ch': s.get('ch')})
        row.update({'por': op.get('mn'), 'g': op.get('g'), 'gk': op.get('k'), 'r1': op.get('m1'), 'r3': op.get('m3'), 'fy': (s.get('fy0') or 0) + 1})
    for c, v in mc3.items():
        if c in info:
            info[c]['mc3'] = v
            b = bench.get(info[c].get('mk'))
            if b is not None:
                info[c]['rel3'] = round((1 + v) / (1 + b) - 1, 4)      # 시장 대비 (같은 시장 지수)
    return info


def collect(cutoff: str, today: str) -> tuple:
    """(날짜별 파일에서 다시 읽은 신호, 장부에 남길 신호, 자료별 기준일·건수, …)"""
    sigs, src = [], {}

    def add(name: str, asof, got: list):
        sigs.extend(got)
        src[name] = {'asof': asof, 'n': len(got)}

    hs = dated('high', cutoff)
    add('high', hs[-1]['date'] if hs else None, [s for d in hs for s in L.from_high(d)])
    fs = dated('flow', cutoff)
    add('flow', fs[-1]['date'] if fs else None, [s for d in fs for s in L.from_flow(d)])
    ds = dated('dart', cutoff)
    add('dart', ds[-1]['date'] if ds else None, [s for d in ds for s in L.from_dart(d)])
    es = dated('earn', cutoff)
    add('earn', es[-1]['date'] if es else None, [s for d in es for s in L.from_earn(d)])
    turn = read(DATA / 'turn.json')         # 정점·빈 수급: 빌드할 때마다 지금 상태를 통째로 다시 쓰는 파일이라 장부에 남기지 않는다
    if turn:
        add('turn', turn.get('date'), L.from_turn(turn))
    thesis = read(DATA / 'thesis.json')     # 논지 추적 알림(최근 30일 창을 매번 통째로 다시 씀). build_thesis 가 이 리스트의 1티어를 읽으므로 직전 빌드 결과다
    if thesis:
        add('thesis', thesis.get('date'), L.from_thesis(thesis))
    fresh, sigs = sigs, []          # 여기까지는 매번 다시 읽는 것, 아래는 장부에 남기는 것

    home = read(DATA / 'home.json')
    if home:
        add('home', home.get('date'), L.from_home(home))
    growth = latest('growth')
    if growth:
        add('growth', growth.get('cns_date'), L.from_growth(growth))
    visits = read(DATA / 'visits.json')
    if visits:
        add('visits', visits.get('date'), L.from_visits(visits, today))
    rebal = read(DATA / 'rebal.json')
    if rebal:
        add('rebal', (rebal.get('event') or {}).get('announced'), L.from_rebal(rebal))

    extra = {}
    pqc = read(SIBLING['pqc'])
    if pqc:
        add('pqc', (pqc.get('asof') or '')[:10], L.from_pqc(pqc))
        for co in pqc.get('companies', []):
            extra[co['code']] = {'n': co.get('name'), 'mk': co.get('market'), 'mc': round(co['mcap']) if co.get('mcap') else None}
    names = read(DATA / 'names.json') or []
    cons = read(SIBLING['consumer'])
    if cons:
        n2c = {n: c for c, n, _ in names}
        n2c.update({s['n']: s['c'] for s in cons.get('stocks', [])})
        add('consumer', cons.get('date'), L.from_consumer(cons, n2c))
        for s in cons.get('stocks', []):
            extra.setdefault(s['c'], {'n': s['n'], 'mk': s.get('mk'), 'mc': s.get('mc')})
    ipo = read(SIBLING['ipo'])
    if ipo:
        add('ipo', ipo.get('today'), L.from_ipo(ipo, today))
        for s in ipo.get('listed', []):
            extra.setdefault(s['c'], {'n': s['n'], 'mk': s.get('mk'), 'mc': round(s['mc']) if s.get('mc') else None, 'w': s.get('sec')})
    return fresh, sigs, src, extra, growth, fs[-1] if fs else None, names


def load_book(path: Path = BOOK) -> list:
    if not path.exists():
        return []
    conn = sqlite3.connect(path)
    try:
        return [json.loads(r[0]) for r in conn.execute('select js from sig')]
    finally:
        conn.close()


def save_book(book: dict, keep_from: str, today: str, path: Path = BOOK) -> None:
    """창을 넉넉히 지난 신호(keep_from 전)는 지운다 — 5단계 사후 점검은 list_log 가 따로 맡는다"""
    conn = sqlite3.connect(path)
    with conn:
        conn.execute('create table if not exists sig (id text primary key, d text, js text)')
        conn.execute('delete from sig')
        conn.executemany('insert into sig values (?, ?, ?)',
                         [(s['id'], s['d'], json.dumps(s, ensure_ascii=False)) for s in book.values()
                          if s['d'] >= keep_from or (s.get('until') or '') >= today])
    conn.close()


def log_tiers(stocks: list, day: str, path: Path = BOOK) -> None:
    """날짜별 티어 기록 (5단계 사후 점검·4단계 '바뀐 것' 알림의 바탕). 같은 날 다시 돌리면 덮는다"""
    conn = sqlite3.connect(path)
    with conn:
        conn.execute('create table if not exists tier_log (d text, c text, tier int, mc real, primary key (d, c))')
        conn.execute('delete from tier_log where d = ?', (day,))
        conn.executemany('insert into tier_log values (?, ?, ?, ?)', [(day, r['c'], r['tier'], r.get('mc')) for r in stocks])
    conn.close()


def moved(stocks: list, day: str, path: Path = BOOK) -> None:
    """직전 기록일과 견줘 새로 들어왔거나 티어가 올라간 종목에 표시 (was = 전날 티어, None 이면 새로 들어옴)"""
    if not path.exists():
        return
    conn = sqlite3.connect(path)
    try:
        has = conn.execute("select 1 from sqlite_master where name = 'tier_log'").fetchone()
        prev_day = conn.execute('select max(d) from tier_log where d < ?', (day,)).fetchone()[0] if has else None
        prev = dict(conn.execute('select c, tier from tier_log where d = ?', (prev_day,))) if prev_day else None
    finally:
        conn.close()
    if prev is None:
        return
    for r in stocks:
        was = prev.get(r['c'])
        if was != r['tier']:
            r['was'] = was
            r['chg'] = 'new' if was is None else ('up' if r['tier'] < was else 'down')


def build(today: str = None) -> dict:
    today = today or date.today().isoformat()
    days = trading_days()
    if not days:
        raise SystemExit('신고가 날짜 목록이 없습니다 (build_naver.py 먼저)')
    day = days[-1]
    cutoff = days[-WINDOW] if len(days) >= WINDOW else days[0]
    keep_from = days[-3 * WINDOW] if len(days) >= 3 * WINDOW else days[0]

    fresh, kept, src, extra, growth, flow, names = collect(cutoff, today)
    book = L.merge(load_book(), kept)
    save_book(book, keep_from, today)
    mc3, bench = mc3_map()
    info = stock_info(flow, growth, names, extra, mc3, bench)
    live = fresh + L.active(book.values(), cutoff, today)
    stocks = L.rows(live, info, MIN_MC)
    moved(stocks, day)
    log_tiers(stocks, day)            # 장부에는 자동 티어만 적는다 (사람이 고정한 티어는 규칙 점검에 안 쓴다)
    stocks = L.apply_notes(stocks, LN.load(), live, info)
    review = LR.build_review({c: mk for c, _, mk in names or []})
    return {
        'date': day, 'built': datetime.now().isoformat(timespec='seconds'), 'today': today,
        'window': WINDOW, 'cutoff': cutoff, 'min_mc': MIN_MC, 'big_mc': L.BIG_MC, 'rev_min': L.REV_MIN,
        'groups': L.GROUPS, 'src': src, 'bench3': bench, 'mc3_days': MC3_DAYS,
        'counts': {str(t): sum(1 for r in stocks if r['tier'] == t) for t in (1, 2, 3)},
        'review': review,
        'stocks': stocks,
    }


def main() -> int:
    data = build()
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / 'list.json').write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')))
    (DATA / 'list_pub.json').write_text(json.dumps(L.public_view(data), ensure_ascii=False, separators=(',', ':')))
    c = data['counts']
    pins = sum(1 for r in data['stocks'] if r.get('pin'))
    memos = sum(1 for r in data['stocks'] if r.get('note'))
    print(f"메모 {memos}종목 (티어 고정 {pins}) — list.json 에만, 공개판 제외 · 사후 점검 표본 {data['review']['entries']}건")
    print(f"공부 리스트 {data['date']}: 1티어 {c['1']} · 2티어 {c['2']} · 3티어 {c['3']} (창 {data['cutoff']}~, 자료 {len(data['src'])}종)")
    for k, v in data['src'].items():
        print(f"  {k:9s} {v['asof'] or '-':10s} 신호 {v['n']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
