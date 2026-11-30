"""위클리 업종별 컨센 리비전 — 매주 같은 그림 한 장(부록 D 고정 칸).

  python3 weekly_rev.py 2026-11-27            # 그 날까지의 가장 최근 컨센 스냅샷 → logs/weekly/rev_261127.png, .json
  python3 weekly_rev.py 2026-11-27 --fy 2027  # 연도 지정(기본: 기준일 해 + 1)

계산
- 종목: 기준일 시총 1,000억 이상 보통주(우선주·스팩 제외), 12월 결산, 컨센 영업이익 '지금'과 '1개월 전'이 모두 있는 종목
- 업종: 네이버 업종(없으면 WICS). 종목 4개 이상인 업종만
- 리비전 = 업종 합계 영업이익(지금) ÷ 합계(1개월 전·3개월 전) − 1. 상향·하향 = 1개월 전 대비 ±0.1% 넘게 바뀐 종목 수
- 스냅샷: 컨센 기준일 ≤ 기준일인 가장 최근 것 중, 추정치 보유 종목 수가 역대 최대의 90% 이상인 것(build_growth 와 같은 규칙)
데이터: db/dashboard.db(consensus_trend·consensus_annual·naver_sector·stock_meta), db/history.db(hp 시총, hname)
"""
import argparse
import json
import re
import sqlite3
from datetime import date
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib import font_manager
from PIL import Image

ROOT = Path(__file__).resolve().parent
HIST = ROOT / 'db' / 'history.db'
DASH = ROOT / 'db' / 'dashboard.db'
OUT = ROOT / 'logs' / 'weekly'
MIN_COVERAGE = 0.9
MIN_N = 4
MIN_MCAP = 1000   # 억원
UP, DN, GRAY = '#D1495B', '#2E6FBA', '#9AA3AE'


def ro(p):
    return sqlite3.connect(f'file:{p}?mode=ro', uri=True)


def pick_snapshot(c, d):
    rows = c.execute("""SELECT t.as_of, MAX(t.cns_date),
                               (SELECT COUNT(DISTINCT a.code) FROM consensus_annual a WHERE a.as_of = t.as_of AND a.is_estimate = 1)
                        FROM consensus_trend t GROUP BY t.as_of ORDER BY t.as_of DESC""").fetchall()
    best = max((r[2] for r in rows), default=0)
    for as_of, cns, n in rows:
        if cns and cns <= d and n >= best * MIN_COVERAGE:
            return as_of, cns
    return None, None


def is_common(name):
    return not ('스팩' in name or re.search(r'\d*우[A-Z]?$', name) or name.endswith('우(전환)'))


def build(d, fy):
    with ro(DASH) as c:
        as_of, cns = pick_snapshot(c, d)
        if not as_of:
            raise SystemExit('쓸 수 있는 컨센 스냅샷 없음')
        t = pd.read_sql("SELECT code, now, m1, m3 FROM consensus_trend WHERE as_of=? AND metric='op' AND fy=? AND fy_month=12",
                        c, params=(as_of, fy))
        sec = dict(c.execute('SELECT code, name FROM naver_sector'))
        sec.update({k: v for k, v in c.execute('SELECT code, wics FROM stock_meta') if k not in sec and v})
    with ro(HIST) as h:
        px_day = h.execute("SELECT MAX(date) FROM hp WHERE date <= ?", (d,)).fetchone()[0]
        mc = dict(h.execute('SELECT code, mcap FROM hp WHERE date = ?', (px_day,)))
        nm = {k: (n, m) for k, n, m in h.execute('SELECT code, name, market FROM hname')}
    t = t.dropna(subset=['now', 'm1'])
    t['name'] = t.code.map(lambda x: nm.get(x, ('', ''))[0])
    t['market'] = t.code.map(lambda x: nm.get(x, ('', ''))[1])
    t['mcap'] = t.code.map(mc)
    t['sec'] = t.code.map(sec)
    t = t[(t.mcap >= MIN_MCAP) & t.name.map(is_common) & t.sec.notna()]
    t['up'] = t.now > t.m1 + abs(t.m1) * 0.001
    t['dn'] = t.now < t.m1 - abs(t.m1) * 0.001

    def agg(g):
        m3 = g.m3.dropna()
        return pd.Series({'n': len(g), 'now': g.now.sum(), 'm1': g.m1.sum(),
                          'r1': (g.now.sum() / g.m1.sum() - 1) * 100 if g.m1.sum() > 0 else None,
                          'r3': (g.loc[m3.index, 'now'].sum() / m3.sum() - 1) * 100 if len(m3) and m3.sum() > 0 else None,
                          'up': int(g.up.sum()), 'dn': int(g.dn.sum()), 'mcap': g.mcap.sum() / 1e4})
    s = t.groupby('sec').apply(agg, include_groups=False)
    s = s[s.n >= MIN_N].sort_values('r1')
    mk = t.groupby('market').apply(agg, include_groups=False).reindex(['KOSPI', 'KOSDAQ'])
    movers = t.assign(r=(t.now / t.m1 - 1) * 100)[t.m1 > 0]
    top = movers.sort_values('mcap', ascending=False).head(150)   # 큰 종목 중에서만 고름(작은 이익 기저 효과 제외)
    return dict(as_of=as_of, cns=cns, px_day=px_day, fy=fy, n=len(t), sectors=s, market=mk,
                up=top.sort_values('r', ascending=False).head(5), down=top.sort_values('r').head(5))


def font():
    for f in Path.home().joinpath('Library/Fonts').glob('Pretendard-*.otf'):
        font_manager.fontManager.addfont(str(f))
    plt.rcParams.update({'font.family': 'Pretendard', 'axes.unicode_minus': False})


def draw(r, path):
    font()
    s = r['sectors']
    fig, ax = plt.subplots(figsize=(10, 0.27 * len(s) + 1.6), dpi=130)
    y = range(len(s))
    ax.barh(list(y), s.r1, color=[UP if v >= 0 else DN for v in s.r1], height=0.66, label='1개월')
    ax.scatter(s.r3, list(y), marker='|', s=90, color='#222', zorder=3, label='3개월')
    ax.set_yticks(list(y))
    ax.set_yticklabels([f'{k} ({int(v.n)})' for k, v in s.iterrows()], fontsize=9.5)
    lo = min(s.r1.min(), s.r3.min(skipna=True)); hi = max(s.r1.max(), s.r3.max(skipna=True))
    ax.set_xlim(lo - 6, hi + 16)
    for yi, (k, v) in zip(y, s.iterrows()):
        ax.text(hi + 2, yi, f'{v.r1:+.1f}%   ↑{int(v.up)} ↓{int(v.dn)}', va='center', fontsize=8.8, color='#333')
    ax.axvline(0, color='#888', lw=0.8)
    for sp in ('top', 'right'):
        ax.spines[sp].set_visible(False)
    ax.grid(axis='x', color='#EEE'); ax.set_axisbelow(True)
    mk = r['market']
    sub = ' · '.join(f'{m} {v.r1:+.1f}%(1개월) {v.r3:+.1f}%(3개월)' for m, v in mk.iterrows() if pd.notna(v.r1))
    ax.set_title(f"{r['fy']}E 영업이익 컨센 리비전, 업종 합계 (막대 1개월 · 세로선 3개월)\n{sub}", loc='left', fontsize=11.5, color='#111')
    ax.legend(frameon=False, fontsize=9, loc='lower right')
    fig.text(0.99, 0.005, f"컨센 기준일 {r['cns']}(FnGuide, 범스보드 {r['as_of']} 스냅샷) · 시총 {r['px_day']} 1,000억 이상 {r['n']}종목 · 네이버 업종, 4종목 이상 · ↑↓ 상향·하향 종목 수",
             ha='right', fontsize=8, color='#777')
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(path, facecolor='white', metadata={'Software': None})
    plt.close(fig)
    im = Image.open(path)
    clean = Image.new(im.mode, im.size)
    clean.putdata(list(im.getdata()))
    clean.save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('date', help='기준일(보통 금요일) YYYY-MM-DD')
    ap.add_argument('--fy', type=int)
    a = ap.parse_args()
    fy = a.fy or date.fromisoformat(a.date).year + 1
    r = build(a.date, fy)
    OUT.mkdir(parents=True, exist_ok=True)
    tag = a.date[2:].replace('-', '')
    png = OUT / f'rev_{tag}.png'
    draw(r, png)
    out = {k: r[k] for k in ('as_of', 'cns', 'px_day', 'fy', 'n')}
    out['sectors'] = r['sectors'].round(2).reset_index().to_dict('records')
    out['market'] = r['market'].round(2).reset_index().to_dict('records')
    out['up'] = r['up'][['code', 'name', 'sec', 'r', 'now', 'm1']].round(1).to_dict('records')
    out['down'] = r['down'][['code', 'name', 'sec', 'r', 'now', 'm1']].round(1).to_dict('records')
    (OUT / f'rev_{tag}.json').write_text(json.dumps(out, ensure_ascii=False, indent=1))
    s = r['sectors']
    print(f"{png}  컨센 {r['cns']} · {r['n']}종목 · 업종 {len(s)}개")
    print('하향 상위:', ', '.join(f'{k} {v.r1:+.1f}%' for k, v in s.head(5).iterrows()))
    print('상향 상위:', ', '.join(f'{k} {v.r1:+.1f}%' for k, v in s.tail(5)[::-1].iterrows()))
    print('시장:', ', '.join(f'{m} {v.r1:+.1f}%' for m, v in r['market'].iterrows() if pd.notna(v.r1)))
    print('큰 종목 상향:', ', '.join(f"{x['name']} {x['r']:+.1f}%" for x in out['up']))
    print('큰 종목 하향:', ', '.join(f"{x['name']} {x['r']:+.1f}%" for x in out['down']))


if __name__ == '__main__':
    main()
