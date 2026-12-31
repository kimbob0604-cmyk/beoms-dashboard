"""
장 마감 데일리 차트와 PDF → logs/daily/YYMMDD/report/

  python3 daily_report.py 2026-12-29            # 차트 c1~c6.png, 장마감_YYMMDD.pdf, pages/ (확인용 그림)
  python3 daily_report.py 2026-12-29 --charts   # 차트만

읽는 것: public/data/daily/{날짜}.json(daily_page), db/dashboard.db(분봉, 투자자), db/highs.db(nh_reason 이 찾은 신고가 이유)
차트 틀은 위클리와 같은 ~/.claude/skills/gs-exhibit 를 불러 쓴다. 폭만 7.2인치로 줄여 휴대폰에서도 글자가 읽히게 한다.
차트 제목은 그날 숫자로 만든 결론 한 줄이다. 종목 이름이 매일 바뀌어 차트 글은 한국어로 쓴다.
PDF 는 크롬으로 찍고 작성자, 만든 프로그램 칸은 비운다.
"""
import html
import json
import os
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, os.path.expanduser('~/.claude/skills/gs-exhibit'))
import gs_exhibit as gs  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

import daily_close as dc  # noqa: E402
import market_days
from daily_tg import short  # noqa: E402

ROOT = Path(__file__).resolve().parent
PAGE = ROOT / 'public' / 'data' / 'daily'
W = 7.2
SRC = '자료: 범스보드(한국거래소, 네이버 금융 집계)'
AX = {'hist': 0, 'w52': 1, 'd120': 2, 'd60': 3}
GCOL = {'확인': gs.NAVY, '연결': gs.PALE, '수급': gs.LIGHT}
MAX_NH = 6


def e(s):
    return html.escape(str(s if s is not None else ''), quote=True)


def dot(s):
    """화면 글에서 가운뎃점과 화살표를 걷어낸다"""
    return re.sub(r'\s*→\s*', ', ', re.sub(r'\s*[·ㆍ]\s*', ', ', str(s or '')))


def exhibit(title, note=None, **k):
    gs.WIDTH, gs.NOTE = W, '주: '
    gs.check_lang = lambda *a: []                    # 위클리는 영어 차트라 한글을 알리지만 여기는 한국어 차트다
    return gs.Exhibit(title, SRC, note, **k)


def xm(t):
    h, m = map(int, t.split(':'))
    return (h - 9) * 60 + m


def clock(ax):
    ax.set_xticks([0, 60, 120, 180, 240, 300, 390], ['9시', '10', '11', '12', '13', '14', '15:30'])
    ax.set_xlim(0, 392 * 1.2)


def spread(vals, gap):
    """끝 이름표가 겹치지 않게 위아래로 벌린 자리"""
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    out = list(vals)
    for a, b in zip(order, order[1:]):
        out[b] = max(out[b], out[a] + gap)
    shift = sum(out) / len(out) - sum(vals) / len(vals)
    return [v - shift for v in out]


# ───────────────────────── 차트 ─────────────────────────
def c_index(P, conn, path):
    d, ks, kq = P['date'], P['index']['KOSPI'], P['index']['KOSDAQ']
    pos = (ks['close'] - ks['low']) / ((ks['high'] - ks['low']) or 1)
    where = '고가 부근에서 마감' if pos >= .9 else '저가 부근에서 마감' if pos <= .1 else f'하루 범위의 {pos * 100:.0f}% 자리에서 마감'
    ex = exhibit(f"코스피 {dc.pct(ks['change_pct'], 2)}, 코스닥 {dc.pct(kq['change_pct'], 2)}. 코스피는 {where}", h=4.0, unit='전일 종가 대비 (%)')
    ax, ends = ex.ax, []
    for code, x, col, nm in (('KOSPI', ks, gs.NAVY, '코스피'), ('KOSDAQ', kq, gs.SKY, '코스닥')):
        m = [(xm(t), (p / x['prev'] - 1) * 100) for t, p in conn.execute(
            "SELECT t, price FROM index_minute WHERE date = ? AND code = ? AND price IS NOT NULL AND t <= '15:30' ORDER BY t", (d, code))]
        if not m:
            m = [(xm(t), v) for t, v in x['path'] if t <= '15:30']
        ax.plot(*zip(*m), color=col, lw=1.7, zorder=3)
        ax.plot([390], [x['change_pct']], 'o', color=col, ms=5, zorder=4, clip_on=False)
        ends.append((nm, x['change_pct'], col))
        if code == 'KOSPI':
            (a, lo), (b, hi) = min(m, key=lambda z: z[1]), max(m, key=lambda z: z[1])
            for t, v, w, dy in ((a, lo, '저점', -11), (b, hi, '고점', 11)):
                if t < 360:                       # 장 끝의 고점과 저점은 끝값 이름표와 같은 말이라 적지 않는다
                    ax.plot([t], [v], 'o', color=col, ms=4.5, zorder=4)
                    gs.label(ax, t, v, f'{w} {9 + t // 60}:{t % 60:02d} {v:+.2f}%', gs.SUB, ha='left' if t < 60 else 'center', dy=dy, size=9.5, weight='medium')
    ax.axhline(0, color=gs.GRAY, lw=1, ls=(0, (5, 3)), zorder=1)
    ax.margins(y=.14)
    lo, hi = ax.get_ylim()
    for (nm, v, col), y in zip(ends, spread([z[1] for z in ends], (hi - lo) * .075)):
        gs.label(ax, 390, y, f'{nm} {v:+.2f}%', col, dx=8, size=10.5)
    clock(ax)
    return ex.save(path)


def snaps(conn, d, code='KOSPI'):
    """장중 투자자 누적. 한 주체만 빈 채 들어온 시각(12/29 09:42 처럼)은 0 이 아니라 못 받은 것이라 뺀다"""
    out = []
    for t, f, o, i in conn.execute('SELECT t, frgn, org, ind FROM index_snap WHERE date = ? AND code = ? ORDER BY t', (d, code)):
        v = [f or 0, o or 0, i or 0]
        if any(v) and not (0 in v and abs(sum(v)) > 300):
            out.append((t, *v))
    return out


def c_investor(P, conn, path):
    ks = P['index']['KOSPI']
    who = sorted((('외국인', ks['frgn']), ('기관', ks['org']), ('개인', ks['ind'])), key=lambda z: -(z[1] or 0))
    buy, sell = [z for z in who if (z[1] or 0) > 0], [z for z in who[::-1] if (z[1] or 0) < 0]
    say = lambda zs: ', '.join(f'{n} {dc.eok(v)}' for n, v in zs)  # noqa: E731
    ex = exhibit(f"코스피 산 쪽: {say(buy) or '없음'}. 판 쪽: {say(sell) or '없음'}", '점은 마감 뒤 확정 집계. 장중 집계에 없는 마감 동시호가와 시간외가 더해져 선 끝과 다르다.', h=4.15, unit='누적 순매수 (억원)')
    ax, s = ex.ax, snaps(conn, P['date'])
    live, ends = [z for z in s if z[0] < '15:30'], []
    for k, nm, key, col in ((1, '외국인', 'frgn', gs.NAVY), (2, '기관', 'org', gs.SKY), (3, '개인', 'ind', gs.GRAY)):
        v = ks[key] or 0
        if live:
            ax.step([xm(z[0]) for z in live], [z[k] for z in live], where='post', color=col, lw=1.7, zorder=3)
            ax.plot([xm(live[-1][0]), 390], [live[-1][k], v], color=col, lw=1.2, ls=(0, (1.5, 1.5)), zorder=3)
        ax.plot([390], [v], 'o', color=col, ms=5.5, zorder=4)
        ends.append((nm, v, col))
    ax.axhline(0, color=gs.GRAY, lw=1, ls=(0, (5, 3)), zorder=1)
    ax.margins(y=.1)
    lo, hi = ax.get_ylim()
    for (nm, v, col), y in zip(ends, spread([z[1] for z in ends], (hi - lo) * .075)):
        gs.label(ax, 390, y, f'{nm} {v:+,.0f}', col, dx=8, size=10.5)
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f'{v:,.0f}'))
    clock(ax)
    return ex.save(path)


def rank(ax, names, vals, texts):
    gs.hbars(ax, names, vals, colors=[gs.NAVY if v > 0 else gs.PALE for v in vals], size=10)
    for t, s in zip([t for t in ax.texts if t.get_gid() == 'label'], texts):
        t.set_text(s)
    lo, hi = min(0, *vals), max(0, *vals)
    span = (hi - lo) or 1
    ax.set_xlim(lo - (span * .34 if lo < 0 else 0), hi + (span * .34 if hi > 0 else 0))
    ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f'{v:,.0f}'))


def c_sector(P, path):
    ins, outs = (P['sec'].get('in6') or P['sec']['in'])[:5], (P['sec'].get('out6') or P['sec']['out'])[:5]
    rows = ins + outs[::-1]
    t = f"외국인과 기관은 {short(ins[0]['g'])} {dc.eok(ins[0]['amt'])} 샀고, {short(outs[0]['g'])} {dc.eok(outs[0]['amt'])} 팔았음" if ins and outs else '업종별 외국인과 기관 순매수'
    ex = exhibit(t, '괄호는 같은 방향이 이어진 거래일 수(이틀 이상). 순매수 수량에 정규장 종가를 곱한 값.', h=4.6, left=1.25, xunit='외국인과 기관 순매수 합계 (억원), 상위 5와 하위 5')
    st = lambda z: f" ({abs(z['streak'])}일)" if abs(z.get('streak') or 0) >= 2 else ''  # noqa: E731
    rank(ex.ax, [dot(short(z['g'])) for z in rows], [z['amt'] for z in rows], [f"{z['amt']:+,.0f}{st(z)}" for z in rows])
    return ex.save(path)


def c_contrib(P, path):
    con = sorted(P['contrib'], key=lambda z: -z['pt'])
    con = con[:5] + con[-5:] if len(con) > 10 else con
    ks = P['index']['KOSPI']
    diff = ks['close'] - ks['prev']
    top = sorted(con, key=lambda z: -z['pt'] * (1 if diff >= 0 else -1))[:2]
    ex = exhibit(f"코스피 {diff:+.1f}pt 가운데 {top[0]['n']}, {top[1]['n']} 둘이 {sum(z['pt'] for z in top):+.1f}pt", '시가총액 비중과 등락률로 계산한 추정.', h=4.6, left=1.75, xunit='코스피 기여 (pt), 상위 5와 하위 5')
    rank(ex.ax, [f"{z['n']} {z['ch']:+.1f}%" for z in con], [z['pt'] for z in con], [f"{z['pt']:+.1f}" for z in con])
    return ex.save(path)


def c_reason(rows, path):
    by = {}
    for x in rows:
        by.setdefault(x['cat'], {g: 0 for g in GCOL})[x['grade']] += 1
    cats = sorted(by, key=lambda c: -sum(by[c].values()))
    g = {k: sum(by[c][k] for c in cats) for k in GCOL}
    ex = exhibit(f"신고가 {len(rows)}종목의 이유: {', '.join(f'{c} {sum(by[c].values())}' for c in cats[:3])}",
                 f"확인 = 그 종목을 다룬 공시, 기사, 리포트가 있음({g['확인']}). 연결 = 테마, 업종, 최근 재료로 이어 봄({g['연결']}). 수급 = 재료를 못 찾아 숫자로만 설명({g['수급']}).",
                 h=1.75 + .29 * len(cats), left=1.15, xunit='종목 수')
    y = np.arange(len(cats))[::-1]
    left = np.zeros(len(cats))
    for k, col in GCOL.items():
        v = np.array([by[c][k] for c in cats])
        ex.ax.barh(y, v, left=left, color=col, height=.7, edgecolor='#4A5A68', linewidth=.4, label=k, zorder=3)
        left += v
    for i, c in zip(y, cats):
        gs.label(ex.ax, sum(by[c].values()), i, str(sum(by[c].values())), gs.INK, dx=4, size=10, weight='medium')
    ex.ax.set_yticks(y, cats, fontsize=10)
    ex.ax.set_xlim(0, left.max() * 1.12)
    ex.ax.xaxis.set_major_locator(plt.MaxNLocator(integer=True))
    ex.ax.legend(loc='lower right', frameon=False, fontsize=10)
    return ex.save(path)


def c_candles(rows, d, conn, path):
    pick = sorted([x for x in rows if x['ax'] in ('hist', 'w52') and (x.get('vx') or 0) >= dc.VOL_X], key=lambda x: -x['vx'])[:MAX_NH]
    if not pick:
        return None
    nr = (len(pick) + 1) // 2
    h = 1.25 + 2.55 * nr
    ex = exhibit(f"52주 이상 신고가에 거래까지 붙은 {len(pick)}종목. {pick[0]['n']} 거래 평소의 {pick[0]['vx']:.1f}배",
                 f"최근 6개월 일봉. 점선은 직전 고점, 아래 막대는 거래량. 거래가 20일 평균의 {dc.VOL_X:g}배 이상인 종목만.", h=h, ncols=0, axtitle=True)
    part = 0
    cell_h, cw = (ex.top - ex.bottom + .35) / nr, (W - .55 - .1 - .5) / 2
    for k, x in enumerate(pick):
        bars = dc.db_daily(conn, x['c'], d, 125)
        full = bars and bars[-1][0] == d and bars[-1][1] is not None
        if not full and x.get('bar'):
            bars = [b for b in bars if b[0] != d] + [(d, *x['bar'])]
            full = True
        part += not full
        x0, y1 = .55 + (k % 2) * (cw + .5), ex.top + .3 - (k // 2) * cell_h
        a = ex.fig.add_axes([x0 / W, (y1 - cell_h + .72) / h, cw / W, (cell_h - 1.2) / h])
        v = ex.fig.add_axes([x0 / W, (y1 - cell_h + .4) / h, cw / W, .3 / h], sharex=a)
        for z in (a, v):
            gs.frame(z)
            z.tick_params(labelsize=8.5)
        dc.candle(a, bars, x.get('prior_high'), '')
        for t in list(a.texts):
            t.remove()
        if not full:                                     # 오늘 시가와 고저를 못 받은 날은 봉 대신 종가 점
            a.plot([len(bars) - 1], [bars[-1][4]], 'o', color=dc.UP if (x['ch'] or 0) > 0 else dc.DN, ms=4, zorder=5)
        a.tick_params(labelsize=8.5, labelbottom=False)
        a.yaxis.set_major_locator(plt.MaxNLocator(4))
        a.yaxis.set_major_formatter(plt.FuncFormatter(lambda v_, _: f'{v_ / 10000:g}만' if v_ >= 10000 else f'{v_:,.0f}'))
        vol = [b[5] or 0 for b in bars]
        v.bar(range(len(bars)), vol, color=['#C4C9CE'] * (len(bars) - 1) + [gs.NAVY], width=.8, lw=0)
        v.set_yticks([])
        dc.month_ticks(v, bars)
        v.tick_params(labelsize=8.5)
        top = (y1 - .16) / h
        ex.fig.text(x0 / W, top, x['n'], fontsize=11, fontweight='bold', va='center')
        ex.fig.text((x0 + cw) / W, top, dc.pct(x['ch']), fontsize=11, fontweight='bold', va='center', ha='right', color=dc.UP if (x['ch'] or 0) > 0 else dc.DN)
        ex.fig.text(x0 / W, top - .19 / h, f"{dc.mcap(x['mc'])}, {dot(short(x.get('w') or ''))}, {dc.AXLBL[x['ax']]}, {x['cat']}", fontsize=8.8, color=gs.SUB, va='center')
        ex.fig.text((x0 + cw) / W, top - .19 / h, f"거래 {x['vx']:.1f}배", fontsize=8.8, color=gs.SUB, va='center', ha='right')
    if part:
        ex.fig.text(1 - .02 / W, .09 / h, f'오늘 값이 점인 종목은 시가와 고저가 아직 없음({part}종목)', fontsize=8.5, color=gs.SUB, ha='right', va='baseline')
    return ex.save(path)


# ───────────────────────── 자료 ─────────────────────────
def reasons(d, market='kr', db=None):
    f = db or ROOT / 'db' / 'highs.db'
    if not Path(f).exists():
        return {}
    c = sqlite3.connect(f)
    try:
        return {r[0]: dict(zip(('cat', 'url', 'line', 'grade', 'src'), r[1:])) for r in c.execute(
            "SELECT code, cat, url, line, grade, src FROM reason WHERE market = ? AND date = ? AND line <> ''", (market, d))}
    except sqlite3.OperationalError:
        return {}
    finally:
        c.close()


def high_rows(P):
    """신고가 줄에 이유를 붙인다. 이유가 아직 없으면 그렇다고 적는다"""
    why = reasons(P['date'])
    none = {'cat': '아직 안 찾음', 'url': '', 'line': '이유 찾기가 아직 돌지 않음', 'grade': '수급', 'src': ''}
    rows = [{**x, **why.get(x['c'], none)} for x in P['newhigh']['rows']]
    rows.sort(key=lambda x: (AX.get(x['ax'], 9), -(x.get('vx') or 0)))
    return rows


def groups(rows):
    """이유 분류별 묶음, 종목이 많은 분류부터"""
    by = {}
    for x in rows:
        by.setdefault(x['cat'], []).append(x)
    return sorted(by.items(), key=lambda z: (z[0] in ('수급', '기술적 돌파'), -len(z[1])))


def brief(P):
    """맨 앞 요약. 판단 줄(judge.brief)이 없으면 숫자로 만든다"""
    b = (P.get('judge') or {}).get('brief')
    if b and b.get('one'):
        return b
    ks, ins, outs = P['index']['KOSPI'], (P['sec'].get('in6') or P['sec']['in']), (P['sec'].get('out6') or P['sec']['out'])
    return {'one': f"코스피 {dc.pct(ks['change_pct'], 2)}, 외국인 {dc.eok(ks['frgn'])}, 기관 {dc.eok(ks['org'])}",
            'why': [{'h': '들어온 돈', 't': ', '.join(f"{short(z['g'])} {dc.eok(z['amt'])}" for z in ins[:3])},
                    {'h': '빠진 돈', 't': ', '.join(f"{short(z['g'])} {dc.eok(z['amt'])}" for z in outs[:3])}],
            'next': []}


# ───────────────────────── PDF ─────────────────────────
CSS = """
@page{size:A4;margin:13mm 13mm 14mm}
*{box-sizing:border-box}body{margin:0;font:10.2pt/1.55 Pretendard,'Apple SD Gothic Neo',sans-serif;color:#111;word-break:keep-all;overflow-wrap:anywhere}
header{display:flex;justify-content:space-between;align-items:flex-end;border-bottom:2.5px solid #003A64;padding-bottom:6px}
h1{font-size:21pt;margin:0;letter-spacing:-.02em;line-height:1.2}header span{font-size:9pt;color:#555}
h2{font-size:13.5pt;margin:18px 0 6px;color:#003A64;break-after:avoid}h2.brk{margin-top:0}h3{font-size:10.6pt;margin:12px 0 3px;break-after:avoid}
.one{font-size:15.5pt;font-weight:700;line-height:1.42;margin:14px 0 12px;letter-spacing:-.01em}
.nums{display:grid;grid-template-columns:repeat(6,1fr);border-top:1px solid #9a9a9a;border-bottom:1px solid #9a9a9a}
.nums div{padding:7px 0 7px 9px;border-left:1px solid #ddd}.nums div:first-child{border:0;padding-left:0}.nums b{display:block;font-size:12.5pt;line-height:1.25}.nums i{font-style:normal;font-size:8.6pt;color:#555;display:block}
.up{color:#C0392B}.dn{color:#2E5EAA}
table{border-collapse:collapse;width:100%;font-size:9.1pt;line-height:1.42}th{text-align:left;font-weight:700;border-bottom:1.3px solid #111;padding:4px 6px 4px 0;font-size:8.7pt}
td{border-bottom:1px solid #e2e2e2;padding:4.5px 6px 4.5px 0;vertical-align:top}tr{break-inside:avoid}.r{text-align:right;white-space:nowrap}.nw{white-space:nowrap}
td b{font-weight:700}.g{font-size:8.2pt;white-space:nowrap;padding:0 5px;border-radius:2px;display:inline-block}.g0{background:#003A64;color:#fff}.g1{background:#AED1EF}.g2{background:#E4E4E4}
.why td:first-child{width:23mm;font-weight:700}.why td{font-size:10.4pt;padding:6px 8px 6px 0}
figure{margin:0 0 12px;break-inside:avoid}figure img{width:100%;display:block}
a{color:#003A64}.s{color:#555;font-size:8.4pt}ul{margin:4px 0;padding-left:15px}li{margin:3px 0}p{margin:4px 0 8px}.brk{break-before:page}
thead{display:table-header-group}.cat td{background:#EEF4FA;font-weight:700;border-bottom:1px solid #9a9a9a}
"""


def cls(v):
    return 'up' if (v or 0) > 0 else 'dn' if (v or 0) < 0 else ''


def fig(p):
    return f'<figure><img src="{p.name}"></figure>' if p and Path(p).exists() else ''


def page(P, rows, imgs):
    d, ks, kq, tv, j, b = P['date'], P['index']['KOSPI'], P['index']['KOSDAQ'], P['tv']['KOSPI'], P.get('judge') or {}, brief(P)
    S = P.get('story') or {}
    ratio = f"{tv['today'] / tv['avg20']:.2f}배" if tv.get('avg20') and tv.get('today') else ''
    num = lambda k, v, s, c='': f'<div><i>{k}</i><b class="{c}">{v}</b><i>{s}</i></div>'  # noqa: E731
    H = [f"<header><h1>{dc.md(d)}({dc.wd(d)}) 장 마감</h1><span>{'한국거래소 확정 종가' if P.get('confirmed') else '한국거래소 확정 전'}, {P['built'][5:16].replace('T', ' ').replace('-', '/')} 작성</span></header>",
         f"<p class='one'>{e(dot(b['one']))}</p><div class='nums'>",
         num('코스피', f"{ks['close']:,.2f}", dc.pct(ks['change_pct'], 2), cls(ks['change_pct'])), num('코스닥', f"{kq['close']:,.2f}", dc.pct(kq['change_pct'], 2), cls(kq['change_pct'])),
         *(num(n, dc.eok(ks[k]), '코스피 현물', cls(ks[k])) for n, k in (('외국인', 'frgn'), ('기관', 'org'), ('개인', 'ind'))),
         num('거래대금', ratio or '없음', '코스피, 20일 평균 대비'), '</div>']
    H.append("<h2>오늘 무엇이 움직였나</h2><table class='why'>" + ''.join(f"<tr><td>{e(dot(x['h']))}</td><td>{e(dot(x['t']))}</td></tr>" for x in b['why']) + '</table>')
    if b.get('next'):
        H.append(f"<h2>{market_days.next_label(d, P.get('next_day'))} 확인할 것</h2>" + '<table><thead><tr><th style="width:30%">무엇을</th><th style="width:35%">이러면 이어짐</th><th>이러면 꺾임</th></tr></thead>'
                 + ''.join(f"<tr><td><b>{e(dot(x['what']))}</b></td><td>{e(dot(x['up']))}</td><td>{e(dot(x['down']))}</td></tr>" for x in b['next']) + '</table>')
    if j.get('recap'):
        H.append(f"<h2>{market_days.prev_label(d, P.get('prev'))} 적어 둔 것, 오늘 결과</h2><ul>" + ''.join(f'<li>{e(dot(x))}</li>' for x in j['recap']) + '</ul>')
    H.append('<h2 class="brk">장 흐름</h2>' + fig(imgs['c1']) + fig(imgs['c2']))
    if j.get('futpos'):
        H.append(f"<h3>외국인 선물까지 보면</h3><p>{e(dot(j['futpos']))}</p>")
    H.append('<h2 class="brk">돈의 방향</h2>' + fig(imgs['c3']) + fig(imgs['c4']))
    if S.get('themes'):
        H.append('<h2 class="brk">오늘 테마</h2><table><thead><tr><th style="width:27%">테마</th><th class="r">평균</th><th class="r" style="padding-right:12px">상승</th><th>왜, 어떻게 움직였나</th></tr></thead>')
        for t in S['themes']:
            tr = t.get('trigger') or {}
            link = f'<br><span class="s">{e(tr.get("t"))} {e(tr.get("src"))} <a href="{e(tr["url"])}">{e(dot(tr["title"]))}</a></span>' if tr.get('url') else ''
            H.append(f"<tr><td><b>{e(dot(t['name']))}</b></td><td class='r {cls(t['ret'])}'>{dc.pct(t['ret'])}</td><td class='r' style='padding-right:12px'>{t['up']}/{t['n']}</td>"
                     f"<td>{e(dot((j.get('themes') or {}).get(t['name']) or '판단 줄 없음'))}{link}</td></tr>")
        H.append('</table>')
    if j.get('after'):
        H.append(f"<h3>장 마감 뒤 공시</h3><p>{e(dot(j['after']))}</p>")
    H.append(f"<h2>신고가 {len(rows)}종목, 왜 올랐나</h2>" + fig(imgs['c5']))
    H.append(('<h2 class="brk">거래까지 붙은 52주 이상 신고가</h2>' + fig(imgs['c6'])) if imgs.get('c6') else '')
    H.append('<h2 class="brk">신고가 전 종목과 이유</h2><table><thead><tr><th style="width:21%">종목</th><th class="r">등락</th><th class="r">시총</th><th class="r">거래</th><th class="nw" style="padding-left:8px">고점</th><th style="width:47%">이유</th><th>확실함</th></tr></thead>')
    for cat, xs in groups(rows):
        H.append(f"<tr class='cat'><td colspan='7'>{e(cat)} {len(xs)}종목</td></tr>")
        for x in xs:
            src = f' <a class="s" href="{e(x["url"])}">{e(x["src"])}</a>' if x['url'] else f' <span class="s">{e(x["src"])}</span>' if x['src'] else ''
            H.append(f"<tr><td><b>{e(x['n'])}</b><br><span class='s'>{e(dot(short(x.get('w') or '')))}</span></td><td class='r {cls(x['ch'])}'>{dc.pct(x['ch'])}</td><td class='r'>{dc.mcap(x['mc'])}</td>"
                     f"<td class='r'>{(format(x['vx'], '.1f') + '배') if x.get('vx') else ''}</td><td class='nw' style='padding-left:8px'>{dc.AXLBL.get(x['ax'], '')}</td><td>{e(dot(x['line']))}{src}</td>"
                     f"<td><span class='g g{list(GCOL).index(x['grade'])}'>{x['grade']}</span></td></tr>")
    H.append('</table><p class="s">확인 = 그 종목을 다룬 최근 공시, 기사, 리포트가 있음. 연결 = 같은 날 오른 테마나 업종, 최근 한 달 재료로 이어 본 것. 수급 = 재료를 못 찾아 수급과 가격 숫자로만 설명한 것. '
             '이유는 AI 가 찾아 쓰고 주소와 숫자를 코드로 대조했음. 거래는 20일 평균 대비, 시총 1,000억 이상, 종가 기준. 매수나 매도 권유가 아님.</p>')
    return f"<!doctype html><html lang='ko'><meta charset='utf-8'><title>{dc.md(d)} 장 마감</title><style>{CSS}</style><body>{''.join(H)}</body></html>"


def make_pdf(src: Path, out: Path, title: str):
    from playwright.sync_api import sync_playwright
    import pymupdf
    raw = out.with_suffix('.raw.pdf')
    with sync_playwright() as p:
        try:
            br = p.chromium.launch(channel='chrome')
        except Exception:
            br = p.chromium.launch()
        pg = br.new_page()
        pg.goto(src.as_uri(), wait_until='load')
        pg.evaluate('document.fonts.ready')
        pg.pdf(path=str(raw), prefer_css_page_size=True, print_background=True, display_header_footer=True, header_template='<span></span>',
               footer_template='<div style="width:100%;text-align:center;font-size:7.5px;color:#777"><span class="pageNumber"></span> / <span class="totalPages"></span></div>')
        br.close()
    doc = pymupdf.open(raw)
    doc.set_metadata({'title': title, 'author': '', 'subject': '', 'keywords': '', 'creator': '', 'producer': ''})
    doc.del_xml_metadata()
    tmp = out.with_suffix('.tmp.pdf')
    doc.save(tmp, garbage=4, deflate=True)
    n = len(doc)
    doc.close()
    tmp.replace(out)
    raw.unlink()
    pages = out.parent / 'pages'
    pages.mkdir(exist_ok=True)
    for f in pages.glob('*.png'):
        f.unlink()
    with pymupdf.open(out) as doc:
        for i, pg in enumerate(doc, 1):
            pg.get_pixmap(dpi=80).save(pages / f'{i}.png')
    return n


def folder(d):
    return ROOT / 'logs' / 'daily' / date.fromisoformat(d).strftime('%y%m%d') / 'report'


def files(d):
    """보낼 것: (차트 목록, PDF). 없는 것은 뺀다"""
    f = folder(d)
    pdf = f / f"장마감_{f.parent.name}.pdf"
    return [p for p in (f / f'c{i}.png' for i in (1, 2, 3, 4, 5, 6)) if p.exists()], pdf if pdf.exists() else None


def build(d, pdf=True):
    P = json.loads((PAGE / f'{d}.json').read_text(encoding='utf-8'))
    out = folder(d)
    out.mkdir(parents=True, exist_ok=True)
    for f in [*out.glob('c?.png'), *out.glob('*.pdf')]:            # 다시 만들 때 지난 것이 섞여 나가지 않게
        f.unlink()
    rows = high_rows(P)
    conn = sqlite3.connect(f"file:{str(ROOT / 'db' / 'dashboard.db').replace(' ', '%20')}?mode=ro", uri=True)
    imgs = {}
    for k, fn in (('c1', lambda p: c_index(P, conn, p)), ('c2', lambda p: c_investor(P, conn, p)), ('c3', lambda p: c_sector(P, p)),
                  ('c4', lambda p: c_contrib(P, p)), ('c5', lambda p: c_reason(rows, p)), ('c6', lambda p: c_candles(rows, d, conn, p))):
        try:                                             # 차트 하나가 깨져도 나머지는 나간다
            imgs[k] = Path(fn(out / f'{k}.png') or '/none')
        except Exception as err:
            print(f'차트 {k} 실패: {type(err).__name__} {err}')
            imgs[k] = None
        if imgs[k] and not imgs[k].exists():
            imgs[k] = None
    print(f"차트 {sum(bool(v) for v in imgs.values())}장")
    if pdf:
        (out / 'report.html').write_text(page(P, rows, imgs), encoding='utf-8')
        n = make_pdf(out / 'report.html', out / f'장마감_{out.parent.name}.pdf', f'{dc.md(d)} 장 마감')
        print(f'PDF {n}쪽')
    return 0


def main():
    a = [x for x in sys.argv[1:] if not x.startswith('--')]
    d = a[0] if a else max(p.stem for p in PAGE.glob('20*.json'))
    return build(d, pdf='--charts' not in sys.argv)


if __name__ == '__main__':
    sys.exit(main())
