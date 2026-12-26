"""위클리 페어(롱숏) 차트: 트레이딩뷰 최근 2년 + 추세선 + 8주 흐름표를 한 번에 만듦.

  python3.14 weekly_pairs.py 2026-12-24                  # 그 날이 속한 주 → logs/weekly/pairs_261224/
  python3.14 weekly_pairs.py 2026-12-24 --only sw_hw     # 페어 하나만 다시
  python3.14 weekly_pairs.py 2026-12-24 --no-capture     # 숫자와 흐름표만(차트는 있던 원본에 선만 다시)
  python3.14 weekly_pairs.py 2026-12-24 --suggest kq_kp  # 추세선 후보 보기(마음에 드는 두 날을 weekly_pairs.json 에)

나오는 것: tv_<키>.png(차트 + 추세선), flow8w.png(페어와 업종 8주 흐름), pairs.md(본문에 붙일 표), pairs.json(숫자).
페어를 바꾸는 곳은 weekly_pairs.json. 이번 주 리포트에서 갈리는 주장이 나오면 long, short 를 적고 lines 는 비워 두면 자동으로 고름.
추세선: 종가의 고점(R)이나 저점(B) 두 날을 로그 축에서 이은 직선. 하루 평소 변동폭보다 크게 이틀 연속 종가로 넘으면 돌파(R) 또는 이탈(B).
돌파 전에 잠깐 넘었다가 밀린 때(가짜 돌파)는 따로 '확인' 줄로 알려 줌. 본문에 실패 사례를 쓸 때는 그 날짜를 쓸 것.
트레이딩뷰 그리기 도구는 로그인이 필요해, 로그인 없이 캡처한 차트에 차트의 시간, 가격 좌표를 읽어 선을 얹음(사용자 레이아웃은 안 건드림).
차트는 늘 오늘까지 그려지므로 그 주 주말에 돌릴 것. 데이터: 야후(미국), history.db(국내 종목), 네이버(지수), dashboard.db(업종).
"""
import argparse
import asyncio
import json
import re
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
CONF = ROOT / 'weekly_pairs.json'
OUT = ROOT / 'logs' / 'weekly'
FONTS = [Path.home() / 'Library' / 'Fonts', Path('/Library/Fonts')]
RED, BLUE, GREEN = (198, 40, 40), (21, 101, 192), (46, 125, 50)
SCALE = 1.5            # 캡처 배율
WEEKS = 8
INDEX = ('KOSPI', 'KOSDAQ')


# ---------- 데이터 ----------
def ro(name):
    return sqlite3.connect(f'file:{ROOT / "db" / name}?mode=ro', uri=True)


def load_us(tickers, start, end):
    import yfinance as yf
    df = yf.download(tickers, start=start, end=(date.fromisoformat(end) + timedelta(days=1)).isoformat(),
                     auto_adjust=False, progress=False)['Close']
    df.index = [str(x)[:10] for x in df.index]
    miss = [t for t in tickers if t not in df or df[t].dropna().empty]
    if miss:
        sys.exit(f'야후에서 못 받은 종목: {miss}')
    return df


def load_index(start, end):
    import requests
    out = {}
    for s in INDEX:
        t = requests.get('https://fchart.stock.naver.com/siseJson.nhn', timeout=20, headers={'User-Agent': 'Mozilla/5.0'},
                         params=dict(symbol=s, requestType=1, startTime=start.replace('-', ''), endTime=end.replace('-', ''), timeframe='day')).text
        out[s] = {f'{a[:4]}-{a[4:6]}-{a[6:]}': float(b) for a, b in re.findall(r'\["(\d{8})",\s*[\d.]+,\s*[\d.]+,\s*[\d.]+,\s*([\d.]+)', t)}
    df = pd.DataFrame(out).sort_index()
    if df.empty:
        sys.exit('네이버에서 지수를 못 받음')
    return df


def load_kr(codes, start, end):
    """등락률을 이어 붙여 분할, 권리락을 보정한 종가(마지막 날 = 실제 종가)"""
    with ro('history.db') as h:
        p = pd.read_sql_query(f"select date, code, close, chg from hp where date between ? and ? and code in ({','.join('?' * len(codes))})",
                              h, params=(start, end, *codes))
    raw = p.pivot(index='date', columns='code', values='close')
    miss = [c for c in codes if c not in raw]
    if miss:
        sys.exit(f'history.db 에 없는 종목: {miss}')
    k = (1 + p.pivot(index='date', columns='code', values='chg') / 100).fillna(1).cumprod()
    return (k / k.iloc[-1] * raw.ffill().iloc[-1]).where(raw.notna())


def gmean(df, cols):
    return np.exp(np.log(df[cols]).mean(axis=1, skipna=False))


def symbol(pair):
    """트레이딩뷰 수식. 국내 페어는 값이 작아 1000배"""
    f = lambda c: c[0] if len(c) == 1 else f"({'*'.join(c)})^(1/{len(c)})"
    return ('1000*' if is_kr(pair) else '') + f"{f(pair['long'])}/{f(pair['short'])}"


def is_kr(pair):
    return pair['long'][0].startswith('KRX:')


def load_pairs(pairs, start, end):
    legs = {x for p in pairs for x in p['long'] + p['short']}
    us = sorted(x.split(':')[1] for x in legs if not x.startswith('KRX:'))
    kr = sorted(x[4:] for x in legs if x.startswith('KRX:') and x[4:] not in INDEX)
    ix = load_index(start, end)
    frames = {'us': load_us(us, start, end) if us else None, 'kr': load_kr(kr, start, end) if kr else None, 'ix': ix}
    if kr and frames['kr'].index[-1] < ix.index[-1]:
        sys.exit(f"history.db 일봉이 {frames['kr'].index[-1]} 까지뿐(지수는 {ix.index[-1]}). 다음 daily 뒤에 다시 돌릴 것")
    out = {}
    for p in pairs:
        a, b = ([x.split(':')[1] for x in p[k]] for k in ('long', 'short'))
        df = frames['ix' if a[0] in INDEX else 'kr' if is_kr(p) else 'us']
        out[p['key']] = (gmean(df, a) / gmean(df, b)).dropna()
    return out, ix


# ---------- 추세선 ----------
def find_lines(s, kind, minspan, after=0):
    """kind 'high' = 고점끼리, 'low' = 저점끼리 이은 선 후보. 두 점 사이에서 종가가 선을 거의 안 넘는 것만, 닿은 횟수 × √기간 순"""
    y = np.log(s.values)
    n, sg, w = len(y), (1 if kind == 'low' else -1), 8
    z = sg * y
    piv = [i for i in range(3, n) if z[i] == z[max(0, i - w):min(n, i + w + 1)].min() and n - 1 - i >= 3]
    tol = np.diff(y).std()
    out = []
    for a, i in enumerate(piv):
        if i < after:
            continue
        for j in piv[a + 1:]:
            if j - i >= minspan and line_viol(z, i, j, tol) <= 0.02 * (j - i):
                out.append(line_info(s, 'B' if kind == 'low' else 'R', s.index[i], s.index[j]))
    return sorted(out, key=lambda o: -o['touch'] * np.sqrt(o['span']))


def line_viol(z, i, j, tol):
    m = (z[j] - z[i]) / (j - i)
    return int(((z[i:j + 1] - z[i] - m * np.arange(j - i + 1)) < -tol).sum())


def line_info(s, k, d0, d1):
    """선 하나의 기울기, 닿은 횟수, 돌파(이탈)일, 지금 거리"""
    y = np.log(s.values)
    ld = list(s.index)
    i, j = ld.index(d0), ld.index(d1)
    sg = 1 if k == 'B' else -1
    z, w, n = sg * y, 8, len(y)
    m = (z[j] - z[i]) / (j - i)
    g = z[i:] - z[i] - m * np.arange(n - i)
    tol = np.diff(y).std()
    piv = [q for q in range(max(3, i), n) if z[q] == z[max(0, q - w):q + w + 1].min() and n - 1 - q >= 3]
    brk = next((q for q in range(j - i + 1, len(g) - 1) if g[q] < -tol and g[q + 1] < -tol), None)
    return dict(k=k, d0=d0, d1=d1, i=i, j=j, span=j - i, m=float(sg * m), touch=int(sum(abs(g[q - i]) <= 1.5 * tol for q in piv)),
                brk=ld[i + brk] if brk is not None else None, gap=float(np.exp(sg * g[-1]) - 1) * 100, mon=float(np.exp(sg * m * 21) - 1) * 100)


def line_at(s, o, q):
    """선의 값. q = 거래일 번호(마지막 날보다 뒤도 됨)"""
    return float(np.exp(np.log(s.iloc[o['i']]) + o['m'] * (q - o['i'])))


def false_breaks(s, o):
    """하락 추세선을 1% 넘게, 사흘 이상 넘었다가 다시 밀린 때. [(첫날, 마지막 날, 가장 멀리 간 %)]"""
    end = list(s.index).index(o['brk']) if o['brk'] else len(s)
    out, run = [], []
    for q in range(o['i'], end + 1):
        g = (float(s.iloc[q]) / line_at(s, o, q) - 1) * 100 if q < end else -1
        if g > 1:
            run.append((s.index[q], g))
        elif g < 0 and run:
            if len(run) >= 3:
                out.append((run[0][0], run[-1][0], max(x for _, x in run)))
            run = []
    return out


def pick_lines(s, spec):
    """설정에 적힌 두 날을 쓰고, 비었거나 2년 밖으로 밀려났으면 자동으로 고름"""
    out = []
    low = int(np.argmin(s.values[-150:])) + max(0, len(s) - 150)
    for k in 'RB':
        d = next(((a, b) for kk, a, b in spec if kk == k), None)
        if d and all(x in s.index for x in d):
            out.append(line_info(s, k, *d) | {'auto': False})
            continue
        c = find_lines(s, 'high', 120) if k == 'R' else find_lines(s, 'low', 25, low)
        if c:
            out.append(c[0] | {'auto': True})
    return out


# ---------- 트레이딩뷰 캡처 ----------
CSS = ('[data-name="buy-order-button"],[data-name="sell-order-button"],[class*="buttonsWrapper"],[class*="toast"]{display:none!important}')
JS = '''async([from, to, slack])=>{const c=window.TradingViewApi.activeChart(), w=ms=>new Promise(r=>setTimeout(r,ms));
 c.removeAllStudies(); c.setChartType(2); c.getPanes()[0].getMainSourcePriceScale().setMode(1);
 try{c.applyOverrides({"mainSeriesProperties.lineStyle.colorType":"solid","mainSeriesProperties.lineStyle.color":"#37474F","mainSeriesProperties.lineStyle.linewidth":2})}catch(e){}
 const fr=()=>c.setTimeFrame({val:{type:'time-range',from,to},res:'1D'}); fr(); const ts=c.getTimeScale(); let ok=false;
 for(let i=0;i<30;i++){await w(400); const q=ts.coordinateToTime(2); if(q&&q<from+slack){ok=true;break} if(i==14)fr()} await w(700);
 const m=[], W=ts.width(); for(let x=0;x<=W;x++)m.push(ts.coordinateToTime(x));
 const pr=c.getPanes()[0].getMainSourcePriceScale().getVisiblePriceRange();
 return {ok, W, m, pr, H:document.querySelector('.chart-container .chart-gui-wrapper').getBoundingClientRect().height, title:document.title}}'''


async def shoot(browser, pair, out, span, sem):
    async with sem:
        ctx = await browser.new_context(viewport={'width': 1660, 'height': 800}, device_scale_factor=SCALE, locale='en-US', timezone_id='Asia/Seoul')
        try:
            pg = await ctx.new_page()
            await pg.goto(f"https://www.tradingview.com/chart/?symbol={quote(symbol(pair), safe='')}&interval=D", wait_until='domcontentloaded', timeout=45000)
            await pg.wait_for_function('()=>window.TradingViewApi&&window.TradingViewApi.activeChart', timeout=30000)
            await asyncio.sleep(4)
            await pg.add_style_tag(content=CSS)
            r = await pg.evaluate(JS, span)
            if not r['ok']:
                raise RuntimeError('요청한 구간이 안 펼쳐짐')
            await pg.mouse.move(3, 3)
            await asyncio.sleep(0.6)
            await pg.locator('.chart-container').first.screenshot(path=out / f"raw_{pair['key']}.png")
            (out / f"raw_{pair['key']}.json").write_text(json.dumps(r))
        finally:
            await ctx.close()


async def capture(pairs, out, start, end):
    """실패한 것만 한 번 더. 끝내 안 된 키를 돌려줌"""
    from playwright.async_api import async_playwright
    ep = lambda d: int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp())
    span = lambda x: [ep(max(start, x.get('start', start))), ep(end) + 33 * 86400, 17 * 86400]
    async with async_playwright() as p:
        b = await p.chromium.launch(channel='chrome', headless=True)
        todo = pairs
        for _ in range(2):
            sem = asyncio.Semaphore(5)
            res = await asyncio.gather(*[shoot(b, x, out, span(x), sem) for x in todo], return_exceptions=True)
            for x, r in zip(todo, res):
                if r:
                    print('캡처 실패', x['key'], str(r).split('\n')[0][:160])
            todo = [x for x, r in zip(todo, res) if r]
            if not todo:
                break
        await b.close()
    return [x['key'] for x in todo]


# ---------- 추세선 얹기 ----------
def font_file(*names):
    return next((f for n in names for d in FONTS if d.exists() for f in sorted(d.iterdir()) if n in f.name), Path('/System/Library/Fonts/AppleSDGothicNeo.ttc'))


def tv_close(title):
    m = re.search(r'\s([\d,]+\.?\d*)\s*[▲▼]', title)
    return float(m.group(1).replace(',', '')) if m else None


def annotate(pair, s, ls, out):
    from PIL import Image, ImageDraw, ImageFont
    key, mul = pair['key'], 1000 if is_kr(pair) else 1
    r = json.loads((out / f'raw_{key}.json').read_text())
    im = Image.open(out / f'raw_{key}.png').convert('RGB')
    d = ImageDraw.Draw(im, 'RGBA')
    ff = font_file('Pretendard-SemiBold')
    f, small = ImageFont.truetype(str(ff), 25), ImageFont.truetype(str(ff), 19)
    xs = {}
    for x, t in enumerate(r['m']):
        if t:
            xs.setdefault(datetime.fromtimestamp(t, timezone.utc).date().toordinal(), []).append(x)
    days = sorted(xs)
    X = lambda day: float(np.interp(date.fromisoformat(day).toordinal(), days, [np.mean(xs[k]) for k in days])) * SCALE
    a, b = np.log(r['pr']['from']), np.log(r['pr']['to'])
    W, H = r['W'] * SCALE, r['H'] * SCALE
    Y = lambda p: H * (1 - (np.log(p * mul) - a) / (b - a))
    ld, last = list(s.index), len(s) - 1

    def tag(x, y, t, col, anchor='c'):
        bb = d.textbbox((0, 0), t, font=f)
        w, h = bb[2] + 16, bb[3] + 12
        x = min(max(6, x - (w if anchor == 'r' else w / 2)), W - w - 6)
        y = min(max(48, y), H - h - 70)
        d.rounded_rectangle([x, y, x + w, y + h], 6, fill=(255, 255, 255, 235), outline=col + (255,), width=2)
        d.text((x + 8, y + 5), t, font=f, fill=col + (255,))

    for o in ls:
        i, j, col = o['i'], o['j'], RED if o['k'] == 'R' else BLUE
        x0, y0, x1, y1 = X(o['d0']), Y(line_at(s, o, i)), X(o['d1']), Y(line_at(s, o, j))
        d.line([(x0, y0), (x1, y1)], fill=col + (255,), width=5)
        xe = min(W - 4, X(ld[-1]) + (X(ld[-1]) - X(ld[-21])) * 0.8)       # 연장은 점선, 마지막 날에서 16거래일쯤 뒤까지
        ye = y1 + (Y(line_at(s, o, last)) - y1) / (X(ld[-1]) - x1) * (xe - x1) if last > j else y1
        n = max(1, int((xe - x1) / 16))
        for t in range(n):
            p = lambda q: (x1 + (xe - x1) * q / n, y1 + (ye - y1) * q / n)
            d.line([p(t), p(t + 0.55)], fill=col + (255,), width=4)
        if o['k'] == 'R':
            q = (i + j) // 2 if j - i > 150 else i + (j - i) // 3
            top = max(line_at(s, o, q), float(s.iloc[max(0, q - 45):q + 75].max()))
            tag(X(ld[q]), Y(top) - 62, f"하락 추세선 ({o['touch']}번 닿음, 월 {o['mon']:.1f}%)", col)
        else:
            q = i + (j - i) * 2 // 3
            tag(X(ld[q]), Y(line_at(s, o, q)) + 44, f"상승 추세선 ({o['touch']}번 닿음)" if o['touch'] > 2 else '상승 추세선 (저점 2개 연결)', col)
        if o['brk']:
            c2 = GREEN if o['k'] == 'R' else RED
            bx, by = X(o['brk']), Y(s[o['brk']])
            d.ellipse([bx - 13, by - 13, bx + 13, by + 13], outline=c2 + (255,), width=5)
            tag(bx - 24, by - 26, f"{md(o['brk'])} {'돌파' if o['k'] == 'R' else '이탈'}", c2, 'r')
    d.text((W - 10, H - 66), '추세선은 종가 기준으로 추가', font=small, fill=(110, 110, 110, 255), anchor='ra')
    im.save(out / f'tv_{key}.png')
    v = tv_close(r['title'])
    return v / mul if v else None


# ---------- 8주 흐름 ----------
def md(d):
    return f'{int(d[5:7])}/{int(d[8:])}'


def fridays(end, n):
    """end 가 속한 주까지 금요일 n+1개"""
    e = date.fromisoformat(end)
    f = e + timedelta(days=4 - e.weekday())
    return [(f - timedelta(weeks=k)).isoformat() for k in range(n, -1, -1)]


def weekly(s, W):
    g = [s[s.index <= x].iloc[-1] for x in W]
    return [float(b / a - 1) * 100 for a, b in zip(g, g[1:])]


def sector_flows(secs, W):
    with ro('history.db') as h, ro('dashboard.db') as d:
        p = pd.read_sql_query('select date, code, chg, mcap, tv from hp where date>? and date<=?', h, params=(W[0], W[-1]))
        nm = pd.read_sql_query('select code, name from hname', h)
        ns = pd.read_sql_query('select code, name from naver_sector', d)
    F, M, V = (p.pivot(index='date', columns='code', values=c) for c in ('chg', 'mcap', 'tv'))
    F, last = (1 + F / 100).fillna(1), M.iloc[-1]
    wk = [(F.index > a) & (F.index <= b) for a, b in zip(W, W[1:])]
    out = []
    for s in secs:
        if 'stocks' in s:
            c = [x for x in nm[nm.name.isin(s['stocks'])].code if x in F]
        else:
            c = [x for x in ns[ns.name == s['naver']].code.unique() if x in F and x.endswith('0') and last[x] >= 1000]
        if not c:
            sys.exit(f"업종 종목이 없음: {s['name']}")
        out.append(dict(name=s['name'], n=len(c), ret=[float((F.loc[w, c].prod() - 1).mean() * 100) for w in wk],
                        share=[float(V.loc[w, c].sum().sum() / V.loc[w].sum().sum() * 100) for w in wk]))
    return out


def draw_flow(rows, labels, path):
    """rows = [(묶음, 이름, 주별 변화 목록)]"""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    for n in ('Pretendard-Regular', 'Pretendard-Bold'):
        font_manager.fontManager.addfont(str(font_file(n)))
    plt.rcParams.update({'font.family': ['Pretendard', 'Apple SD Gothic Neo'], 'axes.unicode_minus': False})
    n, cm = len(labels), plt.get_cmap('RdBu_r')
    fig, ax = plt.subplots(figsize=(15, 3.1 + 0.39 * len(rows)), dpi=130)
    fig.patch.set_facecolor('white')
    prev, off = None, 0
    for i, (grp, name, v) in enumerate(rows):
        if grp != prev:
            off += 0.35 if prev else 0
            ax.text(-2.75, i + off + 0.5, grp, fontsize=13, color='#777', va='center')
            prev = grp
        y = i + off
        ax.text(-0.12, y + 0.5, name, ha='right', va='center', fontsize=14, color='#111')
        for j, x in enumerate(v + [(np.prod(1 + np.array(v) / 100) - 1) * 100]):
            lim, x0 = (22, j) if j < n else (70, n + 0.2)
            ax.add_patch(plt.Rectangle((x0 + 0.03, y + 0.05), 0.94, 0.9, color=cm(0.5 + 0.42 * max(-1, min(1, x / lim)))))
            ax.text(x0 + 0.5, y + 0.5, f'{x:+.1f}', ha='center', va='center', fontsize=13.5, fontweight='bold' if j >= n - 1 else 'normal',
                    color='white' if abs(x) / lim > 0.75 else '#111')
    end = len(rows) + off
    for j, x in enumerate(labels):
        ax.text(j + 0.5, -0.35, x, ha='center', fontsize=13, fontweight='bold' if j == n - 1 else 'normal')
    ax.text(n + 0.7, -0.35, f'{n}주 누적', ha='center', fontsize=13, fontweight='bold')
    ax.add_patch(plt.Rectangle((n - 1, 0), 1, end, fill=False, lw=2, ec='#111'))
    ax.text(-2.75, -1.15, '페어와 국내 업종의 주간 변화(%, 주 마지막 종가끼리)', fontsize=19, fontweight='bold')
    ax.text(n + 1.2, end + 0.5, '업종은 시총 1,000억 이상 종목의 단순 평균. 자료: Yahoo Finance, 네이버, KRX', ha='right', fontsize=11, color='#777')
    ax.set_xlim(-2.8, n + 1.25)
    ax.set_ylim(end + 0.65, -1.6)
    ax.axis('off')
    fig.savefig(path, bbox_inches='tight', metadata={'Software': None})
    plt.close(fig)


# ---------- 실행 ----------
def state(ls):
    """표 칸 글자: (하락 추세선, 상승 추세선)"""
    t = {'R': '없음', 'B': '없음'}
    for o in ls:
        if o['k'] == 'R':
            t['R'] = f"{md(o['brk'])} 돌파, 선보다 {o['gap']:+.1f}%" if o['brk'] else f"돌파 전, 선보다 {o['gap']:+.1f}%"
        else:
            t['B'] = (f"{md(o['brk'])} 이탈, " if o['brk'] else '') + f"선보다 {o['gap']:+.1f}%"
    return t['R'], t['B']


def main():
    ap = argparse.ArgumentParser(description='위클리 페어 차트')
    ap.add_argument('date', help='그 주 마지막 거래일(YYYY-MM-DD)')
    ap.add_argument('--only', nargs='+', help='이 키만')
    ap.add_argument('--no-capture', action='store_true', help='트레이딩뷰를 새로 안 찍음')
    ap.add_argument('--suggest', metavar='KEY', help='추세선 후보만 보여 줌')
    ap.add_argument('--ahead', type=int, default=5, help='선의 앞날 값을 볼 거래일 수(기본 5, 다음 주 거래일 수에 맞춤)')
    a = ap.parse_args()
    conf = json.loads(CONF.read_text(encoding='utf-8'))
    want = [a.suggest] if a.suggest else a.only
    pairs = [p for p in conf['pairs'] if not want or p['key'] in want]
    if want and len(pairs) != len(set(want)):
        sys.exit(f"없는 키. 있는 키: {[p['key'] for p in conf['pairs']]}")
    W = fridays(a.date, WEEKS)
    end = W[-1]
    start = (pd.Timestamp(a.date) - pd.DateOffset(years=2)).date().isoformat()
    ser, ix = load_pairs(pairs, (pd.Timestamp(start) - pd.DateOffset(days=20)).date().isoformat(), end)
    ser = {p['key']: ser[p['key']][lambda s: s.index >= max(start, p.get('start', start))] for p in pairs}

    if a.suggest:
        s = ser[a.suggest]
        for k, kind, span, after in (('R', 'high', 120, 0), ('B', 'low', 25, max(0, len(s) - 150))):
            for o in find_lines(s, kind, span, after)[:5]:
                print(f"[\"{k}\", \"{o['d0']}\", \"{o['d1']}\"]  {o['touch']}번 닿음, 월 {o['mon']:+.1f}%, {'돌파' if k == 'R' else '이탈'} {o['brk']}, 선보다 {o['gap']:+.1f}%")
        return

    out = OUT / f"pairs_{a.date[2:].replace('-', '')}"
    out.mkdir(parents=True, exist_ok=True)
    fail = [] if a.no_capture else asyncio.run(capture(pairs, out, start, end))
    res, warn = [], [f'{k}: 트레이딩뷰 캡처 실패' for k in fail]
    for p in pairs:
        s, mul = ser[p['key']], 1000 if is_kr(p) else 1
        ls = pick_lines(s, p.get('lines', []))
        chg = lambda d: float(s.iloc[-1] / s[s.index <= d].iloc[-1] - 1) * 100
        back = lambda m: (pd.Timestamp(a.date) - pd.DateOffset(months=m)).date().isoformat()
        res.append(dict(key=p['key'], name=p['name'], date=s.index[-1], value=float(s.iloc[-1]) * mul, w1=chg(W[-2]), m1=chg(back(1)), m3=chg(back(3)),
                        lines=[{k: o[k] for k in ('k', 'd0', 'd1', 'touch', 'brk', 'gap', 'mon', 'auto')} |
                               {'now': line_at(s, o, len(s) - 1) * mul, 'ahead': line_at(s, o, len(s) - 1 + a.ahead) * mul} for o in ls]))
        if p['key'] not in fail and (out / f"raw_{p['key']}.png").exists():
            v = annotate(p, s, ls, out)
            if v is None or abs(v / s.iloc[-1] - 1) > 0.005:
                warn.append(f"{p['key']}: 트레이딩뷰 값 {v} 과 계산 종가 {s.iloc[-1]:.5g} 이 다름(그 주가 지난 뒤 캡처했거나 분할 확인)")
        for o in ls:
            if o['k'] == 'R':
                warn += [f"{p['key']}: 가짜 돌파 {a0} ~ {a1}, 선보다 {g:+.1f}%까지" for a0, a1, g in false_breaks(s, o)]
            if o['auto']:
                warn.append(f"{p['key']}: {o['k']} 추세선 자동 선택 {o['d0']} ~ {o['d1']}")

    head = ['| 페어 | 값 | 1주 | 1개월 | 3개월 | 하락 추세선 | 상승 추세선 | ' + f'{a.ahead}거래일 뒤 선(하락 / 상승) |', '| ' + ' | '.join(['---'] * 8) + ' |']
    for r in res:
        av = {o['k']: f"{o['ahead']:.4g}" for o in r['lines']}
        head.append(f"| {r['name']} | {r['value']:.4g} | {r['w1']:+.1f}% | {r['m1']:+.1f}% | {r['m3']:+.1f}% | " + ' | '.join(state(r['lines']))
                    + f" | {av.get('R', '없음')} / {av.get('B', '없음')} |")
    data = {'date': a.date, 'pairs': res}
    if not a.only:
        sec = sector_flows(conf['sectors'], W)
        lab = [md(max(x for x in {*ix.index, *(d for s in ser.values() for d in s.index[-60:])} if x <= f)) for f in W[1:]]
        draw_flow([('페어', p['name'], weekly(ser[p['key']], W)) for p in pairs] + [('국내 업종', x['name'], x['ret']) for x in sec], lab, out / 'flow8w.png')
        data['sectors'] = sec
        head += ['', '| 업종 | 종목 수 | 지난주 → 이번 주 | 거래대금 비중 |', '| --- | --- | --- | --- |'] + [
            f"| {x['name']} | {x['n']} | {x['ret'][-2]:+.1f} → {x['ret'][-1]:+.1f}% | {x['share'][-2]:.1f} → {x['share'][-1]:.1f}% |" for x in sec]
        (out / 'pairs.json').write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        (out / 'pairs.md').write_text('\n'.join(head) + '\n', encoding='utf-8')
    print('\n'.join(head))
    for x in warn:
        print('확인', x)
    print(out)
    if fail:
        sys.exit(1)


if __name__ == '__main__':
    main()
