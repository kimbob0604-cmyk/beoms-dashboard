"""내 수익률 (이 맥 전용, 2026-12-09) — 키움 잔고 × 장중 1분 시세

공개하지 않는다: 결과는 .private/pnl/ 에만 쓰고, 화면(pnl.html)은 serve.py 의 /api/pnl 로만 값을 받는다.
pnl.html·js/pnl.js·css/pnl.css 는 publish_hold.txt 로 배포에서 빠진다(탭 링크도 지워짐).

- 보유·평단·전일종가·계좌 합계: 키움 kt00018, 예수금 kt00001 (kiwoom.py) → .private/pnl/snap.json
- 지금 값: 보유 수량 × quotes.json(장중 1분, live.py) 가격. 시세가 오늘 것이 아니면 키움이 준 현재가
- 계좌 자산 = 주식 평가(지금 값) + (키움 추정예탁자산 − 키움 주식 평가) ← 현금·기타는 조회한 때 값 그대로
  키움 추정예탁자산 = 주식 평가 + D+2 예수금 − 신용 대출 (2026-12-09 실제 계좌로 대조, 0.1% 안) → 대출을 뺀 순자산
- 오늘 손익 = Σ 수량 × (지금 가격 − 전일종가). 오늘 사고판 수량도 전일종가 기준이라 그 몫은 근사
- 오늘 수익률 = 오늘 손익 ÷ (지금 자산 − 오늘 손익) — 입출금이 섞이지 않는다
- 누적(기록 시작 뒤) = 날마다 오늘 수익률을 이어 곱함 (시간가중). 날마다 한 줄 .private/pnl/history.json
  — 평일 9시 뒤 화면을 볼 때마다 오늘 줄을 덮어쓴다(그날 마지막으로 본 값). 장 마감 뒤 `pnl.py record` 를 예약하면 빠짐없이 쌓인다
- 내 타점(12-09): 매매 내역 = 키움 위탁종합거래내역 kt00015(1년씩 끊어, 결제된 것) + 그 뒤 며칠은 당일매매일지 ka10170
  → .private/pnl/trades.json. 종목별 일봉은 키움 ka10081(수정주가) → .private/pnl/chart/코드.json (하루 한 번)
  화면: 보유 종목마다 일봉 위에 매수 ▲ · 매도 ▼(그날 평균 체결가) · 평단 점선, 정리한 종목도 골라 볼 수 있음
- 평가 손익 = 평가 − 매입 − 수수료·세금(키움 sum_cmsn + tax) = 키움 평가손익과 같음. 평단 대비 −10% 이하면 '틀린 매매' 표시(회사 메모 규율)

  python3 pnl.py record    # 잔고를 새로 읽고 오늘 줄을 기록 (열쇠 없으면 건너뜀)
  python3 pnl.py show      # 지금 값 요약 (금액 대신 수익률만)
"""
import json
import sys
import threading
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent
DIR = ROOT / '.private' / 'pnl'
SNAP = DIR / 'snap.json'
TRADES = DIR / 'trades.json'
CHARTS = DIR / 'chart'
TRADE_YEARS = 3            # 처음 한 번 거슬러 받는 햇수 (그 뒤로는 최근 2주만 다시 받는다)
FRESH_TRADES = 600         # 초
HIST = DIR / 'history.json'
QUOTES = ROOT / 'public' / 'data' / 'quotes.json'
HOME = ROOT / 'public' / 'data' / 'home.json'
WRONG = -10.0              # 평단 대비 % — 이하면 '틀린 매매'
FRESH_OPEN = 300           # 초 — 장중에는 잔고를 5분마다 새로 읽는다(사고팔았으면 반영)
FRESH_CLOSED = 6 * 3600
LOCK = threading.Lock()


def _read(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def _write(p: Path, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf-8')
    tmp.replace(p)


def market_open(now: datetime) -> bool:
    return now.weekday() < 5 and (8, 30) <= (now.hour, now.minute) <= (18, 0)


def snapshot() -> dict:
    """키움에서 잔고·예수금을 새로 읽어 snap.json 에 쓴다"""
    import kiwoom
    h = kiwoom.holdings()
    c = kiwoom.cash()
    snap = {'at': datetime.now().isoformat(timespec='seconds'), **h, 'cash': c}
    _write(SNAP, snap)
    return snap


def _workdays(a: str, b: str) -> list:
    """a 다음 날부터 b 까지 평일 (YYYYMMDD)"""
    from datetime import timedelta
    d, end, out = datetime.strptime(a, '%Y%m%d') + timedelta(days=1), datetime.strptime(b, '%Y%m%d'), []
    while d <= end:
        if d.weekday() < 5:
            out.append(d.strftime('%Y%m%d'))
        d += timedelta(days=1)
    return out


def ledger(refresh: bool = False) -> dict:
    """내 매매 내역. 결제된 것은 kt00015 로 쌓고, 그 뒤 며칠(미결제)은 당일매매일지로 메운다"""
    import kiwoom
    from datetime import timedelta
    now = datetime.now()
    today = now.strftime('%Y%m%d')
    led = _read(TRADES) or {}
    if led.get('at') and not refresh and (now - datetime.fromisoformat(led['at'])).total_seconds() < FRESH_TRADES:
        return led
    rows = {r['no']: r for r in led.get('rows') or [] if not str(r['no']).startswith('diary-')}
    if rows:
        since = (now - timedelta(days=14)).strftime('%Y%m%d')
        new = kiwoom.trades_all(since=since)
    else:
        new = kiwoom.trades_all(years=TRADE_YEARS)
    for r in new:
        rows[r['no']] = r
    last = max((r['d'] for r in rows.values()), default=(now - timedelta(days=7)).strftime('%Y%m%d'))
    for d in _workdays(last, today)[-10:]:
        for r in kiwoom.diary(d):
            rows[r['no']] = r
    led = {'at': now.isoformat(timespec='seconds'), 'rows': sorted(rows.values(), key=lambda r: (r['d'], str(r['no'])))}
    _write(TRADES, led)
    return led


def candles(code: str) -> list:
    """일봉 600일(키움, 수정주가). 오늘 받은 적 있으면 파일 그대로"""
    import kiwoom
    p = CHARTS / f'{code}.json'
    c = _read(p) or {}
    now = datetime.now()
    stale = c.get('d') != now.strftime('%Y%m%d') or (c.get('t', '') < '1540' and now.strftime('%H%M') >= '1540')
    if stale or not c.get('rows'):
        c = {'d': now.strftime('%Y%m%d'), 't': now.strftime('%H%M'), 'rows': kiwoom.daily(code, now.strftime('%Y%m%d'))}
        _write(p, c)
    return c['rows']


def marks(rows: list, code: str) -> list:
    """그날·같은 방향 체결을 하나로: [{d, side, q, px(가중평균)}]"""
    agg = {}
    for r in rows:
        if r['c'] != code:
            continue
        k = (r['d'], r['side'])
        a = agg.setdefault(k, {'d': r['d'], 'side': r['side'], 'q': 0.0, 'amt': 0.0})
        a['q'] += r['q']
        a['amt'] += r['q'] * r['px']
    return [{'d': a['d'], 'side': a['side'], 'q': a['q'], 'px': a['amt'] / a['q'] if a['q'] else None}
            for a in sorted(agg.values(), key=lambda a: (a['d'], a['side']))]


def chart_view(code: str) -> dict:
    """/api/pnl_chart?c= — 일봉 + 내 타점 + 평단(보유 중이면). 오늘 봉은 장중 1분 시세로 고친다"""
    with LOCK:
        led = ledger()
        rows = candles(code)
    mk = marks(led.get('rows') or [], code)
    snap = _read(SNAP) or {}
    held = next((r for r in snap.get('rows') or [] if r['c'] == code), None)
    q = _read(QUOTES, {}) or {}
    today = datetime.now().strftime('%Y%m%d')
    if q.get('_d') == datetime.now().strftime('%Y-%m-%d') and isinstance(q.get(code), list) and rows and rows[-1][0] == today:
        d, o, h, l, _c = rows[-1]
        px = float(q[code][0])
        rows[-1] = (d, o, max(h, px), min(l, px), px)
    first = mk[0]['d'] if mk else today
    i0 = next((i for i, r in enumerate(rows) if r[0] >= first), len(rows))
    start = max(0, min(i0 - 40, len(rows) - 120))          # 첫 매매 40일 전부터, 적어도 120일
    name = (held or {}).get('n') or next((r['n'] for r in reversed(led.get('rows') or []) if r['c'] == code), code)
    return {'ok': True, 'c': code, 'n': name, 'avg': (held or {}).get('avg'), 'q': (held or {}).get('q'),
            'candles': rows[start:], 'marks': [m for m in mk if m['d'] >= (rows[start][0] if rows else '')]}


def traded_codes(led: dict, held: set) -> list:
    """정리한 종목: 매매 내역에 있고 지금 안 들고 있는 것, 마지막 매매일 최근 순"""
    last = {}
    for r in led.get('rows') or []:
        if r['c'] not in held:
            last[r['c']] = (r['d'], r['n'])
    return [{'c': c, 'n': n, 'd': d} for c, (d, n) in sorted(last.items(), key=lambda x: x[1][0], reverse=True)]


def compute(snap: dict, quotes: dict, idx: list, today: str) -> dict:
    """잔고 스냅샷 + 시세 → 화면 값 (순수 함수, 파일·네트워크 없음)"""
    live_q = (quotes or {}).get('_d') == today
    rows, stock, stock_prev, day = [], 0.0, 0.0, 0.0
    for r in snap.get('rows') or []:
        q = (quotes or {}).get(r['c']) if live_q else None
        px = float(q[0]) if isinstance(q, list) and q and q[0] else r['cur']
        ev = r['q'] * px
        prev = r['prev'] or px
        dp = r['q'] * (px - prev)
        stock += ev
        stock_prev += r['q'] * prev
        day += dp
        rows.append({'c': r['c'], 'n': r['n'], 'q': r['q'], 'avg': r['avg'], 'px': px,
                     'src': 'quote' if isinstance(q, list) else 'kiwoom',
                     'ch': (px / prev - 1) * 100 if prev else None,
                     'eval': ev, 'buy': r['buy'], 'pl': ev - r['buy'] - r.get('fee', 0),
                     'plr': (ev - r['buy'] - r.get('fee', 0)) / r['buy'] * 100 if r['buy'] else None,
                     'avgr': (px / r['avg'] - 1) * 100 if r['avg'] else None,
                     'day': dp, 'crd': r.get('crd', '00'),
                     'traded': bool(r.get('tdy_b') or r.get('tdy_s'))})
    other = snap.get('asset', 0) - snap.get('eval', 0)      # 현금·기타 (조회한 때 값)
    asset = stock + other
    base = asset - day
    for x in rows:
        x['w'] = x['eval'] / asset * 100 if asset else None
        x['contrib'] = x['day'] / base * 100 if base else None     # 계좌 수익률 기여 %p
        x['wrong'] = x['avgr'] is not None and x['avgr'] <= WRONG
    rows.sort(key=lambda x: -x['eval'])
    buy = sum(x['buy'] for x in rows)
    pl = sum(x['pl'] for x in rows)
    ix = {i.get('c'): i.get('ch') for i in (idx or []) if isinstance(i, dict)}
    ret = day / base * 100 if base else None
    return {'today': today, 'snap_at': snap.get('at'), 'quote_at': (quotes or {}).get('_t') if live_q else None,
            'asset': asset, 'stock': stock, 'cash': other, 'loan': snap.get('loan', 0),
            'day': day, 'day_ret': ret, 'stock_ret': (stock / stock_prev - 1) * 100 if stock_prev else None,
            'buy': buy, 'pl': pl, 'plr': pl / buy * 100 if buy else None,
            'kospi': ix.get('KOSPI'), 'kosdaq': ix.get('KOSDAQ'),
            'ex_kospi': ret - ix['KOSPI'] if ret is not None and ix.get('KOSPI') is not None else None,
            'n': len(rows), 'wrong_n': sum(x['wrong'] for x in rows), 'rows': rows}


def history_view(hist: dict, today_row: dict = None) -> list:
    """날짜순 줄 + 누적(시간가중) — 오늘 줄은 지금 값으로 덮어 보여 준다(저장은 record 가)"""
    h = dict(hist or {})
    if today_row:
        h[today_row['d']] = today_row
    out, acc, ak, aq = [], 1.0, 1.0, 1.0
    for d in sorted(h):
        r = h[d]
        if r.get('day_ret') is not None:
            acc *= 1 + r['day_ret'] / 100
        if r.get('kospi') is not None:
            ak *= 1 + r['kospi'] / 100
        if r.get('kosdaq') is not None:
            aq *= 1 + r['kosdaq'] / 100
        out.append({**r, 'd': d, 'cum': (acc - 1) * 100, 'cum_kospi': (ak - 1) * 100, 'cum_kosdaq': (aq - 1) * 100})
    return out


def day_row(v: dict) -> dict:
    return {'d': v['today'], 'asset': v['asset'], 'day': v['day'], 'day_ret': v['day_ret'],
            'kospi': v['kospi'], 'kosdaq': v['kosdaq'], 'n': v['n']}


def view(refresh: bool = False) -> dict:
    """serve.py /api/pnl 이 부른다. 잔고가 오래됐으면(또는 refresh) 키움에서 다시 읽는다"""
    now = datetime.now()
    today = now.strftime('%Y-%m-%d')
    err = None
    with LOCK:
        snap = _read(SNAP)
        age = (now - datetime.fromisoformat(snap['at'])).total_seconds() if snap and snap.get('at') else None
        limit = 30 if refresh else (FRESH_OPEN if market_open(now) else FRESH_CLOSED)
        if age is None or age > limit:
            try:
                snap = snapshot()
            except Exception as e:          # 열쇠 없음·IP 미등록·접속 실패 — 마지막 스냅샷으로 보여 주고 이유를 적는다
                err = str(e)
    if not snap:
        return {'ok': False, 'err': err or '아직 잔고를 읽지 못했습니다'}
    quotes = _read(QUOTES, {})
    idx = (_read(HOME, {}) or {}).get('idx') or []
    v = compute(snap, quotes, idx, today)
    hist = _read(HIST, {}) or {}
    if now.weekday() < 5 and now.hour >= 9 and str(snap.get('at', ''))[:10] == today:
        r = day_row(v)                      # 오늘 줄: 화면을 볼 때마다 덮어쓴다 → 그날 마지막으로 본 값이 기록
        with LOCK:
            hist[r.pop('d')] = r
            _write(HIST, hist)
    v['hist'] = history_view(hist)
    try:
        with LOCK:
            led = ledger()
        v['closed'] = traded_codes(led, {r['c'] for r in v['rows']})[:40]
        v['trades_at'] = led.get('at')
    except Exception as e:
        v['closed'], v['trades_err'] = [], str(e)
    v['ok'] = True
    v['err'] = err
    return v


def record() -> int:
    try:
        snap = snapshot()
    except Exception as e:
        print('내 수익률: 건너뜀 —', e)
        return 0
    today = datetime.now().strftime('%Y-%m-%d')
    v = compute(snap, _read(QUOTES, {}), (_read(HOME, {}) or {}).get('idx') or [], today)
    hist = _read(HIST, {}) or {}
    if datetime.now().weekday() < 5:
        r = day_row(v)
        hist[r.pop('d')] = r
        _write(HIST, hist)
    print(f'내 수익률 {today}: 보유 {v["n"]}종목 · 오늘 {v["day_ret"] or 0:+.2f}% · 기록 {len(hist)}일')
    return 0


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'record':
        return record()
    if cmd == 'show':
        v = view()
        if not v.get('ok'):
            print('실패:', v.get('err'))
            return 1
        f = lambda x: '—' if x is None else f'{x:+.2f}%'
        print(f'보유 {v["n"]}종목 · 오늘 {f(v["day_ret"])} (코스피 {f(v["kospi"])}) · 평가 손익 {f(v["plr"])}'
              + (f' · 경고: {v["err"]}' if v.get('err') else ''))
        return 0
    print(__doc__)
    return 0


if __name__ == '__main__':
    sys.exit(main())
