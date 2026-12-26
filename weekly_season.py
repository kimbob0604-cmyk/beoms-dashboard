"""위클리: 업종별 월별 계절성, 이익이 느는 종목의 달별 성과, 실적주 후보.

  python3.14 weekly_season.py 2026-12-24                          → logs/weekly/pairs_YYMMDD/season.png, season.md, season.json
  python3.14 weekly_season.py 2026-12-24 --watch 삼성전자,NAVER    그 종목들의 누적 이익, 추정, 고점 대비를 따로 출력(파일에는 안 남김)

업종 묶음은 weekly_bm.json, 그림에 넣을 업종과 검은 테두리(계획 구간), 후보 기준은 weekly_season.json.
수익률: 2010년부터 끝난 달만. 전달 말 시총 1,000억 이상 보통주 단순 평균에서 코스피를 뺀 값(한 달 ±100%로 자름).
이익 증가: 그달에 이미 공시된 누적 영업이익 전년비(1분기는 6월, 반기는 9월, 3분기는 12월, 연간은 다음 해 4월부터 아는 것으로 봄).
주의: 지금 업종 구성으로 과거를 계산해서 실제보다 좋게 나올 수 있음. 업종마다 10~17번뿐.
"""
import argparse
import json
import sys

import numpy as np
import pandas as pd

from weekly_bm import CONF as BM
from weekly_bm import assign
from weekly_pairs import OUT, ROOT, font_file, ro

CONF = ROOT / 'weekly_season.json'
START, MIN_CAP = '2010-01-01', 1000
KNOWN = {'11013': (0, 6), '11012': (0, 9), '11014': (0, 12), '11011': (1, 4)}   # 보고서 → 아는 달
ORDER = {'11013': 1, '11012': 2, '11014': 3, '11011': 4}
NAME = {'11013': '1분기', '11012': '상반기 누적', '11014': '3분기 누적', '11011': '연간'}


def season_year(y, mm, months):
    """해를 넘기는 구간([11,12,1])은 시작한 해로 셈"""
    wrap = any(b < a for a, b in zip(months, months[1:]))
    return y - ((mm <= months[-1]) & wrap).astype(int)


def window(s, months):
    """달별 값(열 m, x) → 구간 합. 달이 다 있는 해만"""
    z = s[s.m.str[5:].astype(int).isin(months)]
    y = season_year(z.m.str[:4].astype(int), z.m.str[5:].astype(int), months)
    q = z.groupby(y).x.agg(['sum', 'size'])
    return q[q['size'] == len(months)]['sum']


def label(months):
    return f'{months[0]}월' if len(months) == 1 else f'{months[0]}~{months[-1]}월'


def monthly(p, index, group, end_month):
    """종목 × 달 수익률과 코스피 대비 초과. 수정주가 오류로 보이는 달(하루 ±35% 초과)은 뺌"""
    p = p.sort_values(['code', 'date'])
    p = p.assign(m=p.date.str[:7], f=np.log1p(p.chg.fillna(0) / 100).replace(-np.inf, -5), bad=p.chg.abs() > 35)
    M = p.groupby(['code', 'm']).agg(f=('f', 'sum'), bad=('bad', 'max'), mc=('mcap', 'last')).reset_index()
    M['r'], M['pm'], M['g'] = np.exp(M.f) - 1, M.groupby('code').mc.shift(1), M.code.map(group)
    M = M[~M.bad & (M.pm >= MIN_CAP) & M.code.str.endswith('0') & (M.m < end_month)]
    k = index.sort_index().groupby(lambda d: d[:7]).last().pct_change()
    M['x'] = M.r.clip(-1, 1) - M.m.map(k)
    return M.dropna(subset=['x'])


def by_group(M):
    G = M[M.g.notna()].groupby(['g', 'm']).agg(x=('x', 'mean'), n=('x', 'size')).reset_index()
    return G[(G.n >= 3) | ((G.g == '메모리') & (G.n >= 2))]


def clean_fin(f):
    """연결 우선, 누적 영업이익(c)과 전년 같은 기간(p)"""
    f = f.assign(k=(f.fs == 'CFS').astype(int)).sort_values('k').drop_duplicates(['code', 'year', 'reprt'], keep='last')
    y = f.reprt == '11011'
    f = f.assign(c=np.where(y, f.cur, f.cur_add.fillna(f.cur)), p=np.where(y, f.prev, f.prev_add.fillna(f.prev)))
    f['am'] = [f'{a + KNOWN[r][0]:04d}-{KNOWN[r][1]:02d}' for a, r in zip(f.year, f.reprt)]
    return f.dropna(subset=['c', 'p'])


def earnings(M, f):
    """달마다: 이익 30% 이상 는 종목 빼기 줄거나 적자인 종목"""
    f, rows = f.sort_values('am')[['code', 'am', 'c', 'p']], []
    for m in sorted(x for x in M.m.unique() if x >= '2016-04'):
        k = f[f.am <= m].drop_duplicates('code', keep='last')
        rows.append(k[k.am >= f'{int(m[:4]) - 1}-{m[5:]}'].assign(m=m))
    D = M.merge(pd.concat(rows), on=['code', 'm'])
    good = (D.c > 0) & (D.p > 0) & (D.c >= D.p * 1.3)
    bad = (D.c <= 0) | ((D.p > 0) & (D.c < D.p * 0.9))
    s = D[good].groupby('m').x.mean() - D[bad].groupby('m').x.mean()
    return s.dropna().rename('x').reset_index()


def candidates(end, plan, names, group, f, scr):
    """컨센(그날까지 마지막), 최근 누적 이익, 1년 고점 대비로 거른 종목"""
    with ro('dashboard.db') as d:
        a = d.execute('select max(as_of) from consensus_trend where as_of<=?', (end,)).fetchone()[0]
        c = pd.read_sql_query("select code, fy, now, m3 from consensus_trend where as_of=? and metric='op' and fy in (?,?)", d, params=(a, plan - 1, plan))
    with ro('history.db') as h:
        p = pd.read_sql_query('select date, code, chg, mcap from hp where date>? and date<=?', h, params=(f'{int(end[:4]) - 1}{end[4:]}', end))
    p = p.sort_values('date')
    p['i'] = p.groupby('code').chg.transform(lambda s: (1 + s.fillna(0) / 100).cumprod())
    X = p.groupby('code').agg(mcap=('mcap', 'last'), i=('i', 'last'), hi=('i', 'max'), d=('date', 'last'))
    X = X[X.d == p.date.max()]
    f = f[f.am <= end[:7]].assign(o=lambda q: q.year * 10 + q.reprt.map(ORDER))
    n = f.groupby('o').code.nunique()
    o = n[n >= n.max() / 2].index.max()          # 절반 넘게 나온 가장 최근 보고서
    X = X.join(f[f.o == o].set_index('code')[['c', 'p']])
    w = c.pivot(index='code', columns='fy', values=['now', 'm3']).reindex(columns=[(x, y) for x in ('now', 'm3') for y in (plan - 1, plan)])
    w.columns = ['base', 'op', 'b3', 'op3']
    X = X.join(w)
    pct = lambda a, b: (a / b.where(b > 0) - 1) * 100
    X = X.assign(name=X.index.map(names), g=X.index.map(group), ytd_op=pct(X.c, X.p), next_op=pct(X.op, X.base), rev3m=pct(X.op, X.op3), from_high=(X.i / X.hi - 1) * 100, por=X.mcap / X.op.where(X.op > 0))
    ok = (X.mcap >= scr['mcap']) & (X.c > 0) & (X.ytd_op >= scr['ytd_op']) & (X.next_op >= scr['next_op']) & (X.rev3m >= scr['rev3m']) & (X.from_high <= scr['from_high'])
    return X, X[ok].sort_values(['g', 'mcap'], ascending=[True, False]), a, f"{o // 10}년 {NAME[{v: k for k, v in ORDER.items()}[o % 10]]}"


def draw(a, u, sp, conf, plan, first, last, path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    for n in ('Pretendard-Regular', 'Pretendard-Bold'):
        font_manager.fontManager.addfont(str(font_file(n)))
    plt.rcParams.update({'font.family': ['Pretendard', 'Apple SD Gothic Neo'], 'axes.unicode_minus': False})
    rows = [r for r in conf['rows'] if r['group'] in a.index]
    n = len(rows)
    fig, ax = plt.subplots(figsize=(18, 4.4 + 0.6 * n), dpi=130)
    fig.patch.set_facecolor('white')
    cm = plt.get_cmap('RdBu_r')
    f = lambda v: '0.0' if round(v, 1) == 0 else f'{v:+.1f}'.replace('-', '−')
    for m in range(1, 13):
        ax.text(m - .5, -3.55, f'{m}월', ha='center', fontsize=16, fontweight='bold')
    hot = set()
    for s, e, t in conf['band']:
        if t == '실적주':
            hot |= set(range(s, e + 1))
        ax.add_patch(plt.Rectangle((s - 1 + .03, -3.3), e - s + .94, .55, color={'실적주': '#900000', '테마주': '#E2C8C5'}.get(t, '#BBBBBB')))
        ax.text((s - 1 + e) / 2, -3.02, t, ha='center', va='center', fontsize=14, fontweight='bold', color='white' if t == '실적주' else '#111')
    k = 1.62 / max(sp.max(), 0.1)
    for m, v in sp.items():
        y = -1.0 - max(v, 0) * k
        ax.add_patch(plt.Rectangle((m - .78, y), .56, max(-1.0 - y, .03), color='#900000' if m in hot else '#B9B9B9'))
        ax.text(m - .5, -.62, f(v), ha='center', fontsize=13.5, fontweight='bold' if m in hot else 'normal')
    ax.text(-.12, -1.55, '이익이 30% 이상 는 종목\n빼기 줄어든 종목(%p)', ha='right', va='center', fontsize=13.5, linespacing=1.35)
    for i, r in enumerate(rows):
        ax.text(-.12, i + .4, r['label'], ha='right', va='center', fontsize=15)
        for m in range(1, 13):
            v, w = a.at[r['group'], m], u.at[r['group'], m]
            if np.isnan(v):
                continue
            dark = abs(v) > 4.2
            ax.add_patch(plt.Rectangle((m - 1 + .02, i - .07), .96, .94, color=cm(.5 + .42 * max(-1, min(1, v / 5.5)))))
            ax.text(m - .5, i + .26, f(v), ha='center', va='center', fontsize=14.5, fontweight='bold' if abs(v) >= 2 else 'normal', color='white' if dark else '#111')
            ax.text(m - .5, i + .65, f'{w:.0f}%', ha='center', va='center', fontsize=11, color='white' if dark else '#666')
    for i, r in enumerate(rows):
        for s, e in r['boxes']:
            ax.add_patch(plt.Rectangle((s - 1 + .02, i - .07), e - s + .96, .94, fill=False, ec='#111', lw=3.2, zorder=5))
    ax.text(-2.75, -4.35, f'업종별 월별 계절성({first}~{last}년)과 {plan}년에 사거나 들고 갈 구간', fontsize=22, fontweight='bold')
    ax.text(12, n + .3, f'검은 테두리 = {plan}년에 사거나 들고 갈 구간(조건이 맞을 때)', ha='right', fontsize=14, fontweight='bold')
    ax.text(12, n + .72, '칸 위 숫자 = 코스피 대비 월 수익률 중앙값(%p), 아래 = 코스피를 이긴 해 비율. 시총 1,000억 이상 종목 단순 평균, 지금 업종 구성 기준. 업종마다 기간이 다름.', ha='right', fontsize=11.5, color='#777')
    ax.text(12, n + 1.05, f'이익 증가는 그달에 알 수 있는 누적 영업이익 전년비(2016~{last}년). 자료: KRX, DART, 네이버', ha='right', fontsize=11.5, color='#777')
    ax.set_xlim(-2.8, 12.1)
    ax.set_ylim(n + 1.2, -4.8)
    ax.axis('off')
    fig.savefig(path, bbox_inches='tight', metadata={'Software': None})
    plt.close(fig)


def line(r):
    return f'| {r.name_} | {r.g} | {r.mcap / 1e4:,.1f}조 | {r.por:.1f}배 | {r.ytd_op:+.0f}% | {r.next_op:+.0f}% | {r.rev3m:+.1f}% | {r.from_high:.0f}% |'


def main():
    ap = argparse.ArgumentParser(description='위클리 업종 계절성')
    ap.add_argument('date', help='그 주 마지막 거래일(YYYY-MM-DD)')
    ap.add_argument('--year', type=int, help='계획 연도(기본: 10월부터는 다음 해)')
    ap.add_argument('--watch', default='', help='따로 볼 종목 이름, 쉼표로')
    a = ap.parse_args()
    plan = a.year or int(a.date[:4]) + (int(a.date[5:7]) >= 10)
    conf = json.loads(CONF.read_text(encoding='utf-8'))
    with ro('history.db') as h, ro('dashboard.db') as d:
        p = pd.read_sql_query('select date, code, chg, mcap from hp where date>=? and date<=?', h, params=(START, a.date))
        names = dict(h.execute('select code, name from hname').fetchall())
        idx = pd.read_sql_query("select date, close from hidx where code='KOSPI' and date>=? and date<=?", h, params=('2009-12-01', a.date)).set_index('date').close
        fin = clean_fin(pd.read_sql_query("select * from fin where acc='op'", h))
        sec = dict(d.execute('select code, name from naver_sector').fetchall())
    if p.date.max() < a.date:
        sys.exit(f'history.db 일봉이 {p.date.max()} 까지뿐. 다음 daily 뒤에 다시 돌릴 것')
    group = assign(json.loads(BM.read_text(encoding='utf-8')), {c: names.get(c, c) for c in p.code.unique()}, sec)
    miss = [r['group'] for r in conf['rows'] if r['group'] not in set(group.values())]
    if miss:
        sys.exit(f'weekly_bm.json 에 없는 묶음 이름: {miss}')
    M = monthly(p, idx, group, a.date[:7])
    G, E = by_group(M), earnings(M, fin)
    G['mm'], E['mm'] = G.m.str[5:].astype(int), E.m.str[5:].astype(int)
    med = G.pivot_table(index='g', columns='mm', values='x', aggfunc='median') * 100
    win = G.assign(h=G.x > 0).pivot_table(index='g', columns='mm', values='h', aggfunc='mean') * 100
    sp = E.groupby('mm').x.median() * 100
    out = OUT / f"pairs_{a.date[2:].replace('-', '')}"
    out.mkdir(parents=True, exist_ok=True)
    draw(med, win, sp, conf, plan, G.m.min()[:4], G.m.max()[:4], out / 'season.png')

    W, wins = conf['windows'], {}
    L = [f'계절성 {G.m.min()}~{G.m.max()}, 코스피 대비. 칸 = 중앙값(%p) 이긴 해/전체', '', '| 업종 | ' + ' | '.join(label(w) for w in W) + ' |', '| ' + ' | '.join(['---'] * (len(W) + 1)) + ' |']
    for g in [r['group'] for r in conf['rows']] + sorted(set(G.g) - {r['group'] for r in conf['rows']}):
        cells = []
        for w in W:
            q = window(G[G.g == g], w)
            wins.setdefault(g, {})[label(w)] = dict(med=q.median() * 100, win=int((q > 0).sum()), n=len(q), last=q.iloc[-1] * 100 if len(q) else None)
            cells.append(f'{q.median() * 100:+.1f} {(q > 0).sum()}/{len(q)}' if len(q) else '')
        L.append(f'| {g} | ' + ' | '.join(cells) + ' |')
    L += ['', '이익 30% 이상 는 종목 빼기 줄어든 종목']
    eff = {}
    for w in ([2, 3, 4, 5, 6, 7], [9, 10, 11, 12, 1]):
        q = window(E, w)
        eff[label(w)] = dict(med=q.median() * 100, win=int((q > 0).sum()), n=len(q))
        L.append(f'{label(w)}: {q.median() * 100:+.1f}%p, {(q > 0).sum()}/{len(q)}')
    X, C, asof, rep = candidates(a.date, plan, names, group, fin, conf['screen'])
    s = conf['screen']
    head = [f'| 종목 | 업종 | 시총 | {plan}E POR | {rep} 영업이익 | {plan}E 증가율 | 3개월 추정 | 1년 고점 대비 |', '| ' + ' | '.join(['---'] * 8) + ' |']
    L += ['', f"실적주 후보 {len(C)}개: 시총 {s['mcap']:,}억 이상, {rep} 영업이익 +{s['ytd_op']}% 이상, {plan}년 +{s['next_op']}% 이상, 3개월 추정 {s['rev3m']}% 이상, 1년 고점 대비 {s['from_high']}% 이하(컨센 {asof})",
          '업종별: ' + ', '.join(f'{g} {k}' for g, k in C.g.value_counts().items()), ''] + head
    L += [line(r) for r in C.rename(columns={'name': 'name_'}).itertuples()]
    (out / 'season.md').write_text('\n'.join(L) + '\n', encoding='utf-8')
    (out / 'season.json').write_text(json.dumps(dict(date=a.date, plan=plan, median=med.round(2).to_dict('index'), win=win.round(1).to_dict('index'), earnings=sp.round(2).to_dict(), effect=eff, windows=wins,
        candidates=C.drop(columns=['i', 'hi', 'd']).reset_index().to_dict('records')), ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    print('\n'.join(L))
    w = [x.strip() for x in a.watch.split(',') if x.strip()]
    if w:
        print('\n따로 볼 종목(파일에 안 남김)\n' + '\n'.join(head))
        for r in X[X.name.isin(w)].rename(columns={'name': 'name_'}).itertuples():
            print(line(r))
        lost = set(w) - set(X.name)
        if lost:
            print('못 찾은 종목:', ', '.join(lost))
    print(out / 'season.png')


if __name__ == '__main__':
    main()
