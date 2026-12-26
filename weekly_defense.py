"""위클리: 미국 국방예산 항목별로 거래대금이 어디로 갔는지(미국, 국내).

python3.14 weekly_defense.py 2026-12-24        → logs/weekly/pairs_YYMMDD/defense.md, defense.json, defense_flow.png, defense_event.png
묶음과 사건 날짜는 weekly_defense.json. 비중 = 묶음 거래대금 / 시장 거래대금(미국은 S&P500 합계, 국내는 상장 주식 전체).
기준 해(base)가 끝나기 60일 전 뒤에 상장한 종목은 상장 초 거래가 비중을 부풀려서 뺌.
"""
import argparse
import io
import json
import math
import sys
import urllib.request
from datetime import date, timedelta

import pandas as pd

from weekly_pairs import OUT, ROOT, font_file, fridays, ro

CONF = ROOT / 'weekly_defense.json'
WIKI = 'https://en.wikipedia.org/wiki/List_of_S%26P_500_companies'


def share(tv, groups, market):
    """날짜 × 묶음 비중(%)"""
    return pd.DataFrame({g: tv[v].sum(axis=1) for g, v in groups.items() if v}).div(market, axis=0) * 100


def drop_new(groups, first, limit):
    """limit 뒤에 상장한 종목 빼기. 돌려주는 값: 남은 묶음, 뺀 이름"""
    keep = {g: [x for x in v if first.get(x, '9999') <= limit] for g, v in groups.items()}
    return keep, [x for g, v in groups.items() for x in v if x not in keep[g]]


def event_change(s, day, after=5, before=20):
    """사건 뒤 5거래일 평균 비중 / 앞 20거래일 평균 비중. 뒤 날짜가 모자라면 있는 만큼"""
    a, b = s[s.index < day].iloc[-before:], s[s.index >= day].iloc[:after]
    return b.mean() / a.mean()


def load_us(groups, start, end):
    import yfinance as yf
    stop = (date.fromisoformat(end) + timedelta(days=1)).isoformat()
    get = lambda t: yf.download(t, start=start, end=stop, auto_adjust=False, progress=False, threads=True)
    req = urllib.request.Request(WIKI, headers={'User-Agent': 'Mozilla/5.0'})
    sp = pd.read_html(io.StringIO(urllib.request.urlopen(req, timeout=20).read().decode()))[0].Symbol.str.replace('.', '-').tolist()
    d, m = get(sum(groups.values(), [])), get(sp)
    for x in (d, m):
        x.index = [str(i)[:10] for i in x.index]
    c = d['Close']
    return c * d['Volume'], (m['Close'] * m['Volume']).sum(axis=1), c.ffill(), {x: str(c[x].first_valid_index()) for x in c}


def load_kr(groups, start, end):
    with ro('history.db') as h:
        nm = pd.read_sql_query('select code, name, first from hname', h).drop_duplicates('code').set_index('code')
        p = pd.read_sql_query('select date, code, chg, tv from hp where date>=? and date<=?', h, params=(start, end))
    want = set(sum(groups.values(), []))
    miss = want - set(nm.name)
    if miss:
        sys.exit(f'history.db 에 없는 이름: {sorted(miss)}')
    p['n'] = p.code.map(nm.name)
    q = p[p.n.isin(want)]
    idx = (1 + q.pivot_table(index='date', columns='n', values='chg', aggfunc='first').fillna(0) / 100).cumprod()
    tv = q.pivot_table(index='date', columns='n', values='tv', aggfunc='sum')
    return tv, p.groupby('date').tv.sum(), idx, nm.drop_duplicates('name').set_index('name')['first'].to_dict()


def table(tv, mk, px, first, groups, conf, end, unit):
    base = conf['base']
    keep, out = drop_new(groups, first, (date(int(base), 12, 31) - timedelta(days=60)).isoformat())
    s = share(tv, keep, mk)
    b = s[s.index.str[:4] == base].mean()
    mon = s.groupby(s.index.str[:7]).mean().div(b)
    W = fridays(end, 8)
    wk = lambda i: s[(s.index > W[i - 1]) & (s.index <= W[i])].mean()
    p0 = px[px.index <= f'{base}-12-31'].iloc[-1]
    rows = {}
    for g, v in keep.items():
        r = (px[v].iloc[-1] / p0[v] - 1) * 100
        day = tv[v].sum(axis=1) / unit
        rows[g] = dict(base=b[g], day_base=day[day.index.str[:4] == base].mean(), day_4w=day.iloc[-20:].mean(), ret_med=r.median(), ret={k: round(x, 1) for k, x in r.items()},
                       mon={m: round(x, 2) for m, x in mon[g].items() if m[:4] > base}, ev={d: round(event_change(s[g], d), 2) for d, _ in conf['events']},
                       wk_prev=wk(-2)[g] / b[g], wk_now=wk(-1)[g] / b[g], m1=s[g].iloc[-20:].mean() / s[g].iloc[-40:-20].mean())
    return rows, out


def show(title, rows, conf, unit):
    mons = list(next(iter(rows.values()))['mon'])
    L = [f'## {title}: 시장 거래대금 비중, {conf["base"]}년 평균 = 1.0', '| 묶음 | ' + ' | '.join(f'{int(m[5:])}월' for m in mons) + f' | 지난주 | 이번 주 | 하루 평균({unit}) | 연간 중간값 |', '| ' + ' | '.join(['---'] * (len(mons) + 5)) + ' |']
    L += [f'| {g} | ' + ' | '.join(f'{r["mon"][m]:.2f}' for m in mons) + f' | {r["wk_prev"]:.2f} | {r["wk_now"]:.2f} | {r["day_base"]:,.0f} → {r["day_4w"]:,.0f} | {r["ret_med"]:+.0f}% |' for g, r in rows.items()]
    L += ['', '사건 뒤 5거래일 / 앞 20거래일 비중', '| 묶음 | ' + ' | '.join(f'{d[5:]} {n}' for d, n in conf['events']) + ' |', '| ' + ' | '.join(['---'] * (len(conf['events']) + 1)) + ' |']
    L += [f'| {g} | ' + ' | '.join(f'{r["ev"][d]:.2f}' for d, _ in conf['events']) + ' |' for g, r in rows.items()]
    return L + [''] + [f'{g}: ' + ', '.join(f'{k} {v:+.0f}' for k, v in sorted(r['ret'].items(), key=lambda x: -x[1])) for g, r in rows.items()] + ['']


def color(v):
    """1.0 이 회색, 늘면 빨강, 줄면 파랑. 4배와 4분의 1에서 끝. 돌려주는 값: 칸 색, 글자색"""
    t = max(-1.0, min(1.0, math.log(max(v, 0.01)) / math.log(4)))
    end = (0x90, 0, 0) if t > 0 else (0x1F, 0x4E, 0x8C)
    c = [round(a + (b - a) * abs(t)) for a, b in zip((0xEE, 0xEE, 0xEE), end)]
    return '#%02x%02x%02x' % tuple(c), 'white' if abs(t) > 0.55 else '#111'


def canvas(w, h):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    for n in ('Pretendard-Regular', 'Pretendard-Bold'):
        font_manager.fontManager.addfont(str(font_file(n)))
    plt.rcParams.update({'font.family': ['Pretendard', 'Apple SD Gothic Neo'], 'axes.unicode_minus': False})
    fig, ax = plt.subplots(figsize=(w, h), dpi=130)
    fig.patch.set_facecolor('white')
    ax.axis('off')
    return plt, fig, ax


def cell(ax, plt, x, y, v, w=1.0, bold=False):
    bg, ink = color(v)
    ax.add_patch(plt.Rectangle((x + 0.03, y - 0.46), w - 0.06, 0.92, fc=bg, lw=0))
    ax.text(x + w / 2, y, f'{v:.1f}', ha='center', va='center', fontsize=12.5, color=ink, fontweight='bold' if bold else 'normal')


def draw_flow(res, conf, end, path):
    """묶음 × 달 비중. 미국은 예산 요청과 지금 상태를 같이 적음"""
    plt, fig, ax = canvas(18.5, 11.2)
    y = 0
    for key, title, unit, div in (('us', '미국', '억 달러', 100), ('kr', '국내', '억원', 1)):
        rows = res[key]['rows']
        mons = list(next(iter(rows.values()))['mon'])
        x1 = 8.2 + len(mons)
        ax.text(0, y, title, fontsize=16, fontweight='bold', va='center')
        if key == 'us':
            ax.text(3.3, y, '예산(억 달러): 요청 → 지금', fontsize=12, color='#555', va='center')
        for i, m in enumerate(mons):
            ax.text(8.5 + i, y, f'{int(m[5:])}월', ha='center', va='center', fontsize=12, color='#555')
        ax.text(x1 + 0.95, y, '이번 주', ha='center', va='center', fontsize=12.5, fontweight='bold')
        ax.text(x1 + 4.75, y, f'하루 거래대금({unit})', ha='right', va='center', fontsize=12, color='#555')
        ax.text(x1 + 6.6, y, '올해 수익률', ha='right', va='center', fontsize=12, color='#555')
        for g, r in rows.items():
            y += 1
            ax.text(0, y, g, fontsize=14, va='center', color='#111')
            if key == 'us':
                ax.text(3.3, y, conf['budget'].get(g, ''), fontsize=12, va='center', color='#333')
            for i, m in enumerate(mons):
                cell(ax, plt, 8 + i, y, r['mon'][m])
            cell(ax, plt, x1 + 0.4, y, r['wk_now'], 1.1, True)
            f = (lambda v: f'{v / div:.1f}') if div > 1 else (lambda v: f'{v:,.0f}')
            ax.text(x1 + 4.75, y, f'{f(r["day_base"])} → {f(r["day_4w"])}', ha='right', va='center', fontsize=12.5, color='#111')
            ax.text(x1 + 6.6, y, f'{r["ret_med"]:+.0f}%'.replace('-', '−'), ha='right', va='center', fontsize=13.5, fontweight='bold', color='#C62828' if r['ret_med'] > 0 else '#1565C0')
        y += 1.6
    ax.text(0, -2.3, f'국방예산 항목별 거래대금 비중({conf["base"]}년 평균 = 1.0)', fontsize=20, fontweight='bold', va='center')
    ax.text(0, -1.35, '빨강은 작년보다 돈이 더 몰린 달, 파랑은 빠진 달. 비중은 시장 전체 거래대금으로 나눈 값', fontsize=13, color='#555', va='center')
    ax.text(26.8, y - 0.4, f'{end} 기준. 하루 거래대금은 {conf["base"]}년 평균 → 최근 20거래일, 수익률은 종목 중간값. 미국 시장은 S&P500 합계. 자료: 미 국방부, 상원 세출위, KRX, 야후파이낸스', ha='right', fontsize=11, color='#777')
    ax.set_xlim(-0.2, 27.0)
    ax.set_ylim(y, -2.9)
    fig.savefig(path, bbox_inches='tight', metadata={'Software': None})
    plt.close(fig)


def draw_event(res, conf, path):
    """사건 뒤 5거래일 / 앞 20거래일. 대형 방산주 실적 발표와 겹친 날(earnings)은 뺌"""
    ev = [e for e in conf['events'] if e[0] not in conf.get('earnings', [])]
    plt, fig, ax = canvas(17, 6.6)
    for x0, key, title in ((0, 'us', '미국'), (12.6, 'kr', '국내')):
        ax.text(x0, 0, title, fontsize=16, fontweight='bold', va='center')
        for i, (d, n) in enumerate(ev):
            ax.text(x0 + 4.2 + i * 1.5, 0, f'{int(d[5:7])}/{int(d[8:])}\n{n}', ha='center', va='center', fontsize=10.5, color='#333', linespacing=1.35)
        for j, (g, r) in enumerate(res[key]['rows'].items(), 1):
            ax.text(x0, j + 0.3, g, fontsize=13.5, va='center', color='#111')
            for i, (d, _) in enumerate(ev):
                cell(ax, plt, x0 + 3.45 + i * 1.5, j + 0.3, r['ev'][d], 1.5)
    n = max(len(res[k]['rows']) for k in ('us', 'kr'))
    ax.text(0, -2.0, '돈은 얘기가 처음 나온 날 몰리고, 미국은 예산안이 나오자 빠짐', fontsize=20, fontweight='bold', va='center')
    ax.text(0, -1.2, '발표 뒤 5거래일 거래대금 비중 ÷ 앞 20거래일 비중. 1보다 크면 돈이 들어온 것', fontsize=13, color='#555', va='center')
    ax.text(23.6, n + 1.2, '4/21 항목별 세부와 7/23 하원 통과는 대형 방산주 실적 발표와 겹쳐서 뺌. 자료: KRX, 야후파이낸스', ha='right', fontsize=11, color='#777')
    ax.set_xlim(-0.2, 23.8)
    ax.set_ylim(n + 1.5, -2.5)
    fig.savefig(path, bbox_inches='tight', metadata={'Software': None})
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description='국방예산 항목별 거래대금')
    ap.add_argument('date', help='그 주 마지막 거래일(YYYY-MM-DD)')
    a = ap.parse_args()
    conf = json.loads(CONF.read_text(encoding='utf-8'))
    start = f"{conf['base']}-01-01"
    res, L = {}, []
    for key, title, load, unit, un in (('us', '미국', load_us, 1e6, '백만 달러'), ('kr', '국내', load_kr, 1, '억원')):
        tv, mk, px, first = load(conf[key], start, a.date)
        if tv.index.max() < a.date:
            sys.exit(f'{title} 자료가 {tv.index.max()} 까지뿐')
        rows, out = table(tv, mk, px, first, conf[key], conf, a.date, unit)
        res[key] = dict(rows=rows, dropped=out)
        L += show(title, rows, conf, un) + [f'{title}에서 뺀 새 상장: {", ".join(out) or "없음"}', '']
    out = OUT / f"pairs_{a.date[2:].replace('-', '')}"
    out.mkdir(parents=True, exist_ok=True)
    (out / 'defense.md').write_text('\n'.join(L) + '\n', encoding='utf-8')
    (out / 'defense.json').write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    draw_flow(res, conf, a.date, out / 'defense_flow.png')
    draw_event(res, conf, out / 'defense_event.png')
    print('\n'.join(L))


if __name__ == '__main__':
    main()
