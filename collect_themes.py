"""
네이버 증권 테마 → db/dashboard.db naver_theme (테마 번호·이름·종목·편입 이유)

데일리 '오늘 시장 이야기'(daily_story.py)가 양자·로봇처럼 업종보다 좁은 묶음으로 움직임을 보려고 쓴다.
네이버 새 화면(m.stock.naver.com)이 쓰는 JSON 을 읽는다. 테마 약 260개 × 요청 1번, 2분 남짓.
구성은 자주 안 바뀌니 하루 한 번(아침)이면 된다. 같은 날 다시 돌리면 건너뛴다(--force 로 다시).

  python3 collect_themes.py
  python3 collect_themes.py --force
"""
import argparse
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'db' / 'dashboard.db'
API = 'https://m.stock.naver.com/api/stocks/theme'
H = {'User-Agent': 'Mozilla/5.0'}
GAP = 0.25

DDL = """CREATE TABLE IF NOT EXISTS naver_theme (
    no INTEGER NOT NULL, name TEXT NOT NULL, code TEXT NOT NULL, reason TEXT, updated TEXT NOT NULL,
    PRIMARY KEY (no, code))"""


def get(url, params):
    for i in range(3):
        try:
            r = requests.get(url, params=params, headers=H, timeout=15)
            if r.status_code == 200:
                return r.json()
        except (requests.RequestException, ValueError):
            pass
        time.sleep(1 + i)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--force', action='store_true')
    a = ap.parse_args()
    conn = sqlite3.connect(DB)
    conn.execute(DDL)
    today = date.today().isoformat()
    last = conn.execute('SELECT MAX(updated) FROM naver_theme').fetchone()[0]
    if last == today and not a.force:
        print('오늘 이미 받음')
        return 0
    themes, page = [], 1
    while True:
        j = get(API, {'page': page, 'pageSize': 100})
        if not j or not j.get('groups'):
            break
        themes += [(g['no'], g['name']) for g in j['groups']]
        if len(themes) >= (j.get('totalCount') or 0):
            break
        page += 1
    if len(themes) < 100:
        print(f'테마 목록이 이상함({len(themes)}개), 그만둠')
        return 1
    rows, bad = [], 0
    for no, name in themes:
        j = get(f'{API}/{no}', {'page': 1, 'pageSize': 100})
        time.sleep(GAP)
        if not j:
            bad += 1
            continue
        why = j.get('themeItemInfoMap') or {}
        for s in j.get('stocks') or []:
            c = s.get('itemCode')
            if c and len(c) == 6:
                rows.append((no, name, c, (why.get(c) or '').strip() or None, today))
    if bad > len(themes) * .2:
        print(f'테마 상세 실패가 많음({bad}/{len(themes)}), 저장 안 함')
        return 1
    with conn:
        conn.execute('DELETE FROM naver_theme')
        conn.executemany('INSERT OR REPLACE INTO naver_theme VALUES (?,?,?,?,?)', rows)
    print(f'테마 {len(themes)}개 · 종목 연결 {len(rows)}줄 (실패 {bad})')
    return 0


if __name__ == '__main__':
    sys.exit(main())
