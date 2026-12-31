"""
장 마감 데일리 텔레그램 자동 발송 — 네이버 종목별 수급(KRX+NXT 통합)이 들어오자마자.

live.py 가 `collect_naver.py flow --if-new` 로 그날 수급을 새로 받으면 이 스크립트를 띄운다(보통 20:40 전후).
daily.py 저녁 실행도 장 마감 데일리 뒤에 한 번 부른다(live 쪽이 놓쳤을 때). 보낸 날은 logs/daily/YYMMDD/tg/sent.txt 로 한 번만.

  1) 그날 수급이 들어왔는지(flow_daily 마지막 거래일에 500종목 이상, 전 거래일의 95% 이상)
  2) daily_close.py → daily_story.py(테마·장후 공시·외국인·정기변경) → daily_judge.py(판단 줄, 전날 '내일 볼 것' 점검)
     → daily_page.py(데일리 탭) → daily_report.py(차트, PDF) → daily_tg.py --send → publish.py → daily_slack.py --send
     (2026-12-30: 판단 줄 앞에 nh_reason.py 가 신고가 종목마다 이유를 찾아 둔다)
  2026-12-10 사용자 결정: 노션 요약은 그만두고 데일리 탭을 정리본으로 매일 쌓아 다음 날 판단에 쓰고, 텔레그램은 같은 양식으로
  늦게 들어온 날(CUTOFF 넘김)은 텔레그램만 보내지 않고 탭·판단 줄은 쌓는다 — 새벽에 전날 글이 오지 않게. 2026-12-10 사용자 결정: '네이버 받자마자(~20:45)'
  날짜 = flow_daily 의 마지막 거래일 (지금 시각 날짜 아님). 끝낸 날 표시는 tg/sent.txt(보냄) 또는 tg/built.txt(늦어서 탭만)

  python3 daily_send.py              # 수급이 마지막으로 들어온 거래일
  python3 daily_send.py --no-close   # daily_close 는 방금 돌았음 (daily.py 에서)
  python3 daily_send.py --force      # 끝낸 표시·지난 날·수급 수 확인 무시 (늦은 날 텔레그램까지 보내려면 --send)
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
    log = open(LOG_DIR / f'daily_send_{now:%Y%m%d}.log', 'a', encoding='utf-8')
    w = lambda s: (log.write(f'{datetime.now():%H:%M:%S} {s}\n'), log.flush())  # noqa: E731
    lock = open(LOG_DIR / 'daily_send.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        w('다른 발송이 도는 중 — 끝냄')
        return 0
    # 날짜는 지금 시각이 아니라 '수급이 마지막으로 들어온 거래일'. 12/10 은 맥이 저녁 내내 자서 수급이 00:07 에 들어왔는데,
    # 지금 날짜(12/11)로 찾다가 0종목이라 탭·판단 줄이 통째로 빠졌다 (2026-12-11 고침)
    conn = sqlite3.connect(DB)
    d = conn.execute('SELECT MAX(date) FROM flow_daily').fetchone()[0]
    n = conn.execute('SELECT COUNT(*) FROM flow_daily WHERE date = ?', (d,)).fetchone()[0]
    prev = conn.execute('SELECT COUNT(*) FROM flow_daily WHERE date = (SELECT MAX(date) FROM flow_daily WHERE date < ?)',
                        (d,)).fetchone()[0]
    day = datetime.strptime(d, '%Y-%m-%d').date()
    out = ROOT / 'logs' / 'daily' / day.strftime('%y%m%d') / 'tg'
    if ((out / 'sent.txt').exists() or (out / 'built.txt').exists()) and not force:
        w(f'{d} 이미 끝냄')
        return 0
    if (now.date() - day).days > 4 and not force:          # 오래된 날은 손으로만 (--force)
        w(f'{d} 너무 지난 날 — 건너뜀')
        return 0
    if (n < MIN_ROWS or n < prev * .95) and not force:          # 받는 도중(종목 순서대로 쌓임)이면 기다림
        w(f'{d} 종목별 수급 {n}/{prev}종목 — 아직 아님')
        return 0
    # 텔레그램은 그날 CUTOFF 까지만. 늦게 들어온 날도 탭·판단 줄은 쌓는다 (다음 날 판단에 쓰므로)
    send = '--send' in sys.argv or (now.date() == day and now.time() <= CUTOFF)
    w(f'{d} 수급 {n}종목 들어옴 → ' + ('발송 시작' if send else f'{CUTOFF:%H:%M} 넘어 탭·판단 줄만 (텔레그램 안 보냄)'))
    steps = ([] if '--no-close' in sys.argv else [['daily_close.py', d]]) + [
        ['daily_story.py', d, '--fresh'],     # 테마·장후 공시·외국인·정기변경 (KIS 분봉·뉴스, 1분 안팎)
        ['nh_reason.py', d],                  # 신고가 종목마다 이유 (claude -p 웹 검색, 2~4분). 모델이 막혀도 숫자로 채움
        ['daily_judge.py', d],                # 판단 줄 (claude -p, 3분 안팎) — 실패해도 자동 결론으로 보냄
        ['daily_page.py', d],                 # 데일리 탭 JSON 에 판단 줄·이야기·신고가 이유 얹기
        ['daily_report.py', d],               # 차트와 PDF
        ['daily_tg.py', d] + (['--send'] if send else []),   # 짧은 글 + 차트 + PDF (늦은 날은 글만 만들어 둠)
        ['publish.py'],                       # 탭 배포 (텔레그램 링크가 몇 분 안에 열리게). 슬랙이 다시 시도하며 기다려도 늦지 않게 먼저
        ['daily_slack.py', d] + ([] if '--no-slack' in sys.argv else ['--send'])]   # 슬랙 #시장 에 하루 한 글. 끊기면 18분까지 다시 시도
    for args in steps:
        w('--- ' + ' '.join(args))
        try:
            rc = subprocess.run([sys.executable, *args], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                timeout=2400 if args[0] == 'daily_slack.py' else 1200).returncode
        except subprocess.TimeoutExpired:
            rc = 124
        if args[0] == 'daily_close.py' and rc not in (0, 3):
            w(f'daily_close 실패({rc}) — 보내지 않음')
            return 1
        if args[0] in ('daily_story.py', 'nh_reason.py', 'daily_judge.py', 'daily_page.py', 'daily_report.py', 'daily_slack.py', 'publish.py') and rc != 0:
            w(f'{args[0]} 실패({rc}) — 다음 단계로')
        if args[0] == 'daily_tg.py' and rc != 0:
            w(f'발송 실패({rc})')
            return 1
    if not send:
        out.mkdir(parents=True, exist_ok=True)
        (out / 'built.txt').write_text(datetime.now().isoformat(timespec='seconds'), encoding='utf-8')
    w('끝')
    return 0


if __name__ == '__main__':
    sys.exit(main())
