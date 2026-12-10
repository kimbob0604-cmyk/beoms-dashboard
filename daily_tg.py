"""
장 마감 데일리 → 텔레그램 한 묶음 (자동 발송은 daily_send.py — 네이버 수급 받자마자)

데일리 탭 JSON(public/data/daily/<날짜>.json)과 DB 를 읽어 휴대폰에서 읽기 좋은
글 한 통 + 세로 그림 3장을 logs/daily/YYMMDD/tg/ 에 만든다.

  python3 daily_tg.py 2026-12-09          # 그날 묶음 만들기 (날짜 없으면 데일리 JSON 마지막 날)
  python3 daily_tg.py 2026-12-09 --send   # 만들고 @beomjun_stock_bot 으로 보냄 (글 → 그림 묶음). 보낸 날은 tg/sent.txt
  python3 daily_tg.py 2026-12-09 --send --force   # 이미 보낸 날도 다시

  tg/msg.html   텔레그램 HTML 본문 (4,096자 안)
  tg/1_flow.png  장 흐름: 지수 분봉 + 코스피 투자자 누적
  tg/2_money.png 돈 방향: 업종 외국인+기관 순매수 상·하위 + 코스피 기여
  tg/3_nh.png    52주·역사적 신고가 중 거래량 2배 이상 (최대 6)
  tg/preview.html 휴대폰 폭 미리보기

봇은 @beomjun_stock_bot (flow_intraday.tg_target 과 같은 열쇠·방, 2026-12-10 사용자 요청으로 첫 발송). docs/daily-close-plan.md
"""
import html
import re
import json
import sqlite3
import sys
from datetime import date
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.gridspec import GridSpec, GridSpecFromSubplotSpec  # noqa: E402

import daily_close as dc  # noqa: E402  (style·색·candle·숫자 표기 재사용)

ROOT = Path(__file__).resolve().parent
PAGE = ROOT / 'public' / 'data' / 'daily'
PUBLIC_URL = 'https://kimbob0604-cmyk.github.io/beoms-dashboard/daily.html?date='
UP, DN, C1, C2, C3, GREY = dc.UP, dc.DN, dc.C1, dc.C2, dc.C3, dc.GREY
W, H = 7.2, 9.0          # 인치, dpi 170 → 1224×1530 (휴대폰 세로 4:5)
SEC_SHORT = {'반도체와반도체장비': '반도체', '항공화물운송과물류': '항공화물·물류', '전자장비와기기': '전자장비',
             '가정용기기와용품': '가정용기기', '상업서비스와공급품': '상업서비스', '건강관리장비와용품': '의료장비',
             '석유와가스': '석유·가스', '디스플레이장비및부품': '디스플레이장비', '생명과학도구및서비스': '생명과학도구',
             '화장품': '화장품', '건강관리업체및서비스': '헬스케어서비스', '양방향미디어와서비스': '인터넷'}
NH_MAX = 6


def short(g):
    return SEC_SHORT.get(g, g)


def e(s):
    return html.escape(str(s), quote=False)


def style():
    dc.style()
    plt.rcParams.update({'font.size': 12.5, 'axes.titlesize': 15, 'xtick.labelsize': 11.5, 'ytick.labelsize': 11.5,
                         'legend.fontsize': 12})


def save(fig, path):
    fig.savefig(path, dpi=170, metadata={'Software': None})
    plt.close(fig)


def note(fig, text):
    fig.text(.03, .012, text, ha='left', va='bottom', fontsize=9.5, color='#666666')


# ───────────────────────── 그림 ─────────────────────────
def xm(t):
    h, m = map(int, t.split(':'))
    return (h - 9) * 60 + m


def fig_flow(P, snap, path):
    ks, kq = P['index'].get('KOSPI'), P['index'].get('KOSDAQ')
    d = P['date']
    fig = plt.figure(figsize=(W, H))
    gs = GridSpec(2, 1, height_ratios=[1, 1], hspace=.34, top=.84, bottom=.085, left=.13, right=.80)
    ax = fig.add_subplot(gs[0]); bx = fig.add_subplot(gs[1], sharex=ax)
    fig.text(.03, .965, f'{dc.md(d)}({dc.wd(d)}) 장 흐름', fontsize=19, fontweight='bold', va='top')
    tv = P['tv']['KOSPI']
    sub = f"코스피 {ks['close']:,.2f} {dc.pct(ks['change_pct'], 2)}  ·  코스닥 {kq['close']:,.2f} {dc.pct(kq['change_pct'], 2)}"
    fig.text(.03, .925, sub, fontsize=12.5, color='#333333', va='top')

    for x, col, nm in ((ks, C1, '코스피'), (kq, C3, '코스닥')):
        xs = [xm(t) for t, _ in x['path']]; ys = [v for _, v in x['path']]
        ax.plot(xs, ys, color=col, lw=2.2)
        ax.annotate(f"{nm}\n{dc.pct(x['change_pct'], 2)}", (xs[-1], ys[-1]), xytext=(8, 0), textcoords='offset points',
                    va='center', fontsize=12.5, color=col, fontweight='bold', annotation_clip=False)
    ax.axhline(0, color=GREY, lw=1)
    if ks.get('path_low'):
        t, v = ks['path_low']
        ax.plot([xm(t)], [v], 'o', color=C1, ms=5)
        ax.annotate(f'저점 {t} {dc.pct(v, 2)}', (xm(t), v), xytext=(10, -4), textcoords='offset points', fontsize=11,
                    color='#333333', va='center')
    if ks.get('path_high'):
        t, v = ks['path_high']
        ax.plot([xm(t)], [v], 'o', color=C1, ms=5)
        ax.annotate(f'고점 {t} {dc.pct(v, 2)}', (xm(t), v), xytext=(0, 10), textcoords='offset points', fontsize=11,
                    color='#333333', ha='center')
    ax.set_title('지수, 전일 종가 대비 %', fontsize=13.5, pad=8)
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f'{v:+.1f}'.replace('-', '−') if v else '0'))
    plt.setp(ax.get_xticklabels(), visible=False)

    if snap:
        live = [s for s in snap if s[0] < '15:30']
        fin = snap[-1] if snap[-1][0] >= '15:30' else None
        xs = [xm(s[0]) for s in live]
        for k, col, nm in ((1, C1, '외국인'), (2, C2, '기관'), (3, C3, '개인')):
            ys = [(s[k] or 0) for s in live]
            bx.step(xs, ys, where='post', color=col, lw=2)
            lx, ly = (xm(fin[0]), fin[k] or 0) if fin else (xs[-1], ys[-1])
            if fin:
                bx.plot([lx], [ly], 'o', color=col, ms=6)
            bx.annotate(f'{nm}\n{dc.eok(ly)}', (lx, ly), xytext=(8, 0), textcoords='offset points', va='center',
                        fontsize=12, color=col, fontweight='bold', annotation_clip=False)
        bx.axhline(0, color=GREY, lw=1)
        bx.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f'{v / 1000:,.0f}천'.replace('-', '−') if v else '0'))
    bx.set_title('코스피 투자자 누적 순매수, 억원 (점 = 마감 집계)', fontsize=13.5, pad=8)
    bx.set_xticks([0, 60, 120, 180, 240, 300, 390])
    bx.set_xticklabels(['9시', '10', '11', '12', '13', '14', '15:30'])
    bx.set_xlim(0, 392)
    ratio = tv['today'] / tv['avg20'] if tv.get('avg20') else None
    note(fig, f"프로그램 {dc.eok(ks.get('prog'))}  ·  거래대금 20일 평균의 {ratio:.2f}배  ·  자료: 범스보드 장중 수집"
         if ratio else '자료: 범스보드 장중 수집')
    save(fig, path)


def hbar(ax, rows, val, lab, fmt, title, unit):
    rows = sorted(rows, key=val)
    ys = range(len(rows))
    raw = [val(z) for z in rows]
    mags = sorted((abs(v) for v in raw), reverse=True)
    cap = mags[1] * 2.5 if len(mags) > 1 and mags[0] > mags[1] * 3 else None   # 하나가 너무 크면 잘라서 그리고 '≫' 표시
    vs = [max(-cap, min(cap, v)) if cap else v for v in raw]
    ax.barh(ys, vs, color=[UP if v > 0 else DN for v in vs], height=.64)
    if cap:
        for i, (v, r) in enumerate(zip(vs, raw)):
            if v != r:
                ax.text(v, i, '≫' if v > 0 else '≪', va='center', ha='center', fontsize=13, color='white', fontweight='bold')
    ax.set_yticks(list(ys)); ax.set_yticklabels([lab(z) for z in rows], fontsize=12.5)
    for i, z in enumerate(rows):
        v = vs[i]
        ax.text(v, i, f' {fmt(z)} ', va='center', ha='left' if v > 0 else 'right', fontsize=11.5)
    ax.axvline(0, color='#000000', lw=.9)
    dc.lims(ax, list(vs))
    lo, hi = ax.get_xlim(); span = hi - lo
    ax.set_xlim(lo - span * .32 if lo < 0 else lo, hi + span * .32 if hi > 0 else hi)
    ax.set_xticks([])
    ax.spines['bottom'].set_visible(False)
    ax.set_title(title, fontsize=14, pad=22)
    ax.text(0, 1.015, unit, transform=ax.transAxes, fontsize=10.5, color='#555555')


def streak(z):
    s = z.get('streak') or 0
    return f'{abs(s)}일 연속' if abs(s) >= 2 else ''


def fig_money(P, path):
    d = P['date']
    ins = (P['sec'].get('in6') or P['sec']['in'])[:5]
    outs = (P['sec'].get('out6') or P['sec']['out'])[:5]
    con = P['contrib']
    con = sorted(con, key=lambda z: -z['pt'])
    con = con[:4] + con[-4:] if len(con) > 8 else con

    fig = plt.figure(figsize=(W, H))
    gs = GridSpec(2, 1, height_ratios=[10, 8], hspace=.36, top=.835, bottom=.05, left=.27, right=.96)
    fig.text(.03, .965, f'{dc.md(d)}({dc.wd(d)}) 돈 방향', fontsize=19, fontweight='bold', va='top')
    fig.text(.03, .925, '업종별 외국인+기관 순매수와 코스피 기여', fontsize=12.5, color='#333333', va='top')
    a = fig.add_subplot(gs[0])
    hbar(a, ins + outs, lambda z: z['amt'], lambda z: short(z['g']),
         lambda z: ' · '.join(x for x in (dc.eok(z['amt']), streak(z)) if x),
         '업종 수급 상·하위 5', '단위: 억원, 정규장 종가 × 수량 · 연속 = 같은 방향 이어진 날')
    b = fig.add_subplot(gs[1])
    hbar(b, con, lambda z: z['pt'], lambda z: f"{z['n']} {dc.pct(z['ch'])}", lambda z: dc.sg(z['pt']),
         '코스피 기여 상·하위 4', '단위: pt, 시총가중 추정')
    note(fig, '자료: KRX 종가·시총·종목별 수급(범스보드), 업종 = 네이버 업종')
    save(fig, path)


def fig_nh(rows, d, conn, path):
    n = len(rows)
    cols = 2
    nr = (n + cols - 1) // cols
    h = 2.75 * nr + 1.15
    fig = plt.figure(figsize=(W, h))
    gs = GridSpec(nr, cols, figure=fig, hspace=.66, wspace=.26, top=1 - 1.45 / h, bottom=.75 / h, left=.09, right=.97)
    fig.text(.03, 1 - .18 / h, f'{dc.md(d)} 52주·역사적 신고가, 거래대금 2배 이상', fontsize=17, fontweight='bold', va='top')
    fig.text(.03, 1 - .55 / h, '최근 6개월 일봉 · 점선 = 직전 고점 · 아래 막대 = 거래량', fontsize=11.5, color='#333333', va='top')
    for k, x in enumerate(rows):
        sub = GridSpecFromSubplotSpec(2, 1, subplot_spec=gs[k // cols, k % cols], height_ratios=[3, 1], hspace=.05)
        a = fig.add_subplot(sub[0]); v = fig.add_subplot(sub[1], sharex=a)
        bars = dc.db_daily(conn, x['c'], d, 125)
        dc.candle(a, bars, x.get('prior_high'), '')
        for t in a.texts:
            t.set_visible(False)                         # 직전 고점 글씨는 빼고 선만
        a.tick_params(labelsize=9.5)
        a.yaxis.set_major_locator(plt.MaxNLocator(4))
        a.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f'{v / 10000:g}만' if v >= 10000 else f'{v:,.0f}'))
        plt.setp(a.get_xticklabels(), visible=False)
        a.set_title(f"{x['n']}", fontsize=13.5, pad=19)
        a.text(0, 1.03, f"{dc.mcap(x['mc'])} · {short(x.get('w') or '-')} · {dc.AXLBL[x['ax']]}", transform=a.transAxes,
               fontsize=10, color='#555555')
        a.text(1, 1.17, dc.pct(x['ch']), transform=a.transAxes, ha='right', fontsize=13.5, fontweight='bold',
               color=UP if (x['ch'] or 0) > 0 else DN)
        a.text(1, 1.03, f"{x['vx']:.1f}배", transform=a.transAxes, ha='right', fontsize=10, color='#555555')
        vol = np.array([b[5] or 0 for b in bars], dtype=float)
        vcol = [GREY] * len(bars); vcol[-1] = C1
        v.bar(np.arange(len(bars)), vol, color=vcol, width=.75, lw=0)
        v.set_yticks([]); v.spines['left'].set_visible(False)
        dc.month_ticks(v, bars)
        v.tick_params(labelsize=9.5)
    note(fig, '자료: 범스보드 일봉·신고가 판정(종가, 시총 1,000억 이상) · 배수 = 거래대금 ÷ 직전 20일 평균')
    save(fig, path)


# ───────────────────────── 글 ─────────────────────────
def sec_line(z, why=None):
    s = f"· {e(short(z['g']))}  <b>{dc.eok(z['amt'])}</b>"
    s += f"  <i>{streak(z)}</i>" if streak(z) else ''
    w = (why or {}).get(z['g'])
    if w:
        s += f"\n   └ {e(re.split(r'(?<=[.])\s+|, \d+일 연속|\. ', w)[0].rstrip('.'))}"
    return s


def sentences(h):
    """판단 줄 한 줄 → 문장 단위로 끊어 '·' 첫 줄 + 들여쓴 다음 줄 (휴대폰에서 한 덩어리로 안 보이게)"""
    parts = [p.strip() for p in re.split(r'(?<=[.])\s+', h) if p.strip()]
    return '\n'.join([f'· {e(parts[0])}'] + [f'   {e(p)}' for p in parts[1:]])


def tname(n):
    """네이버 테마 이름 줄이기: '로봇(산업용/협동로봇 등)' → '로봇'"""
    return re.sub(r'\(.*?\)', '', n).strip() or n


def p1(v):
    return '–' if v is None else f'{v:+.1f}%'.replace('-', '−')


def sg0(v, unit=''):
    return f'{v:+,.0f}{unit}'.replace('-', '−')


def path_line(pa):
    if not pa:
        return ''
    o, (ht, hv), (lt, lv), c = pa['open'], pa['hi'], pa['lo'], pa['close']
    hm = lambda x: f'{x[:2]}:{x[2:]}'  # noqa: E731
    if ht < lt:
        seq = f"{hm(ht)} 고점 {p1(hv)} → {hm(lt)} 저점 {p1(lv)}"
    else:
        seq = f"{hm(lt)} 저점 {p1(lv)} → {hm(ht)} 고점 {p1(hv)}"
    who = '·'.join(pa['names'][:3])
    return f"장중  시가 {p1(o)} → {seq} → 마감 {p1(c)}\n   <i>테마를 끈 5종목 평균({e(who)} 등)</i>"


def story_blocks(P, S):
    """오늘 시장 이야기: 테마별 원인·장중 모양 / 장후 공시 / 외국인 현물·선물 / 정기변경"""
    j = P.get('judge') or {}
    jt = j.get('themes') or {}
    B = []
    if S.get('themes'):
        t = ['<b>■ 오늘 테마</b>  <i>네이버 테마, 대금·폭으로 고름</i>']
        for x in S['themes']:
            nm = tname(x['name'])
            tag = {'fade': '  <i>장중 올랐다 밀림</i>'}.get(x['kind'], '')
            t.append(f"\n<b>{e(nm)}  {p1(x['ret'])}</b>  <i>{x['n']}종목 · 대금 {x['tvx']:.1f}배</i>{tag}")
            if jt.get(x['name']) or jt.get(nm):
                t.append(f"<blockquote>{e(jt.get(x['name']) or jt.get(nm))}</blockquote>")
            pl = path_line(x.get('path'))
            judged = bool(jt.get(x['name']) or jt.get(nm))
            if pl and not judged:
                t.append(pl)
            tr = x.get('trigger')
            if tr:
                t.append(f"재료  {tr['t']} {e(tr['src'] or '')} <a href=\"{tr['url']}\">{e(tr['title'])}</a>")
                t.append('반응  ' + ' · '.join(f"{e(w['n'])} {p1(w['ch'])}" for w in tr['who'][:5]))
            lead = [z for z in x['lead'] if not tr or z['c'] not in {w['c'] for w in tr['who']}]
            if lead and not judged:
                t.append('크게 움직인 곳  ' + ' · '.join(
                    f"{e(z['n'])} {p1(z['ch'])}" + (f"(장중 {p1(z['hi'])})" if x['kind'] == 'fade' and z.get('hi') is not None else '')
                    for z in lead))
            al = [z for z in x['lead'] if z.get('alert7') or z.get('alert')]
            if x.get('alerts'):
                def atag(z):
                    a = z.get('alert7') or {}
                    k = '지정예고' if '예고' in a.get('title', '') else '지정' if a else ''
                    w0 = '경고' if '경고' in a.get('title', '') else '위험' if '위험' in a.get('title', '') else ''
                    return f"{e(z['n'])} {dc.md(P['date'][:5] + a['t'][:5])} 투자{w0} {k}" if a else e(z['n'])
                w = ' · '.join(atag(z) for z in al[:3])
                t.append(f"경보  최근 7일 경고·예고 {x['alerts']}/{x['n']}종목" + (f"  ({w})" if w else ''))
            for z in x['lead']:
                r = z.get('react')
                if r and abs(r['low_after'] - r['at']) >= 2:
                    t.append(f"장중 공시  {e(z['n'])} {r['t']} {e(r['title'][:30])} → 직전 {p1(r['at'])}, 뒤 저점 {p1(r['low_after'])}")
        B.append('\n'.join(t))

    if S.get('after'):
        t = ['<b>■ 장후 공시</b>  <i>시총 3,000억 이상, 시간외 = 정규장 종가 대비 18시 단일가</i>']
        if j.get('after'):
            t.append(f"<blockquote>{e(j['after'])}</blockquote>")
        for z in S['after'][:3]:
            ah = f"  시간외 <b>{p1(z['ah'])}</b>" if z.get('ah') is not None else ''
            t.append(f"· {e(z['n'])}  장중 {p1(z['ch'])}{ah}\n   {e(z['title'])}")
            th = z.get('theme')
            if th and th.get('path') and abs(z.get('ah') or 0) >= 5:
                pa = th['path']
                t.append(f"   같은 테마 {e(tname(th['name']))} {p1(th['ret'])}: 시가 {p1(pa['open'])} → "
                         f"{pa['hi'][0][:2]}:{pa['hi'][0][2:]} 고점 {p1(pa['hi'][1])} → 마감 {p1(pa['close'])}")
        B.append('\n'.join(t))

    F = S.get('futpos')
    if F:
        r, s5 = F['rows'][-1], F['sum5']
        ev = [x for x in P['events'] if x.get('dday') == 1]
        sub = []
        if any('FOMC' in x['name'] for x in ev):
            sub.append('FOMC 전날')
        if any('동시만기' in x['name'] for x in ev):
            sub.append('내일 동시만기 — 선물에 롤오버 섞임')
        prev = F['rows'][-2] if len(F['rows']) > 1 else None
        jo = lambda v: (f"{v / 10000:+.1f}조" if abs(v) >= 10000 else f"{v:+,.0f}억").replace('-', '−')  # noqa: E731
        t = [f"<b>■ 외국인 포지션</b>" + (f"  <i>{' · '.join(sub)}</i>" if sub else ''),
             f"현물  코스피 <b>{dc.eok(r['spot'])}</b> · 코스닥 {dc.eok(r['kq'])}",
             f"선물  <b>{sg0(r['fut'], '계약')}</b> ({jo(r['fut_eok'])})" + (f" · 전날 {sg0(prev['fut'], '계약')}" if prev and prev['fut'] is not None else ''),
             f"프로그램  {dc.eok(r['prog'])}",
             f"5일  현물 {jo(s5['spot'])} · 선물 {sg0(s5['fut'], '계약')} ({jo(s5['fut_eok'])})",
             f"→ 오늘: {F['tilt']}", f"→ {F['tilt5']}"]
        if j.get('futpos'):
            t.append(f"<blockquote>{e(j['futpos'])}</blockquote>")
        B.append('\n'.join(t))

    R = S.get('rebal')
    if R:
        t = [f"<b>■ {dc.md(R['effective'])} 지수 정기변경</b>  <i>{dc.md(R['rebalance'])} 종가에 패시브 매매</i>"]
        if j.get('rebal'):
            t.append(f"<blockquote>{e(j['rebal'])}</blockquote>")
        for I in R['idx']:
            more = I.get('aum_more') or {}
            t.append(f"\n<b>{I['name']}</b>  1배 ETF {I['aum'] / 10000:.1f}조 기준"
                     + ('  <i>(' + '·'.join(f"{k} {more[x] / 10000:.1f}조" for x, k in (('tr', 'TR'), ('lev', '레버리지')) if more.get(x)) + ' 별도)</i>'
                        if more.get('tr') or more.get('lev') else ''))
            t.append(f"편입 {len(I['new'])} · 유입 {I['new_sum']:,}억  /  편출 {len(I['out'])} · 유출 {I['out_sum']:,}억")
            t.append('· 유입  ' + ' · '.join(f"{e(z['n'])} {z['amt']:,}억" for z in I['new'][:5] if z['amt']))
            hot = sorted([z for z in I['new'] if (z.get('pe') or 0) >= 2], key=lambda z: -z['pe'])[:4]
            if hot:
                t.append('· 대금 대비 큼  ' + ' · '.join(f"{e(z['n'])} {z['pe']:.1f}배" for z in hot))
            t.append('· 유출  ' + ' · '.join(f"{e(z['n'])} {z['amt']:,}억({z['pe']:.1f}배)" if z.get('pe') else f"{e(z['n'])} {z['amt']:,}억"
                                             for z in I['out'][:4] if z['amt']))
        t.append(f"<i>예상 유입 = 1배 ETF 순자산 × 편입 후 비중, 배 = 20일 평균 거래대금 대비"
                 + (f" · 신한 추정과 차이 최대 {R['err']:.0f}%" if R.get('err') is not None else '') + '</i>')
        B.append('\n'.join(t))
    return B


def message(P, nh_rows, S=None):
    """두 통: [장 이야기(지수·결론·테마·장후 공시·외국인·정기변경), 신고가(업종 수급·신고가·장부·볼 곳·일정)]"""
    d = P['date']
    ks, kq = P['index']['KOSPI'], P['index']['KOSDAQ']
    tv = P['tv']['KOSPI']
    j = P.get('judge') or {}
    B = []                                   # 칸마다 한 덩어리, 칸 사이는 빈 줄

    conf = '  <i>KRX 확정 전</i>' if not P.get('confirmed') else ''
    ratio = f"\n거래대금 20일 평균의 {tv['today'] / tv['avg20']:.2f}배" if tv.get('avg20') else ''
    B.append(f"<b>{dc.md(d)}({dc.wd(d)}) 장 마감</b>{conf}\n\n"
             f"코스피  {ks['close']:,.2f}  <b>{dc.pct(ks['change_pct'], 2)}</b>\n"
             f"코스닥  {kq['close']:,.2f}  <b>{dc.pct(kq['change_pct'], 2)}</b>\n"
             f"외국인 {dc.eok(ks['frgn'])} · 기관 {dc.eok(ks['org'])} · 개인 {dc.eok(ks['ind'])}{ratio}")

    # 볼 곳: 일정이 걸린 장부 종목을 D-day 순으로, 그다음 같은 업종 묶음(돈맥 일일자료의 '그래서 어디를 보나요' 흐름만 참고)
    W = {w['c']: w for w in P['watch']}
    look, k = [], 0
    for L in P.get('look') or []:
        if L['kind'] == 'single' or k >= 4:
            continue
        names = [W[c] for c in L['items'] if c in W]
        if not names:
            continue
        k += 1
        head = f"{k}. {e(L['title'])}" + (f"  <b>D-{L['dday']}</b>" if L['kind'] == 'event' else f"  <i>{len(names)}종목</i>")
        by = {}
        for w in names[:6]:
            by.setdefault(w['state'], []).append(e(w['n']))
        look.append(head + ''.join(f"\n   {st}: {'·'.join(by[st])}" for st in ('이어짐', '쉬는 구간', '밀림') if st in by))
    if look:
        B.append('<b>■ 볼 곳</b>  <i>신고가 장부 종목을 일정·업종으로 묶음</i>\n' + '\n'.join(look))

    heads = [h for h in P['head'] if not re.match(r'(신고가|\d{1,2}/\d{1,2})', h)] if P.get('head_auto') else P['head']
    look_block = B.pop() if look else None
    B.append('<b>■ 결론</b>\n<blockquote>' + '\n\n'.join(sentences(h) for h in heads) + '</blockquote>')
    if j.get('recap'):
        B.append('<b>■ 어제 판단 점검</b>\n' + '\n'.join(f'· {e(x)}' for x in j['recap']))
    if j.get('next'):
        B.append('<b>■ 내일 볼 것</b>\n' + '\n'.join(f'{i}. {e(x)}' for i, x in enumerate(j['next'], 1)))
    B += story_blocks(P, S or {})
    A, B = B, [f"<b>{dc.md(d)}({dc.wd(d)}) 신고가·수급</b>"]

    ins = (P['sec'].get('in6') or P['sec']['in'])[:3]
    outs = (P['sec'].get('out6') or P['sec']['out'])[:3]
    B.append('<b>■ 업종 수급</b>  <i>외국인+기관</i>\n'
             + '들어옴\n' + '\n'.join(sec_line(z, j.get('why')) for z in ins)
             + '\n빠짐\n' + '\n'.join(sec_line(z, j.get('why')) for z in outs))

    nh = P['newhigh']['rows']
    big = [x for x in nh if x['ax'] in ('hist', 'w52')]
    t = [f"<b>■ 신고가 {len(nh)}</b>  <i>52주·역사적 {len(big)} / 60·120일 {len(nh) - len(big)}</i>"]
    if nh_rows:
        t.append('거래대금 2배 이상')
        t += [f"· {e(x['n'])}  <b>{dc.pct(x['ch'])}</b>  {x['vx']:.1f}배  <i>{e(short(x.get('w') or '-'))}</i>"
              for x in nh_rows]
    cnt = {}
    for x in nh:
        if x['ax'] in ('hist', 'w52'):
            continue
        g = '지주사' if re.search(r'(홀딩스|지주)$', x['n']) else short(x.get('w') or '기타')
        cnt[g] = cnt.get(g, 0) + 1
    top = sorted(cnt.items(), key=lambda z: -z[1])[:4]
    if top:
        t.append('60·120일 많은 업종')
        t.append('· ' + ' · '.join(f'{e(g)} {n}' for g, n in top))
    B.append('\n'.join(t))

    st = {}
    for w in P['watch']:
        st[w['state']] = st.get(w['state'], 0) + 1
    t = [f"<b>■ 신고가 장부</b>  <i>최근 20거래일 {len(P['watch'])}종목</i>",
         f"이어짐 {st.get('이어짐', 0)} · 쉬는 구간 {st.get('쉬는 구간', 0)} · 밀림 {st.get('밀림', 0)} · 끝 {len(P['ended'])}"]
    keep = sorted([w for w in P['watch'] if w['state'] == '이어짐'], key=lambda w: -(w.get('f20') or 0))[:4]
    if keep:
        t.append('이어짐 중 20일 수급 많은 곳 <i>(첫 신고가일부터 수익률)</i>')
        t += [f"· {e(w['n'])}  {dc.md(w['first'])}부터 {dc.pct(w.get('since'))} · 20일 {dc.eok(w['f20'])}"
              for w in keep if w.get('f20')]
    ended = sorted(P['ended'], key=lambda z: (z.get('last') or '', -(z.get('dd') or 0)), reverse=True)[:3]
    if ended:
        t.append('최근 끝 <i>(최고 대비 −15% 넘게 밀리면 끝)</i>')
        t += [f"· {e(z['n'])}  최고 대비 {dc.pct(z['dd'])}  <i>{dc.md(z['first'])} 첫 신고가</i>" for z in ended]
    B.append('\n'.join(t))

    ev = [x for x in P['events'] if 0 < (x.get('dday') or 0) <= 2]
    un = [u for u in P['ipo'].get('unlock_next', []) if u['d'] > d and (u['val'] >= 100 or u['pct'] >= .1)][:2]
    items = [(x['d'], x['t'] if x['t'] not in ('', '00:00') else '', e(x['name'])) for x in ev[:4]]
    items += [(u['d'], '', f"{e(u['n'])} 보호예수 해제 {u['val']:,.0f}억 ({u['pct'] * 100:.1f}%)") for u in un]
    if items:
        t = ['<b>■ 남은 일정</b>']
        last = None
        for dd_, tt, nm in sorted(items, key=lambda z: (z[0], z[1] or '99')):
            if dd_ != last:
                t.append(f'{dc.md(dd_)}({dc.wd(dd_)})')
                last = dd_
            t.append(f"· {tt + '  ' if tt else ''}{nm}")
        B.append('\n'.join(t))
    # 둘째 통은 데일리 탭과 같은 순서: 볼 곳 → 업종 수급 → 신고가 장부 → 남은 일정 → 오늘 신고가
    rank = lambda b: next((i for i, k in enumerate(('■ 볼 곳', '■ 업종 수급', '■ 신고가 장부', '■ 남은 일정', '■ 신고가')) if k in b[:40]), -1)  # noqa: E731
    B = [B[0]] + sorted(([look_block] if look_block else []) + B[1:], key=rank)
    B.append(f'<a href="{PUBLIC_URL}{d}">범스보드 데일리 전체 보기</a>\n<i>판단 재료, 매수·매도 권유 아님</i>')
    return pack(A) + pack(B)


def pack(blocks, cap=3900):
    """칸 덩어리를 텔레그램 한 통(4,096자) 안으로 묶는다. 넘치면 칸 경계에서 다음 통으로"""
    out, cur = [], ''
    for b in blocks:
        if cur and len(cur) + 2 + len(b) > cap:
            out.append(cur)
            cur = b
        else:
            cur = f'{cur}\n\n{b}' if cur else b
    if cur:
        out.append(cur)
    return out


def preview(msg, imgs, path):
    body = '</div><div class="b">'.join(msg)
    pics = ''.join(f'<img src="{p.name}">' for p in imgs)
    path.write_text(f"""<!doctype html><meta charset="utf-8"><title>데일리 텔레그램 미리보기</title>
<style>body{{background:#8fa7b8;margin:0;padding:24px;font:15px/1.45 -apple-system,'Apple SD Gothic Neo',sans-serif}}
.w{{max-width:400px;margin:auto}}.b{{background:#fff;border-radius:14px;padding:10px 12px;margin-bottom:10px;
box-shadow:0 1px 1px rgba(0,0,0,.15);white-space:pre-wrap}}
blockquote{{margin:4px 0;padding:2px 0 2px 10px;border-left:3px solid #2481cc;background:#eef5fb;border-radius:4px;white-space:pre-wrap}}img{{width:100%;border-radius:10px;display:block;margin-bottom:6px}}
a{{color:#2481cc}}</style><div class="w"><div class="b">{body}</div><div class="b">{pics}</div></div>""",
                    encoding='utf-8')


def send(msg, imgs, out):
    import requests
    import config  # noqa: F401  (.env → 환경변수)
    from flow_intraday import tg_target
    tok, chat = tg_target()
    if not tok or not chat:
        print('봇 열쇠·방이 없어 보내지 않음')
        return 1
    api = f'https://api.telegram.org/bot{tok}'
    for m in msg:
        r = requests.post(f'{api}/sendMessage', timeout=30,
                          data={'chat_id': chat, 'text': m, 'parse_mode': 'HTML', 'disable_web_page_preview': 'true'})
        if r.status_code != 200 or not r.json().get('ok'):
            print(f'글 보내기 실패 HTTP {r.status_code} {r.text[:200]}')
            return 1
    media = [{'type': 'photo', 'media': f'attach://p{i}'} for i in range(len(imgs))]
    files = {f'p{i}': (p.name, p.read_bytes(), 'image/png') for i, p in enumerate(imgs)}
    r = requests.post(f'{api}/sendMediaGroup', timeout=60, data={'chat_id': chat, 'media': json.dumps(media)}, files=files)
    if r.status_code != 200 or not r.json().get('ok'):
        print(f'그림 보내기 실패 HTTP {r.status_code}')
        return 1
    from datetime import datetime
    (out / 'sent.txt').write_text(datetime.now().isoformat(timespec='seconds'), encoding='utf-8')
    print(f'보냄: 글 {len(msg)}통 + 그림 {len(imgs)}장')
    return 0


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if args:
        d = args[0]
    else:
        d = json.loads((PAGE / 'dates.json').read_text())[-1] if (PAGE / 'dates.json').exists() else None
        d = d if isinstance(d, str) else sorted(p.stem for p in PAGE.glob('20*.json'))[-1]
    P = json.loads((PAGE / f'{d}.json').read_text(encoding='utf-8'))
    out = ROOT / 'logs' / 'daily' / date.fromisoformat(d).strftime('%y%m%d') / 'tg'
    out.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(ROOT / 'db' / 'dashboard.db')
    snap = conn.execute('SELECT t, frgn, org, ind, prog FROM index_snap WHERE date=? AND code=? ORDER BY t',
                        (d, 'KOSPI')).fetchall()
    snap = [s for s in snap if any(v for v in s[1:4])]

    nh_rows = sorted([x for x in P['newhigh']['rows'] if x['ax'] in ('hist', 'w52') and (x.get('vx') or 0) >= dc.VOL_X],
                     key=lambda x: -x['vx'])[:NH_MAX]
    style()
    imgs = [out / '1_flow.png', out / '2_money.png']
    fig_flow(P, snap, imgs[0])
    fig_money(P, imgs[1])
    if nh_rows:
        imgs.append(out / '3_nh.png')
        fig_nh(nh_rows, d, conn, imgs[2])
    import daily_story
    S = daily_story.build(d, fresh='--fresh' in sys.argv, offline='--offline' in sys.argv,
                          prefer=list(((P.get('judge') or {}).get('themes') or {}).keys()) or None)
    msg = message(P, nh_rows, S)
    for i, m in enumerate(msg, 1):
        (out / f'msg{i}.html').write_text(m, encoding='utf-8')
    preview(msg, imgs, out / 'preview.html')
    print(f"{out}  글 {' + '.join(str(len(m)) for m in msg)}자 · 그림 {len(imgs)}장")
    if any(len(m) > 4000 for m in msg):
        print('한 통이 4,000자를 넘음 — 텔레그램 한도(4,096) 확인')
    if '--send' in sys.argv:
        if (out / 'sent.txt').exists() and '--force' not in sys.argv:
            print('이미 보낸 날 (다시 보내려면 --force)')
            return 0
        return send(msg, imgs, out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
