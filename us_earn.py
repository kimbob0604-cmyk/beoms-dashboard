"""해외(미국) 실적·컨콜 자동 요약 → 텔레그램 @beomjun_US_Coporate_bot (2026-12-01, 계획 docs/us-earnings-bot-plan.md)

  python3 us_earn.py setup [--test]          봇 토큰 확인 + 봇에게 /start 보낸 1:1 방 번호를 .env US_TG_CHAT 에 적음
  python3 us_earn.py auto                    맥 예약이 부른다(launchd/com.kimbob.beomdashboard.usearn.plist): 15시 전 am, 뒤 pm. 둘 다 끝에 calls
  python3 us_earn.py am [--date 2026-11-30] [--only RBRK,CHA] [--dry] [--force]
                                             전날(미국 날짜) 장전·장후 발표분 → 요약 한 통 + 고른 회사마다 한 통
  python3 us_earn.py pm [--date ...] [--dry] [--force]
                                             그날 장전 발표 대형주(시총 $50B 이상·관심 종목)만 먼저
  python3 us_earn.py calls [--dry] [--force] 최근 보낸 회사 중 Motley Fool 녹취록이 새로 올라온 것만 '컨콜 보강'

  --dry: 보내지 않고 화면과 logs/us_earn_preview/ 에만 남긴다. --force: 이미 보낸 것도 다시 만든다.

출처: 나스닥 실적 캘린더(발표 종목·시총·장전/장후) · SA 종목 RSS(공개 피드 제목만 — 실제치 vs 컨센 한 줄) ·
     SEC 8-K item 2.02 / 6-K 의 EX-99 보도자료 · yfinance(시간외·장전 5분봉, 애널 추정) · Motley Fool 녹취록(3~4일 늦음).
     나스닥 캘린더의 EPS 예상은 GAAP 기준일 때가 있어 beat/miss 판정에 쓰지 않는다 — 판정은 SA 한 줄로 통일.
글: 맥 claude CLI(`claude -p`). 인증 CLAUDE_CODE_OAUTH_TOKEN — 이 폴더 .env, 없으면 ~/Beom's China/.env 것.
설정(.env): US_TG_TOKEN(BotFather 토큰, 사용자가 넣음) · US_TG_CHAT(setup 이 적음) · US_TG_ENABLED=1 이어야 보냄 · US_EARN_MODEL(기본 opus)
보낸 기록: db/us_earn.db (sent 표 — 같은 글을 두 번 보내지 않는다)
"""
import html
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

import config

ROOT = Path(__file__).resolve().parent
ENV = ROOT / '.env'
DB = ROOT / 'db' / 'us_earn.db'
PREVIEW = ROOT / 'logs' / 'us_earn_preview'
CACHE = ROOT / '.cache'
WATCH_FILE = ROOT / 'us_earn_watch.json'
ET, KST = ZoneInfo('America/New_York'), ZoneInfo('Asia/Seoul')
UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36'

# 고르는 규칙 — 개별 글: 관심 종목 / 시총 BIG 이상 / 시총 MID 이상이면서 반응 ±MOVE 이상. 참고 칸은 시총 MINOR 이상
BIG, MID, MOVE, MINOR = 50e9, 10e9, 0.07, 2e9
MAX_FULL = 10                 # 한 번에 개별 글 최대 수 (시총 순)
MAX_DOC = 90_000              # 보도자료 본문 글자 수 상한 (claude 입력)
MAX_CALL = 120_000            # 녹취록 글자 수 상한
CALL_DAYS = 10                # 보낸 뒤 며칠까지 녹취록을 찾나
WD = '월화수목금토일'
TG_LIMIT = 3900

# 맥이 잠들어 있으면 기다린다 (2026-12-02, daily.py 와 같은 방식). 덮개 닫힌 맥은 몇 초짜리 DarkWake 로만 깨는데
# launchd 는 그때 auto 를 불렀고, 12-01 22:20 실행은 나스닥 DNS 에서, 12-02 07:41 실행은 SEC·claude·텔레그램이 모두 DNS 로 실패했다.
NET_HOSTS = ('api.telegram.org', 'api.nasdaq.com', 'www.sec.gov')   # 하나라도 이름이 풀리고 붙으면 인터넷 됨
AWAKE_STABLE = 60             # 이만큼(초) 잠들지 않고 인터넷이 되면 진행 (DarkWake 는 5~45초)
AWAKE_WAIT_MAX = 8 * 3600     # 이보다 오래 못 깨어나면 이번 실행을 접는다 (07:40 → 15:40, 밤 22:20 전)
SLEPT_GAP = 5                 # 벽시계가 깨어 있던 시간(monotonic, 잠든 동안 멈춤)보다 이만큼 더 흘렀으면 그 사이 잠들었던 것


# ───────────────────────── 공통 ─────────────────────────

def setting(name: str) -> str:
    return (os.environ.get(name) or '').strip()


def money(s):
    """'$23,402,598,400' → 23402598400.0, '($0.38)' → -0.38, 'N/A'·'' → None"""
    if s is None:
        return None
    t = str(s).strip()
    if not t or t.upper() in ('N/A', 'NA', '--'):
        return None
    neg = t.startswith('(') and t.endswith(')') or t.startswith('-')
    num = re.sub(r'[^\d.]', '', t)
    if not num or num == '.':
        return None
    v = float(num)
    return -v if neg else v


def fmt_cap(v) -> str:
    if v is None:
        return '확인 불가'
    if v >= 1e12:
        return f'${v / 1e12:.2f}T'
    if v >= 1e9:
        return f'${v / 1e9:.1f}B'
    return f'${v / 1e6:.0f}M'


def pct(v, nd=1) -> str:
    return '확인 불가' if v is None else f'{v * 100:+.{nd}f}%'


def esc(s: str) -> str:
    return html.escape(s, quote=False)


def connect():
    DB.parent.mkdir(exist_ok=True)
    c = sqlite3.connect(DB)
    c.execute('CREATE TABLE IF NOT EXISTS sent (key TEXT PRIMARY KEY, kind TEXT, d TEXT, sym TEXT, at TEXT, body TEXT, meta TEXT)')
    return c


def was_sent(c, key: str) -> bool:
    return c.execute('SELECT 1 FROM sent WHERE key=?', (key,)).fetchone() is not None


def mark(c, key, kind, d, sym, body, meta=None):
    c.execute('INSERT OR REPLACE INTO sent VALUES (?,?,?,?,?,?,?)',
              (key, kind, str(d), sym, datetime.now(KST).isoformat(timespec='seconds'), body, json.dumps(meta or {}, ensure_ascii=False)))
    c.commit()


def load_watch() -> set:
    """관심 종목 = 반도체 밸류체인 해외 종목(semi_assets.json) + us_earn_watch.json 의 tickers"""
    out = set()
    try:
        a = json.loads((ROOT / 'semi_assets.json').read_text(encoding='utf-8'))
        for s in a.get('stocks', []):
            code = str(s.get('code') or '')
            if re.fullmatch(r'[A-Z][A-Z.\-]{0,6}', code):
                out.add(code)
    except Exception as e:  # noqa: BLE001
        print(f'관심 종목(semi_assets) 못 읽음: {e}')
    if WATCH_FILE.exists():
        out |= {t.strip().upper() for t in json.loads(WATCH_FILE.read_text(encoding='utf-8')).get('tickers', []) if t.strip()}
    return out


# ───────────────────────── 텔레그램 ─────────────────────────

def tg_target():
    return setting('US_TG_TOKEN'), setting('US_TG_CHAT'), setting('US_TG_ENABLED') == '1'


def chunks(text: str, limit: int = TG_LIMIT) -> list:
    out, cur = [], ''
    for line in text.split('\n'):
        while len(line) > limit:
            if cur:
                out.append(cur)
                cur = ''
            out.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) + 1 > limit:
            out.append(cur)
            cur = line
        else:
            cur = f'{cur}\n{line}' if cur else line
    if cur:
        out.append(cur)
    return out


class Slept(Exception):
    """수집·글쓰기 도중 맥이 잠들었다 — 깬 뒤 처음부터 다시 (안 그러면 SEC·claude 가 빠진 반쪽 글이 나간다)"""


class Asleep(Exception):
    """AWAKE_WAIT_MAX 동안 깨어나지 않음"""


def online() -> bool:
    import socket
    for h in NET_HOSTS:
        try:
            socket.create_connection((h, 443), timeout=5).close()   # 이름 풀기(DNS) + TCP 연결
            return True
        except OSError:
            continue
    return False


def marks():
    return time.time(), time.monotonic()


def slept_since(m) -> bool:
    return (time.time() - m[0]) - (time.monotonic() - m[1]) > SLEPT_GAP


def wait_awake(why: str) -> None:
    """맥이 AWAKE_STABLE 초 동안 잠들지 않고 인터넷이 될 때까지 기다린다. 처음부터 그렇다면 약 1분, 기록 없음"""
    start, stable_from, waited = time.time(), None, False
    while time.time() - start < AWAKE_WAIT_MAX:
        m = marks()
        ok = online()
        time.sleep(10)
        if not ok or slept_since(m):
            if not waited:
                print(f'  {datetime.now(KST):%H:%M:%S} {why} — 맥이 잠들었거나 인터넷이 안 돼 깰 때까지 기다림', flush=True)
                waited = True
            stable_from = None
            continue
        stable_from = stable_from or m[0]
        if time.time() - stable_from >= AWAKE_STABLE:
            if waited:
                print(f'  {datetime.now(KST):%H:%M:%S} 깨어 있음·인터넷 됨 — 진행 ({(time.time() - start) / 60:.0f}분 기다림)', flush=True)
            return
    raise Asleep(f'{AWAKE_WAIT_MAX // 3600}시간 기다려도 맥이 깨어나지 않음 ({why})')


def tg_send(text: str, token: str, chat: str) -> None:
    for part in chunks(text):
        for attempt in range(2):
            try:
                r = requests.post(f'https://api.telegram.org/bot{token}/sendMessage',
                                  data={'chat_id': chat, 'text': part, 'parse_mode': 'HTML', 'disable_web_page_preview': 'true'}, timeout=20)
                break
            except (requests.ConnectionError, requests.Timeout):
                if attempt:                      # 다 만든 글을 네트워크 때문에 버리지 않게, 깰 때까지 기다렸다 한 번 더
                    raise
                wait_awake('텔레그램 전송')
        if r.status_code != 200 or not r.json().get('ok'):
            raise RuntimeError(f'텔레그램 전송 실패 HTTP {r.status_code}: {r.text[:200]}')
        time.sleep(0.4)


def tg_api(token: str, method: str, **params) -> dict:
    r = requests.get(f'https://api.telegram.org/bot{token}/{method}', params=params, timeout=20)
    j = r.json() if r.headers.get('content-type', '').startswith('application/json') else {}
    if not j.get('ok'):
        raise RuntimeError(f'{method} 실패 HTTP {r.status_code}: {str(j.get("description") or r.text)[:200]}')
    return j['result']


def set_env(name: str, value: str) -> None:
    """.env 의 name= 줄만 바꾼다 (없으면 끝에 더한다)"""
    lines = ENV.read_text(encoding='utf-8').splitlines() if ENV.exists() else []
    for i, line in enumerate(lines):
        if line.strip().startswith(f'{name}='):
            lines[i] = f'{name}={value}'
            break
    else:
        lines.append(f'{name}={value}')
    ENV.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    ENV.chmod(0o600)


def to_html(text: str) -> str:
    """claude 가 쓴 일반 글 → 텔레그램 HTML (머리 줄만 굵게)"""
    out = []
    for line in text.split('\n'):
        e = esc(line)
        if line.startswith(('📬', '📊', '📮', '🔥', '🟢', '🚨', '■', '🎙', '🌙')):
            e = f'<b>{e}</b>'
        out.append(e)
    return '\n'.join(out)


# ───────────────────────── 수집 ─────────────────────────

def calendar(d: date) -> list:
    """나스닥 실적 캘린더 하루치"""
    r = requests.get('https://api.nasdaq.com/api/calendar/earnings', params={'date': d.isoformat()},
                     headers={'User-Agent': UA, 'Accept': 'application/json'}, timeout=30)
    r.raise_for_status()
    rows = ((r.json().get('data') or {}).get('rows')) or []
    out = []
    for x in rows:
        sym = (x.get('symbol') or '').strip().upper()
        if not sym:
            continue
        out.append({'sym': sym, 'name': (x.get('name') or '').strip(),
                    'time': {'time-pre-market': 'pre', 'time-after-hours': 'post'}.get(x.get('time'), 'na'),
                    'mcap': money(x.get('marketCap')), 'eps_fc_nasdaq': money(x.get('epsForecast')),
                    'n_est': x.get('noOfEsts'), 'fq': x.get('fiscalQuarterEnding')})
    return out


def ysym(sym: str) -> str:
    return sym.replace('.', '-').replace('/', '-')


def _series(df, t, field='Close'):
    import pandas as pd
    if df is None or getattr(df, 'empty', True):
        return None
    cols = df.columns
    try:
        if isinstance(cols, pd.MultiIndex):
            if t in cols.get_level_values(0):
                s = df[t][field]
            elif t in cols.get_level_values(1):
                s = df[field][t]
            else:
                return None
        else:
            s = df[field]
    except KeyError:
        return None
    s = s.dropna()
    return s if len(s) else None


def price_moves(rows: list, d: date) -> dict:
    """{sym: {prev, close, pre:(t,px), ah:[(t,px)...], react, react_kind}} — react 는 고르는 기준이 되는 반응"""
    import yfinance as yf
    if not rows:
        return {}
    tick = sorted({ysym(r['sym']) for r in rows})
    daily = yf.download(tick, start=d - timedelta(days=10), end=d + timedelta(days=3), interval='1d', auto_adjust=False,
                        progress=False, group_by='ticker', threads=True)
    intra = None
    if (date.today() - d).days < 55:
        intra = yf.download(tick, start=d - timedelta(days=1), end=d + timedelta(days=2), interval='5m', prepost=True,
                            auto_adjust=False, progress=False, group_by='ticker', threads=True)
    out = {}
    for r in rows:
        t = ysym(r['sym'])
        p = {'prev': None, 'close': None, 'pre': None, 'ah': []}
        s = _series(daily, t)
        if s is not None:
            days = [(ix.date(), float(v)) for ix, v in s.items()]
            prev = [v for dd, v in days if dd < d]
            cur = [v for dd, v in days if dd == d]
            p['prev'] = prev[-1] if prev else None
            p['close'] = cur[-1] if cur else None
        s5 = _series(intra, t)
        if s5 is not None:
            idx = s5.index.tz_convert(ET) if s5.index.tz is not None else s5.index.tz_localize('UTC').tz_convert(ET)
            bars = [(ix, float(v)) for ix, v in zip(idx, s5.values) if ix.date() == d]
            pre = [(ix, v) for ix, v in bars if ix.hour < 9 or (ix.hour == 9 and ix.minute < 30)]
            post = [(ix, v) for ix, v in bars if ix.hour >= 16]
            if pre:
                p['pre'] = (pre[-1][0].strftime('%H:%M'), pre[-1][1])
            if post:
                snaps = []
                for hh, mm in ((16, 20), (17, 30)):
                    cand = [(ix, v) for ix, v in post if (ix.hour, ix.minute) >= (hh, mm)]
                    if cand:
                        snaps.append(cand[0])
                snaps.append(post[-1])
                seen, ah = set(), []
                for ix, v in snaps:
                    k = ix.strftime('%H:%M')
                    if k not in seen:
                        seen.add(k)
                        ah.append((k, v))
                p['ah'] = ah
            if p['close'] is None:
                reg = [(ix, v) for ix, v in bars if (ix.hour, ix.minute) >= (9, 30) and ix.hour < 16]
                if reg and reg[-1][0].hour == 15 and reg[-1][0].minute >= 55:
                    p['close'] = reg[-1][1]
        out[r['sym']] = react(p, r['time'])
    return out


def react(p: dict, when: str) -> dict:
    """하루 등락·시간외·장전 등락과 고르는 기준 반응(react)을 채운다 — 장후는 시간외, 장전은 종가(없으면 장전 시세)"""
    day = p['close'] / p['prev'] - 1 if p.get('close') and p.get('prev') else None
    ah = p['ah'][-1][1] / p['close'] - 1 if p.get('ah') and p.get('close') else None
    pre = p['pre'][1] / p['prev'] - 1 if p.get('pre') and p.get('prev') else None
    p['day'], p['ah_move'], p['pre_move'] = day, ah, pre
    if when == 'post':
        p['react'], p['react_kind'] = ah, '시간외'
    elif when == 'pre':
        p['react'], p['react_kind'] = (day, '종가') if day is not None else (pre, '장전')
    else:
        cands = [(v, k) for v, k in ((day, '종가'), (ah, '시간외')) if v is not None]
        p['react'], p['react_kind'] = max(cands, key=lambda x: abs(x[0])) if cands else (None, '')
    return p


def price_line(p: dict, when: str) -> str:
    """'정규장 +3.4% $116.73 마감 → 시간외 16:20 ET -8.6%($106.67) → 17:35 ET -15.0%($99.37)' — 숫자는 코드가 만든다"""
    parts = []
    if when == 'pre' and p.get('pre') and p.get('prev'):
        t, v = p['pre']
        parts.append(f'장전 {t} ET {pct(v / p["prev"] - 1)}(${v:.2f})')
    if p.get('close') and p.get('prev'):
        parts.append(f'정규장 {pct(p["close"] / p["prev"] - 1)} ${p["close"]:.2f} 마감')
    elif p.get('prev') and not parts:
        parts.append(f'전일 종가 ${p["prev"]:.2f}')
    if when != 'pre' and p.get('ah') and p.get('close'):
        for t, v in p['ah']:
            parts.append(f'시간외 {t} ET {pct(v / p["close"] - 1)}(${v:.2f})')
    return ' → '.join(parts) if parts else '확인 불가'


# SA 실적 한 줄: 'Rubrik Non-GAAP EPS of $0.27 beats by $0.19, revenue of $461.5M beats by $31.03M'
EPS_RE = re.compile(r'(?P<basis>(?:Non-GAAP|GAAP|Adjusted|Adj\.|Core|Normalized|Operating|Diluted)\s+)?EPS of (?P<val>\S+)\s+'
                    r'(?P<verb>beats|misses|in-line|in line)(?: by (?P<by>[^,;]+?))?(?=,|;|\s+and\s|$)', re.I)
REV_RE = re.compile(r'revenue of (?P<val>\S+)\s+(?P<verb>beats|misses|in-line|in line)(?: by (?P<by>[^,;]+?))?(?=,|;|$)', re.I)
AMT_RE = re.compile(r'^(?P<n1>-)?(?P<cur>[A-Z]{0,3}\$|[€£¥₩]|[A-Z]{2,3}(?=\d))?(?P<n2>-)?(?P<num>\d[\d,]*\.?\d*|\.\d+)\s*(?P<unit>[KMBT])?$')
UNIT = {'K': 1e3, 'M': 1e6, 'B': 1e9, 'T': 1e12, None: 1}


def amount(s: str):
    """'$461.5M' → ('$', 461500000.0) · '-$0.23' → ('$', -0.23) · 'RMB3.2B' → ('RMB', 3.2e9). 못 읽으면 None"""
    if not s:
        return None
    m = AMT_RE.match(s.strip().rstrip('.'))
    if not m:
        return None
    v = float(m['num'].replace(',', '')) * UNIT[m['unit']]
    if m['n1'] or m['n2']:
        v = -v
    return (m['cur'] or '', v)


def parse_headline(title: str):
    """SA 실적 한 줄 → {eps:{basis,actual,cons,verb,cur}, rev:{...}} (컨센 = 실제 ∓ 차이). 실적 줄이 아니면 None"""
    out = {}
    for key, rx in (('eps', EPS_RE), ('rev', REV_RE)):
        m = rx.search(title)
        if not m:
            continue
        a, verb = amount(m['val']), m['verb'].lower().replace(' ', '-')
        item = {'verb': verb, 'text': m.group(0).strip()}
        if key == 'eps':
            item['basis'] = (m['basis'] or '').strip() or 'EPS'
        if a:
            item['cur'], item['actual'] = a
            b = amount(m['by']) if m['by'] else None
            if verb == 'in-line':
                item['cons'] = a[1]
            elif b and b[0] == a[0]:
                item['cons'] = a[1] - abs(b[1]) if verb == 'beats' else a[1] + abs(b[1])
        out[key] = item
    return out or None


def sa_items(sym: str) -> list:
    """SA 종목 RSS (공개 피드) → [{t: ET datetime, title, link}] 최신순"""
    try:
        r = requests.get(f'https://seekingalpha.com/api/sa/combined/{sym}.xml', headers={'User-Agent': UA}, timeout=20)
    except requests.RequestException as e:
        print(f'  SA {sym}: {e}')
        return []
    if r.status_code != 200:
        print(f'  SA {sym}: HTTP {r.status_code}')
        return []
    soup = BeautifulSoup(r.content, 'xml')
    out = []
    for it in soup.find_all('item'):
        try:
            t = parsedate_to_datetime(it.pubDate.get_text(strip=True)).astimezone(ET)
        except Exception:  # noqa: BLE001
            continue
        out.append({'t': t, 'title': html.unescape(it.title.get_text(strip=True)), 'link': it.link.get_text(strip=True) if it.link else ''})
    return out


def sa_for(sym: str, d: date) -> dict:
    """그날 SA 실적 한 줄(여러 개면 가장 이른 것) + 같은 창의 다른 제목 + 직전 며칠의 'Earnings Preview' 제목"""
    items = sa_items(sym)
    lo = datetime(d.year, d.month, d.day, tzinfo=ET)
    hi = lo + timedelta(days=1, hours=14)
    win = sorted([x for x in items if lo <= x['t'] <= hi], key=lambda x: x['t'])
    heads = [(x, parse_headline(x['title'])) for x in win]
    heads = [(x, h) for x, h in heads if h]
    preview = [x['title'] for x in items if lo - timedelta(days=5) <= x['t'] < lo + timedelta(hours=12) and 'preview' in x['title'].lower()]
    return {'headline': heads[0][0]['title'] if heads else None, 'headline_at': heads[0][0]['t'].strftime('%m/%d %H:%M ET') if heads else None,
            'parsed': heads[0][1] if heads else None, 'variants': [x['title'] for x, _ in heads[1:]],
            'news': [f'{x["t"]:%m/%d %H:%M} ET {x["title"]}' for x in win if not parse_headline(x['title'])][:12], 'preview': preview[:2]}


def html_to_text(h: str) -> str:
    """SEC 보도자료 HTML → 글. 표는 한 행을 ' | ' 로 잇고, '$'·')'·'%' 만 있는 칸은 옆 칸에 붙인다"""
    soup = BeautifulSoup(h, 'lxml')
    for t in soup(['script', 'style']):
        t.decompose()
    for tr in soup.find_all('tr'):
        cells = []
        for td in tr.find_all(['td', 'th']):
            x = re.sub(r'\s+', ' ', td.get_text(' ', strip=True)).strip()
            if not x or x == '$':
                continue
            if x in (')', '%', ')%', '%)') and cells:
                cells[-1] += x
                continue
            cells.append(x)
        tr.replace_with(soup.new_string(('\n' + ' | '.join(cells) + '\n') if cells else '\n'))
    lines = [re.sub(r'[ \t\xa0]+', ' ', ln).strip() for ln in soup.get_text('\n').splitlines()]
    return '\n'.join(ln for ln in lines if ln)


class Sec:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers['User-Agent'] = setting('SEC_USER_AGENT') or 'beoms-dashboard research script'
        self._map = None

    def get(self, url, **kw):
        time.sleep(0.15)                     # SEC 초당 10회 제한
        r = self.s.get(url, timeout=40, **kw)
        r.raise_for_status()
        return r

    def cik(self, sym: str):
        if self._map is None:
            f = CACHE / 'sec_tickers.json'
            if not f.exists() or time.time() - f.stat().st_mtime > 86400:
                CACHE.mkdir(exist_ok=True)
                f.write_text(self.get('https://www.sec.gov/files/company_tickers.json').text, encoding='utf-8')
            self._map = {v['ticker'].upper(): int(v['cik_str']) for v in json.loads(f.read_text(encoding='utf-8')).values()}
        return self._map.get(sym.upper()) or self._map.get(sym.upper().replace('.', '-'))

    def exhibits(self, cik: int, acc: str) -> list:
        """[(종류, url)] — 접수 색인 쪽(-index.htm)의 문서 표"""
        idx = self.get(f'https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace("-", "")}/{acc}-index.htm').text
        out = []
        for row in re.findall(r'<tr[^>]*>(.*?)</tr>', idx, re.S):
            cells = [re.sub(r'<[^>]+>', '', c).replace('&nbsp;', ' ').strip() for c in re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)]
            href = re.search(r'href="([^"]+)"', row)
            if len(cells) >= 4 and href:
                u = href.group(1).replace('/ix?doc=', '')
                out.append((cells[3].upper(), 'https://www.sec.gov' + u if u.startswith('/') else u))
        return out

    def release(self, sym: str, d: date, lo: int = -1, hi: int = 2, limit: int = MAX_DOC):
        """실적 보도자료 — 8-K(item 2.02)·6-K 중 d+lo ~ d+hi 일 접수분(가까운 것부터). {form, accepted, url, text} 또는 None.
        직전 분기 것은 release(sym, d, -120, -45, 30_000) — 이번 분기와 증가율 가속·둔화를 비교하게 넣는다"""
        cik = self.cik(sym)
        if not cik:
            return None
        j = self.get(f'https://data.sec.gov/submissions/CIK{cik:010d}.json').json()
        r = j['filings']['recent']
        cands = []
        for i, form in enumerate(r['form']):
            if form not in ('8-K', '8-K/A', '6-K', '6-K/A'):
                continue
            fd = date.fromisoformat(r['filingDate'][i])
            if not (d + timedelta(days=lo) <= fd <= d + timedelta(days=hi)):
                continue
            if form.startswith('8-K') and '2.02' not in (r.get('items', [''] * len(r['form']))[i] or ''):
                continue
            cands.append((abs((fd - d).days), i))
        for _, i in sorted(cands)[:4]:
            acc = r['accessionNumber'][i]
            ex = self.exhibits(cik, acc)
            docs = [u for k, u in ex if k.startswith('EX-99') and u.lower().endswith(('.htm', '.html', '.txt'))]
            if not docs and r['form'][i].startswith('6-K'):
                docs = [u for k, u in ex if k.startswith('6-K') and u.lower().endswith(('.htm', '.html'))]
            text, first = '', None
            for u in docs[:3]:
                t = html_to_text(self.get(u).text)
                if first is None:
                    first = u
                text += f'\n\n[문서 {u.rsplit("/", 1)[-1]}]\n{t}'
            if re.search(r'(?i)revenue|net sales|results', text):
                return {'form': r['form'][i], 'accepted': r['acceptanceDateTime'][i], 'url': first, 'filed': r['filingDate'][i],
                        'text': text[:limit], 'cut': len(text) > limit, 'fye': j.get('fiscalYearEnd')}
        return None


def yf_extra(sym: str, sa_parsed):
    """yfinance 애널 추정(0q·+1q·0y·+1y) + 회사 정보. 0q 가 SA 역산 컨센과 맞을 때만 '발표 전 값'으로 쓴다"""
    import yfinance as yf
    t = yf.Ticker(ysym(sym))
    info = {}
    try:
        i = t.info or {}
        info = {k: i.get(k) for k in ('shortName', 'longName', 'sector', 'industry', 'exchange', 'currency', 'financialCurrency')}
        for k in ('lastFiscalYearEnd', 'nextFiscalYearEnd', 'mostRecentQuarter'):
            if i.get(k):
                info[k] = datetime.fromtimestamp(i[k], tz=ET).date().isoformat()
        if i.get('regularMarketPrice') and i.get('regularMarketTime'):          # 공식 종가 (당일 저녁엔 일봉이 비어 있다)
            info['_close'] = (datetime.fromtimestamp(i['regularMarketTime'], tz=ET), float(i['regularMarketPrice']))
    except Exception as e:  # noqa: BLE001
        print(f'  yf info {sym}: {e}')
    est, aligned = {}, None
    try:
        rev, eps = t.revenue_estimate, t.earnings_estimate
        for per in ('0q', '+1q', '0y', '+1y'):
            row = {}
            if rev is not None and per in rev.index:
                row.update({'rev_avg': float(rev.loc[per, 'avg']), 'rev_n': int(rev.loc[per, 'numberOfAnalysts']) if 'numberOfAnalysts' in rev else None,
                            'rev_year_ago': float(rev.loc[per, 'yearAgoRevenue']) if 'yearAgoRevenue' in rev else None})
            if eps is not None and per in eps.index:
                row.update({'eps_avg': float(eps.loc[per, 'avg']), 'eps_n': int(eps.loc[per, 'numberOfAnalysts']),
                            'eps_year_ago': float(eps.loc[per, 'yearAgoEps'])})
            if row:
                est[per] = row
        q0 = est.get('0q', {})
        sa_rev = (sa_parsed or {}).get('rev', {}).get('cons')
        sa_eps = (sa_parsed or {}).get('eps', {}).get('cons')
        if sa_rev and q0.get('rev_avg'):
            aligned = abs(q0['rev_avg'] / sa_rev - 1) < 0.03
        elif sa_eps is not None and q0.get('eps_avg') is not None:
            aligned = abs(q0['eps_avg'] - sa_eps) <= max(0.02, abs(sa_eps) * 0.1)
    except Exception as e:  # noqa: BLE001
        print(f'  yf 추정 {sym}: {e}')
    return info, (est if aligned else {}), aligned


# ───────────────────────── 글 (claude) ─────────────────────────

STYLE = """너는 한국어로 미국 상장사 실적을 텔레그램용으로 정리하는 애널리스트다.
규칙
1) 숫자는 DATA 에 있는 것만 쓴다. 차이·성장률·마진처럼 DATA 숫자로 직접 계산한 값만 더할 수 있고, 그 값 옆에 (계산치)를 붙인다.
2) 원인·해석·전망은 보도자료(press_release)·SA 제목·녹취록 같은 DATA 에 근거가 있을 때만 쓴다. 없으면 '확인 불가'. 애널리스트 조사·외부 뉴스·업계 상식으로 이유를 지어내지 않는다.
   글에는 'DATA' 라는 말을 쓰지 않는다 — '보도자료상', '자료상 확인 불가' 처럼 쓴다.
   직전 분기 보도자료가 있으면 핵심 KPI 증가율이 빨라졌는지 느려졌는지를 숫자로 붙인다 (예: 순신규 구독 ARR +25%(직전 분기 +35%)). 시장 반응의 근거 후보로 가장 먼저 본다.
3) 컨센서스 숫자 옆에는 출처를 적는다: SA 헤드라인 역산 → (SA), yfinance 추정 → (yfinance). 컨센이 없으면 '확인 불가'.
4) 문체: 명사형으로 끝나는 짧은 문장('~로 둔화', '~ 상향', '~ 확대'). 마크다운 기호(**, #, ```)는 쓰지 않는다. 금액 단위는 $M 기본, 큰 회사는 $B.
5) 응답은 JSON 객체 하나만. 앞뒤 설명 없이."""

REPORT_FMT = """report 칸의 양식 (이 순서·머리 그대로, 머리 줄의 이모지 포함):
📮 기업/이벤트 개요
(3~5문장: 컨센 대비 beat/miss, 이익이 바뀐 이유(보도자료 근거), 핵심 선행지표 변화, 회사가 내세운 성장축)
주가: (DATA.price_line 을 글자 그대로)

📊 핵심 실적 및 컨센서스 비교
단위: $M, EPS는 달러   (회사 통화가 달러가 아니면 그 통화로)
항목 | 실제 | 컨센서스 | 차이
매출 | … | …(SA) | +x.x%
(조정/GAAP EPS, 회사 핵심 KPI 3~6줄, 다음 분기·연간 가이던스 줄. 컨센이 없으면 '확인 불가', 그때 차이 칸에는 YoY 나 전년 값)
- (보조 줄 2~4개: 일회성 제외 성장, 마진, 현금흐름, 현금 등)

📊 사업부별 주요 내용 (사업부가 하나면 '(단일 사업부 — KPI별 정리)')
1. 사업부 또는 KPI 묶음
- …

🔥 향후 전망 및 가이던스
- 다음 분기: …
- 연간: (보도자료에 이전 가이던스가 있으면 '기존 → 신규')
- (경영진 코멘트는 보도자료 인용 근거가 있을 때만)

🟢 긍정적/서프라이즈 포인트
- [짧은 태그] …

🚨 모니터링 요인
- [짧은 태그] …"""


def claude_token() -> str:
    return setting('CLAUDE_CODE_OAUTH_TOKEN') or config._other_key(Path.home() / "Beom's China" / '.env', 'CLAUDE_CODE_OAUTH_TOKEN')


def ask_claude(prompt: str, timeout: int = 900) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(('CLAUDE', 'ANTHROPIC'))}
    env.update({'HOME': os.path.expanduser('~'), 'PATH': f"{os.path.expanduser('~/.local/bin')}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"})
    tok = claude_token()
    if tok:
        env['CLAUDE_CODE_OAUTH_TOKEN'] = tok
    exe = os.path.expanduser('~/.local/bin/claude')
    cmd = [exe if os.path.exists(exe) else 'claude', '-p', '--model', setting('US_EARN_MODEL') or 'opus', '--output-format', 'text',
           '--tools', '', '--strict-mcp-config', '--no-session-persistence', '--system-prompt', STYLE]
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout, env=env, cwd='/tmp')
    out = (r.stdout or '').strip()
    if r.returncode != 0 or not out:
        raise RuntimeError(f'claude 실패({r.returncode}): {(out or r.stderr)[:200]}')
    m = re.search(r'\{.*\}', out, re.S)
    if not m:
        raise RuntimeError(f'JSON 없음: {out[:200]}')
    return json.loads(m.group(0))


def unknown_numbers(text: str, source: str) -> list:
    """글에 나온 숫자 중 자료에 없는 것 (계산치 줄·연도는 뺀다) — 점검용 기록.
    자료 숫자는 천·백만·십억 단위로 나눈 값과 소수 0~3자리 반올림까지 같은 것으로 본다 (보도자료는 보통 천 달러 단위)"""
    src = set()
    for n in re.findall(r'\d[\d,]*\.?\d*', source):
        try:
            v = float(n.replace(',', ''))
        except ValueError:
            continue
        for sc in (1e-3, 1, 1e3, 1e4, 1e6, 1e8, 1e9):          # 1e4·1e8 = 만·억 (한글 단위로 바꿔 쓴 값)
            for nd in range(4):
                src.add(round(v / sc, nd))
    out = []
    for line in text.split('\n'):
        if '계산치' in line or line.startswith('주가:'):
            continue
        for n in re.findall(r'\d[\d,]*\.\d+|\d{1,3}(?:,\d{3})+|\d{3,}', line):
            k = n.replace(',', '')
            if re.fullmatch(r'20\d\d', k):
                continue
            nd = len(k.split('.')[1]) if '.' in k else 0
            if round(float(k), nd) not in src:
                out.append(n)
    return out


def company_data(r: dict, d: date) -> dict:
    when = {'pre': '장전', 'post': '장후'}.get(r['time'], '시각 미기재')
    sa, sec = r.get('sa') or {}, r.get('sec')
    return {
        'ticker': r['sym'], 'name_nasdaq': r['name'], 'report_date_et': d.isoformat(), 'when': when,
        'market_cap_before': fmt_cap(r.get('mcap')), 'fiscal_quarter_ending(nasdaq)': r.get('fq'),
        'company': r.get('info') or {}, 'price_line': r.get('price_line'),
        'sa_headline': sa.get('headline'), 'sa_headline_time': sa.get('headline_at'), 'sa_parsed(컨센=실제∓차이)': sa.get('parsed'),
        'sa_headline_variants': sa.get('variants'), 'sa_other_titles_same_day': sa.get('news'), 'sa_preview_titles': sa.get('preview'),
        'yfinance_consensus(발표 전 값, 0q=방금 발표한 분기, +1q=다음 분기, 0y=이번 회계연도, +1y=다음 회계연도)': r.get('est') or '없음(기간이 안 맞거나 못 받음 — 쓰지 말 것)',
        'press_release_form': sec['form'] if sec else None, 'press_release_accepted_utc': sec['accepted'] if sec else None,
        'press_release_truncated': sec.get('cut') if sec else None,
        'press_release': sec['text'] if sec else '보도자료 원문 미확보 — SA 한 줄과 주가만으로 짧게 쓸 것',
        'previous_quarter_press_release(앞부분만, 비교용)': (f'[{r["sec_prev"]["filed"]} 접수]\n' + r['sec_prev']['text']) if r.get('sec_prev') else '없음',
    }


def write_report(r: dict, d: date) -> dict:
    data = company_data(r, d)
    prompt = (f'아래 DATA 로 {r["sym"]} 실적 글을 쓴다.\n\n{REPORT_FMT}\n\n'
              'JSON 칸: name_short(회사 짧은 영문 이름, 예: Rubrik), period_ko(예: FY27 3분기), period_tag(예: FQ3\'27),\n'
              'report(위 양식의 글, 📮 부터), conclusion(문자열 배열 2~3개, 번호 없이 — 요약 글 결론 칸에 넣을 줄: 첫 줄은 컨센 대비 결과·가이던스, 다음 줄은 시장 반응과 그 근거, 마지막 줄은 핵심 변수),\n'
              'one_line(회사 하나를 한 줄로 — 여러 회사를 다룰 때 결론 칸에 씀).\n\n'
              f'DATA:\n{json.dumps(data, ensure_ascii=False, indent=1)}')
    cache = PREVIEW / f'claude_{d}_{r["sym"]}.json'
    if setting('US_EARN_REUSE') == '1' and cache.exists():          # 양식만 고칠 때 claude 를 다시 부르지 않는다
        j = json.loads(cache.read_text(encoding='utf-8'))
        print(f'  글 {r["sym"]}: 저장해 둔 claude 글 다시 씀')
    else:
        t0 = time.time()
        j = ask_claude(prompt)
        print(f'  글 {r["sym"]}: claude {time.time() - t0:.0f}초')
        PREVIEW.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(j, ensure_ascii=False, indent=1), encoding='utf-8')
    if isinstance(j.get('conclusion'), str):                          # 목록 대신 글 한 덩어리로 올 때
        j['conclusion'] = [re.sub(r'^\s*(\d+[).]|[-•])\s*', '', x).strip() for x in j['conclusion'].split('\n') if x.strip()]
    j['unknown'] = unknown_numbers(j.get('report', ''), json.dumps(data, ensure_ascii=False))
    if j['unknown']:
        print(f'  ⚠ {r["sym"]} 자료에서 못 찾은 숫자 {len(j["unknown"])}개: {j["unknown"][:10]}')
    return j


def fallback_report(r: dict) -> dict:
    sa = r.get('sa') or {}
    lines = ['📮 기업/이벤트 개요', '(글 자동 작성 실패 — 수집한 숫자만)', f'주가: {r.get("price_line")}']
    if sa.get('headline'):
        lines.append(f'SA: {sa["headline"]} ({sa.get("headline_at")})')
    return {'name_short': r['name'], 'period_ko': '', 'period_tag': '', 'report': '\n'.join(lines),
            'conclusion': [sa.get('headline') or f'{r["sym"]} 실적 자료 수집만 됨'], 'one_line': sa.get('headline') or r['sym']}


def report_message(r: dict, d: date) -> str:
    j = r['written']
    when = {'pre': '장전', 'post': '장후'}.get(r['time'], '')
    head = f'📊 {j.get("name_short") or r["name"]} ({r["sym"]}) {j.get("period_ko") or ""} 실적발표 ({d.isoformat()} {when})'.replace('  ', ' ')
    body = to_html(head + '\n\n' + j['report'].strip())
    links = []
    if r.get('sec'):
        links.append(f'<a href="{esc(r["sec"]["url"])}">보도자료({r["sec"]["form"]})</a>')
    links.append(f'<a href="https://seekingalpha.com/symbol/{r["sym"]}/news">SA 뉴스</a>')
    return body + '\n\n🔗 ' + ' · '.join(links)


# ───────────────────────── 실행 ─────────────────────────

def judge(r: dict, watch: set):
    m, mv = r.get('mcap') or 0, r.get('react')
    if r['sym'] in watch:
        return '관심 종목', True
    if m >= BIG:
        return f'시총 {fmt_cap(m)}', True
    if m >= MID and mv is not None and abs(mv) >= MOVE:
        return f'시총 {fmt_cap(m)} · {r.get("react_kind")} {pct(mv)}', True
    if mv is None:
        return '주가 확인 불가', False
    if m < MID:
        return f'시총 ${MID / 1e9:.0f}B 미만', False
    return f'±{MOVE * 100:.0f}% 미달', False


def short_name(name: str) -> str:
    """'Chagee Holdings Limited' → 'Chagee', 'Rubrik, Inc.' → 'Rubrik'"""
    n = re.sub(r',?\s+(Inc\.?|Incorporated|Corp\.?|Corporation|Co\.?|Company|Ltd\.?|Limited|plc|PLC|N\.V\.|S\.A\.|AG|SE|L\.P\.|LP|Holdings?|Group|Class [A-C])\b\.?', '', name or '')
    n = re.sub(r',?\s+(Inc\.?|Ltd\.?|Limited|Holdings?|Corp\.?)\b\.?', '', n)
    return n.strip(' ,') or name


def am_date(now_et: datetime) -> date:
    """아침 실행이 다룰 미국 날짜: ET 16시 뒤면 오늘, 앞이면 어제 (맥이 늦게 깨도 같은 날을 본다)"""
    return now_et.date() if now_et.hour >= 16 else now_et.date() - timedelta(days=1)


def deliver(c, key, kind, d, sym, text, dry, meta=None):
    token, chat, on = tg_target()
    PREVIEW.mkdir(parents=True, exist_ok=True)
    (PREVIEW / f'{key.replace(":", "_")}.html').write_text(text, encoding='utf-8')
    if dry or not (token and chat and on):
        if not dry:
            print('  (US_TG_TOKEN·US_TG_CHAT·US_TG_ENABLED=1 이 다 있어야 보냄 — 미리보기만 남김)')
        print('─' * 60 + '\n' + re.sub(r'<[^>]+>', '', text) + '\n')
        return False
    tg_send(text, token, chat)
    mark(c, key, kind, d, sym, text, meta)
    print(f'  보냄: {key}')
    return True


def run(mode: str, d: date, dry: bool, force: bool, only=None, guard: bool = False) -> int:
    """guard: 수집·글쓰기 도중 맥이 잠들었으면 보내기 전에 Slept 를 낸다 (auto 가 깬 뒤 다시 부른다)"""
    m0 = marks()
    c = connect()
    okey = f'overview:{mode}:{d}'
    if was_sent(c, okey) and not force and not only:
        print(f'{okey} 이미 보냄 — 건너뜀 (--force 로 다시)')
        return 0
    rows = calendar(d)
    print(f'{d} ({WD[d.weekday()]}, ET) 나스닥 캘린더 {len(rows)}종목, 실행 {mode}')
    if only:
        rows = [r for r in rows if r['sym'] in only]
    if not rows:
        return 0
    watch = load_watch()
    pool = [r for r in rows if (r['mcap'] or 0) >= MINOR or r['sym'] in watch]
    if mode == 'pm':
        pool = [r for r in pool if r['time'] == 'pre' and ((r['mcap'] or 0) >= BIG or r['sym'] in watch)]
    moves = price_moves(pool, d)
    for r in pool:
        p = moves.get(r['sym'], {})
        r.update({'react': p.get('react'), 'react_kind': p.get('react_kind'), 'px': p, 'price_line': price_line(p, r['time'])})
        r['reason'], r['full'] = judge(r, watch)
        if only:
            r['full'] = True
    earlier = [r for r in pool if r['full'] and was_sent(c, f'full:{d}:{r["sym"]}') and not force]
    full = sorted([r for r in pool if r['full'] and r not in earlier], key=lambda r: -(r['mcap'] or 0))
    extra_full = full[MAX_FULL:]
    full = full[:MAX_FULL]
    sec = Sec()
    for r in full:
        print(f'· {r["sym"]} {r["time"]} {fmt_cap(r["mcap"])} 반응 {pct(r["react"])} — 수집')
        r['sa'] = sa_for(r['sym'], d)
        try:
            r['sec'] = sec.release(r['sym'], d)
        except Exception as e:  # noqa: BLE001
            print(f'  SEC {r["sym"]}: {e}')
            r['sec'] = None
        if not r['sa'].get('headline') and not r['sec']:
            r['full'], r['reason'] = False, '실적 자료 미확인(SA·SEC 없음)'
            continue
        try:
            r['sec_prev'] = sec.release(r['sym'], d, -120, -45, 30_000) if r['sec'] else None
        except Exception as e:  # noqa: BLE001
            print(f'  SEC 직전 분기 {r["sym"]}: {e}')
            r['sec_prev'] = None
        r['info'], r['est'], r['aligned'] = yf_extra(r['sym'], r['sa'].get('parsed'))
        ct = r['info'].pop('_close', None)
        if ct and ct[0].date() == d and ct[0].hour >= 16 and r['px'].get('prev'):
            r['px']['close'] = ct[1]
            react(r['px'], r['time'])
            r.update({'react': r['px'].get('react'), 'price_line': price_line(r['px'], r['time'])})
            r['reason'] = judge(r, watch)[0]
    full = [r for r in full if r['full']]
    if not full and mode == 'pm':
        print('밤: 보낼 장전 대형주 없음')
        return 0

    def work(r):
        try:
            return write_report(r, d)
        except Exception as e:  # noqa: BLE001
            print(f'  글 실패 {r["sym"]}: {e}')
            return fallback_report(r)
    with ThreadPoolExecutor(max_workers=3) as ex:
        for r, j in zip(full, ex.map(work, full)):
            r['written'] = j
    if guard and slept_since(m0):
        raise Slept(f'{mode} {d}')

    now = datetime.now(KST)
    if mode == 'pm':
        head = f'🌙 장전 실적 먼저 보기 ({now:%Y-%m-%d} {WD[now.weekday()]}, KST 밤) — {d:%m/%d}({WD[d.weekday()]}, ET) 장전 발표분'
    else:
        head = f'📬 해외 실적·컨콜 요약 ({now:%Y-%m-%d} {WD[now.weekday()]}, KST) — {d:%m/%d}({WD[d.weekday()]}, ET) 발표분'
    L = [head, '', '■ 결론']
    if len(full) == 1:
        L += [f'{i}) {x}' for i, x in enumerate(full[0]['written'].get('conclusion') or [], 1)]
    elif full:
        L += [f'{i}) {r["sym"]}: {r["written"].get("one_line", "")}' for i, r in enumerate(full, 1)]
    else:
        L.append(f'- 개별로 다룰 발표 없음 (시총 ${BIG / 1e9:.0f}B 이상·관심 종목·시총 ${MID / 1e9:.0f}B 이상이면서 ±{MOVE * 100:.0f}% 반응 기준)')
    if full:
        L += ['', f'■ 오늘 다룬 기업 ({len(full)})']
        for i, r in enumerate(full, 1):
            w = {'pre': '장전', 'post': '장후'}.get(r['time'], '시각 미기재')
            name = r['written'].get('name_short') or short_name(r['name'])
            why = (['관심 종목'] if r['reason'] == '관심 종목' else []) + [f'시총 {fmt_cap(r["mcap"])}', f'{r.get("react_kind") or "반응"} {pct(r.get("react"))}']
            L.append(f'{i}. {name} ({r["sym"]}) {r["written"].get("period_tag") or ""} – {w} ({", ".join(why)})')
    ref = []
    if mode == 'am' and not any((r['mcap'] or 0) >= BIG for r in pool):
        ref.append(f'- 시총 ${BIG / 1e9:.0f}B 이상 발표 없음 (나스닥 캘린더 기준)')
    for r in earlier:
        ref.append(f'- 앞서 보낸 {r["sym"]}: {r.get("react_kind") or "반응"} {pct(r.get("react"))}')
    if extra_full:
        ref.append('- 개수 제한으로 생략: ' + ', '.join(f'{r["sym"]}({fmt_cap(r["mcap"])}, {pct(r.get("react"))})' for r in extra_full))
    rest = sorted([r for r in pool if not r['full'] and r not in earlier], key=lambda r: -(r['mcap'] or 0))[:10]
    if rest:
        w = {'pre': '장전', 'post': '장후'}
        ref.append('- 제외: ' + ', '.join(f'{short_name(r["name"])}({r["sym"]}, {w.get(r["time"], "시각 미기재")}, 시총 {fmt_cap(r["mcap"])}, '
                                          f'{r.get("react_kind") or "반응"} {pct(r.get("react"))} — {r["reason"]})' for r in rest))
    if ref:
        L += ['', '■ 참고'] + ref
    L += ['', '출처: 나스닥 캘린더 · SA RSS(컨센=헤드라인 역산) · SEC 8-K/6-K · yfinance. 컨콜은 녹취록이 올라오면 따로 보냄']
    deliver(c, okey, 'overview', d, '', to_html('\n'.join(L)), dry or bool(only), {'n': len(full)})
    for r in full:
        meta = {'time': r['time'], 'name': r['written'].get('name_short') or r['name'], 'exchange': (r.get('info') or {}).get('exchange'),
                'period': r['written'].get('period_ko'), 'unknown': r['written'].get('unknown'), 'report': r['written'].get('report')}
        deliver(c, f'full:{d}:{r["sym"]}', 'full', d, r['sym'], report_message(r, d), dry, meta)
    return 0


# ───────────────────────── 컨콜 보강 (Motley Fool 녹취록) ─────────────────────────

FOOL_EX = {'NMS': 'nasdaq', 'NGM': 'nasdaq', 'NCM': 'nasdaq', 'NAS': 'nasdaq', 'NYQ': 'nyse', 'NYS': 'nyse', 'ASE': 'nysemkt', 'PCX': 'nysearca'}


def fool_transcript(sym: str, exch, d: date):
    """Fool 종목 쪽에서 d ~ d+CALL_DAYS 사이에 올라온 녹취록 주소"""
    tried = []
    for ex in [FOOL_EX.get(exch or ''), 'nasdaq', 'nyse']:
        if not ex or ex in tried:
            continue
        tried.append(ex)
        r = requests.get(f'https://www.fool.com/quote/{ex}/{sym.lower()}/', headers={'User-Agent': UA}, timeout=30)
        if r.status_code != 200:
            continue
        best = None
        for path in set(re.findall(r'/earnings/call-transcripts/(\d{4})/(\d{2})/(\d{2})/([a-z0-9-]+)', r.text)):
            y, m, dd, slug = path
            pd_ = date(int(y), int(m), int(dd))
            if d <= pd_ <= d + timedelta(days=CALL_DAYS) and f'-{sym.lower()}-' in f'-{slug}-':
                if not best or pd_ > best[0]:
                    best = (pd_, f'https://www.fool.com/earnings/call-transcripts/{y}/{m}/{dd}/{slug}/')
        return best[1] if best else None
    return None


def fool_text(url: str) -> str:
    r = requests.get(url, headers={'User-Agent': UA}, timeout=40)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, 'lxml')
    el = soup.select_one('div.article-body') or soup.select_one('article')
    return el.get_text('\n', strip=True) if el else ''


CALL_FMT = """text 칸의 양식:
■ 경영진 발언 핵심
- (3~5줄: 보도자료에 없던 새 설명·숫자 위주)
■ Q&A 핵심
- Q(증권사): 질문 요지 → A: 답 요지   (4~7개, 시장이 신경 쓴 질문 먼저)
■ 첫 글과 비교
- (첫 글의 🚨 모니터링 요인·긍정 포인트가 컨콜에서 풀렸는지·커졌는지. 근거 없으면 '언급 없음')
녹취록 문장을 길게 옮기지 말고 짧게 바꿔 말한다(직접 인용은 15단어 미만, 한 번까지)."""


def calls(dry: bool, force: bool) -> int:
    c = connect()
    cutoff = (date.today() - timedelta(days=CALL_DAYS)).isoformat()
    rows = c.execute("SELECT d, sym, meta FROM sent WHERE kind='full' AND d >= ? ORDER BY d", (cutoff,)).fetchall()
    for d_s, sym, meta_s in rows:
        key = f'call:{d_s}:{sym}'
        if was_sent(c, key) and not force:
            continue
        d, meta = date.fromisoformat(d_s), json.loads(meta_s or '{}')
        try:
            url = fool_transcript(sym, meta.get('exchange'), d)
        except requests.RequestException as e:
            print(f'  Fool {sym}: {e}')
            continue
        if not url:
            print(f'· {sym} {d_s}: 녹취록 아직 없음')
            continue
        text = fool_text(url)
        if len(text) < 3000:
            print(f'· {sym}: 녹취록 본문이 짧음({len(text)}자) — 건너뜀')
            continue
        prompt = (f'아래 첫 글(실적 발표 직후 보도자료로 쓴 것)과 컨콜 녹취록으로 {sym} 컨콜 보강 글을 쓴다.\n\n{CALL_FMT}\n\n'
                  'JSON 칸: text(위 양식의 글), one_line(한 줄 요지).\n\n'
                  f'첫 글:\n{meta.get("report") or "(없음)"}\n\n녹취록({url}):\n{text[:MAX_CALL]}')
        try:
            j = ask_claude(prompt)
        except Exception as e:  # noqa: BLE001
            print(f'  컨콜 글 실패 {sym}: {e}')
            continue
        when = {'pre': '장전', 'post': '장후'}.get(meta.get('time'), '')
        head = f'🎙 {meta.get("name") or sym} ({sym}) 컨콜 보강 — {d:%m/%d} {when} 발표분 {meta.get("period") or ""}'.strip()
        msg = to_html(f'{head}\n{j.get("one_line", "")}\n\n{j.get("text", "").strip()}') + f'\n\n🔗 <a href="{esc(url)}">녹취록(Motley Fool)</a>'
        deliver(c, key, 'call', d, sym, msg, dry, {'url': url})
    return 0


# ───────────────────────── 설정·진입 ─────────────────────────

def setup(test: bool) -> int:
    token = setting('US_TG_TOKEN')
    if not token:
        print(f'US_TG_TOKEN 이 비어 있다 — {ENV} 에 BotFather 가 준 @beomjun_US_Coporate_bot 토큰을 US_TG_TOKEN= 으로 넣는다')
        return 2
    me = tg_api(token, 'getMe')
    print(f'봇 확인: @{me["username"]} ({me["first_name"]})')
    chat = setting('US_TG_CHAT')
    if not chat:
        ups = tg_api(token, 'getUpdates')
        chats = [u.get('message', u.get('channel_post', u.get('my_chat_member', {}))).get('chat') for u in ups]
        chats = [x for x in chats if x]
        if not chats:
            print('대화를 못 찾았다 — 텔레그램에서 봇에게 /start 를 보낸 뒤 다시 실행')
            return 3
        x = chats[-1]
        set_env('US_TG_CHAT', str(x['id']))
        chat = str(x['id'])
        print(f'보낼 방: {x.get("type")} · {x.get("title") or x.get("first_name") or x.get("username") or ""} → .env US_TG_CHAT 에 적음')
    if not setting('US_TG_ENABLED'):
        set_env('US_TG_ENABLED', '1')
        print('.env US_TG_ENABLED=1 적음 (끄려면 0)')
    if test:
        tg_send(f'<b>[US Corporate]</b> 연결 확인 — {datetime.now(KST):%m/%d %H:%M}\n'
                '매일 07:40 전날 미국 실적 요약 + 회사별 글, 22:20 장전 대형주, 녹취록이 올라오면 컨콜 보강이 이 방으로 옵니다.', token, chat)
        print('확인 글을 보냈다')
    return 0


def auto(mode: str, dry: bool) -> int:
    """맥 예약 실행: 제대로 깨어 인터넷이 될 때까지 기다린 뒤 am/pm → calls. 도중에 잠들면 깬 뒤 한 번 다시"""
    try:
        for attempt in range(2):
            wait_awake('시작' if not attempt else '도중에 잠들었던 실행 다시')
            now_et = datetime.now(ET)
            if mode == 'pm' and now_et.hour >= 16:
                print('ET 16시 뒤라 장전 실행을 건너뜀 (아침 실행이 같은 날을 다룬다)')
                return 0
            d = am_date(now_et) if mode == 'am' else now_et.date()
            try:
                code = run(mode, d, dry, False, guard=not attempt)
                break
            except Slept as e:
                print(f'  {datetime.now(KST):%H:%M:%S} {e} 수집·글쓰기 도중 맥이 잠듦 — 보내지 않고 깬 뒤 다시')
        m = marks()
        calls(dry, False)
        if slept_since(m):
            print('  컨콜 보강 도중 맥이 잠듦 — 못 보낸 것은 다음 실행에서 다시 찾음')
        return code
    except Asleep as e:
        print(f'  {e} — 이번 실행 접음 (다음 예약에서 이어 받음)')
        return 1


def main() -> int:
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        return 2
    cmd, dry, force = a[0], '--dry' in a, '--force' in a
    d = date.fromisoformat(a[a.index('--date') + 1]) if '--date' in a else None
    only = set(a[a.index('--only') + 1].upper().split(',')) if '--only' in a else None
    now_et = datetime.now(ET)
    print(f'=== {datetime.now(KST):%Y-%m-%d %H:%M} KST ({now_et:%m/%d %H:%M} ET) us_earn {" ".join(a)}')
    if cmd == 'setup':
        return setup('--test' in a)
    if cmd == 'auto':
        token, chat, on = tg_target()
        if not (token and chat and on):
            print('봇 설정 전(US_TG_TOKEN·US_TG_CHAT·US_TG_ENABLED=1) — claude 를 부르지 않고 끝냄. python3 us_earn.py setup --test 부터')
            return 0
        mode = 'am' if datetime.now(KST).hour < 15 else 'pm'      # 예약 시각으로 정하고 나서 기다린다
        return auto(mode, dry)
    if cmd == 'am':
        code = run('am', d or am_date(now_et), dry, force, only)
        calls(dry, False)
        return code
    if cmd == 'pm':
        if not d and now_et.hour >= 16:
            print('ET 16시 뒤라 장전 실행을 건너뜀')
            return 0
        code = run('pm', d or now_et.date(), dry, force, only)
        calls(dry, False)
        return code
    if cmd == 'calls':
        return calls(dry, force)
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main())
