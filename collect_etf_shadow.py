"""
ETF 수집: KRX ETF 일별과 운용사 구성종목(PDF)을 shadow 저장소(db/etf_shadow.db)에 쌓는다.

2026-12-26 에 KBJ 컨테이너와 Docker 를 내린 뒤로 ETF 기계적 수급(build_etf_flow.py)의 원천은 이 저장소다.
KBJ 에서 평일 08:00(구성종목), 08:05(KRX 일별)에 돌던 두 작업을 daily.py 가 이 파일 하나로 부른다.
수집기 본체는 collectors/etf_shadow (KBJ 수집기와 엔진 이식본)이고, 이 파일은 언제 무엇을 받을지만 정한다.

  python3 collect_etf_shadow.py                  # 빠진 거래일의 KRX ETF 일별 + 오늘 구성종목(하루 한 번)
  python3 collect_etf_shadow.py --no-holdings    # KRX ETF 일별만
  python3 collect_etf_shadow.py --no-daily       # 구성종목만
  python3 collect_etf_shadow.py --force          # 오늘 이미 받았어도, 08시 전이어도 구성종목을 다시 받는다
  python3 collect_etf_shadow.py --date 2026-12-24   # 구성종목 요청일을 직접 지정 (지난 날 다시 받기)

KRX ETF 일별
- 받을 날: 범스보드 시세(price_daily)에 있는 최근 BACKFILL 거래일 가운데 저장소에 없는 날, 그리고 시세보다 뒤의 평일. 오늘은 뺀다
  (KRX 는 다음 날 아침에 공표한다).
- 빈 응답은 아직 공표 전이거나 휴장일이다. 실패로 세지 않고 다음 실행에서 다시 받는다.
- KRX 는 가장 최근 거래일의 순자산총액을 다음 영업일 아침까지 0 으로 준다. 그런 날도 공표 전으로 보고 저장하지 않는다.

구성종목
- 평일 HOLD_AFTER 시 이후 첫 실행에서 하루 한 번 받는다. 운용사 PDF 가 아침에 올라오기 때문이다(KBJ 는 08:00).
  요청일은 오늘이고, 운용사가 아직 오늘 치를 올리지 않았으면 직전 기준일 치가 온다. 늦게 온 날은 수집기의 빈 날 메우기가 채운다.
- 일부 운용사만 실패하면(부분 성공) 받은 운용사로 진행하고 실패한 곳을 적는다. 절반 넘게 통째로 실패하면 종료 코드 1.

종료 코드: 0 정상(받을 것이 없거나 공표 전 포함), 1 실패(KRX 오류, 운용사 절반 초과 실패).
KRX 열쇠는 .env 의 KRX_API_KEY 를 config 가 환경 변수로 올린 것을 쓴다. 값은 찍지 않는다.
"""

import argparse
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import config  # noqa: F401  (.env → 환경 변수. collectors.etf_shadow 가 KRX_API_KEY 를 환경 변수에서 읽는다)
from collectors.etf_shadow.config import DB_PATH
from collectors.etf_shadow.db import ShadowDb
from collectors.etf_shadow.holdings_collect import run_collect
from collectors.etf_shadow.krx_etf import NET_ASSET_WAIT, run_daily
from etf_shadow_source import ready_dates

ROOT = Path(__file__).resolve().parent
MARKET_DB = ROOT / 'db' / 'dashboard.db'
KST = timezone(timedelta(hours=9))
FIRST_DAY = date(2026, 10, 20)      # KBJ 가 ETF 일별을 쌓기 시작한 날 (build_etf_flow.py 와 같다)
BACKFILL = 10                       # 빠진 날을 되짚어 채우는 최근 거래일 수 (KBJ krx.daily backfill_days 와 같다)
HOLD_AFTER = 8                      # 구성종목은 이 시(KST) 이후에 받는다
NOT_READY = ('빈 응답', NET_ASSET_WAIT)   # krx_etf.run_daily 가 공표 전이나 휴장일에 내는 말


def market_days(path: Path = MARKET_DB) -> list:
    """범스보드 시세에 있는 거래일(오름차순). 시세 DB 가 없으면 빈 목록"""
    if not Path(path).exists():
        return []
    con = sqlite3.connect(f'{Path(path).resolve().as_uri()}?mode=ro', uri=True)
    try:
        return [date.fromisoformat(r[0]) for r in
                con.execute('SELECT DISTINCT date FROM price_daily WHERE date >= ? ORDER BY date', (FIRST_DAY.isoformat(),))]
    finally:
        con.close()


def daily_targets(have: set, mdays: list, today: date, backfill: int = BACKFILL) -> list:
    """KRX ETF 일별을 받을 날(오름차순): 최근 backfill 거래일 가운데 없는 날 + 시세(와 저장소)보다 뒤의 평일. 오늘은 뺀다"""
    want = {d for d in mdays[-backfill:] if d < today and d not in have}
    last = max([*mdays[-1:], *sorted(have)[-1:]], default=None)
    d = (last or today - timedelta(days=1)) + timedelta(days=1)
    while d < today:
        if d.weekday() < 5 and d not in have:
            want.add(d)
        d += timedelta(days=1)
    return sorted(want)


def holdings_due(db, now: datetime, force: bool = False):
    """(받을지, 까닭, 빈 응답을 셀지). 평일 HOLD_AFTER 시 이후, 오늘 끝난 구성종목 실행이 없을 때만 받는다"""
    today = now.date().isoformat()
    done = db.con.execute("SELECT count(*) FROM collect_run WHERE kind='holdings' AND basis_date=? "
                          "AND status IN ('success','partial') AND substr(finished_at,1,10)=?", (today, today)).fetchone()[0]
    if force:
        return True, '강제 실행', not done
    if now.weekday() >= 5:
        return False, '주말이라 구성종목은 건너뜀', False
    if now.hour < HOLD_AFTER:
        return False, f'{HOLD_AFTER}시 전이라 구성종목은 다음 실행에서 받음', False
    if done:
        return False, '오늘 구성종목은 이미 받음', False
    return True, '', True


def collect_daily(db, today: date) -> tuple:
    """빠진 거래일의 KRX ETF 일별. (받은 날, 대기인 날, 실패 {날: 까닭})"""
    have = {date.fromisoformat(d) for d in ready_dates(db.con)}     # 순자산 공표 전에 받은 날은 다시 받는다
    got, waiting, failed = [], [], {}
    for d in daily_targets(have, market_days(), today):
        code, detail = run_daily(db, d)
        if code == 0:
            got.append(d)
            print(f"KRX ETF 일별 {d}: {detail.get('etfs')}종목, 분할 감지 {detail.get('split_detected', 0)}건")
        elif any(w in str(detail.get('error', '')) for w in NOT_READY):
            waiting.append(d)
        else:
            failed[d] = str(detail.get('error', ''))
    return got, waiting, failed


def collect_holdings(db, day: date, count_empty: bool = True) -> tuple:
    """운용사 구성종목. (종료 코드, 요약)"""
    from collectors.etf_shadow.http_client import IssuerHttp
    from collectors.etf_shadow.issuers import build
    http = IssuerHttp.local(db_path=db.path)
    code, detail = run_collect(db, build(http, None), day, count_empty=count_empty)
    for key, r in sorted(detail['issuers'].items()):
        why = r.get('universe_error') or next(iter(r.get('errors', {}).values()), '')
        tail = f" ({str(why)[:90]})" if r['status'] != 'success' and why else ''
        print(f"  {key}: {r['status']}, 스냅 {r['snapshots']}개, 기준일 {','.join(r['basis_dates'][-2:]) or '없음'}, "
              f"빈 응답 {r['empty']}, 메움 {r['filled']}{tail}")
    print(f"구성종목 {day}: {detail['rows']}행, 변동 {detail['changes']}건"
          + (f", 실패 {','.join(detail['failed_issuers'])}" if detail['failed_issuers'] else '')
          + (f", 일부만 {','.join(detail['partial_issuers'])}" if detail['partial_issuers'] else ''))
    return code, detail


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--no-holdings', action='store_true')
    ap.add_argument('--no-daily', action='store_true')
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--date')
    args = ap.parse_args(argv)
    now = datetime.now(KST)
    db = ShadowDb(DB_PATH)
    db.init()
    bad = False
    try:
        if not args.no_daily:
            got, waiting, failed = collect_daily(db, now.date())
            if waiting:
                print('KRX ETF 일별 대기(공표 전이거나 휴장일): ' + ', '.join(map(str, waiting)))
            for d, why in failed.items():
                print(f'KRX ETF 일별 {d} 실패: {why}')
            if not (got or waiting or failed):
                print('KRX ETF 일별: 받을 날 없음')
            bad = bad or bool(failed)
        if not args.no_holdings:
            due, why, count_empty = holdings_due(db, now, args.force or bool(args.date))
            if not due:
                print(why)
            else:
                day = date.fromisoformat(args.date) if args.date else now.date()
                code, _ = collect_holdings(db, day, count_empty=count_empty and not args.date)
                bad = bad or code == 1
        last = (ready_dates(db.con) or [None])[-1]
        hold = db.con.execute('SELECT max(basis_date) FROM holding').fetchone()[0]
        print(f'shadow 저장소: ETF 일별 마지막 {last}, 구성종목 마지막 기준일 {hold}')
    finally:
        db.close()
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
