"""
앞뒤 거래일 이름표. 장 마감 글이 금요일이나 휴장 전날에도 '내일 볼 것'이라고 적던 것을 고침 (2026-12-31)

다음 거래일은 한국투자증권 국내휴장일조회(collectors/kis.open_days)로 찾고 .cache/next_open.json 에 적어 하루 한 번만 묻는다.
못 물으면 날짜를 어림하지 않고 '다음 거래일'이라고 쓴다.
"""
import json
from datetime import date, timedelta
from pathlib import Path

CACHE = Path(__file__).resolve().parent / '.cache' / 'next_open.json'


def _ask(d):
    import requests
    import config  # noqa: F401  (.env → 환경변수)
    from collectors import kis
    s = requests.Session()
    days = kis.open_days(s, kis.token(s), d.replace('-', ''))
    return min((x for x, is_open in days.items() if is_open and x > d), default=None)


def next_open(d, ask=_ask):
    """d 다음 거래일 'YYYY-MM-DD'. 모르면 None (다음에 다시 묻는다)"""
    try:
        known = json.loads(CACHE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        known = {}
    if known.get(d):
        return known[d]
    try:
        n = ask(d)
    except Exception as e:                                   # 이름표 하나 때문에 장 마감 글이 멈추면 안 된다. 오류 글에 열쇠가 섞일 수 있어 종류만
        print(f'다음 거래일 조회 실패 {type(e).__name__}')
        return None
    if n:
        CACHE.parent.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps(dict(sorted({**known, d: n}.items())[-30:])), encoding='utf-8')
    return n


def day(d):
    x = date.fromisoformat(d)
    return f"{x.month}/{x.day}({'월화수목금토일'[x.weekday()]})"


def next_label(d, nxt):
    """'내일', '1/4(월)', 모르면 '다음 거래일'"""
    if not nxt:
        return '다음 거래일'
    return '내일' if date.fromisoformat(nxt) - date.fromisoformat(d) == timedelta(days=1) else day(nxt)


def prev_label(d, prev):
    """'어제', '12/30(수)', 모르면 '앞 거래일'"""
    if not prev:
        return '앞 거래일'
    return '어제' if date.fromisoformat(d) - date.fromisoformat(prev) == timedelta(days=1) else day(prev)
