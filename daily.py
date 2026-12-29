"""
매일 실행: 가격 → 컨센서스 → 네이버(리포트·신고가·수급·지수) → DART 공시·분기 추정치 → JSON 빌드(이익 성장·네이버·공시·이벤트 스터디·퀀트 팩터·조건 백테스트(아침)·전략 트래커·탐방 노트·바이오·홈·종목 차트) → Beom's Consumer 갱신(그 폴더의 run_daily.py) → GitHub Pages 배포(publish.py)
장중 10분 간격 홈 갱신은 live.py 가 따로 한다.

launchd(com.kimbob.beomdashboard.daily)가 월~토 07:10, 12:10, 평일 20:40에 부른다.
20:40 실행은 그날 네이버 수급·신고가·임시 종가를 받아 저녁에 화면을 갱신하기 위해서다.
네이버 수급은 넥스트레이드 시간외(~20:00)가 끝난 뒤 20:20 무렵 올라온다.
컨센서스는 월요일만 전체(약 1시간), 화~토는 추정치 있던 종목 + 신규만(약 15분) 받는다.
같은 날 다시 돌려도 안전하다. 컨센서스는 오늘 이미 받은 종목을 건너뛰고, 가격·빌드는 덮어쓴다.
KRX 일별 데이터는 보통 다음 날 아침에 열리므로 12:10 실행이 07:10에 못 받은 가격을 채운다.

- 컨센서스가 2(커버리지 급감·형식 변경 의심)면 빌드하지 않는다. 3(서버 응답 없음, 연속 실패로 중단)이면
  빌드는 하되, build_growth 가 추정치 종목 수가 모자란 스냅샷을 건너뛰어 덜 받은 값으로 화면을 덮어쓰지 않는다.
- 소비재(수출 통계·월간 확정치 알림 등)는 2026-11-26 부터 ~/Beom's Consumer 의 run_daily.py 가 한다 — 이 파일은 컨콜 노트만 모으고 그것을 부른다.
- 경고·실패는 macOS 알림으로 띄우고, 전체 출력은 logs/daily_YYYYMMDD.log 에 남긴다.
- 맥이 잠들어 있으면 기다린다 (2026-12-02). 덮개를 닫고 배터리로 두면 맥은 몇 초짜리 DarkWake 로만 깨는데,
  launchd 는 그때 이 파일을 부르고 수집은 DNS·네트워크 없음으로 줄줄이 실패했다 (11-27 07:14 실행은 34시간 걸려 끝났고,
  12-01~02 실행은 KRX 가격·컨센서스·네이버·DART·텔레그램·배포가 모두 실패해 가격이 11-27 에 멈췄다). 그래서 시작할 때와 단계마다
  AWAKE_STABLE 초 동안 잠들지 않고 인터넷이 되는지 보고, 아니면 깰 때까지 기다린다. 단계 도중 잠들어 실패했으면 깬 뒤 한 번 다시 돌린다.
  AWAKE_WAIT_MAX 를 넘기면 나머지를 접는다 (launchd 가 다음에 깰 때 놓친 일정을 다시 부른다).

  python3 daily.py
"""

import fcntl
import os
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import logmask

ROOT = Path(__file__).resolve().parent
LOG_DIR = ROOT / 'logs'
CONSUMER = Path.home() / "Beom's Consumer"     # 소비재 사이트 (run_daily.py 를 부른다)

NET_HOSTS = ('data-dbg.krx.co.kr', 'm.stock.naver.com', 'opendart.fss.or.kr')   # 이 중 하나라도 이름이 풀리고 붙으면 인터넷 됨 (한 곳 점검으로 전체가 멈추지 않게)
AWAKE_STABLE = 60            # 이만큼(초) 잠들지 않고 인터넷이 되면 진행. 덮개 닫힌 맥의 DarkWake 는 5~45초라 걸러진다
AWAKE_WAIT_MAX = 8 * 3600    # 이보다 오래 못 깨어나면 이번 실행을 접는다
SLEPT_GAP = 5                # 벽시계가 깨어 있던 시간(time.monotonic, 잠든 동안 멈춤)보다 이만큼 더 흘렀으면 그 사이 잠들었던 것
OK_CODES = (0, 4, 10)        # 단계 종료 코드 중 실패가 아닌 것 (4 = 설정 없음·건너뜀, 10 = 이미 받음)


class Asleep(Exception):
    """AWAKE_WAIT_MAX 동안 맥이 깨어나지 않거나 인터넷이 안 됨 → 나머지 단계를 접는다"""


def notify(title: str, msg: str):
    script = f'display notification {_as_str(msg)} with title {_as_str(title)}'
    try:   # 잠든 맥·잠긴 화면에서 osascript 가 멈추면 launchd 가 이 작업을 '실행 중'으로 보고 다음 일정을 모두 건너뛴다
        subprocess.run(['osascript', '-e', script], check=False, capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        pass


def _as_str(s: str) -> str:
    return '"' + s.replace('\\', '\\\\').replace('"', '\\"') + '"'


def online() -> bool:
    for h in NET_HOSTS:
        try:
            socket.create_connection((h, 443), timeout=5).close()   # 이름 풀기(DNS) + TCP 연결
            return True
        except OSError:
            continue
    return False


def _now_marks():
    return time.time(), time.monotonic()


def slept_since(marks) -> bool:
    wall, up = marks
    return (time.time() - wall) - (time.monotonic() - up) > SLEPT_GAP


def wait_awake(log, why: str) -> bool:
    """맥이 AWAKE_STABLE 초 동안 잠들지 않고 인터넷이 될 때까지 기다린다. 처음부터 그렇다면 기록 없이 True.
    AWAKE_WAIT_MAX 를 넘기면 False."""
    global _marks
    start = time.time()
    stable_from = None
    waited = False
    while time.time() - start < AWAKE_WAIT_MAX:
        marks = _now_marks()
        ok = online()
        time.sleep(10)
        if not ok or slept_since(marks):
            if not waited:
                log.write(f'=== {datetime.now():%H:%M:%S} {why} — 맥이 잠들었거나 인터넷이 안 돼 깰 때까지 기다림\n')
                log.flush()
                waited = True
            stable_from = None
            continue
        stable_from = stable_from or marks[0]
        if time.time() - stable_from >= AWAKE_STABLE:
            if waited:
                log.write(f'=== {datetime.now():%H:%M:%S} 깨어 있음·인터넷 됨 — 이어서 진행 ({(time.time() - start) / 60:.0f}분 기다림)\n')
                log.flush()
            _marks = _now_marks()
            return True
    log.write(f'=== {datetime.now():%H:%M:%S} {AWAKE_WAIT_MAX // 3600}시간 기다려도 깨어나지 않음 — 나머지 단계 건너뜀\n')
    log.flush()
    return False


_marks = _now_marks()   # 직전 단계를 시작한 때 (그 단계 도중 잠들었는지 보려고)


def _exec(step: str, args: list, log, cwd) -> int:
    log.write(f'\n=== {datetime.now():%H:%M:%S} {step}: {" ".join(args)}\n')
    log.flush()
    start = os.fstat(log.fileno()).st_size
    code = subprocess.run([sys.executable, *args], cwd=cwd, stdout=log, stderr=subprocess.STDOUT).returncode
    logmask.mask_file(log.name, start)      # 오류 글의 요청 주소에 든 키
    log.write(f'=== {datetime.now():%H:%M:%S} {step} 종료 코드 {code}\n')
    log.flush()
    return code


def run(step: str, args: list, log, cwd=ROOT) -> int:
    global _marks
    # 직전 단계 도중 잠들었거나 지금 인터넷이 안 되면 깰 때까지 기다린다
    if (slept_since(_marks) or not online()) and not wait_awake(log, f'{step} 전'):
        raise Asleep(step)
    _marks = _now_marks()
    code = _exec(step, args, log, cwd)
    if code not in OK_CODES and slept_since(_marks):
        # 도중에 맥이 잠들어 실패했으면 깬 뒤 한 번 다시 (수집기는 모두 같은 날 다시 돌려도 안전하다)
        if not wait_awake(log, f'{step} 도중 맥이 잠듦'):
            raise Asleep(step)
        _marks = _now_marks()
        log.write(f'=== {datetime.now():%H:%M:%S} {step}: 잠든 동안 실패해서 다시 실행\n')
        code = _exec(step, args, log, cwd)
    return code


def fin_stale(days: int = 6) -> bool:
    """history.db 분기 실적(hdone kind='fin')을 마지막으로 받은 날이 days 일 넘게 지났는지"""
    import sqlite3
    try:
        con = sqlite3.connect(ROOT / 'db' / 'history.db', timeout=30)
        last = con.execute("SELECT max(at) FROM hdone WHERE kind = 'fin'").fetchone()[0]
        con.close()
    except sqlite3.Error:
        return True
    return not last or (datetime.now() - datetime.strptime(last, '%Y-%m-%d')).days >= days


def steps(log, problems: list):
    # 가격 먼저: 종목 목록(universe)이 최근 가격일 기준이라 신규 상장이 같은 날 컨센서스 수집에 들어간다
    if run('가격', ['collect_prices.py'], log) != 0:
        problems.append('KRX 가격 없음')

    # 월요일은 전체(새로 커버리지가 생긴 종목 포함), 나머지 날은 추정치 있던 종목 + 신규만 → 요청 수 약 1/4
    full = datetime.now().weekday() == 0
    cns = run('컨센서스', ['collect_consensus.py'] + ([] if full else ['--covered-only']), log)
    if cns == 1:
        problems.append('컨센서스 수집 오류가 많음')
    elif cns == 3:
        problems.append('컨센서스 서버 응답 없음 — 중단, 다음 실행에서 이어 받음')
    elif cns != 0:
        problems.append(f'컨센서스 점검 실패(코드 {cns}) — 빌드 건너뜀')

    # 3(중간에 끊김)이어도 빌드는 한다. build_growth 가 덜 받은 스냅샷을 건너뛰고 직전 완전한 스냅샷을 쓴다.
    # 이걸 막으면 컨센서스 서버가 며칠 막힐 때 가격·리비전 화면까지 멈춘다.
    built = False
    if cns in (0, 1, 3):
        if run('빌드', ['build_growth.py'], log) != 0:
            problems.append('이익 성장 JSON 빌드 실패')
        else:
            built = True

    # 네이버는 컨센서스와 다른 서버라 컨센서스가 막혀도 받는다
    nv = run('네이버', ['collect_naver.py', 'all'], log)
    if nv == 3:
        problems.append('네이버 서버 응답 없음 — 다음 실행에서 이어 받음')
    elif nv != 0:
        problems.append('네이버 수집 오류가 많음')
    # 정규장 종가 다시 맞춤: 위 가격 단계는 수급보다 먼저 돌아서 그때 수급이 없던 종목은 네이버 통합 시세(NXT 포함)로 남는다
    # (12/8 550종목). 방금 받은 종목별 수급의 정규장 종가로 그날 price_daily·ohlc_daily 를 고친다 → 아래 신고가·홈 빌드가 이 값을 쓴다.
    # DB 만 고치고, KRX 확정값이 들어간 날(아침 실행)은 건드리지 않는다
    if run('정규장 종가', ['collect_prices.py', '--regular'], log) != 0:
        problems.append('정규장 종가 다시 맞춤 실패 — 일부 종목이 통합 시세로 남음')
    # 기관 세부(금융투자·연기금·투신·사모…): 한국투자증권 API. 네이버 수급의 마지막 거래일 기준, 이미 받았으면 10으로 바로 끝
    if run('기관 세부', ['collect_kis_flow.py'], log) not in (0, 4, 10):
        problems.append('KIS 기관 세부 수급 일부 실패 — 다음 실행에서 이어 받음')
    # @DOC_POOL 수집은 네이버 빌드보다 먼저: 네이버에 없는 종목 리포트가 종목 상세·리포트 탭 일별 보기에
    # 같은 실행에서 들어가야 한다 (build_naver.pool_only). 로그인이 없으면 4로 건너뛴다.
    # 3 = 연결·요청 제한으로 중단 → 다음 실행에서 이어 받는다
    if run('DOC_POOL 수집', ['collect_docpool.py'], log) not in (0, 4):
        problems.append('텔레그램 @DOC_POOL 리포트 글 수집 실패 — 다음 실행에서 이어 받음')
    if run('네이버 빌드', ['build_naver.py'], log) != 0:
        problems.append('리포트·수급·신고가 JSON 빌드 실패')
    else:
        built = True
    # 신고가 보강(섹터 동반·업종 상대강도·하락일 버팀) — 신고가 JSON 뒤에. 실패해도 신고가 탭은 새 칸만 숨기고 그대로 뜬다
    if run('신고가 보강', ['build_highx.py'], log) != 0:
        problems.append('신고가 보강 JSON 빌드 실패')
    # 신고가 사유와 미장 신고가: 뮤즈가 덮어쓰는 파일을 거래일별로 쌓는다. 실패해도 직전 값이 남고 화면에 실패로 뜬다 (공개 배포에는 없음)
    if run('신고가 사유와 미장', ['build_highlog.py'], log) != 0:
        problems.append('신고가 사유나 미장 신고가를 새로 받지 못함 (직전 값 유지)')
    if run('리포트 정리', ['build_digest.py'], log) != 0:
        problems.append('리포트 탭 JSON 빌드 실패')
    # @DOC_POOL 보기 빌드: 네이버 리포트·시총과 견주므로 네이버 빌드 뒤에 (수집은 위에서 이미 했다)
    if run('DOC_POOL 빌드', ['build_docpool.py'], log) != 0:
        problems.append('@DOC_POOL JSON 빌드 실패')
    # 공시: 어제·오늘 (어제 늦게 올라온 장후 공시 포함). 분기 추정치는 하루 한 번 받으면 다음 실행은 건너뛴다
    if run('DART 공시', ['collect_dart.py', '--days', '1'], log) not in (0, 1):
        problems.append('DART 응답 없음 — 다음 실행에서 이어 받음')
    run('분기 추정치', ['collect_dart.py', 'cns'], log)
    run('공시 시각', ['collect_dart.py', 'times'], log)   # KIND 오늘 공시 시각 → 이벤트 스터디 반응일
    if run('공시 빌드', ['build_dart.py'], log) != 0:
        problems.append('공시 JSON 빌드 실패')
    # 실적 발표 덱: @darthacking 실적 글(텔레그램 로그인 필요, 없으면 4) → 최근 1년 발표의 KIS 분봉 → 판정·반응 빌드
    if run('실적 글', ['collect_earn.py', 'posts'], log) not in (0, 4):
        problems.append('실적 글(텔레그램) 수집 실패 — 다음 실행에서 이어 받음')
    run('실적 속보', ['earn_alert.py', '--notify'], log)   # 장중(live.py)에 못 보낸 관심 종목 실적 글 (밤 사이 공시 등)
    if run('실적 분봉', ['collect_earn.py', 'minutes'], log) not in (0, 4):
        problems.append('실적 발표 분봉(KIS) 일부 실패 — 다음 실행에서 이어 받음')
    if run('실적 덱 빌드', ['build_earn.py'], log) != 0:
        problems.append('실적 발표 덱 JSON 빌드 실패')
    # 계절성 판: 달별 시장·업종 통계와 회사 메모 가설(H1~H6) 검증 — 실적 덱(earn.db)·수급 JSON(업종) 뒤에. 13초쯤
    if run('계절성', ['build_season.py'], log) != 0:
        problems.append('계절성 JSON 빌드 실패')
    if run('이벤트 빌드', ['build_events.py'], log) != 0:
        problems.append('이벤트 스터디 JSON 빌드 실패')
    # 펀더: 대상 종목(fund_watch.json)의 새 정기보고서에서 성격별 비용 주석·손익을 받아 분기로 쌓는다 (한 번에 300건까지)
    if run('펀더 수집', ['collect_fund.py'], log) not in (0, 4):
        problems.append('펀더(DART 주석) 수집 일부 실패 — 다음 실행에서 이어 받음')
    if run('펀더 빌드', ['build_fund.py'], log) != 0:
        problems.append('펀더 JSON 빌드 실패')
    # 재무비율(ROE·영업이익률·부채·유동비율·EPS·CCC): 이익·컨센 종목의 DART 재무상태표·손익 — 새 보고서·정정만 받는다
    if run('재무비율 수집', ['collect_dart_fs.py'], log) not in (0, 4):
        problems.append('재무비율 수집 일부 실패 — 다음 실행에서 이어 받음')
    if run('재무비율 빌드', ['build_ratios.py'], log) not in (0, 4):
        problems.append('재무비율 JSON 빌드 실패')
    # 반도체 밸류체인: 해외 기업 분기 실적·capex(SEC EDGAR·야후) → 펀더 손익과 묶어 semi.json
    if run('반도체 수주·투자 공시', ['collect_semi_orders.py'], log) not in (0, 4):     # 밸류체인 국내 종목의 단일판매·공급계약·신규시설투자 (최근분만)
        problems.append('반도체 수주·투자 공시 일부 실패 — 다음 실행에서 이어 받음')
    run('AI 인프라 소식', ['collect_ai_news.py'], log)      # 공식 피드에서 가속기·메모리 새 소식 (규격표에 없는 제품명은 '검토 필요')
    if run('반도체 해외 실적', ['collect_semi.py'], log) != 0:
        problems.append('반도체 해외 실적 일부 실패 — 직전 값으로 빌드')
    if run('반도체 빌드', ['build_semi.py'], log) != 0:
        problems.append('반도체 JSON 빌드 실패')
    # 조건 백테스트(20년): 과거 DB(history.db)에 어제까지의 확정 가격을 복사. 다시 계산은 아침 실행에서만 (약 8분)
    run('백테스트 과거 가격', ['collect_history.py', 'sync'], log)
    if datetime.now().hour < 12:
        run('네이버 테마', ['collect_themes.py'], log)     # 데일리 텔레그램 '오늘 테마' 칸 (하루 한 번, 2분 남짓)
        run('백테스트 수급', ['collect_history.py', 'flow', '--recent', '10'], log)
        if fin_stale():                        # 분기 실적은 마지막 수집 뒤 6일 지났을 때만 (토요일 고정이던 때 맥이 꺼져 있어 11-09 뒤로 멈췄음)
            run('백테스트 실적', ['collect_history.py', 'fin'], log)
        if run('백테스트 빌드', ['build_backtest.py'], log) != 0:
            problems.append('조건 백테스트 JSON 빌드 실패')
    # 전략 트래커: 증권사 전략 리포트·퀀트 채널의 새 글 → 종목 추출 → 따라 샀을 때 성과. 과거 가격 DB 를 쓰므로 위 sync 뒤에
    if run('전략 수집', ['collect_strategy.py'], log) != 0:
        problems.append('전략 리포트·채널 수집 일부 실패 — 다음 실행에서 이어 받음')
    if run('전략 빌드', ['build_strategy.py'], log) != 0:
        problems.append('전략 트래커 JSON 빌드 실패')
    # 탐방 노트: 내 텔레그램 방의 '탐방' 글. 본인 계정 로그인이 필요하고, 설정 전이면 4로 조용히 건너뛴다.
    # 글 원문이 들어가므로 공개 배포에서는 빠진다 (publish_hold.txt)
    if run('탐방 수집', ['collect_visits.py'], log) not in (0, 4):
        problems.append('텔레그램 탐방 글 수집 실패 — 다음 실행에서 이어 받음')
    if run('탐방 빌드', ['build_visits.py'], log) != 0:
        problems.append('탐방 노트 JSON 빌드 실패')
    # 탐방 원본(1:1·공개 채널 원문 포함)은 공개 저장소 대신 비공개 저장소(beoms-dashboard-private)에 쌓는다. 새 글이 있을 때만 커밋
    if run('탐방 비공개 백업', ['backup_private.py'], log) != 0:
        problems.append('탐방 원본 비공개 저장소 푸시 실패 — 다음 실행에서 다시 올림')
    run('탐방 차트', ['collect_visits_chart.py'], log)   # 탐방 종목의 네이버 일봉 (하루 한 번, 실패해도 직전 파일이 남는다)
    # 컨콜 노트(텔레그램): 로그인이 이 폴더에 있어 여기서 모은다 → Beom's Consumer 가 db/concall.db 를 읽는다
    if run('컨콜 수집', ['collect_visits.py', '--topic', 'concall'], log) not in (0, 4):
        problems.append('텔레그램 컨콜 글 수집 실패 — 다음 실행에서 이어 받음')
    # Beom's Consumer(~/Beom's Consumer — 2026-11-26 소비재 탭을 떼어 낸 로컬 사이트): 관세청 수출 통계·EU/미국 수입·관광·의료·검색·뉴스 수집
    # → 월간 확정치·의료관광 알림 → consumer.json. 시총·POR·분기 실적·컨콜을 위 결과(이 폴더 DB)에서 읽으므로 이 자리에서 부른다
    if CONSUMER.exists() and run("범스 컨슈머", ['run_daily.py'], log, cwd=CONSUMER) != 0:
        problems.append("범스 컨슈머 갱신 일부 실패 (~/Beom's Consumer/logs 확인)")
    # ETF 수집: KRX ETF 일별(빠진 거래일)과 운용사 구성종목(평일 8시 이후 하루 한 번)을 db/etf_shadow.db 에 쌓는다.
    # 2026-12-26 에 KBJ 컨테이너를 내린 뒤로 아래 ETF 기계적 수급의 원천이다. 공표 전이면 0 으로 끝나고 다음 실행에서 받는다
    if run('ETF 수집', ['collect_etf_shadow.py'], log) != 0:
        problems.append('ETF 일별, 구성종목 수집 실패 (다음 실행에서 이어 받음)')
    # ETF 기계적 수급: KBJ 가 내보낸 종목별 ETF 순유입 몫(~/kbj-site/data/etf)을 한 파일로. 없으면 조용히 건너뛴다
    # 2026-12-27 부터는 위 shadow 저장소에서 같은 계산을 한다(etf_shadow_source.py). 저장소가 시세보다 2거래일 넘게 뒤처지면 4
    if run('ETF 기계적 수급', ['build_etf_flow.py'], log) != 0:
        problems.append('ETF 기계적 수급 JSON 빌드 실패')
    # 지수 정기변경 패시브 수급: 편입·편출 종목 예상 유입·패시브 효과 (rebal_event.json). history.db 종가를 쓰므로 위 sync 뒤에.
    # KBJ DB 컨테이너가 없거나 보여 줄 기간(show_until)이 지났으면 4로 건너뛴다
    if run('지수 정기변경', ['build_rebal.py'], log) not in (0, 4):
        problems.append('지수 정기변경 JSON 빌드 실패')
    # 종목별 ETF 편입(종목 패널): 담은 ETF·비중·등락률, 설정·환매 몫과 리밸런싱 몫, 정기변경 예정(위 rebal.json). KBJ 컨테이너가 꺼져 있으면 4로 건너뛴다
    if run('종목별 ETF 편입', ['build_etf_by_stock.py'], log) not in (0, 4):
        problems.append('종목별 ETF 편입 JSON 빌드 실패')
    # 바이오(옛 바이오 탭)는 2026-11-30 Beom's Bio(~/Beom's Bio 감시 종목 watch/)로 옮김 — 그 폴더 launchd(com.kimbob.beomsbio.daily,
    # 평일 21:10·월~토 07:40)가 이 수집 뒤에 이 폴더 DB(KRX 종가·DART 공시·리포트)를 읽어 빌드한다
    # 정점·빈 수급: 정점 주의(공시 + 52주 고점 근처)·셀온 후보(거래대금 클라이맥스)·소외주 — 공부 리스트가 읽으므로 그 앞에
    if run('정점·빈 수급', ['build_turn.py'], log) != 0:
        problems.append('정점·빈 수급 JSON 빌드 실패')
    # 공부 리스트: 위 탭들(신고가·수급·공시·실적·리비전·탐방·정기변경)과 형제 폴더(PQC·컨슈머·IPO) JSON 의 신호를 종목별로 모아 티어를 정한다
    if run('공부 리스트', ['build_list.py'], log) != 0:
        problems.append('공부 리스트 JSON 빌드 실패')
    elif run('공부 리스트 알림', ['list_bot.py', '--send'], log) != 0:   # 스톡봇 하루 한 통, 바뀐 것만 (같은 글은 다시 안 보냄)
        problems.append('공부 리스트 알림 발송 실패')
    # 논지 추적: 공부 리스트 1티어 + thesis_watch.json 종목의 키차트·밴드·가속. 리스트 뒤에 (알림은 다음 리스트 빌드 때 칩으로 붙는다)
    if run('논지 추적', ['build_thesis.py'], log) != 0:
        problems.append('논지 추적 JSON 빌드 실패')
    # 홈은 위 빌드들의 결과 JSON 을 모으므로 마지막에
    if run('홈 빌드', ['build_home.py'], log) != 0:
        problems.append('홈 JSON 빌드 실패')
    if run('차트 빌드', ['build_charts.py'], log) != 0:
        problems.append('종목 차트 JSON 빌드 실패')
    # 장 마감 데일리(daily_close.py → 데일리 탭 data/daily + logs/daily/YYMMDD 노션 요약 초안). 저녁 실행에서만.
    # 신고가·수급·공부 리스트 빌드 뒤, 배포 앞. 실패해도 daily 실패로 세지 않는다(로그만) — docs/daily-close-plan.md
    if datetime.now().hour >= 15:
        if run('장 마감 데일리', ['daily_close.py'], log) not in (0, 3):
            log.write(f'=== {datetime.now():%H:%M:%S} 장 마감 데일리 실패 (daily 결과에는 안 셈)\n')
        else:   # 텔레그램: 보통은 live.py 가 네이버 수급 받자마자 먼저 보낸다. 놓쳤을 때만 여기서 (보낸 날·수급 미도착이면 바로 끝)
            run('데일리 텔레그램', ['daily_send.py', '--no-close'], log)

    # 코드 시험(tests/, 4초쯤)이 깨진 채로는 배포하지 않는다. 사이트는 앞 배포본이 남는다 (2026-12-29)
    if built and run('코드 시험', ['-m', 'unittest', 'discover', '-s', 'tests'], log) != 0:
        problems.append('코드 시험 실패로 배포를 건너뜀 (logs 의 코드 시험 부분 확인)')
    elif built and run('배포', ['publish.py'], log) != 0:
        problems.append('GitHub Pages 배포 실패')
    # 이유가 빈 종목만 채운다: 미장은 아침에 새로 온 것, 국장은 KRX 확정으로 어제 목록에 더해진 것 (그날치는 저녁 daily_send.py 가 찾음).
    # 웹 검색이라 몇 분 걸리고 공개 사이트에는 없는 값이라 배포가 끝난 뒤에 한다
    for name, args in (('미장 신고가 이유', ['nh_reason.py', '--us']), ('국장 신고가 이유 보충', ['nh_reason.py'])):
        if run(name, args, log) != 0:
            problems.append(f'{name} 를 다 채우지 못함')


def main() -> int:
    LOG_DIR.mkdir(exist_ok=True)
    lock = open(LOG_DIR / 'daily.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('이미 실행 중이라 건너뜀')
        return 0

    problems = []
    with open(LOG_DIR / f'daily_{datetime.now():%Y%m%d}.log', 'a', encoding='utf-8') as log:
        # launchd 는 잠든 맥의 짧은 DarkWake 에서도 부른다 → 먼저 제대로 깨어 있고 인터넷이 되는지 본다 (깨어 있으면 약 1분)
        try:
            if not wait_awake(log, '시작'):
                raise Asleep('가격')
            steps(log, problems)
        except Asleep as e:
            problems.append(f'맥이 {AWAKE_WAIT_MAX // 3600}시간 넘게 잠들어 있거나 인터넷이 안 돼 "{e}" 단계부터 건너뜀 — 다음 실행에서 이어 받음')

        log.write(f'=== {datetime.now():%H:%M:%S} 끝: {"; ".join(problems) or "정상"}\n')
        # 60일 지난 로그 정리
        for f in LOG_DIR.glob('*_20*.log'):
            if (datetime.now() - datetime.fromtimestamp(f.stat().st_mtime)).days > 60:
                f.unlink()

    if problems:
        notify("Beom's Dashboard", ' / '.join(problems) + ' (logs 확인)')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
