"""위클리 지표 주간 변화표 — 페이지에 나오는 지표를 금→금 주간 변화로 한 장에 모음(매주 같은 그림, 1. 결론 끝).

  python3 weekly_tbl.py 2026-11-27            # → logs/weekly/wchg_261127.png, .json
  python3 weekly_tbl.py 2026-11-27 --weeks 8  # 보일 주 수(기본 8)

왜(2026-11-30 사용자): 차트를 주 단위로 끊어 보여야 매주 변화량을 쌓아 집계할 수 있다 → 글도 주간 변화율 중심.
먼저 돌릴 것(같은 금요일로):
  ~/Beom's Macro: python3 chartbook.py draw --light --weekly --until <금요일>      → _chartbook/index.json (계열별 주간 변화 52주)
  ~/Beom's Macro: snap.shoot(shots, weekly=True, until=<금요일>) 또는 add_strips   → _snap/series.json (범스매크로 지표 계열)
칸 색 = 그 지표의 최근 52주 주간 변화 표준편차 대비 크기(±3에서 멈춤). 빨강 = 오름, 파랑 = 내림(좋고 나쁨이 아니라 방향).
누적 = 보이는 주들을 이은 값(%는 곱해서, 차이는 더해서).
"""
import argparse
import json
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
MACRO = Path.home() / "Beom's Macro"
OUT = ROOT / 'logs' / 'weekly'

# (묶음, 이름, 출처, 키, 단위) — 단위 '%' = 변화율, 나머지 = 차이
ROWS = [
    ('국장', 'KOSPI', 'cb', 'kospi', '%'),
    ('국장', 'KOSDAQ ÷ KOSPI', 'cb', 'kq_ks', '%'),
    ('국장', 'VKOSPI', 'snap', 'VKOSPI', '%'),
    ('국장', 'ADR(20일)', 'snap', 'ADR (20일)', 'p'),
    ('국장', '한국판 공탐지수', 'snap', '한국판 공탐지수', 'pt'),
    ('국장', '바닥 신호 개수', 'snap', '바닥 신호 개수', '개'),
    ('국장', '신용잔고', 'snap', '한국 신용잔고', '%'),
    ('국장', '트렌드 템플릿 통과(한국)', 'snap', '트렌드 템플릿 통과 — 한국', '%p'),
    ('미국·위험', 'S&P500', 'cb', 'spx', '%'),
    ('미국·위험', 'VIX', 'snap', 'VIX', '%'),
    ('미국·위험', '하이일드 스프레드', 'snap', '하이일드 스프레드', 'bp'),
    ('미국·위험', 'AI 크레딧 스트레스', 'snap', 'AI 크레딧 스트레스', 'pt'),
    ('미국·위험', 'CTA S&P500 포지션', 'snap', 'CTA S&P500 포지션', '%p'),
    ('미국·위험', '위험선호 지수', 'snap', '위험선호 지수', ''),
    ('미국·위험', '미국 10년 금리', 'cb', 'tnx_tlt', 'bp'),
    ('쏠림·스타일', 'S&P 동일 ÷ 시총가중', 'cb', 'ew_cw', '%'),
    ('쏠림·스타일', '나스닥100 시총 ÷ 동일', 'cb', 'ndx_cw_ew', '%'),
    ('쏠림·스타일', '매그7 ÷ 나머지', 'cb', 'mags', '%'),
    ('쏠림·스타일', '모멘텀 ÷ S&P500', 'cb', 'mom', '%'),
    ('쏠림·스타일', '성장 ÷ 가치', 'cb', 'gv', '%'),
    ('쏠림·스타일', '러셀2000 ÷ S&P500', 'cb', 'size', '%'),
    ('쏠림·스타일', 'S&P600 ÷ 러셀2000', 'cb', 'q_small', '%'),
    ('쏠림·스타일', '미국 ÷ 미국 밖', 'cb', 'us_world', '%'),
    ('쏠림·스타일', '다우 운송 ÷ 다우', 'cb', 'dow', '%'),
    ('원자재·환율', '구리 ÷ 브렌트유', 'cb', 'cu_oil', '%'),
    ('원자재·환율', '엔/달러', 'cb', 'ndx_jpy', '%'),
]
SCALE = {'bp': 100}          # snap 계열 하이일드(%p 수준) → bp


def friday_of(d):
    x = date.fromisoformat(d)
    return x + timedelta(days=(4 - x.weekday()) % 7) if x.weekday() <= 4 else x - timedelta(days=x.weekday() - 4)


def weekly_from_series(d, v, unit, until):
    s = pd.Series(v, index=pd.to_datetime([x[:10] for x in d]), dtype=float).dropna()
    s = s[~s.index.duplicated(keep='last')].sort_index()
    s = s[s.index <= pd.Timestamp(until)]
    w = s.resample('W-FRI').last().dropna()
    ch = w.pct_change() * 100 if unit == '%' else w.diff() * SCALE.get(unit, 1)
    return ch.dropna(), s.index[-1]


def load(fri):
    cb = json.loads((MACRO / '_chartbook' / 'index.json').read_text())
    cbw = {c['id']: c['stat'] for c in cb['charts']}
    sn = json.loads((MACRO / '_snap' / 'series.json').read_text())
    if sn.get('until') and sn['until'] != fri.isoformat():
        print(f"주의: _snap/series.json 기준일 {sn['until']} ≠ {fri}")
    rows, last_obs = [], {}
    for grp, name, src, key, unit in ROWS:
        if src == 'cb':
            st = cbw.get(key)
            if not st or not st.get('weeks'):
                print(f'빠짐: {name} (차트북에 주간 값 없음)')
                continue
            if st['date'] != fri.isoformat():
                print(f"주의: 차트북 {key} 기준일 {st['date']} ≠ {fri}")
            ch = pd.Series({pd.Timestamp(a): b for a, b in st['weeks']})
            last_obs[name] = pd.Timestamp(st['date'])
        else:
            x = sn['series'].get(key)
            if not x:
                print(f'빠짐: {name} (_snap/series.json 에 없음)')
                continue
            ch, last_obs[name] = weekly_from_series(x['d'], x['v'], unit, fri.isoformat())
        rows.append((grp, name, unit, ch))
    return rows, last_obs


def fmt(x, unit):
    if pd.isna(x):
        return '–'
    dec = 0 if unit in ('개', 'bp') else (2 if unit == '' else 1)
    return f'{x:+.{dec}f}'


def build(d, n):
    fri = friday_of(d)
    rows, last_obs = load(fri)
    weeks = [pd.Timestamp(fri - timedelta(weeks=k)) for k in range(n)][::-1]
    tab = []
    for grp, name, unit, ch in rows:
        v = ch.reindex(weeks)
        sd = ch.iloc[-52:].std()
        cum = ((1 + v.dropna() / 100).prod() - 1) * 100 if unit == '%' else v.dropna().sum()
        tab.append(dict(grp=grp, name=name, unit=unit, vals=v.values, z=(v / sd).clip(-3, 3).values if sd else np.zeros(n),
                        cum=cum, cum_z=float(np.clip(cum / (sd * np.sqrt(v.notna().sum())), -3, 3)) if sd and v.notna().any() else 0,
                        stale=last_obs[name] < pd.Timestamp(fri) - pd.Timedelta(days=1), last=last_obs[name]))
    return fri, weeks, tab


def font():
    for f in Path.home().joinpath('Library/Fonts').glob('Pretendard-*.otf'):
        font_manager.fontManager.addfont(str(f))
    plt.rcParams.update({'font.family': 'Pretendard', 'axes.unicode_minus': False})


def draw(fri, weeks, tab, path):
    font()
    n = len(weeks)
    R = len(tab)
    H = 0.31 * R + 1.5
    fig = plt.figure(figsize=(4.4 + 0.78 * (n + 1), H), dpi=140)
    ax = fig.add_axes([0.0, 0.6 / H, 1.0, 1 - 1.25 / H])
    ax.set_xlim(-5.4, n + 0.75)
    ax.set_ylim(R - 0.5, -0.5)
    ax.axis('off')
    cmap = plt.get_cmap('RdBu_r')
    norm = TwoSlopeNorm(vmin=-3, vcenter=0, vmax=3)
    prev = None
    for i, r in enumerate(tab):
        if r['grp'] != prev:
            if prev is not None:
                ax.axhline(i - 0.5, color='#444', lw=0.8, xmin=0.0, xmax=1.0)
            ax.text(-5.3, i, r['grp'], fontsize=8.5, color='#777', va='center')
            prev = r['grp']
        u = f" ({r['unit']})" if r['unit'] else ''
        ax.text(-0.6, i, r['name'] + u + (' *' if r['stale'] else ''), fontsize=9.6, ha='right', va='center', color='#111')
        for j in range(n + 1):
            v, z = (r['vals'][j], r['z'][j]) if j < n else (r['cum'], r['cum_z'])
            fc = '#F2F2F2' if pd.isna(v) else cmap(norm(z))
            ax.add_patch(plt.Rectangle((j - 0.47 + (0.12 if j == n else 0), i - 0.45), 0.94, 0.9, color=fc, lw=0))
            ax.text(j + (0.12 if j == n else 0), i, fmt(v, r['unit']), ha='center', va='center', fontsize=8.6,
                    color='white' if not pd.isna(v) and abs(z) > 1.8 else '#222', fontweight='bold' if j in (n - 1, n) else None)
    for j, w in enumerate(weeks):
        ax.text(j, -0.85, f'{w.month}/{w.day}', ha='center', va='bottom', fontsize=9, color='#111', fontweight='bold' if j == n - 1 else None)
    ax.text(n + 0.12, -0.85, f'{n}주 누적', ha='center', va='bottom', fontsize=9, color='#111', fontweight='bold')
    ax.add_patch(plt.Rectangle((n - 1.5, -0.5), 1.0, R, fill=False, ec='#111', lw=1.4))
    fig.text(0.01, 1 - 0.18 / H, f'지표 주간 변화(금→금) — 이번 주 {weeks[-2].month}/{weeks[-2].day}→{fri.month}/{fri.day}', fontsize=12.5, fontweight='bold', va='top')
    fig.text(0.99, 0.12 / H, '색 = 그 지표의 최근 52주 주간 변화 표준편차 대비(빨강 오름 · 파랑 내림, ±3에서 멈춤) · (%) = 변화율, 나머지 = 차이 · '
             '* = 금요일 전 마지막 값 · 자료: Yahoo Finance, Beom\'s Macro', ha='right', fontsize=7.8, color='#777')
    fig.savefig(path, facecolor='white', metadata={'Software': None})
    plt.close(fig)
    im = Image.open(path)
    im.load()
    im.save(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('date', help='기준일(보통 금요일) YYYY-MM-DD')
    ap.add_argument('--weeks', type=int, default=8)
    a = ap.parse_args()
    fri, weeks, tab = build(a.date, a.weeks)
    OUT.mkdir(parents=True, exist_ok=True)
    tag = fri.isoformat()[2:].replace('-', '')
    png = OUT / f'wchg_{tag}.png'
    draw(fri, weeks, tab, png)
    rnd = lambda x: None if pd.isna(x) else round(float(x), 3)
    out = {'fri': fri.isoformat(), 'weeks': [w.strftime('%Y-%m-%d') for w in weeks],
           'rows': [{'grp': r['grp'], 'name': r['name'], 'unit': r['unit'], 'vals': [rnd(x) for x in r['vals']], 'z': [rnd(x) for x in r['z']],
                     'cum': rnd(r['cum']), 'last_obs': r['last'].strftime('%Y-%m-%d')} for r in tab]}
    (OUT / f'wchg_{tag}.json').write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(png)
    for r in tab:
        print(f"{r['name']:24s} 이번 주 {fmt(r['vals'][-1], r['unit']):>7s}{r['unit']:3s} z {r['z'][-1]:+.1f} | 지난주 {fmt(r['vals'][-2], r['unit'])} | {len(weeks)}주 {fmt(r['cum'], r['unit'])}")


if __name__ == '__main__':
    main()
