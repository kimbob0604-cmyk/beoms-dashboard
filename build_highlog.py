"""
신고가 사유와 미장 신고가 장부 → db/highs.db, public/data/high_us/{거래일}.json, high_reason/{거래일}.json, high_status.json

국장 신고가 목록과 숫자는 build_newhigh.py 가 가격 이력으로 계산한 것이 원본이다. 여기서는
  - 미장: 뮤즈가 덮어쓰는 us-highs.json 을 거래일별로 쌓는다 (원본 파일에는 지난 날이 남지 않는다)
  - 국장: 뮤즈가 kr-highs.json 을 내보내면 종목별 '사유'만 받아 얹는다. 종목 수는 바꾸지 않는다
형식은 docs/high-cover.md.

규칙
  중복     (시장, 거래일, 종목) 하나에 한 줄. 같은 거래일을 다시 받으면 그날 목록을 새 것으로 바꾼다
  사유     나중 수집의 '원인 미확인' 은 이미 분류된 사유를 지우지 못한다. 바뀐 사유는 reason_log 에 남긴다
  실패     파일이 없거나 깨졌거나 이상하면 직전 값을 그대로 두고 high_status.json 에 실패만 적는다
  공개     publish.py 배포 목록에 없으므로 이 컴퓨터에서만 보인다

  python3 build_highlog.py            # 두 시장 모두. 실패가 있으면 1
"""

import json
import os
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'db' / 'highs.db'
DATA = ROOT / 'public' / 'data'
SRC = Path(os.environ.get('HIGH_SRC_DIR') or Path.home() / 'agent_workspace' / '01_working')
FILES = {'us': 'us-highs.json', 'kr': 'kr-highs.json'}
OPTIONAL = {'kr'}                 # 아직 내보내지 않는 파일: 한 번도 받은 적이 없으면 없는 것이 정상이다
UNKNOWN = '원인 미확인'
SHRINK = 0.5                      # 같은 거래일을 다시 받았는데 종목이 절반 아래로 줄면 덜 받은 것으로 본다
RECENT = 20
KST = timezone(timedelta(hours=9))

SCHEMA = """
CREATE TABLE IF NOT EXISTS day (market TEXT, date TEXT, generated_at TEXT, source TEXT, n INTEGER, PRIMARY KEY (market, date));
CREATE TABLE IF NOT EXISTS item (market TEXT, date TEXT, code TEXT, body TEXT, PRIMARY KEY (market, date, code));
CREATE TABLE IF NOT EXISTS reason (market TEXT, date TEXT, code TEXT, cat TEXT, url TEXT, at TEXT, PRIMARY KEY (market, date, code));
CREATE TABLE IF NOT EXISTS reason_log (market TEXT, date TEXT, code TEXT, cat TEXT, url TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS run (market TEXT PRIMARY KEY, last_try TEXT, last_ok TEXT, ok INTEGER, error TEXT);
"""


class Bad(ValueError):
    """받은 파일을 쓰면 안 되는 이유"""


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _url(v) -> str:
    """http(s) 주소만. 화면에서 링크가 되므로 다른 꼴은 버린다"""
    v = v.strip() if isinstance(v, str) else ''
    try:
        p = urlparse(v)
    except ValueError:
        return ''
    return v if p.scheme in ('http', 'https') and p.netloc else ''


def parse(raw, market: str, now: datetime) -> dict:
    """원본 JSON → {date, at, source, items: [{c, n, …, cat, url, rat}]}. 못 쓰는 파일이면 Bad"""
    if not isinstance(raw, dict) or raw.get('schemaVersion') != 1:
        raise Bad('형식 번호가 1이 아님')
    if str(raw.get('market', '')).lower() != market:
        raise Bad(f"시장이 {market} 가 아님")
    try:
        d = date.fromisoformat(raw['tradingDate'])
        at = datetime.fromisoformat(raw['generatedAt'])
    except (KeyError, TypeError, ValueError):
        raise Bad('거래일이나 수집 시각을 읽지 못함') from None
    at = at if at.tzinfo else at.replace(tzinfo=KST)
    if d > now.astimezone(KST).date() or at > now + timedelta(minutes=10):
        raise Bad('거래일이나 수집 시각이 미래임')
    if d.weekday() >= 5:
        raise Bad('거래일이 주말임')
    rows = raw.get('items')
    if not isinstance(rows, list) or not rows:
        raise Bad('종목이 하나도 없음')
    out = {}
    for x in rows:
        code = str(x.get('symbol') or '').strip() if isinstance(x, dict) else ''
        name = str(x.get('name') or '').strip() if code else ''
        if not code or not name:
            raise Bad('종목코드나 이름이 빈 줄이 있음')
        y = {'c': code, 'n': name, 'w': x.get('sector') or '', 'i': x.get('industry') or '',
             'ix': [str(v) for v in x.get('indexes') or []], 'p': _num(x.get('price')), 'ch': _num(x.get('changePct')),
             'cat': str(x.get('reasonCategory') or UNKNOWN).strip(), 'url': _url(x.get('reasonUrl')),
             'rat': x.get('reasonCheckedAt') or at.isoformat()}
        if market == 'us':
            if not (x.get('is52WeekHigh') or x.get('is50DayHigh')):
                raise Bad(f'{code}: 신고가 표시가 없음')
            y['ax'] = 'w52' if x.get('is52WeekHigh') else 'd50'
            old = out.get(code)
            if old and old['ax'] == 'w52':      # 같은 종목이 두 번이면 더 높은 축을 남긴다
                continue
        out[code] = y
    return {'date': d.isoformat(), 'at': at.isoformat(), 'source': str(raw.get('source') or ''), 'items': list(out.values())}


def store(conn, market: str, new: dict) -> bool:
    """장부에 넣는다. 이미 받은 것이면 False. 덜 받은 것 같으면 Bad"""
    d = new['date']
    old = conn.execute('SELECT generated_at, n FROM day WHERE market = ? AND date = ?', (market, d)).fetchone()
    if old:
        if datetime.fromisoformat(old[0]) >= datetime.fromisoformat(new['at']):
            return False
        if len(new['items']) < old[1] * SHRINK:
            raise Bad(f"{d} 종목이 {old[1]}개에서 {len(new['items'])}개로 줄어듦")
    with conn:
        conn.execute('INSERT OR REPLACE INTO day VALUES (?, ?, ?, ?, ?)', (market, d, new['at'], new['source'], len(new['items'])))
        conn.execute('DELETE FROM item WHERE market = ? AND date = ?', (market, d))
        for x in new['items']:
            body = {k: v for k, v in x.items() if k not in ('cat', 'url', 'rat')}
            conn.execute('INSERT INTO item VALUES (?, ?, ?, ?)', (market, d, x['c'], json.dumps(body, ensure_ascii=False)))
            had = conn.execute('SELECT cat, url FROM reason WHERE market = ? AND date = ? AND code = ?', (market, d, x['c'])).fetchone()
            if had and (had == (x['cat'], x['url']) or (x['cat'] == UNKNOWN and had[0] != UNKNOWN)):
                continue
            row = (market, d, x['c'], x['cat'], x['url'], x['rat'])
            conn.execute('INSERT OR REPLACE INTO reason VALUES (?, ?, ?, ?, ?, ?)', row)
            conn.execute('INSERT INTO reason_log VALUES (?, ?, ?, ?, ?, ?)', row)
    return True


def ingest(conn, market: str, path: Path, now: datetime) -> str:
    """파일 하나를 받아 장부에 넣고 결과를 run 에 적는다. 돌려주는 값은 실패 이유 (성공이면 '')"""
    prev = conn.execute('SELECT last_ok FROM run WHERE market = ?', (market,)).fetchone()
    if not path.exists() and market in OPTIONAL and not prev:
        return ''
    ok, err = prev[0] if prev else None, ''
    stamp = now.astimezone(KST).isoformat(timespec='seconds')
    try:
        new = parse(json.loads(path.read_text(encoding='utf-8')), market, now)
        if store(conn, market, new) or not ok:
            ok = stamp
    except Bad as e:
        err = str(e)
    except FileNotFoundError:
        err = '파일이 없음'
    except (OSError, ValueError, TypeError, AttributeError) as e:
        print(f'  {path.name}: {type(e).__name__} {e}')          # 자세한 이유는 로그에만
        err = '파일을 읽지 못함'
    with conn:
        conn.execute('INSERT OR REPLACE INTO run VALUES (?, ?, ?, ?, ?)', (market, stamp, ok, int(not err), err))
    return err


def write_json(path: Path, obj) -> None:
    """임시 파일에 다 쓴 뒤 바꿔치기한다 (쓰다 끊겨도 직전 파일이 남는다)"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    tmp.replace(path)


def export(conn, data: Path = DATA) -> None:
    days = {m: conn.execute('SELECT date, generated_at, source, n FROM day WHERE market = ? ORDER BY date', (m,)).fetchall() for m in FILES}
    for j, (d, at, source, n) in enumerate(days['us']):
        why = {c: (cat, url) for c, cat, url in conn.execute("SELECT code, cat, url FROM reason WHERE market = 'us' AND date = ?", (d,))}
        span = [x[0] for x in days['us'][max(0, j - RECENT + 1):j + 1]]
        seen = dict(conn.execute("SELECT code, COUNT(*) FROM item WHERE market = 'us' AND date BETWEEN ? AND ? GROUP BY code", (span[0], d)))
        items = [{**json.loads(b), 'cat': why[c][0], 'url': why[c][1], 'n20': seen[c]} for c, b in
                 conn.execute("SELECT code, body FROM item WHERE market = 'us' AND date = ? ORDER BY code", (d,))]
        write_json(data / 'high_us' / f'{d}.json', {'date': d, 'at': at, 'source': source, 'days': len(span), 'since': days['us'][0][0], 'items': items})
    for d, at, source, n in days['kr']:
        rows = conn.execute("SELECT r.code, r.cat, r.url FROM reason r JOIN item i USING (market, date, code) WHERE market = 'kr' AND date = ?", (d,))
        write_json(data / 'high_reason' / f'{d}.json', {'date': d, 'at': at, 'source': source, 'n': n, 'r': {c: [cat, url] for c, cat, url in rows}})
    status = {}
    for m in FILES:
        r = conn.execute('SELECT last_try, last_ok, ok, error FROM run WHERE market = ?', (m,)).fetchone()
        status[m] = {'dates': [x[0] for x in reversed(days[m])], 'try': r[0], 'last_ok': r[1], 'ok': bool(r[2]), 'error': r[3]} if r else None
    write_json(data / 'high_status.json', status)


def connect(path: Path = DB):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.executescript(SCHEMA)
    return conn


def main() -> int:
    conn, bad = connect(), 0
    now = datetime.now(KST)
    for m, name in FILES.items():
        err = ingest(conn, m, SRC / name, now)
        last = conn.execute('SELECT date, n FROM day WHERE market = ? ORDER BY date DESC LIMIT 1', (m,)).fetchone()
        have = f'{last[0]} {last[1]}종목' if last else '받은 자료 없음'
        print(f"{m}: {f'실패 ({err}), 직전 값 유지: ' if err else ''}{have}")
        bad += bool(err)
    export(conn)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
