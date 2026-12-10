"""
장 마감 데일리 텔레그램 자동 발송 — 네이버 종목별 수급(KRX+NXT 통합)이 들어오자마자.

live.py 가 저녁에 `collect_naver.py flow --if-new` 로 그날 수급을 새로 받으면 이 스크립트를 띄운다(보통 20:40 전후).
daily.py 저녁 실행도 장 마감 데일리 뒤에 한 번 부른다(live 쪽이 놓쳤을 때). 보낸 날은 logs/daily/YYMMDD/tg/sent.txt 로 한 번만.

  1) 그날 수급이 들어왔는지(flow_daily 에 오늘 날짜 500종목 이상)
  2) daily_close.py → daily_story.py(테마·장후 공시·외국인·정기변경) → daily_judge.py(판단 줄, 전날 '내일 볼 것' 점검)
     → daily_page.py(데일리 탭) → daily_tg.py --send(탭과 같은 순서) → publish.py
  2026-12-10 사용자 결정: 노션 요약은 그만두고 데일리 탭을 정리본으로 매일 쌓아 다음 날 판단에 쓰고, 텔레그램은 같은 양식으로
  늦게 들어온 날(CUTOFF 넘김)은 보내지 않는다 — 새벽에 전날 글이 오지 않게. 2026-12-10 사용자 결정: '네이버 받자마자(~20:45)'

  python3 daily_send.py              # 오늘
  python3 daily_send.py --no-close   # daily_close 는 방금 돌았음 (daily.py 에서)
  python3 daily_send.py --force      # 시각·보낸 표시 무시
"""
import fcntl
import sqlite3
import subprocess
import sys
from datetime import datetime, time as dtime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'db' / 'dashboard.db'
LOG_DIR = ROOT / 'logs'
CUTOFF = dtime(23, 30)
MIN_ROWS = 500


def main() -> int:
    force = '--force' in sys.argv
    now = datetime.now()
    d = now.strftime('%Y-%m-%d')
    log = open(LOG_DIR / f'daily_send_{now:%Y%m%d}.log', 'a', encoding='utf-8')
    w = lambda s: (log.write(f'{datetime.now():%H:%M:%S} {s}\n'), log.flush())  # noqa: E731
    lock = open(LOG_DIR / 'daily_send.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        w('다른 발송이 도는 중 — 끝냄')
        return 0
    if (ROOT / 'logs' / 'daily' / now.strftime('%y%m%d') / 'tg' / 'sent.txt').exists() and not force:
        w('오늘은 이미 보냄')
        return 0
    if now.weekday() >= 5 and not force:
        return 0
    if now.time() > CUTOFF and not force:
        w(f'{CUTOFF:%H:%M} 넘음 — 보내지 않음')
        return 0
    conn = sqlite3.connect(DB)
    n = conn.execute('SELECT COUNT(*) FROM flow_daily WHERE date = ?', (d,)).fetchone()[0]
    prev = conn.execute('SELECT COUNT(*) FROM flow_daily WHERE date = (SELECT MAX(date) FROM flow_daily WHERE date < ?)',
                        (d,)).fetchone()[0]
    if (n < MIN_ROWS or n < prev * .95) and not force:          # 받는 도중(종목 순서대로 쌓임)이면 기다림
        w(f'오늘 종목별 수급 {n}/{prev}종목 — 아직 아님')
        return 0
    w(f'수급 {n}종목 들어옴 → 발송 시작')
    steps = ([] if '--no-close' in sys.argv else [['daily_close.py']]) + [
        ['daily_story.py', d, '--fresh'],     # 테마·장후 공시·외국인·정기변경 (KIS 분봉·뉴스, 1분 안팎)
        ['daily_judge.py', d],                # 판단 줄 (claude -p, 3분 안팎) — 실패해도 자동 결론으로 보냄
        ['daily_page.py', d],                 # 데일리 탭 JSON 에 판단 줄·이야기 얹기
        ['daily_tg.py', d, '--send'],         # 탭과 같은 순서로 텔레그램
        ['publish.py']]                       # 탭 배포 (텔레그램 링크가 몇 분 안에 열리게)
    for args in steps:
        w('--- ' + ' '.join(args))
        try:
            rc = subprocess.run([sys.executable, *args], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                timeout=1200).returncode
        except subprocess.TimeoutExpired:
            rc = 124
        if args[0] == 'daily_close.py' and rc not in (0, 3):
            w(f'daily_close 실패({rc}) — 보내지 않음')
            return 1
        if args[0] in ('daily_story.py', 'daily_judge.py', 'daily_page.py', 'publish.py') and rc != 0:
            w(f'{args[0]} 실패({rc}) — 다음 단계로')
        if args[0] == 'daily_tg.py' and rc != 0:
            w(f'발송 실패({rc})')
            return 1
    w('끝')
    return 0


if __name__ == '__main__':
    sys.exit(main())
