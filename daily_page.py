"""
범스보드 '데일리' 탭 데이터 — public/data/daily/<날짜>.json (+ dates.json), 노션 요약 logs/daily/YYMMDD/notion.md

daily_close.py 가 모은 그날 자료(logs/daily/YYMMDD/data.json)에 아래를 얹어 화면용 JSON 을 만든다. 계획 docs/daily-close-plan.md
- 결론(볼 곳): 다가오는 일정에 걸린 신고가 종목 → 섹터 바스켓 → 개별. 매매 표현 대신 관찰 상태만 적는다
- 섹터 칩: 그날 외국인+기관 순매수(정규장 종가 × 수량) 상위·하위 업종, 크게 움직인 업종. 지주사는 이름(홀딩스·지주)으로 따로 묶는다
- 이어짐: 업종별 순매수가 같은 방향으로 이어진 거래일 수 × 5일 순매수
- 신고가 장부: 새로 쌓지 않고 신고가 탭 날짜별 파일(data/high, 52주·역사적)을 최근 20거래일 읽는다.
  첫 신고가일 시총 → 그동안 최고 → 지금, 마지막 신고가일, 20일 횟수. 공부 리스트(data/list.json) 티어를 붙인다
- 위치: 60일선 대비 주가 × 20일 외국인+기관 순매수 (장부 종목)
- 일정: daily_events.json 의 tags(업종 이름·'지주사'·종목명)로 장부 종목을 잇는다
- 판단 줄: logs/daily/YYMMDD/judge.json 이 있으면 얹는다 (저녁 예약 작업이 쓴다). 없으면 자동 문장만

  python3 daily_page.py [YYYY-MM-DD]     # data.json·judge.json 으로 화면 JSON·노션 요약만 다시 만든다 (네트워크 안 씀)
"""
import json
import re
import sqlite3
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import market_days

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'db' / 'dashboard.db'
DATA = ROOT / 'public' / 'data'
HIGH = DATA / 'high'
PAGE = DATA / 'daily'
LIST = DATA / 'list_pub.json'          # 공개판 (메모·고정 티어 없음)
OUT = ROOT / 'logs' / 'daily'
SITE = 'https://kimbob0604-cmyk.github.io/beoms-dashboard/daily.html'

WIN = 20                 # 장부 창(거래일)
AX_TOP = ('hist', 'w52')
DD_REST, DD_OUT = -7.0, -15.0   # 그동안 최고 대비: 쉬는 구간 / 밀림 / 끝
EV_DAYS = 35             # 장부 종목에 잇는 일정 범위(일)
LOOK_DAYS = 10           # 결론에 올리는 일정 범위(일)
MIN_MC = 1000
THEMES = {'지주사': re.compile(r'(홀딩스|지주)$')}
STATE_NOTE = {'이어짐': '오늘도 신고가', '쉬는 구간': f'최고 대비 {DD_REST:.0f}% 안', '밀림': f'최고 대비 {DD_REST:.0f}~{DD_OUT:.0f}%',
              '끝': f'최고 대비 {DD_OUT:.0f}% 넘게 밀림'}


def trade_days(conn, d, n):
    return [r[0] for r in conn.execute(
        "SELECT DISTINCT date FROM index_daily WHERE code='KOSPI' AND date<=? ORDER BY date DESC LIMIT ?", (d, n))][::-1]


def groups_of(c, x):
    g = [x['w']] if x.get('w') else []
    g += [k for k, rx in THEMES.items() if rx.search(x.get('n') or '')]
    return g


def flow_amounts(conn, days, d, info):
    """{code: {date: 외국인+기관 순매수 억원}} — 수량 × 그날 정규장 종가"""
    out = defaultdict(dict)
    q = 'SELECT date, code, frgn, org, close FROM flow_daily WHERE date IN (%s)' % ','.join('?' * len(days))
    for dt, c, f, o, cl in conn.execute(q, days):
        if c in info and cl:
            out[c][dt] = ((f or 0) + (o or 0)) * cl / 1e8
    return out


def sector_part(info, info_prev, amt, days, nh_rows):
    d = days[-1]
    agg = defaultdict(lambda: {'amt': defaultdict(float), 'w': 0.0, 'r': 0.0, 'n': 0, 'up': 0, 'lead': None, 'nh': 0})
    nh_codes = {r['c'] for r in nh_rows}
    for c, x in info.items():
        if x.get('ch') is None or c not in info_prev:
            continue
        for g in groups_of(c, x):
            s = agg[g]
            w = info_prev[c]['mc']
            s['w'] += w; s['r'] += w * x['ch']; s['n'] += 1; s['up'] += x['ch'] > 0
            s['nh'] += c in nh_codes
            if s['lead'] is None or w > s['lead'][1]:
                s['lead'] = (x['n'], w, x['ch'], c)
            for dt, v in amt.get(c, {}).items():
                s['amt'][dt] += v
    rows = []
    for g, s in agg.items():
        if s['n'] < 4 or s['w'] < 10000:
            continue
        series = [s['amt'].get(x, 0.0) for x in days]
        today = series[-1]
        streak = 0
        for v in reversed(series):
            if v and (v > 0) == (today > 0):
                streak += 1
            else:
                break
        rows.append({'g': g, 'ret': round(s['r'] / s['w'], 2), 'n': s['n'], 'up': s['up'], 'mc': round(s['w']),
                     'amt': round(today), 'sum5': round(sum(series[-5:])), 'sum20': round(sum(series)),
                     'streak': streak * (1 if today > 0 else -1), 'nh': s['nh'], 'theme': g in THEMES,
                     'lead': {'n': s['lead'][0], 'c': s['lead'][3], 'ch': s['lead'][2]}})
    ins = sorted([r for r in rows if r['amt'] > 0], key=lambda r: -r['amt'])[:3]
    outs = sorted([r for r in rows if r['amt'] < 0], key=lambda r: r['amt'])[:3]
    used = {r['g'] for r in ins + outs}
    moves = sorted([r for r in rows if r['g'] not in used], key=lambda r: -abs(r['ret']))[:2]
    persist = sorted(rows, key=lambda r: -abs(r['sum5']))[:14]
    in6 = sorted([r for r in rows if r['amt'] > 0 and not r['theme']], key=lambda r: -r['amt'])[:6]   # 텔레그램 그림(daily_tg.py)
    out6 = sorted([r for r in rows if r['amt'] < 0 and not r['theme']], key=lambda r: r['amt'])[:6]
    return {'in': ins, 'out': outs, 'move': moves, 'persist': persist, 'all': len(rows), 'in6': in6, 'out6': out6}


def ledger_part(conn, d, info, amt, days60, nh_rows, events, tiers):
    """신고가 탭 날짜별 파일(최근 WIN 거래일)의 52주·역사적 신고가 → 종목별 장부 줄"""
    days = days60[-WIN:]
    seen = {}
    for dt in days:
        f = HIGH / f'{dt}.json'
        if not f.exists():
            continue
        for x in json.loads(f.read_text())['today']:
            if x.get('ax') not in AX_TOP or (x.get('mc') or 0) < MIN_MC:
                continue
            s = seen.setdefault(x['c'], {'first': dt, 'ax': x['ax'], 'cnt': 0})
            s['last'] = dt; s['cnt'] += 1
            if x['ax'] == 'hist':
                s['ax'] = 'hist'
    today_ax = {r['c']: r['ax'] for r in nh_rows}
    if not seen:
        return [], []
    codes = [c for c in seen if c in info]
    px = defaultdict(dict)
    q = 'SELECT code, date, close FROM price_daily WHERE date>=? AND date<? AND code IN (%s)' % ','.join('?' * len(codes))
    for c, dt, cl in conn.execute(q, (days60[0], d, *codes)):
        if cl:
            px[c][dt] = cl
    rows = []
    for c in codes:
        x, s = info[c], seen[c]
        if not x.get('p'):
            continue
        px[c][d] = x['p']
        ser = [(dt, px[c][dt]) for dt in days60 if dt in px[c]]
        since = [(dt, v) for dt, v in ser if dt >= s['first']]
        if not since:
            continue
        p0 = since[0][1]
        bdt, best = max(since, key=lambda z: z[1])
        now = x['p']
        dd = (now / best - 1) * 100
        state = '이어짐' if c in today_ax and today_ax[c] in AX_TOP else \
            '쉬는 구간' if dd >= DD_REST else '밀림' if dd >= DD_OUT else '끝'
        closes = [v for _, v in ser]
        ma60 = sum(closes[-60:]) / len(closes[-60:]) if len(closes) >= 40 else None
        f20 = sum(amt.get(c, {}).get(dt, 0.0) for dt in days)
        mc_of = lambda v: round(x['mc'] * v / now)
        gs = groups_of(c, x)
        rows.append({'c': c, 'n': x['n'], 'mk': x['mk'], 'w': x.get('w'), 'g': gs, 'mc': x['mc'], 'p': now, 'ch': x.get('ch'),
                     'ax': s['ax'], 'first': s['first'], 'last': s['last'], 'cnt': s['cnt'],
                     'mc0': mc_of(p0), 'best': mc_of(best), 'best_d': bdt,
                     'since': round((now / p0 - 1) * 100, 1), 'top': round((best / p0 - 1) * 100, 1), 'dd': round(dd, 1),
                     'state': state, 'ma60': round((now / ma60 - 1) * 100, 1) if ma60 else None, 'f20': round(f20),
                     'tier': tiers.get(c), 'ev': next_event(c, x, gs, events, d)})
    rows.sort(key=lambda r: -r['mc'])
    return [r for r in rows if r['state'] != '끝'], sorted([r for r in rows if r['state'] == '끝'], key=lambda r: r['last'], reverse=True)


def tagged(e, c, x, gs):
    tags = e.get('tags') or []
    return any(t in gs or t == x.get('n') or t == c for t in tags)


def next_event(c, x, gs, events, d):
    for e in events:
        if e['d'] > d and tagged(e, c, x, gs):
            return {'d': e['d'], 'name': e['name']}
    return None


def load_events(d):
    import daily_close as DC
    return DC.events_part(d, horizon=EV_DAYS)


def look_part(watch, events, d, judge):
    """결론 '볼 곳': 일정(LOOK_DAYS 안)에 걸린 장부 종목 → 섹터 바스켓(2종목 이상) → 개별"""
    end = (date.fromisoformat(d) + timedelta(days=LOOK_DAYS)).isoformat()
    used, groups = set(), []
    for e in events:
        if not (d < e['d'] <= end) or not e.get('tags'):
            continue
        ms = [r for r in watch if r['ev'] and r['ev']['name'] == e['name'] and r['c'] not in used]
        if ms:
            used |= {r['c'] for r in ms}
            groups.append({'kind': 'event', 'title': e['name'], 'd': e['d'], 'dday': (date.fromisoformat(e['d']) - date.fromisoformat(d)).days,
                           'items': [r['c'] for r in ms]})
    bask = defaultdict(list)
    for r in watch:
        if r['c'] not in used and r['state'] in ('이어짐', '쉬는 구간'):
            bask[(r['g'][-1] if r['g'] and r['g'][-1] in THEMES else (r['w'] or '기타'))].append(r)
    singles = []
    for g, rs in sorted(bask.items(), key=lambda kv: (-len(kv[1]), -sum(r['mc'] for r in kv[1]))):
        if len(rs) >= 2:
            groups.append({'kind': 'basket', 'title': g, 'items': [r['c'] for r in rs]})
        else:
            singles += rs
    if singles:
        groups.append({'kind': 'single', 'title': '개별', 'items': [r['c'] for r in sorted(singles, key=lambda r: -r['mc'])]})
    return groups


def auto_head(D, sec, watch):
    k, q = D['index']['KOSPI'], D['index']['KOSDAQ']
    st = defaultdict(int)
    for r in watch:
        st[r['state']] += 1
    lines = [f"코스피 {k['change_pct']:+.2f}%, 코스닥 {q['change_pct']:+.2f}%. 외국인 현물 {k['frgn']:+,.0f}억(코스피)."]
    if sec['in']:
        lines.append('돈 들어온 업종 ' + ', '.join(f"{r['g']}({r['amt']:+,}억)" for r in sec['in'])
                     + (' / 빠진 업종 ' + ', '.join(f"{r['g']}({r['amt']:+,}억)" for r in sec['out']) if sec['out'] else '') + '.')
    nh = D.get('newhigh') or {}
    top = sum(1 for r in nh.get('rows', []) if r['ax'] in AX_TOP)
    lines.append(f"신고가 {len(nh.get('rows', []))}종목(52주·역사적 {top}). 20일 장부 {len(watch)}종목: "
                 + ', '.join(f'{s} {st[s]}' for s in ('이어짐', '쉬는 구간', '밀림') if st[s]) + '.')
    return lines


def public_ipo(ipo):
    """보호예수 해제는 종목·날짜별로 합치고 주주 이름(who)은 뺀다 (공개 사이트)"""
    ipo = dict(ipo or {})
    for k in ('unlock_today', 'unlock_next'):
        m = {}
        for u in ipo.get(k) or []:
            x = m.setdefault((u['d'], u['c']), {kk: u.get(kk) for kk in ('d', 'c', 'n', 'ch', 'ret')} | {'k': [], 'val': 0.0, 'pct': 0.0, 'days': 0.0})
            x['k'].append(u['k']); x['val'] += u.get('val') or 0; x['pct'] += u.get('pct') or 0; x['days'] += u.get('days') or 0
        ipo[k] = list(m.values())
    return ipo


def with_why(rows, d):
    """nh_reason.py 가 찾은 이유를 줄마다 붙인다 (없으면 그대로)"""
    import daily_report
    why = daily_report.reasons(d)
    return [{**r, 'why': why[r['c']]} if r['c'] in why else r for r in rows]


def build(d, info=None, info_prev=None, conn=None):
    out = OUT / d.replace('-', '')[2:]
    D = json.loads((out / 'data.json').read_text())
    judge = json.loads((out / 'judge.json').read_text()) if (out / 'judge.json').exists() else {}
    own = conn is None
    if own:
        conn = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
        conn.row_factory = sqlite3.Row
    if info is None:
        sys.path.insert(0, str(ROOT))
        import daily_close as DC
        from build_naver import market_info
        info, _ = market_info(conn, d)
        info_prev, _ = market_info(conn, D['prev'])
        if not D.get('confirmed'):
            DC.regular_fix(conn, info, info_prev, d)
    days60 = trade_days(conn, d, 60)
    amt = flow_amounts(conn, days60[-WIN:], d, info)
    nh_rows = (D.get('newhigh') or {}).get('rows', [])
    events = load_events(d)
    tiers = {}
    if LIST.exists():
        tiers = {s['c']: s.get('tier') for s in json.loads(LIST.read_text()).get('stocks', [])}
    sec = sector_part(info, info_prev, amt, days60[-WIN:], nh_rows)
    watch, ended = ledger_part(conn, d, info, amt, days60, nh_rows, events, tiers)
    look = look_part(watch, events, d, judge)
    ev_out = []
    for e in events:
        ms = [r['c'] for r in watch + ended if tagged(e, r['c'], r, r['g'])]
        ev_out.append(dict(e, codes=ms, dday=(date.fromisoformat(e['d']) - date.fromisoformat(d)).days))
    idx = {}
    for k, v in D['index'].items():
        idx[k] = {kk: v.get(kk) for kk in ('close', 'change_pct', 'frgn', 'org', 'ind', 'prog', 'up', 'down', 'flat',
                                          'prev', 'open', 'high', 'low', 'path_low', 'path_high', 'path')}
    nh = D.get('newhigh') or {}
    story = json.loads((out / 'story.json').read_text()) if (out / 'story.json').exists() else {}
    story.pop('cands', None)
    hist = []                                          # 판단 기록: 앞 5거래일의 '내일 볼 것'·'어제 점검' (매일 쌓아 다음 날 판단에 씀)
    for x in trade_days(conn, D['prev'], 5)[::-1]:
        f = OUT / x.replace('-', '')[2:] / 'judge.json'
        if f.exists():
            j = json.loads(f.read_text())
            if j.get('next') or j.get('recap'):
                hist.append({'d': x, 'next': j.get('next') or [], 'recap': j.get('recap') or []})
    P = {'date': d, 'prev': D['prev'], 'next_day': market_days.next_open(d), 'built': datetime.now().isoformat(timespec='seconds'), 'confirmed': D.get('confirmed'),
         'head': judge.get('head') or auto_head(D, sec, watch), 'head_auto': not judge.get('head'),
         'judge': {k: v for k, v in judge.items() if k != 'head'},
         'index': idx, 'tv': D['tv'], 'contrib': D['contrib'], 'sectors': D['sectors'][:6] + D['sectors'][-6:],
         'sec': sec, 'look': look, 'watch': watch, 'ended': ended[:15],
         'rules': {'win': WIN, 'rest': DD_REST, 'out': DD_OUT, 'state': STATE_NOTE},
         'events': ev_out, 'headlines': D['headlines'][:12], 'movers': D['movers'], 'ipo': public_ipo(D['ipo']),
         'newhigh': {'rows': with_why(nh.get('rows', []), d), 'n_universe': nh.get('n_universe'), 'dash_n': nh.get('dash_n')},
         'story': story, 'hist': hist,
         'sources': D['sources'] + ', 테마 = 네이버 테마, 선물 = K200 선물 외국인 순매수 금액, 정기변경 = 수급 탭 계산(1배 ETF)'
                    + ', 신고가 장부 = 신고가 탭 날짜별 파일 최근 20거래일, 티어 = 공부 리스트'}
    PAGE.mkdir(parents=True, exist_ok=True)
    (PAGE / f'{d}.json').write_text(json.dumps(P, ensure_ascii=False, separators=(',', ':'), default=str), encoding='utf-8')
    ds = sorted((p.stem for p in PAGE.glob('20*.json')), reverse=True)
    (PAGE / 'dates.json').write_text(json.dumps(ds))
    (out / 'notion.md').write_text(notion(P, D, out), encoding='utf-8')
    if own:
        conn.close()
    return P


def notion(P, D, out):
    """노션 요약: 결론 5줄 안팎 + 그림 3장 + 범스보드 링크. 그림은 노션에 올릴 때 file-upload 로 바꾼다"""
    d = P['date']
    m, dd = int(d[5:7]), int(d[8:10])
    L = [f'# {m:02d}/{dd:02d} 국장 신고가', '',
         '> 판단 재료 정리, 매수·매도 권유 아님. 가격은 KRX 정규장 종가.' + ('' if P['confirmed'] else ' (KRX 확정 전 — 종목별 수급의 정규장 종가)'), '',
         '## 결론']
    L += [f'- {x}' for x in P['head'][:5]]
    L += ['', '## 볼 곳']
    names = {r['c']: r for r in P['watch']}
    for g in P['look'][:5]:
        its = [names[c] for c in g['items'] if c in names][:6]
        tag = f" (D-{g['dday']})" if g['kind'] == 'event' else ''
        L.append(f"- {g['title']}{tag}: " + ', '.join(f"{r['n']} {r['state']}" for r in its))
    j = P['judge']
    L += ['', '## 그림']
    for img, key, cap in (('01_flow.png', 'flow', '장 흐름'), ('02_drivers.png', 'drivers', '지수 기여·업종'),
                          ('03_nh52.png', 'nh', '52주·역사적 신고가 거래량 2배 이상')):
        if (out / img).exists():
            L += [f'![{cap}]({img})', f"- {j.get(key) or '(판단)'}", '']
    L += [f'범스보드 데일리 전체: {SITE}?date={d}', '']
    return '\n'.join(L)


def main():
    d = sys.argv[1] if len(sys.argv) > 1 else None
    if not d:
        ds = sorted(p.name for p in OUT.glob('[0-9]' * 6) if (p / 'data.json').exists())
        d = json.loads((OUT / ds[-1] / 'data.json').read_text())['date']
    P = build(d)
    print(PAGE / f'{d}.json', f"볼 곳 {len(P['look'])}묶음 · 장부 {len(P['watch'])} · 끝 {len(P['ended'])}")


if __name__ == '__main__':
    main()
