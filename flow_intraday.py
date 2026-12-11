#!/usr/bin/env python3
"""
장중 외국인·기관 수급(잠정) — 수급 탭 '장중 잠정' 칸 + @beomjun_stock_bot 텔레그램 (2026-11-30 사용자 요청)

자료: 한국투자증권 Open API
- 종목별 외인기관 추정가집계(HHPTJ04160200): 종목 하나에 그날 입력 시점별 누적 순매수 수량(외국인·기관).
  증권사가 정해진 시각에만 입력한다 → 1: 09:30(외국인만) 2: 10:00 3: 11:20 4: 13:20 5: 14:30. 매 정시는 없다.
  한 번 부르면 지난 시점 값도 다 오므로, 맥이 자서 시점을 놓쳐도 다음 실행에서 흐름이 채워진다.
- 국내기관_외국인 매매종목가집계(FHPTJ04400000): 금액 상위 30 순위. 기관 안의 투신·연기금·보험·은행 등 금액이 있어
  상위 종목의 세부 주체 꼬리표에만 쓴다.
금액은 수량 × 현재가(억원)다 — 가집계 순위 API 도 같은 식으로 금액을 낸다(SK하이닉스 738,000주 × 1,209,000원 = 8,922억 확인).
대상: 실행할 때의 현재가로 잰 시총 1,000억 이상 보통주 + 컨센서스·리포트 종목(collect_naver.flow_targets 의 덧붙이는 몫).
(2026-12-01: 직전 종가 시총으로 자르면 그날 급등해 1,000억을 넘은 종목 — 하나에어로 970억→1,230억 — 이 빠졌다)
(2026-12-11: 대상은 전날까지의 price_daily 로 만들어 상장 첫날 종목 — 엔키화이트햇 — 이 빠졌다. 범스 IPO 의 KIND 신규상장
 (상장 주식 수)과 장중 시세 quote_live 로 채우고, 상장 5거래일 안이면 '상장 첫날'·'상장 N일째' 를 붙인다)

맥·클라우드 나눠 맡기:
- 맥(live.py 가 장중 매분 띄움): 시점 입력 3분 뒤부터 받는다. 클라우드(cloud-live.yml, 맥이 자도 돎)는 9분 뒤부터.
- 둘이 같은 시점을 두 번 보내지 않게 저장소의 flowi 브랜치에 날짜별 파일(YYYY-MM-DD.json)을 두고, '보냄' 표식을 먼저
  푸시한 쪽만 텔레그램을 보낸다(푸시가 밀리면 다시 받아 보고, 상대가 이미 보냈으면 안 보낸다).
- 맥은 targets.json(대상 종목·주식 수·연속 매수일)을 하루 한 번 올린다 — 클라우드에는 DB 가 없어서.
- 확정판(final): 저녁에 종목별 수급 확정치(flow_daily·flow_detail)가 그날로 올라오면 마지막 잠정과 나란히 한 번 보낸다(맥만).

  python3 flow_intraday.py run [--force]                  # 맥: 새 시점이 입력됐으면 받아서 저장·보내기 (아니면 바로 끝)
  python3 flow_intraday.py run --cloud --store DIR --quotes site/data/quotes.json --out site/data/flowi.json
  python3 flow_intraday.py final                          # 맥: 확정치가 들어왔으면 확정판 한 번
  python3 flow_intraday.py build                          # 맥: public/data/flowi.json 다시 (flowi 브랜치의 오늘 파일로)
  python3 flow_intraday.py preview [--slot 5]             # 받은 것으로 메시지만 찍어 본다 (보내지 않음)

종료 코드: 0 할 일 함 / 10 할 일 없음 / 1 오류 / 4 키 없음
"""
import argparse
import fcntl
import json
import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

import requests

ROOT = Path(__file__).resolve().parent
LOG_DIR = ROOT / 'logs'
DB = ROOT / 'db' / 'dashboard.db'
OUT = ROOT / 'public' / 'data' / 'flowi.json'
MAC_STORE = ROOT / '.cloudsync' / 'flowi'
BRANCH = 'flowi'

SLOTS = {1: '09:30', 2: '10:00', 3: '11:20', 4: '13:20', 5: '14:30'}
SEND = (2, 3, 4, 5)                  # 보내는 시점 (09:30 은 외국인만 있어 보내지 않는다)
DELAY = {'mac': 3, 'cloud': 9}       # 입력 시각 뒤 몇 분부터 받나 (맥 우선)
SEND_UNTIL = '15:40'                 # 이 뒤에는 장중 잠정을 보내지 않는다 (확정판이 따로 간다)
TOP = 7                              # 메시지 칸마다 종목 수
MIN_EOK = 3.0                        # 이보다 작은 금액(억)은 순위에서 뺀다 (1,000주 반올림 잡음)
GAP = 0.11                           # KIS 초당 한도 20회 — 같은 키를 쓰는 다른 프로그램 몫을 남긴다
PROBE = '005930'
NO_WORK, NO_KEY = 10, 4
MIN_MCAP = 1000                      # 억원 — 현재가 시총이 이 이상인 보통주 (collect_naver.FLOW_MIN_MCAP 과 같게)
TARGETS_V = 2                        # targets.json 형식 (2: 상장 보통주 전부 + extra, 'new' 는 덧붙임이라 그대로 2)
IPO_DB = Path(os.environ.get('IPO_DB', Path.home() / "Beom's IPO" / 'db' / 'ipo.db'))   # 범스 IPO (KIND 신규상장)
NEW_DAYS = 5                         # 상장 몇 거래일째까지 '상장 N일째' 를 붙이나
NEW_LOOKBACK = 14                    # 신규상장 목록을 며칠 전까지 보나 (달력일)

EST_TR, EST_PATH = 'HHPTJ04160200', '/uapi/domestic-stock/v1/quotations/investor-trend-estimate'
RANK_TR, RANK_PATH = 'FHPTJ04400000', '/uapi/domestic-stock/v1/quotations/foreign-institution-total'
# 기관 세부 (가집계 순위 응답 필드 → 표시 이름). 금액은 백만원
SUB = (('fund_ntby_tr_pbmn', '연기금'), ('ivtr_ntby_tr_pbmn', '투신'), ('insu_ntby_tr_pbmn', '보험'),
       ('bank_ntby_tr_pbmn', '은행'), ('mrbn_ntby_tr_pbmn', '종금'), ('etc_orgt_ntby_tr_pbmn', '기타'))
# 확정판 기관 세부 (flow_detail 열 → 이름). 금액은 백만원
SUB_DB = (('pension', '연기금'), ('trust', '투신'), ('pef', '사모'), ('sec', '금투'), ('ins', '보험'), ('bank', '은행'))
WHO = {'f': '외국인', 'o': '기관'}

log = logging.getLogger('flow_intraday')


def kst_now() -> datetime:
    """맥·러너 모두 TZ=Asia/Seoul 로 돈다 (cloud-live.yml env)"""
    return datetime.now()


def num(v) -> Optional[float]:
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------
# 시점 판정
# ------------------------------------------------------------

def slot_dt(day: datetime, gb: int) -> datetime:
    h, m = map(int, SLOTS[gb].split(':'))
    return day.replace(hour=h, minute=m, second=0, microsecond=0)


def due_slot(now: datetime, who: str) -> Optional[int]:
    """지금 받아야 할 가장 늦은 보내는 시점 (없으면 None). 평일 SEND_UNTIL 전까지만"""
    if now.weekday() >= 5 or now.strftime('%H:%M') >= SEND_UNTIL:
        return None
    due = [gb for gb in SEND if now >= slot_dt(now, gb) + timedelta(minutes=DELAY[who])]
    return due[-1] if due else None


# ------------------------------------------------------------
# KIS
# ------------------------------------------------------------

class Kis:
    def __init__(self, session=None):
        from collectors import kis
        self.k = kis
        self.s = session or requests.Session()
        self.tok = kis.token(self.s)
        self.key, self.secret = kis.keys()[:2]

    def _get(self, tr, path, params, retries=3):
        h = {'authorization': f'Bearer {self.tok}', 'appkey': self.key, 'appsecret': self.secret, 'tr_id': tr, 'custtype': 'P'}
        for i in range(retries):
            try:
                r = self.s.get(f'{self.k.BASE}{path}', headers=h, params=params, timeout=15)
                d = r.json()
            except (requests.RequestException, ValueError):
                time.sleep(1 + i)
                continue
            if d.get('rt_cd') == '0':
                return d
            if 'EGW00201' in str(d.get('msg_cd')):      # 초당 한도
                time.sleep(1 + i)
                continue
            return d
        return {}

    def estimate(self, code: str) -> Dict[int, tuple]:
        d = self._get(EST_TR, EST_PATH, {'MKSC_SHRN_ISCD': code})
        return parse_estimate(d.get('output2') or [])

    def ranking(self, iscd: str, etc: str, sort: str, div: str = '1') -> List[dict]:
        p = {'FID_COND_MRKT_DIV_CODE': 'V', 'FID_COND_SCR_DIV_CODE': '16449', 'FID_INPUT_ISCD': iscd,
             'FID_DIV_CLS_CODE': div, 'FID_RANK_SORT_CLS_CODE': sort, 'FID_ETC_CLS_CODE': etc}
        return self._get(RANK_TR, RANK_PATH, p).get('output') or []


def parse_estimate(rows: List[dict]) -> Dict[int, tuple]:
    """output2 → {시점: (외국인 수량, 기관 수량)}"""
    out = {}
    for r in rows:
        gb = int(num(r.get('bsop_hour_gb')) or 0)
        if gb in SLOTS:
            out[gb] = (num(r.get('frgn_fake_ntby_qty')) or 0.0, num(r.get('orgn_fake_ntby_qty')) or 0.0)
    return out


def parse_sub(rows: List[dict]) -> Dict[str, Dict[str, float]]:
    """가집계 순위 → {종목: {세부 이름: 억}} (0 은 뺀다)"""
    out = {}
    for r in rows:
        code = r.get('mksc_shrn_iscd')
        if not code:
            continue
        sub = {name: round(num(r.get(f)) / 100, 1) for f, name in SUB if abs(num(r.get(f)) or 0) >= 50}   # 0.5억 미만은 꼬리표에서 뺀다
        if sub:
            out[code] = sub
    return out


def scan(api: Kis, codes: List[str], gap: float = GAP) -> Dict[str, dict]:
    """전 종목 시점별 누적 수량 → {종목: {'f': [5칸], 'o': [5칸]}} (아직 없는 시점은 None)"""
    series = {}
    for i, code in enumerate(codes):
        est = api.estimate(code)
        if est:
            series[code] = {'f': [est.get(g, (None, None))[0] for g in SLOTS], 'o': [est.get(g, (None, None))[1] for g in SLOTS]}
        time.sleep(gap)
        if i and i % 300 == 0:
            log.info('  %d/%d', i, len(codes))
    return series


def scan_sub(api: Kis) -> Dict[str, Dict[str, float]]:
    """기관 세부 꼬리표: 전체·코스닥 × 순매수·순매도 × 금액·수량 순위 (8번)"""
    sub = {}
    for iscd in ('0000', '1001'):
        for sort in ('0', '1'):
            for div in ('1', '0'):
                sub.update(parse_sub(api.ranking(iscd, '2', sort, div)))
                time.sleep(GAP)
    return sub


# ------------------------------------------------------------
# 대상·시세 (맥 DB)
# ------------------------------------------------------------

def streaks(conn, codes, upto: str) -> Dict[str, list]:
    """upto 전날까지 외국인·기관 연속 순매수(+)·순매도(-) 일수 → {종목: [외국인, 기관]}"""
    rows = conn.execute('SELECT code, date, frgn, org FROM flow_daily WHERE date < ? AND date >= ? ORDER BY date DESC',
                        (upto, (datetime.strptime(upto, '%Y-%m-%d') - timedelta(days=60)).strftime('%Y-%m-%d'))).fetchall()
    by = {}
    for code, _, f, o in rows:
        by.setdefault(code, []).append((f or 0, o or 0))
    out = {}
    for code in codes:
        hist = by.get(code) or []
        s = []
        for k in (0, 1):
            n = 0
            for row in hist:
                v = row[k]
                if v == 0 or (n and (v > 0) != (n > 0)):
                    break
                n += 1 if v > 0 else -1
            s.append(n)
        out[code] = s
    return out


def ipo_listings(day: str, path: Path = None) -> Dict[str, list]:
    """범스 IPO db(KIND 신규상장) → 최근 상장 주권 {종목: [이름, 상장일, 상장 주식 수]}. 파일이 없거나 못 읽으면 빈 것"""
    import sqlite3
    path = Path(path or IPO_DB)
    if not path.exists():
        return {}
    since = (datetime.strptime(day, '%Y-%m-%d') - timedelta(days=NEW_LOOKBACK)).strftime('%Y-%m-%d')
    try:
        conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=10)
        try:
            rows = conn.execute("SELECT name, list_date, shares, isur_cd FROM kind_listing "
                                "WHERE sec_type = '주권' AND list_date >= ? AND list_date <= ?", (since, day)).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as e:
        log.warning('범스 IPO 신규상장을 못 읽음: %s', e)
        return {}
    # KIND 표준코드 앞 5자리 + '0' = 단축코드 (범스 IPO collect.py 와 같은 식)
    return {f'{cd}0': [n, ld, sh] for n, ld, sh, cd in rows if cd and len(cd) == 5}


def new_listings(conn, day: str, meta: dict, ipo: Dict[str, list]) -> Dict[str, list]:
    """최근 상장 보통주 → {종목: [이름, 시장, 주식 수, 상장일, 상장 N거래일째]}
    1) 범스 IPO 의 KIND 신규상장(상장 주식 수) 2) 장중 시세 quote_live 에 있는데 price_daily 에 한 번도 없던 종목
    (시총 ÷ 현재가 = 주식 수, 상장일은 오늘). N거래일째 = price_daily 에 쌓인 상장일 뒤 날짜 수 + 1"""
    from universe import is_common
    live = {r[0]: r for r in conn.execute('SELECT code, name, market, close, mcap FROM quote_live WHERE date = ?', (day,))}
    out = {}
    for code, (name, ld, sh) in ipo.items():
        if is_common(code) and sh:
            q = live.get(code)
            out[code] = [name, (q[2] if q else None) or (meta[code]['market'] if code in meta else ''), sh, ld]
    for code, (_, name, mkt, close, mcap) in live.items():
        if code in out or code in meta or not is_common(code) or not close or not mcap:
            continue
        if conn.execute('SELECT 1 FROM price_daily WHERE code = ? LIMIT 1', (code,)).fetchone():
            continue   # 거래정지였다 풀린 종목 등 — 신규 상장이 아니다
        out[code] = [name, mkt, round(mcap * 1e8 / close), day]
    for code, v in list(out.items()):
        n = conn.execute('SELECT COUNT(DISTINCT date) FROM price_daily WHERE code = ? AND date >= ? AND date < ?',
                         (code, v[3], day)).fetchone()[0] + 1
        if n > NEW_DAYS or (n == 1 and v[3] < day):   # 지난날 상장인데 price_daily 에 없으면 시세를 안 받는 종목(코넥스 등)
            del out[code]
        else:
            v.append(n)
    return out


def mac_targets(day: str) -> dict:
    """맥 DB → {'date', 'v', 'codes': {종목: [이름, 시장, 주식 수, 외국인 연속, 기관 연속]}, 'extra': [시총과 상관없이 받는 종목],
    'new': {최근 상장 종목: [상장일, 상장 N거래일째]}}
    codes 는 상장 보통주 전부다 — 시총 1,000억 컷은 실행할 때 현재가로 자른다(scan_codes). 클라우드는 DB 가 없어 이 파일을 쓴다.
    price_daily 는 전날 치까지라 상장 첫날 종목은 new_listings 로 더한다(주식 수 = KIND 상장 주식 수)"""
    import sqlite3
    import config  # noqa: F401
    from collect_naver import FLOW_MIN_MCAP, flow_targets, is_common
    conn = sqlite3.connect(DB, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        d = conn.execute('SELECT MAX(date) FROM price_daily').fetchone()[0]
        meta = {r['code']: r for r in conn.execute('SELECT code, name, market, shares, mcap FROM price_daily WHERE date = ?', (d,))
                if r['shares'] and is_common(r['code'])}
        extra = sorted(c for c in flow_targets(conn) if c in meta and (meta[c]['mcap'] or 0) < FLOW_MIN_MCAP)
        st = streaks(conn, list(meta), day)
        new = new_listings(conn, day, meta, ipo_listings(day))
    finally:
        conn.close()
    codes = {c: [m['name'], m['market'], m['shares'], *st.get(c, [0, 0])] for c, m in meta.items()}
    for c, (name, mkt, sh, *_) in new.items():
        codes.setdefault(c, [name, mkt, sh, 0, 0])
    if new:
        log.info('최근 상장: %s', ', '.join(f'{v[0]}({v[4]}일째)' for v in new.values()))
    return {'date': day, 'v': TARGETS_V, 'extra': extra, 'codes': codes,
            'new': {c: [v[3], v[4]] for c, v in new.items()}}


def scan_codes(targets: dict, prices: Dict[str, list]) -> List[str]:
    """받을 종목: 현재가 시총 1,000억 이상 + extra. 옛 형식(v 없음)은 codes 가 이미 걸러진 목록이라 그대로"""
    codes = targets.get('codes') or {}
    if (targets.get('v') or 1) < 2:
        return list(codes)
    extra = set(targets.get('extra') or [])
    return [c for c, m in codes.items() if c in extra or (prices.get(c) and prices[c][0] * m[2] / 1e8 >= MIN_MCAP)]


def mac_quotes() -> Dict[str, list]:
    """맥 장중 시세 quote_live → {종목: [가격, 등락률]}"""
    import sqlite3
    conn = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, timeout=30)
    try:
        return {c: [p, ch] for c, p, ch in conn.execute('SELECT code, close, change_pct FROM quote_live') if p}
    finally:
        conn.close()


def file_quotes(path: Path) -> Dict[str, list]:
    """사이트 quotes.json (클라우드 cloud-live 가 1분마다 받는 것) → {종목: [가격, 등락률]}"""
    d = json.loads(Path(path).read_text(encoding='utf-8'))
    return {k: v for k, v in d.items() if not k.startswith('_') and isinstance(v, list) and v and v[0]}


# ------------------------------------------------------------
# 공용 저장소 (flowi 브랜치)
# ------------------------------------------------------------

def _env():
    """config.py 가 올리는 GITHUB_TOKEN 은 대시보드 내용 쓰기 전용 → 맥은 본인 gh 로그인으로 (cloud_sync.env_no_token 과 같음).
    클라우드(GITHUB_ACTIONS)는 체크아웃이 넣어 둔 자격으로 푸시한다."""
    if os.environ.get('GITHUB_ACTIONS'):
        return dict(os.environ)
    return {k: v for k, v in os.environ.items() if k not in ('GITHUB_TOKEN', 'GH_TOKEN')}


class Store:
    """flowi 브랜치 작업 폴더. 맥은 .cloudsync/flowi 를 스스로 만들고, 클라우드는 워크플로가 만든 폴더를 받는다"""

    def __init__(self, path: Path, remote: Optional[str] = None):
        self.path = Path(path)
        self.remote = remote

    def git(self, *args, check=False, timeout=60):
        return subprocess.run(['git', *args], cwd=self.path, capture_output=True, text=True, env=_env(), timeout=timeout,
                              check=check)

    def ensure(self):
        if (self.path / '.git').exists():
            return
        self.path.mkdir(parents=True, exist_ok=True)
        self.git('init', '-q', check=True)
        url = self.remote or subprocess.run(['git', 'remote', 'get-url', 'origin'], cwd=ROOT, capture_output=True,
                                            text=True).stdout.strip()
        self.git('remote', 'add', 'origin', url, check=True)
        for k, v in (('user.name', 'flowi'), ('user.email', 'flowi@localhost')):
            self.git('config', k, v)

    def sync(self) -> bool:
        """원격 flowi 를 받아 작업 폴더를 그대로 맞춘다. 브랜치가 아직 없으면 빈 채로 둔다. 받기 실패면 False"""
        self.ensure()
        r = self.git('fetch', '-q', '--depth', '1', 'origin', BRANCH)
        if r.returncode != 0:
            if "couldn't find remote ref" in r.stderr:
                # 첫 실행: 빈 flowi 로 시작한다 (클라우드 작업 폴더는 main 을 가리키는 워크트리라 그 파일이 섞이지 않게 비운다)
                if self.git('rev-parse', '--abbrev-ref', 'HEAD').stdout.strip() not in (BRANCH, ''):
                    if self.git('checkout', '-q', '--orphan', BRANCH).returncode == 0:
                        self.git('rm', '-rfq', '--ignore-unmatch', '.')
                return True
            log.warning('flowi 받기 실패: %s', r.stderr.strip()[:200])
            return False
        self.git('checkout', '-q', '-f', '-B', BRANCH, 'FETCH_HEAD', check=True)   # 못 올린 로컬 파일은 원격 것으로 덮는다
        self.git('reset', '-q', '--hard', 'FETCH_HEAD', check=True)
        return True

    def read(self, name: str) -> dict:
        try:
            return json.loads((self.path / name).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}

    def write(self, name: str, data: dict):
        (self.path / name).write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')

    def push(self, msg: str) -> str:
        """'ok' / 'nochange' / 'rejected'(원격이 앞섬) / 'fail'"""
        self.git('add', '-A')
        if self.git('diff', '--cached', '--quiet').returncode == 0:
            return 'nochange'
        has_head = self.git('rev-parse', '-q', '--verify', 'HEAD').returncode == 0
        if not has_head:
            self.git('checkout', '-q', '--orphan', BRANCH)
        self.git('commit', '-qm', msg, check=True)
        r = self.git('push', '-q', 'origin', f'HEAD:refs/heads/{BRANCH}')
        if r.returncode == 0:
            return 'ok'
        if 'rejected' in r.stderr or 'fetch first' in r.stderr or 'non-fast-forward' in r.stderr:
            return 'rejected'
        log.warning('flowi 올리기 실패: %s', r.stderr.strip()[:200])
        return 'fail'


def merge_day(mine: dict, theirs: dict) -> dict:
    """같은 날 파일 둘을 합친다: 시점 값은 채워진 쪽, 보냄 표식은 둘 다(먼저 있던 쪽 유지)"""
    out = dict(theirs or {})
    for k in ('date',):
        out[k] = out.get(k) or mine.get(k)
    ser = {c: {w: list(v) for w, v in s.items()} for c, s in (theirs.get('series') or {}).items()}
    for c, s in (mine.get('series') or {}).items():
        cur = ser.setdefault(c, {'f': [None] * 5, 'o': [None] * 5})
        for w in ('f', 'o'):
            cur[w] = [a if a is not None else b for a, b in zip(cur[w], s.get(w) or [None] * 5)]
    out['series'] = ser
    for k in ('sub', 'px'):
        merged = dict(theirs.get(k) or {})
        for gb, v in (mine.get(k) or {}).items():
            merged.setdefault(gb, v)
        out[k] = merged
    sent = dict(mine.get('sent') or {})
    sent.update(theirs.get('sent') or {})
    out['sent'] = sent
    for k in ('final',):
        if theirs.get(k) or mine.get(k):
            out[k] = theirs.get(k) or mine.get(k)
    return out


# ------------------------------------------------------------
# 순위·메시지
# ------------------------------------------------------------

def rows_at(day: dict, targets: dict, gb: int, prices: Dict[str, list]) -> List[dict]:
    """gb 시점 종목별 금액(억)·시총 대비(%)·직전 대비(억)"""
    out = []
    codes = targets.get('codes') or {}
    new = targets.get('new') or {}
    for code, s in (day.get('series') or {}).items():
        meta, px = codes.get(code), prices.get(code)
        if not meta or not px or not meta[2]:
            continue
        price, chg = px[0], px[1]
        mcap = price * meta[2] / 1e8
        row = {'code': code, 'name': meta[0], 'mkt': meta[1], 'chg': chg, 'mcap': mcap}
        if code in new:
            row['nth'] = new[code][1]
        for w, k in (('f', 3), ('o', 4)):
            q = s[w][gb - 1]
            if q is None:
                row[w] = None
                continue
            prev = next((s[w][g - 1] for g in range(gb - 1, 0, -1) if s[w][g - 1] is not None and (w == 'f' or g >= 2)), None)
            row[w] = q * price / 1e8
            row[w + 'd'] = None if prev is None else (q - prev) * price / 1e8
            row[w + 's'] = meta[k] if len(meta) > k else 0
        out.append(row)
    return out


def top(rows: List[dict], w: str, buy: bool, n: int = TOP) -> List[dict]:
    pick = [r for r in rows if r.get(w) is not None and abs(r[w]) >= MIN_EOK and (r[w] > 0) == buy]
    pick.sort(key=lambda r: r[w] / r['mcap'] if r['mcap'] else 0, reverse=buy)
    return pick[:n]


def eok(v: float) -> str:
    return f'{v:+,.0f}억' if abs(v) >= 10 else f'{v:+,.1f}억'


def esc(s: str) -> str:
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def streak_txt(n: int, buy: bool) -> str:
    if buy and n >= 2:
        return f'{n}일째 매수 이어감'
    if not buy and n <= -2:
        return f'{-n}일째 매도 이어감'
    if buy and n <= -2:
        return f'{-n}일 매도 뒤 전환'
    if not buy and n >= 2:
        return f'{n}일 매수 뒤 전환'
    return ''


def listed_txt(nth) -> str:
    """상장 N거래일째 (연속 일수를 셀 이력이 없거나 짧은 종목)"""
    if not nth:
        return ''
    return '상장 첫날' if nth == 1 else f'상장 {nth}일째'


def line(i: int, r: dict, w: str, buy: bool, sub: Dict[str, float], prev_t: Optional[str]) -> str:
    pct = r[w] / r['mcap'] * 100 if r['mcap'] else 0
    head = f"{i} <b>{esc(r['name'])}</b>  <b>{eok(r[w])}</b> · 시총 {pct:.2f}% · {r['chg']:+.1f}%"
    tail = []
    if w == 'o' and sub:
        tail.append(' · '.join(f'{k} {v:+,.0f}' for k, v in sorted(sub.items(), key=lambda kv: -abs(kv[1]))[:3]))
    d = r.get(w + 'd')
    if prev_t and d is not None and abs(d) >= 1:
        tail.append(f'{prev_t}比 {eok(d)}')
    st = streak_txt(r.get(w + 's') or 0, buy) or listed_txt(r.get('nth'))
    if st:
        tail.append(st)
    return head + (f"\n    └ {' · '.join(tail)}" if tail else '')


def compose(day: dict, targets: dict, gb: int, prices: Dict[str, list]) -> List[str]:
    """시점 하나의 메시지 (4,000자 넘으면 외국인·기관 두 통)"""
    rows = rows_at(day, targets, gb, prices)
    sub = (day.get('sub') or {}).get(str(gb)) or {}
    prev_t = SLOTS.get(gb - 1) if gb > 2 else None
    d = datetime.strptime(day['date'], '%Y-%m-%d')
    head = (f"📊 <b>장중 수급 잠정</b> · {d:%m/%d} <b>{SLOTS[gb]}</b> 입력분\n"
            f"<i>시총 대비 순 · 금액 = 누적 순매수 수량 × 현재가</i>")
    parts = []
    for w, icon in (('o', '🏛'), ('f', '🌏')):
        blk = []
        for buy, mark in ((True, '🔴 순매수'), (False, '🔵 순매도')):
            picks = top(rows, w, buy)
            blk.append(f"\n{icon} <b>{WHO[w]} {mark[2:]}</b> {mark[:1]}")
            blk += [line(i, r, w, buy, sub.get(r['code']) or {}, prev_t) for i, r in enumerate(picks, 1)] or ['  (해당 없음)']
        parts.append('\n'.join(blk))
    one = head + '\n' + '\n'.join(parts)
    if len(one) <= 4000:
        return [one]
    return [head + '\n' + parts[0], head + '\n' + parts[1]]


# ------------------------------------------------------------
# 텔레그램
# ------------------------------------------------------------

def tg_target():
    """(토큰, 방) — @beomjun_stock_bot. 클라우드는 STOCK_TG_*, 맥은 stock-dashboard/.env 의 TELEGRAM_* (config.py 가 올림)"""
    tok = os.environ.get('STOCK_TG_TOKEN') or os.environ.get('TELEGRAM_BOT_TOKEN') or ''
    chat = os.environ.get('STOCK_TG_CHAT') or os.environ.get('TELEGRAM_CHAT_ID') or ''
    return tok.strip(), chat.strip()


def tg_send(texts: List[str]) -> bool:
    tok, chat = tg_target()
    if not tok or not chat:
        log.warning('봇 열쇠(STOCK_TG_TOKEN) 또는 방(STOCK_TG_CHAT)이 없어 보내지 않음')
        return False
    for t in texts:
        r = requests.post(f'https://api.telegram.org/bot{tok}/sendMessage', timeout=20,
                          data={'chat_id': chat, 'text': t, 'parse_mode': 'HTML', 'disable_web_page_preview': 'true'})
        if r.status_code != 200 or not r.json().get('ok'):
            log.warning('텔레그램 전송 실패 HTTP %s', r.status_code)
            return False
        time.sleep(0.5)
    return True


# ------------------------------------------------------------
# 사이트 데이터
# ------------------------------------------------------------

def site_json(day: dict, targets: dict, prices: Dict[str, list]) -> dict:
    """수급 탭 '장중 잠정' 칸: 종목마다 시점별 금액(억)·세부·연속·확정"""
    codes = targets.get('codes') or {}
    gbs = sorted({g for s in (day.get('series') or {}).values() for w in ('f', 'o') for g, v in enumerate(s[w], 1) if v is not None})
    rows = {}
    for code, s in (day.get('series') or {}).items():
        meta, px = codes.get(code), prices.get(code)
        if not meta or not px or not meta[2]:
            continue
        price = px[0]
        f = [None if v is None else round(v * price / 1e8, 1) for v in s['f']]
        o = [None if v is None else round(v * price / 1e8, 1) for v in s['o']]
        if max([abs(v) for v in f + o if v is not None] or [0]) < 1:
            continue
        r = {'n': meta[0], 'm': meta[1], 'c': px[1], 'mc': round(price * meta[2] / 1e8), 'f': f, 'o': o,
             'sf': meta[3] if len(meta) > 3 else 0, 'so': meta[4] if len(meta) > 4 else 0}
        if code in (targets.get('new') or {}):
            r['nl'] = targets['new'][code][1]
        sub = next((((day.get('sub') or {}).get(str(g)) or {}).get(code) for g in sorted(gbs, reverse=True)
                    if ((day.get('sub') or {}).get(str(g)) or {}).get(code)), None)
        if sub:
            r['sub'] = sub
        fin = (day.get('final') or {}).get('rows', {}).get(code)
        if fin:
            r['fin'] = fin
        rows[code] = r
    return {'date': day.get('date'), 'slots': [[g, SLOTS[g]] for g in gbs], 'at': day.get('at'),
            'final': bool(day.get('final')), 'rows': rows}


def write_site(out: Path, day: dict, targets: dict, prices: Dict[str, list]):
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix('.tmp')
    tmp.write_text(json.dumps(site_json(day, targets, prices), ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    tmp.replace(out)


# ------------------------------------------------------------
# 실행
# ------------------------------------------------------------

def lock(name: str):
    LOG_DIR.mkdir(exist_ok=True)
    f = open(LOG_DIR / f'{name}.lock', 'w')
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return None
    return f


STATE = LOG_DIR / 'flowi_state.json'   # 맥: 오늘 끝낸 시점 (매분 git 을 부르지 않게)


def local_done(day: str) -> set:
    try:
        d = json.loads(STATE.read_text())
        return set(d.get('done', [])) if d.get('date') == day else set()
    except (OSError, ValueError):
        return set()


def mark_local(day: str, gb):
    done = local_done(day) | {gb}
    STATE.write_text(json.dumps({'date': day, 'done': sorted(done, key=str)}))


def run(cloud: bool, store_dir: Optional[str], quotes: Optional[str], out: Optional[str], force: bool = False,
        api: Optional[Kis] = None, now: Optional[datetime] = None) -> int:
    who = 'cloud' if cloud else 'mac'
    now = now or kst_now()
    day = now.strftime('%Y-%m-%d')
    gb = due_slot(now, who)
    if force and gb is None:
        gb = max(SEND)
    if gb is None:
        return NO_WORK
    if not cloud and gb in local_done(day) and not force:
        return NO_WORK
    lk = lock('flow_intraday')
    if not lk:
        return NO_WORK
    store = Store(Path(store_dir) if store_dir else MAC_STORE)
    if not store.sync():
        return 1
    name = f'{day}.json'
    have = store.read(name)
    targets = store.read('targets.json')
    if not cloud and (targets.get('date') != day or targets.get('v') != TARGETS_V or 'new' not in targets):
        targets = mac_targets(day)
        store.write('targets.json', targets)
    if not targets.get('codes'):
        log.warning('대상 종목(targets.json)이 없음 — 맥이 한 번 돌아야 한다')
        return 1
    prices = file_quotes(Path(quotes)) if quotes else mac_quotes()
    site_out = Path(out) if out else OUT
    if str(gb) in (have.get('sent') or {}) and not force:
        if not cloud:
            write_site(site_out, have, targets, prices)
            mark_local(day, gb)
        log.info('%s 은 이미 보냄(%s)', SLOTS[gb], have['sent'][str(gb)])
        return NO_WORK
    try:
        api = api or Kis()
    except Exception as e:  # noqa: BLE001 — 키 없음·토큰 실패
        log.warning('KIS 준비 실패: %s', e)
        return NO_KEY
    probe = api.estimate(PROBE)
    if gb not in probe:
        log.info('%s 입력분이 아직 없음 (지금 %s까지)', SLOTS[gb], SLOTS.get(max(probe)) if probe else '없음')
        return NO_WORK
    t0 = time.time()
    series = scan(api, scan_codes(targets, prices))
    sub = scan_sub(api)
    log.info('%s 입력분: %d종목 %.0f초', SLOTS[gb], len(series), time.time() - t0)
    mine = {'date': day, 'at': now.strftime('%H:%M'), 'series': series, 'sub': {str(gb): sub},
            'px': {str(gb): {c: prices[c] for c in series if c in prices}}}
    for attempt in range(3):
        if attempt:
            store.sync()
        merged = merge_day(mine, store.read(name))
        if str(gb) in (merged.get('sent') or {}) and not force:
            store.write(name, merged)
            store.push(f'{day} {SLOTS[gb]} 값 더함 ({who})')
            write_site(site_out, merged, targets, prices)
            if not cloud:
                mark_local(day, gb)
            log.info('그새 %s 가 보냄 — 안 보낸다', merged['sent'][str(gb)])
            return 0
        merged.setdefault('sent', {})[str(gb)] = f'{who} {datetime.now():%H:%M:%S}'
        merged['at'] = now.strftime('%H:%M')
        store.write(name, merged)
        res = store.push(f'{day} {SLOTS[gb]} 보냄 ({who})')
        if res == 'rejected':
            continue
        if res == 'fail':
            log.warning('flowi 에 표식을 못 올려 보내지 않음 (중복 발송 방지)')
            write_site(site_out, merged, targets, prices)
            return 1
        write_site(site_out, merged, targets, prices)
        ok = tg_send(compose(merged, targets, gb, prices))
        if not cloud:
            mark_local(day, gb)
        log.info('%s 보냄: %s', SLOTS[gb], ok)
        return 0
    log.warning('flowi 올리기가 세 번 밀림 — 다음 분에 다시')
    return 1


def compose_final(day: dict, targets: dict, fin: Dict[str, dict]) -> List[str]:
    """확정치 순위 + 마지막 잠정과 비교"""
    codes = targets.get('codes') or {}
    last = max((g for g in SLOTS if str(g) in (day.get('sent') or {})), default=None)
    px = ((day.get('px') or {}).get(str(last)) or {}) if last else {}
    d = datetime.strptime(day['date'], '%Y-%m-%d')
    head = (f"✅ <b>수급 확정</b> · {d:%m/%d} 종가 기준\n"
            f"<i>시총 대비 순 · 괄호는 {SLOTS[last]} 잠정</i>" if last else f"✅ <b>수급 확정</b> · {d:%m/%d} 종가 기준")
    blocks = [head]
    for w, icon in (('o', '🏛'), ('f', '🌏')):
        for buy in (True, False):
            pick = [(c, r) for c, r in fin.items() if r.get(w) is not None and abs(r[w]) >= MIN_EOK and (r[w] > 0) == buy
                    and r.get('mc')]
            pick.sort(key=lambda cr: cr[1][w] / cr[1]['mc'], reverse=buy)
            blocks.append(f"\n{icon} <b>{WHO[w]} {'순매수' if buy else '순매도'}</b> {'🔴' if buy else '🔵'}")
            for i, (c, r) in enumerate(pick[:TOP], 1):
                s = (day.get('series') or {}).get(c, {}).get(w) or []
                q = s[last - 1] if last and len(s) >= last else None
                was = f' (잠정 {eok(q * px[c][0] / 1e8)})' if q is not None and c in px else ''
                txt = f"{i} <b>{esc(r['n'])}</b>  <b>{eok(r[w])}</b>{was} · 시총 {r[w] / r['mc'] * 100:.2f}% · {r['c']:+.1f}%"
                if w == 'o' and r.get('sub'):
                    txt += '\n    └ ' + ' · '.join(f'{k} {v:+,.0f}' for k, v in sorted(r['sub'].items(), key=lambda kv: -abs(kv[1]))[:3])
                blocks.append(txt)
            if not pick:
                blocks.append('  (해당 없음)')
    msg = '\n'.join(blocks)
    return [msg] if len(msg) <= 4000 else [msg[:3990] + '\n…']


def final_rows(conn, date: str, extra=(), fallback: Optional[Dict[str, tuple]] = None) -> Dict[str, dict]:
    """flow_daily(수량·종가) + flow_detail(기관 세부, 백만원) → {종목: {n, c, mc, f, o, sub}}
    시총 = 그날 종가 × 주식 수(price_daily 마지막 날). price_daily 는 다음 날 아침에야 그날 치가 들어와서(2026-12-01 확인)
    같은 날짜로 붙이면 저녁 확정판이 0종목이 된다. 등락률은 직전 거래일 종가 대비. 장중과 같은 1,000억 컷(+ extra).
    fallback {종목: (이름, 주식 수)} 은 price_daily 에 아직 없는 상장 첫날 종목 몫(targets.json 의 new)"""
    out = {}
    extra = set(extra)
    det = {r[0]: r for r in conn.execute(
        f"SELECT code, frgn, org, {', '.join(k for k, _ in SUB_DB)} FROM flow_detail WHERE date = ?", (date,))}
    pd = conn.execute('SELECT MAX(date) FROM price_daily').fetchone()[0]
    meta = {c: (n, sh) for c, n, sh in conn.execute('SELECT code, name, shares FROM price_daily WHERE date = ?', (pd,))}
    prev_d = conn.execute('SELECT MAX(date) FROM flow_daily WHERE date < ?', (date,)).fetchone()[0]
    prev = dict(conn.execute('SELECT code, close FROM flow_daily WHERE date = ?', (prev_d,))) if prev_d else {}
    for code, f, o, close in conn.execute('SELECT code, frgn, org, close FROM flow_daily WHERE date = ?', (date,)):
        name, shares = meta.get(code) or (fallback or {}).get(code) or (None, None)
        if not close or not shares or not name:
            continue
        mcap = close * shares / 1e8
        if mcap < MIN_MCAP and code not in extra:
            continue
        chg = (close / prev[code] - 1) * 100 if prev.get(code) else 0.0
        r = {'n': name, 'c': round(chg, 2), 'mc': mcap, 'f': (f or 0) * close / 1e8, 'o': (o or 0) * close / 1e8}
        if code in det:
            dd = det[code]
            if dd[1] is not None:
                r['f'] = dd[1] / 100
            if dd[2] is not None:
                r['o'] = dd[2] / 100
            sub = {name_: round(v / 100, 1) for (k, name_), v in zip(SUB_DB, dd[3:]) if v and abs(v) >= 50}
            if sub:
                r['sub'] = sub
        out[code] = r
    return out


def final(force: bool = False) -> int:
    """확정치가 마지막 장중 잠정 날짜로 들어왔으면 확정판을 한 번 보낸다 (맥)"""
    import sqlite3
    store = Store(MAC_STORE)
    lk = lock('flow_intraday')
    if not lk:
        return NO_WORK
    conn = sqlite3.connect(f'file:{DB}?mode=ro', uri=True, timeout=30)
    try:
        date = conn.execute('SELECT MAX(date) FROM flow_daily').fetchone()[0]
        if not date:
            return NO_WORK
        if not force:
            try:
                st = json.loads(STATE.read_text())
            except (OSError, ValueError):
                st = {}
            if st.get('final') == date:
                return NO_WORK
        if not store.sync():
            return 1
        name = f'{date}.json'
        newer = [p.stem for p in store.path.glob('20*.json') if p.stem > date and (store.read(p.name).get('sent'))]
        if newer:   # 다음 거래일 장중이 이미 나갔으면 지난 날짜 확정판은 보내지 않는다 (뒤늦게 들어온 확정치)
            log.info('%s 확정치는 늦게 들어옴 — %s 장중이 이미 나가 건너뜀', date, newer[0])
            return NO_WORK
        day = store.read(name)
        if not day.get('sent') or (day.get('final') and not force):
            return NO_WORK
        tg = store.read('targets.json')
        fb = {c: (tg['codes'][c][0], tg['codes'][c][2]) for c in (tg.get('new') or {}) if c in (tg.get('codes') or {})}
        fin = final_rows(conn, date, tg.get('extra') or (), fb)
    finally:
        conn.close()
    if len(fin) < 100:
        log.info('확정치가 아직 덜 들어옴 (%d종목)', len(fin))
        return NO_WORK
    day['final'] = {'at': datetime.now().strftime('%Y-%m-%d %H:%M'),
                    'rows': {c: {'f': round(r['f'], 1), 'o': round(r['o'], 1)} for c, r in fin.items()}}
    store.write(name, day)
    if store.push(f'{date} 확정판') not in ('ok', 'nochange'):
        return 1
    ok = tg_send(compose_final(day, store.read('targets.json'), fin))
    try:
        st = json.loads(STATE.read_text())
    except (OSError, ValueError):
        st = {}
    STATE.write_text(json.dumps({**st, 'final': date}))
    if date == kst_now().strftime('%Y-%m-%d'):
        write_site(OUT, day, store.read('targets.json'), mac_quotes())
    log.info('확정판 보냄: %s', ok)
    return 0


def build() -> int:
    store = Store(MAC_STORE)
    if not store.sync():
        return 1
    day = kst_now().strftime('%Y-%m-%d')
    d = store.read(f'{day}.json')
    if not d.get('series'):
        return NO_WORK
    write_site(OUT, d, store.read('targets.json'), mac_quotes())
    return 0


def preview(gb: Optional[int]) -> int:
    store = Store(MAC_STORE)
    store.sync()
    day = store.read(f'{kst_now():%Y-%m-%d}.json')
    if not day.get('series'):
        print('오늘 받은 것이 없음')
        return NO_WORK
    gb = gb or max(int(g) for g in (day.get('sent') or {'5': 1}))
    for t in compose(day, store.read('targets.json'), gb, mac_quotes()):
        print(t, f'\n--- {len(t)}자\n')
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['run', 'final', 'build', 'preview'])
    ap.add_argument('--cloud', action='store_true')
    ap.add_argument('--store')
    ap.add_argument('--quotes')
    ap.add_argument('--out')
    ap.add_argument('--slot', type=int)
    ap.add_argument('--force', action='store_true')
    a = ap.parse_args()
    LOG_DIR.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s',
                        handlers=[logging.StreamHandler(sys.stdout)] if a.cloud or a.cmd == 'preview' else
                        [logging.FileHandler(LOG_DIR / f'flow_intraday_{datetime.now():%Y%m%d}.log', encoding='utf-8')])
    try:
        import config  # noqa: F401  (.env → KIS·봇 열쇠. 클라우드는 환경변수로 받는다)
    except Exception:  # noqa: BLE001
        pass
    if a.cmd == 'run':
        return run(a.cloud, a.store, a.quotes, a.out, a.force)
    if a.cmd == 'final':
        return final(a.force)
    if a.cmd == 'build':
        return build()
    return preview(a.slot)


if __name__ == '__main__':
    sys.exit(main())
