"""
공부 리스트 알림 — 하루 한 통, 바뀐 것만 → @beomjun_stock_bot (docs/tier-list-plan.md 2-5, 4단계)

  python3 list_bot.py            # 글만 출력 (보내지 않음, 장부에도 안 남김)
  python3 list_bot.py --send     # 보내고, 보낸 것을 db/list.db bot_sent 에 남김 (같은 날 다시 불러도 같은 글을 또 보내지 않는다)

무엇을 (list.json = 이 컴퓨터용 전체본, 자동 티어 기준 — 규칙이 바꾼 것만 알린다)
  1) 새로 1티어: 리스트 밖이나 다른 티어에 있다가 오늘 1티어가 된 종목 (build_list.py 의 chg: new·up)
  2) 2티어로 승급: 3티어에서 2티어로 올라간 종목
  3) 다음 행동 날짜 도래: 내 메모의 날짜가 오늘이거나 지난 종목 (제외한 종목 빼고). 끝낼 때까지 하루 한 번씩 다시 알린다
바뀐 게 없으면 보내지 않는다. 판단 재료일 뿐 매매 권유가 아니다 — 글은 사실(신호·숫자·내 메모)만 쓴다.

부를 때: daily.py 에서 build_list.py 가 끝난 뒤 한 번 (맥이 깨 있는 아침·마감 뒤). 봇·방은 PQC 봇(bot.py)과 같다:
STOCK_TG_TOKEN·STOCK_TG_CHAT, 없으면 ~/stock-dashboard/.env 의 TELEGRAM_BOT_TOKEN·TELEGRAM_CHAT_ID (config.py 가 .env 를 환경변수로 올린다).
"""

import argparse
import html
import json
import os
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path

import list_notes as LN

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'public' / 'data' / 'list.json'
BOOK = ROOT / 'db' / 'list.db'
LINK = 'https://kimbob0604-cmyk.github.io/beoms-dashboard/list.html'
LIMIT = 3900            # 텔레그램 한 통 4,096자
TOP = 8                 # 묶음마다 이만큼만, 나머지는 '외 N종목'
CHIPS = 2


def md(d: str) -> str:
    return f'{int(d[5:7])}/{int(d[8:10])}'


def eok(v) -> str:
    if v is None:
        return '–'
    return f'{int(v // 10000)}조 {v % 10000:,.0f}억' if v >= 10000 else f'{v:,.0f}억'


def esc(s) -> str:
    return html.escape(str(s or ''), quote=False)


def line(r: dict, extra: str = '') -> str:
    shown = [s for s in r.get('sig', []) if s['k'] not in ('ir',)][:CHIPS]
    chips = ', '.join(f"{esc(s['t'])} {md(s['d'])}" for s in shown)
    head = f"• <b>{esc(r['n'])}</b> · 시총 {eok(r.get('mc'))}"
    return head + (f' · {chips}' if chips else '') + (f' {extra}' if extra else '')


def pick(data: dict) -> dict:
    """list.json → 알릴 종목 묶음 (자동 티어 기준)"""
    new1, up2 = [], []
    for r in data.get('stocks', []):
        a = r.get('auto')
        if a == 1 and r.get('chg') in ('new', 'up'):
            new1.append(r)
        elif a == 2 and r.get('chg') == 'up':
            up2.append(r)
    key = lambda r: -(r.get('mc') or 0)  # noqa: E731
    return {'new1': sorted(new1, key=key), 'up2': sorted(up2, key=key)}


def compose(data: dict, notes: dict, today: str, sent: set = frozenset(), link: bool = True):
    """(글, 이번에 보내는 키 목록). 보낼 게 없으면 (None, [])"""
    day = data.get('date', today)
    g = pick(data)
    names = {r['c']: r for r in data.get('stocks', [])}
    keys, sections = [], []

    def add(title: str, items: list, fmt):
        items = [(k, x) for k, x in items if k not in sent]
        if not items:
            return
        rows = [fmt(x) for _, x in items[:TOP]]
        if len(items) > TOP:
            rows.append(f'외 {len(items) - TOP}종목')
        sections.append(f'<b>{title}</b> ({len(items)})\n' + '\n'.join(rows))
        keys.extend(k for k, _ in items)

    add('새로 1티어', [(f"t1:{r['c']}:{day}", r) for r in g['new1']],
        lambda r: line(r, f"[{r['was']}→1티어]" if r.get('was') else '[새로 들어옴]'))
    add('2티어로 승급', [(f"up:{r['c']}:{day}", r) for r in g['up2']], lambda r: line(r, '[3→2티어]'))

    due = []
    for c, n in LN.due_list(notes, today):
        due.append((f"due:{c}:{n['due']}:{today}", (c, n)))

    def due_fmt(x):
        c, n = x
        r = names.get(c, {})
        late = (date.fromisoformat(today) - date.fromisoformat(n['due'])).days
        when = '오늘' if late == 0 else f'{late}일 지남'
        why = f" · 왜: {esc(n['why'])[:40]}" if n.get('why') else ''
        return f"• <b>{esc(r.get('n') or c)}</b> [{esc(n.get('status', ''))}] {esc(n.get('next') or '다음 행동')} — {md(n['due'])} ({when}){why}"
    add('다음 행동 날짜', due, due_fmt)

    if not sections:
        return None, []
    head = f'<b>공부 리스트</b> {md(day)}' + ('' if day == today else f' (리스트 기준일, 오늘 {md(today)})')
    text = '\n\n'.join([head, *sections]) + (f'\n\n{LINK}' if link else '')
    return (text if len(text) <= LIMIT else text[:LIMIT - 1] + '…'), keys


def load_sent(path: Path = None) -> set:
    path = path or BOOK
    if not path.exists():
        return set()
    conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        if not conn.execute("select 1 from sqlite_master where name = 'bot_sent'").fetchone():
            return set()
        return {r[0] for r in conn.execute('select k from bot_sent')}
    finally:
        conn.close()


def mark_sent(keys: list, path: Path = None) -> None:
    path = path or BOOK
    now = datetime.now().strftime('%Y-%m-%d %H:%M')
    conn = sqlite3.connect(path)
    with conn:
        conn.execute('create table if not exists bot_sent (k text primary key, at text)')
        conn.executemany('insert or replace into bot_sent values (?, ?)', [(k, now) for k in keys])
    conn.close()


def target():
    import config  # noqa: F401  (.env 를 환경변수로 올린다)
    tok = os.environ.get('STOCK_TG_TOKEN') or os.environ.get('TELEGRAM_BOT_TOKEN')
    chat = os.environ.get('STOCK_TG_CHAT') or os.environ.get('TELEGRAM_CHAT_ID')
    return tok, chat


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='공부 리스트 알림 (기본은 글만 출력)')
    ap.add_argument('--send', action='store_true', help='텔레그램으로 실제 발송')
    a = ap.parse_args(argv)
    try:
        data = json.loads(DATA.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        print('public/data/list.json 이 없습니다 (build_list.py 먼저)', file=sys.stderr)
        return 1
    today = date.today().isoformat()
    text, keys = compose(data, LN.load(), today, load_sent())
    if text is None:
        print('바뀐 것 없음 — 안 보냄')
        return 0
    print(text)
    if not a.send:
        print(f'\n(글만 출력, {len(text)}자 — 보내려면 --send)')
        return 0
    tok, chat = target()
    if not tok or not chat:
        print('봇 열쇠·방(STOCK_TG_TOKEN·STOCK_TG_CHAT 또는 TELEGRAM_BOT_TOKEN·TELEGRAM_CHAT_ID)이 없어 안 보냄', file=sys.stderr)
        return 1
    from tg_notify import send
    try:
        send(text, tok, chat)
    except Exception as e:  # requests 오류·텔레그램 거절 — 장부에 안 남겨서 다음 실행이 다시 시도한다
        print(f'텔레그램 전송 실패: {e}', file=sys.stderr)
        return 1
    mark_sent(keys)
    print(f'보냄 ({len(text)}자, {len(keys)}건)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
