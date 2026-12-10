"""
논지 추적 (순수 계산 — 네트워크·DB 없음, tests/test_thesis.py). 계획 docs/memo-roadmap.md S6

메모 원칙: 밸류에이션은 Bear/Base/Bull 밴드와 기준 연도를 정해 두고, 종목마다 키차트 5개 이하를 따라간다.
PER 50배면 이익 성장 50% 가 이어져야 맞다. 성장률이 가속하는지 둔화하는지가 핵심. 팔 사유는 둘 — 틀렸다, 더 좋은 게 나왔다.
화면의 목적은 가진 논지가 아직 맞는지를 숫자로 매일 확인하는 것. 점수를 합쳐 순위를 매기지 않는다.

키차트 종류 (k)
  op_est   기준 연도 영업이익 추정 (컨센 스냅샷 이력, 억원). 기준 연도 기본 = 내년(fy0 + 1)
  op_yoy   분기 영업이익 전년비 (소수, 0.2 = 20%). 전년 같은 분기가 0 이하면 비운다(흑자전환·적자 지속)
  rev_yoy  분기 매출 전년비
  por      POR = 시총 ÷ 영업이익. basis 'fwd' = 기준 연도 추정(기본), 'ttm' = 최근 4개 분기 실적(공시일부터 반영)
  mcap     시총 (억원)
  pqc      범스 PQC 계열의 3개월 합 전년비 (sid, PQC 의 yoy3 그대로)
  cons     범스 컨슈머 수출 묶음의 3개월 합 전년비 (fid) — 잠긴 자료라 숫자를 싣지 않고 방향·밴드 위치만

밴드 (thesis_watch.json)
  band = {bear, base, bull}  bear ≤ base ≤ bull (값이 클수록 좋은 쪽으로 적는다 — POR·시총도 bear 가 낮은 값)
  band = 'auto'              최근 AUTO_YEARS 년 관측값의 25·50·75 분위 (기계적으로 뽑은 것 — 판단이 아니다). POR 은 실적 기준(ttm)으로 바뀐다
  band = null                밴드 미설정
이탈 (밴드를 벗어났다고 볼 기준)
  out = 'down'  Bear 아래 = 논지가 틀렸을 수 있다 (숫자 지표의 기본)
  out = 'up'    Bull 위   = 목표에 닿았다, 더 좋은 게 있는지 볼 때 (밸류 지표 시총·POR 의 기본)
  out = 'both'
  persist = 관측 단위(일·스냅샷·분기·월)로 몇 번 연속 밖이어야 이탈로 보는지. 그 전에는 '밖 (n/persist)' 로만 표시
"""

from datetime import date, timedelta
from typing import Dict, List, Optional, Sequence, Tuple

MAX_CHARTS = 5            # 종목당 키차트 수
ACCEL_PP = 0.02           # 전년비가 직전 분기보다 이만큼(2%p) 넘게 커지면 가속, 작아지면 둔화. 사이는 '비슷'
BASE_SMALL = 3.0          # 두 분기 중 하나라도 전년비가 +300% 를 넘으면 기저가 작아 가속·둔화를 가리지 않는다('기저 작음')
REV_STEP = 0.001          # 컨센 스냅샷끼리 이만큼(0.1%) 넘게 바뀐 날만 리비전 한 번으로 센다
REV_STREAK = 2            # 리비전 연속 횟수
PEG_X = 1.5               # PER > 성장률(%) × 1.5 면 표시
AUTO_YEARS = 3            # 자동 밴드: 최근 몇 년 관측값
AUTO_Q = (0.25, 0.5, 0.75)
AUTO_MIN_N = 8            # 자동 밴드를 만들 최소 관측 수
ALERT_DAYS = 30           # 알림: 최근 며칠 안에 생긴 변화만
YOY_QUARTERS = 12         # 분기 전년비 차트: 최근 분기 수
PQC_MONTHS = 36           # PQC·컨슈머 차트: 최근 달 수
CHART_YEARS = 3           # 시총·POR 차트: 최근 몇 년 (주간 마지막 거래일)

KINDS = {
    #          이름                       단위    기본 이탈  연속  자동 밴드
    'op_est': ('영업이익 추정',            'eok', 'down', 2, False),
    'op_yoy': ('분기 영업이익 전년비',      'pct', 'down', 1, True),
    'rev_yoy': ('분기 매출 전년비',         'pct', 'down', 1, True),
    'por': ('POR',                        'x',   'up',   5, True),
    'mcap': ('시총',                      'eok', 'up',   5, True),
    'pqc': ('PQC 계열',                   'pct', 'down', 2, True),
    'cons': ('컨슈머 수출',                'pct', 'down', 2, True),
}
UNIT_OBS = {'op_est': '스냅샷', 'op_yoy': '분기', 'rev_yoy': '분기', 'por': '거래일', 'mcap': '거래일', 'pqc': '달', 'cons': '달'}
VALUE_KINDS = ('por', 'mcap')   # 밸류 지표 — Bull 위는 '목표 도달', 숫자 지표 Bear 아래는 '논지 점검'
QN = {'11013': 1, '11012': 2, '11014': 3, '11011': 4}


# ---------- 분기 실적 ----------

def qlabel(y: int, q: int) -> str:
    return f'{q}Q{str(y)[2:]}'


def quarters_from_fin(rows: Sequence[tuple]) -> List[dict]:
    """history.db fin 줄 [(year, reprt, fs, acc, cur, cur_add, prev, prev_add, rcept)] (원) → 분기 목록 (억원).
    연결(CFS)에 영업이익이 있으면 연결, 없으면 별도. 사업보고서(연간)는 3분기 누적을 빼서 4분기만 남긴다.
    {y, q, d(공시일), sales, op, ni, sales_py, op_py, ni_py} — _py 는 같은 보고서의 전년 같은 분기 값"""
    raw: Dict[Tuple[int, str], dict] = {}
    for year, rp, fs, acc, cur, cur_add, prev, prev_add, rcept in rows:
        if rp not in QN:
            continue
        d = raw.setdefault((year, rp), {})
        d.setdefault(fs, {})[acc] = (cur, cur_add, prev, prev_add)
        d['rcept'] = max(d.get('rcept') or '', rcept or '')
    out = []
    for (year, rp), d in raw.items():
        fs = 'CFS' if 'op' in d.get('CFS', {}) else 'OFS'
        if 'op' not in d.get(fs, {}) or not d.get('rcept'):
            continue
        q = QN[rp]
        row = {'y': year, 'q': q, 'd': f"{d['rcept'][:4]}-{d['rcept'][4:6]}-{d['rcept'][6:8]}"}
        for acc in ('sales', 'op', 'ni'):
            a = d[fs].get(acc)
            if not a:
                continue
            cur, _, prev, _ = a
            if q == 4:
                q3 = raw.get((year, '11014'), {}).get(fs, {}).get(acc)
                if not q3 or q3[1] is None or cur is None:
                    continue
                cur = cur - q3[1]
                prev = prev - q3[3] if prev is not None and q3[3] is not None else None
            if cur is not None:
                row[acc] = round(cur / 1e8, 1)
            if prev is not None:
                row[acc + '_py'] = round(prev / 1e8, 1)
        if row.get('op') is not None:
            out.append(row)
    out.sort(key=lambda r: (r['y'], r['q']))
    return out


def quarters_from_fund(f: dict) -> List[dict]:
    """펀더 탭 public/data/fund/{코드}.json → 분기 목록 (억원, 공시일은 rep 의 접수번호 앞 8자리)"""
    out = []
    rep = f.get('rep') or {}
    for i, qd in enumerate(f.get('q') or []):
        y, m = int(qd[:4]), int(qd[5:7])
        r = rep.get(qd) or ''
        row = {'y': y, 'q': (m - 1) // 3 + 1, 'd': f'{r[:4]}-{r[4:6]}-{r[6:8]}' if len(r) >= 8 else None}
        for src, acc in (('rev', 'sales'), ('op', 'op'), ('np', 'ni')):
            v = (f.get(src) or [None] * (i + 1))[i]
            if v is not None:
                row[acc] = v
        if row.get('op') is not None:
            out.append(row)
    return out


def yoy_series(qs: List[dict], acc: str) -> List[dict]:
    """분기 전년비 [{q(라벨), d, v, cur, py, note}] — 전년 값은 같은 보고서의 전년 칸(_py), 없으면 4분기 전 값.
    전년 값이 0 이하면 v = None (note 흑자전환·적자 지속)"""
    by = {(r['y'], r['q']): r for r in qs}
    out = []
    for r in qs:
        cur = r.get(acc)
        if cur is None:
            continue
        py = r.get(acc + '_py')
        if py is None:
            py = (by.get((r['y'] - 1, r['q'])) or {}).get(acc)
        v, note = None, None
        if py is None:
            note = '전년 없음'
        elif py <= 0:
            note = '흑자전환' if cur > 0 else '적자 지속'
        else:
            v = round(cur / py - 1, 4)
            if cur < 0:
                note = '적자 전환'
        out.append({'q': qlabel(r['y'], r['q']), 'd': r.get('d'), 'v': v, 'cur': cur, 'py': py, 'note': note})
    return out


def _accel_word(last: float, prev: float) -> str:
    if max(last, prev) > BASE_SMALL:
        return '기저 작음'
    diff = last - prev
    return '가속' if diff >= ACCEL_PP else '둔화' if diff <= -ACCEL_PP else '비슷'


def accel_text(st: str, last: float, prev: float) -> str:
    """화면 글: 두 분기 모두 감소면 '감소 폭 축소·확대' 로 바꿔 쓴다 (판정 st 는 그대로)"""
    if last < 0 and prev < 0 and st in ('가속', '둔화'):
        return '감소 폭 축소' if st == '가속' else '감소 폭 확대'
    return st


def accel(ys: List[dict]) -> Optional[dict]:
    """마지막 분기 전년비 vs 직전 분기 → {st 가속·둔화·비슷·기저 작음, word(화면 글), last, prev, q, pq, d, diff, was(직전 분기의 판정)}.
    마지막 두 분기 중 하나라도 전년비가 비어 있으면 None"""
    if len(ys) < 2 or ys[-1]['v'] is None or ys[-2]['v'] is None:
        return None
    a, b = ys[-1], ys[-2]
    st = _accel_word(a['v'], b['v'])
    was = None
    if len(ys) >= 3 and ys[-3]['v'] is not None:
        was = _accel_word(b['v'], ys[-3]['v'])
    return {'st': st, 'word': accel_text(st, a['v'], b['v']), 'last': a['v'], 'prev': b['v'], 'q': a['q'], 'pq': b['q'],
            'd': a.get('d'), 'diff': round(a['v'] - b['v'], 4), 'was': was}


def ttm_points(qs: List[dict], acc: str = 'op') -> List[Tuple[str, float]]:
    """[(공시일, 최근 4개 분기 합)] — 이어진 4개 분기가 모두 있을 때만"""
    by = {(r['y'], r['q']): r for r in qs}
    out = []
    for r in qs:
        if not r.get('d'):
            continue
        keys, (y, q) = [], (r['y'], r['q'])
        for _ in range(4):
            keys.append((y, q))
            y, q = (y, q - 1) if q > 1 else (y - 1, 4)
        vals = [(by.get(k) or {}).get(acc) for k in keys]
        if all(v is not None for v in vals):
            out.append((r['d'], round(sum(vals), 1)))
    out.sort()
    return out


def asof_value(points: List[Tuple[str, float]], d: str) -> Optional[float]:
    """d 날짜에 알 수 있던 마지막 값 (points 는 날짜 순)"""
    v = None
    for pd, pv in points:
        if pd > d:
            break
        v = pv
    return v


def por_series(mc: List[Tuple[str, float]], denom: List[Tuple[str, float]]) -> List[Tuple[str, Optional[float]]]:
    """[(날짜, 시총 ÷ 그날 알던 영업이익)] — 영업이익이 0 이하면 None (적자)"""
    out = []
    j, cur = 0, None
    for d, m in mc:
        while j < len(denom) and denom[j][0] <= d:
            cur = denom[j][1]
            j += 1
        out.append((d, round(m / cur, 2) if cur and cur > 0 and m else None))
    return out


def weekly(points: List[Tuple[str, float]]) -> List[Tuple[str, float]]:
    """일별 → 주마다 마지막 날 (마지막 날은 꼭 남긴다)"""
    out, key = [], None
    for d, v in points:
        k = date.fromisoformat(d).isocalendar()[:2]
        if k == key:
            out[-1] = (d, v)
        else:
            out.append((d, v))
            key = k
    return out


# ---------- 컨센 리비전 ----------

def revisions(snaps: List[Tuple[str, float]]) -> List[dict]:
    """스냅샷 [(날짜, 추정치)] → 리비전 [{d, r}] — 직전 스냅샷보다 REV_STEP 넘게 바뀐 날"""
    out, prev = [], None
    for d, v in snaps:
        if v is None:
            continue
        if prev is not None and prev > 0:
            r = v / prev - 1
            if abs(r) > REV_STEP:
                out.append({'d': d, 'r': round(r, 4)})
        prev = v
    return out


def rev_streak(evs: List[dict], snaps: List[Tuple[str, float]]) -> dict:
    """마지막 REV_STREAK 번 리비전이 모두 위면 '2회 연속 상향', 모두 아래면 '2회 연속 하향'. n·기간을 같이 낸다"""
    ds = [d for d, v in snaps if v is not None]
    out = {'n': len(evs), 'snaps': len(ds), 'from': ds[0] if ds else None, 'to': ds[-1] if ds else None, 'st': None,
           'steps': [e['r'] for e in evs[-REV_STREAK:]], 'd': evs[-1]['d'] if evs else None}
    if len(evs) >= REV_STREAK:
        last = evs[-REV_STREAK:]
        if all(e['r'] > 0 for e in last):
            out['st'] = f'{REV_STREAK}회 연속 상향'
        elif all(e['r'] < 0 for e in last):
            out['st'] = f'{REV_STREAK}회 연속 하향'
    return out


# ---------- PER 과 성장률 ----------

def _year(series: Sequence, y: int) -> Optional[float]:
    for row in series or []:
        if row[0] == y:
            return row[1]
    return None


def peg(s: dict, mc: Optional[float], fy0: int) -> Optional[dict]:
    """PER(시총 ÷ 내년 순이익 추정) 대 향후 2년 순이익 성장률(fy0 → fy0+2 연율).
    순이익 추정이 없으면 영업이익(POR)으로 대신한다 (basis = 'op'). ratio = 배수 ÷ (성장률 × 100), flag = 배수 > 성장률(%) × PEG_X"""
    if not mc:
        return None
    for basis, key in (('ni', 'ni'), ('op', 'op')):
        ser = (s or {}).get(key)
        a, b, c = _year(ser, fy0), _year(ser, fy0 + 1), _year(ser, fy0 + 2)
        if a is None or b is None or c is None:
            continue
        out = {'basis': basis, 'fy0': fy0, 'v0': a, 'v1': b, 'v2': c, 'mc': mc, 'mult': None, 'g': None, 'ratio': None, 'flag': False, 'why': None}
        if b <= 0:
            out['why'] = '내년 적자 추정 — 배수 없음'
            return out
        out['mult'] = round(mc / b, 1)
        if a <= 0 or c <= 0:
            out['why'] = '기준 연도 적자 — 성장률 계산 안 함' if a <= 0 else '2년 뒤 적자 추정'
            return out
        g = (c / a) ** 0.5 - 1
        out['g'] = round(g, 4)
        if g <= 0:
            out['flag'] = True
            out['why'] = '이익 성장 없음 — 비율 계산 안 함'
            return out
        out['ratio'] = round(out['mult'] / (g * 100), 2)
        out['flag'] = out['mult'] > g * 100 * PEG_X
        return out
    return None


# ---------- 밴드 ----------

def quantile(vals: Sequence[float], p: float) -> float:
    xs = sorted(vals)
    if len(xs) == 1:
        return xs[0]
    k = (len(xs) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def auto_band(points: List[Tuple[str, Optional[float]]], last_day: str, years: int = AUTO_YEARS, nd: int = 4) -> Optional[dict]:
    """최근 years 년 관측값의 25·50·75 분위 → {bear, base, bull, src: 'auto', n, from, to}. 관측이 AUTO_MIN_N 개 미만이면 None"""
    cut = (date.fromisoformat(last_day) - timedelta(days=365 * years)).isoformat()
    xs = [(d, v) for d, v in points if v is not None and d >= cut]
    if len(xs) < AUTO_MIN_N:
        return None
    vals = [v for _, v in xs]
    b = [round(quantile(vals, p), nd) for p in AUTO_Q]
    return {'bear': b[0], 'base': b[1], 'bull': b[2], 'src': 'auto', 'n': len(xs), 'from': xs[0][0], 'to': xs[-1][0]}


def band_ok(band) -> bool:
    if not isinstance(band, dict):
        return False
    try:
        return float(band['bear']) <= float(band['base']) <= float(band['bull'])
    except (KeyError, TypeError, ValueError):
        return False


def zone(v: float, band: dict) -> str:
    if v < band['bear']:
        return 'Bear 아래'
    if v < band['base']:
        return 'Bear~Base'
    if v <= band['bull']:
        return 'Base~Bull'
    return 'Bull 위'


def position(v: float, band: dict) -> float:
    """막대 위치: bear 0 · base 0.5 · bull 1 사이를 잇는다. 밖은 −0.15 · 1.15 에서 자른다"""
    bear, base, bull = band['bear'], band['base'], band['bull']
    if v <= base:
        p = 0.5 * (v - bear) / (base - bear) if base > bear else (0.5 if v >= bear else -1)
    else:
        p = 0.5 + 0.5 * (v - base) / (bull - base) if bull > base else (0.5 if v <= bull else 2)
    return round(max(-0.15, min(1.15, p)), 3)


def band_check(points: List[Tuple[str, Optional[float]]], band: dict, out: str, persist: int) -> Optional[dict]:
    """관측 [(날짜, 값)] 과 밴드 → {now, d, zone, pos, side(밖이면 'down'·'up'), run(연속 밖 횟수), since(밖이 시작된 날),
    state: 'in' 안 · 'watch' 밖이지만 persist 미만이거나 이탈로 보지 않는 쪽 · 'down'·'up' 이탈}"""
    xs = [(d, v) for d, v in points if v is not None]
    if not xs or not band_ok(band):
        return None
    d, now = xs[-1]
    side = 'down' if now < band['bear'] else 'up' if now > band['bull'] else None
    run, since = 0, None
    if side:
        for pd, pv in reversed(xs):
            s = 'down' if pv < band['bear'] else 'up' if pv > band['bull'] else None
            if s != side:
                break
            run += 1
            since = pd
    counted = side and (out == 'both' or out == side)
    state = 'in' if not side else (side if counted and run >= persist else 'watch')
    return {'now': now, 'd': d, 'zone': zone(now, band), 'pos': position(now, band), 'side': side,
            'run': run, 'since': since, 'state': state, 'counted': bool(counted)}


# ---------- 설정 ----------

def chart_spec(raw: dict) -> dict:
    """thesis_watch.json 의 키차트 한 칸 → 기본값을 채운 것. 모르는 종류는 err"""
    k = raw.get('k')
    if k not in KINDS:
        return {'k': k, 'err': f'모르는 종류 {k}'}
    label, unit, out, persist, _ = KINDS[k]
    spec = dict(raw)
    spec.setdefault('out', out)
    spec.setdefault('persist', persist)
    if spec['out'] not in ('down', 'up', 'both'):
        spec['err'] = f"이탈 기준 out 은 down·up·both 중 하나 (지금 {spec['out']})"
    if k == 'por':
        spec.setdefault('basis', 'fwd')
        if spec.get('band') == 'auto':
            spec['basis'] = 'ttm'                      # 추정 기준 POR 은 이력이 짧아 실적 기준 분포로 잰다
    if k == 'pqc' and not spec.get('sid'):
        spec['err'] = 'pqc 는 sid(계열 이름)가 있어야 합니다'
    if k == 'cons' and not spec.get('fid'):
        spec['err'] = 'cons 는 fid(수출 묶음 이름)가 있어야 합니다'
    b = spec.get('band')
    if isinstance(b, dict) and not band_ok(b):
        spec['err'] = '밴드는 bear ≤ base ≤ bull 숫자여야 합니다'
    return spec


def default_charts(pqc_sid: Optional[str]) -> List[dict]:
    """자동 초안(공부 리스트 1티어, 설정 없음): 추정 추이 · 분기 영업이익 전년비 · POR · 연결된 PQC 계열. 밴드는 비운다"""
    out = [{'k': 'op_est'}, {'k': 'op_yoy'}, {'k': 'por'}]
    if pqc_sid:
        out.append({'k': 'pqc', 'sid': pqc_sid})
    return [chart_spec(dict(c, band=None)) for c in out]


def pick_pqc_link(links: Sequence[dict]) -> Optional[dict]:
    """PQC 연결 중 하나: 검증 통과(pass) > 판정 '검증' > '업황' > 나머지, 같으면 노출도 w 큰 것. '표본 부족' 은 뺀다"""
    rank = {'검증': 2, '업황': 1}
    xs = [l for l in links or [] if l.get('verdict') != '표본 부족' and l.get('sid')]
    if not xs:
        return None
    return max(xs, key=lambda l: (bool(l.get('pass')), rank.get(l.get('verdict'), 0), l.get('w') or 0))


def yoy3_monthly(usd: Sequence[Optional[float]], months: Sequence[str]) -> List[Tuple[str, Optional[float]]]:
    """월 금액 → [(YYYY-MM, 최근 3개월 합 ÷ 1년 전 같은 3개월 합 − 1)] (PQC·컨슈머의 yoy3 와 같은 정의)"""
    out = []
    for i, m in enumerate(months):
        if i < 14:
            continue
        a, b = usd[i - 2:i + 1], usd[i - 14:i - 11]
        if any(x is None for x in a + b) or sum(b) <= 0:
            out.append((m, None))
        else:
            out.append((m, round(sum(a) / sum(b) - 1, 4)))
    return out


# ---------- 알림 ----------

def _md(d: str) -> str:
    return f'{int(d[5:7])}/{int(d[8:10])}'


def _pct(v: float) -> str:
    return f'{v * 100:+.0f}%'


def alerts_for(st: dict, today: str) -> List[dict]:
    """종목 하나 → 최근 ALERT_DAYS 일 안의 변화 [{c, d, t, k, tone}]
    k: band(밴드 이탈 — 사용자 밴드라 공개판에서 뺀다) · accel(영업이익 전년비가 가속·둔화로 바뀜) · rev(리비전 연속)
    tone: good(논지에 좋은 쪽 — 가속·상향·숫자 지표 Bull 위) · bad(나쁜 쪽 — 둔화·하향·Bear 아래) · check(밸류 지표 Bull 위 = 목표 도달, 팔 사유 '더 좋은 게 나왔다'를 볼 때)"""
    cut = (date.fromisoformat(today) - timedelta(days=ALERT_DAYS)).isoformat()
    c, out = st['c'], []
    ex = '(예시 밴드) ' if '예시' in (st.get('status') or '') else ''
    for ch in st.get('charts', []):
        ck = ch.get('check') or {}
        if ck.get('state') in ('down', 'up') and (ck.get('since') or '') >= cut:
            word = 'Bear 아래' if ck['state'] == 'down' else 'Bull 위'
            why = ('목표 도달' if ck['state'] == 'up' else '가격만 빠짐') if ch['k'] in VALUE_KINDS else ('논지 점검' if ck['state'] == 'down' else '기대 넘음')
            tone = 'bad' if ck['state'] == 'down' else ('check' if ch['k'] in VALUE_KINDS else 'good')
            out.append({'c': c, 'd': ck['since'], 'k': 'band', 'tone': tone, 't': f"{ex}{ch['label']} {word} — {why}"})
    a = (st.get('accel') or {}).get('op')           # 알림은 영업이익만 (매출은 화면 배지로)
    if a and a.get('was') in ('가속', '둔화', '비슷') and a['st'] != a['was'] and a['st'] in ('가속', '둔화') and (a.get('d') or '') >= cut:
        out.append({'c': c, 'd': a['d'], 'k': 'accel', 'tone': 'good' if a['st'] == '가속' else 'bad',
                    't': f"{a['q']} 영업이익 전년비 {a.get('word') or a['st']}({_pct(a['prev'])}→{_pct(a['last'])})"})
    r = st.get('rev') or {}
    if r.get('st') and (r.get('d') or '') >= cut:
        out.append({'c': c, 'd': r['d'], 'k': 'rev', 'tone': 'good' if r['st'].endswith('상향') else 'bad', 't': f"{r.get('fy', '')}E 영업이익 추정 {r['st']}"})
    return out


# ---------- 공개판 ----------

PRIVATE = ('thesis', 'wrong_if', 'memo', 'status')       # 종목 줄에서 빼는 것 (사용자의 판단)
CHART_PRIVATE = ('band', 'check', 'memo', 'out', 'persist', 'band_note')


def public_view(data: dict) -> dict:
    """공개판: 밴드·메모·논지 글, 밴드에서 나온 이탈 판정과 밴드 알림을 뺀다. 자동 1티어(auto1)가 아닌 종목(사람이 설정해서, 또는 1티어로 고정해서 들어온 것)은 통째로 뺀다 — 무엇을 따로 보고 있는지도 내 판단이다. 설정 종목은 자동 1티어여도 뺀다(고른 키차트만으로도 설정이 드러난다). 설정·밴드 개수도 싣지 않는다"""
    out = dict(data)
    rows = []
    for s in data['stocks']:
        if s.get('src') != 'auto' or not s.get('auto1'):
            continue                                       # 사람이 설정했거나 1티어로 고정해서 들어온 종목 (공개판에 안 낸다 — 고른 키차트만으로도 설정이 드러난다)
        x = {k: v for k, v in s.items() if k not in PRIVATE}
        x['charts'] = [{k: v for k, v in ch.items() if k not in CHART_PRIVATE} for ch in s.get('charts', [])]
        rows.append(x)
    out['stocks'] = rows
    keep = {s['c'] for s in rows}
    out['alerts'] = [a for a in data.get('alerts', []) if a.get('k') != 'band' and a['c'] in keep]
    out['pub'] = True
    if 'counts' in data:
        out['counts'] = dict(data['counts'], band_out=None, band_set=None, watch=0, auto=len(rows), alerts=len(out['alerts']), stocks=len(rows))
    if isinstance(data.get('src'), dict):
        out['src'] = {k: v for k, v in data['src'].items() if k != 'watch'}
    return out
