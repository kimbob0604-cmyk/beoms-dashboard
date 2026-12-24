"""해외 실적 봇 주간 정리본 (2026-12-14, 계획 docs/us-earnings-bot-plan.md '주간 정리본')

  python3 us_earn.py weekly [--date 2026-12-11] [--dry] [--force]

토 10:00 KST 두 통. 1통 = 지난주 복기(숫자로, 첫 정규장 반응과 금요일까지, 되풀이된 이야기, 한국으로 이으면, 개별 글 없던 급등락),
2통 = 다음 주 발표 일정(한국시간, 컨센, 옵션 예상 변동폭, 볼 것).
재료: db/us_earn.db 의 sent(실적 글, 컨콜 글), cal(그날 캘린더), pre(발표 전 값) + yfinance 종가 + 다음 주 실적 일정(StockAnalysis, 야후).
숫자는 코드가 계산한다. claude 는 이유, 되풀이된 이야기, 볼 것만 쓰고, 근거 글에 없는 숫자가 든 줄은 버린다.
"""
import html
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import us_earn as U

MOVER_MIN, MOVER = 2e9, 0.10          # 개별 글을 안 쓴 곳: 시총 $2B 이상이면서 첫 정규장 ±10% 이상만
NEXT_MIN, NEXT_DETAIL = 10e9, 20e9    # 다음 주: 시총 $10B 이상을 적고, $20B 이상은 컨센까지
SIDE_ALL, SIDE_CAP = 14, 6            # 다룬 곳이 14곳을 넘으면(실적 시즌) 오른 곳, 내린 곳 6곳씩만
WATCH_N, WATCH_DOC = 8, 15_000        # '볼 것'을 쓸 회사 수와 회사마다 읽힐 직전 분기 보도자료 길이
INDEXES = ('SPY', 'QQQ', 'SOXX')

FMT = """지난주 미국 실적을 복기하는 텔레그램 글의 재료를 JSON 으로 만든다. DATA.companies 는 회사별 실적 글과 컨콜 글, DATA.next 는 다음 주에 발표할 회사의 직전 분기 보도자료다.
주가 반응과 컨센 대비 숫자는 코드가 따로 적는다.

JSON 칸:
- reasons: {"티커": "이유"} companies 전부. 반응을 설명할 사실 하나만, 25자 안팎, 핵심 숫자 하나 포함.
           react_first_session 과 방향이 맞는 사실을 고른다. 맞는 사실이 없으면 가장 중요한 사실을 쓰고 '하지만' 같은 설명은 붙이지 않는다.
- themes: 두 회사 이상이 같은 주제로 되풀이한 이야기 2~3개. [{"title": "AI는 공급이 모자람", "items": [{"sym": "AVGO", "text": "웨이퍼, 메모리, 기판 부족"}]}]
          title 은 15자 안팎의 완결된 말. items 는 2~3개, text 는 25자 안팎. 서로 엇갈린 이야기(한쪽은 좋고 한쪽은 나쁨)도 주제가 된다.
- korea: 한국 상장사의 매출이나 수요로 이어질 만한 말이 글에 실제로 있을 때만 0~2개. [{"sym": "AVGO", "text": "XPU당 메모리 탑재 증가", "check": "메모리, 기판 수요"}]
         text 는 글에 있는 사실, check 는 한국에서 확인할 것(업종이나 부품 이름만). 한국 회사 이름, 매수, 추천, 목표가는 쓰지 않는다.
- watch: {"티커": "볼 것"} DATA.next 에 있는 회사만. 직전 분기에 회사가 준 가이던스나 강조한 지표 중 이번에 확인할 것 하나, 30자 안팎. 근거가 없으면 그 회사는 뺀다.
공통: 숫자는 글에 적힌 표기 그대로 옮긴다(반올림, 새 계산 금지). 가운데 점 문자는 쓰지 말고 쉼표를 쓴다. 회사 이름 대신 티커를 쓴다."""


# ───────────────────────── 날짜 ─────────────────────────

def week_monday(now_et: datetime) -> date:
    """다룰 주의 월요일(미국 날짜). 금요일 장이 끝났으면 이번 주, 아니면 지난주"""
    mon = now_et.date() - timedelta(days=now_et.weekday())
    return mon if now_et.weekday() > 4 or (now_et.weekday() == 4 and now_et.hour >= 16) else mon - timedelta(days=7)


def in_window(mon: date, now_kst: datetime) -> bool:
    """토 10:00 KST 부터 월요일 18:00 KST(평일 발표 예정 글이 나가는 때) 전까지만 보낸다"""
    if now_kst < datetime.combine(mon + timedelta(days=5), datetime.min.time().replace(hour=10), U.KST):
        return False
    return now_kst < datetime.combine(mon + timedelta(days=7), datetime.min.time().replace(hour=18), U.KST)


def keys(mon: date):
    y, w, _ = mon.isocalendar()
    return f'weekly:{y}-W{w:02d}', f'weeklynext:{y}-W{w:02d}'


# ───────────────────────── 숫자 ─────────────────────────

def plain(body: str) -> str:
    return html.unescape(re.sub(r'<[^>]+>', '', body or ''))


def verdicts(body: str) -> dict:
    """실적 글의 '컨센 대비' 칸 → {'rev': 1|0|-1, 'eps': ...} (컨센이 없던 회사는 빈 값)"""
    out = {}
    for k, rx in (('rev', r'^(✅|➖|❌) 매출 '), ('eps', r'^(✅|➖|❌) (?:GAAP|조정) EPS ')):
        m = re.search(rx, plain(body), re.M)
        if m:
            out[k] = {'✅': 1, '➖': 0, '❌': -1}[m.group(1)]
    return out


def reaction(px: dict, days: list, d: date, when: str):
    """(첫 정규장 반응, 발표 전 종가 대비 금요일까지). px = {날짜: 종가}. 장전 = 전날 → 그날, 장후 = 그날 → 다음 날.
    금요일 장후처럼 첫 정규장이 아직 없으면 None"""
    if d not in days or when not in ('pre', 'post'):
        return None
    i = days.index(d)
    a, b = (i - 1, i) if when == 'pre' else (i, i + 1)
    if a < 0 or b >= len(days) or not px.get(days[a]) or not px.get(days[b]) or not px.get(days[-1]):
        return None
    return px[days[b]] / px[days[a]] - 1, px[days[-1]] / px[days[a]] - 1


def closes(syms: list, mon: date):
    """{sym: {날짜: 수정 종가}}, 거래일 목록(직전 금요일 무렵 ~ 그 주 마지막 날). 특별배당(COST $30) 때문에 수정 종가를 쓴다"""
    import yfinance as yf
    df = yf.download(sorted({U.ysym(s) for s in syms} | set(INDEXES)), start=mon - timedelta(days=6), end=mon + timedelta(days=5),
                     auto_adjust=True, progress=False, group_by='ticker', threads=True)
    out = {}
    for s in list(syms) + list(INDEXES):
        ser = U._series(df, U.ysym(s))
        out[s] = {ix.date(): float(v) for ix, v in ser.items()} if ser is not None else {}
    days = sorted(out['SPY'])
    if not days or days[-1] < mon:
        raise RuntimeError('야후 종가를 못 받음')
    if days[-1] < mon + timedelta(days=4):
        print(f'  ⚠ 마지막 종가가 {days[-1]} (금요일 휴장이 아니면 야후가 늦은 것)')
    return out, days


NUM = re.compile(r'([+\-−±])?\s?[$€£¥]?(\d[\d,]*\.?\d*)')
LABEL = re.compile(r'(?:FY|FQ|CY)\s?\d{2,4}|[1-4][QH](?:\d{2})?|[QH][1-4]|20\d\d년?|\d+분기')


def numbers(text: str) -> set:
    """{(부호, 값)} 1Q, FY27, 2027 같은 기간 이름은 뺀다"""
    out = set()
    for sg, n in NUM.findall(LABEL.sub(' ', text)):
        try:
            out.add((sg.replace('−', '-'), float(n.replace(',', '').rstrip('.'))))
        except ValueError:
            continue
    return out


def grounded(text: str, source: str) -> bool:
    """글의 숫자가 전부 근거 글에 있나. 부호가 근거와 반대면 거른다"""
    src = numbers(source)
    vals = {}
    for sg, v in src:
        vals.setdefault(v, set()).add(sg)
    for sg, v in numbers(text):
        if v not in vals:
            return False
        if sg in '+-' and sg and not ({sg, '', '±'} & vals[v]):
            return False
    return True


def tidy(x) -> str:
    return re.sub(r'\s*\u00b7\s*', ', ', U.clean(x)).strip()


# ───────────────────────── 재료 ─────────────────────────

def source_lines(states: dict, c=None, now=None) -> list:
    """states = {날짜: calendar_rows 상태}. 일정의 출처, 기준 시각, 확인하지 못한 날을 글 끝에 적는다.
    c 를 주면 저장해 둔 일정이 있는 날은 그 원래 출처를 함께 적는다"""
    got, saved, empty, failed = {}, [], [], []
    for d, state in sorted(states.items()):
        md = f'{d.month}/{d.day}'
        has_saved = c is not None and bool(U.load_cal(c, d))
        if state is None:
            got.setdefault('StockAnalysis와 야후', []).append(md)
            continue
        if state == 'partial':
            got.setdefault('한 곳만 받음', []).append(md)
        if has_saved:
            saved.append(f'{md} 저장분 ({U.cal_origin(c, d)})')
        elif state == 'empty':
            empty.append(md)
        elif state == 'failed':
            failed.append(md)
    parts = [f'{n} {", ".join(v)}' for n, v in got.items()] + saved
    at = U.stamp(now or datetime.now(U.KST))
    L = [f'일정 출처: {" / ".join(parts) if parts else "받은 일정 없음"} (기준 {at})']
    if '한 곳만 받음' in got or saved:
        L.append('두 곳을 모두 받지 못한 날은 빠진 종목이 있을 수 있음')
    if empty:
        L.append(f'⚠️ 확인하지 못한 날 {", ".join(empty)}: 두 일정 중 한 곳을 받지 못했고 받은 쪽은 0건')
    if failed:
        L.append(f'⚠️ 확인하지 못한 날 {", ".join(failed)}: StockAnalysis 와 야후를 모두 받지 못함')
    return L


def week_rows(c, mon: date, states: dict | None = None) -> list:
    """그 주 발표 종목(시총 $2B 이상 + 개별 글을 쓴 곳). 장전/장후는 저장한 값 → 개별 글 → 야후 예정 시각 순.
    발표 전에 저장한 장전/장후를 지금 다시 받은 값보다 먼저 쓴다"""
    full = {(s, d): (b, json.loads(m or '{}')) for s, d, b, m in
            c.execute("SELECT sym, d, body, meta FROM sent WHERE kind='full' AND d BETWEEN ? AND ?", (str(mon), str(mon + timedelta(days=4))))}
    call = {(s, d): b for s, d, b in
            c.execute("SELECT sym, d, body FROM sent WHERE kind='call' AND d BETWEEN ? AND ?", (str(mon), str(mon + timedelta(days=4))))}
    rows = []
    for i in range(5):
        d = mon + timedelta(days=i)
        saved = U.load_cal(c, d)
        got, state = U.calendar_rows(d)
        if states is not None:
            states[d] = state
        now = {r['sym']: r for r in got}
        day = {**now, **{s: {**now.get(s, {}), **r} for s, r in saved.items()}}
        for s, ds in full:
            if ds == str(d) and s not in day:
                day[s] = {'sym': s, 'name': full[(s, ds)][1].get('name') or s, 'time': 'na', 'mcap': None}
        seen = set()
        for r in sorted(day.values(), key=lambda r: ((r['sym'], str(d)) not in full, -(r.get('mcap') or 0))):
            f = full.get((r['sym'], str(d)))
            nm = U.short_name(r.get('name') or r['sym'])
            if (not f and (r.get('mcap') or 0) < MOVER_MIN) or nm in seen:      # WLY, WLYB 처럼 주식 종류만 다른 줄은 한 번만
                continue
            seen.add(nm)
            rows.append({**r, 'd': d, 'time': (f[1].get('time') if f else None) or r.get('time') or 'na',
                         'full': f[0] if f else None, 'call': call.get((r['sym'], str(d)))})
    for wait in (0, 10, 30):                           # 야후가 몰아서 시간 초과를 낼 때가 있어 남은 곳만 다시 (12-14 시험 때 AVAV +34% 가 빠짐)
        need = [r for r in rows if r['time'] not in ('pre', 'post')]
        if not need:
            break
        time.sleep(wait)
        with ThreadPoolExecutor(max_workers=3) as ex:
            for r, t in zip(need, ex.map(lambda r: U.release_time(r['sym'], r['d']), need)):
                if t:
                    r['time'] = 'pre' if t.astimezone(U.ET).hour < 12 else 'post'
    need = [r['sym'] for r in rows if r['time'] not in ('pre', 'post')]
    if need:
        print(f'  발표 시각을 몰라 반응을 못 잰 곳: {", ".join(need)}')
    return rows


def next_rows(mon: date, states: dict | None = None) -> list:
    """다음 주(월요일 mon) 발표 예정, 시총 $10B 이상과 관심 종목. 시각을 모르는 곳(캘린더 추정 날짜)은 뺀다"""
    watch, out = U.load_watch(), []
    for i in range(5):
        d, seen = mon + timedelta(days=i), set()
        got, state = U.calendar_rows(d)
        if states is not None:
            states[d] = state
        for r in sorted(got, key=lambda r: -(r['mcap'] or 0)):
            nm = U.short_name(r['name'])
            if ((r['mcap'] or 0) < NEXT_MIN and r['sym'] not in watch) or nm in seen:
                continue
            seen.add(nm)
            out.append({**r, 'd': d})
    with ThreadPoolExecutor(max_workers=6) as ex:
        ts = list(ex.map(lambda r: U.release_time(r['sym'], r['d']), out))
    guess = {'pre': 8, 'post': 16}
    for r, t in zip(out, ts):
        if not t and r['time'] in guess:
            t = datetime.combine(r['d'], datetime.min.time().replace(hour=guess[r['time']]), U.ET)
        r['kst'] = t.astimezone(U.KST) if t else None
    skip = [r['sym'] for r in out if not r['kst']]
    if skip:
        print(f'  다음 주 시각을 몰라 뺀 곳: {", ".join(skip)}')
    out = [r for r in out if r['kst']]
    big = [r for r in out if (r['mcap'] or 0) >= NEXT_DETAIL]
    with ThreadPoolExecutor(max_workers=6) as ex:
        for r, sn in zip(big, ex.map(lambda r: U.snapshot(r['sym'], r['d']), big)):
            r['snap'] = sn
    return out


def prior_releases(rows: list) -> dict:
    """다음 주 큰 회사의 직전 분기 보도자료 앞부분. '볼 것'의 근거"""
    sec, out = U.Sec(), {}
    for r in sorted(rows, key=lambda r: -(r['mcap'] or 0))[:WATCH_N]:
        try:
            x = sec.release(r['sym'], r['d'], -120, -45, WATCH_DOC)
        except Exception as e:  # noqa: BLE001
            print(f'  직전 분기 {r["sym"]}: {e}')
            continue
        if x:
            out[r['sym']] = x['text']
    return out


def write(mon: date, done: list, prior: dict) -> dict:
    """claude 한 번. 실패하면 빈 재료로 (숫자 칸은 그대로 나간다)"""
    data = {'companies': [{'sym': r['sym'], 'sector': (r['full'] or '').split('\n')[1:2], 'react_first_session': U.pct(r['rx'][0]) if r.get('rx') else None,
                           'earnings_post': plain(r['full']), 'call_post': plain(r['call'])} for r in done],
            'next': [{'sym': s, 'previous_quarter_press_release': t} for s, t in prior.items()]}
    cache = U.PREVIEW / f'claude_weekly_{mon}.json'
    if U.setting('US_EARN_REUSE') == '1' and cache.exists():
        return json.loads(cache.read_text(encoding='utf-8'))
    t0 = time.time()
    try:
        j = U.ask_claude(f'{FMT}\n\nDATA:\n{json.dumps(data, ensure_ascii=False)}')
    except Exception as e:  # noqa: BLE001
        print(f'  주간 글 claude 실패: {e} (이야기 칸 없이 보냄)')
        return {}
    print(f'  주간 글: claude {time.time() - t0:.0f}초')
    U.PREVIEW.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(j, ensure_ascii=False, indent=1), encoding='utf-8')
    return j


def checked(j: dict, done: list, prior: dict) -> dict:
    """claude 재료에서 근거가 맞는 줄만 남긴다"""
    src = {r['sym']: plain(r['full']) + '\n' + plain(r['call']) for r in done}

    def ok(sym, text, pool):
        text = tidy(text)
        if not text or sym not in pool:
            return ''
        if not grounded(text, pool[sym]):
            print(f'  ⚠ 근거에 없는 숫자라 뺌: {sym} {text}')
            return ''
        return text
    d = lambda k: j.get(k) if isinstance(j.get(k), dict) else {}
    ls = lambda k: [x for x in (j.get(k) or []) if isinstance(x, dict)] if isinstance(j.get(k), list) else []
    out = {'reasons': {s: t for s, t in ((s, ok(s, x, src)) for s, x in d('reasons').items()) if t},
           'watch': {s: t for s, t in ((s, ok(s, x, prior)) for s, x in d('watch').items()) if t}, 'themes': [], 'korea': []}
    for t in ls('themes')[:3]:
        items = {}
        for x in t.get('items') or []:
            y = ok(x.get('sym'), x.get('text'), src) if isinstance(x, dict) else ''
            if y:
                items.setdefault(x['sym'], y)
        title = tidy(t.get('title'))
        if title and not numbers(title) and len(items) >= 2:          # 두 회사 이상이 말한 것만
            out['themes'].append((title, list(items.items())[:3]))
    for x in ls('korea')[:2]:
        y, chk = ok(x.get('sym'), x.get('text'), src), tidy(x.get('check'))
        if y and chk and not numbers(chk) and not re.search(r'매수|추천|목표', chk):
            out['korea'].append((x['sym'], y, chk))
    return out


# ───────────────────────── 글 ─────────────────────────

def pick_sides(done: list):
    """오른 곳, 내린 곳. 실적 시즌에는 시총 큰 3곳 + 반응 큰 순으로 6곳씩"""
    rx = [r for r in done if r.get('rx')]
    up, dn = [r for r in rx if r['rx'][0] >= 0], [r for r in rx if r['rx'][0] < 0]
    rest = 0
    if len(rx) > SIDE_ALL:
        def cut(xs):
            top = sorted(xs, key=lambda r: -(r['mcap'] or 0))[:3]
            return top + sorted([r for r in xs if r not in top], key=lambda r: -abs(r['rx'][0]))[:SIDE_CAP - len(top)]
        a, b = cut(up), cut(dn)
        rest, up, dn = len(rx) - len(a) - len(b), a, b
    return sorted(up, key=lambda r: -r['rx'][0]), sorted(dn, key=lambda r: r['rx'][0]), rest


def tally(done: list, k: str) -> str:
    v = [verdicts(r['full']).get(k) for r in done]
    return ', '.join(f'{w} {n}' for w, n in (('상회', v.count(1)), ('부합', v.count(0)), ('하회', v.count(-1))) if n)


def review_text(mon: date, rows: list, px: dict, days: list, g: dict, note: list | None = None) -> str:
    e, fri = U.esc, mon + timedelta(days=4)
    done = [r for r in rows if r['full']]
    up, dn, rest = pick_sides(done)
    rx = [r for r in done if r.get('rx')]
    L = [f'<b>📬 미국 실적 주간 정리 | {mon:%-m/%-d}~{fri:%-m/%-d}</b>']
    rev = [verdicts(r['full'])['rev'] for r in done if 'rev' in verdicts(r['full'])]
    fall = sum(1 for r in rx if r['rx'][0] < 0)
    head = []
    if rev:
        head.append(f'매출은 {len(rev)}곳 중 {rev.count(1)}곳이 컨센 상회')
    if rx:
        head.append(f'주가는 {len(rx)}곳 중 {fall}곳 하락' if fall * 2 >= len(rx) else f'주가는 {len(rx)}곳 중 {len(rx) - fall}곳 상승')
    L += [', '.join(head) or '개별로 다룬 발표 없음', '']
    L.append('<b>━━ 숫자로</b>')
    t = ' / '.join(f'{n} {x}' for n, x in (('매출', tally(done, 'rev')), ('EPS', tally(done, 'eps'))) if x)
    if t:
        L.append(t)
    before = [d for d in days if d < mon]
    ix = [f'{s} {U.pct(px[s][days[-1]] / px[s][before[-1]] - 1)}' for s in INDEXES if before and px[s].get(days[-1]) and px[s].get(before[-1])]
    if ix:
        L.append(', '.join(ix))
    L.append('')
    if rx:
        L.append('<b>━━ 반응 (첫 정규장 → 금요일까지)</b>')
        for icon, side in (('🔺', up), ('🔻', dn)):
            for r in side:
                why = g['reasons'].get(r['sym'], '')
                L.append(f'{icon} <b>{e(r["sym"])}</b> {U.pct(r["rx"][0])} → {U.pct(r["rx"][1])}' + (f'  {e(why)}' if why else ''))
        if rest:
            L.append(f'그 밖에 다룬 곳 {rest}곳')
        late = [r['sym'] for r in done if not r.get('rx')]
        if late:
            L.append(f'첫 정규장 전: {", ".join(late)}')
        L.append('')
    if g['themes']:
        L.append('<b>━━ 되풀이된 이야기</b>')
        for i, (title, items) in enumerate(g['themes'], 1):
            L.append(f'{i}. <b>{e(title)}</b>: ' + ' / '.join(f'{e(s)} {e(x)}' for s, x in items))
        L.append('')
    if g['korea']:
        L.append('<b>━━ 한국으로 이으면</b>')
        L += [f'{e(s)}: {e(x)} → {e(chk)} 확인' for s, x, chk in g['korea']] + ['']
    mv = sorted([r for r in rows if not r['full'] and r.get('rx') and abs(r['rx'][0]) >= MOVER], key=lambda r: -abs(r['rx'][0]))
    if mv:
        mv = sorted(mv[:8], key=lambda r: -r['rx'][0])
        L += ['<b>━━ 개별 글 없던 급등락</b>', ', '.join(f'{e(r["sym"])} {r["rx"][0] * 100:+.0f}%' for r in mv)]
    if note:
        L += [''] + [e(x) for x in note]
    return '\n'.join(L).strip()


def next_line(r: dict, watch: str) -> str:
    sn = r.get('snap') or {}
    q, parts = (sn.get('est') or {}).get('0q') or {}, []
    if U.same_cur(sn):
        if q.get('rev'):
            v = q['rev']
            parts.append(f'매출 ${v / 1e9:.1f}B' if v >= 1e9 else f'매출 ${v / 1e6:.0f}M')
        if q.get('eps') is not None:
            parts.append(f'EPS {U.money_eps(q["eps"])}')
    mvp = (sn.get('implied') or {}).get('move')
    if mvp:
        parts.append(f'옵션 ±{mvp * 100:.0f}%')
    return f'<b>{U.esc(r["sym"])}</b>' + (f'  {", ".join(parts)}' if parts else '') + (f'\n  볼 것: {U.esc(watch)}' if watch else '')


def next_text(mon: date, rows: list, watch: dict, today: date | None = None, states: dict | None = None) -> str:
    when = '이번 주' if today and today >= mon else '다음 주'          # 따라잡기로 월요일에 나갈 때
    L = [f'<b>🗓 {when} 미국 실적 | {mon:%-m/%-d}~{mon + timedelta(days=4):%-m/%-d} (한국시간)</b>']
    note = [U.esc(x) for x in source_lines(states, now=datetime.now(U.KST))] if states else []
    if not rows:
        # 두 원천으로 모든 날을 받았을 때만 "없음"이라고 쓴다
        if not states or all(s is None for s in states.values()):
            none = '시총 $10B 이상 발표 없음'
        elif all(s in ('empty', 'failed') for s in states.values()):
            none = '다음 주 일정을 확인하지 못함'
        else:
            none = '받은 일정에는 시총 $10B 이상 발표가 없음 (모든 날을 확인한 것은 아님)'
        return '\n'.join(L + [none, ''] + note).strip()
    top = sorted(rows, key=lambda r: -(r['mcap'] or 0))[:3]
    L += ['요약: ' + ', '.join(U.esc(U.short_name(r['name'])) for r in top), '']
    slots = {}
    for r in rows:
        slots.setdefault((r['kst'].date(), r['kst'].hour >= 12), []).append(r)
    for (day, night), xs in sorted(slots.items()):
        xs.sort(key=lambda r: -(r['mcap'] or 0))
        L.append(f'<b>━━ {U.WD[day.weekday()]} {day:%-m/%-d} {"밤" if night else "새벽"}</b>')
        big = [r for r in xs if r.get('snap')][:5]
        L += [next_line(r, watch.get(r['sym'], '')) for r in big]
        small = [r['sym'] for r in xs if r not in big]
        if small:
            L.append(('그 밖에 ' if big else '') + ', '.join(map(U.esc, small[:8])) + (f' 외 {len(small) - 8}곳' if len(small) > 8 else ''))
        L.append('')
    L.append('매출, EPS 는 야후 컨센. 옵션은 발표 뒤 첫 만기 기준 예상 변동폭')
    L += note
    return '\n'.join(L).strip()


def weekly(dry: bool, d: date | None = None, force: bool = False) -> int:
    now_et, now_kst = datetime.now(U.ET), datetime.now(U.KST)
    mon = d - timedelta(days=d.weekday()) if d else week_monday(now_et)
    if not (d or force or dry) and not in_window(mon, now_kst):
        print(f'{mon} 주 정리본은 월요일 18시가 지나 건너뜀')
        return 0
    c = U.connect()
    k1, k2 = keys(mon)
    todo1, todo2 = (force or dry or not U.was_sent(c, k) for k in (k1, k2))
    if not (todo1 or todo2):
        print(f'{k1} 이미 보냄 (--force 로 다시)')
        return 0
    last_states, next_states = {}, {}
    rows = week_rows(c, mon, last_states)
    px, days = closes([r['sym'] for r in rows], mon)
    for r in rows:
        r['rx'] = reaction(px[r['sym']], days, r['d'], r['time'])
    done = [r for r in rows if r['full']]
    print(f'{mon} 주: 시총 $2B 이상 {len(rows)}곳, 개별 글 {len(done)}곳, 반응 계산 {sum(1 for r in rows if r["rx"])}곳')
    nxt = next_rows(mon + timedelta(days=7), next_states)
    prior = prior_releases(nxt)
    g = checked(write(mon, done, prior) if done or prior else {}, done, prior)
    for r in done:                                     # claude 이유가 없거나 걸러졌으면 실적 글의 한 줄로
        if r['sym'] not in g['reasons']:
            m = re.search(r'━━ 한 줄\n(.+)', plain(r['full']))
            g['reasons'][r['sym']] = tidy(m.group(1))[:60] if m else ''
    code = 0
    if todo1 and rows:
        try:
            U.deliver(c, k1, 'weekly', mon, '', review_text(mon, rows, px, days, g, source_lines(last_states, c, now_kst)), dry, {'n': len(done)}, force=force)
        except Exception as e:  # noqa: BLE001
            print(f'  주간 복기 전송 실패, 다음 글은 계속: {e}')
            code = 1
    if todo2:
        try:
            U.deliver(c, k2, 'weekly', mon, '', next_text(mon + timedelta(days=7), nxt, g['watch'], now_kst.date(), next_states), dry, {'n': len(nxt)}, force=force)
        except Exception as e:  # noqa: BLE001
            print(f'  다음 주 일정 전송 실패: {e}')
            code = 1
    return code
