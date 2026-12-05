"""국장 위클리 대시보드 — 한 장짜리 그림(지수·페어·수급 심리·매크로·투자자·종목·52주·산업).

  python3 weekly_dash.py 2026-11-27            # 그 날이 속한 주(월~금) → logs/weekly/kdash_261127.png
  python3 weekly_dash.py 2026-11-27 --flows wk/weekly_data.json   # 투자자 주간 순매수를 데이터팩에서

데이터: history.db(hp 일봉·시총, hidx 지수), dashboard.db(naver_sector 업종), 범스매크로 macro.db(ADR·VKOSPI·금리·환율·WTI)·timing.json(바닥·과열 신호),
야후 파이낸스(KODEX ETF·코스피200 원종가). 종목: 시총 1,000억 이상 보통주(우선주·스팩·거래정지 제외).
"""
import argparse
import json
import re
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib import font_manager
from matplotlib.patches import FancyBboxPatch, Rectangle

ROOT = Path(__file__).resolve().parent
HIST = ROOT / 'db' / 'history.db'
DASH = ROOT / 'db' / 'dashboard.db'
MACRO = Path.home() / "Beom's Macro" / 'db' / 'macro.db'
OUT = ROOT / 'logs' / 'weekly'
UP, DN = (0.87, 0.30, 0.30), (0.25, 0.47, 0.85)


# ---------- 데이터 ----------
def ro(p):
    return sqlite3.connect(f'file:{p}?mode=ro', uri=True)


def week_bounds(d):
    d = date.fromisoformat(d)
    mon = d - timedelta(days=d.weekday())
    return mon.isoformat(), (mon + timedelta(days=4)).isoformat()


def trading_days(h, start, end):
    return [r[0] for r in h.execute("select distinct date from hidx where code='KOSPI' and date between ? and ? order by date", (start, end))]


def prev_day(h, d):
    return h.execute("select max(date) from hidx where code='KOSPI' and date<?", (d,)).fetchone()[0]


def macro_val(key, d):
    with ro(MACRO) as c:
        r = c.execute('select date, value from series where key=? and date<=? order by date desc limit 1', (key, d)).fetchone()
    return r


def yahoo_close(tickers, start, end):
    import yfinance as yf
    df = yf.download(tickers, start=start, end=(date.fromisoformat(end) + timedelta(days=1)).isoformat(),
                     auto_adjust=False, progress=False)['Close']
    return df


def is_common(name):
    if '스팩' in name or re.search(r'\d*우[A-Z]?$', name) or name.endswith('우(전환)'):
        return False
    return True


def stocks(h, d0, d1, days):
    """d0 = 전주 마지막 거래일, d1 = 이번 주 마지막 거래일"""
    q = pd.read_sql_query('select date, code, high, low, close, volume, mcap from hp where date between ? and ?',
                          h, params=((date.fromisoformat(d1) - timedelta(days=400)).isoformat(), d1))
    # 이번 주 날짜가 history.db 에 아직 없으면(KRX 확정 시가가 늦어 sync 가 안 옮긴 날) 범스보드 화면용 price_daily 로 채움.
    # 이 날은 고·저가가 없어 종가로 대신함 → 52주 신고·신저는 종가 기준(2026-12-05: 12/4 가 그랬음)
    have = {r[0] for r in h.execute('select distinct date from hp where date in (%s)' % ','.join('?' * len(days)), days)}
    miss = [d for d in days if d not in have]
    if miss:
        with ro(DASH) as c:
            fb = pd.read_sql_query('select date, code, close, close as high, close as low, trd_val as volume, mcap from price_daily '
                                   'where date in (%s)' % ','.join('?' * len(miss)), c, params=miss)
        print(f"weekly_dash: history.db 에 없는 날 {miss} → price_daily 로 채움({len(fb)}행, 고·저가는 종가)")
        q = pd.concat([q, fb], ignore_index=True)
    for c in ('high', 'low'):          # 고·저가가 0 으로 들어온 날(시간외만 거래 등)은 종가로 메움 — 신저가 오탐 방지
        q[c] = q[c].where(q[c] > 0, q.close)
    names = dict(h.execute('select code, name from hname'))
    with ro(DASH) as c:
        sector = dict(c.execute('select code, name from naver_sector'))
        sector.update({k: v for k, v in c.execute('select code, wics from stock_meta') if k not in sector and v})
    last = q[q.date == d1].set_index('code')
    prev = q[q.date == d0].set_index('code')
    df = pd.DataFrame({'name': last.index.map(lambda c: names.get(c, c)), 'close': last.close, 'mcap': last.mcap,
                       'vol': last.volume, 'prev': prev.close.reindex(last.index)})
    df = df[(df.mcap >= 1000) & df.prev.notna() & (df.vol > 0) & df.name.map(is_common)]
    df['ret'] = (df.close / df.prev - 1) * 100
    df['sector'] = df.index.map(lambda c: sector.get(c, '기타'))
    # 52주 신고·신저: 이번 주 고가(저가)가 직전 52주(주 시작 전 250거래일) 고가(저가)를 넘음
    wk = q[q.date.isin(days)]
    hist = q[q.date < days[0]]
    hist = hist[hist.date >= sorted(hist.date.unique())[-250:][0]]
    hi_w, lo_w = wk.groupby('code').high.max(), wk.groupby('code').low.min()
    hi_h, lo_h = hist.groupby('code').high.max(), hist.groupby('code').low.min()
    df['newhi'] = (hi_w.reindex(df.index) > hi_h.reindex(df.index)).fillna(False)
    df['newlo'] = (lo_w.reindex(df.index) < lo_h.reindex(df.index)).fillna(False)
    return df


def psy10(h, code, d1):
    s = pd.Series(dict(h.execute("select date, close from hidx where code=? and date<=? order by date desc limit 11", (code, d1)))).sort_index()
    return int((s.diff().dropna() > 0).sum() * 10)


# ---------- 그리기 ----------
def font():
    for f in Path.home().joinpath('Library/Fonts').glob('Pretendard-*.otf'):
        font_manager.fontManager.addfont(str(f))
    plt.rcParams['font.family'] = 'Pretendard'


def heat(v, full):
    if v is None or pd.isna(v) or v == 0:
        return None
    a = min(abs(v) / full, 1.0)
    base = UP if v > 0 else DN
    return tuple(1 - (1 - x) * (0.18 + 0.72 * a) for x in base)


def panel(fig, rect, title, cols, rows, widths, aligns, color_cols=(), full=10.0, gray_cols=(), row_h=None):
    x, y, w, hgt = rect
    ax = fig.add_axes(rect)
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis('off')
    ax.add_patch(FancyBboxPatch((0.004, 0.004), 0.992, 0.992, boxstyle='round,pad=0,rounding_size=0.012',
                                fc='white', ec='#DADDE2', lw=1.0, transform=ax.transAxes))
    ax.text(0.03, 0.965, title, fontsize=13, fontweight='bold', va='top', color='#111')
    rh = row_h or 0.068
    top = 0.87
    lx = [0.03 + sum(widths[:i]) for i in range(len(widths))]
    for j, cname in enumerate(cols):
        ha = aligns[j]
        xx = lx[j] + (widths[j] - 0.012 if ha == 'right' else 0.012)
        ax.text(xx, top, cname, fontsize=10, color='#555', ha=ha, va='center')
    ax.plot([0.03, 0.97], [top - rh / 2, top - rh / 2], color='#C9CDD3', lw=0.8)
    for i, row in enumerate(rows):
        yy = top - rh * (i + 1)
        for j, val in enumerate(row):
            ha = aligns[j]
            if j in color_cols:
                num = val[1] if isinstance(val, tuple) else None
                txt = val[0] if isinstance(val, tuple) else val
                c = heat(num, full)
                if c:
                    ax.add_patch(Rectangle((lx[j], yy - rh / 2 + 0.002), widths[j], rh - 0.004, fc=c, ec='none'))
            else:
                txt = val
            xx = lx[j] + (widths[j] - 0.012 if ha == 'right' else 0.012)
            ax.text(xx, yy, txt, fontsize=10.5, ha=ha, va='center',
                    color='#8A8F98' if j in gray_cols else '#1A1A1A')
        ax.plot([0.03, 0.97], [yy - rh / 2, yy - rh / 2], color='#ECEEF1', lw=0.6)
    return ax


def pct(v, nd=2):
    return (f'{v:+.{nd}f}%', v)


def cap_e(m):
    return f'{m:,.0f}억'


def cap_j(m):
    return f'{m / 10000:.1f}조'


# ---------- 본체 ----------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('day', help='주에 속한 아무 날(보통 금요일) YYYY-MM-DD')
    ap.add_argument('--flows', help='데이터팩 weekly_data.json (투자자 주간 순매수)')
    ap.add_argument('--out')
    a = ap.parse_args()

    h = ro(HIST)
    mon, fri = week_bounds(a.day)
    days = trading_days(h, mon, fri)
    if not days:
        sys.exit('그 주 거래일 없음')
    d1, d0 = days[-1], prev_day(h, days[0])
    lab = lambda d: f'{int(d[5:7])}/{int(d[8:])}'
    df = stocks(h, d0, d1, days)
    n_up, n_dn = int((df.ret > 0).sum()), int((df.ret < 0).sum())

    font()
    fig = plt.figure(figsize=(20, 17.9), dpi=100)
    fig.patch.set_facecolor('#F6F7F9')
    fig.text(0.012, 0.985, f'국장 위클리 대시보드 {lab(days[0])}~{lab(d1)}', fontsize=22, fontweight='bold', va='top', color='#111')
    fig.text(0.012, 0.962, f'시총 1,000억 이상 보통주 {len(df):,}종(우선주, 스팩, 거래정지 제외). 주간 상승 {n_up}종, 하락 {n_dn}종. '
             '네이버 일봉(NXT 포함 통합가), 투자자별 매매. 상승 빨강, 하락 파랑(±10%에서 가장 진함)', fontsize=11.5, color='#666', va='top')

    W, G = 0.2375, 0.0083
    X = [0.012 + i * (W + G) for i in range(4)]
    R1 = (0.745, 0.197); R2 = (0.528, 0.205); R3 = (0.215, 0.302); R4 = (0.008, 0.196)

    # 1. 지수
    ix = {}
    for code in ('KOSPI', 'KOSDAQ'):
        r = dict(h.execute("select date, close from hidx where code=? and date in (?, ?)", (code, d0, d1)))
        ix[code] = (r[d1], r[d1] / r[d0] - 1)
    y = yahoo_close(['091160.KS', '069500.KS', '252650.KS'], (date.fromisoformat(d0) - timedelta(days=10)).isoformat(), d1)
    yv = {t: (y[t].dropna().iloc[-1], y[t].dropna().iloc[-1] / y[t].loc[:d0].dropna().iloc[-1] - 1) for t in y.columns}
    k2 = json.load(open(a.flows))['prices']['KPI200'] if a.flows else None   # 코스피200 은 야후에 일봉이 비어 데이터팩(네이버) 값을 씀
    yv['^KS200'] = (k2['end'], k2['end'] / k2['base'] - 1) if k2 else (float('nan'), float('nan'))
    rows = [['코스피', f'{ix["KOSPI"][0]:,.2f}', pct(ix['KOSPI'][1] * 100)], ['코스닥', f'{ix["KOSDAQ"][0]:,.2f}', pct(ix['KOSDAQ'][1] * 100)],
            ['코스피200', f'{yv["^KS200"][0]:,.2f}', pct(yv['^KS200'][1] * 100)],
            ['KODEX 반도체', f'{yv["091160.KS"][0]:,.0f}', pct(yv['091160.KS'][1] * 100)],
            ['KODEX 200', f'{yv["069500.KS"][0]:,.0f}', pct(yv['069500.KS'][1] * 100)],
            ['KODEX 200동일가중', f'{yv["252650.KS"][0]:,.0f}', pct(yv['252650.KS'][1] * 100)]]
    panel(fig, (X[0], R1[0], W, R1[1]), '[지수, 주간]', ['지수', lab(d1), '주간'], rows, [0.48, 0.25, 0.21], ['left', 'right', 'right'], color_cols=(2,))

    # 2. 페어
    k200, ew = y['069500.KS'].dropna(), y['252650.KS'].dropna()
    sk_now, sk_prev = k200.iloc[-1] / ew.iloc[-1], k200.loc[:d0].iloc[-1] / ew.loc[:d0].iloc[-1]
    kk_now = ix['KOSDAQ'][0] / ix['KOSPI'][0] * 1000
    r0 = dict(h.execute("select code, close from hidx where date=?", (d0,)))
    kk_prev = r0['KOSDAQ'] / r0['KOSPI'] * 1000
    rows = [['쏠림 비율(KODEX 200 ÷ 동일가중)', f'{sk_now:.3f}', pct((sk_now / sk_prev - 1) * 100)],
            ['코스닥 ÷ 코스피 ×1000', f'{kk_now:.1f}', pct((kk_now / kk_prev - 1) * 100)]]
    panel(fig, (X[1], R1[0], W, R1[1]), '[페어]', ['비율', '값', '주간'], rows, [0.58, 0.15, 0.21], ['left', 'right', 'right'], color_cols=(2,))

    # 3. 수급·심리
    def adr(mk, d):
        r = macro_val(f'kr:adr20:{mk}', d); return r[1] if r else None
    def psy(code, d):
        return psy10(h, code, d)
    rows = []
    for mk, code, nm in (('kospi', 'KOSPI', '코스피'), ('kosdaq', 'KOSDAQ', '코스닥')):
        a1, a0 = adr(mk, d1), adr(mk, d0)
        p1, p0 = psy(code, d1), psy(code, d0)
        rows.append([f'{nm} 20일 ADR', f'{a1:.0f}', f'{a0:.0f}', f'{a1 - a0:+.1f}'])
        rows.append([f'{nm} 10일 투심', f'{p1}', f'{p0}', f'{p1 - p0:+.1f}'])
    tm = json.loads((Path.home() / "Beom's Macro" / 'public' / 'data' / 'timing.json').read_text())
    for bk, lb in (('bottom', '바닥 신호(8개 중)'), ('hot', '과열 신호')):
        hh = tm['boards'][bk]['hist']; ser = dict(zip(hh['d'], hh['v']))
        g = lambda d: ser.get(d, ser[max(k for k in ser if k <= d)])
        v1, v0 = g(d1), g(d0)
        rows.append([lb, f'{v1:.0f}', f'{v0:.0f}', f'{v1 - v0:+.0f}'])
    vk1, vk0 = macro_val('vol:vkospi', d1), macro_val('vol:vkospi', d0)
    rows.append(['VKOSPI', f'{vk1[1]:.2f}' + ('' if vk1[0] == d1 else f'({lab(vk1[0])})'), f'{vk0[1]:.2f}', f'{vk1[1] - vk0[1]:+.2f}'])
    panel(fig, (X[2], R1[0], W, R1[1]), '[수급, 심리] 이번 주 / 지난주 / 변화', ['지표', lab(d1), lab(d0), '변화'], rows,
          [0.46, 0.17, 0.15, 0.16], ['left', 'right', 'right', 'right'], row_h=0.083 if len(rows) > 9 else 0.09)

    # 4. 매크로
    rows = []
    for key, nm, kind in (('px:usdkrw', '원달러(원)', 'p'), ('kr:ktb3y', '국고 3년(%)', 'bp'), ('kr:ktb10y', '국고 10년(%)', 'bp'),
                          ('px:us10y', '미국채 10년(%)', 'bp'), ('px:wti', 'WTI(달러)', 'p')):
        v1, v0 = macro_val(key, d1)[1], macro_val(key, d0)[1]
        ch = f'{(v1 / v0 - 1) * 100:+.2f}%' if kind == 'p' else f'{(v1 - v0) * 100:+.1f}bp'
        rows.append([nm, f'{v1:,.1f}' if kind == 'p' else f'{v1:.3f}', ch])
    panel(fig, (X[3], R1[0], W, R1[1]), '[매크로]', ['지표', lab(d1), '주간'], rows, [0.5, 0.24, 0.2], ['left', 'right', 'right'])

    # 5. 투자자 6주
    if a.flows:
        fw = json.load(open(a.flows))['flows_weeks'][-6:]
        rows = [[f['label']] + [(f'{f[c] / 10000:+.2f}', f[c] / 10000) for c in ('외국인', '기관', '개인', '기타법인')] for f in fw]
        panel(fig, (X[0], R2[0], W * 2 + G, R2[1]), '[코스피 투자자 주간 순매수, 조원]', ['주', '외국인', '기관', '개인', '기타법인(역산)'], rows,
              [0.18, 0.2, 0.2, 0.2, 0.16], ['left', 'right', 'right', 'right', 'right'], color_cols=(1, 2, 3, 4), full=8.0)

    # 6·7. 시총 상위 100
    top = df.sort_values('mcap', ascending=False).head(100)
    for k, (asc, title) in enumerate(((False, '[시총 상위 100 상승 10]'), (True, '[시총 상위 100 하락 10]'))):
        t = top.sort_values('ret', ascending=asc).head(10)
        rows = [[r['name'], cap_j(r.mcap), pct(r.ret)] for _, r in t.iterrows()]
        panel(fig, (X[2 + k], R2[0], W, R2[1]), title, ['종목', '시총', '주간'], rows, [0.5, 0.2, 0.24], ['left', 'right', 'right'], color_cols=(2,))

    # 8·9. 주간 상승·하락 상위 15
    for k, (asc, title) in enumerate(((False, '[주간 상승 상위 15]'), (True, '[주간 하락 상위 15]'))):
        t = df.sort_values('ret', ascending=asc).head(15)
        rows = [[r['name'], r.sector, cap_e(r.mcap), pct(r.ret)] for _, r in t.iterrows()]
        panel(fig, (X[k], R3[0], W, R3[1]), title, ['종목', '업종', '시총', '주간'], rows, [0.3, 0.3, 0.16, 0.18],
              ['left', 'right', 'right', 'right'], color_cols=(3,), gray_cols=(1,), row_h=0.0535)

    # 10·11. 52주 신고·신저
    for k, (col, nm) in enumerate((('newhi', '신고가'), ('newlo', '신저가'))):
        t = df[df[col]].sort_values('mcap', ascending=False)
        rows = [[r['name'], r.sector, cap_e(r.mcap), pct(r.ret)] for _, r in t.head(15).iterrows()]
        panel(fig, (X[2 + k], R3[0], W, R3[1]), f'[52주 {nm} {len(t)}종, 시총순]', ['종목', '업종', '시총', '주간'], rows,
              [0.3, 0.3, 0.16, 0.18], ['left', 'right', 'right', 'right'], color_cols=(3,), gray_cols=(1,), row_h=0.0535)

    # 12·13. 산업
    g = df.groupby('sector').agg(n=('ret', 'size'), avg=('ret', 'mean'), up=('ret', lambda s: (s > 0).mean() * 100),
                                 hi=('newhi', 'sum'), lo=('newlo', 'sum'))
    g = g[g.n >= 4]
    for k, (asc, title) in enumerate(((False, '[산업 주간 상위 10]'), (True, '[산업 주간 하위 10]'))):
        t = g.sort_values('avg', ascending=asc).head(10)
        rows = [[s, f'{r.n:.0f}', pct(r.avg), f'{r.up:.0f}%', f'{r.hi:.0f}–{r.lo:.0f}'] for s, r in t.iterrows()]
        panel(fig, (X[k], R4[0], W, R4[1]), title, ['산업', '종목 수', '평균', '상승 비율', '신고–신저'], rows,
              [0.36, 0.14, 0.16, 0.15, 0.13], ['left', 'right', 'right', 'right', 'right'], color_cols=(2,), row_h=0.077)

    OUT.mkdir(parents=True, exist_ok=True)
    out = Path(a.out) if a.out else OUT / f'kdash_{d1[2:4]}{d1[5:7]}{d1[8:]}.png'
    fig.savefig(out, dpi=100, facecolor=fig.get_facecolor(), metadata={'Software': None})
    print(out, f'종목 {len(df)} 상승 {n_up} 하락 {n_dn} 신고 {int(df.newhi.sum())} 신저 {int(df.newlo.sum())}')


if __name__ == '__main__':
    main()
