"""
계절성 판: 달마다 시장·업종이 어땠는지, 회사 메모의 계절성 가설이 숫자로 맞는지 (순수 함수 — 네트워크·DB 없음). 계획 docs/memo-roadmap.md S1

수익률 정의
  지수 월 수익률   r(m) = 그달 마지막 거래일 종가 ÷ 전달 마지막 거래일 종가 − 1                  (hidx)
  종목 월 수익률   r(i,m) = Π(1 + 일 등락률 chg/100) − 1, 그달 거래일 전부                      (hp.chg = 권리락·분할 반영)
  초과수익        x(i,m) = r(i,m) − r(같은 시장 지수, m)                                        (시장 = 지금 hname.market)
  업종(바구니) 월 초과수익 = 그달 자격 있는 종목 x(i,m) 의 단순 평균 (±EXCESS_CLIP 로 자른 뒤)

표본 처리 (미래 값을 쓰지 않는다)
  - 종목-달 자격: 전달 말 시총 ≥ 문턱 (그달 첫날에 알 수 있는 값). 전달 자료가 없으면(신규상장 달) 뺀다
  - 하루라도 |chg| > CHG_MAX 인 달은 뺀다 (재상장·기준가 재평가·자료 오류)
  - 완결된 달만 통계에 넣는다 (자료 마지막 날이 든 달은 '진행 중'으로 따로 보인다)
  - 업종은 지금 WICS 구성(수급 JSON 의 w) — 지금 상장된 종목만 업종이 있어 생존 편향이 있다. 시장·H2·H3·H4 는 상장폐지 종목도 들어간다

판정 (점수 합산 없음, 가설마다 한 줄)
  효과 e = 가설 방향이 + 가 되게 잡은 값, 적중률 h = 해마다(또는 시즌마다) 가설 방향으로 나온 비율, n = 해(시즌) 수
  맞음  e ≥ 문턱(가설마다 EFF_*) 이고 h ≥ HIT_MIN
  반대  e ≤ −문턱 이고 h ≤ 1 − HIT_MIN
  약함  그 밖 (작거나 해마다 들쭉날쭉)
  표본 부족  n < N_MIN
과거 통계는 참고용이다. 매매 신호가 아니다.
"""

import math
from statistics import median
from typing import Dict, Iterable, List, Optional, Sequence

START_YEAR = 2010
CHG_MAX = 35.0          # 하루 등락률(%) 이보다 크면 그 종목-달은 뺀다
EXCESS_CLIP = 1.0       # 종목 월 수익률·초과수익을 ±100% 로 자른 뒤 평균
MIN_MC = 1000           # 업종 × 달 표: 전달 말 시총(억원)
MIN_MEMBERS = 5         # 업종(바구니)이 그달 통계에 들어가려면 자격 종목 수
H3_MIN_MC = 3000        # H3 대상: 6월 말 시총(억원)
H3_Q = 0.2              # H3 상위·하위 비율
H4_KQ_MIN_MC = 500      # H4 소형 = 코스닥 동일가중 (전달 말 시총 이 이상 — 껍데기 소형주를 뺀다)
H4_TOP = 50             # H4 대형 = 코스피 전달 말 시총 상위 N (동일가중)
IPO_BIG_AMT = 500       # H6 대형 IPO = 공모금액(억원) 이 이상
EFF_MONTH = 0.01        # 월 평균끼리 비교하는 가설(H2·H4): 1%p
EFF_WIN = 0.02          # 몇 달 누적 초과수익(H3·H5): 2%p
EFF_EVT = 0.01          # 실적 발표 D+20 초과수익 중앙값 차(H1): 1%p
EFF_IPO = 0.03          # IPO 상장 60거래일 초과수익 중앙값 차(H6): 3%p
HIT_MIN = 0.6
N_MIN = 5
BIO_SECTORS = ('제약', '생물공학', '생명과학도구및서비스')
BEAT = ('both', 'op', 'sales')      # 실적 발표 덱: 상회 묶음 (동반·영업이익·매출)
AUTUMN = (9, 10, 11)
THEME_MONTHS = (9, 10, 11, 12, 1)   # H4·H5 의 9~1월
EARN_MONTHS = (2, 3, 4, 5, 6, 7)


# ---------- 기본 도구 ----------

def ym_add(ym: str, k: int) -> str:
    y, m = int(ym[:4]), int(ym[5:7]) - 1 + k
    return f'{y + m // 12:04d}-{m % 12 + 1:02d}'


def clip(v: float, lim: float = EXCESS_CLIP) -> float:
    return max(-lim, min(lim, v))


def r4(v):
    return None if v is None else round(v, 4)


def summ(xs: Iterable[Optional[float]]) -> Optional[dict]:
    """{n, med, avg, up(0보다 큰 비율)}"""
    v = [x for x in xs if x is not None]
    if not v:
        return None
    return {'n': len(v), 'med': r4(median(v)), 'avg': r4(sum(v) / len(v)), 'up': r4(sum(1 for x in v if x > 0) / len(v))}


def verdict(e: Optional[float], h: Optional[float], n: int, eff: float, hit_min: float = HIT_MIN, n_min: int = N_MIN) -> str:
    """'맞음' | '약함' | '반대' | '표본 부족' (모듈 설명의 문턱)"""
    if e is None or h is None or n < n_min:
        return '표본 부족'
    if e >= eff and h >= hit_min:
        return '맞음'
    if e <= -eff and h <= 1 - hit_min:
        return '반대'
    return '약함'


def test(label: str, e_vals: Sequence[float], dir_hits: Sequence[bool], eff: float, unit: str) -> dict:
    """가설 한 줄: e = 해마다 값의 중앙값, h = 가설 방향 비율"""
    n = len(e_vals)
    e = median(e_vals) if n else None
    h = sum(dir_hits) / n if n else None
    return {'label': label, 'e': r4(e), 'h': r4(h), 'n': n, 'eff': eff, 'unit': unit, 'v': verdict(e, h, n, eff)}


# ---------- 월 수익률 ----------

def index_months(rows: Iterable[tuple]) -> Dict[str, Dict[str, float]]:
    """[(지수, 날짜, 종가)] (날짜순) → {지수: {YYYY-MM: 월 수익률}} — 첫 달은 전달 종가가 없어 빠진다"""
    last: Dict[str, Dict[str, float]] = {}
    for code, d, close in rows:
        if close:
            last.setdefault(code, {})[d[:7]] = close
    out = {}
    for code, m in last.items():
        yms = sorted(m)
        out[code] = {ym: r4(m[ym] / m[p] - 1) for p, ym in zip(yms, yms[1:]) if ym_add(p, 1) == ym}
    return out


def stock_months(rows: Iterable[tuple], chg_max: float = CHG_MAX) -> Dict[str, Dict[str, tuple]]:
    """[(코드, YYYY-MM, 월말 시총, Σln(1+chg), 거래일 수, 큰 날 수)] → {코드: {YYYY-MM: (월 수익률, 전달 말 시총, 그달 말 시총)}}
    전달 자료가 없는 달(신규상장)과 하루 |chg| > chg_max 인 달은 뺀다"""
    by: Dict[str, Dict[str, tuple]] = {}
    for code, ym, mc, lsum, nd, nbad in rows:
        by.setdefault(code, {})[ym] = (mc, lsum, nbad)
    out = {}
    for code, m in by.items():
        row = {}
        for ym, (mc, lsum, nbad) in m.items():
            prev = m.get(ym_add(ym, -1))
            if prev is None or not prev[0] or nbad:
                continue
            row[ym] = (math.exp(lsum) - 1, prev[0], mc)
        if row:
            out[code] = row
    return out


def excess_panel(sm: Dict[str, Dict[str, tuple]], im: Dict[str, Dict[str, float]], market_of: Dict[str, str],
                 min_mc: float, last_ym: str, first_ym: str = f'{START_YEAR}-01') -> Dict[str, Dict[str, float]]:
    """{YYYY-MM: {코드: 초과수익}} — 전달 말 시총 ≥ min_mc 인 종목만, first_ym~last_ym"""
    out: Dict[str, Dict[str, float]] = {}
    for code, m in sm.items():
        ix = im.get(market_of.get(code))
        if not ix:
            continue
        for ym, (r, pmc, _) in m.items():
            if pmc >= min_mc and first_ym <= ym <= last_ym and ym in ix:
                out.setdefault(ym, {})[code] = clip(r - ix[ym])
    return out


def basket(panel: Dict[str, Dict[str, float]], members: Iterable[str], min_n: int = MIN_MEMBERS) -> Dict[str, tuple]:
    """{YYYY-MM: (바구니 평균 초과수익, 종목 수)} — 자격 종목이 min_n 이상인 달만"""
    mem = set(members)
    out = {}
    for ym, xs in panel.items():
        v = [x for c, x in xs.items() if c in mem]
        if len(v) >= min_n:
            out[ym] = (sum(v) / len(v), len(v))
    return out


# ---------- 1. 시장 달력 ----------

def market_calendar(im: Dict[str, Dict[str, float]], last_full: str, partial: Optional[str], this_year: int,
                    start: int = START_YEAR) -> dict:
    """지수마다 12달 요약(중앙값·평균·오른 해 비율·n·올해 값)과 해 × 달 표"""
    out = {}
    for code, m in im.items():
        months = []
        for mo in range(1, 13):
            xs = [v for ym, v in m.items() if int(ym[:4]) >= start and int(ym[5:]) == mo and ym <= last_full]
            s = summ(xs) or {'n': 0}
            now = m.get(f'{this_year}-{mo:02d}')
            s.update({'m': mo, 'now': now, 'now_part': f'{this_year}-{mo:02d}' == partial})
            months.append(s)
        grid = {}
        for ym, v in m.items():
            if int(ym[:4]) >= start:
                grid.setdefault(ym[:4], [None] * 12)[int(ym[5:]) - 1] = v
        out[code] = {'months': months, 'grid': grid, 'year': {y: r4(math.prod(1 + (x or 0) for x in g) - 1) for y, g in grid.items()}}
    return out


# ---------- 2. 업종 × 달 ----------

def sector_table(panel: Dict[str, Dict[str, float]], sector_of: Dict[str, str], now_count: Dict[str, int],
                 min_n: int = MIN_MEMBERS) -> List[dict]:
    """업종마다 12달 칸: 해마다 그달 업종 평균 초과수익 → 중앙값·적중률(0보다 큰 해 비율)·n(해 수)"""
    members: Dict[str, List[str]] = {}
    for c, w in sector_of.items():
        if w:
            members.setdefault(w, []).append(c)
    rows = []
    for w, cs in members.items():
        if now_count.get(w, 0) < min_n:
            continue
        b = basket(panel, cs, min_n)
        cells = []
        for mo in range(1, 13):
            xs = [v[0] for ym, v in b.items() if int(ym[5:]) == mo]
            s = summ(xs) or {'n': 0}
            s['m'] = mo
            cells.append(s)
        yrs = sorted({ym[:4] for ym in b})
        rows.append({'w': w, 'k': now_count.get(w, 0), 'from': yrs[0] if yrs else None, 'cells': cells})
    rows.sort(key=lambda r: -r['k'])
    return rows


# ---------- 3. 가설 ----------

def h1_earn(events: List[dict]) -> dict:
    """H1 5월(1분기 발표) 실적주는 좋고 8월(2분기 발표)은 나쁘다 — 상회 종목의 반응일 달별 D+5·D+20 초과수익"""
    beat = [e for e in events if e.get('case') in BEAT and e.get('rd')]
    months = []
    for mo in range(1, 13):
        xs = [e for e in beat if int(e['rd'][5:7]) == mo]
        months.append({'m': mo, 'x5': summ(e.get('x5') for e in xs), 'x20': summ(e.get('x20') for e in xs)})
    years = sorted({e['rd'][:4] for e in beat})
    per_year, diffs, hits = [], [], []
    for y in years:
        may = [e['x20'] for e in beat if e['rd'][:7] == f'{y}-05' and e.get('x20') is not None]
        aug = [e['x20'] for e in beat if e['rd'][:7] == f'{y}-08' and e.get('x20') is not None]
        row = {'y': y, 'may': r4(median(may)) if may else None, 'aug': r4(median(aug)) if aug else None, 'nm': len(may), 'na': len(aug)}
        if may and aug:
            row['d'] = r4(row['may'] - row['aug'])
            diffs.append(row['d'])
            hits.append(row['d'] > 0)
        per_year.append(row)
    t = test('5월 상회 종목 D+20 초과수익 중앙값 − 8월 상회 종목', diffs, hits, EFF_EVT, '%p')
    all_may = summ(e.get('x20') for e in beat if int(e['rd'][5:7]) == 5)
    all_aug = summ(e.get('x20') for e in beat if int(e['rd'][5:7]) == 8)
    return {'id': 'H1', 'months': months, 'years': per_year, 'tests': [t], 'may': all_may, 'aug': all_aug,
            'n_ev': len(beat), 'from': min((e['rd'] for e in beat), default=None), 'to': max((e['rd'] for e in beat), default=None)}


def h2_q3(im: Dict[str, Dict[str, float]], last_full: str, start: int = START_YEAR) -> dict:
    """H2 7·8·9월 장이 약하다 — 해마다 (다른 달 평균 − 7~9월 평균)"""
    tests, years = [], {}
    for code in ('KOSPI', 'KOSDAQ'):
        m = im.get(code) or {}
        diffs, hits = [], []
        for y in range(start, int(last_full[:4]) + 1):
            q3 = [m.get(f'{y}-{mo:02d}') for mo in (7, 8, 9)]
            oth = [m.get(f'{y}-{mo:02d}') for mo in range(1, 13) if mo not in (7, 8, 9) and f'{y}-{mo:02d}' <= last_full]
            oth = [v for v in oth if v is not None]
            if None in q3 or f'{y}-09' > last_full or len(oth) < 6:
                continue
            a, b = sum(q3) / 3, sum(oth) / len(oth)
            years.setdefault(str(y), {})[code] = {'q3': r4(a), 'oth': r4(b), 'd': r4(b - a)}
            diffs.append(b - a)
            hits.append(b > a)
        tests.append(test(f'{"코스피" if code == "KOSPI" else "코스닥"}: 다른 달 평균 − 7~9월 평균', diffs, hits, EFF_MONTH, '%p/월'))
    return {'id': 'H2', 'tests': tests, 'years': years}


def _compound(m: Dict[str, tuple], yms: Sequence[str]) -> Optional[float]:
    vs = [m[ym][0] for ym in yms if ym in m]
    return math.prod(1 + v for v in vs) - 1 if vs else None


def h3_rotation(sm: Dict[str, Dict[str, tuple]], im: Dict[str, Dict[str, float]], market_of: Dict[str, str],
                last_full: str, start: int = START_YEAR) -> dict:
    """H3 상반기 주도주는 9~11월에 팔리고, 많이 빠진 주식이 가을에 잘 된다
    해마다: 6월 말 시총 ≥ H3_MIN_MC 인 종목을 1~6월 수익률로 줄 세워 상위·하위 H3_Q → 9~11월 초과수익(같은 시장 지수 대비)의 중앙값
    1~6월 6달이 다 있어야 대상. 9~11월은 상장폐지로 끊겼으면 있는 달까지 (9월 자료는 있어야 한다)"""
    per_year, top_e, top_h, bot_e, bot_h = [], [], [], [], []
    for y in range(start, int(last_full[:4]) + 1):
        h1 = [f'{y}-{mo:02d}' for mo in range(1, 7)]
        fall = [f'{y}-{mo:02d}' for mo in AUTUMN]
        if fall[-1] > last_full:
            continue
        uni = []
        for c, m in sm.items():
            mk = market_of.get(c)
            if mk not in im or not all(ym in m for ym in h1) or (m[h1[-1]][2] or 0) < H3_MIN_MC:
                continue
            if fall[0] not in m or not all(ym in im[mk] for ym in fall):
                continue
            first = _compound(m, h1)
            r = _compound(m, fall)
            b = math.prod(1 + im[mk][ym] for ym in fall) - 1
            uni.append((first, clip(r - b), c))
        if len(uni) < 20:
            continue
        uni.sort(key=lambda t: -t[0])
        k = max(1, int(len(uni) * H3_Q))
        top, bot = uni[:k], uni[-k:]
        tx, bx, ax = median(t[1] for t in top), median(t[1] for t in bot), median(t[1] for t in uni)
        per_year.append({'y': y, 'n': len(uni), 'k': k, 'top_h1': r4(median(t[0] for t in top)), 'bot_h1': r4(median(t[0] for t in bot)),
                         'top': r4(tx), 'bot': r4(bx), 'all': r4(ax)})
        top_e.append(-tx)
        top_h.append(tx < 0)
        bot_e.append(bx)
        bot_h.append(bx > 0)
    tests = [test('상반기 상위 20%의 9~11월 초과수익 (부호 뒤집음: + 면 팔렸다)', top_e, top_h, EFF_WIN, '%p'),
             test('상반기 하위 20%의 9~11월 초과수익', bot_e, bot_h, EFF_WIN, '%p')]
    return {'id': 'H3', 'tests': tests, 'years': per_year}


def h4_size(sm: Dict[str, Dict[str, tuple]], market_of: Dict[str, str], last_full: str, start: int = START_YEAR) -> dict:
    """H4 9~1월은 테마주, 2~7월은 실적주 — 소형(코스닥 동일가중) − 대형(코스피 시총 상위 50 동일가중) 월 스프레드
    시즌 y: A = y년 9월~y+1년 1월 평균, B = y+1년 2~7월 평균 → A − B"""
    kq: Dict[str, List[float]] = {}
    kp: Dict[str, List[tuple]] = {}
    for c, m in sm.items():
        mk = market_of.get(c)
        for ym, (r, pmc, _) in m.items():
            if ym > last_full or int(ym[:4]) < start:
                continue
            if mk == 'KOSDAQ' and pmc >= H4_KQ_MIN_MC:
                kq.setdefault(ym, []).append(clip(r))
            elif mk == 'KOSPI':
                kp.setdefault(ym, []).append((pmc, clip(r)))
    spread = {}
    for ym in sorted(set(kq) & set(kp)):
        big = sorted(kp[ym], key=lambda t: -t[0])[:H4_TOP]
        if len(kq[ym]) < 50 or len(big) < H4_TOP:
            continue
        s, b = sum(kq[ym]) / len(kq[ym]), sum(t[1] for t in big) / len(big)
        spread[ym] = (r4(s), r4(b), r4(s - b))
    by_month = []
    for mo in range(1, 13):
        xs = [v[2] for ym, v in spread.items() if int(ym[5:]) == mo]
        s = summ(xs) or {'n': 0}
        s['m'] = mo
        by_month.append(s)
    seasons, diffs, hits = [], [], []
    for y in range(start, int(last_full[:4]) + 1):
        a = [spread.get(ym_add(f'{y}-09', k)) for k in range(5)]
        b = [spread.get(f'{y + 1}-{mo:02d}') for mo in EARN_MONTHS]
        if None in a or None in b:
            continue
        ma, mb = sum(v[2] for v in a) / 5, sum(v[2] for v in b) / 6
        seasons.append({'y': f'{y}/{str(y + 1)[2:]}', 'a': r4(ma), 'b': r4(mb), 'd': r4(ma - mb)})
        diffs.append(ma - mb)
        hits.append(ma > mb)
    t = test('9~1월 월평균 스프레드 − 2~7월 월평균 스프레드', diffs, hits, EFF_MONTH, '%p/월')
    return {'id': 'H4', 'tests': [t], 'seasons': seasons, 'by_month': by_month, 'n_months': len(spread)}


def h5_bio_robot(panel: Dict[str, Dict[str, float]], baskets: Dict[str, Iterable[str]], last_full: str,
                 start: int = START_YEAR, min_n: int = MIN_MEMBERS) -> dict:
    """H5 가을부터 바이오·로봇 (1월 JP모건 헬스케어·CES 앞) — 바구니 월 초과수익을 9월~다음 해 1월까지 더한 값, 시즌마다"""
    tests, out = [], {}
    for name, members in baskets.items():
        b = basket(panel, members, min_n)
        seasons, vals, hits = [], [], []
        for y in range(start, int(last_full[:4]) + 1):
            win = [b.get(ym_add(f'{y}-09', k)) for k in range(5)]
            if None in win:
                continue
            s = sum(v[0] for v in win)
            seasons.append({'y': f'{y}/{str(y + 1)[2:]}', 'x': r4(s), 'k': min(v[1] for v in win)})
            vals.append(s)
            hits.append(s > 0)
        ins = [v[0] for ym, v in b.items() if int(ym[5:]) in THEME_MONTHS]
        outs = [v[0] for ym, v in b.items() if int(ym[5:]) not in THEME_MONTHS]
        by_month = []
        for mo in range(1, 13):
            s = summ(v[0] for ym, v in b.items() if int(ym[5:]) == mo) or {'n': 0}
            s['m'] = mo
            by_month.append(s)
        tests.append(test(f'{name}: 9~1월 초과수익 합', vals, hits, EFF_WIN, '%p'))
        out[name] = {'seasons': seasons, 'in': summ(ins), 'out': summ(outs), 'by_month': by_month}
    return {'id': 'H5', 'tests': tests, 'baskets': out}


def h6_ipo(ipo: Optional[dict], big_amt: float = IPO_BIG_AMT) -> dict:
    """H6 9~11월에 상장한 대형 IPO — 범스 IPO stats.json 의 상장 건별 초과수익(x: 같은 시장 지수 대비)을 상장 달로 묶는다"""
    if not ipo or not ipo.get('rows'):
        return {'id': 'H6', 'na': '자료 없음', 'tests': [test('9~11월 상장 − 다른 달 상장, 60거래일 초과수익 중앙값', [], [], EFF_IPO, '%p')]}
    rows = [r for r in ipo['rows'] if (r.get('amt') or 0) >= big_amt and r.get('ld')]
    months = []
    for mo in range(1, 13):
        xs = [r for r in rows if int(r['ld'][5:7]) == mo]
        months.append({'m': mo, 'n': len(xs), 'x20': summ((r.get('x') or {}).get('d20') for r in xs),
                       'x60': summ((r.get('x') or {}).get('d60') for r in xs)})
    years, diffs, hits = [], [], []
    for y in sorted({r['ld'][:4] for r in rows}):
        a = [(r.get('x') or {}).get('d60') for r in rows if r['ld'][:4] == y and int(r['ld'][5:7]) in AUTUMN]
        b = [(r.get('x') or {}).get('d60') for r in rows if r['ld'][:4] == y and int(r['ld'][5:7]) not in AUTUMN]
        a, b = [v for v in a if v is not None], [v for v in b if v is not None]
        row = {'y': y, 'na': len(a), 'nb': len(b), 'a': r4(median(a)) if a else None, 'b': r4(median(b)) if b else None}
        if a and b:
            row['d'] = r4(row['a'] - row['b'])
            diffs.append(row['d'])
            hits.append(row['d'] > 0)
        years.append(row)
    t = test('9~11월 상장 − 다른 달 상장, 60거래일 초과수익 중앙값', diffs, hits, EFF_IPO, '%p')
    aut = [r for r in rows if int(r['ld'][5:7]) in AUTUMN]
    return {'id': 'H6', 'tests': [t], 'months': months, 'years': years, 'n': len(rows), 'n_aut': len(aut),
            'aut': summ((r.get('x') or {}).get('d60') for r in aut),
            'oth': summ((r.get('x') or {}).get('d60') for r in rows if int(r['ld'][5:7]) not in AUTUMN),
            'from': ipo.get('from'), 'to': ipo.get('to'), 'asof': ipo.get('asof')}
