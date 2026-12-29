"""장 마감 데일리 — 'M/D 국장 신고가' 새 양식(2026-12-08 사용자 요청)의 숫자·그림 묶음.

  python3 daily_close.py                      # 가장 최근 거래일
  python3 daily_close.py 2026-12-08
  python3 daily_close.py 2026-12-08 --offline # 네이버 뉴스·일봉을 받지 않고 DB 만 (거래량 대신 거래대금 배수)

순서는 노션 본문과 같다.
  1 오늘 장 흐름 복기       01_flow.png (코스피·코스닥 분봉 경로 + 코스피 투자자 누적 순매수)
                            02_drivers.png (코스피 기여 상·하위 종목, 업종 등락 상·하위)
  2 뉴스 → 주가 반응        큰 변동 종목 × 그날 뉴스·공시, 시장 헤드라인, IPO(최근 상장·해제 당일·다가오는 해제)
  3 남은 이벤트 시나리오    daily_events.json(위클리 일정·시나리오를 옮겨 적음) + 자동(동시만기·정기변경·IPO 일정)
  4 52주·역사적 신고가      목록 + 뉴스, 거래량이 20일 평균의 VOL_X 배 이상이면 03_nh52.png 일봉
  5 60일 신고가(120일 포함) 목록 + 뉴스, 같은 조건으로 04_nh60.png
  범스보드 캡처(상시 8765, 밝은 화면) 05_map(업종 지도)·08_flowmap(수급 지도)은 1절, 06_nhcount(신고가 개수 추이)·
                            07_nhsector(섹터 동반·업종 상대강도)는 4절. 범스보드가 안 떠 있거나 --no-snap 이면 빠진다.
출력: logs/daily/YYMMDD/ — data.json, draft.md(노션 초안, 판단 줄은 '(판단)' 자리), PNG(메타데이터 없음)

가격: KRX 확정(다음 날 07:10) 전에는 price_daily 가 네이버 통합 시세(NXT 포함)라, 종목별 수급의 정규장 종가
(flow_daily.close)로 다시 맞춘다(regular_fix). 범스보드 저녁 실행은 가격(21:55)이 수급(22:03)보다 먼저 돌아 12/8 은
550종목이 통합 시세로 남았다.

원천: db/dashboard.db(KRX 종가·시총·거래대금, 지수 분봉·투자자, KIND 공시, 리서치), public/data/high/<날짜>.json
(신고가 판정 = newhigh.py, 종가·시총 1,000억 이상), 네이버 금융(종목 뉴스·주요 뉴스·일봉 OHLCV, 통합 시세),
~/Beom's IPO/public/data/ipo.json(상장·해제 일정), rebal_event.json(정기변경).
판단 재료일 뿐 매수·매도 권유가 아니다.
"""
import argparse
import json
import re
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import requests  # noqa: E402
from matplotlib.gridspec import GridSpec, GridSpecFromSubplotSpec  # noqa: E402

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'db' / 'dashboard.db'
HIGH = ROOT / 'public' / 'data' / 'high'
IPO = Path.home() / "Beom's IPO" / 'public' / 'data' / 'ipo.json'
REBAL = ROOT / 'rebal_event.json'
EVENTS = ROOT / 'daily_events.json'
OUT = ROOT / 'logs' / 'daily'

MIN_MC = 1000          # 억원 — 신고가·변동 종목 모두 시총 1,000억 이상
VOL_X = 2.0            # 거래량이 직전 20일 평균의 몇 배 이상이면 차트
MAX_CHARTS = 9         # 섹션당 차트 수 (3×3)
MOVER_PCT = 10.0       # 뉴스 매핑할 큰 변동 기준(±%)
MOVER_MAX = 12
BIG_N = 30             # 시총 상위 N 가운데 ±BIG_PCT 넘은 종목도 매핑
BIG_PCT = 4.0
UNLOCK_MIN_VAL = 30.0  # 다가오는 해제: 지금 주가로 30억 이상 또는 상장주식 2% 이상
UNLOCK_MIN_PCT = 0.02
ROUTINE = ('임원ㆍ주요주주', '임원·주요주주', '주식등의대량보유', '대량보유상황', '최대주주등소유주식변동',
           '기업설명회', '증권발행실적보고서', '투자설명서', '주주총회소집', '[기재정정]', '가격제한폭', '변경상장',
           '전환가액의조정', '추가상장', '주식선물', '공매도')
ALERTS = ('투자위험', '투자경고', '투자주의', '단기과열', '소수계좌', '매매거래정지')   # 시장경보 — 재료가 아니라 꼬리표
HOT = ('특징주', '상한가', '하한가', '급등', '급락', '강세', '약세', '신고가', '껑충', '들썩')
ALIAS = {'삼성에스디에스': ('삼성SDS',), 'LG에너지솔루션': ('LG엔솔',), 'SK하이닉스': ('하이닉스', '닉스'),
         '삼성전자': ('삼전',), 'POSCO홀딩스': ('포스코홀딩스',), '한국항공우주': ('KAI',), 'HD현대일렉트릭': ('HD현대일렉',)}
MARKET_WORDS = ('코스피', '코스닥', '증시', '외국인', '환율', '반도체', '마감', '금리', '연준', 'FOMC', '공매도', '지수')

UP, DN = '#C0392B', '#2E5EAA'                         # 한국식: 빨강 상승·매수, 파랑 하락·매도
C1, C2, C3, GREY = '#900000', '#B86B7F', '#84888B', '#BFBFBF'   # KUVIC 순서
UA = {'User-Agent': 'Mozilla/5.0'}


# ───────────────────────── 공통 ─────────────────────────
def style():
    from matplotlib import font_manager
    for f in Path.home().joinpath('Library/Fonts').glob('Pretendard-*.otf'):
        font_manager.fontManager.addfont(str(f))
    plt.rcParams.update({
        'font.family': 'Pretendard', 'axes.unicode_minus': True, 'font.size': 10,
        'axes.spines.top': False, 'axes.spines.right': False, 'axes.edgecolor': '#000000', 'axes.linewidth': .8,
        'axes.grid': False, 'xtick.color': '#222222', 'ytick.color': '#222222', 'xtick.major.size': 3,
        'ytick.major.size': 3, 'legend.frameon': False, 'axes.titleweight': 'bold', 'axes.titlesize': 11.5,
        'axes.titlelocation': 'left', 'figure.facecolor': 'white', 'savefig.facecolor': 'white'})


def save(fig, path):
    fig.savefig(path, dpi=170, bbox_inches='tight', pad_inches=.15, metadata={'Software': None})
    plt.close(fig)


def source(fig, text):
    fig.text(.995, .005, f'Source : {text}', ha='right', va='bottom', fontsize=8, color='#555555')


def eok(v):
    """억 단위 숫자 → '1.05조' / '2,850억'"""
    if v is None:
        return '-'
    s = '+' if v > 0 else ('−' if v < 0 else '')
    a = abs(v)
    return f'{s}{a / 10000:.2f}조' if a >= 10000 else f'{s}{a:,.0f}억'


def sg(v, d=1):
    return f'{v:+,.{d}f}'.replace('-', '−')


def pct(v, d=1):
    return '-' if v is None else f'{v:+.{d}f}%'.replace('-', '−')


def mcap(v):
    if v is None:
        return '-'
    return f'{v / 10000:.1f}조' if v >= 10000 else f'{v:,.0f}억'


def md(d):
    return f'{int(d[5:7])}/{int(d[8:10])}'


def wd(d):
    return '월화수목금토일'[date.fromisoformat(d).weekday()]


def get(url, params=None, timeout=8):
    for i in range(2):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=timeout)
            if r.status_code == 200:
                return r
        except requests.RequestException:
            pass
        time.sleep(.5 + i)
    return None


def is_common(code, name):
    if not re.fullmatch(r'\d{5}0|\d{4}[0-9A-Z]0', code or ''):
        return False
    return not (re.search(r'스팩|리츠$', name or '') or re.search(r'우[A-C]?$|\(전환\)$', name or ''))


# ───────────────────────── 1. 장 흐름 ─────────────────────────
def trade_days(conn, d, n=25):
    return [r[0] for r in conn.execute(
        "SELECT DISTINCT date FROM index_daily WHERE code='KOSPI' AND date<=? ORDER BY date DESC LIMIT ?", (d, n))][::-1]


def flow_part(conn, d, pdv):
    idx = {}
    for code in ('KOSPI', 'KOSDAQ', 'FUT'):
        r = conn.execute('SELECT * FROM index_daily WHERE date=? AND code=?', (d, code)).fetchone()
        p = conn.execute('SELECT close FROM index_daily WHERE date=? AND code=?', (pdv, code)).fetchone()
        o = conn.execute('SELECT open, high, low FROM index_ohlc WHERE date=? AND code=?', (d, code)).fetchone()
        if not r:
            continue
        x = dict(r)
        x['prev'] = p[0] if p else None
        if o:
            x.update(open=o[0], high=o[1], low=o[2])
        mins = conn.execute('SELECT t, price FROM index_minute WHERE date=? AND code=? AND price IS NOT NULL ORDER BY t',
                            (d, code)).fetchall()
        x['path'] = [(t, round((pr / x['prev'] - 1) * 100, 3)) for t, pr in mins] if x['prev'] else []
        if x['path']:
            lo = min(x['path'], key=lambda z: z[1]); hi = max(x['path'], key=lambda z: z[1])
            x['path_low'], x['path_high'] = lo, hi
        snaps = conn.execute('SELECT t, frgn, org, ind, prog FROM index_snap WHERE date=? AND code=? ORDER BY t',
                             (d, code)).fetchall()
        x['snap'] = [s for s in snaps if any(v for v in s[1:4])]
        idx[code] = x
    # 거래대금(억): 시장별 합계와 직전 20일 평균
    tv = {}
    days = trade_days(conn, d, 21)
    for mk in ('KOSPI', 'KOSDAQ'):
        rows = dict(conn.execute('SELECT date, SUM(trd_val) FROM price_daily WHERE market=? AND date IN (%s) GROUP BY date'
                                 % ','.join('?' * len(days)), (mk, *days)).fetchall())
        prev = [rows[x] for x in days[:-1] if rows.get(x)]
        tv[mk] = {'today': rows.get(d), 'avg20': sum(prev) / len(prev) if prev else None}
    return idx, tv


def drivers(info, info_prev, kospi_prev_close):
    """코스피 기여(pt, 시총가중 추정)와 업종 시총가중 등락"""
    ks = [(c, x) for c, x in info.items() if x['mk'] == 'KOSPI' and x.get('ch') is not None and c in info_prev]
    tot = sum(info_prev[c]['mc'] for c, _ in ks)
    contrib = sorted(({'c': c, 'n': x['n'], 'ch': x['ch'], 'mc': x['mc'],
                       'pt': info_prev[c]['mc'] / tot * x['ch'] / 100 * kospi_prev_close} for c, x in ks),
                     key=lambda z: -z['pt'])
    sec = {}
    for c, x in info.items():
        if x.get('ch') is None or not x.get('w') or c not in info_prev:
            continue
        s = sec.setdefault(x['w'], {'w': 0.0, 'r': 0.0, 'n': 0, 'up': 0, 'lead': None})
        w = info_prev[c]['mc']
        s['w'] += w; s['r'] += w * x['ch']; s['n'] += 1; s['up'] += x['ch'] > 0
        if s['lead'] is None or w > s['lead'][1]:
            s['lead'] = (x['n'], w, x['ch'])
    secs = [{'name': k, 'ret': v['r'] / v['w'], 'n': v['n'], 'up': v['up'], 'mc': v['w'],
             'lead': {'n': v['lead'][0], 'ch': v['lead'][2]}}
            for k, v in sec.items() if v['n'] >= 4 and v['w'] >= 10000]       # 4종목·1조 이상 업종만
    secs.sort(key=lambda z: -z['ret'])
    return contrib, secs


def chart_flow(idx, d, path):
    ks, kq = idx.get('KOSPI'), idx.get('KOSDAQ')
    fig = plt.figure(figsize=(10.5, 6.4))
    gs = GridSpec(2, 1, height_ratios=[3, 2], hspace=.32)
    ax = fig.add_subplot(gs[0]); bx = fig.add_subplot(gs[1], sharex=ax)

    def xm(t):
        h, m = map(int, t.split(':'))
        return (h - 9) * 60 + m

    for x, col, nm in ((ks, C1, '코스피'), (kq, C3, '코스닥')):
        if not x or not x['path']:
            continue
        xs = [xm(t) for t, _ in x['path']]; ys = [v for _, v in x['path']]
        ax.plot(xs, ys, color=col, lw=1.6, label=nm)
        ax.annotate(f"{nm} {x['close']:,.2f}  {pct(x['change_pct'], 2)}", (xs[-1], ys[-1]), xytext=(6, 0),
                    textcoords='offset points', va='center', fontsize=9.5, color=col, fontweight='bold')
    ax.axhline(0, color=GREY, lw=.8)
    if ks and ks.get('path_low'):
        t, v = ks['path_low']
        ax.plot([xm(t)], [v], 'o', color=C1, ms=3.5)
        ax.annotate(f'코스피 저점 {t} {pct(v, 2)}', (xm(t), v), xytext=(8, -2), textcoords='offset points',
                    ha='left', va='center', fontsize=8.5, color='#333333')
    ax.set_title(f"{md(d)}({wd(d)}) 코스피·코스닥 분봉 — 전일 종가 대비")
    ax.legend(loc='upper left', ncol=2, fontsize=9, bbox_to_anchor=(0, 1.0))
    ax.text(1.0, 1.02, '단위: %', transform=ax.transAxes, ha='right', fontsize=8.5, color='#555555')
    plt.setp(ax.get_xticklabels(), visible=False)

    if ks and ks['snap']:
        live = [s for s in ks['snap'] if s[0] < '15:30']          # 장중 추정
        fin = ks['snap'][-1] if ks['snap'][-1][0] >= '15:30' else None   # 장 마감 집계(점)
        xs = [xm(s[0]) for s in live]
        for k, col, nm in ((1, C1, '외국인'), (2, C2, '기관'), (3, C3, '개인')):
            ys = [s[k] or 0 for s in live]
            bx.step(xs, ys, where='post', color=col, lw=1.5, label=nm)
            lx, ly = (xm(fin[0]), fin[k] or 0) if fin else (xs[-1], ys[-1])
            if fin:
                bx.plot([lx], [ly], 'o', color=col, ms=4)
            bx.annotate(eok(ly), (lx, ly), xytext=(6, 0), textcoords='offset points', va='center',
                        fontsize=9, color=col, fontweight='bold')
        bx.axhline(0, color=GREY, lw=.8)
        bx.legend(loc='upper left', ncol=3, fontsize=9, bbox_to_anchor=(0, 1.08))
        bx.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f'{v:,.0f}'.replace('-', '−')))
    bx.set_title('코스피 투자자 누적 순매수 — 선은 장중 추정, 점은 마감 집계', pad=16)
    bx.text(1.0, 1.1, '단위: 억원', transform=bx.transAxes, ha='right', fontsize=8.5, color='#555555')
    ticks = [0, 60, 120, 180, 240, 300, 360, 390]
    bx.set_xticks(ticks); bx.set_xticklabels(['09:00', '10:00', '11:00', '12:00', '13:00', '14:00', '15:00', '15:30'])
    bx.set_xlim(0, 430)
    source(fig, '범스보드 장중 수집(지수 분봉, 투자자별 장중 추정·마감 집계)')
    save(fig, path)


def lims(ax, vals):
    lo, hi = min(vals + [0]), max(vals + [0])
    span = (hi - lo) or 1
    ax.set_xlim(lo - span * .22 if lo < 0 else -span * .04, hi + span * .22 if hi > 0 else span * .04)


def chart_drivers(contrib, secs, d, path):
    fig, (a, b) = plt.subplots(1, 2, figsize=(11, 5.4), gridspec_kw={'wspace': .55})
    top = contrib[:6] + contrib[-6:][::-1] if len(contrib) > 12 else contrib
    top = sorted(top, key=lambda z: z['pt'])
    a.barh(range(len(top)), [z['pt'] for z in top], color=[UP if z['pt'] > 0 else DN for z in top], height=.62)
    a.set_yticks(range(len(top))); a.set_yticklabels([f"{z['n']} {pct(z['ch'])}" for z in top], fontsize=9)
    for i, z in enumerate(top):
        a.text(z['pt'], i, f" {sg(z['pt'])} ", va='center', ha='left' if z['pt'] > 0 else 'right', fontsize=8.5)
    a.axvline(0, color='#000000', lw=.8)
    lims(a, [z['pt'] for z in top])
    a.set_title('코스피 기여 상·하위 6')
    a.text(1.0, 1.02, '단위: pt(시총가중 추정)', transform=a.transAxes, ha='right', fontsize=8.5, color='#555555')

    s = secs[:6] + secs[-6:] if len(secs) > 12 else secs
    s = sorted(s, key=lambda z: z['ret'])
    b.barh(range(len(s)), [z['ret'] for z in s], color=[UP if z['ret'] > 0 else DN for z in s], height=.62)
    b.set_yticks(range(len(s))); b.set_yticklabels([z['name'] for z in s], fontsize=9)
    for i, z in enumerate(s):
        b.text(z['ret'], i, f" {pct(z['ret'])} ", va='center', ha='left' if z['ret'] > 0 else 'right', fontsize=8.5)
    b.axvline(0, color='#000000', lw=.8)
    lims(b, [z['ret'] for z in s])
    b.set_title('업종 등락 상·하위 6')
    b.text(1.0, 1.02, '단위: %, 시총가중 · 4종목·1조 이상 업종', transform=b.transAxes, ha='right', fontsize=8.5,
           color='#555555')
    source(fig, 'KRX 종가·시총(범스보드), 업종 = 네이버 업종')
    save(fig, path)


# ───────────────────────── 2. 뉴스 ─────────────────────────
THEME_RE = re.compile(r'특징주|핫종목|급등주|테마')


def stock_news(code, since, until, offline):
    """since~until(YYYYMMDDHHMM) 사이 네이버 종목 뉴스 제목 [(시각, 언론사, 제목, url)]"""
    if offline:
        return []
    r = get(f'https://m.stock.naver.com/api/news/stock/{code}', {'pageSize': 20, 'page': 1})
    out = []
    try:
        for g in r.json() if r else []:
            for it in g.get('items') or []:
                t = it.get('datetime') or ''
                if since <= t <= until:
                    out.append((t, it.get('officeName'), clean(it.get('titleFull') or it.get('title')),
                                it.get('mobileNewsUrl')))
    except ValueError:
        return []
    out.sort(reverse=True)
    return out


def clean(t):
    t = re.sub(r'<[^>]+>', '', t or '')
    return t.replace('&quot;', '"').replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>').replace('&#39;', "'").strip()


def main_news(d, offline):
    if offline:
        return []
    ymd = d.replace('-', '')
    out, seen = [], set()
    for page in (1, 2, 3, 4, 5):
        r = get('https://m.stock.naver.com/api/news/list', {'category': 'mainnews', 'pageSize': 30, 'page': page})
        try:
            rows = r.json() if r else []
        except ValueError:
            rows = []
        for it in rows:
            dt = it.get('dt') or ''
            if dt[:8] == ymd and it.get('tit') not in seen:
                seen.add(it.get('tit'))
                out.append({'t': f'{dt[8:10]}:{dt[10:12]}', 'src': it.get('ohnm'), 'title': clean(it.get('tit')),
                            'url': f"https://n.news.naver.com/mnews/article/{it.get('oid')}/{it.get('aid')}"})
        if rows and (rows[-1].get('dt') or '')[:8] < ymd:
            break
    key = [h for h in out if any(w in h['title'] for w in MARKET_WORDS)]
    key.sort(key=lambda z: z['t'])
    return key or out[:6]


def disclosures(conn, code, since_dt, until_dt):
    rows = conn.execute('SELECT dt, title FROM kind_disc WHERE code=? AND dt>=? AND dt<=? ORDER BY dt DESC',
                        (code, since_dt, until_dt)).fetchall()
    return [(dt, t) for dt, t in rows if not any(w in t for w in ROUTINE + ALERTS)]


def alert_tag(conn, code, d):
    """그날 시장경보 공시 → '투자경고 예고' 같은 짧은 꼬리표"""
    best = None                                  # 가장 무거운 것 하나만 (지정 > 예고, 위험 > 경고 > 주의 > 단기과열)
    for (t,) in conn.execute('SELECT title FROM kind_disc WHERE code=? AND dt>=? AND dt<=?', (code, f'{d} 00:00', f'{d} 23:59')):
        for i, w in enumerate(ALERTS[:4]):
            if w in t:
                k = (i * 2 + ('예고' in t), w + (' 예고' if '예고' in t else ''))
                best = min(best, k) if best else k
    return best[1] if best else ''


def research(conn, code, d):
    rows = conn.execute('SELECT broker, title, opinion, goal FROM research WHERE code=? AND date=?', (code, d))
    # 열 이름으로 묶는다: daily_story.py 는 row_factory 없이 부르므로 dict(r) 로는 깨진다 (12/10 리포트 있는 주도주에서)
    return [dict(zip(('broker', 'title', 'opinion', 'goal'), tuple(r))) for r in rows]


def material(conn, code, name, d, pdv, offline):
    """그 종목의 그날 재료: 공시 > 리포트 > 뉴스(이름이 제목에 있는 것 먼저)"""
    since, until = pdv.replace('-', '') + '1530', d.replace('-', '') + '2359'
    disc = disclosures(conn, code, f'{pdv} 15:30', f'{d} 15:30')       # 주가에 반영될 수 있었던 공시만 (전일 장후~오늘 장 마감)
    after = disclosures(conn, code, f'{d} 15:31', f'{d} 23:59')       # 오늘 장후 공시는 내일 재료로 따로
    rep = research(conn, code, d)
    news = stock_news(code, since, until, offline)
    end_day = d.replace('-', '') + '1800'
    names = {name, name.replace(' ', ''), *ALIAS.get(name, ())}

    def score(z):
        own = any(n in z[2] for n in names)
        return ((3 if own else 0) + (1 if own and any(w in z[2] for w in HOT) else 0)
                + (1 if z[0] <= end_day else 0) + int(z[0][8:12] or 0) / 1e4)
    news.sort(key=lambda z: -score(z))
    own = [z for z in news if any(n in z[2] for n in names)]      # 제목에 종목명이 없는 시황 기사는 재료로 안 씀
    # 다만 종목명 기사가 없으면 [특징주]·[핫종목] 같은 테마 기사는 쓴다 (12/8 이글루 = '보안·시스템통합주 … 강세')
    theme = [(t, f'{src}·테마', ti, u) for t, src, ti, u in news if THEME_RE.search(ti)]
    news = own or theme
    items = []
    for dt, t in disc[:2]:
        items.append({'kind': '공시', 't': dt[5:], 'title': t})
    for r in rep[:1]:
        g = f", 목표 {r['goal']:,.0f}원" if r.get('goal') else ''
        items.append({'kind': '리포트', 't': '', 'title': f"{r['broker']} '{r['title']}'{g}"})
    for t, src, title, url in news[:2]:
        items.append({'kind': '뉴스', 't': f'{t[4:6]}/{t[6:8]} {t[8:10]}:{t[10:12]}', 'title': title, 'src': src, 'url': url})
    for dt, t in after[:1]:
        items.append({'kind': '장후 공시', 't': dt[11:], 'title': t})
    return items


def movers(info, n_big=BIG_N):
    rows = [dict(c=c, **x) for c, x in info.items() if x.get('ch') is not None and (x.get('mc') or 0) >= MIN_MC
            and is_common(c, x['n'])]
    big = sorted(rows, key=lambda z: -z['mc'])[:n_big]
    pick = {z['c']: z for z in big if abs(z['ch']) >= BIG_PCT}
    for z in sorted(rows, key=lambda z: -abs(z['ch'])):
        if abs(z['ch']) < MOVER_PCT or len(pick) >= MOVER_MAX + len([1 for b in big if abs(b['ch']) >= BIG_PCT]):
            break
        pick.setdefault(z['c'], z)
    return sorted(pick.values(), key=lambda z: -z['ch'])


def ipo_part(conn, d, info):
    if not IPO.exists():
        return None
    j = json.loads(IPO.read_text())
    out = {'asof': j.get('today'), 'recent': [], 'unlock_today': [], 'unlock_next': [], 'cal': []}
    for x in j.get('listed') or []:
        if x.get('td') is not None and x['td'] <= 20:
            i = info.get(x['c'], {})
            out['recent'].append({'c': x['c'], 'n': x['n'], 'td': x['td'], 'ch': i.get('ch', x.get('ch')),
                                  'ret': x.get('ret'), 'mc': i.get('mc', x.get('mc')), 'price': x.get('price'),
                                  'p': i.get('p', x.get('p'))})
    end = (date.fromisoformat(d) + timedelta(days=8)).isoformat()
    for u in j.get('unlocks') or []:
        i = info.get(u['c'], {})
        row = {'d': u['d'], 'c': u['c'], 'n': u['n'], 'k': u['k'], 'val': u.get('val'), 'pct': u.get('pct'),
               'days': u.get('days'), 'ch': i.get('ch'), 'ret': u.get('ret'),
               'who': [w['n'] for w in (u.get('who') or [])[:3]]}
        if u['d'] == d:
            out['unlock_today'].append(row)
        elif d < u['d'] <= end and ((u.get('val') or 0) >= UNLOCK_MIN_VAL or (u.get('pct') or 0) >= UNLOCK_MIN_PCT):
            out['unlock_next'].append(row)
    for c in j.get('calendar') or []:
        if d < c['d'] <= end and c['k'] in ('상장', '청약', '수요예측'):
            out['cal'].append(c)
    out['recent'].sort(key=lambda z: z['td'])
    return out


# ───────────────────────── 3. 이벤트 ─────────────────────────
def second_thursday(y, m):
    first = date(y, m, 1)
    return first + timedelta(days=(3 - first.weekday()) % 7 + 7)


def events_part(d, horizon=8):
    d0 = date.fromisoformat(d); end = d0 + timedelta(days=horizon)
    ev = []
    if EVENTS.exists():
        for e in json.loads(EVENTS.read_text()).get('events') or []:
            if d < e['d'] <= end.isoformat():
                ev.append(dict(e, auto=False))
    for y, m in {(d0.year, d0.month), (end.year, end.month)}:
        st = second_thursday(y, m)
        if d0 < st <= end and not any(e['d'] == st.isoformat() and '만기' in e['name'] for e in ev):
            nm = '선물옵션 동시만기' if m in (3, 6, 9, 12) else '옵션 만기'
            ev.append({'d': st.isoformat(), 't': '15:20', 'name': nm, 'auto': True})
    if REBAL.exists():
        r = json.loads(REBAL.read_text())
        for k, t, nm in (('rebalance', '15:30', '리밸런싱(종가 매매)'), ('effective', '09:00', '적용')):
            if r.get(k) and d < r[k] <= end.isoformat():
                ev.append({'d': r[k], 't': t, 'name': f"{r.get('title', '지수')} {nm}", 'auto': True,
                           'bear': '', 'base': '범스보드 수급 탭 「지수 정기변경」 예상 유입 참고', 'bull': ''})
    ev.sort(key=lambda e: (e['d'], e.get('t') or ''))
    return ev


# ───────────────────────── 4·5. 신고가 ─────────────────────────
def naver_daily(code, n=260):
    r = get('https://fchart.stock.naver.com/sise.nhn',
            {'symbol': code, 'timeframe': 'day', 'count': n, 'requestType': 0})
    if not r:
        return None
    rows = re.findall(r'data="(\d{8})\|([\d.]+)\|([\d.]+)\|([\d.]+)\|([\d.]+)\|(\d+)"', r.text)
    if not rows:
        return None
    return [(f'{a[:4]}-{a[4:6]}-{a[6:]}', float(o), float(h), float(lo), float(c), float(v))
            for a, o, h, lo, c, v in rows]


def db_daily(conn, code, d, n=260):
    rows = conn.execute('SELECT date, open, high, low, close, volume FROM ohlc_daily WHERE code=? AND date<=? '
                        'ORDER BY date DESC LIMIT ?', (code, d, n)).fetchall()
    return [tuple(r) for r in rows[::-1]]


def regular_high(conn, d, info, old):
    """범스보드 신고가 판정(build_newhigh.build)을 그대로 쓰되 오늘 종가만 KRX 정규장 종가로 바꿔 다시 판정한다.
    KRX 확정 전 price_daily 에 남은 통합 시세(NXT 포함) 때문에 12/8 솔트룩스는 정규장 +27.5% 인데 +29.9%(상한가)로 잡혔다.
    수급(f1·o1·f5·o5)과 이익(gx)은 범스보드 JSON 값을 종목별로 옮긴다. 실패하면 None (범스보드 JSON 을 그대로 쓴다)."""
    try:
        import build_newhigh as B
        cut = conn.execute('SELECT MIN(date) FROM price_daily').fetchone()[0]
        m = B.matrix(conn, B.load_base(cut), upto=d)
        if m['days'][-1] != d:
            return None
        raw = dict(conn.execute('SELECT code, close FROM price_daily WHERE date=?', (d,)).fetchall())
        n = 0
        for c, i in info.items():
            k = m['idx'].get(c)
            if k is not None and raw.get(c) and i.get('p') and i['p'] != raw[c]:
                m['C'][k, -1] *= i['p'] / raw[c]
                n += 1
        j = B.build(conn, m)
    except Exception as e:                                  # noqa: BLE001
        print('정규장 종가 신고가 재판정 실패 — 범스보드 JSON 사용:', e)
        return None
    keep = {x['c']: x for x in (old or {}).get('today', []) + (old or {}).get('recent', [])}
    for x in j['today'] + j['recent']:
        o, i = keep.get(x['c']) or {}, info.get(x['c']) or {}
        for k in ('f1', 'o1', 'f5', 'o5', 'gx'):
            x[k] = o.get(k)
        for k in ('p', 'ch', 'mc'):
            if i.get(k) is not None:
                x[k] = i[k]
    j['regular'] = n
    return j


def newhigh_part(conn, d, pdv, info, offline, confirmed=True):
    f = HIGH / f'{d}.json'
    if not f.exists():
        return None
    j = json.loads(f.read_text())
    dash = {'n': len(j['today']), 'at': j.get('at'), 'codes': {x['c'] for x in j['today']}}
    if not confirmed:
        j = regular_high(conn, d, info, j) or j
    only_dash = sorted(dash['codes'] - {x['c'] for x in j['today']})
    only_reg = sorted({x['c'] for x in j['today']} - dash['codes'])
    tv20 = {}
    days = trade_days(conn, d, 21)[:-1]
    if days:
        for c, avg in conn.execute('SELECT code, AVG(trd_val) FROM price_daily WHERE date IN (%s) GROUP BY code'
                                   % ','.join('?' * len(days)), days):
            tv20[c] = avg
    rows = []
    for x in j['today']:
        if (x.get('mc') or 0) < MIN_MC:
            continue
        bars = None if offline else naver_daily(x['c'])
        basis = '거래량'
        if bars and bars[-1][0] == d:
            o, h, lo, c, v = bars[-1][1:]
            kc = x.get('p') or c                          # 종가는 KRX 정규장(네이버 일봉은 넥스트레이드 포함)
            bars[-1] = (d, o, max(h, kc), min(lo, kc), kc, v)
        else:
            bars = db_daily(conn, x['c'], d)
            basis = '거래대금'
        vols = [b[5] for b in bars[-21:-1] if b[5]]
        if basis == '거래량' and len(vols) >= 10 and bars[-1][5]:
            vx = bars[-1][5] / (sum(vols) / len(vols))
        else:
            basis = '거래대금'
            vx = (x.get('tv') or 0) / tv20[x['c']] if tv20.get(x['c']) else None
        win = {'hist': None, 'w52': 250, 'd120': 120, 'd60': 60}[x['ax']]
        prior = [b[4] for b in (bars[:-1] if win is None else bars[-win - 1:-1])]
        rows.append({'c': x['c'], 'n': x['n'], 'mk': x['mk'], 'w': x.get('w'), 'mc': x['mc'], 'p': x.get('p'),
                     'ch': x.get('ch'), 'ax': x['ax'], 'run': x.get('run'), 'new': x.get('new'), 'tv': x.get('tv'),
                     'f1': x.get('f1'), 'o1': x.get('o1'), 'por': (x.get('gx') or {}).get('por'),
                     'vx': round(vx, 2) if vx else None, 'basis': basis,
                     'prior_high': max(prior) if prior else None, '_bars': bars[-120:],
                     'bar': list(bars[-1][1:]) if bars and bars[-1][0] == d and basis == '거래량' else None})     # 확정 전 저녁에는 DB 에 오늘 시가, 고저가 없어 따로 남긴다
        time.sleep(.05)
    return {'n_universe': j.get('universe'), 'prov': j.get('prov'), 'counts': j.get('counts', [])[-1:], 'rows': rows,
            'regular': j.get('regular'), 'dash_n': dash['n'],
            'only_dash': [(c, (info.get(c) or {}).get('n')) for c in only_dash],
            'only_reg': [(c, (info.get(c) or {}).get('n')) for c in only_reg]}


def candle(ax, bars, prior_high, label_hi):
    # 시가·고가·저가가 빈 날(거래정지·신규 상장 첫날 등)은 종가로 채운다 — 12/10 하나 때문에 데일리 전체가 멈췄다
    bars = [(b[0], *(v if v is not None else b[4] for v in b[1:4]), *b[4:]) for b in bars]
    xs = np.arange(len(bars))
    o = np.array([b[1] for b in bars]); h = np.array([b[2] for b in bars])
    lo = np.array([b[3] for b in bars]); c = np.array([b[4] for b in bars])
    up = c >= o
    col = np.where(up, UP, DN)
    ax.vlines(xs, lo, h, colors=col, lw=.6)
    ax.bar(xs, np.maximum(np.abs(c - o), (h.max() - lo.min()) * .002), bottom=np.minimum(o, c), color=col, width=.7,
           lw=0)
    if prior_high:
        ax.axhline(prior_high, color='#333333', lw=.7, ls=(0, (3, 2)))
        ax.text(.01, prior_high, f'{label_hi} {prior_high:,.0f}', transform=ax.get_yaxis_transform(), va='bottom',
                ha='left', fontsize=7.5, color='#333333')
    ax.set_xlim(-1, len(bars) + .5)
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f'{v:,.0f}'))
    ax.tick_params(labelsize=7.5)


def month_ticks(ax, bars):
    pos, lab, last = [], [], None
    for i, b in enumerate(bars):
        m = b[0][5:7]
        if m != last:
            if last is not None:
                pos.append(i); lab.append(f'{int(m)}월')
            last = m
    ax.set_xticks(pos); ax.set_xticklabels(lab, fontsize=7.5)


AXLBL = {'hist': '역사적', 'w52': '52주', 'd120': '120일', 'd60': '60일'}
HILBL = {'hist': '직전 최고', 'w52': '52주 고점', 'd120': '120일 고점', 'd60': '60일 고점'}


def chart_grid(rows, title, path, d):
    n = len(rows)
    cols = 3
    nr = (n + cols - 1) // cols
    H = 3.35 * nr + .8                                     # 제목 자리는 줄 수와 상관없이 같은 높이(인치)로 비워 둔다
    fig = plt.figure(figsize=(13.5, H))
    gs = GridSpec(nr, cols, figure=fig, hspace=.5, wspace=.24, top=1 - 1.0 / H, bottom=.55 / H)
    for k, x in enumerate(rows):
        sub = GridSpecFromSubplotSpec(2, 1, subplot_spec=gs[k // cols, k % cols], height_ratios=[3, 1], hspace=.06)
        a = fig.add_subplot(sub[0]); v = fig.add_subplot(sub[1], sharex=a)
        bars = x['_bars']
        candle(a, bars, x['prior_high'], HILBL[x['ax']])
        plt.setp(a.get_xticklabels(), visible=False)
        a.set_title(f"{x['n']}  {AXLBL[x['ax']]}", fontsize=10.5, pad=14)
        a.text(0, 1.02, f"{mcap(x['mc'])} · {x.get('w') or '-'}", transform=a.transAxes, fontsize=7.8, color='#555555')
        a.text(1, 1.13, f"{pct(x['ch'])}", transform=a.transAxes, ha='right', fontsize=10.5, fontweight='bold',
               color=UP if (x['ch'] or 0) > 0 else DN)
        a.text(1, 1.02, f"{x['basis']} {x['vx']:.1f}배" if x['vx'] else '', transform=a.transAxes, ha='right',
               fontsize=7.8, color='#555555')
        vol = np.array([b[5] for b in bars], dtype=float)
        vcol = [GREY] * len(bars); vcol[-1] = C1
        v.bar(np.arange(len(bars)), vol, color=vcol, width=.75, lw=0)
        if len(vol) > 21:                                  # i 번째 = 직전 20일(i-20 ~ i-1) 평균
            ma = [vol[i - 20:i].mean() for i in range(20, len(vol))]
            v.plot(np.arange(20, len(vol)), ma, color='#333333', lw=.8)
        v.set_yticks([])
        v.spines['left'].set_visible(False)
        month_ticks(v, bars)
    fig.suptitle(title, x=.125, ha='left', va='top', fontsize=13, fontweight='bold', y=1 - .2 / H)
    source(fig, '네이버 금융 일봉(통합 시세, 당일 종가는 KRX) · 신고가 판정 범스보드(종가, 시총 1,000억 이상) · '
                '거래량 선 = 20일 평균')
    save(fig, path)


# ───────────────────────── 초안 ─────────────────────────
def mat_line(items, alert=''):
    tag = f' [{alert}]' if alert else ''
    main = [z for z in items if z['kind'] != '장후 공시']
    late = [z for z in items if z['kind'] == '장후 공시']
    late = f" / 장후 공시: {late[0]['title']}({late[0]['t']})" if late else ''
    if not main:
        return '재료 못 찾음' + late + tag
    it = main[0]
    head = {'공시': '공시', '리포트': '리포트', '뉴스': it.get('src') or '뉴스'}[it['kind']]
    return f"{it['title']}({head}{' ' + it['t'] if it.get('t') else ''}){late}{tag}"


def nh_line(r):
    tag = AXLBL[r['ax']] + (f" {r['run']}일째" if (r.get('run') or 1) > 1 else '')
    vx = f" · {r['basis']} {r['vx']:.1f}배" if r['vx'] else ''
    por = f" · POR {r['por']:.1f}" if r.get('por') else ''
    return (f"- {r['n']} {pct(r['ch'])} · {tag} · {mcap(r['mc'])} · {r.get('w') or '-'}{vx}{por}"
            f" — {mat_line(r.get('mat'), r.get('alert'))}")


def sector_lines(rows):
    by = {}
    for r in sorted(rows, key=lambda z: -(z['ch'] or 0)):
        by.setdefault(r.get('w') or '미분류', []).append(r)
    out, ones = [], []
    for w, rs in sorted(by.items(), key=lambda kv: (-len(kv[1]), -max(z['ch'] or 0 for z in kv[1]))):
        if len(rs) >= 2:
            out.append(f"- {w} {len(rs)}: " + ' · '.join(f"{z['n']} {pct(z['ch'])}" for z in rs))
        else:
            ones.append(f"{rs[0]['n']} {pct(rs[0]['ch'])}({w})")
    if ones:
        out.append('- 1종목 업종: ' + ' · '.join(ones))
    return out


def draft(D):
    d = D['date']; L = []
    ks, kq, ft = (D['index'].get(k) or {} for k in ('KOSPI', 'KOSDAQ', 'FUT'))
    L += [f"# {md(d)} 국장 신고가", '',
          '> 판단 재료 정리, 매수·매도 권유 아님. 종목은 시총 1,000억 이상, 가격은 KRX 정규장 종가'
          + ('.' if D.get('confirmed') else ' (KRX 확정 전이라 종목별 수급의 정규장 종가로 맞춤, 다음 날 아침 확정).'), '',
          '## 1. 오늘 장 흐름 복기', '',
          '<image source="01_flow.png">코스피·코스닥 분봉과 코스피 투자자 누적 순매수</image>', '']
    if ks:
        gap = (ks['open'] / ks['prev'] - 1) * 100 if ks.get('open') and ks.get('prev') else None
        lo = ks.get('path_low')
        end = '종가 = 장중 고점' if ks.get('high') and ks['close'] >= ks['high'] else f"고가 {ks.get('high', 0):,.2f}"
        L.append(f"- 코스피 {ks['close']:,.2f}({pct(ks['change_pct'], 2)}): 시가 {pct(gap, 2)} → "
                 f"저점 {lo[0] + ' ' + pct(lo[1], 2) if lo else '-'} → {end}. 코스닥 {kq.get('close', 0):,.2f}"
                 f"({pct(kq.get('change_pct'), 2)})")
        L.append(f"- 코스피 외국인 {eok(ks.get('frgn'))} · 기관 {eok(ks.get('org'))} · 개인 {eok(ks.get('ind'))}, "
                 f"프로그램 {eok(ks.get('prog'))}. K200 선물 외국인 {sg(ft.get('frgn') or 0, 0)}계약")
        tv = D['tv']
        L.append(f"- 상승 {ks.get('up')} · 하락 {ks.get('down')}(코스피), 상승 {kq.get('up')} · 하락 {kq.get('down')}"
                 f"(코스닥). 코스피 거래대금 {eok(tv['KOSPI']['today']).lstrip('+')}(20일 평균의 "
                 f"{tv['KOSPI']['today'] / tv['KOSPI']['avg20']:.2f}배)")
    L += ['- (판단) ', '', '<image source="02_drivers.png">코스피 기여 상·하위와 업종 등락</image>', '']
    c = D['contrib']
    if c:
        L.append('- 지수 기여: ' + ' · '.join(f"{z['n']} {sg(z['pt'])}pt" for z in c[:3]) + ' / '
                 + ' · '.join(f"{z['n']} {sg(z['pt'])}pt" for z in c[-2:][::-1]))
    s = D['sectors']
    if s:
        L.append('- 업종: ' + ' · '.join(f"{z['name']} {pct(z['ret'])}" for z in s[:3]) + ' / '
                 + ' · '.join(f"{z['name']} {pct(z['ret'])}" for z in s[-3:][::-1]))
    L += ['- (판단) ', '']
    sn = D.get('snaps') or {}
    for fn in ('05_map.png', '08_flowmap.png'):
        if fn in sn:
            L += [f'<image source="{fn}">{sn[fn]}</image>', '']

    L += ['## 2. 주요 뉴스 → 주가 반응', '']
    if D['headlines']:
        L.append('시장 헤드라인(네이버 주요 뉴스 중 시장 관련)')
        L += [f"- {h['t']} {h['title']} ({h['src']})" for h in D['headlines'][-6:]]
        L.append('')
    L.append(f'종목 반응(시총 상위 {BIG_N} 중 ±{BIG_PCT:.0f}%, 그 밖 ±{MOVER_PCT:.0f}%)')
    for m in D['movers']:
        L.append(f"- {m['n']} {pct(m['ch'])} · {mcap(m['mc'])} — {mat_line(m['mat'], m.get('alert'))}")
    ip = D.get('ipo')
    if ip:
        L += ['', 'IPO·락업']
        def merged(rows):
            g = {}
            for r in rows:
                k = (r['d'], r['c'])
                if k in g:
                    g[k]['k'] += ' + ' + r['k']
                    for f in ('val', 'pct', 'days'):
                        g[k][f] = (g[k][f] or 0) + (r[f] or 0)
                else:
                    g[k] = dict(r)
            return list(g.values())
        for r in merged(ip['unlock_today']):
            L.append(f"- 오늘 해제 {r['n']} {r['k']} {r['val'] or 0:,.0f}억(상장주식 {r['pct'] * 100:.1f}%, "
                     f"20일 평균 거래대금의 {r['days'] or 0:.1f}배) → {pct(r['ch'])}")
        for r in merged(ip['unlock_next']):
            L.append(f"- {md(r['d'])} 해제 {r['n']} {r['k']} {r['val'] or 0:,.0f}억(상장주식 {r['pct'] * 100:.1f}%, "
                     f"거래대금의 {r['days'] or 0:.1f}배) · 오늘 {pct(r['ch'])}"
                     + (f" · 공모가 대비 {pct((r['ret'] or 0) * 100, 0)}" if r.get('ret') is not None else ''))
        rec = [r for r in ip['recent'] if r['td'] <= 20]
        if rec:
            L.append('- 상장 20거래일 안: ' + ' · '.join(
                f"{r['n']}({r['td']}일) {pct(r['ch'])}/공모가 {pct((r['ret'] or 0) * 100, 0)}" for r in rec))
        if ip['cal']:
            L.append('- 일정: ' + ' · '.join(
                f"{md(c['d'])} {c['k']} {c['n']}" + (f"({c['price']:,.0f}원)" if c.get('price') else '') for c in ip['cal']))
    L += ['- (판단) ', '']

    L += ['## 3. 남은 주요 이벤트 시나리오', '', '| 일정(KST) | 이벤트 | Bear | Base | Bull |', '| --- | --- | --- | --- | --- |']
    for e in D['events']:
        L.append(f"| {md(e['d'])}({wd(e['d'])}) {e.get('t') or ''} | {e['name']} | {e.get('bear', '')} | "
                 f"{e.get('base', '')} | {e.get('bull', '')} |")
    L += ['', '- (판단) ', '']

    nh = D.get('newhigh')
    if nh:
        for sec, axes, img, full in (('4. 52주·역사적 신고가', ('hist', 'w52'), '03_nh52.png', True),
                                     ('5. 60일 신고가(120일 포함)', ('d120', 'd60'), '04_nh60.png', False)):
            rows = [r for r in nh['rows'] if r['ax'] in axes]
            spikes = sorted([r for r in rows if (r['vx'] or 0) >= VOL_X], key=lambda z: -(z['vx'] or 0))
            L += [f'## {sec} — {len(rows)}종목, 거래량 {VOL_X:.0f}배 이상 {len(spikes)}', '']
            if full:
                for fn in ('06_nhcount.png', '07_nhsector.png'):
                    if fn in sn:
                        L += [f'<image source="{fn}">{sn[fn]}</image>', '']
                if nh.get('only_dash') or nh.get('only_reg'):
                    nm = lambda z: ' · '.join(n or c for c, n in z) or '없음'      # noqa: E731
                    L += [f"- 범스보드 화면은 {nh['dash_n']}종목(KRX 확정 전 NXT 포함 시세). 정규장 종가로 다시 판정하면 "
                          f"{len(nh['rows'])}종목 — 빠짐 {nm(nh['only_dash'])} / 더함 {nm(nh['only_reg'])}", '']
            if spikes:
                L += [f'<image source="{img}">거래량이 20일 평균의 {VOL_X:.0f}배 넘은 종목 일봉'
                      f'(거래량 배수 순, 최대 {MAX_CHARTS})</image>', '']
            if full:
                L += [nh_line(r) for r in spikes]
                rest = [r for r in rows if r not in spikes]
                if rest:
                    L.append('- 거래량 안 붙은 신고가: ' + ' · '.join(
                        f"{r['n']} {pct(r['ch'])}({AXLBL[r['ax']]})" for r in sorted(rest, key=lambda z: -(z['ch'] or 0))))
            else:
                L += sector_lines(rows) + ['', f'거래량 {VOL_X:.0f}배 이상 상위 {min(len(spikes), 12)}']
                L += [nh_line(r) for r in spikes[:12]]
            L += ['- (판단) ', '']
    L += ['---', f"자료: {D['sources']}"]
    return '\n'.join(L)


# ───────────────────────── 범스보드 화면 캡처 ─────────────────────────
DASH = 'http://localhost:8765'
# (파일, 화면, 칸 선택자, 설명) — 사용자 2026-12-08: 데일리에 범스보드 캡처를 쓴다
SHOTS = [
    ('05_map.png', '/', '#map', '범스보드 홈 — 업종 지도(1일, 크기 = 업종 시총, 색 = 시총 가중 등락률)'),
    ('06_nhcount.png', '/high.html', '#summary-box', '범스보드 신고가 — 축별 개수와 일별 신고가 종목 수 추이'),
    ('07_nhsector.png', '/high.html', '#hx', '범스보드 신고가 — 섹터 동반(52주 이상 신고가가 업종과 같이 가는지)·업종 상대강도(업종 ÷ 코스피)'),
    ('08_flowmap.png', '/flow.html', '#flowmap', '범스보드 수급 — 외국인 수급 지도(가로 = 120일 보유 변화 빈집↔찬집, 세로 = 20일 담는 중↔비우는 중)'),
]


def capture(d, out):
    """범스보드(상시 8765)의 칸을 밝은 화면으로 찍는다. 홈은 날짜를 고를 수 없어 화면 기준일이 d 가 아니면 찍지 않는다.
    PNG 는 PIL 로 다시 저장해 메타데이터를 남기지 않는다 (찍은 것 {파일: 설명})."""
    try:
        from playwright.sync_api import sync_playwright
        from PIL import Image
    except ImportError:
        print('캡처 건너뜀: playwright/PIL 없음')
        return {}
    try:
        requests.get(DASH, timeout=3)
    except requests.RequestException:
        print('캡처 건너뜀: 범스보드(8765)가 안 떠 있음')
        return {}
    got = {}
    with sync_playwright() as p:
        try:
            br = p.chromium.launch(channel='chrome')
        except Exception:
            br = p.chromium.launch()
        pg = br.new_page(viewport={'width': 1240, 'height': 900}, device_scale_factor=2, color_scheme='light')
        pg.add_init_script("try{localStorage.setItem('theme','light');localStorage.setItem('hiSummaryOpen','1')}catch(e){}")
        for fn, path, sel, desc in SHOTS:
            try:
                pg.goto(DASH + path, wait_until='networkidle', timeout=30000)
                pg.add_style_tag(content='header,.topbar{position:static!important}')
                sw = pg.query_selector('select')
                if path != '/' and sw and pg.query_selector(f'select option[value="{d}"]'):
                    sw.select_option(d)
                    pg.wait_for_timeout(1200)
                asof = pg.inner_text('#asof') if pg.query_selector('#asof') else ''
                if path == '/' and md(d) not in asof:
                    print(f'캡처 건너뜀 {fn}: 홈 기준일이 {md(d)} 아님 ({asof})')
                    continue
                el = pg.query_selector(sel)
                if not el:
                    continue
                # 붙어 다니는 막대(sticky)가 그래프를 덮지 않게, 옆 칸 높이에 늘어난 카드는 내용 높이로
                pg.evaluate("""() => { for (const e of document.querySelectorAll('*')) {
                    const s = getComputedStyle(e); if (s.position === 'sticky' || s.position === 'fixed') e.style.position = 'static'; } }""")
                el.evaluate("""e => { if (e.tagName === 'DETAILS') e.open = true;
                    e.querySelectorAll('details').forEach(x => { x.open = true; x.style.alignSelf = 'start'; }); }""")
                pg.wait_for_timeout(600)
                el.screenshot(path=str(out / fn))
                im = Image.open(out / fn)
                im.load()
                im.save(out / fn, optimize=True)        # 메타데이터 없이 다시 저장
                got[fn] = desc
            except Exception as e:
                print(f'캡처 실패 {fn}: {e}')
        br.close()
    return got


# ───────────────────────── 미리보기 ─────────────────────────
def preview(md_path, html_path):
    """노션에 올리기 전 눈으로 보는 HTML (같은 폴더의 PNG 를 그대로 건다). 마크다운은 이 초안이 쓰는 것만 옮긴다."""
    import html as H
    out, table = [], []

    def inline(t):
        t = H.escape(t)
        return re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', t)

    def flush():
        if table:
            rows = [r for r in table if not re.match(r'^\|\s*-', r)]
            cells = [[c.strip() for c in r.strip('|').split('|')] for r in rows]
            out.append('<table><tr>' + ''.join(f'<th>{inline(c)}</th>' for c in cells[0]) + '</tr>'
                       + ''.join('<tr>' + ''.join(f'<td>{inline(c)}</td>' for c in r) + '</tr>' for r in cells[1:])
                       + '</table>')
            table.clear()
    for ln in Path(md_path).read_text(encoding='utf-8').splitlines():
        if ln.startswith('|'):
            table.append(ln)
            continue
        flush()
        m = re.match(r'<image source="([^"]+)">(.*)</image>', ln)
        if m:
            out.append(f'<figure><img src="{m[1]}"><figcaption>{H.escape(m[2])}</figcaption></figure>')
        elif ln.startswith('# '):
            out.append(f'<h1>{inline(ln[2:])}</h1>')
        elif ln.startswith('## '):
            out.append(f'<h2>{inline(ln[3:])}</h2>')
        elif ln.startswith('> '):
            out.append(f'<blockquote>{inline(ln[2:])}</blockquote>')
        elif ln.startswith('- '):
            cls = ' class="j"' if ln.startswith('- (판단)') else ''
            out.append(f'<li{cls}>{inline(ln[2:])}</li>')
        elif ln.strip() == '---':
            out.append('<hr>')
        elif ln.strip():
            out.append(f'<p>{inline(ln)}</p>')
    flush()
    css = ('body{font-family:Pretendard,-apple-system,sans-serif;max-width:860px;margin:32px auto;padding:0 16px;'
           'color:#1f1f1f;line-height:1.6;font-size:15px}h1{font-size:26px}h2{font-size:19px;margin-top:36px;'
           'border-bottom:1px solid #ddd;padding-bottom:4px}li{margin:3px 0 3px 18px}li.j{list-style:none;margin-left:0;'
           'background:#f6efee;padding:6px 10px;border-left:3px solid #900000}img{width:100%;border:1px solid #eee}'
           'figure{margin:14px 0}figcaption{font-size:12px;color:#777}blockquote{color:#666;margin:0;padding-left:10px;'
           'border-left:3px solid #ccc}table{border-collapse:collapse;font-size:13px;width:100%}'
           'td,th{border:1px solid #ddd;padding:4px 6px;vertical-align:top}th{background:#900000;color:#fff}')
    Path(html_path).write_text(f'<!doctype html><meta charset="utf-8"><title>{Path(md_path).parent.name}</title>'
                               f'<style>{css}</style>' + '\n'.join(out), encoding='utf-8')


# ───────────────────────── 실행 ─────────────────────────
def regular_fix(conn, info, info_prev, d):
    """KRX 확정 전(다음 날 07:10 전) price_daily 는 네이버 통합 시세(NXT 포함)로 채워진 임시값이다.
    범스보드는 종목별 수급(flow_daily.close = KRX 정규장 종가)으로 바꾸지만 수급이 늦게 들어온 종목은 통합 시세로 남는다
    (12/8 LG에너지솔루션 324,500 → 정규장 326,000). 데일리는 정규장 종가로 맞춘다 (바꾼 종목 수)."""
    n = 0
    for c, close in conn.execute('SELECT code, close FROM flow_daily WHERE date=? AND close>0', (d,)):
        i, ip = info.get(c), info_prev.get(c)
        if not i or not i['p'] or close == i['p']:
            continue
        i['mc'] = round(i['mc'] * close / i['p'])
        if ip and ip['p']:
            i['ch'] = round((close / ip['p'] - 1) * 100, 2)
        i['p'] = close
        n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('date', nargs='?')
    ap.add_argument('--offline', action='store_true')
    ap.add_argument('--no-snap', action='store_true', help='범스보드 화면 캡처를 건너뜀')
    a = ap.parse_args()
    sys.path.insert(0, str(ROOT))
    from build_naver import market_info

    conn = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    d = trade_days(conn, a.date or date.today().isoformat(), 1)[-1]
    pdv = trade_days(conn, d, 2)[0]
    if a.date and d != a.date:
        print(f'{a.date} 는 거래일 아님(또는 지수 미수집) — 휴장으로 보고 끝냄')
        return 3
    out = OUT / d.replace('-', '')[2:]
    out.mkdir(parents=True, exist_ok=True)
    style()

    info, pdate = market_info(conn, d)
    info_prev, _ = market_info(conn, pdv)
    if pdate != d:
        print(f'경고: {d} KRX 종가 없음({pdate}) — 네이버 수급 종가로 대신함')
    confirmed = bool(conn.execute('SELECT 1 FROM ohlc_daily WHERE date=? AND open IS NOT NULL LIMIT 1', (d,)).fetchone())
    n_fix = 0 if confirmed else regular_fix(conn, info, info_prev, d)
    idx, tv = flow_part(conn, d, pdv)
    contrib, secs = drivers(info, info_prev, idx['KOSPI']['prev'])
    chart_flow(idx, d, out / '01_flow.png')
    chart_drivers(contrib, secs, d, out / '02_drivers.png')

    mv = movers(info)
    for m in mv:
        m['mat'] = material(conn, m['c'], m['n'], d, pdv, a.offline)
        m['alert'] = alert_tag(conn, m['c'], d)
    nh = newhigh_part(conn, d, pdv, info, a.offline, confirmed)
    if nh:
        for r in nh['rows']:
            r['mat'] = material(conn, r['c'], r['n'], d, pdv, a.offline)
            r['alert'] = alert_tag(conn, r['c'], d)
        for axes, img, ttl in ((('hist', 'w52'), '03_nh52.png', '52주·역사적 신고가'),
                               (('d120', 'd60'), '04_nh60.png', '60일 신고가(120일 포함)')):
            sp = sorted([r for r in nh['rows'] if r['ax'] in axes and (r['vx'] or 0) >= VOL_X],
                        key=lambda z: -(z['vx'] or 0))[:MAX_CHARTS]
            if sp:
                chart_grid(sp, f"{md(d)} {ttl} — 거래량 20일 평균 {VOL_X:.0f}배 이상", out / img, d)
    snaps = {} if a.no_snap else capture(d, out)
    D = {'date': d, 'prev': pdv, 'snaps': snaps, 'built': datetime.now().isoformat(timespec='seconds'), 'krx_close': pdate == d, 'confirmed': confirmed, 'regular_fix': n_fix,
         'index': {k: dict({kk: vv for kk, vv in v.items() if kk not in ('path', 'snap')}, path=v.get('path', [])[::5] + v.get('path', [])[-1:])
                   for k, v in idx.items()},
         'tv': tv, 'contrib': contrib[:8] + contrib[-8:], 'sectors': secs, 'movers': mv,
         'headlines': main_news(d, a.offline), 'ipo': ipo_part(conn, d, info), 'events': events_part(d),
         'newhigh': nh,
         'sources': 'KRX 종가·시총·거래대금(범스보드 DB), 지수 분봉·투자자(장중 수집, 마감 집계), 신고가 판정 범스보드 '
                    '(종가·수정주가), 화면 캡처 범스보드(업종 지도·신고가·수급 지도), 뉴스·일봉 네이버 금융, 공시 KIND, IPO·해제 Beom\'s IPO, 정기변경 rebal_event.json'}
    (out / 'draft.md').write_text(draft(D), encoding='utf-8')
    preview(out / 'draft.md', out / 'preview.html')
    if nh:
        for r in nh['rows']:
            r['spark'] = [b[4] for b in (r.pop('_bars', None) or [])[-60:]]   # 데일리 탭 작은 그림(종가 60일)
    (out / 'data.json').write_text(json.dumps(D, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    import daily_page                                                     # 범스보드 데일리 탭 JSON + 노션 요약
    P = daily_page.build(d, info, info_prev, conn)
    print(out, f"· 데일리 탭 볼 곳 {len(P['look'])}묶음 · 장부 {len(P['watch'])}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
