"""위클리 업종별 컨센 리비전 — 매주 같은 그림 한 장(본문 6. 섹터 및 종목 맨 위).

  python3 weekly_rev.py 2026-11-27            # 그 주(금요일 기준) 주간 리비전 + 지난 주차 → logs/weekly/rev_261127.png, .json
  python3 weekly_rev.py 2026-11-27 --fy 2027  # 연도 지정(기본: 기준일 해 + 1)
  python3 weekly_rev.py 2026-11-27 --weeks 8  # 오른쪽 표에 몇 주까지(기본 8)

주 단위로 끊는 이유(2026-11-30 사용자): 1개월 변화는 주마다 겹쳐 더할 수 없다. 금요일 → 금요일로 끊어야 매주 변화량을 쌓아 집계할 수 있다.

계산
- 주: 금요일로 끝나는 한 주. 그 주 스냅샷 = 컨센 기준일이 그 금요일(휴장이면 3일 안의 앞날)인 것 중 가장 늦게 받은 것,
  추정치 보유 종목 수가 역대 최대의 90% 이상일 때만(수집이 끊긴 스냅샷 제외). 없으면 그 주는 빈칸
- 주간 리비전 = 업종 합계 영업이익(그 주 금요일) ÷ 합계(FnGuide '1주 전') − 1. 상향·하향 = 1주 전 대비 ±0.1% 넘게 바뀐 종목 수
- 종목: 그 금요일 시총 1,000억 이상 보통주(우선주·스팩 제외), 12월 결산, 컨센 영업이익 '지금'과 '1주 전'이 모두 있는 종목
- 업종: 네이버 업종(없으면 WICS). 이번 주 종목 4개 이상인 업종만
- 누적 = 표에 있는 주간 리비전을 곱해 이은 값(빈 주는 빠짐). 참고로 FnGuide '1개월 전' 대비도 json 에 남김
데이터: db/dashboard.db(consensus_trend·consensus_annual·naver_sector·stock_meta), db/history.db(hp 시총, hname)
"""
import argparse
import json
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib import font_manager
from matplotlib.colors import TwoSlopeNorm
from PIL import Image

ROOT = Path(__file__).resolve().parent
HIST = ROOT / 'db' / 'history.db'
DASH = ROOT / 'db' / 'dashboard.db'
OUT = ROOT / 'logs' / 'weekly'
MIN_COVERAGE = 0.9
MIN_N = 4
MIN_MCAP = 1000   # 억원
UP, DN = '#D1495B', '#2E6FBA'


def ro(p):
    return sqlite3.connect(f'file:{p}?mode=ro', uri=True)


def friday_of(d):
    x = date.fromisoformat(d)
    return x + timedelta(days=(4 - x.weekday()) % 7) if x.weekday() <= 4 else x - timedelta(days=x.weekday() - 4)


def snapshots(c):
    """[(as_of, cns_date, 추정치 보유 종목 수)] 와 역대 최대"""
    rows = c.execute("""SELECT t.as_of, MAX(t.cns_date),
                               (SELECT COUNT(DISTINCT a.code) FROM consensus_annual a WHERE a.as_of = t.as_of AND a.is_estimate = 1)
                        FROM consensus_trend t GROUP BY t.as_of ORDER BY t.as_of DESC""").fetchall()
    return rows, max((r[2] for r in rows), default=0)


def week_snapshot(rows, best, fri):
    lo = (fri - timedelta(days=3)).isoformat()
    for as_of, cns, n in rows:          # as_of 내림차순 → 그 주 마지막으로 받은 것
        if cns and lo <= cns <= fri.isoformat() and n >= best * MIN_COVERAGE:
            return as_of, cns
    return None, None


def is_common(name):
    return not ('스팩' in name or re.search(r'\d*우[A-Z]?$', name) or name.endswith('우(전환)'))


def universe(c, h, as_of, cns, fy, sec, nm):
    t = pd.read_sql("SELECT code, now, w1, m1 FROM consensus_trend WHERE as_of=? AND metric='op' AND fy=? AND fy_month=12",
                    c, params=(as_of, fy))
    px_day = h.execute("SELECT MAX(date) FROM hp WHERE date <= ?", (cns,)).fetchone()[0]
    mc = dict(h.execute('SELECT code, mcap FROM hp WHERE date = ?', (px_day,)))
    t = t.dropna(subset=['now', 'w1'])
    t['name'] = t.code.map(lambda x: nm.get(x, ('', ''))[0])
    t['market'] = t.code.map(lambda x: nm.get(x, ('', ''))[1])
    t['mcap'] = t.code.map(mc)
    t['sec'] = t.code.map(sec)
    t = t[(t.mcap >= MIN_MCAP) & t.name.map(is_common) & t.sec.notna()].copy()
    t['up'] = t.now > t.w1 + abs(t.w1) * 0.001
    t['dn'] = t.now < t.w1 - abs(t.w1) * 0.001
    return t, px_day


def agg(g):
    m1 = g.m1.dropna()
    return pd.Series({'n': len(g), 'now': g.now.sum(), 'w1': g.w1.sum(),
                      'r': (g.now.sum() / g.w1.sum() - 1) * 100 if g.w1.sum() > 0 else np.nan,
                      'r_m1': (g.loc[m1.index, 'now'].sum() / m1.sum() - 1) * 100 if len(m1) and m1.sum() > 0 else np.nan,
                      'up': int(g.up.sum()), 'dn': int(g.dn.sum()), 'mcap': g.mcap.sum() / 1e4})


def build(d, fy, n_weeks=8):
    fri = friday_of(d)
    with ro(DASH) as c, ro(HIST) as h:
        rows, best = snapshots(c)
        sec = dict(c.execute('SELECT code, name FROM naver_sector'))
        sec.update({k: v for k, v in c.execute('SELECT code, wics FROM stock_meta') if k not in sec and v})
        nm = {k: (n, m) for k, n, m in h.execute('SELECT code, name, market FROM hname')}
        weeks = []
        for k in range(n_weeks):
            f = fri - timedelta(weeks=k)
            as_of, cns = week_snapshot(rows, best, f)
            if not as_of:
                continue
            t, px_day = universe(c, h, as_of, cns, fy, sec, nm)
            weeks.append(dict(fri=f.isoformat(), as_of=as_of, cns=cns, px_day=px_day, t=t,
                              sectors=t.groupby('sec').apply(agg, include_groups=False),
                              market=t.groupby('market').apply(agg, include_groups=False).reindex(['KOSPI', 'KOSDAQ'])))
    if not weeks or weeks[0]['fri'] != fri.isoformat():
        raise SystemExit(f'{fri} 주 컨센 스냅샷 없음(컨센 기준일 {fri - timedelta(days=3)}~{fri}, 추정치 보유 90% 이상)')
    weeks = weeks[::-1]                                   # 오래된 주 → 이번 주
    cur = weeks[-1]
    s = cur['sectors'][cur['sectors'].n >= MIN_N].sort_values('r')
    hist = pd.DataFrame({w['fri']: w['sectors'].r for w in weeks}).reindex(s.index)
    mk_hist = pd.DataFrame({w['fri']: w['market'].r for w in weeks})
    cum = lambda df: ((1 + df / 100).prod(axis=1, skipna=True) - 1) * 100 if df.shape[1] > 1 else df.iloc[:, 0]
    t = cur['t'][cur['t'].w1 > 0].assign(r=lambda x: (x.now / x.w1 - 1) * 100)
    top = t.sort_values('mcap', ascending=False).head(150)   # 큰 종목 중에서만 고름(작은 이익 기저 효과 제외)
    return dict(fri=cur['fri'], prev=(date.fromisoformat(cur['fri']) - timedelta(weeks=1)).isoformat(), as_of=cur['as_of'], cns=cur['cns'],
                px_day=cur['px_day'], fy=fy, n=len(cur['t']), sectors=s, market=cur['market'], hist=hist, cum=cum(hist),
                mk_hist=mk_hist, mk_cum=cum(mk_hist), weeks=[(w['fri'], w['cns'], w['as_of']) for w in weeks],
                up=top[top.r > 0.05].sort_values('r', ascending=False).head(5), down=top[top.r < -0.05].sort_values('r').head(5))


def font():
    for f in Path.home().joinpath('Library/Fonts').glob('Pretendard-*.otf'):
        font_manager.fontManager.addfont(str(f))
    plt.rcParams.update({'font.family': 'Pretendard', 'axes.unicode_minus': False})


def md(iso):
    return f'{int(iso[5:7])}/{int(iso[8:10])}'


def draw(r, path):
    font()
    s, hist = r['sectors'], r['hist']
    nW = hist.shape[1]
    H = 0.27 * len(s) + 1.9
    fig = plt.figure(figsize=(11.5 + 0.55 * max(nW - 2, 0), H), dpi=130)
    wbar = 7.0 / fig.get_figwidth()
    bot, top = 0.75 / H, 1 - 1.25 / H          # 아래 축 이름·출처, 위 제목·표 머리
    ax = fig.add_axes([0.15, bot, wbar - 0.15 + 0.06, top - bot])
    hx = fig.add_axes([wbar + 0.13, bot, 1 - wbar - 0.15, top - bot], sharey=ax)
    y = np.arange(len(s))
    ax.barh(y, s.r, color=[UP if v >= 0 else DN for v in s.r], height=0.66)
    ax.set_yticks(y)
    ax.set_yticklabels([f'{k} ({int(v.n)})' for k, v in s.iterrows()], fontsize=9.5)
    lo, hi = min(s.r.min(), 0), max(s.r.max(), 0)
    pad = (hi - lo) * 0.08 or 0.5
    ax.set_xlim(lo - pad, hi + (hi - lo) * 0.45 + pad)
    for yi, (k, v) in zip(y, s.iterrows()):
        ax.text(hi + pad * 0.6, yi, f'{v.r:+.1f}%  ↑{int(v.up)} ↓{int(v.dn)}', va='center', fontsize=8.6, color='#333')
    ax.axvline(0, color='#888', lw=0.8)
    for sp_ in ('top', 'right'):
        ax.spines[sp_].set_visible(False)
    ax.grid(axis='x', color='#EEE'); ax.set_axisbelow(True)
    ax.set_xlabel(f"이번 주 {md(r['prev'])}→{md(r['fri'])} 변화(%)", fontsize=9, color='#555')
    # 오른쪽: 주별 표(+누적)
    cols = list(hist.columns) + (['누적'] if nW > 1 else [])
    M = hist.copy()
    if nW > 1:
        M['누적'] = r['cum']
    v = np.nanpercentile(np.abs(M.values.astype(float)), 90) if np.isfinite(M.values.astype(float)).any() else 1
    lim = float(np.clip(v, 1, 5))          # 한두 업종 큰 값에 색이 다 묻히지 않게 90% 분위로 맞춤
    norm = TwoSlopeNorm(vmin=-lim, vcenter=0, vmax=lim)
    cmap = plt.get_cmap('RdBu_r')
    hx.imshow(np.ma.masked_invalid(M.values.astype(float)), aspect='auto', cmap=cmap, norm=norm, extent=(-0.5, len(cols) - 0.5, len(s) - 0.5, -0.5))
    hx.invert_yaxis()
    for i in range(len(s)):
        for j, c_ in enumerate(cols):
            x = M.iloc[i, j]
            hx.text(j, i, '–' if pd.isna(x) else f'{x:+.1f}', ha='center', va='center', fontsize=7.8,
                    color='#999' if pd.isna(x) else ('white' if abs(x) > lim * 0.6 else '#222'), fontweight='bold' if c_ == '누적' else None)
    hx.set_xticks(range(len(cols)))
    hx.set_xticklabels([c_ if c_ == '누적' else md(c_) for c_ in cols], fontsize=8.6)
    hx.xaxis.tick_top()
    hx.tick_params(axis='y', left=False, labelleft=False)
    for sp_ in hx.spines.values():
        sp_.set_visible(False)
    if nW > 1:
        hx.axvline(nW - 0.5, color='white', lw=3)
    hx.set_title('주별(금요일 기준)', fontsize=9.5, color='#555', pad=18)
    mk = r['market']
    sub = ' · '.join(f'{m} {v_.r:+.1f}% (↑{int(v_.up)} ↓{int(v_.dn)})' for m, v_ in mk.iterrows() if pd.notna(v_.r))
    if nW > 1:
        sub += f"   |   {md(r['weeks'][0][0])}주부터 누적: " + ' · '.join(f'{m} {x:+.1f}%' for m, x in r['mk_cum'].items() if pd.notna(x))
    fig.text(0.01, 0.985, f"{r['fy']}E 영업이익 컨센 주간 리비전, 업종 합계 — 이번 주 {md(r['prev'])}→{md(r['fri'])}", fontsize=12.5, fontweight='bold', va='top', color='#111')
    fig.text(0.01, 0.985 - 0.36 / H, sub, fontsize=10, va='top', color='#333')
    fig.text(0.99, 0.008, f"컨센 기준일 {r['cns']}(FnGuide '지금' vs '1주 전', 범스보드 {r['as_of']} 스냅샷) · 시총 1,000억 이상 {r['n']}종목 · 네이버 업종, 4종목 이상 · "
             f"↑↓ 상향·하향 종목 수 · 표의 빈칸 = 그 주 스냅샷 없음", ha='right', fontsize=7.8, color='#777')
    fig.savefig(path, facecolor='white', metadata={'Software': None})
    plt.close(fig)
    im = Image.open(path)
    im.load()
    im.save(path)          # pnginfo 없이 다시 저장 → 라이브러리 흔적(Software 등) 없음


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('date', help='기준일(보통 금요일) YYYY-MM-DD')
    ap.add_argument('--fy', type=int)
    ap.add_argument('--weeks', type=int, default=8)
    a = ap.parse_args()
    fy = a.fy or date.fromisoformat(a.date).year + 1
    r = build(a.date, fy, a.weeks)
    OUT.mkdir(parents=True, exist_ok=True)
    tag = r['fri'][2:].replace('-', '')
    png = OUT / f'rev_{tag}.png'
    draw(r, png)
    rnd = lambda x: None if pd.isna(x) else round(float(x), 2)
    out = {k: r[k] for k in ('fri', 'prev', 'as_of', 'cns', 'px_day', 'fy', 'n', 'weeks')}
    out['sectors'] = [{'sec': k, 'n': int(v.n), 'r': rnd(v.r), 'r_m1': rnd(v.r_m1), 'up': int(v.up), 'dn': int(v.dn),
                       'weeks': {w: rnd(r['hist'].loc[k, w]) for w in r['hist'].columns}, 'cum': rnd(r['cum'].get(k))} for k, v in r['sectors'].iterrows()]
    out['market'] = [{'market': m, 'r': rnd(v.r), 'r_m1': rnd(v.r_m1), 'up': int(v.up), 'dn': int(v.dn),
                      'weeks': {w: rnd(r['mk_hist'].loc[m, w]) for w in r['mk_hist'].columns}, 'cum': rnd(r['mk_cum'].get(m))}
                     for m, v in r['market'].iterrows() if pd.notna(v.r)]
    out['up'] = r['up'][['code', 'name', 'sec', 'r', 'now', 'w1']].round(1).to_dict('records')
    out['down'] = r['down'][['code', 'name', 'sec', 'r', 'now', 'w1']].round(1).to_dict('records')
    (OUT / f'rev_{tag}.json').write_text(json.dumps(out, ensure_ascii=False, indent=1))
    s = r['sectors']
    print(f"{png}  주 {r['prev']}→{r['fri']} · 컨센 {r['cns']}({r['as_of']}) · {r['n']}종목 · 업종 {len(s)}개 · 주차 {[w[0] for w in r['weeks']]}")
    print('하향 상위:', ', '.join(f'{k} {v.r:+.1f}%' for k, v in s.head(5).iterrows()))
    print('상향 상위:', ', '.join(f'{k} {v.r:+.1f}%' for k, v in s.tail(5)[::-1].iterrows()))
    print('시장:', ', '.join(f"{x['market']} {x['r']:+.1f}% (↑{x['up']} ↓{x['dn']}) 주별 {x['weeks']} 누적 {x['cum']}" for x in out['market']))
    print('큰 종목 상향:', ', '.join(f"{x['name']} {x['r']:+.1f}%" for x in out['up']))
    print('큰 종목 하향:', ', '.join(f"{x['name']} {x['r']:+.1f}%" for x in out['down']))


if __name__ == '__main__':
    main()
