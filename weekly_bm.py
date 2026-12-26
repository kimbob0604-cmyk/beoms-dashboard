"""위클리: 한 주 거래대금이 어느 사업모델(BM)에 몰렸는지.

python3.14 weekly_bm.py 2026-12-24            → logs/weekly/pairs_YYMMDD/bm_flow.png, bm.md, bm.json
묶음 규칙은 weekly_bm.json. 한 종목은 한 묶음에만 들어가서 비중 합이 100%.
거래대금은 history.db hp(국내 상장 주식 전체, ETF 없음). 상장 뒤 10거래일 안의 거래는 새내기 몫으로 따로 셈.
"""
import argparse
import json
import sys

import numpy as np
import pandas as pd

from weekly_pairs import OUT, ROOT, font_file, fridays, md, ro

CONF = ROOT / 'weekly_bm.json'
NEW_DAYS, WEEKS, BASE = 10, 8, 4


def assign(conf, names, sector):
    """종목코드 → 묶음 이름. stocks 가 먼저, 남으면 네이버 업종, 그래도 없으면 rest"""
    by_name, by_sec = {}, {}
    for g in conf['groups']:
        for table, key in ((by_name, 'stocks'), (by_sec, 'naver')):
            for x in g.get(key, []):
                if x in table:
                    raise ValueError(f"{x} 이 {table[x]}, {g['name']} 두 묶음에 있음")
                table[x] = g['name']
    return {c: by_name.get(n) or by_sec.get(sector.get(c)) or conf['rest'] for c, n in names.items()}


def shares(p, group, first, W):
    """주별 비중(%). 돌려주는 값: 묶음 × 주, 새내기 몫 묶음 × 주, 종목 × 주"""
    p = p.assign(w=pd.cut(p.date.map(lambda d: pd.Timestamp(d)), [pd.Timestamp(x) for x in W], labels=W[1:]).astype(str), g=p.code.map(group))
    days = sorted(p.date.unique())
    idx = {d: i for i, d in enumerate(days)}
    age = p.date.map(idx) - p.code.map(lambda c: idx.get(first.get(c), -10 ** 6))
    tot = p.groupby('w').tv.sum()
    f = lambda q, k: (q.pivot_table(index=k, columns='w', values='tv', aggfunc='sum').reindex(columns=W[1:]) / tot.reindex(W[1:]) * 100).fillna(0)
    a = f(p, 'g')
    fresh = set(p[(age < NEW_DAYS) & p.w.isin(W[-2:])].code)
    return a, f(p[age < NEW_DAYS], 'g').reindex(a.index).fillna(0), f(p, 'code'), tot.reindex(W[1:]), fresh


def returns(p, group, W):
    """이번 주 묶음 수익률: 시총 1,000억 이상 보통주 단순 평균"""
    q = p[(p.date > W[-2]) & p.code.str.endswith('0')]
    last = q.sort_values('date').groupby('code').mcap.last()
    q = q[q.code.isin(last[last >= 1000].index)]
    r = q.assign(f=1 + q.chg.fillna(0) / 100).groupby('code').f.prod() - 1
    return (r.groupby(r.index.map(group)).mean() * 100)


def draw(t, info, path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    for n in ('Pretendard-Regular', 'Pretendard-Bold'):
        font_manager.fontManager.addfont(str(font_file(n)))
    plt.rcParams.update({'font.family': ['Pretendard', 'Apple SD Gothic Neo'], 'axes.unicode_minus': False, 'hatch.linewidth': 1.4})
    fig, ax = plt.subplots(figsize=(17, 1.9 + 0.56 * len(t)), dpi=130)
    fig.patch.set_facecolor('white')
    for i, r in enumerate(t.itertuples()):
        ax.barh(i - 0.2, r.prev, 0.34, color='#C9C9C9')
        ax.barh(i + 0.18, r.now, 0.38, color='#900000')
        if r.new >= 0.05:
            ax.barh(i + 0.18, r.new, 0.38, left=r.now - r.new, color='#E2C8C5', edgecolor='#900000', hatch='////', lw=0)
        ax.plot([r.base] * 2, [i - 0.42, i + 0.42], color='#111', lw=1.6)
        ax.text(max(r.now, r.prev, r.base) + 0.4, i, f'{r.prev:.1f} → {r.now:.1f}', va='center', fontsize=13, color='#111')
        ax.text(-0.4, i, r.Index, ha='right', va='center', fontsize=14, color='#111')
        for x, v, fs in ((49.0, r.chg, 15), (54.8, r.core, 13)):
            v = round(v, 1) + 0.0
            ax.text(x, i, f'{v:+.1f}' if v else '0.0', ha='right', va='center', fontsize=fs, fontweight='bold', color='#C62828' if v > 0 else '#1565C0' if v < 0 else '#777')
        ax.text(60.2, i, '' if np.isnan(r.ret) else f'{r.ret:+.1f}%', ha='right', va='center', fontsize=13, color='#C62828' if r.ret > 0 else '#1565C0')
        ax.text(61.4, i, r.who, va='center', fontsize=11.5, color='#333')
    top = -1.0
    for x, s in ((49.0, '비중 변화(%p)'), (54.8, '새내기 빼고'), (60.2, '평균 수익률')):
        ax.text(x, top, s, ha='right', fontsize=11.5, color='#555')
    ax.text(61.4, top, '비중이 많이 바뀐 종목(%p)', fontsize=11.5, color='#555')
    ax.text(-11.6, -2.6, info['title'], fontsize=20, fontweight='bold')
    y = -1.75
    for x, c, h, s in ((-11.5, '#C9C9C9', None, info['prev']), (-1.6, '#900000', None, info['now']), (8.8, '#E2C8C5', '////', f'이번 주 가운데 새내기(상장 {NEW_DAYS}거래일 안) 몫')):
        ax.add_patch(plt.Rectangle((x, y - 0.18), 0.9, 0.4, fc=c, ec='#900000' if h else c, hatch=h, lw=0))
        ax.text(x + 1.15, y, s, va='center', fontsize=12)
    ax.plot([31.0] * 2, [y - 0.25, y + 0.25], color='#111', lw=1.6)
    ax.text(31.4, y, f'직전 {BASE}주 평균', va='center', fontsize=12)
    ax.text(78.0, len(t) + 0.1, info['note'], ha='right', fontsize=11, color='#777')
    ax.set_xlim(-11.7, 78.2)
    ax.set_ylim(len(t) + 0.3, -3.1)
    ax.axis('off')
    fig.savefig(path, bbox_inches='tight', metadata={'Software': None})
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description='위클리 BM별 거래대금 비중')
    ap.add_argument('date', help='그 주 마지막 거래일(YYYY-MM-DD)')
    a = ap.parse_args()
    conf = json.loads(CONF.read_text(encoding='utf-8'))
    W = fridays(a.date, WEEKS)
    with ro('history.db') as h, ro('dashboard.db') as d:
        p = pd.read_sql_query('select date, code, chg, mcap, tv from hp where date>? and date<=?', h, params=(W[0], W[-1]))
        nm = pd.read_sql_query('select code, name, first from hname', h).drop_duplicates('code').set_index('code')
        sec = dict(d.execute('select code, name from naver_sector').fetchall())
    if p.date.max() < a.date:
        sys.exit(f'history.db 일봉이 {p.date.max()} 까지뿐. 다음 daily 뒤에 다시 돌릴 것')
    miss = [x for g in conf['groups'] for x in g.get('stocks', []) if x not in set(nm.name)]
    names = {c: nm.name.get(c, c) for c in p.code.unique()}
    group = assign(conf, names, sec)
    G, N, S, tot, fresh = shares(p, group, nm['first'].to_dict(), W)
    ret, now, prev = returns(p, group, W), W[-1], W[-2]
    dS = S[now] - S[prev]
    rows = []
    for g in G.index:
        m = dS[[c for c in dS.index if group[c] == g]]
        m = m[m.abs() >= 0.1]
        m = m.reindex(m.abs().sort_values(ascending=False).index)[:3]
        rows.append(dict(g=g, prev=G.at[g, prev], now=G.at[g, now], chg=G.at[g, now] - G.at[g, prev], base=G.loc[g, W[-1 - BASE]:prev].mean(),
                         new=N.at[g, now], new_prev=N.at[g, prev], core=sum(dS[c] for c in dS.index if group[c] == g and c not in fresh), ret=ret.get(g, np.nan), who=', '.join(f'{names[c]} {v:+.1f}' for c, v in m.items())))
    t = pd.DataFrame(rows).set_index('g').sort_values('now', ascending=False)
    if abs(t.now.sum() - 100) > 0.01 or abs(t.prev.sum() - 100) > 0.01:
        sys.exit('비중 합이 100% 가 아님')
    nd = {w: p[(p.date > x) & (p.date <= w)].date.nunique() for x, w in zip(W, W[1:])}
    top = {w: S[w].nlargest(10).sum() for w in (prev, now)}
    out = OUT / f"pairs_{a.date[2:].replace('-', '')}"
    out.mkdir(parents=True, exist_ok=True)
    lab = lambda w: md(p[p.date <= w].date.max())
    info = dict(title='한 주 거래대금은 어느 사업모델로 갔나(전체 = 100%)', prev=f'지난주({lab(prev)}까지)', now=f'이번 주({lab(now)}까지)',
                note='평균 수익률은 시총 1,000억 이상 보통주 단순 평균. ETF 제외. 자료: KRX, 네이버')
    draw(t, info, out / 'bm_flow.png')
    L = [f"하루 평균 거래대금 {tot[prev] / nd[prev] / 1e4:.1f}조 → {tot[now] / nd[now] / 1e4:.1f}조", f"상위 10종목 비중 {top[prev]:.1f} → {top[now]:.1f}%",
         f"새내기(상장 {NEW_DAYS}거래일 안) 비중 {N[prev].sum():.1f} → {N[now].sum():.1f}%", '', '| 사업모델 | 직전 4주 평균 | 지난주 | 이번 주 | 변화(%p) | 새내기 빼고 변화 | 새내기 몫 | 평균 수익률 | 많이 바뀐 종목(%p) |', '| ' + ' | '.join(['---'] * 9) + ' |']
    L += [f'| {r.Index} | {r.base:.1f} | {r.prev:.1f} | {r.now:.1f} | {r.chg:+.1f} | {r.core:+.1f} | {r.new:.1f} | {r.ret:+.1f}% | {r.who} |' for r in t.itertuples()]
    L += ['', '8주 비중: ' + ' '.join(lab(w) for w in W[1:])]
    L += [f"{g}: " + ' '.join(f'{x:.1f}' for x in G.loc[g]) for g in t.index]
    (out / 'bm.md').write_text('\n'.join(L) + '\n', encoding='utf-8')
    (out / 'bm.json').write_text(json.dumps(dict(date=a.date, days=nd, tot=tot.to_dict(), top10=top, groups=t.reset_index().to_dict('records')), ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    print('\n'.join(L))
    if miss:
        print('확인: 이름이 바뀌었거나 없는 종목', ', '.join(miss))
    print(out / 'bm_flow.png')


if __name__ == '__main__':
    main()
