"""해외(미국) 실적·컨콜 자동 요약 → 텔레그램 @beomjun_US_Coporate_bot (2026-12-01, 계획 docs/us-earnings-bot-plan.md)

  python3 us_earn.py setup [--test]          봇 토큰 확인 + 봇에게 /start 보낸 1:1 방 번호를 .env US_TG_CHAT 에 적음
  python3 us_earn.py auto                    맥 예약이 부른다(launchd/com.kimbob.beomdashboard.usearn.plist): 15시 전 am, 뒤 pm. 둘 다 끝에 calls
  python3 us_earn.py am [--date 2026-11-30] [--only RBRK,CHA] [--dry] [--force]
                                             전날(미국 날짜) 장전·장후 발표분 → 요약 한 통 + 고른 회사마다 한 통
  python3 us_earn.py pm [--date ...] [--dry] [--force]
                                             그날 장전 발표 대형주(시총 $50B 이상·관심 종목)만 먼저
  python3 us_earn.py calls [--dry] [--force] 빠진 발표를 Fool 녹취록으로 되짚고, 녹취록이 새로 올라온 곳에 '컨콜 보강'
  python3 us_earn.py catchup [--dry]          맥 로그인 때: 꺼져 있던 동안 건너뛴 아침 요약(최근 4일)·장전·발표 예정을 따라잡음 (2026-12-07)
  python3 us_earn.py upcoming [--date ...] [--dry] [--force]  18:00 그날(미국) 발표 예정 — 오늘 밤 장전·내일 새벽 장후 (2026-12-03)
  python3 us_earn.py weekly [--date ...] [--dry] [--force]  토 10:00 지난주 복기 + 다음 주 일정 두 통 (us_earn_weekly.py, 2026-12-14)

  --dry: 보내지 않고 화면과 logs/us_earn_preview/ 에만 남긴다. --force: 이미 보낸 것도 다시 만든다.

출처: 일정은 StockAnalysis + 야후, 빠진 곳은 SEC 8-K(2.02)와 Fool 녹취록 사이트맵으로 채움 · SA 종목 RSS(공개 피드 제목만 — 실제치 vs 컨센 한 줄) ·
     SEC 8-K item 2.02 / 6-K 의 EX-99 보도자료 · yfinance(시간외·장전 5분봉, 애널 추정) · Motley Fool 녹취록(3~4일 늦음).
     나스닥 캘린더는 2026-12-24 에 뺐다(12/18 부터 스크립트 요청을 막음). beat/miss 판정은 SA 한 줄로 통일.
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
UPCOMING_MIN = 1e9           # 18시 발표 예정 알림: 이 시총 이상이면 전부 한 줄씩 (2026-12-03 사용자 요청 $10B → $1B)
MAX_FULL = 10                 # 한 번에 개별 글 최대 수 (시총 순)
MAX_DOC = 90_000              # 보도자료 본문 글자 수 상한 (claude 입력)
MAX_CALL = 120_000            # 녹취록 글자 수 상한
CALL_DAYS = 10                # 보낸 뒤 며칠까지 녹취록을 찾나
WD = '월화수목금토일'
TG_LIMIT = 3900

# 맥이 잠들어 있으면 기다린다 (2026-12-02, daily.py 와 같은 방식). 덮개 닫힌 맥은 몇 초짜리 DarkWake 로만 깨는데
# launchd 는 그때 auto 를 불렀고, 12-01 22:20 실행은 나스닥 DNS 에서, 12-02 07:41 실행은 SEC·claude·텔레그램이 모두 DNS 로 실패했다.
NET_HOSTS = ('api.telegram.org', 'stockanalysis.com', 'www.sec.gov')   # 하나라도 이름이 풀리고 붙으면 인터넷 됨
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
        return '-'
    if v >= 1e12:
        return f'${v / 1e12:.2f}T'
    if v >= 1e9:
        return f'${v / 1e9:.1f}B'
    return f'${v / 1e6:.0f}M'


def pct(v, nd=1) -> str:
    return '-' if v is None else f'{v * 100:+.{nd}f}%'


def esc(s: str) -> str:
    return html.escape(s, quote=False)


def connect():
    DB.parent.mkdir(exist_ok=True)
    c = sqlite3.connect(DB)
    c.execute('CREATE TABLE IF NOT EXISTS sent (key TEXT PRIMARY KEY, kind TEXT, d TEXT, sym TEXT, at TEXT, body TEXT, meta TEXT)')
    # 발표 전 스냅샷 (18시 upcoming 이 찍는다): 섹터·주가·분기 EPS(GAAP·조정)·Trailing PER. 발표 뒤 멀티플 변화의 '전' 값
    c.execute('CREATE TABLE IF NOT EXISTS pre (d TEXT, sym TEXT, at TEXT, data TEXT, PRIMARY KEY (d, sym))')
    # 그날 실적 일정 (18시 upcoming, 실적 글 실행이 적는다): 발표가 지나면 장전/장후가 지워져(na) 주간 정리본에서 쓸 수 없다
    c.execute('CREATE TABLE IF NOT EXISTS cal (d TEXT, sym TEXT, at TEXT, data TEXT, PRIMARY KEY (d, sym))')
    return c


def save_cal(c, d: date, rows: list, src: str | None = None) -> None:
    """장전/장후가 적힌 줄을 시각이 지워진(na) 줄로 덮지 않는다. src 는 줄에 적힌 원천이 먼저, at 은 받은 시각"""
    old = load_cal(c, d)
    at = datetime.now(KST).isoformat(timespec='minutes')
    new = [r for r in rows if r['time'] in ('pre', 'post') or r['sym'] not in old]
    c.executemany('INSERT OR REPLACE INTO cal VALUES (?,?,?,?)', [(str(d), r['sym'], at, json.dumps(
        {**{k: r.get(k) for k in ('sym', 'name', 'time', 'mcap', 'fq')}, **({'src': r.get('src') or src} if r.get('src') or src else {})}, ensure_ascii=False))
        for r in new])
    c.commit()


def load_cal(c, d: date) -> dict:
    return {s: json.loads(x) for s, x in c.execute('SELECT sym, data FROM cal WHERE d=?', (str(d),))}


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
    try:
        if WATCH_FILE.exists():
            out |= {t.strip().upper() for t in json.loads(WATCH_FILE.read_text(encoding='utf-8')).get('tickers', []) if t.strip()}
    except Exception as e:  # noqa: BLE001
        print(f'관심 종목(us_earn_watch) 못 읽음: {e}')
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
    # 조각마다 최대 3회. 연결 실패는 깰 때까지 기다렸다 다시, 429는 retry_after만큼(최대 30초), 5xx는 짧게 쉬고 다시.
    # 4xx(잘못된 글 등)는 다시 보내도 같으니 바로 실패로 낸다. 호출 쪽이 실패를 기록하고 다음 실행에서 같은 키로 다시 시도한다
    for part in chunks(text):
        waited = False
        for attempt in range(3):
            try:
                r = requests.post(f'https://api.telegram.org/bot{token}/sendMessage',
                                  data={'chat_id': chat, 'text': part, 'parse_mode': 'HTML', 'disable_web_page_preview': 'true'},
                                  timeout=(5, 20))
            except (requests.ConnectionError, requests.Timeout) as e:
                if attempt == 2:                 # requests 예외 글에는 토큰이 든 주소가 들어 있어 그대로 올리지 않는다
                    raise RuntimeError(f'텔레그램 연결 실패 ({type(e).__name__})') from None
                if not waited:                   # 다 만든 글을 네트워크 때문에 버리지 않게, 깰 때까지 기다렸다 다시
                    wait_awake('텔레그램 전송')
                    waited = True
                else:
                    time.sleep(3)
                continue
            try:
                j = r.json()
            except ValueError:
                j = {}
            if r.status_code == 200 and j.get('ok'):
                break
            if attempt < 2 and (r.status_code == 429 or r.status_code >= 500):
                delay = min(30, ((j.get('parameters') or {}).get('retry_after') or 3)) if r.status_code == 429 else 3 * (attempt + 1)
                print(f'  텔레그램 HTTP {r.status_code}, {delay}초 뒤 다시 시도 ({attempt + 1}/3)')
                time.sleep(delay)
                continue
            raise RuntimeError(f'텔레그램 전송 실패 HTTP {r.status_code}: {r.text[:200]}')
        time.sleep(0.4)


def tg_api(token: str, method: str, **params) -> dict:
    try:
        r = requests.get(f'https://api.telegram.org/bot{token}/{method}', params=params, timeout=20)
    except requests.RequestException as e:
        raise RuntimeError(f'텔레그램 {method} 연결 실패 ({type(e).__name__})') from None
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

CAL_TRIES = 3                # 일정 원천마다 시도 횟수
CAL_TIMEOUT = (5, 15)        # 연결, 읽기 시간 제한(초)
CAL_WAIT = (3, 10)           # 재시도 사이 대기(초)
YAHOO_MIN = 1e9              # 야후 일정에서 받을 최소 시총 (이보다 작은 곳은 StockAnalysis 것만)
SRC_NAME = {'stockanalysis': 'StockAnalysis', 'yahoo': '야후', 'sec': 'SEC 실적 공시', 'fool': 'Fool 녹취록', 'nasdaq': '나스닥'}
# 2026-12-24: 나스닥은 12/18 부터 스크립트 요청에 응답하지 않아 뺐다(브라우저만 됨, 우회하지 않는다).
# StockAnalysis 와 야후를 합치고, 아침 실행은 SEC 8-K(2.02)로, 컨콜은 Fool 사이트맵으로 빠진 곳을 채운다.
# 아래는 한 번의 실행 안에서만 기억한다
_SA = None                   # StockAnalysis (응답, 예외). 여러 주를 한 번에 준다
_YAHOO = {}                  # {날짜: 줄 목록 또는 예외}
_FOOL = {}                   # {(해, 달): [(티커, 올라온 날, 주소, 회사 이름)]}
_CAL_GOT = {}                # {날짜: 받은 원천 이름들}


def reset_calendar() -> None:
    global _SA
    _SA = None
    for x in (_YAHOO, _FOOL, _CAL_GOT):
        x.clear()


def _get_retry(url: str, parse, what: str, **kw):
    """시간 초과, 연결 실패, 429, 5xx, 깨진 본문은 최대 CAL_TRIES 번, 그 밖의 4xx 는 바로 예외"""
    last = None
    for i in range(CAL_TRIES):
        if i:
            time.sleep(CAL_WAIT[min(i, len(CAL_WAIT)) - 1])
        try:
            r = requests.get(url, timeout=CAL_TIMEOUT, **kw)
            r.raise_for_status()
            return parse(r)
        except (requests.Timeout, requests.ConnectionError, ValueError) as e:
            last = e
            print(f'  {what} 시도 {i + 1}/{CAL_TRIES} 실패: {type(e).__name__}')
        except requests.HTTPError as e:
            last = e
            code = e.response.status_code if e.response is not None else None
            print(f'  {what} 시도 {i + 1}/{CAL_TRIES} 실패: HTTP {code}')
            if code != 429 and not (code and code >= 500):
                break
    raise last


def _sa_days() -> dict:
    """{날짜 글자: [줄]}. 한 번의 실행에서 한 번만 받고 실패도 기억한다"""
    global _SA
    if _SA is None:
        try:
            data = _get_retry('https://stockanalysis.com/_api/endpoints/earnings-calendar', lambda r: r.json(), 'StockAnalysis 일정',
                              headers={'User-Agent': UA, 'Accept': 'application/json'})
            _SA = ({day['date']: day.get('symbols') or [] for w in (data.get('data') or {}).get('weeks') or []
                    for day in w.get('days') or [] if day.get('date')}, None)
        except Exception as e:  # noqa: BLE001
            _SA = (None, e)
    if _SA[1]:
        raise _SA[1]
    return _SA[0]


def _sa_rows(d: date) -> list:
    """StockAnalysis 하루치. 날짜는 있고 종목이 없으면 0건, 날짜 자체가 없으면 확인 못 한 것이라 예외"""
    days = _sa_days()
    if d.isoformat() not in days:
        raise LookupError(f'응답에 {d} 날짜가 없음')
    return [{'sym': (x.get('s') or '').strip().upper(), 'name': (x.get('n') or '').strip(),
             'time': {'bmo': 'pre', 'amc': 'post'}.get(x.get('t'), 'na'), 'mcap': x.get('m'), 'fq': None, 'src': 'stockanalysis'}
            for x in days[d.isoformat()] if (x.get('s') or '').strip()]


def et_slot(t: datetime) -> str:
    """발표 시각(ET) → 장전 pre, 장후 post, 장중 na"""
    return 'pre' if (t.hour, t.minute) < (9, 30) else 'post' if t.hour >= 16 else 'na'


def _yahoo_fetch(d: date) -> list:
    """야후 실적 일정 하루치 (시총 YAHOO_MIN 이상, 시총 순). 끝 날짜는 그날을 포함하지 않는다"""
    import yfinance as yf
    out, cal = [], yf.Calendars(start=d.isoformat(), end=(d + timedelta(days=1)).isoformat())
    for off in range(0, 500, 100):
        df = cal.get_earnings_calendar(market_cap=YAHOO_MIN, filter_most_active=False, limit=100, offset=off)
        if df is None:
            raise RuntimeError('야후 일정 응답 없음')
        for sym, x in df.iterrows():
            t = x['Event Start Date']
            if t != t:
                continue
            t = t.to_pydatetime().astimezone(ET)
            if t.date() != d or re.fullmatch(r'[A-Z]{4}[FY]', str(sym)):      # 장외 외국 주식(PMCGF 등)은 다루지 않는다
                continue
            m = x['Marketcap']
            out.append({'sym': re.sub(r'-([A-Z])$', r'.\1', str(sym).upper()), 'name': str(x['Company'] or sym),
                        'time': {'BMO': 'pre', 'AMC': 'post'}.get(x['Timing']) or et_slot(t),
                        'mcap': float(m) if m == m and m is not None else None, 'fq': None, 'src': 'yahoo'})
        if len(df) < 100:
            break
    return out


def _yahoo_rows(d: date) -> list:
    if d not in _YAHOO:
        for i in range(2):
            try:
                _YAHOO[d] = _yahoo_fetch(d)
                break
            except Exception as e:  # noqa: BLE001
                _YAHOO[d] = e
                if not i:
                    time.sleep(CAL_WAIT[0])
    if isinstance(_YAHOO[d], Exception):
        raise _YAHOO[d]
    return _YAHOO[d]


def merge_rows(sa: list, yahoo: list, sa_days: dict, d: date) -> list:
    """StockAnalysis 가 기준. 시각이 비면 야후로 채우고, 야후에만 있는 곳을 더한다.
    StockAnalysis 가 앞뒤 2주 안 다른 날로 적은 종목은 야후 날짜가 추정치일 수 있어 더하지 않는다"""
    out = {r['sym']: dict(r) for r in sa}
    near = {(x.get('s') or '').strip().upper() for k, v in sa_days.items()
            if k != d.isoformat() and abs((date.fromisoformat(k) - d).days) <= 14 for x in v}
    for r in yahoo:
        o = out.get(r['sym'])
        if o:
            if o['time'] == 'na':
                o['time'] = r['time']
            o['mcap'] = o.get('mcap') or r['mcap']
        elif r['sym'] not in near:
            out[r['sym']] = dict(r)
    return list(out.values())


def calendar_rows(d: date, c=None):
    """(rows, 상태). None = 두 원천을 모두 확인(0건이면 정말 없음), 'cached' = 둘 다 실패해 저장해 둔 일정,
    'partial' = 한 원천만 받음, 'empty' = 한 원천만 받았는데 0건, 'failed' = 아무것도 없음"""
    got, sa, ya, days = [], [], [], {}
    try:
        sa, days = _sa_rows(d), _sa_days()
        got.append('stockanalysis')
    except Exception as e:  # noqa: BLE001
        print(f'  StockAnalysis {d} 실패: {type(e).__name__}: {e}')
    try:
        ya = _yahoo_rows(d)
        got.append('yahoo')
    except Exception as e:  # noqa: BLE001
        print(f'  야후 일정 {d} 실패: {type(e).__name__}: {e}')
    _CAL_GOT[d] = got
    rows = merge_rows(sa, ya, days, d)
    if len(got) == 2:
        return rows, None
    if c is not None:                                  # 한쪽만 받았으면 앞서 저장한 일정과 합쳐 빠짐을 줄인다
        have = {r['sym'] for r in rows}
        saved = [r for s, r in load_cal(c, d).items() if s not in have]
        if saved and not got:
            print(f'  저장해 둔 {d} 일정 {len(saved)}종목으로 진행 ({cal_origin(c, d)})')
            return saved, 'cached'
        rows += saved
    if not got:
        return [], 'failed'
    return rows, 'partial' if rows else 'empty'


def stamp(at) -> str:
    """받은 시각 표기. datetime 또는 isoformat 문자열"""
    at = datetime.fromisoformat(at) if isinstance(at, str) else at
    return f'{at.astimezone(KST):%m/%d %H:%M} KST'


def cal_origin(c, d: date) -> str:
    """저장해 둔 일정의 원래 출처와 받은 시각. 출처를 남기기 전에 저장한 줄은 '출처 기록 없음'"""
    last = {}
    for at, data in c.execute('SELECT at, data FROM cal WHERE d=?', (str(d),)):
        src = json.loads(data).get('src')
        last[src] = max(at, last.get(src, ''))
    return ', '.join(f'{SRC_NAME[s]} {stamp(at)} 받음' if s in SRC_NAME else f'출처 기록 없음, {stamp(at)} 저장'
                     for s, at in sorted(last.items(), key=lambda x: str(x[0])))


def cal_note(c, d: date, state) -> str:
    """글에 붙이는 출처 안내. 두 원천을 모두 확인했으면 붙이지 않는다"""
    if state == 'cached':
        return f'⚠️ 새 일정을 받지 못해 저장해 둔 일정({cal_origin(c, d)})으로 만들었습니다. 빠진 종목이 있을 수 있습니다.'
    if state == 'partial':
        return f'⚠️ {", ".join(SRC_NAME[x] for x in _CAL_GOT.get(d) or [])} 일정만 받아 만들었습니다. 빠진 종목이 있을 수 있습니다.'
    return ''


def base_sym(sym: str) -> str:
    """HEI.A → HEI, LEN.B → LEN"""
    return re.sub(r'[.\-][A-Z]$', '', sym)


def one_per_company(rows: list, watch: set) -> list:
    """같은 회사의 다른 주식 종류(HEI, HEI.A)는 하나만. 관심 종목, 접미사 없는 쪽 순"""
    best = {}
    for r in rows:
        k = base_sym(r['sym'])
        rank = (r['sym'] not in watch, r['sym'] != k)
        if k not in best or rank < best[k][0]:
            best[k] = (rank, r)
    keep = {id(r) for _, r in best.values()}
    return [r for r in rows if id(r) in keep]


def market_caps(syms: list) -> dict:
    """{티커: 시총}. StockAnalysis 일정에 있으면 그 값, 없으면 야후"""
    caps = {}
    try:
        caps = {(x.get('s') or '').upper(): x.get('m') for v in _sa_days().values() for x in v if x.get('m')}
    except Exception:  # noqa: BLE001
        pass

    def one(s):
        if caps.get(s):
            return s, caps[s]
        try:
            import yfinance as yf
            return s, yf.Ticker(ysym(s)).fast_info['marketCap']
        except Exception:  # noqa: BLE001
            return s, None
    with ThreadPoolExecutor(max_workers=6) as ex:
        return dict(ex.map(one, syms))


def sec_rows(d: date, have: set, watch: set) -> list:
    """그날 실적 공시(8-K item 2.02)를 냈는데 일정에 없는 곳. 시총 MINOR 이상과 관심 종목만"""
    ua = {'User-Agent': setting('SEC_USER_AGENT') or 'beoms-dashboard research script'}
    found, n = {}, 0
    for _ in range(20):
        j = _get_retry('https://efts.sec.gov/LATEST/search-index', lambda r: r.json(), 'SEC 공시 목록', headers=ua,
                       params={'forms': '8-K', 'startdt': str(d), 'enddt': str(d), 'from': n})['hits']
        hits = j.get('hits') or []
        n += len(hits)
        for h in hits:
            x = h.get('_source') or {}
            if '2.02' not in (x.get('items') or []):
                continue
            m = re.match(r'(.*?)\s*\(([A-Z][A-Z0-9.\-]*(?:,\s*[A-Z0-9.\-]+)*)\)\s+\(CIK', (x.get('display_names') or [''])[0])
            if m:
                syms = [re.sub(r'-([A-Z])$', r'.\1', t.strip()) for t in m[2].split(',')]
                if not {base_sym(t) for t in syms} & have:
                    found[syms[0]] = m[1].strip()
        if not hits or n >= j['total']['value']:
            break
        time.sleep(0.2)
    caps = market_caps(list(found))
    return [{'sym': s, 'name': nm, 'time': 'na', 'mcap': caps.get(s), 'fq': None, 'src': 'sec'} for s, nm in found.items()
            if (caps.get(s) or 0) >= MINOR or s in watch]


def guess_fq(snap: dict | None, d: date):
    """이번에 발표한 분기 말 'Nov/2026'. 야후의 마지막 분기가 발표일에서 92일 안이면 이미 이번 분기, 더 오래됐으면 다음 분기"""
    ends = [a for k in ('gaap_q', 'adj_q') for a, _ in (snap or {}).get(k) or []]
    if not ends:
        return None
    x = date.fromisoformat(max(ends))
    if x.day <= 7:                                     # 52주 회계(12/3 마감 등)는 앞 달 말로 본다
        x = x.replace(day=1) - timedelta(days=1)
    x = add_months(x, 0)
    if (d - x).days > 92:
        x = add_months(x, 3)
    return x.strftime('%b/%Y') if 0 <= (d - x).days <= 92 else None


def cal_fail_notice(c, key: str, d: date, dry: bool) -> None:
    """캘린더를 못 받고 저장값도 없을 때 한 번만 알린다. 알림 키와 본문 키가 달라 다음 실행에서 본문을 다시 시도한다"""
    if was_sent(c, key) and not dry:
        print(f'{key} 실패 알림 이미 보냄')
        return
    text = (f'<b>⚠️ 미국 실적 수집 실패 | {d:%m/%d}({WD[d.weekday()]}) 발표분</b>\n'
            'StockAnalysis 와 야후 일정을 모두 받지 못했고 저장해 둔 일정도 없어 이번 실행은 건너뜁니다. '
            '다음 예약 실행에서 다시 시도합니다.')
    try:
        deliver(c, key, 'fail', d, '', text, dry)
    except Exception as e:  # noqa: BLE001
        print(f'  실패 알림도 못 보냄: {e}')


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
    try:
        daily = yf.download(tick, start=d - timedelta(days=10), end=d + timedelta(days=3), interval='1d', auto_adjust=False,
                            progress=False, group_by='ticker', threads=True)
    except Exception as e:  # noqa: BLE001
        print(f'  yfinance 일봉 실패, 반응 없이 진행: {e}')
        daily = None
    intra = None
    if (date.today() - d).days < 55:
        try:
            intra = yf.download(tick, start=d - timedelta(days=1), end=d + timedelta(days=2), interval='5m', prepost=True,
                                auto_adjust=False, progress=False, group_by='ticker', threads=True)
        except Exception as e:  # noqa: BLE001
            print(f'  yfinance 5분봉 실패, 일봉만으로 진행: {e}')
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
    r = None
    for attempt in range(3):
        try:
            r = requests.get(f'https://seekingalpha.com/api/sa/combined/{sym}.xml', headers={'User-Agent': UA}, timeout=(5, 15))
        except requests.RequestException as e:
            print(f'  SA {sym} 시도 {attempt + 1}/3: {type(e).__name__}')
            r = None
            if attempt < 2:
                time.sleep(3)
            continue
        if r.status_code == 200:
            break
        print(f'  SA {sym}: HTTP {r.status_code}')
        if not (r.status_code == 429 or r.status_code >= 500) or attempt == 2:
            return []
        time.sleep(3)
    if r is None:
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
        last = None
        for attempt in range(3):
            time.sleep(0.15)                 # SEC 초당 10회 제한
            try:
                r = self.s.get(url, timeout=(5, 30), **kw)
                if r.status_code == 429 or r.status_code >= 500:
                    raise requests.HTTPError(f'HTTP {r.status_code}', response=r)
                r.raise_for_status()
                return r
            except (requests.Timeout, requests.ConnectionError) as e:
                last = e
            except requests.HTTPError as e:
                last = e
                code = e.response.status_code if e.response is not None else None
                if code != 429 and not (code and code >= 500):
                    raise
            if attempt < 2:
                time.sleep(3 * (attempt + 1))
        raise last

    def cik(self, sym: str):
        if self._map is None:
            f = CACHE / 'sec_tickers.json'
            if not f.exists() or time.time() - f.stat().st_mtime > 86400:
                CACHE.mkdir(exist_ok=True)
                try:
                    f.write_text(self.get('https://www.sec.gov/files/company_tickers.json').text, encoding='utf-8')
                except Exception as e:  # noqa: BLE001
                    if not f.exists():
                        raise
                    print(f'  SEC 종목표 갱신 실패, 저장해 둔 표로 진행: {e}')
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

STYLE = """너는 한국어로 미국 상장사 실적을 텔레그램용으로 짧게 정리하는 애널리스트다.
규칙
1) 숫자는 DATA 에 있는 것만 쓴다. 차이·성장률·마진처럼 DATA 숫자로 직접 계산한 값만 더할 수 있고, 그 값 옆에 (계산치)를 붙인다 (화면에선 코드가 지운다).
2) 원인·해석·전망은 보도자료(press_release)·SA 제목·녹취록 같은 DATA 에 근거가 있을 때만 쓴다. 근거가 없으면 그 줄을 아예 쓰지 않는다.
   '확인 불가', '자료상', '확인되지 않음', '알 수 없음' 같은 말은 쓰지 않는다. 'DATA' 라는 말도 쓰지 않는다.
   애널리스트 조사·외부 뉴스·업계 상식으로 이유를 지어내지 않는다.
   직전 분기 보도자료가 있으면 핵심 KPI 증가율을 직전 분기와 비교한다 — 시장 반응의 근거 후보로 가장 먼저 본다.
3) 문체: 명사형으로 끝나는 아주 짧은 줄('~로 둔화', '~ 상향'). 한 줄에 사실 하나. 마크다운 기호(**, #, ```)는 쓰지 않는다. 금액 $M 기본, 큰 회사는 $B.
4) 응답은 JSON 객체 하나만. 앞뒤 설명 없이."""

REPORT_FMT = """JSON 칸 (칸마다 줄 수 상한을 지킨다. 쓸 게 없으면 빈 배열):
- name_short: 회사 짧은 영문 이름 (예: MongoDB)
- period_ko: 예 'FY27 3분기' / period_tag: 예 'FQ3\'27'
- gaap_eps: 이번 분기 GAAP 희석 주당순이익 숫자 하나 (적자면 음수, 보도자료에 없으면 null)
- tagline: 요약 글에 들어갈 한 줄, 40자 안팎 (결과 + 주가 반응을 설명할 근거. 예: '연간 상향에도 성장·수주·고객 순증 감속')
- headline: 2줄 이내 (줄바꿈 \\n). 1줄 = 컨센 대비 결과·가이던스, 2줄 = 시장 반응과 그 근거
- kpis: 핵심 성장 지표 4~7개. [{"name": "Atlas 매출", "now": "+29%", "prev": "+29%", "dir": "up|down|flat|null"}]
        now = 이번 분기 YoY (또는 수치), prev = 직전 분기 같은 지표 (없으면 null), dir = 직전 분기 대비 가속 up / 둔화 down / 비슷 flat
- guide: 회사가 이번에 준 가이던스 숫자 (매출·EPS 우선, 최대 6개).
        [{"label": "4Q", "span": "q|y", "metric": "rev|eps|other", "name": "매출", "period_end": "2027-01", "low": 814, "high": 819, "unit": "M|B|$|%", "cur": "$",
          "prior_low": null, "prior_high": null, "note": "YoY +17~18%"}]
        span = 분기 가이던스 q / 연간 가이던스 y. period_end = 그 가이던스 기간이 끝나는 해-월.
        metric: rev 는 '전사 총매출' 가이던스일 때만, eps 는 '주당순이익' 가이던스일 때만 (컨센과 바로 비교한다). 제품 매출·사업부 매출·마진 등은 other. rev 는 unit M(백만)·B(십억), eps 는 unit $.
        cur = 보도자료의 통화 기호($, €, £, C$, RMB). 금액이 아니면(생산량, 대수, %) null 로 두고 unit 에 단위(lb, 톤, 대)를, low/high 에 줄이지 않은 수를 적는다. 이전 가이던스가 보도자료에 있으면 prior_low/high
- margin: 마진·현금 2~3줄 (예: '영업이익률 20.6% (전년 19.6%, 직전 분기 24%)')
- segments: 사업부·제품군 한 줄씩 최대 5개 (예: '데이터센터 $2,650M · 비중 84% · +75% (직전 +46%)'). 사업부가 하나면 배포 형태·제품 구분으로
- good: 좋았던 점 3~4줄, watch: 볼 것 3~4줄 — '짧은 태그: 내용' 꼴 (예: '수주 감속: cRPO +73% → +52%')
- product: 제품·M&A 0~2줄"""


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
        'ticker': r['sym'], 'name_listed': r['name'], 'report_date_et': d.isoformat(), 'when': when,
        'market_cap_before': fmt_cap(r.get('mcap')), 'fiscal_quarter_ending': r.get('fq'),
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
    prompt = (f'아래 DATA 로 {r["sym"]} 실적 글 재료를 JSON 으로 만든다. 컨센 대비·PER·주가 칸은 코드가 따로 만드니 쓰지 않는다.\n\n{REPORT_FMT}\n\n'
              f'DATA:\n{json.dumps(data, ensure_ascii=False, indent=1)}')
    cache = PREVIEW / f'claude_v2_{d}_{r["sym"]}.json'                # v2 = 12-03 칸 나눈 양식
    if setting('US_EARN_REUSE') == '1' and cache.exists():          # 양식만 고칠 때 claude 를 다시 부르지 않는다
        j = json.loads(cache.read_text(encoding='utf-8'))
        print(f'  글 {r["sym"]}: 저장해 둔 claude 글 다시 씀')
    else:
        t0 = time.time()
        j = ask_claude(prompt)
        print(f'  글 {r["sym"]}: claude {time.time() - t0:.0f}초')
        PREVIEW.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(j, ensure_ascii=False, indent=1), encoding='utf-8')
    j['report'] = report_text(j)                                     # 컨콜 보강 글이 '첫 글'로 읽는 평문
    j['unknown'] = unknown_numbers(j['report'], json.dumps(data, ensure_ascii=False))
    if j['unknown']:
        print(f'  ⚠ {r["sym"]} 자료에서 못 찾은 숫자 {len(j["unknown"])}개: {j["unknown"][:10]}')
    return j


VAGUE = re.compile(r'확인\s*불가|확인되지|확인 안|알 수 없|미확인|자료상|보도자료상 언급 없음|언급 없음')
DIR = {'up': '↑', 'down': '↓', 'flat': '→'}


def clean(x) -> str:
    """claude 줄 → 화면용: '(계산치)' 표시는 지우고, 모호한 말이 든 줄은 버린다"""
    if not isinstance(x, str):
        return ''
    x = re.sub(r'\s*\(계산치\)|,?\s*계산치', '', x).strip(' \u2022\u00b7').rstrip(' -')
    x = re.sub(r'^-+(?![\d.$€£¥])\s*', '', x)          # 글머리 '- ' 만 떼고 '-19%', '-$67M' 의 마이너스는 남긴다 (12/07~10 LULU, TOL 등에서 부호가 빠짐)
    return '' if not x or VAGUE.search(x) else x


def lines_of(j: dict, k: str, cap: int) -> list:
    v = j.get(k) or []
    if isinstance(v, str):
        v = v.split('\n')
    return [y for y in (clean(x) for x in v) if y][:cap]


def kpi_lines(j: dict) -> list:
    out = []
    for k in (j.get('kpis') or [])[:7]:
        if not isinstance(k, dict) or not clean(k.get('name')) or not clean(str(k.get('now') or '')):
            continue
        prev = clean(str(k.get('prev') or ''))
        out.append(f'{clean(k["name"])}  {clean(str(k["now"]))}' + (f' ({prev})' if prev else '') + (f' {DIR[k["dir"]]}' if k.get('dir') in DIR else ''))
    return out


def guide_cur(g: dict) -> str:
    """가이던스 통화 기호. 금액이 아니면(생산량, 대수) 빈 문자열. 예전 글에는 cur 칸이 없어 note, 이름에서 읽는다"""
    if 'cur' in g:
        return str(g['cur'] or '')
    t = f'{g.get("name") or ""} {g.get("note") or ""}'
    if g.get('metric') not in ('rev', 'eps') and re.search(r'생산|출하량|판매량|물량|대수|\d\s*(?:lb|톤|대|건|명)\b', t):
        return ''
    m = re.search(r'(€|£|¥|C\$|RMB)\s*기준', t)
    return m.group(1) if m else '$'


def guide_lines(j: dict) -> list:
    out = []
    for g in (j.get('guide') or [])[:6]:
        if not isinstance(g, dict) or g.get('low') is None:
            continue
        unit, cur = str(g.get('unit') or ''), guide_cur(g)
        if not cur and unit in ('M', 'B') and re.search('백만|십억', str(g.get('name') or '')):
            unit = ''                                             # 이름에 이미 단위가 있다: '생산량(백만lb)'
        def f(v):
            v = float(v)
            if unit == '%':
                return f'{v:g}%'
            if unit == '$' or (g.get('metric') == 'eps' and cur):
                return money_eps(v).replace('$', cur or '$')
            if cur and unit in ('M', 'B'):
                return f'{"-" if v < 0 else ""}{cur}{abs(v):,.{0 if abs(v) >= 100 else 1}f}{unit}'
            return f'{v:,.10g}{unit}'
        try:
            rng = f(g['low']) if g.get('high') in (None, g['low']) else f'{f(g["low"])}~{f(g["high"]).removeprefix(cur or "$")}'
            line = f'{clean(g.get("label") or "")} {clean(g.get("name") or "")}  {rng}'.strip()
            if g.get('prior_low') is not None:
                pr = f(g['prior_low']) if g.get('prior_high') in (None, g['prior_low']) else f'{f(g["prior_low"])}~{f(g["prior_high"]).removeprefix(cur or "$")}'
                line += f' (기존 {pr})'
        except (TypeError, ValueError):
            continue
        note = clean(g.get('note') or '')
        out.append(line + (f' · {note}' if note else ''))
    return out


def report_text(j: dict) -> str:
    """claude 재료 → 평문 (컨콜 보강의 '첫 글', 숫자 점검용)"""
    parts = [clean(x) for x in str(j.get('headline') or '').split('\n')] + kpi_lines(j) + guide_lines(j)
    for k, cap in (('margin', 3), ('segments', 5), ('good', 4), ('watch', 4), ('product', 2)):
        parts += lines_of(j, k, cap)
    return '\n'.join(x for x in parts if x)


def fallback_report(r: dict) -> dict:
    sa = r.get('sa') or {}
    j = {'name_short': short_name(r['name']), 'period_ko': '', 'period_tag': '', 'tagline': sa.get('headline') or '글 자동 작성 실패',
         'headline': '글 자동 작성 실패 — 숫자 칸만 보냄'}
    j['report'] = report_text(j)
    return j


def compact_price(r: dict) -> str:
    p = r.get('px') or {}
    parts = []
    if r['time'] == 'pre' and p.get('pre') and p.get('prev'):
        parts.append(f'장전 {pct(p["pre"][1] / p["prev"] - 1)}')
    if p.get('close') and p.get('prev'):
        parts.append(f'정규장 {pct(p["close"] / p["prev"] - 1)} ${p["close"]:.2f}')
    if p.get('ah') and p.get('close'):
        t_, v = p['ah'][-1]
        parts.append(f'시간외 {pct(v / p["close"] - 1)} ${v:.2f} ({t_} ET)')
    return ' → '.join(parts)


def section(title: str, body: list) -> list:
    return [f'<b>━━ {esc(title)}</b>'] + [esc(x) for x in body] + [''] if body else []


def report_message(r: dict, d: date) -> str:
    j = r['written']
    when = {'pre': '장전', 'post': '장후'}.get(r['time'], '')
    name = j.get('name_short') or short_name(r['name'])
    head = f'📊 {name} ({r["sym"]}) {j.get("period_tag") or j.get("period_ko") or ""} | {d:%m/%d} {when}'.replace('  ', ' ')
    sub = ' · '.join(x for x in (sector_label(r.get('snap') or r.get('info') or {}), f'시총 {fmt_cap(r.get("mcap"))}',
                                 f'{r.get("react_kind") or "반응"} {pct(r.get("react"))}') if x)
    gaap = j.get('gaap_eps')
    src = json.dumps((r.get('sec') or {}).get('text') or '')
    if isinstance(gaap, (int, float)) and f'{abs(gaap):.2f}' not in src:   # 보도자료에 없는 값이면 버린다
        print(f'  ⚠ {r["sym"]} gaap_eps {gaap} 보도자료에서 못 찾음 — GAAP PER 줄 뺌')
        gaap = None
    mult = multiple_lines(r, r.get('snap'), gaap if isinstance(gaap, (int, float)) else None)
    L = [f'<b>{esc(head)}</b>', esc(sub)]
    cp = compact_price(r)
    if cp:
        L.append(esc(cp))
    L.append('')
    L += section('한 줄', [clean(x) for x in str(j.get('headline') or '').split('\n') if clean(x)][:2])
    L += section('컨센 대비 (SA·야후)', cons_lines(r, j))
    if mult:
        L += section('Trailing PER (발표 전 → 실적 반영 → 주가 반응)', mult[1:])
    L += section('성장 지표  YoY (직전 분기)', kpi_lines(j))
    L += section('가이던스', guide_lines(j))
    L += section('마진·현금', lines_of(j, 'margin', 3))
    L += section('사업부', lines_of(j, 'segments', 5))
    L += section('🟢 좋았던 점', lines_of(j, 'good', 4))
    L += section('🚨 볼 것', lines_of(j, 'watch', 4))
    L += section('제품·M&A', lines_of(j, 'product', 2))
    links = []
    if r.get('sec'):
        links.append(f'<a href="{esc(r["sec"]["url"])}">보도자료({r["sec"]["form"]})</a>')
    links.append(f'<a href="https://seekingalpha.com/symbol/{r["sym"]}/news">SA 뉴스</a>')
    return '\n'.join(L).rstrip() + '\n\n🔗 ' + ' · '.join(links)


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
    n = n.strip(' ,&')                                    # 'Victorias Secret & Co.' → 'Victorias Secret'
    if ' ' not in n and re.search(rf'\b{re.escape(n)} Group\b', name or ''):
        n += ' Group'                                     # 'Hub Group, Inc.' → 'Hub Group' ('Hub' 만 남지 않게)
    return n or name


def am_date(now_et: datetime) -> date:
    """아침 실행이 다룰 미국 날짜: ET 16시 뒤면 오늘, 앞이면 어제 (맥이 늦게 깨도 같은 날을 본다)"""
    return now_et.date() if now_et.hour >= 16 else now_et.date() - timedelta(days=1)


def deliver(c, key, kind, d, sym, text, dry, meta=None, force: bool = False):
    # 중복 발송 방지 키는 여기서 한 번 더 본다. 호출 쪽 검사를 빠뜨리거나 따라잡기와 예약 실행이 겹쳐도 같은 키는 두 번 안 나간다
    if not dry and not force and was_sent(c, key):
        print(f'  {key} 이미 보냄, 중복 발송 방지')
        return False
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


def overview_lines(mode: str, d: date, full: list, pool: list, earlier: list, extra_full: list, note: str = '') -> list:
    """요약 글 (텔레그램 HTML). 한 줄씩 · 기업별 글 목록 · 기준 미달로 뺀 곳"""
    if mode == 'pm':
        L = [f'<b>🌙 장전 실적 먼저 보기 | {d:%m/%d}({WD[d.weekday()]}) 장전 발표분</b>']
    else:
        L = [f'<b>📬 미국 실적 요약 | {d:%m/%d}({WD[d.weekday()]}) 발표분</b>']
    if full:
        def cnt(k):
            xs = [((r.get('sa') or {}).get('parsed') or {}).get(k) or {} for r in full]
            xs = [surprise(x.get('actual'), x.get('cons')) for x in xs if x.get('cons') is not None]
            return f'{sum(1 for v in xs if v and v > 0)}/{len(xs)}' if xs else None
        up = sum(1 for r in full if (r.get('react') or 0) > 0)
        stat = [f'{len(full)}곳'] + [f'{n} beat {v}' for n, v in (('매출', cnt('rev')), ('EPS', cnt('eps'))) if v] + [f'상승 {up} · 하락 {len(full) - up}']
        L += [esc(' · '.join(stat)), '', '<b>━━ 한 줄씩</b>']
        for r in full:
            mv = r.get('react')
            icon = '🔺' if (mv or 0) > 0 else '🔻' if (mv or 0) < 0 else '▫️'
            L.append(f'{icon} <b>{esc(r["sym"])}</b> {pct(mv)}  {esc(clean(r["written"].get("tagline") or "") or "")}')
        L += ['', f'<b>━━ 기업별 글 {len(full)}통 ↓</b>', esc(' · '.join(f'{r["sym"]} {fmt_cap(r["mcap"])}' for r in full))]
    else:
        L += ['', f'개별로 다룰 발표 없음 (시총 ${BIG / 1e9:.0f}B 이상 · 관심 종목 · ${MID / 1e9:.0f}B 이상이면서 ±{MOVE * 100:.0f}%)']
    ref = []
    if earlier:
        ref.append('앞서 보낸 곳: ' + ' · '.join(f'{r["sym"]} {pct(r.get("react"))}' for r in earlier))
    if extra_full:
        ref.append('개수 제한으로 뺀 곳: ' + ' · '.join(f'{r["sym"]} {pct(r.get("react"))}' for r in extra_full))
    rest = [r for r in pool if not r['full'] and r not in earlier]
    nodata = [r['sym'] for r in rest if '실적 자료' in (r.get('reason') or '')]
    moved = sorted([r for r in rest if r.get('react') is not None and r['sym'] not in nodata], key=lambda r: -abs(r['react']))[:6]
    if moved:
        ref.append('기준 미달: ' + ' · '.join(f'{r["sym"]} {pct(r["react"], 0)}' for r in moved))
    if nodata:
        ref.append('실적 자료 없음: ' + ' · '.join(nodata))
    if ref:
        L += ['', '<b>━━ 그 밖</b>'] + [esc(x) for x in ref]
    if note:
        L += ['', note]
    L += ['', '컨콜은 녹취록이 올라오면 따로 보냄']
    return L


def run(mode: str, d: date, dry: bool, force: bool, only=None, guard: bool = False, skip_empty: bool = False, given=None) -> int:
    """guard: 수집·글쓰기 도중 맥이 잠들었으면 보내기 전에 Slept 를 낸다 (auto 가 깬 뒤 다시 부른다). given: 일정 대신 쓸 줄 (Fool 녹취록으로 찾은 곳)"""
    m0 = marks()
    c = connect()
    okey = f'overview:{mode}:{d}'
    if was_sent(c, okey) and not force and not only:
        print(f'{okey} 이미 보냄 — 건너뜀 (--force 로 다시)')
        return 0
    watch = load_watch()
    rows, cal_state = (given, None) if given is not None else calendar_rows(d, c)
    if mode == 'am' and given is None:                 # 일정에 없던 발표를 실적 공시로 채운다
        try:
            more = sec_rows(d, {base_sym(r['sym']) for r in rows}, watch)
            if more:
                print(f'  SEC 공시로 더한 곳: {", ".join(r["sym"] for r in more)}')
                rows = rows + more
                cal_state = 'partial' if cal_state in ('failed', 'empty') else cal_state
        except Exception as e:  # noqa: BLE001
            print(f'  SEC 공시 목록 실패, 일정만으로 진행: {type(e).__name__}: {e}')
    if cal_state == 'failed':
        cal_fail_notice(c, f'fail:calendar:{d}', d, dry)
        return 1
    if cal_state == 'empty':
        print(f'{d}: 한 원천만 확인, 0건. 수집 실패로 알리지 않고 보내지 않음')
        return 0
    if cal_state in (None, 'partial') and not dry:
        save_cal(c, d, rows)
    print(f'{d} ({WD[d.weekday()]}, ET) 실적 캘린더 {len(rows)}종목{" (" + cal_state + ")" if cal_state else ""}, 실행 {mode}')
    if only:
        rows = [r for r in rows if r['sym'] in only]
    if not rows:
        return 0
    pool = one_per_company([r for r in rows if (r['mcap'] or 0) >= MINOR or r['sym'] in watch], watch)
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
        try:
            r['sa'] = sa_for(r['sym'], d)
        except Exception as e:  # noqa: BLE001
            print(f'  SA {r["sym"]}: {e}')
            r['sa'] = {}
        try:
            r['sec'] = sec.release(r['sym'], d)
        except Exception as e:  # noqa: BLE001
            print(f'  SEC {r["sym"]}: {e}')
            r['sec'] = None
        # SEC 공시로만 찾은 곳은 실적이 아닌 2.02(월간 매출 등)일 수 있어 SA 실적 한 줄까지 있어야 쓴다
        if not r['sa'].get('headline') and (not r['sec'] or r.get('src') == 'sec'):
            r['full'], r['reason'] = False, '실적 자료 미확인(SA·SEC 없음)'
            continue
        try:
            r['sec_prev'] = sec.release(r['sym'], d, -120, -45, 30_000) if r['sec'] else None
        except Exception as e:  # noqa: BLE001
            print(f'  SEC 직전 분기 {r["sym"]}: {e}')
            r['sec_prev'] = None
        try:
            r['info'], r['est'], r['aligned'] = yf_extra(r['sym'], r['sa'].get('parsed'))
        except Exception as e:  # noqa: BLE001
            print(f'  yf 추가 자료 {r["sym"]}: {e}')
            r['info'], r['est'], r['aligned'] = {}, {}, None
        r['d'] = d
        try:
            r['snap'] = load_pre(c, d, r['sym'])
            if not r['snap']:                          # 18시 스냅샷이 없으면 지금 받는다 (이번 분기 말 앞 4분기만 쓰므로 대개 그대로 맞다)
                r['snap'] = snapshot(r['sym'], d)
                r['snap']['late'] = True
        except Exception as e:  # noqa: BLE001
            print(f'  스냅샷 {r["sym"]}: {e}')
            r['snap'] = {}
        r['fq'] = r.get('fq') or guess_fq(r['snap'], d)    # 새 일정 원천에는 분기 말이 없다. 비면 PER, 컨센 비교 칸이 빠진다
        ct = r['info'].pop('_close', None)
        if ct and ct[0].date() == d and ct[0].hour >= 16 and r['px'].get('prev'):
            r['px']['close'] = ct[1]
            react(r['px'], r['time'])
            r.update({'react': r['px'].get('react'), 'price_line': price_line(r['px'], r['time'])})
            r['reason'] = judge(r, watch)[0]
    full = [r for r in full if r['full']]
    if not full and (mode == 'pm' or skip_empty):
        print('밤: 보낼 장전 대형주 없음' if mode == 'pm' else f'{d}: 개별로 다룰 발표 없음 — 따라잡기라 요약도 안 보냄')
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

    L = overview_lines(mode, d, full, pool, earlier, extra_full, cal_note(c, d, cal_state))
    failed = 0
    try:
        deliver(c, okey, 'overview', d, '', '\n'.join(L).strip(), dry or bool(only), {'n': len(full)}, force=force)
    except Exception as e:  # noqa: BLE001
        print(f'  요약 글 전송 실패, 기업별 글은 계속: {e}')
        failed = 1
    for r in full:
        meta = {'time': r['time'], 'name': r['written'].get('name_short') or r['name'], 'exchange': (r.get('info') or {}).get('exchange'),
                'period': r['written'].get('period_ko'), 'unknown': r['written'].get('unknown'), 'report': r['written'].get('report')}
        try:
            deliver(c, f'full:{d}:{r["sym"]}', 'full', d, r['sym'], report_message(r, d), dry, meta, force=force)
        except Exception as e:  # noqa: BLE001
            print(f'  기업별 글 전송 실패 {r["sym"]}, 나머지는 계속: {e}')
            failed = 1
    # 부분 실패는 종료 코드 1로 남긴다. 못 보낸 키는 sent 표에 없으므로 다음 실행 따라잡기가 같은 키로 다시 시도한다
    return failed


# ───────────────────────── 컨콜 보강 (Motley Fool 녹취록) ─────────────────────────

FOOL_EX = {'NMS': 'nasdaq', 'NGM': 'nasdaq', 'NCM': 'nasdaq', 'NAS': 'nasdaq', 'NYQ': 'nyse', 'NYS': 'nyse', 'ASE': 'nysemkt', 'PCX': 'nysearca'}


FOOL_SLUG = re.compile(r'/earnings/call-transcripts/(\d{4})/(\d{2})/(\d{2})/([a-z0-9-]+)')
DISCOVER_DAYS = 4             # 일정에서 빠진 발표를 며칠 전 녹취록까지 되짚나
DISCOVER_MAX = 5              # 한 번에 더할 최대 회사 수 (시총 순, 나머지는 다음 실행)


def fool_month(y: int, m: int) -> list:
    """그 달 Fool 녹취록 전부 [(티커, 올라온 날, 주소, 회사 이름)]. 공개 사이트맵이라 일정과 상관없이 찾는다"""
    if (y, m) not in _FOOL:
        t = _get_retry(f'https://www.fool.com/sitemap/{y}/{m:02d}', lambda r: r.text, f'Fool 사이트맵 {y}-{m:02d}', headers={'User-Agent': UA})
        out = []
        for yy, mm, dd, slug in sorted(set(FOOL_SLUG.findall(t))):
            x = re.match(r'(.+)-([a-z0-9]+)-q\d-\d{4}-', slug)
            if x:
                out.append((x[2].upper(), date(int(yy), int(mm), int(dd)),
                            f'https://www.fool.com/earnings/call-transcripts/{yy}/{mm}/{dd}/{slug}/', x[1].replace('-', ' ').title()))
        _FOOL[(y, m)] = out
    return _FOOL[(y, m)]


def fool_list(lo: date, hi: date) -> list:
    """lo ~ hi 에 올라온 녹취록. 한 달을 못 받아도 다른 달은 쓴다"""
    out = []
    for y, m in sorted({(lo.year, lo.month), (hi.year, hi.month)}):
        try:
            out += [x for x in fool_month(y, m) if lo <= x[1] <= hi]
        except Exception as e:  # noqa: BLE001
            print(f'  Fool 사이트맵 {y}-{m:02d} 실패: {type(e).__name__}: {e}')
            _FOOL[(y, m)] = []
    return out


def fool_transcript(sym: str, exch, d: date):
    """d ~ d+CALL_DAYS 사이에 올라온 녹취록 주소. 사이트맵 먼저, 없으면 종목 쪽"""
    hit = [x for x in fool_list(d, min(d + timedelta(days=CALL_DAYS), datetime.now(ET).date() + timedelta(days=1))) if x[0] == base_sym(sym)]
    return max(hit, key=lambda x: x[1])[2] if hit else fool_quote_page(base_sym(sym), exch, d)


def fool_quote_page(sym: str, exch, d: date):
    """사이트맵에 없을 때: Fool 종목 쪽에서 d ~ d+CALL_DAYS 사이에 올라온 녹취록 주소"""
    tried = []
    for ex in [FOOL_EX.get(exch or ''), 'nasdaq', 'nyse']:
        if not ex or ex in tried:
            continue
        tried.append(ex)
        r = None
        for attempt in range(3):
            try:
                r = requests.get(f'https://www.fool.com/quote/{ex}/{sym.lower()}/', headers={'User-Agent': UA}, timeout=(5, 20))
            except requests.RequestException:
                r = None
                if attempt < 2:
                    time.sleep(3)
                continue
            if r.status_code == 200 or not (r.status_code == 429 or r.status_code >= 500):
                break
            if attempt < 2:
                time.sleep(3)
        if r is None or r.status_code != 200:
            continue
        best = None
        for path in set(re.findall(r'/earnings/call-transcripts/(\d{4})/(\d{2})/(\d{2})/([a-z0-9-]+)', r.text)):
            y, m, dd, slug = path
            pd_ = date(int(y), int(m), int(dd))
            if d <= pd_ <= d + timedelta(days=CALL_DAYS) and f'-{sym.lower()}-' in f'-{slug}-':
                if not best or pd_ > best[0]:
                    best = (pd_, f'https://www.fool.com/earnings/call-transcripts/{y}/{m}/{dd}/{slug}/')
        if best:
            return best[1]
    return None


def fool_text(url: str) -> str:
    last = None
    for attempt in range(3):
        try:
            r = requests.get(url, headers={'User-Agent': UA}, timeout=(5, 30))
            if r.status_code == 429 or r.status_code >= 500:
                raise requests.HTTPError(f'HTTP {r.status_code}', response=r)
            r.raise_for_status()
            break
        except (requests.Timeout, requests.ConnectionError) as e:
            last = e
        except requests.HTTPError as e:
            last = e
            code = e.response.status_code if e.response is not None else None
            if code != 429 and not (code and code >= 500):
                raise
        if attempt < 2:
            time.sleep(3)
    else:
        raise last
    soup = BeautifulSoup(r.text, 'lxml')
    el = soup.select_one('div.article-body') or soup.select_one('article')
    return el.get_text('\n', strip=True) if el else ''


CALL_FMT = """text 칸의 양식:
■ 경영진 발언 핵심
- (3~5줄: 보도자료에 없던 새 설명·숫자 위주)
■ Q&A 핵심
- Q(증권사): 질문 요지 → A: 답 요지   (4~7개, 시장이 신경 쓴 질문 먼저)
■ 첫 글과 비교
- (첫 글의 🚨 볼 것·🟢 좋았던 점이 컨콜에서 풀렸는지·커졌는지. 컨콜에서 다루지 않은 항목은 쓰지 않는다)
녹취록 문장을 길게 옮기지 말고 짧게 바꿔 말한다(직접 인용은 15단어 미만, 한 번까지)."""


def discover(c, dry: bool, today: date | None = None):
    """녹취록은 올라왔는데 실적 글이 없는 곳 = 일정이나 실행에서 빠진 발표. 평소 고르는 규칙에 맞으면 실적 글을 늦게라도 쓴다.
    보도자료나 SA 한 줄이 없어 실적 글을 못 쓰면 컨콜 글만이라도 쓰게 돌려준다. (코드, [(발표일, 티커, meta)])"""
    today = today or datetime.now(ET).date()
    watch, code, extra = load_watch(), 0, []
    since = (today - timedelta(days=CALL_DAYS + 5)).isoformat()
    done = {base_sym(x) for (x,) in c.execute("SELECT sym FROM sent WHERE kind IN ('full', 'call') AND d >= ?", (since,))}
    new = {}
    for sym, day, url, name in fool_list(today - timedelta(days=DISCOVER_DAYS), today + timedelta(days=1)):
        if sym not in done:
            new[sym] = (day, url, name)
    caps = market_caps(sorted(new))
    cand = sorted([s for s in new if (caps.get(s) or 0) >= MID or s in watch], key=lambda s: -(caps.get(s) or 0))
    picked = []
    for sym in cand:
        day, url, name = new[sym]
        heads = [x for x in sa_items(sym) if day - timedelta(days=DISCOVER_DAYS) <= x['t'].date() <= day and parse_headline(x['title'])]
        t = min((x['t'] for x in heads), default=None)
        d = t.date() if t else day
        r = {'sym': sym, 'name': name, 'time': et_slot(t) if t else 'na', 'mcap': caps.get(sym), 'fq': None, 'src': 'fool'}
        if d >= am_date(datetime.now(ET)) and not was_sent(c, f'overview:am:{d}'):
            continue                                   # 가장 최근 발표분은 아침 실행이 먼저 다룬다
        p = price_moves([r], d).get(sym, {})
        r.update({'react': p.get('react'), 'react_kind': p.get('react_kind')})
        why, ok = judge(r, watch)
        if ok:
            picked.append((d, r, url, why))
    for d, r, url, why in picked[:DISCOVER_MAX]:
        print(f'· 빠졌던 발표 {r["sym"]} {d} ({why}): 녹취록으로 찾음')
        try:
            code |= run('am', d, dry, False, only={r['sym']}, given=[dict(r)])
        except Exception as e:  # noqa: BLE001
            print(f'  빠졌던 발표 {r["sym"]} 실적 글 실패: {e}')
            code = 1
        if not was_sent(c, f'full:{d}:{r["sym"]}'):
            extra.append((d.isoformat(), r['sym'], json.dumps({'time': r['time'], 'name': r['name'], 'url': url}, ensure_ascii=False)))
    if len(picked) > DISCOVER_MAX:
        print(f'  빠졌던 발표 {len(picked) - DISCOVER_MAX}곳은 다음 실행에서')
    return code, extra


def call_round(dry: bool) -> int:
    """컨콜 한 바퀴: 빠진 발표 되짚기 → 녹취록 보강. 예약 실행이 겹치면(늦게 깬 맥) 한쪽만 돈다"""
    import fcntl
    DB.parent.mkdir(exist_ok=True)
    with open(DB.parent / 'us_earn_calls.lock', 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print('  컨콜 보강은 다른 실행이 하는 중, 건너뜀')
            return 0
        code, extra = 0, []
        try:
            code, extra = discover(connect(), dry)
        except Exception as e:  # noqa: BLE001
            print(f'  빠진 발표 찾기 실패, 컨콜 보강은 계속: {type(e).__name__}: {e}')
            code = 1
        try:
            code |= calls(dry, False, extra)
        except Exception as e:  # noqa: BLE001
            print(f'  컨콜 보강 실패: {type(e).__name__}: {e}')
            code = 1
        return code


def calls(dry: bool, force: bool, extra=()) -> int:
    failed = 0
    c = connect()
    cutoff = (date.today() - timedelta(days=CALL_DAYS)).isoformat()
    rows = c.execute("SELECT d, sym, meta FROM sent WHERE kind='full' AND d >= ? ORDER BY d", (cutoff,)).fetchall() + list(extra)
    watch = load_watch()
    full_syms = {(d_s, sym) for d_s, sym, _ in rows}
    for d_s, sym, meta_s in rows:
        if sym != base_sym(sym) and (d_s, base_sym(sym)) in full_syms:      # HEI.A 녹취록 = HEI 녹취록
            continue
        key = f'call:{d_s}:{sym}'
        sent_call = was_sent(c, key)
        # 전문 전체 번역(calls_full.py)이 아직 없으면 보강 글을 이미 보냈어도 전문만 채운다
        import calls_full
        if sent_call and not force and calls_full.already(sym, d_s):
            continue
        d, meta = date.fromisoformat(d_s), json.loads(meta_s or '{}')
        try:
            url = meta.get('url') or fool_transcript(sym, meta.get('exchange'), d)
            text = fool_text(url) if url else ''
        except Exception as e:  # noqa: BLE001
            print(f'  Fool {sym}: {e}')
            failed = 1
            continue
        if not url:
            print(f'· {sym} {d_s}: 녹취록 아직 없음')
            continue
        if len(text) < 3000:
            print(f'· {sym}: 녹취록 본문이 짧음({len(text)}자) — 건너뜀')
            continue
        # 전문 전체 번역 저장. 유니버스는 관심 종목과 개별 글로 고른 종목(신고가 포함)이다.
        # 실패해도 보강 글은 계속 보내고, 다음 실행에서 전문만 다시 채운다.
        if not dry and (force or not calls_full.already(sym, d_s)):
            try:
                r = calls_full.save(sym, meta.get('name') or sym, d_s, url, text, ask_claude,
                                    universe='관심' if sym in watch else '신고가와 실적')
                print(f'  전문 번역 저장 {sym} {d_s}: 문단 {r["paras"]}개, 숫자 누락 문단 {r["missing_number_paras"] or "없음"}')
            except Exception as e:  # noqa: BLE001
                print(f'  전문 번역 실패 {sym}: {e} — 다음 실행에서 다시')
                failed = 1
        if sent_call and not force:
            continue
        prompt = (f'아래 첫 글(실적 발표 직후 보도자료로 쓴 것)과 컨콜 녹취록으로 {sym} 컨콜 보강 글을 쓴다.\n\n{CALL_FMT}\n\n'
                  'JSON 칸: text(위 양식의 글), one_line(한 줄 요지).\n\n'
                  f'첫 글:\n{meta.get("report") or "(없음)"}\n\n녹취록({url}):\n{text[:MAX_CALL]}')
        try:
            j = ask_claude(prompt)
        except Exception as e:  # noqa: BLE001
            print(f'  컨콜 글 실패 {sym}: {e}')
            failed = 1
            continue
        when = {'pre': '장전', 'post': '장후'}.get(meta.get('time'), '')
        head = f'🎙 {meta.get("name") or sym} ({sym}) 컨콜 보강 — {d:%m/%d} {when} 발표분 {meta.get("period") or ""}'.strip()
        msg = to_html(f'{head}\n{j.get("one_line", "")}\n\n{j.get("text", "").strip()}') + f'\n\n🔗 <a href="{esc(url)}">녹취록(Motley Fool)</a>'
        try:
            deliver(c, key, 'call', d, sym, msg, dry, {'url': url}, force=force)
        except Exception as e:  # noqa: BLE001
            print(f'  컨콜 보강 전송 실패 {sym}: {e} — 다음 실행에서 다시 찾음')
            failed = 1
    return failed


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


SECTOR_KO = {'Technology': '기술', 'Healthcare': '헬스케어', 'Financial Services': '금융', 'Consumer Cyclical': '경기소비재',
             'Consumer Defensive': '필수소비재', 'Industrials': '산업재', 'Energy': '에너지', 'Basic Materials': '소재',
             'Communication Services': '커뮤니케이션', 'Real Estate': '부동산', 'Utilities': '유틸리티'}
INDUSTRY_KO = {
    'Software - Application': '응용SW', 'Software - Infrastructure': '인프라SW', 'Semiconductors': '반도체',
    'Semiconductor Equipment & Materials': '반도체 장비·소재', 'Communication Equipment': '통신장비', 'Computer Hardware': '컴퓨터 HW',
    'Electronic Components': '전자부품', 'Information Technology Services': 'IT서비스', 'Scientific & Technical Instruments': '계측기기',
    'Internet Content & Information': '인터넷', 'Internet Retail': '이커머스', 'Entertainment': '엔터', 'Telecom Services': '통신',
    'Banks - Diversified': '은행', 'Banks - Regional': '지방은행', 'Capital Markets': '증권·자본시장', 'Asset Management': '자산운용',
    'Credit Services': '카드·대출', 'Insurance - Diversified': '보험', 'Insurance - Property & Casualty': '손해보험',
    'Insurance - Life': '생명보험', 'Financial Data & Stock Exchanges': '금융데이터·거래소',
    'Drug Manufacturers - General': '대형 제약', 'Drug Manufacturers - Specialty & Generic': '특수·제네릭 제약', 'Biotechnology': '바이오',
    'Medical Devices': '의료기기', 'Medical Instruments & Supplies': '의료용품', 'Diagnostics & Research': '진단·연구',
    'Health Information Services': '헬스케어 IT', 'Healthcare Plans': '건강보험', 'Medical Care Facilities': '의료시설',
    'Specialty Retail': '전문소매', 'Discount Stores': '할인점', 'Grocery Stores': '식료품점', 'Department Stores': '백화점',
    'Apparel Retail': '의류 소매', 'Apparel Manufacturing': '의류', 'Footwear & Accessories': '신발·잡화', 'Restaurants': '외식',
    'Auto Manufacturers': '완성차', 'Auto Parts': '자동차 부품', 'Recreational Vehicles': '레저 차량', 'Leisure': '레저',
    'Home Improvement Retail': '주택용품 소매', 'Residential Construction': '주택건설', 'Travel Services': '여행', 'Lodging': '호텔',
    'Packaged Foods': '가공식품', 'Beverages - Wineries & Distilleries': '주류', 'Beverages - Non-Alcoholic': '음료',
    'Household & Personal Products': '생활용품', 'Tobacco': '담배', 'Farm Products': '농산물',
    'Aerospace & Defense': '항공우주·방산', 'Specialty Industrial Machinery': '산업기계', 'Electrical Equipment & Parts': '전기장비',
    'Engineering & Construction': '건설·엔지니어링', 'Integrated Freight & Logistics': '물류', 'Trucking': '트럭운송', 'Railroads': '철도',
    'Airlines': '항공', 'Industrial Distribution': '산업재 유통', 'Specialty Business Services': '사업서비스', 'Consulting Services': '컨설팅',
    'Staffing & Employment Services': '인력', 'Waste Management': '폐기물', 'Conglomerates': '복합기업', 'Farm & Heavy Construction Machinery': '중장비',
    'Oil & Gas Integrated': '석유 메이저', 'Oil & Gas E&P': '석유 E&P', 'Oil & Gas Midstream': '미드스트림', 'Oil & Gas Equipment & Services': '유전 서비스',
    'Oil & Gas Refining & Marketing': '정유', 'Uranium': '우라늄', 'Specialty Chemicals': '특수화학', 'Chemicals': '화학', 'Steel': '철강',
    'Gold': '금', 'Copper': '구리', 'Other Industrial Metals & Mining': '금속·광업', 'Building Materials': '건자재',
    'Utilities - Regulated Electric': '전력', 'Utilities - Independent Power Producers': '독립발전', 'REIT - Specialty': '특수 리츠',
}


def sector_label(info: dict) -> str:
    sec, ind = info.get('sector'), info.get('industry')
    ko = SECTOR_KO.get(sec or '', sec or '')
    sub = INDUSTRY_KO.get(ind or '')
    return f'{ko}/{sub}' if ko and sub else (ko or sub or '')


def fq_end(fq) -> date | None:
    """'Oct/2026' → 2026-10-31 (이번에 발표하는 분기 말)"""
    try:
        m = datetime.strptime(fq, '%b/%Y')
    except (TypeError, ValueError):
        return None
    nxt = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def snapshot(sym: str, d: date) -> dict:
    """야후에서 섹터·주가·분기 EPS(GAAP 희석·조정) — 발표 전 값. 실패한 칸은 비운다"""
    import yfinance as yf
    t = yf.Ticker(ysym(sym))
    out = {'sym': sym, 'at': datetime.now(KST).isoformat(timespec='minutes')}
    try:
        i = t.info or {}
        out.update({k: i.get(k) for k in ('sector', 'industry', 'trailingPE', 'forwardPE', 'trailingEps', 'currency', 'financialCurrency')})
        out['price'] = i.get('regularMarketPrice') or i.get('currentPrice')
        if i.get('nextFiscalYearEnd'):                       # 야후 0y = 이 날 끝나는 회계연도 (아직 4분기 발표 전이면 지난 날짜일 수 있다)
            out['fy_end'] = datetime.fromtimestamp(i['nextFiscalYearEnd'], tz=ET).date().isoformat()
    except Exception as e:  # noqa: BLE001
        print(f'  yf info {sym}: {e}')
    try:   # 컨센 (0q 이번 분기 · +1q 다음 분기 · 0y 이번 회계연도 · +1y 다음 회계연도) — 발표 뒤엔 다음 기간으로 넘어간다
        rev, eps, tr = t.revenue_estimate, t.earnings_estimate, t.eps_trend
        est = {}
        for per in ('0q', '+1q', '0y', '+1y'):
            row = {}
            if rev is not None and per in rev.index and rev.loc[per, 'avg'] == rev.loc[per, 'avg']:
                row['rev'] = float(rev.loc[per, 'avg'])
            if eps is not None and per in eps.index and eps.loc[per, 'avg'] == eps.loc[per, 'avg']:
                row['eps'] = float(eps.loc[per, 'avg'])
            if tr is not None and per in tr.index:
                row['trend'] = {k: float(tr.loc[per, k]) for k in ('current', '7daysAgo', '30daysAgo', '90daysAgo')
                                if k in tr.columns and tr.loc[per, k] == tr.loc[per, k]}
            if row:
                est[per] = row
        out['est'] = est
    except Exception as e:  # noqa: BLE001
        print(f'  yf 컨센 {sym}: {e}')
    try:
        eh0 = t.earnings_history
        if eh0 is not None and not eh0.empty and 'surprisePercent' in eh0:
            out['surprise'] = [[str(k)[:10], float(v)] for k, v in eh0['surprisePercent'].items() if v == v]
    except Exception as e:  # noqa: BLE001
        print(f'  yf 서프 이력 {sym}: {e}')
    if out.get('price'):
        try:
            out['implied'] = implied_move(t, out['price'], d)
        except Exception as e:  # noqa: BLE001
            print(f'  yf 옵션 {sym}: {e}')
    try:
        q = t.quarterly_income_stmt
        if q is not None and 'Diluted EPS' in q.index:
            out['gaap_q'] = [[str(k)[:10], float(v)] for k, v in q.loc['Diluted EPS'].items() if v == v]
    except Exception as e:  # noqa: BLE001
        print(f'  yf 분기 EPS {sym}: {e}')
    try:
        eh = t.earnings_history
        if eh is not None and not eh.empty:
            out['adj_q'] = sorted([[str(k)[:10], float(v)] for k, v in eh['epsActual'].items() if v == v], reverse=True)
    except Exception as e:  # noqa: BLE001
        print(f'  yf 조정 EPS {sym}: {e}')
    try:   # 발표일별 조정 EPS (earnings_history 는 4분기뿐 — 이미 이번 분기가 들어갔을 때 1년 전 분기를 여기서 찾는다)
        ed = t.get_earnings_dates(limit=12)
        if ed is not None and 'Reported EPS' in ed:
            out['adj_hist'] = [[str(k)[:10], float(v)] for k, v in ed['Reported EPS'].items() if v == v]
    except Exception as e:  # noqa: BLE001
        print(f'  yf 발표일별 EPS {sym}: {e}')
    return out


def implied_move(t, price: float, d: date):
    """발표일 뒤 첫 만기 ATM 스트래들 ÷ 주가 = 옵션이 본 발표 반응 크기(대략, 만기까지 며칠 치 평소 변동이 섞인다)"""
    exps = [e for e in (t.options or []) if date.fromisoformat(e) > d][:1]
    if not exps:
        return None
    ch = t.option_chain(exps[0])
    k = min(ch.calls.strike, key=lambda x: abs(x - price))
    def mid(df):
        row = df[df.strike == k]
        if row.empty:
            return None
        row = row.iloc[0]
        return (row.bid + row.ask) / 2 if row.bid > 0 and row.ask > 0 else (row.lastPrice or None)
    c, pu = mid(ch.calls), mid(ch.puts)
    if not c or not pu:
        return None
    return {'exp': exps[0], 'move': (c + pu) / price}


def ttm(qs, end: date | None):
    """end(이번 분기 말) 앞 4개 분기가 석 달 간격으로 이어져 있으면 (TTM 합, 1년 전 분기 EPS). 아니면 None"""
    if not qs or not end:
        return None
    rows = sorted([(date.fromisoformat(a), v) for a, v in qs if date.fromisoformat(a) < end - timedelta(days=20)], reverse=True)[:4]
    if len(rows) < 4 or not (70 <= (end - rows[0][0]).days <= 110) or not (330 <= (end - rows[3][0]).days <= 400):
        return None
    return sum(v for _, v in rows), rows[3][1]


def same_cur(snap: dict) -> bool:
    """실적 통화 = 주가 통화일 때만 분기 EPS 를 그대로 주가에 나눈다"""
    a, b = snap.get('currency'), snap.get('financialCurrency')
    return not a or not b or a == b


def ttm_after_release(qs, hist, end: date | None, d: date):
    """야후가 이미 이번 분기를 넣었을 때: (직전 TTM, 1년 전 분기) — 이번 분기 포함 4분기 합 − 이번 + 1년 전(발표일 ≈ d − 1년)"""
    if not qs or not end:
        return None
    rows = sorted([(date.fromisoformat(a), v) for a, v in qs], reverse=True)[:4]
    if len(rows) < 4 or abs((rows[0][0] - end).days) > 20 or not (250 <= (rows[0][0] - rows[3][0]).days <= 300):
        return None
    yago = [v for a, v in (hist or []) if 330 <= (d - date.fromisoformat(a)).days <= 400]
    if len(yago) != 1:
        return None
    return sum(v for _, v in rows) - rows[0][1] + yago[0], yago[0]


def money_eps(v: float) -> str:
    return f'-${abs(v):.2f}' if v < 0 else f'${v:.2f}'


def pe_txt(price, eps) -> str:
    if not price or eps is None:
        return '-'
    return '적자' if eps <= 0 else f'{price / eps:.1f}x'


def save_pre(c, d: date, snap: dict) -> None:
    """발표 당일(ET) 07시 전에 찍은 것만 '발표 전'으로 둔다 — 그 뒤엔 이미 있는 값을 덮지 않는다"""
    before = datetime.now(ET) < datetime.combine(d, datetime.min.time().replace(hour=7), ET)
    if before or not c.execute('SELECT 1 FROM pre WHERE d=? AND sym=?', (d.isoformat(), snap['sym'])).fetchone():
        c.execute('INSERT OR REPLACE INTO pre VALUES (?,?,?,?)', (d.isoformat(), snap['sym'], snap['at'], json.dumps(snap, ensure_ascii=False)))
        c.commit()


def load_pre(c, d: date, sym: str):
    row = c.execute('SELECT data FROM pre WHERE d=? AND sym=?', (d.isoformat(), sym)).fetchone()
    return json.loads(row[0]) if row else None


def multiple_lines(r: dict, snap: dict | None, gaap_new) -> list:
    """Trailing PER 발표 전 → 실적 반영(같은 주가) → 주가 반응 뒤. 숫자는 전부 여기서 계산한다"""
    if not snap or not same_cur(snap):
        return []
    p, end = r.get('px') or {}, fq_end(r.get('fq'))
    if r['time'] == 'post':
        p0, p1 = p.get('close'), (p['ah'][-1][1] if p.get('ah') else None)
    else:
        p0, p1 = p.get('prev'), p.get('close') or (p['pre'][1] if p.get('pre') else None)
    p0 = p0 or snap.get('price')
    sa = (r.get('sa') or {}).get('parsed') or {}
    adj_new = sa.get('eps', {}).get('actual') if sa.get('eps', {}).get('basis', 'Non-GAAP') != 'GAAP' else None
    if gaap_new is None and sa.get('eps', {}).get('basis') == 'GAAP':
        gaap_new = sa['eps']['actual']
    out = []
    for label, qs, new in (('조정', snap.get('adj_q'), adj_new), ('GAAP', snap.get('gaap_q'), gaap_new)):
        t = ttm(qs, end)
        if not t and label == '조정' and r.get('d') and new is not None:
            latest = max(qs or [['', None]])[1]
            if latest is not None and abs(latest - new) <= 0.02:      # 야후가 넣은 이번 분기 = SA 실제치일 때만 (기준이 같다는 확인)
                t = ttm_after_release(qs, snap.get('adj_hist'), end, r['d'])
        if not t or new is None:
            continue
        before, yago = t
        after = before - yago + new
        chg = f' ({pct(after / before - 1)})' if before > 0 and after > 0 else ''
        line = f'{label}  EPS {money_eps(before)} → {money_eps(after)}{chg} | PER {pe_txt(p0, before)} → {pe_txt(p0, after)}'
        if p1 and after > 0:
            line += f' → {pe_txt(p1, after)}(주가 {pct(p1 / p0 - 1)})' if p0 else ''
        out.append(line)
    if out:
        out = ['━━ Trailing PER (발표 전 → 실적 반영 → 주가 반응)'] + out + ['EPS = 최근 4분기 합 (1년 전 분기 → 이번 분기로 교체)']
    return out


def add_months(x: date, n: int) -> date:
    """월말 기준으로 n 달 뒤 (분기 말 계산용)"""
    y, m = divmod(x.month - 1 + n, 12)
    first = date(x.year + y, m + 1, 1)
    return date(first.year + first.month // 12, first.month % 12 + 1, 1) - timedelta(days=1)


def money_amt(v: float) -> str:
    """원 단위 금액 → $781.7M / $11.63B"""
    a = abs(v)
    s_ = f'${a / 1e9:.2f}B' if a >= 1e9 else f'${a / 1e6:.1f}M'
    return '-' + s_ if v < 0 else s_


def surprise(actual, cons):
    if actual is None or cons is None or cons == 0:
        return None
    return (actual - cons) / abs(cons)


def mark_icon(v, band=0.005) -> str:
    return '➖' if v is None or abs(v) < band else ('✅' if v > 0 else '❌')


def yahoo_periods(snap: dict, q_end: date | None) -> dict:
    """야후 컨센 기간 → 그 기간 끝나는 날. 발표 뒤에 받은 스냅샷이면 분기가 하나씩 밀려 있다"""
    out = {}
    if q_end:
        rolled = any(abs((date.fromisoformat(a) - q_end).days) <= 20 for a, _ in snap.get('adj_q') or [])
        q0 = add_months(q_end, 3) if rolled else q_end
        out.update({'0q': q0, '+1q': add_months(q0, 3)})
    if snap.get('fy_end'):
        fy = date.fromisoformat(snap['fy_end'])
        out.update({'0y': fy, '+1y': add_months(fy, 12)})
    return out


def cons_lines(r: dict, j: dict) -> list:
    """컨센 대비 칸 — 숫자는 전부 코드가 계산. 컨센이 없는 줄은 쓰지 않는다"""
    snap = r.get('snap') or {}
    sa = (r.get('sa') or {}).get('parsed') or {}
    q_end = fq_end(r.get('fq'))
    late = bool(snap.get('late'))
    L = []
    rv = sa.get('rev') or {}
    if rv.get('actual') is not None and rv.get('cons'):
        v = surprise(rv['actual'], rv['cons'])
        cur = rv.get('cur') or '$'
        L.append(f'{mark_icon(v)} 매출 {money_amt(rv["actual"])} vs {money_amt(rv["cons"])} ({pct(v)})'.replace('$', cur))
    ep = sa.get('eps') or {}
    if ep.get('actual') is not None and ep.get('cons') is not None:
        v = surprise(ep['actual'], ep['cons'])
        basis = 'GAAP EPS' if ep.get('basis') == 'GAAP' else '조정 EPS'
        line = f'{mark_icon(v)} {basis} {money_eps(ep["actual"])} vs {money_eps(ep["cons"])} ({pct(v)})'.replace('$', ep.get('cur') or '$')
        past = [v_ for a, v_ in sorted(snap.get('surprise') or []) if q_end and date.fromisoformat(a) < q_end - timedelta(days=20)][-4:]
        if len(past) >= 2:
            line += f' · 최근 {len(past)}분기 평균 {pct(sum(past) / len(past))}'
        L.append(line)
    # 가이던스 vs 컨센
    if same_cur(snap):
        per_end = yahoo_periods(snap, q_end)
        est = snap.get('est') or {}
        for g in j.get('guide') or []:
            if guide_cur(g) != '$':                                        # 야후 컨센(달러)과 바로 비교할 수 없다
                continue
            try:
                lo, hi = float(g['low']), float(g.get('high', g['low']))
                ge = date.fromisoformat(str(g['period_end'])[:7] + '-01')
            except (KeyError, TypeError, ValueError):
                continue
            ge = add_months(ge, 0)
            span = g.get('span') or ('y' if re.search(r'FY|연간|회계연도|full', str(g.get('label') or ''), re.I) else 'q')
            per = next((k for k, e in per_end.items() if k.endswith(span) and abs((e - ge).days) <= 25), None)
            if not per or per not in est:
                continue
            mid = (lo + hi) / 2
            if g.get('metric') == 'rev' and est[per].get('rev'):
                mult = {'B': 1e9, 'M': 1e6, 'K': 1e3}.get(str(g.get('unit') or 'M').upper(), 1e6)
                c_ = est[per]['rev']
                v = surprise(mid * mult, c_)
                L.append(f'{"⬆" if (v or 0) > 0.005 else "⬇" if (v or 0) < -0.005 else "➖"} {g.get("label") or per} 매출 가이던스 '
                         f'{money_amt(mid * mult)} vs {money_amt(c_)}{"*" if late else ""} ({pct(v)})')
            elif g.get('metric') == 'eps' and est[per].get('eps') is not None:
                c_ = est[per]['eps']
                if late and (est[per].get('trend') or {}).get('7daysAgo') is not None:
                    c_ = est[per]['trend']['7daysAgo']                     # 발표 뒤에 받았으면 일주일 전 값 = 발표 전 컨센
                v = surprise(mid, c_)
                L.append(f'{"⬆" if (v or 0) > 0.005 else "⬇" if (v or 0) < -0.005 else "➖"} {g.get("label") or per} EPS 가이던스 '
                         f'{money_eps(mid)} vs {money_eps(c_)} ({pct(v)})')
    extra = []
    tr = ((snap.get('est') or {}).get('0q') or {}).get('trend') or {}
    if not late and tr.get('current') and tr.get('30daysAgo'):
        extra.append(f'발표 전 30일 EPS 추정 {pct(tr["current"] / tr["30daysAgo"] - 1)}')
    im = snap.get('implied') or {}
    if not late and im.get('move'):
        extra.append(f'옵션 예상 ±{im["move"] * 100:.1f}% → 실제 {pct(r.get("react"))}')
    if extra:
        L.append(' · '.join(extra))
    if any('*' in x for x in L):
        L.append('* 발표 뒤 받은 컨센')
    return L


def release_time(sym: str, d: date):
    """야후 예정 발표 시각(ET). 야후도 대개 장전 08:00·장후 16:00 으로만 적는다 — 대략으로 쓴다"""
    import yfinance as yf
    try:
        ed = yf.Ticker(ysym(sym)).get_earnings_dates(limit=4)
        for i in (ed.index if ed is not None else []):
            if i.date() == d:
                return i.to_pydatetime()
    except Exception as e:  # noqa: BLE001
        print(f'  yf 발표 시각 {sym}: {e}')
    return None


def upcoming(dry: bool, d=None, force: bool = False):
    """저녁 18시: 그날(미국 날짜) 발표 예정 → '오늘 밤(장전) / 내일 새벽(장후)' 한 통. 시총 UPCOMING_MIN 이상·관심 종목은 전부 줄로, 나머지는 개수만"""
    c = connect()
    d = d or datetime.now(ET).date()                  # KST 18시 = ET 새벽 4~5시 → 그날 미국 날짜
    key = f'upcoming:{d}'
    if was_sent(c, key) and not dry and not force:
        print(f'{key} 이미 보냄 (--force 로 다시)')
        return 0, []
    rows, cal_state = calendar_rows(d, c)
    if cal_state == 'failed':
        cal_fail_notice(c, f'fail:calendar:{d}', d, dry)
        return 1, []
    if cal_state == 'empty':
        print(f'{d}: 한 원천만 확인, 0건. 수집 실패로 알리지 않고 보내지 않음')
        return 0, []
    if cal_state in (None, 'partial') and not dry:
        save_cal(c, d, rows)
    watch = load_watch()
    seen, pick = set(), []
    for r in sorted([r for r in rows if (r['mcap'] or 0) >= UPCOMING_MIN or r['sym'] in watch], key=lambda r: -(r['mcap'] or 0)):
        base = base_sym(r['sym'])          # BF.A·BF.B 같은 주식 종류는 한 줄로
        if base not in seen:
            seen.add(base)
            pick.append(r)
    print(f'{d} 발표 예정 {len(rows)}곳, 줄로 쓸 곳 {len(pick)}')
    if not rows:
        return 0, []
    def _pre(r):
        try:
            t = release_time(r['sym'], d)
        except Exception as e:  # noqa: BLE001
            print(f'  발표 시각 {r["sym"]}: {e}')
            t = None
        try:
            snap = snapshot(r['sym'], d)
        except Exception as e:  # noqa: BLE001
            print(f'  스냅샷 {r["sym"]}: {e}')
            snap = {}
        return t, snap
    with ThreadPoolExecutor(max_workers=6) as ex:
        got = list(ex.map(_pre, pick))
    times = [t for t, _ in got]
    for r, (_, snap) in zip(pick, got):
        try:
            if not dry:
                save_pre(c, d, snap)                  # 발표 전 값 — 다음 날 아침 글의 PER 변화에 쓴다
        except Exception as e:  # noqa: BLE001
            print(f'  스냅샷 저장 {r["sym"]}: {e}')
        r['snap'] = snap
    guess = {'pre': datetime.combine(d, datetime.min.time().replace(hour=8), ET),
             'post': datetime.combine(d, datetime.min.time().replace(hour=16), ET)}
    groups, past = {}, []
    now = datetime.now(KST)
    for r, t in zip(pick, times):
        t = t or guess.get(r['time'])
        k = t.astimezone(KST) if t else None
        r['kst'] = k
        if k and k <= now:                            # 따라잡기로 늦게 보낼 때 — 이미 나온 발표는 장전 글·아침 요약이 다룬다
            past.append(r)
            continue
        groups.setdefault(k.date() if k else None, []).append(r)
    today = now.date()
    L = [f'🗓 미국 실적 발표 예정 — {d:%m/%d}({WD[d.weekday()]}, ET)', '']
    for day in sorted(groups, key=lambda x: (x is None, x)):
        label = '시각 미정' if day is None else f'{WD[day.weekday()]} {day:%m/%d} ' + (('오늘 밤' if day == today else '밤') if day == d else '새벽')
        L.append(f'<b>━━ {label}</b>')
        for r in sorted(groups[day], key=lambda r: (r['kst'] or datetime.max.replace(tzinfo=KST), -(r['mcap'] or 0))):
            hm = f'{r["kst"]:%H:%M}' if r['kst'] else '--:--'
            star = ' ⭐' if r['sym'] in watch else ''
            nm = re.sub(r'\s*\(The\)|^The\s+', '', short_name(r['name']))
            sn = r.get('snap') or {}
            q = sorted(sn.get('gaap_q') or [], reverse=True)[:4]
            eps4 = sum(v for _, v in q) if len(q) == 4 and (date.fromisoformat(q[0][0]) - date.fromisoformat(q[3][0])).days < 300 else sn.get('trailingEps')
            if not same_cur(sn):                      # 캐나다 은행처럼 실적 통화(CAD)와 주가 통화(USD)가 다르면 야후가 환산한 값
                eps4 = sn.get('trailingEps')
            tags = [x for x in (sector_label(sn), f'PER {pe_txt(sn.get("price"), eps4)}' if sn.get('price') and eps4 is not None else '') if x]
            L.append(f'{hm} | <b>{esc(r["sym"])}</b> {esc(nm)} ({fmt_cap(r["mcap"])}){star}' + (' · ' + ' · '.join(esc(x) for x in tags) if tags else ''))
        L.append('')
    if past:
        L.append(f'이미 발표: ' + ', '.join(esc(r['sym']) for r in past))
    rest = [r for r in rows if re.sub(r'[.\-][A-Z]$', '', r['sym']) not in seen]
    if rest:
        L.append(f'시총 ${UPCOMING_MIN / 1e9:.0f}B 미만 {len(rest)}곳은 뺌')
    if cal_note(c, d, cal_state):
        L.append(cal_note(c, d, cal_state))
    L.append('시각은 야후 예정 기준(장전 ≈ 22시, 장후 ≈ 06시 KST). PER = 주가 ÷ 최근 4분기 GAAP EPS. ⭐ 관심 종목')
    text = '\n'.join(L).strip()
    try:
        deliver(c, key, 'upcoming', d, '', text, dry, {'n': len(pick)}, force=force)
    except Exception as e:  # noqa: BLE001
        print(f'  발표 예정 전송 실패, 다음 실행에서 다시 시도: {e}')
        return 1, [r['sym'] for r in past]
    return 0, [r['sym'] for r in past]


CATCHUP_DAYS = 4                 # 맥이 꺼져 있었을 때 며칠 전 발표분까지 따라잡나


def missed_am_days(c, upto: date, exclude=None) -> list:
    """upto까지 최근 CATCHUP_DAYS일 중 아침 요약 키가 없는 평일. 오래된 날부터.
    중복 발송 방지 키는 overview:am:날짜 하나로 통일한다. 실패 알림 키와 달라 본문을 다시 시도할 수 있다"""
    days = [upto - timedelta(days=i) for i in range(CATCHUP_DAYS)]
    return sorted(d for d in days if d.weekday() < 5 and d != exclude and not was_sent(c, f'overview:am:{d}'))


def catchup_am(dry: bool, upto: date, exclude=None, c=None) -> int:
    """놓친 아침 요약을 다음 실행에서 자동으로 따라잡는다. 한 날짜 실패가 다른 날짜를 막지 않고, 실패하면 1을 돌려준다"""
    c = c or connect()
    code = 0
    for d in missed_am_days(c, upto, exclude):
        print(f'· 따라잡기: {d} 아침 요약')
        try:
            if run('am', d, dry, False, skip_empty=True):
                code = 1
        except Exception as e:  # noqa: BLE001
            print(f'  {d} 아침 요약 따라잡기 실패: {e}')
            code = 1
    return code


def catchup(dry: bool) -> int:
    """맥 로그인(재시동) 때 한 번 — 꺼져 있던 동안 launchd 가 건너뛴 실행을 따라잡는다 (2026-12-07).
    잠든 맥은 launchd 가 깰 때 놓친 일정을 돌려 주지만, 꺼져 있던 동안의 일정은 버린다(12/04 밤·12/05 아침).
    이미 보낸 글은 sent 표로 걸러지므로 겹치지 않는다. 다룰 회사가 없는 지난 날은 '없음' 요약도 보내지 않는다."""
    global AWAKE_WAIT_MAX
    AWAKE_WAIT_MAX = 3600
    try:
        wait_awake('따라잡기')
    except Asleep as e:
        print(f'  {e} — 따라잡기 건너뜀')
        return 1
    token, chat, on = tg_target()
    if not (token and chat and on) and not dry:
        print('봇 설정 전 — 따라잡기 안 함')
        return 0
    c = connect()
    code = 0
    now_et, now_kst = datetime.now(ET), datetime.now(KST)
    last = am_date(now_et)                         # 아침 요약이 다룰 수 있는 가장 최근 미국 날짜
    if catchup_am(dry, last, c=c):
        code = 1
    if now_et.weekday() < 5 and 7 <= now_et.hour < 16 and not was_sent(c, f'overview:pm:{now_et.date()}'):
        print('· 따라잡기: 오늘 장전 대형주')
        try:
            if run('pm', now_et.date(), dry, False):
                code = 1
        except Exception as e:  # noqa: BLE001
            print(f'  장전 대형주 실패: {e}')
            code = 1
    # 발표 예정: 18시 KST(=ET 04시)부터 그날 장후 발표(ET 16시 ≈ KST 06시) 전까지는 늦게라도 보낸다 (12/07 18시 꺼져 있어 빠짐)
    if now_et.weekday() < 5 and 4 <= now_et.hour < 16 and not was_sent(c, f'upcoming:{now_et.date()}'):
        print('· 따라잡기: 오늘 발표 예정')
        try:
            up_code, past = upcoming(dry, now_et.date())
            if up_code:
                code = 1
        except Exception as e:  # noqa: BLE001
            print(f'  발표 예정 실패: {e}')
            code, past = 1, []
        if past:                                       # 맥이 꺼진 사이 이미 나온 발표 — 같은 양식의 실적 글을 바로 (12/10 CIEN·BIRK·UEC)
            print(f'· 따라잡기: 이미 나온 발표 {", ".join(past)}')
            try:
                if run('am', now_et.date(), dry, False, only=set(past)):
                    code = 1
            except Exception as e:  # noqa: BLE001
                print(f'  이미 나온 발표 실패: {e}')
                code = 1
    code |= call_round(dry)
    try:
        import us_earn_weekly as W                     # 토 10시 주간 정리본: 월 18시 전까지만 늦게라도
        mon = W.week_monday(now_et)
        if W.in_window(mon, now_kst) and not all(was_sent(c, k) for k in W.keys(mon)):
            print('따라잡기: 주간 정리본')
            if W.weekly(dry):
                code = 1
    except Exception as e:  # noqa: BLE001
        print(f'  주간 정리본 실패: {e}')
        code = 1
    return code


def auto(mode: str, dry: bool) -> int:
    """맥 예약 실행: 제대로 깨어 인터넷이 될 때까지 기다린 뒤 am/pm → calls. 도중에 잠들면 깬 뒤 한 번 다시"""
    code = 1
    try:
        for attempt in range(2):
            wait_awake('시작' if not attempt else '도중에 잠들었던 실행 다시')
            reset_calendar()
            now_et = datetime.now(ET)
            if mode == 'pm' and now_et.hour >= 16:
                print('ET 16시 뒤라 장전 실행을 건너뜀 (아침 실행이 같은 날을 다룬다)')
                # 늦게 깨어 장전 글을 건너뛰어도 놓친 아침 요약 따라잡기는 한다
                try:
                    code = catchup_am(dry, am_date(now_et))
                except Exception as e:  # noqa: BLE001
                    print(f'  아침 요약 따라잡기 실패: {e}')
                    code = 1
                return code | call_round(dry)
            d = am_date(now_et) if mode == 'am' else now_et.date()
            if mode == 'pm' and not was_sent(connect(), f'upcoming:{d}'):      # 18시에 맥이 자서 못 보낸 발표 예정
                print('· 따라잡기: 오늘 발표 예정')
                try:
                    upcoming(dry, d)
                except Exception as e:  # noqa: BLE001
                    print(f'  발표 예정 실패: {e}')
            try:
                code = run(mode, d, dry, False, guard=not attempt)
                break
            except Slept as e:
                print(f'  {datetime.now(KST):%H:%M:%S} {e} 수집·글쓰기 도중 맥이 잠듦 — 보내지 않고 깬 뒤 다시')
            except Exception as e:  # noqa: BLE001
                print(f'  실적 글 실패: {type(e).__name__}: {e} — 컨콜 보강은 계속')
                code = 1
                break
        # 놓친 아침 요약은 다음 예약 실행에서 자동으로 따라잡는다. 오늘 본 실행과 겹치지 않게 exclude로 빼고,
        # 중복 키 overview:am:날짜가 있어 이미 보낸 날은 다시 보내지 않는다
        try:
            upto = am_date(datetime.now(ET))
            if catchup_am(dry, upto, exclude=(d if mode == 'am' else None)):
                code = 1
        except Exception as e:  # noqa: BLE001
            print(f'  아침 요약 따라잡기 실패: {e}')
            code = 1
        m = marks()
        code |= call_round(dry)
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
        try:
            code = run('am', d or am_date(now_et), dry, force, only)
        except Exception as e:  # noqa: BLE001
            print(f'  실적 글 실패: {type(e).__name__}: {e} — 컨콜 보강은 계속')
            code = 1
        code |= call_round(dry)
        return code
    if cmd == 'pm':
        if not d and now_et.hour >= 16:
            print('ET 16시 뒤라 장전 실행을 건너뜀')
            return 0
        try:
            code = run('pm', d or now_et.date(), dry, force, only)
        except Exception as e:  # noqa: BLE001
            print(f'  실적 글 실패: {type(e).__name__}: {e} — 컨콜 보강은 계속')
            code = 1
        code |= call_round(dry)
        return code
    if cmd == 'calls':
        return calls(dry, True) if force else call_round(dry)
    if cmd == 'catchup':                          # 맥 로그인 때 한 번 (launchd usearn-catchup, RunAtLoad)
        return catchup(dry)
    if cmd == 'upcoming':                         # 맥 예약 18:00 (월~금). 잠든 맥이면 3시간까지 기다리고, 넘으면 접음
        if not d:
            global AWAKE_WAIT_MAX
            AWAKE_WAIT_MAX = 3 * 3600
            try:
                wait_awake('발표 예정 알림')
            except Asleep as e:
                print(f'  {e} — 오늘 발표 예정 알림 건너뜀')
                return 1
        code = upcoming(dry, d, force)[0]
        return code if d else code | call_round(dry)      # 녹취록을 하루 세 번(아침, 18시, 밤) 확인한다
    if cmd == 'weekly':                           # 맥 예약 토 10:00. 글은 us_earn_weekly.py
        import us_earn_weekly as W
        if not d:
            try:
                wait_awake('주간 정리본')
            except Asleep as e:
                print(f'  {e} (월요일 18시 전에 맥을 켜면 따라잡기가 보냄)')
                return 1
        return W.weekly(dry, d, force)
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main())
