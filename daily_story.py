"""
장 마감 데일리 '오늘 시장 이야기' 재료 — 테마별 움직임과 원인, 외국인 현물·선물 포지션, 지수 정기변경 패시브 유입.

daily_tg.py(텔레그램)가 부른다. 숫자만 자동으로 모으고, 한 줄 판단은 judge.json 의 themes·futpos 에 사람이(또는
22:40 예약 작업이) 쓴다. 결과는 logs/daily/YYMMDD/story.json 에 남겨 다시 돌릴 때 네트워크를 덜 쓴다(--fresh 로 다시).

  python3 daily_story.py 2026-12-09          # story.json 만들고 요약 출력
  python3 daily_story.py 2026-12-09 --fresh

테마 = 네이버 테마(collect_themes.py → naver_theme). 고르는 법:
  - 오늘 종가가 있는 구성 종목 5개 이상, 평균 등락(네이버와 같은 단순 평균) × min(거래대금 배수, 3) 이 큰 순
  - 오른 쪽 2개, 내린 쪽 1개, '장중 크게 올랐다 밀림'(평균 고가 − 평균 종가 ≥ 5%p, 대금 1.3배 이상) 1개
  - 구성 종목이 절반 넘게 겹치면 점수 높은 것 하나만
  - 대표 종목 = 시총 1,000억 이상 중 그 테마 방향으로 가장 크게 움직인 3개, 각각 재료(공시·뉴스)·시장경보·장중 공시 반응
"""
import json
import re
import sqlite3
import statistics as st
import sys
import time
from datetime import date
from pathlib import Path

import daily_close as dc

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'db' / 'dashboard.db'
REBAL = ROOT / 'public' / 'data' / 'rebal.json'
MIN_N, MIN_MC = 5, 1000
MIN_TV, MIN_BIG = 3000, 5   # 테마 거래대금 합(억)·시총 1,000억 이상 구성 종목 수 — 작은 테마 잡음 거르기
FADE_GAP, FADE_TV = 5.0, 1.3
FUT_MULT = 250000            # 코스피200 선물 1계약 = 지수 × 25만 원
REBAL_DAYS = 3               # 리밸런싱 날까지 이 거래일 안이면 정기변경 칸을 넣음


def tdays(conn, d, n):
    return [r[0] for r in conn.execute(
        "SELECT DISTINCT date FROM index_daily WHERE code='KOSPI' AND date<=? ORDER BY date DESC LIMIT ?", (d, n))][::-1]


# ───────────────────────── 테마 ─────────────────────────
def theme_moves(conn, d):
    days = tdays(conn, d, 21)
    px = {}
    for r in conn.execute("""SELECT p.code, p.name, p.change_pct, p.mcap, p.trd_val, o.high, o.close
                             FROM price_daily p LEFT JOIN ohlc_daily o ON o.code = p.code AND o.date = p.date
                             WHERE p.date = ? AND p.change_pct IS NOT NULL""", (d,)):
        px[r[0]] = {'c': r[0], 'n': r[1], 'ch': r[2], 'mc': r[3], 'tv': r[4] or 0, 'hi': None}
        if r[5] and r[6] and r[2] is not None:
            base = r[6] / (1 + r[2] / 100)
            px[r[0]]['hi'] = round((r[5] / base - 1) * 100, 2)          # 장중 최고, 전일 종가 대비 %
    q = ','.join('?' * (len(days) - 1))
    tv20 = dict(conn.execute(f'SELECT code, AVG(trd_val) FROM price_daily WHERE date IN ({q}) GROUP BY code', days[:-1]))
    th, why = {}, {}
    for no, name, code, reason in conn.execute('SELECT no, name, code, reason FROM naver_theme'):
        th.setdefault((no, name), []).append(code)
        if reason:
            why[(no, code)] = reason
    rows = []
    for (no, name), codes in th.items():
        m = [px[c] for c in codes if c in px]
        if len(m) < MIN_N:
            continue
        his = [x['hi'] for x in m if x['hi'] is not None]
        a = sum(tv20.get(x['c']) or 0 for x in m)
        rows.append({'no': no, 'name': name, 'n': len(m), 'ret': round(st.mean(x['ch'] for x in m), 2),
                     'hi': round(st.mean(his), 2) if his else None, 'up': sum(x['ch'] > 0 for x in m),
                     'down': sum(x['ch'] < 0 for x in m), 'tvx': round(sum(x['tv'] for x in m) / a, 2) if a else None,
                     'tv': round(sum(x['tv'] for x in m)), 'nbig': sum((x['mc'] or 0) >= MIN_MC for x in m),
                     'codes': [x['c'] for x in m]})
    return rows, px, why


def pick_themes(rows, prefer=None):
    """prefer = judge.json themes 의 테마 이름들 — 있으면 그 테마를 그 순서로 (판단 줄을 쓴 사람이 고른 이야기)"""
    if prefer:
        by = {r['name']: r for r in rows}
        return [{**by[n], 'kind': 'up' if by[n]['ret'] >= 0 else 'down'} for n in prefer if n in by]
    rows = [r for r in rows if r['tv'] >= MIN_TV and r['nbig'] >= MIN_BIG]
    k = lambda r: min(r['tvx'] or 0, 3) * r['nbig'] ** .5  # noqa: E731
    ups = sorted([r for r in rows if r['ret'] > 0], key=lambda r: -r['ret'] * k(r))
    dns = sorted([r for r in rows if r['ret'] < 0], key=lambda r: r['ret'] * k(r))
    fades = sorted([r for r in rows if r['hi'] is not None and r['hi'] - r['ret'] >= FADE_GAP and (r['tvx'] or 0) >= FADE_TV],
                   key=lambda r: -(r['hi'] - r['ret']) * k(r))
    out = []

    def add(cands, k, kind):
        for r in cands:
            if sum(1 for x in out if x['kind'] == kind) >= k:
                return
            s = set(r['codes'])
            if any(len(s & set(x['codes'])) > .5 * min(len(s), len(x['codes'])) for x in out):
                continue
            out.append({**r, 'kind': kind})
    add(ups, 5, 'up')
    add(dns, 2, 'down')
    add(fades, 2, 'fade')
    return out


def recent_alerts(conn, code, d, days=7):
    """최근 일주일 시장경보 공시 제목(가장 최근 것 하나)"""
    r = conn.execute("""SELECT dt, title FROM kind_disc WHERE code = ? AND dt >= date(?, ?) AND dt <= ? || ' 23:59'
                        AND (title LIKE '%투자경고%' OR title LIKE '%투자위험%' OR title LIKE '%투자주의%' OR title LIKE '%단기과열%'
                             OR title LIKE '%매매거래정지%')
                        ORDER BY dt DESC LIMIT 1""", (code, d, f'-{days} day', d)).fetchone()
    return {'t': r[0][5:], 'title': r[1]} if r else None


def session_discs(conn, code, d):
    return [{'t': dt[11:16], 'title': t} for dt, t in conn.execute(
        "SELECT dt, title FROM kind_disc WHERE code = ? AND dt BETWEEN ? AND ? ORDER BY dt",
        (code, f'{d} 09:00', f'{d} 15:20'))]


def minute_react(sess, tok, code, d, hm):
    """KRX 1분봉에서 hm 시각 직전 가격과 그 뒤 최고·최저·종가 (전일 종가 대비 %는 부르는 쪽에서)"""
    from collectors import kis
    try:
        bars = kis._minute_day(sess, tok, code, d.replace('-', ''), '0900', '1530', 0.12, 'J')
    except Exception:   # noqa: BLE001
        return None
    if not bars:
        return None
    hm = hm.replace(':', '')
    before = [b for b in bars if b[0] <= hm]
    after = [b for b in bars if b[0] > hm]
    if not before or not after:
        return None
    return {'at': before[-1][1], 'max_after': max(b[1] for b in after), 'min_after': min(b[1] for b in after),
            'close': bars[-1][1], 'day_hi': max(b[1] for b in bars), 'day_hi_t': max(bars, key=lambda b: b[1])[0]}


def leaders(conn, t, px, why, d, pdv, offline, sess=None, tok=None):
    m = [px[c] for c in t['codes'] if c in px and (px[c]['mc'] or 0) >= MIN_MC]
    if t['kind'] == 'fade':
        m.sort(key=lambda x: -((x['hi'] or x['ch']) - x['ch']))
    else:
        m.sort(key=lambda x: -x['ch'] if t['kind'] == 'up' else x['ch'])
    out = []
    for x in m[:3]:
        z = {'c': x['c'], 'n': x['n'], 'ch': x['ch'], 'hi': x['hi'], 'mc': round(x['mc'] or 0),
             'alert': dc.alert_tag(conn, x['c'], d) or None, 'alert7': recent_alerts(conn, x['c'], d),
             'why': why.get((t['no'], x['c'])), 'mat': dc.material(conn, x['c'], x['n'], d, pdv, offline)}
        sd = session_discs(conn, x['c'], d)
        if sd and sess is not None:
            r = minute_react(sess, tok, x['c'], d, sd[0]['t'])
            if r:
                base = px[x['c']]
                prev = r['close'] / (1 + base['ch'] / 100)
                z['react'] = {'t': sd[0]['t'], 'title': sd[0]['title'],
                              'at': round((r['at'] / prev - 1) * 100, 1), 'close': round(base['ch'], 1),
                              'low_after': round((r['min_after'] / prev - 1) * 100, 1),
                              'high_after': round((r['max_after'] / prev - 1) * 100, 1)}
        out.append(z)
    return out


GENERIC = re.compile(r'인기 검색|검색 종목|데이터랩|마감시황|\[시황|오늘의 |상한가 종목|급등주|특징주 모음|종목 \d+선|\d+選|외국인.*순매수|기관.*순매수|코스닥.*마감|코스피.*마감|시총 .*(증발|감소)')


def theme_words(name):
    return {w for w in re.split(r'[/()·,\s]+', name) if len(w) >= 2 and w not in ('관련', '대표주', '등')}


def norm_title(t):
    return re.sub(r'[^0-9A-Za-z가-힣]', '', t)[:24]


def trigger(t, px, d, pdv, offline, k=10):
    """테마 재료: 크게 움직인 구성 종목(시총 1,000억 이상, 방향 맞는 쪽 k개)의 종목 뉴스 중 2곳 이상에 같이 걸린 기사.
    전일 15:30 ~ 오늘 15:30. 가장 많은 종목에 걸린 것 하나와 그 종목들"""
    if offline:
        return None
    sign = -1 if t['kind'] == 'down' else 1
    m = sorted([px[c] for c in t['codes'] if c in px and (px[c]['mc'] or 0) >= MIN_MC],
               key=lambda x: -sign * x['ch'])[:k]
    since, until = pdv.replace('-', '') + '1530', d.replace('-', '') + '1530'
    seen = {}
    for x in m:
        for tt, src, ti, url in dc.stock_news(x['c'], since, until, False):
            if GENERIC.search(ti):
                continue
            key = norm_title(ti)
            g = seen.setdefault(key, {'t': f'{tt[4:6]}/{tt[6:8]} {tt[8:10]}:{tt[10:12]}', 'title': ti, 'src': src,
                                      'url': url, 'who': []})
            if x['c'] not in [w['c'] for w in g['who']]:
                g['who'].append({'c': x['c'], 'n': x['n'], 'ch': x['ch']})
        time.sleep(.15)
    best = max(seen.values(), key=lambda g: (len(g['who']), sum(sign * w['ch'] for w in g['who'])), default=None)
    if not best or len(best['who']) < 2:
        return None
    mv = st.mean(sign * w['ch'] for w in best['who'])
    return best if mv >= 2 else None                   # 같이 걸린 종목들이 그 방향으로 평균 2% 넘게 움직였을 때만 재료로


def theme_path(sess, tok, t, px, d, k=5):
    """테마 장중 경로: 거래대금 상위 k종목 KRX 1분봉의 전일 종가 대비 % 평균. 30분 간격 점과 고점·저점 시각"""
    from collectors import kis
    m = sorted([px[c] for c in t['codes'] if c in px and (px[c]['mc'] or 0) >= MIN_MC],
               key=lambda x: -x['tv'] * max(abs(x['ch']), abs(x['hi'] or 0)))[:k]     # 대금 × 움직임 — 테마를 끈 종목
    series = []
    for x in m:
        try:
            bars = kis._minute_day(sess, tok, x['c'], d.replace('-', ''), '0900', '1530', 0.12, 'J')
        except Exception:   # noqa: BLE001
            continue
        if not bars:
            continue
        prev = bars[-1][1] / (1 + x['ch'] / 100)
        series.append({b[0]: (b[1] / prev - 1) * 100 for b in bars})
    if len(series) < 2:
        return None
    hms = sorted(set().union(*series))
    last = [None] * len(series)
    path = []
    for hm in hms:
        for i, sr in enumerate(series):
            if hm in sr:
                last[i] = sr[hm]
        v = [x for x in last if x is not None]
        if len(v) == len(series):
            path.append((hm, sum(v) / len(v)))
    if not path:
        return None
    hi = max(path, key=lambda p: p[1]); lo = min(path, key=lambda p: p[1])
    pick = lambda hm: next((round(v, 1) for h, v in path if h >= hm), None)  # noqa: E731
    return {'names': [x['n'] for x in m], 'open': round(path[0][1], 1), 'hi': [hi[0], round(hi[1], 1)],
            'lo': [lo[0], round(lo[1], 1)], 'close': round(path[-1][1], 1),
            'pts': [[hm, pick(hm)] for hm in ('0905', '1000', '1100', '1200', '1300', '1400', '1500', '1530')]}


# ───────────────────────── 장후 공시 ─────────────────────────
AFTER_KEYS = ('해지', '해제', '기술이전', '기술수출', '임상', '품목허가', '유상증자', '전환사채', '감자', '합병', '분할',
              '최대주주', '횡령', '배임', '소송', '거래정지', '공급계약', '자기주식', '공개매수')


def after_hours(conn, d, px, sess=None, tok=None, mc_min=3000, k=4):
    """장 마감 뒤(DART 받은 시각 15:30 이후) 나온 큰 공시 — 시총 mc_min 억 이상, 핵심어 있는 것. 시간외(KRX 단일가 ~18:00)
    움직임을 1분봉 마지막 값으로"""
    from collectors import kis
    rows = conn.execute("""SELECT code, name, title, fetched_at FROM dart_filing
                           WHERE date = ? AND fetched_at >= ? ORDER BY fetched_at""", (d, f'{d}T15:30')).fetchall()
    out, seen = [], set()
    for c, n, title, fa in rows:
        if c in seen or c not in px or (px[c]['mc'] or 0) < mc_min or not any(w in title for w in AFTER_KEYS):
            continue
        seen.add(c)
        z = {'c': c, 'n': n or px[c]['n'], 'title': title, 'got': fa[11:16], 'ch': px[c]['ch'], 'mc': round(px[c]['mc'])}
        if sess is not None:
            try:
                bars = kis._minute_day(sess, tok, c, d.replace('-', ''), '1530', '1800', 0.12, 'J')
                cl = [b for b in bars if b[0] <= '1530']
                aft = [b for b in bars if b[0] > '1600']
                if cl and aft:
                    z['ah'] = round((aft[-1][1] / cl[-1][1] - 1) * 100, 1)       # 정규장 종가 대비 시간외 마지막
            except Exception:   # noqa: BLE001
                pass
        out.append(z)
    out.sort(key=lambda z: -(abs(z.get('ah') or 0) * 10 + (z['mc'] or 0) / 1e5))
    return out[:k]


# ───────────────────────── 외국인 포지션 ─────────────────────────
def futpos(conn, d):
    days = tdays(conn, d, 5)
    q = ','.join('?' * len(days))
    spot = dict(conn.execute(f"SELECT date, frgn FROM index_daily WHERE code='KOSPI' AND date IN ({q})", days))
    kq = dict(conn.execute(f"SELECT date, frgn FROM index_daily WHERE code='KOSDAQ' AND date IN ({q})", days))
    fut = {r[0]: (r[1], r[2]) for r in conn.execute(
        f"SELECT date, frgn, close FROM index_daily WHERE code='FUT' AND date IN ({q})", days)}
    prog = dict(conn.execute(f"SELECT date, prog FROM index_daily WHERE code='KOSPI' AND date IN ({q})", days))
    rows = []
    for x in days:
        c, cl = fut.get(x, (None, None))
        # 네이버 선물 순매수는 억원이다 (거래소 금액 통계와 11/25~12/28 거의 매일 같은 값, 2026-12-30 확인. 전에는 계약으로 잘못 읽어 금액이 두 배였다)
        rows.append({'d': x, 'spot': spot.get(x), 'kq': kq.get(x), 'fut': round(c * 1e8 / (cl * FUT_MULT)) if c is not None and cl else None,
                     'fut_eok': round(c) if c is not None else None, 'prog': prog.get(x)})
    t = rows[-1]
    s, f = t['spot'] or 0, t['fut_eok'] or 0
    if abs(f) < 1500:
        tilt = '선물은 거의 안 움직임 — 방향 베팅보다 현물 비중 조절' if abs(s) >= 3000 else '현물·선물 모두 작음 — 관망'
    elif s < 0 and f < 0:
        tilt = '현물·선물 같이 매도 — 하락 쪽'
    elif s > 0 and f > 0:
        tilt = '현물·선물 같이 매수 — 상승 쪽'
    elif s < 0 < f:
        tilt = '현물 팔고 선물 삼 — 헤지·차익 성격'
    else:
        tilt = '현물 사고 선물 팖 — 헤지 성격'
    s5 = sum(r['spot'] or 0 for r in rows)
    f5 = sum(r['fut_eok'] or 0 for r in rows)
    if abs(f5) < 3000:
        tilt5 = '5일로 봐도 선물 방향은 비어 있음'
    elif (s5 < 0) == (f5 < 0):
        tilt5 = f"5일 현물·선물 같은 방향({'매도' if s5 < 0 else '매수'}) — 방향 베팅 쪽"
    else:
        tilt5 = f"5일로는 현물 {'매도' if s5 < 0 else '매수'}·선물 {'매수' if f5 > 0 else '매도'} — 헤지·차익 성격"
    return {'rows': rows, 'tilt': tilt, 'tilt5': tilt5,
            'sum5': {'spot': sum(r['spot'] or 0 for r in rows), 'fut': sum(r['fut'] or 0 for r in rows),
                     'fut_eok': f5}}


# ───────────────────────── 정기변경 ─────────────────────────
def rebal(conn, d):
    if not REBAL.exists():
        return None
    R = json.loads(REBAL.read_text(encoding='utf-8'))
    ev = R.get('event') or {}
    rb = ev.get('rebalance')
    if not rb or rb < d:
        return None
    left = conn.execute("SELECT COUNT(DISTINCT date) FROM index_daily WHERE code='KOSPI' AND date > ? AND date <= ?",
                        (d, rb)).fetchone()[0]
    future = (date.fromisoformat(rb) - date.fromisoformat(d)).days
    if future > 7 or (left and left > REBAL_DAYS):
        return None
    chk = [r['err'] for r in (R.get('check') or {}).get('rows', []) if r.get('err') is not None]
    out = {'title': ev.get('title'), 'rebalance': rb, 'err': round(max(abs(x) for x in chk), 1) if chk else None, 'effective': ev.get('effective'), 'basis': R.get('basis'), 'idx': []}
    for k in ('K200', 'KQ150'):
        I = R['idx'].get(k)
        if not I:
            continue
        A = I['aum']['etf1']                                         # 1배 ETF (신한식 기본값, 수급 탭과 같음)
        rN = [x['w'] * I['denom'] if x.get('w') is not None else None for x in I['new']]
        wO = [o['w'] if o.get('w') is not None else None for o in I['out']]
        dn = 1 + sum(v or 0 for v in rN) - sum(v or 0 for v in wO)
        new = []
        for x, r in zip(I['new'], rN):
            amt = A * r / dn if r is not None else None
            new.append({'c': x['c'], 'n': x['n'], 'amt': round(amt) if amt else None,
                        'pe': round(amt / x['tv20'], 2) if amt and x.get('tv20') else None})
        out_ = []
        for o, w in zip(I['out'], wO):
            amt = A * w / dn if w is not None else None
            out_.append({'c': o['c'], 'n': o['n'], 'amt': round(amt) if amt else None,
                         'pe': round(amt / o['tv20'], 2) if amt and o.get('tv20') else None})
        new.sort(key=lambda z: -(z['amt'] or 0)); out_.sort(key=lambda z: -(z['amt'] or 0))
        out['idx'].append({'k': k, 'name': I['name'], 'aum': round(A), 'aum_date': I['aum'].get('date'),
                           'aum_more': {x: round(I['aum'].get(x) or 0) for x in ('tr', 'act', 'lev')},
                           'new_sum': sum(z['amt'] or 0 for z in new), 'out_sum': sum(z['amt'] or 0 for z in out_),
                           'new': new, 'out': out_})
    return out


# ───────────────────────── 묶기 ─────────────────────────
def build(d, fresh=False, offline=False, prefer=None):
    out = ROOT / 'logs' / 'daily' / date.fromisoformat(d).strftime('%y%m%d')
    path = out / 'story.json'
    if path.exists() and not fresh:
        return json.loads(path.read_text(encoding='utf-8'))
    conn = sqlite3.connect(DB)
    pdv = tdays(conn, d, 2)[0]
    rows, px, why = theme_moves(conn, d)
    picks = pick_themes(rows, prefer)
    S0 = {'cands': [{k: r[k] for k in ('name', 'n', 'nbig', 'ret', 'hi', 'tvx', 'tv')}
                    for r in sorted([r for r in rows if r['tv'] >= MIN_TV and r['nbig'] >= MIN_BIG],
                                    key=lambda r: -abs(r['ret']) * min(r['tvx'] or 0, 3) * r['nbig'] ** .5)[:15]]}
    sess = tok = None
    if not offline:
        try:
            import requests
            import config  # noqa: F401
            from collectors import kis
            sess = requests.Session()
            tok = kis.token(sess)
        except Exception:   # noqa: BLE001
            sess = None
    kept, cap = [], {'up': 2, 'down': 1, 'fade': 1}
    for t in picks:
        if sum(u['kind'] == t['kind'] for u in kept) >= cap.get(t['kind'], 9) and not prefer:
            continue
        t['lead'] = leaders(conn, t, px, why, d, pdv, offline, sess, tok)
        if any(len({z['c'] for z in t['lead']} & {z['c'] for z in u['lead']}) >= 2
               or any(w in u['name'] for w in theme_words(t['name'])) or any(w in t['name'] for w in theme_words(u['name']))
               for u in kept):
            continue                                       # 대표 종목이 같은 테마(로봇 산업용·휴머노이드)는 하나만
        t['trigger'] = trigger(t, px, d, pdv, offline)
        t['path'] = theme_path(sess, tok, t, px, d) if sess is not None else None
        t['alerts'] = sum(1 for c in t['codes'] if recent_alerts(conn, c, d))
        t.pop('codes', None)
        kept.append(t)
    picks = kept
    after = after_hours(conn, d, px, sess, tok)
    byname = {r['name']: r for r in rows}
    for z in after[:2]:                                   # 장후 공시 종목이 속한 테마(가장 돈 많은 것)의 오늘 모양 — 내일 같이 흔들릴 묶음
        ths = [n for (n,) in conn.execute('SELECT name FROM naver_theme WHERE code = ?', (z['c'],)) if n in byname]
        if ths:
            r = max((byname[n] for n in ths), key=lambda r: r['tv'])
            z['theme'] = {'name': r['name'], 'n': r['n'], 'ret': r['ret'], 'hi': r['hi'],
                          'path': theme_path(sess, tok, r, px, d) if sess is not None else None}
    S = {'date': d, 'themes': picks, **S0, 'after': after, 'futpos': futpos(conn, d), 'rebal': rebal(conn, d),
         'theme_asof': conn.execute('SELECT MAX(updated) FROM naver_theme').fetchone()[0]}
    out.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(S, ensure_ascii=False, indent=1), encoding='utf-8')
    return S


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    S = build(args[0], fresh='--fresh' in sys.argv, offline='--offline' in sys.argv)
    for t in S['themes']:
        f2 = lambda v: '-' if v is None else f'{v:+.2f}%'   # noqa: E731  장중 고가가 빈 테마(12/10 지주사)도 있다
        print(f"[{t['kind']}] {t['name']} {f2(t['ret'])} 장중 {f2(t.get('hi'))} 대금 {t['tvx']}배 ({t['n']}종목) 경보 {t.get('alerts')}")
        print('    재료', json.dumps(t.get('trigger'), ensure_ascii=False)[:300])
        print('    경로', json.dumps(t.get('path'), ensure_ascii=False)[:300])
        for z in t['lead']:
            print('   ', z['n'], z['ch'], z['hi'], z.get('alert'), z.get('alert7'), z.get('react'),
                  [(m['kind'], m['t'], m['title'][:30]) for m in z['mat'][:2]], (z.get('why') or '')[:40])
    print('장후', json.dumps(S.get('after'), ensure_ascii=False)[:600])
    print(json.dumps(S['futpos'], ensure_ascii=False)[:600])
    if S['rebal']:
        for I in S['rebal']['idx']:
            print(I['name'], I['aum'], I['new_sum'], [(z['n'], z['amt'], z['pe']) for z in I['new'][:5]],
                  [(z['n'], z['amt'], z['pe']) for z in I['out'][:3]])


if __name__ == '__main__':
    main()
