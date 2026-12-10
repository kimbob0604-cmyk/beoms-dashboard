"""
정점·빈 수급: 정점 주의 신호(자금 조달·지분 양도 공시, 거래대금 클라이맥스)와 소외주를 가린다 (순수 함수 — 네트워크·DB 없음). 계획 docs/memo-roadmap.md S5

종목 한 건의 입력 = {'d': 날짜들, 'o','h','l','c': 시가·고가·저가·종가(수정 전), 'v': 거래량, 'chg': 등락률 %(권리락 반영), 'tv': 거래대금 억원(없으면 None), 'mc': 시총 억원}
  모두 같은 길이, 날짜 오름차순. 가격은 chg 로 이어 붙인 수정 종가(adjust)로 보고, 윗꼬리만 그날의 고가·종가 원값으로 본다.

1) 정점 주의
  (가) 공시: 유상증자·전환사채(CB)·교환사채(EB)·신주인수권부사채(BW) 결정, 최대주주 변경을 수반하는 주식양수도 계약 →
      주가(종가)가 52주 고점의 -10% 안에 있을 때만 '정점 주의'. 자회사·종속회사·정정·철회 공시는 뺀다.
  (나) 거래대금 클라이맥스: 그 전날까지 60거래일 +50% 넘게 오른 뒤, 거래대금이 직전 20일 평균의 5배 이상이면서
      종가가 그날 고가보다 5% 넘게 아래(윗꼬리)인 날 → '셀온 후보'.
      메모: "거래량이 터지는 이벤트 전에는 셀온이 안 나온다" — 급등 뒤 거래대금이 터지며 윗꼬리가 달린 날을 본다.
2) 소외주(수급이 빈 곳): 시총 1,000억 이상, 52주 고점 대비 -40% 아래, 최근 60거래일 평균 거래대금이 1년 평균의 절반 아래.
   '돌아서는 조짐'(20일 거래대금이 60일 평균의 1.5배 이상 / 내년 영업이익 추정 1개월 +3% 이상 / 60일 신고가)이 있는 종목을 위로.

점수를 합치지 않는다. 규칙은 문장이고, 참고용이며 매도 신호가 아니다.
"""

from typing import Dict, List, Optional

MIN_MCAP = 1000            # 시총 하한(억원) — 정점·소외주 둘 다 보통주 1,000억 이상만
YEAR = 252                 # 52주 = 252거래일
MIN_BARS = 120             # 52주 고점을 믿으려면 이만큼 일봉이 있어야 한다
NEAR_HIGH = 0.10           # 정점 주의: 종가가 52주 고점 -10% 안
DISC_DAYS = 30             # 공시 창: 가장 최근 공시일로부터 달력일
RUN_DAYS = 60              # 클라이맥스: 직전 60거래일 상승률
RUN_MIN = 0.50             # +50% 넘게
TV_BASE = 20               # 클라이맥스: 거래대금 비교 평균 (직전 20거래일)
TV_X = 5.0                 # 5배 이상
TAIL_MIN = 0.05            # 종가가 고가보다 5% 넘게 아래
SCAN_DAYS = 20             # 셀온 후보: 최근 20거래일 안에 난 날만
EMPTY_DD = -0.40           # 소외주: 52주 고점 대비
EMPTY_TV = 0.5             # 소외주: 60일 평균 거래대금 ÷ 1년 평균 < 0.5
TV_SHORT = 60
TURN_X = 1.5               # 조짐: 20일 평균 거래대금 ÷ 60일 평균 ≥ 1.5
TURN_SHORT = 20
REV_MIN = 0.03             # 조짐: 내년 영업이익 추정 1개월 변화 +3% 이상 (공부 리스트와 같은 값)
NEW_HIGH_DAYS = 60         # 조짐: 60일 신고가(종가)

SKIP_TITLE = ('자회사', '종속회사', '정정', '철회')   # 공시 제목에 이 말이 있으면 뺀다 (공부 리스트·이벤트 스터디 기준 + 철회)
DISC_LABEL = {'rights': '유상증자', 'cb': '전환사채', 'eb': '교환사채', 'bw': '신주인수권부사채', 'holder_sale': '최대주주 지분 양도 계약'}
SIGN_LABEL = {'vol': '거래대금 회복', 'rev': '추정 상향', 'high60': '60일 신고가'}
KIND_NAME = dict(DISC_LABEL, sellon='셀온 후보')
# 이미 받는 자료에 없어 화면에 '수집 안 됨'으로 적는 것
UNCOLLECTED = [
    {'k': 'block', 'name': '블록딜(시간외대량매매)', 'why': '시간외대량매매 공시를 받는 곳이 없음'},
    {'k': 'dr', 'name': 'DR(예탁증권) 발행', 'why': '공시 수집 종류에 없음 (제목 검색 결과 0건)'},
    {'k': 'holder_dump', 'name': '최대주주·특수관계인 장내 매도', 'why': '소유주식변동신고서·소유상황보고서는 제목만 있어 사고판 방향을 알 수 없음. 양수도 계약만 잡음'},
]


def adjust(close: List[float], chg: List[Optional[float]]) -> List[float]:
    """종가 + 등락률(%) → 수정 종가. 등락률이 없는 날은 종가 비율로 잇는다 (newhigh.chain 과 같은 방식)."""
    out: List[float] = []
    for i, c in enumerate(close):
        if i == 0:
            out.append(c)
        elif chg[i] is not None:
            out.append(out[-1] * (1 + chg[i] / 100))
        else:
            out.append(out[-1] * c / close[i - 1])
    return out


def turnover(tv: List[Optional[float]], close: List[float], vol: List[Optional[float]]) -> List[float]:
    """거래대금(억원). 열이 없는 날은 종가 × 거래량 ÷ 1억으로 계산한다."""
    out = []
    for t, c, v in zip(tv, close, vol):
        out.append(t if t is not None else (c * (v or 0) / 1e8))
    return out


def mean(xs: List[float]) -> Optional[float]:
    return sum(xs) / len(xs) if xs else None


def high52(adj: List[float]) -> float:
    return max(adj[-YEAR:])


def drawdown(adj: List[float]) -> float:
    """오늘 종가가 52주(252거래일) 고점(종가 기준)에서 얼마나 아래인가 (0 이하 소수)"""
    return adj[-1] / high52(adj) - 1


def classify(kind: str, title: str) -> Optional[str]:
    """공시 한 건 → 정점 주의 종류. 해당 없으면 None"""
    if any(w in title for w in SKIP_TITLE):
        return None
    if kind == 'rights':
        return 'rights' if '유상증자' in title else None
    if kind == 'cb':
        return 'cb' if '전환사채' in title else None
    if kind == 'eb':
        return 'eb' if '교환사채' in title else None
    if kind == 'bw':
        return 'bw' if '신주인수권부사채' in title else None
    if kind == 'holder':
        return 'holder_sale' if '주식양수도' in title and '해제' not in title else None
    return None


def climax_days(s: dict, adj: List[float], tv: List[float], scan: int = SCAN_DAYS) -> List[dict]:
    """최근 scan 거래일 중 클라이맥스인 날 (오래된 순)"""
    n = len(adj)
    out = []
    for i in range(max(n - scan, RUN_DAYS + 1, TV_BASE), n):
        run = adj[i - 1] / adj[i - 1 - RUN_DAYS] - 1
        if run <= RUN_MIN:
            continue
        base = mean(tv[i - TV_BASE:i])
        if not base or tv[i] < TV_X * base:
            continue
        hi, cl = s['h'][i], s['c'][i]
        if not hi or cl / hi - 1 >= -TAIL_MIN:
            continue
        out.append({'i': i, 'd': s['d'][i], 'run': run, 'x': tv[i] / base, 'tail': cl / hi - 1})
    return out


def empty_stat(adj: List[float], tv: List[float]) -> Optional[dict]:
    """소외주 조건을 보는 숫자. 일봉이 1년치 안 되면 None"""
    if len(adj) < YEAR:
        return None
    t60, t20, t1y = mean(tv[-TV_SHORT:]), mean(tv[-TURN_SHORT:]), mean(tv[-YEAR:])
    if not t1y or t60 is None:
        return None
    return {'dd': drawdown(adj), 't60': t60, 't20': t20, 't1y': t1y, 'r60': t60 / t1y, 'r20': (t20 / t60) if t60 else None,
            'new60': adj[-1] >= max(adj[-NEW_HIGH_DAYS:])}


def analyze(stocks: Dict[str, dict], discs: List[dict], meta: Optional[Dict[str, dict]] = None,
            rev: Optional[Dict[str, dict]] = None) -> dict:
    """
    stocks {코드: 입력}, discs [{'c','d','k','t'}] (이미 받은 공시 종류·제목), meta {코드: {'n','mk','w'}},
    rev {코드: {'m1': 내년 영업이익 추정 1개월 변화, 'op': 내년 영업이익 추정(억원)}}
    → {'asof', 'n', 'watch', 'sellon', 'empty_rows'(화면용 자세한 줄), 'peak'·'empty'(공부 리스트가 읽는 {c,d,k,t}·{c,d,t}), 'counts'}
    """
    meta, rev = meta or {}, rev or {}
    asof = max(s['d'][-1] for s in stocks.values()) if stocks else None
    uni = {}
    for c, s in stocks.items():
        if len(c) != 6 or c[5] != '0' or s['d'][-1] != asof or (s['mc'][-1] or 0) < MIN_MCAP:
            continue                                          # 보통주·마지막 날에 거래·시총 1,000억 이상
        adj = adjust(s['c'], s['chg'])
        uni[c] = (s, adj, turnover(s['tv'], s['c'], s['v']))

    def base(c, s, adj):
        m, r = meta.get(c, {}), rev.get(c, {})
        op = r.get('op')
        return {'c': c, 'n': m.get('n') or c, 'mk': m.get('mk'), 'w': m.get('w'), 'mc': round(s['mc'][-1]),
                'dd': round(drawdown(adj), 4), 'por': round(s['mc'][-1] / op, 1) if op and op > 0 else None,
                'op': op, 'loss': bool(op is not None and op <= 0)}

    # (가) 공시 × 52주 고점 -10% 안
    last_disc = max((x['d'] for x in discs), default=None)
    watch: Dict[str, dict] = {}
    seen: Dict[str, float] = {}                               # 공시가 있었던 종목 → 52주 고점 대비 (0건일 때 얼마나 먼지 보이려고)
    if last_disc:
        from datetime import date, timedelta
        y, m, d = map(int, last_disc.split('-'))
        cut = (date(y, m, d) - timedelta(days=DISC_DAYS)).isoformat()
        for x in sorted(discs, key=lambda z: z['d'], reverse=True):
            k = classify(x['k'], x['t'])
            if not k or x['d'] < cut or x['c'] not in uni:
                continue
            s, adj, _ = uni[x['c']]
            if len(adj) < MIN_BARS:
                continue
            seen[x['c']] = drawdown(adj)
            if drawdown(adj) < -NEAR_HIGH:
                continue
            w = watch.setdefault(x['c'], dict(base(x['c'], s, adj), disc=[]))
            if not any(z['k'] == k for z in w['disc']):        # 같은 종류는 가장 최근 한 건
                w['disc'].append({'k': k, 'd': x['d'], 't': x['t']})
    # (나) 셀온 후보
    sellon = []
    for c, (s, adj, tv) in uni.items():
        if len(adj) < RUN_DAYS + TV_BASE + 1:
            continue
        ev = climax_days(s, adj, tv)
        if ev:
            last = ev[-1]
            sellon.append(dict(base(c, s, adj), d=last['d'], run=round(last['run'], 4), x=round(last['x'], 1),
                               tail=round(last['tail'], 4), tv=round(tv[last['i']]), times=len(ev)))
    # 소외주
    empty, halted = [], []
    for c, (s, adj, tv) in uni.items():
        e = empty_stat(adj, tv)
        if not e or e['dd'] >= EMPTY_DD or e['r60'] >= EMPTY_TV:
            continue
        if not e['t20']:            # 최근 20거래일 거래대금 0 = 거래정지. 소외가 아니라 못 사고파는 종목이라 뺀다 (2026-12-10)
            halted.append({'c': c, 'n': (meta.get(c) or {}).get('n', c)})
            continue
        m1 = (rev.get(c) or {}).get('m1')
        signs = []
        if e['r20'] is not None and e['r20'] >= TURN_X:
            signs.append('vol')
        if m1 is not None and m1 >= REV_MIN:
            signs.append('rev')
        if e['new60']:
            signs.append('high60')
        empty.append(dict(base(c, s, adj), r60=round(e['r60'], 3), r20=round(e['r20'], 2) if e['r20'] is not None else None,
                          t60=round(e['t60'], 1), t1y=round(e['t1y'], 1), m1=m1, signs=signs))
    empty.sort(key=lambda r: (0 if r['signs'] else 1, -r['mc']))      # 조짐 있는 종목 위로, 안에서는 시총 순 (점수·합산 순위 없음)
    watch_list = sorted(watch.values(), key=lambda r: -r['mc'])
    sellon.sort(key=lambda r: (r['d'], r['mc']), reverse=True)

    peak = [{'c': w['c'], 'd': z['d'], 'k': z['k'], 't': f"{DISC_LABEL[z['k']]} · 52주 고점 {w['dd'] * 100:.0f}%"}
            for w in watch_list for z in w['disc']]
    peak += [{'c': r['c'], 'd': r['d'], 'k': 'sellon', 't': f"셀온 후보 · 거래대금 {r['x']:.0f}배 · 윗꼬리 {r['tail'] * 100:.0f}%"} for r in sellon]
    empty_list = [{'c': r['c'], 'd': asof, 't': '소외주 · ' + ('조짐 ' + ' '.join(SIGN_LABEL[k] for k in r['signs']) if r['signs']
                                                          else f"1년 대비 거래대금 {r['r60'] * 100:.0f}%")} for r in empty]
    return {'asof': asof, 'n': len(uni), 'halted': halted, 'watch': watch_list, 'sellon': sellon, 'empty_rows': empty, 'peak': peak, 'empty': empty_list,
            'disc_stat': {'stocks': len(seen), 'closest': round(max(seen.values()), 4) if seen else None,
                          'near': sum(1 for v in seen.values() if v >= -NEAR_HIGH)},
            'counts': {'watch': len(watch_list), 'sellon': len(sellon), 'empty': len(empty),
                       'empty_turn': sum(1 for r in empty if r['signs']), 'halted': len(halted)}}

