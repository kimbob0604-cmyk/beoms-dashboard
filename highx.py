"""
신고가 보강 (순수 계산, tests/test_highx.py) — 섹터 동반·업종 상대강도·하락일 버팀. 계획 docs/memo-roadmap.md S2

메모 원칙: 신고가는 '흐름 + 종목 찾기'다. 같은 업종이 같이 오르는지, 어느 업종이 시장보다 강한지,
시장이 빠지는 날 버티며 오르는 종목인지를 본다. 점수를 합쳐 순위를 매기지 않고 규칙마다 따로 보인다.

1. 섹터 동반   그날 52주 이상(역사적·52주) 신고가 종목을 업종별로 묶는다.
               '섹터 아웃퍼폼' = 업종 신고가 종목이 SECTOR_MIN_N 개 이상, 또는 업종 종목의 SECTOR_MIN_SHARE 이상(단, 최소 SECTOR_MIN_PAIR 개).
               그 밖은 '단일 종목'. 직전 FIRST_LOOKBACK 거래일에는 섹터 아웃퍼폼이 아니다가 오늘 처음이면 '첫날'.
               업종 등락률 = 업종 소속 종목의 시총 가중 등락률(대상 종목 전체).
2. 상대강도    업종 시총 가중 지수 ÷ 코스피 비율선의 RS_WINDOWS(20·60) 거래일 수익률. ETF 일봉이 DB 에 없어 업종 지수로 대신한다.
               지수는 업종 소속 종목의 일간 수익률을 기준일 시총으로 가중해 이은 값(기준일 시총을 과거에도 쓴다).
3. 하락일 버팀 신고가 종목마다 최근 HOLD_DAYS 거래일 중 같은 시장 지수가 DOWN_DAY 이하인 날(하락일)·UP_DAY 이상인 날(상승일)의
               평균 초과수익(종목 − 지수 일간 등락률), 지수와의 일간 상관, 따라간 정도(종목 평균 등락률 ÷ 지수 평균 등락률).
               '버티며 오름' = 하락일에는 지수의 DOWN_CAP 이하로만 빠지고(오르면 음수), 상승일에는 지수의 UP_CAP 이상 따라 오르고, 상관 > CORR_MIN.
               '시장과 반대로 오름' = 상관 < 0. 하락일·상승일이 MIN_DOWN_DAYS 일 미만이면 판정하지 않는다.
               (2026-12-08: 처음 규칙 '하락일 초과수익 > 0' 은 시장이 크게 빠진 구간에서 신고가 종목의 81%에 붙어 변별이 안 됐다 —
                초과수익은 베타가 낮기만 해도 양수다. 상승일에도 따라 오르는지를 같이 본다.)

행렬: C[종목, 날짜] = 수정 종가(newhigh 와 같은 행렬). 지수 close 는 같은 날짜 축에 맞춘 1차원 배열(없는 날 nan).
"""

from typing import Dict, List, Optional, Sequence

import numpy as np

# 문턱값 — 화면 설명에도 같은 숫자를 적는다
SECTOR_MIN_N = 3          # 업종 신고가 종목 수
SECTOR_MIN_SHARE = 0.15   # 업종 종목 중 신고가 비율
SECTOR_MIN_PAIR = 2       # 비율 조건으로 동반을 인정할 최소 종목 수(1종목이 비율만으로 동반이 되지 않게)
FIRST_LOOKBACK = 5        # '첫날' 을 가리는 직전 거래일 수
HISTORY_DAYS = 20         # 섹터 동반 이력 거래일 수
HOLD_DAYS = 120           # 하락일 버팀을 보는 거래일 수
DOWN_DAY = -0.01          # 시장 하락일 (지수 일간 등락률 이하)
UP_DAY = 0.01             # 시장 상승일
CORR_MIN = 0.2            # '버티며 오름' 의 상관 하한
DOWN_CAP = 0.5            # 하락일에 지수 하락폭의 이 비율 이하로만 빠진다
UP_CAP = 0.5              # 상승일에 지수 상승폭의 이 비율 이상 따라 오른다
MIN_DOWN_DAYS = 3         # 하락일이 이보다 적으면 판정하지 않는다
MIN_OBS = 60              # 지수와 같이 값이 있는 날이 이보다 적으면 판정하지 않는다
RS_WINDOWS = (20, 60)     # 상대수익률 거래일
MIN_RS_N = 5              # 업종 지수를 만들 최소 종목 수
SPARK_DAYS = 60           # 작은 선 그래프 거래일 수

TAG_HOLD, TAG_COUNTER = 'hold', 'counter'
TAG_LABEL = {TAG_HOLD: '버티며 오름', TAG_COUNTER: '시장과 반대로 오름'}


def returns(C: np.ndarray) -> np.ndarray:
    """수정 종가 [종목, 날짜] → 일간 수익률 [종목, 날짜-1] (앞날이 없으면 nan). R[:, j] = t=j+1 날의 수익률"""
    with np.errstate(divide='ignore', invalid='ignore'):
        return C[:, 1:] / C[:, :-1] - 1


def sector_kind(n: int, total: int) -> str:
    """업종 신고가 n 종목 / 업종 종목 total → 'sector'(섹터 아웃퍼폼) · 'single'(단일 종목)"""
    if n >= SECTOR_MIN_N:
        return 'sector'
    if total > 0 and n >= SECTOR_MIN_PAIR and n / total >= SECTOR_MIN_SHARE:
        return 'sector'
    return 'single'


def sector_day(hit: np.ndarray, sec: Sequence[Optional[str]], w: np.ndarray, r: np.ndarray) -> Dict[str, dict]:
    """
    하루의 업종별 집계. hit[종목] = 52주 이상 신고가, sec[종목] = 업종 이름(없으면 None),
    w[종목] = 시총 가중치, r[종목] = 그날 일간 수익률(소수, 없으면 nan).
    {업종: {n 신고가 수, tot 업종 종목 수, share, chg 시총 가중 등락률(%), kind}} — 신고가 종목이 있는 업종만.
    """
    out = {}
    secs = np.array([s if s else '' for s in sec])
    for name in sorted({s for s, h in zip(secs, hit) if h and s}):
        m = secs == name
        ok = m & ~np.isnan(r) & (w > 0)
        n, tot = int((m & hit).sum()), int(m.sum())
        chg = float((r[ok] * w[ok]).sum() / w[ok].sum() * 100) if ok.any() else None
        out[name] = {'n': n, 'tot': tot, 'share': round(n / tot, 4) if tot else 0.0,
                     'chg': None if chg is None else round(chg, 2), 'kind': sector_kind(n, tot)}
    return out


def mark_first(days_sectors: List[Dict[str, dict]], t: int) -> List[str]:
    """days_sectors[t] 에서 섹터 아웃퍼폼이면서 직전 FIRST_LOOKBACK 일에는 아니었던 업종 이름들"""
    prev = set()
    for q in days_sectors[max(0, t - FIRST_LOOKBACK):t]:
        prev |= {k for k, v in q.items() if v['kind'] == 'sector'}
    return sorted(k for k, v in days_sectors[t].items() if v['kind'] == 'sector' and k not in prev)


def sector_index(R: np.ndarray, sec: Sequence[Optional[str]], w: np.ndarray, span: int) -> Dict[str, np.ndarray]:
    """
    업종 시총 가중 지수 {업종: 길이 span+1 배열(첫 값 1.0)} — 마지막 span 일의 일간 수익률 R[:, -span:] 을 가중 평균해 이은 값.
    소속 종목이 MIN_RS_N 개 미만인 업종은 만들지 않는다. 그날 수익률이 없는 종목은 그날 가중에서 뺀다.
    """
    secs = np.array([s if s else '' for s in sec])
    Rw = R[:, -span:]
    out = {}
    for name in sorted(set(secs) - {''}):
        m = secs == name
        if m.sum() < MIN_RS_N:
            continue
        x, ww = Rw[m], w[m][:, None] * ~np.isnan(Rw[m])
        den = ww.sum(axis=0)
        with np.errstate(divide='ignore', invalid='ignore'):
            d = np.where(den > 0, (np.nan_to_num(x) * ww).sum(axis=0) / den, 0.0)
        out[name] = np.concatenate([[1.0], np.cumprod(1 + d)])
    return out


def relative_strength(idx: Dict[str, np.ndarray], bench: np.ndarray) -> List[dict]:
    """
    업종 지수 ÷ 벤치마크(코스피) 비율선의 RS_WINDOWS 거래일 상대수익률(%).
    idx[업종] 와 bench 는 같은 길이(span+1)의 지수 수준. 상대수익률 = (비율선[-1] / 비율선[-1-k] − 1).
    반환: [{w, r20, r60, rk20, rk60, spark}] r20 내림차순. spark = 마지막 SPARK_DAYS 일 비율선(시작=100).
    """
    rows = []
    for name, v in idx.items():
        ratio = v / bench
        row = {'w': name}
        for k in RS_WINDOWS:
            row[f'r{k}'] = round(float(ratio[-1] / ratio[-1 - k] - 1) * 100, 2) if len(ratio) > k else None
        s = ratio[-(SPARK_DAYS + 1):]
        row['spark'] = [round(float(x / s[0] * 100), 2) for x in s]
        rows.append(row)
    for k in RS_WINDOWS:
        key = f'r{k}'
        order = sorted((r for r in rows if r[key] is not None), key=lambda r: -r[key])
        for i, r in enumerate(order):
            r[f'rk{k}'] = i + 1
    return sorted(rows, key=lambda r: -(r['r20'] if r['r20'] is not None else -1e9))


def hold_stats(r: np.ndarray, m: np.ndarray) -> dict:
    """
    종목 일간 수익률 r 과 같은 시장 지수 수익률 m (같은 길이, 최근 HOLD_DAYS 일, 소수) → 하락일 버팀 지표.
    {nd 하락일 수, nu 상승일 수, dn 하락일 평균 초과수익(%p), up 상승일 평균 초과수익(%p),
     dc 하락일에 따라간 정도(종목 평균 ÷ 지수 평균, 0.3 = 지수의 30%만 빠짐·음수 = 올랐음), uc 상승일에 따라간 정도, cor 상관, n 비교한 날, tag}
    값이 모자라면 해당 칸은 None, tag 도 None.
    """
    ok = ~np.isnan(r) & ~np.isnan(m)
    out = {'n': int(ok.sum()), 'nd': 0, 'nu': 0, 'dn': None, 'up': None, 'dc': None, 'uc': None, 'cor': None, 'tag': None}
    if ok.sum() < MIN_OBS:
        return out
    rr, mm = r[ok], m[ok]
    ex = rr - mm
    dn, up = mm <= DOWN_DAY, mm >= UP_DAY
    out['nd'], out['nu'] = int(dn.sum()), int(up.sum())
    if dn.any():
        out['dn'] = round(float(ex[dn].mean()) * 100, 2)
        out['dc'] = round(float(rr[dn].mean() / mm[dn].mean()), 3)
    if up.any():
        out['up'] = round(float(ex[up].mean()) * 100, 2)
        out['uc'] = round(float(rr[up].mean() / mm[up].mean()), 3)
    if rr.std() > 0 and mm.std() > 0:
        out['cor'] = round(float(np.corrcoef(rr, mm)[0, 1]), 3)
    out['tag'] = tag(out)
    return out


def tag(st: dict) -> Optional[str]:
    """hold_stats 결과 → 'hold'(버티며 오름) · 'counter'(시장과 반대로 오름) · None"""
    if st.get('cor') is None or st['nd'] < MIN_DOWN_DAYS:
        return None
    if st['cor'] < 0:
        return TAG_COUNTER
    if st['nu'] < MIN_DOWN_DAYS or st.get('dc') is None or st.get('uc') is None:
        return None
    if st['dc'] <= DOWN_CAP and st['uc'] >= UP_CAP and st['cor'] > CORR_MIN:
        return TAG_HOLD
    return None
