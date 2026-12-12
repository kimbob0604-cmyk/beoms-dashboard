"""
재무비율 정규화 레이어 (순수 계산 — 네트워크·DB 없음). docs/ratios-plan.md
Beom's Consumer 의 ratios.py (r1-2026-12-12) 를 가져와 EPS 와 금융업 처리를 더했다. 산식·배지 기준은 같게 두고, 고치면 두 곳을 같이 본다.

입력: DART 전체 재무제표(fnlttSinglAcntAll) 줄. 출력: 종목별 최근 분기의 지표·1년 전 값·배지.

정의 (바꾸면 FORMULA_VERSION 을 올린다)
- 계정은 account_id 로 잡고, 표준코드를 안 쓰는 회사만 계정 이름으로 보충한다.
  '기타 포함' 코드를 썼어도 이름이 '매출채권'·'매입채무'뿐이면 순수 계정으로 본다.
  표준코드 없는 지배주주 순이익은 '지배분 + 비지배분 = 당기순이익'이 맞는 줄만 쓴다(총포괄이익의 지배분과 이름이 같아서).
- 연결(CFS)이 기본. 가장 최근 분기에 연결이 없거나 연결 이력이 4개 분기에 못 미치면 별도(OFS)로 전 기간을 바꾸고 라벨을 붙인다(섞지 않는다).
- 손익은 분기 단독값: 누적을 빼서 만든다. 4분기 = 연간 − 3분기 누적. TTM = 최근 4개 분기 단독값의 합(하나라도 없으면 없음).
- 평균잔액 = (4분기 전 기말 + 현재 기말) / 2. 일수 = 365.
- ROE 는 지배주주 순이익 ÷ 평균 지배주주지분. ROA·순이익률은 총 당기순이익.
- 부채비율 = 부채총계 ÷ 자본총계. 당좌비율 = (유동자산 − 재고) ÷ 유동부채.
- 분모가 0 이하이거나 자본이 0 이하이면 값 없음(N/M). 값이 없는 이유는 nm 에 적는다.
- 회계등식(자산 = 부채 + 자본)은 지표가 아니라 자료 오류 검사.
- EPS = 손익계산서의 기본주당이익(지배주주 순이익 ÷ 가중평균 유통주식 수, 회사가 계산해 낸 값)의 최근 4개 분기 합.
  발행주식 수를 따로 곱하거나 나누지 않는다. 분기마다 '지배순이익 ÷ EPS' 로 되짚은 주식 수가 20% 넘게 다르면(분할·증자) 값 없음.
- 금융업(은행·증권·보험·카드)은 유동·부채·회전 지표가 업종 구조상 뜻이 달라 값 없음으로 두고, ROE·EPS·영업이익률만 본다.
"""
from __future__ import annotations

import re
from statistics import median

FORMULA_VERSION = 'd1-2026-12-12'
DAYS = 365
FINANCIAL = ('은행', '증권', '손해보험', '생명보험', '카드', '기타금융', '창업투자')      # growth.json 의 업종 이름
NOT_FOR_FINANCIAL = ('gross_margin', 'debt_ratio', 'current_ratio', 'quick_ratio', 'dso', 'dio', 'dpo', 'ccc')
EPS_MIN = 50            # 주식 수를 되짚을 때 쓰는 EPS 의 최소 크기(원) — 이보다 작으면 반올림 오차가 커서 검사에서 뺀다
EPS_SHARE_TOL = 1.20    # 되짚은 주식 수의 최대 ÷ 최소

# 배지 기준 — 전부 조정 가능 (계획안 2026-12-12)
THRESHOLDS = {
    'current_ratio_min': 1.00,      # 유동비율이 이보다 낮으면 '유동성 주의'
    'debt_ratio_max': 2.00,         # 부채비율이 이 이상이면 '레버리지 주의'
    'dso_up_days': 10,              # DSO 가 1년 전보다 이 일수 이상 늘면 '채권 악화'
    'inv_over_rev_pp': 0.10,        # 재고 증가율 − 매출 증가율(TTM) 이 이 이상이면 '재고 쌓임'
    'gm_down_pp': 0.03,             # 매출총이익률이 1년 전보다 이 이상 떨어지면 '마진 압박'
    'sga_gm_band_pp': 0.01,         # '판관비 확대': 매출총이익률 변화가 ±이 안인데
    'sga_opm_down_pp': 0.03,        #   영업이익률이 1년 전보다 이 이상 떨어지면
    'sga_stages': ('브랜드',),       #   (이 노드에만)
    'equation_tol': 0.001,          # |자산 − 부채 − 자본| ÷ 자산 이 이를 넘으면 '자료 오류' (단, 2 억원 미만 차이는 봐줌)
    'equation_floor': 2e8,
}

# key: (재무제표, account_id 후보, 계정 이름 후보 — 공백·괄호 뺀 값)
ACCOUNTS = {
    'assets':        ('BS', ('ifrs-full_Assets',), ('자산총계',)),
    'liabilities':   ('BS', ('ifrs-full_Liabilities',), ('부채총계',)),
    'equity':        ('BS', ('ifrs-full_Equity',), ('자본총계',)),
    'equity_parent': ('BS', ('ifrs-full_EquityAttributableToOwnersOfParent',), ()),
    'nci':           ('BS', ('ifrs-full_NoncontrollingInterests',), ()),
    'cur_assets':    ('BS', ('ifrs-full_CurrentAssets',), ('유동자산',)),
    'cur_liab':      ('BS', ('ifrs-full_CurrentLiabilities',), ('유동부채',)),
    'inventory':     ('BS', ('ifrs-full_Inventories', 'ifrs-full_InventoriesTotal'), ('재고자산', '유동재고자산')),
    'ar':            ('BS', ('ifrs-full_CurrentTradeReceivables', 'dart_ShortTermTradeReceivable'), ('매출채권', '유동매출채권')),
    'ar_wide':       ('BS', ('ifrs-full_TradeAndOtherCurrentReceivables',), ('매출채권및기타채권', '매출채권및기타유동채권', '매출채권및기타수취채권')),
    'ap':            ('BS', ('ifrs-full_TradeAndOtherCurrentPayablesToTradeSuppliers', 'dart_ShortTermTradePayables'), ('매입채무', '유동매입채무', '단기매입채무')),
    'ap_wide':       ('BS', ('ifrs-full_TradeAndOtherCurrentPayables',), ('매입채무및기타채무', '매입채무및기타유동채무', '매입채무및기타지급채무')),
    'revenue':       ('IS', ('ifrs-full_Revenue', 'ifrs-full_RevenueFromContractsWithCustomers'), ('매출액', '수익매출액', '영업수익')),
    'cogs':          ('IS', ('ifrs-full_CostOfSales',), ('매출원가',)),
    'gross':         ('IS', ('ifrs-full_GrossProfit',), ('매출총이익',)),
    'sga':           ('IS', ('dart_TotalSellingGeneralAdministrativeExpenses', 'ifrs-full_SellingGeneralAndAdministrativeExpense'), ('판매비와관리비',)),
    'op':            ('IS', ('dart_OperatingIncomeLoss', 'ifrs-full_ProfitLossFromOperatingActivities'), ('영업이익', '영업이익손실')),
    'ni':            ('IS', ('ifrs-full_ProfitLoss',), ('당기순이익', '당기순이익손실', '분기순이익', '분기순이익손실', '반기순이익', '반기순이익손실')),
    'ni_parent':     ('IS', ('ifrs-full_ProfitLossAttributableToOwnersOfParent',), ()),
    'ni_nci':        ('IS', ('ifrs-full_ProfitLossAttributableToNoncontrollingInterests',), ()),
    'eps':           ('IS', ('ifrs-full_BasicEarningsLossPerShare',),
                      ('기본주당이익', '기본주당순이익', '기본주당이익손실', '기본주당순이익손실', '기본주당손익', '기본주당순손익')),
}
FLOWS = tuple(k for k, v in ACCOUNTS.items() if v[0] == 'IS')
STOCKS = tuple(k for k, v in ACCOUNTS.items() if v[0] == 'BS')
QUARTER = {'11013': 1, '11012': 2, '11014': 3, '11011': 4}


def norm_name(s: str) -> str:
    return re.sub(r'[\s()（）\[\]·,.]', '', s or '')


def extract(lines: list) -> dict:
    """한 보고서(한 재무제표 종류)의 줄 → {key: (thstrm, thstrm_add)}.
    lines: [{'sj', 'account_id', 'account_nm', 'cur', 'cur_add'}]. 손익은 IS 를 먼저, 없으면 CIS(포괄손익계산서)"""
    out = {}
    for key, (stmt, ids, names) in ACCOUNTS.items():
        pool = [x for x in lines if x['sj'] in (('BS',) if stmt == 'BS' else ('IS', 'CIS'))]
        pool.sort(key=lambda x: x['sj'] != 'IS')          # IS 먼저 (안정 정렬 — 원래 순서 유지)
        if key in ('assets', 'liabilities'):              # 총계 0 은 원자료 오류(외국 기업 XBRL) — 0 으로 계산하지 않는다
            pool = [x for x in pool if x['cur'] != 0]
        hit = None
        for i in ids:                                      # 계정 코드 우선순위대로
            hit = next((x for x in pool if x['account_id'] == i and (x['cur'] is not None or x['cur_add'] is not None)), None)
            if hit:
                break
        if not hit and names:                              # 표준코드가 없는 줄만 이름으로
            hit = next((x for x in pool if not x['account_id'].startswith(('ifrs', 'dart_'))
                        and norm_name(x['account_nm']) in names and (x['cur'] is not None or x['cur_add'] is not None)), None)
        if hit:
            out[key] = (hit['cur'], hit['cur_add'])
    for pure, wide in (('ar', 'ar_wide'), ('ap', 'ap_wide')):
        if pure not in out and wide in out:                # 코드는 '기타 포함'인데 이름은 매출채권·매입채무뿐
            line = next((x for x in lines if x['sj'] == 'BS' and x['account_id'] in ACCOUNTS[wide][1] and (x['cur'], x['cur_add']) == out[wide]), None)
            if line and norm_name(line['account_nm']) in ACCOUNTS[pure][2]:
                out[pure] = out.pop(wide)
    _profit_split(lines, out)
    return out


def _profit_split(lines: list, out: dict) -> None:
    """당기순이익·지배분 중 빠진 것을 채운다. 비지배지분이 없는 회사는 둘이 같다"""
    no_nci = not (out.get('nci') or (0,))[0]
    if 'ni_parent' not in out and 'ni' in out:
        free = [x for x in lines if x['sj'] in ('IS', 'CIS') and not x['account_id'].startswith(('ifrs', 'dart_')) and x['cur'] is not None]
        parents = [x for x in free if '지배' in x['account_nm'] and '비지배' not in x['account_nm']]
        others = [x['cur'] for x in free if '비지배' in x['account_nm']]
        total = out['ni'][0]
        if total is not None:
            tol = max(1.0, abs(total) * 1e-6)
            hit = next((p for p in parents if any(abs(p['cur'] + o - total) <= tol for o in others)), None)
            if hit:
                out['ni_parent'] = (hit['cur'], hit['cur_add'])
        if 'ni_parent' not in out and no_nci:
            out['ni_parent'] = out['ni']
    if 'ni' not in out and 'ni_parent' in out:
        a, b = out['ni_parent'], out.get('ni_nci')
        if b:
            out['ni'] = tuple(None if x is None or y is None else x + y for x, y in zip(a, b))
        elif no_nci:
            out['ni'] = a


def quarterize(reports: dict) -> dict:
    """reports = {(year, reprt): extract() 결과} → {'2026Q3': {손익 = 그 분기 석 달 값, 재무상태 = 그 분기 말 잔액}}"""
    out = {}
    for year in sorted({y for y, _ in reports}):
        cum = {}                                           # key → {분기: 그해 누적}
        for reprt in ('11013', '11012', '11014', '11011'):
            r = reports.get((year, reprt))
            if r is None:
                continue
            n = QUARTER[reprt]
            row = out.setdefault(f'{year}Q{n}', {})
            for k in STOCKS:
                if k in r and r[k][0] is not None:
                    row[k] = r[k][0]
            for k in FLOWS:
                if k not in r:
                    continue
                cur, add = r[k]
                c = cum.setdefault(k, {})
                if n == 1:
                    total = add if add is not None else cur
                    single = total
                elif n == 4:                               # 연간 − 3분기 누적
                    total = cur
                    single = None if total is None or 3 not in c else total - c[3]
                else:
                    total = add if add is not None else (None if cur is None or n - 1 not in c else c[n - 1] + cur)
                    if total is not None and n - 1 in c:
                        single = total - c[n - 1]
                    else:
                        single = cur                       # 앞 누적이 없으면 보고서의 석 달 값
                if total is not None:
                    c[n] = total
                if single is not None:
                    row[k] = single
    return out


def shift(q: str, n: int) -> str:
    i = int(q[:4]) * 4 + int(q[5]) - 1 + n
    return f'{i // 4}Q{i % 4 + 1}'


def ttm(quarters: dict, q: str, key: str):
    v = [quarters.get(shift(q, -i), {}).get(key) for i in range(4)]
    return None if any(x is None for x in v) else sum(v)


def average(quarters: dict, q: str, key: str):
    a, b = quarters.get(shift(q, -4), {}).get(key), quarters.get(q, {}).get(key)
    return None if a is None or b is None else (a + b) / 2


def _div(num, den, nm: dict, name: str, why: str = '분모가 0 이하'):
    if num is None or den is None:
        nm[name] = '자료 없음'
        return None
    if den <= 0:
        nm[name] = why
        return None
    return num / den


def eps_ttm(quarters: dict, q: str, nm: dict):
    """최근 4개 분기 기본주당이익의 합. 주식 수가 크게 바뀐 해(분할·증자)는 단순 합이 틀려 값 없음"""
    v = ttm(quarters, q, 'eps')
    if v is None:
        nm['eps'] = '자료 없음'
        return None
    shares = []
    for i in range(4):
        r = quarters[shift(q, -i)]
        e, p = r['eps'], r.get('ni_parent')
        if p is not None and abs(e) >= EPS_MIN:
            shares.append(p / e)
    if shares and (min(shares) <= 0 or max(shares) / min(shares) > EPS_SHARE_TOL):
        nm['eps'] = '분기 사이 주식 수가 크게 달라 합산 불가'
        return None
    if shares:                                      # 작은 EPS 는 위 검사에서 빠지므로, 순이익에 견줘 터무니없는 분기를 따로 거른다
        mid = sorted(shares)[len(shares) // 2]
        for i in range(4):
            r = quarters[shift(q, -i)]
            want = None if r.get('ni_parent') is None else r['ni_parent'] / mid
            if want is not None and abs(r['eps'] - want) > max(EPS_MIN, abs(want) / 2):
                nm['eps'] = '한 분기 EPS 가 순이익과 맞지 않음'
                return None
    return v


def compute(quarters: dict, q: str) -> dict:
    """q 분기 말 기준 지표. 비율은 1 = 100%, DSO·DIO·DPO·CCC 는 일, *_amt 는 원(그 회사 통화)"""
    nm, m = {}, {}
    now = quarters.get(q, {})
    t = {k: ttm(quarters, q, k) for k in FLOWS}
    if t['gross'] is None and t['revenue'] is not None and t['cogs'] is not None:
        t['gross'] = t['revenue'] - t['cogs']
    eq, eq_prev = now.get('equity'), quarters.get(shift(q, -4), {}).get('equity')

    m['gross_margin'] = _div(t['gross'], t['revenue'], nm, 'gross_margin')
    m['op_amt'] = t['op']
    if t['op'] is None:
        nm['op_amt'] = '자료 없음'
    m['op_margin'] = _div(t['op'], t['revenue'], nm, 'op_margin')
    m['ni_margin'] = _div(t['ni'], t['revenue'], nm, 'ni_margin')

    def parent(quarter):                                   # 지배주주지분: 없으면 자본총계 − 비지배(별도는 비지배 0)
        r = quarters.get(quarter, {})
        if r.get('equity_parent') is not None:
            return r['equity_parent']
        return None if r.get('equity') is None else r['equity'] - (r.get('nci') or 0)

    p0, p1 = parent(q), parent(shift(q, -4))
    ni_p = t['ni_parent'] if t['ni_parent'] is not None else (t['ni'] if not now.get('nci') else None)
    if p0 is not None and p1 is not None and min(p0, p1) <= 0:
        nm['roe'], m['roe'] = '자본이 0 이하', None
    else:
        m['roe'] = _div(ni_p, None if p0 is None or p1 is None else (p0 + p1) / 2, nm, 'roe', '자본이 0 이하')
    m['roa'] = _div(t['ni'], average(quarters, q, 'assets'), nm, 'roa')

    m['debt_ratio'] = _div(now.get('liabilities'), eq, nm, 'debt_ratio', '자본이 0 이하')
    m['current_ratio'] = _div(now.get('cur_assets'), now.get('cur_liab'), nm, 'current_ratio')
    quick = None if now.get('cur_assets') is None or now.get('inventory') is None else now['cur_assets'] - now['inventory']
    m['quick_ratio'] = _div(quick, now.get('cur_liab'), nm, 'quick_ratio')

    wide = []
    for name, key, flow in (('dso', 'ar', 'revenue'), ('dio', 'inventory', 'cogs'), ('dpo', 'ap', 'cogs')):
        bal = average(quarters, q, key)
        if bal is None and key in ('ar', 'ap'):            # 매출채권(매입채무)만 따로 안 낸 회사 → 기타 포함 값 + 라벨
            bal = average(quarters, q, key + '_wide')
            if bal is not None:
                wide.append(name)
        v = _div(bal, t[flow], nm, name)
        m[name] = None if v is None else v * DAYS
    parts = (m['dso'], m['dio'], m['dpo'])
    m['ccc'] = None if any(x is None for x in parts) else parts[0] + parts[1] - parts[2]
    if m['ccc'] is None:
        nm['ccc'] = 'DSO·DIO·DPO 중 없는 값'

    m['eps'] = eps_ttm(quarters, q, nm)

    extra = {
        'loss': None if t['ni'] is None else t['ni'] < 0,
        'rev_ttm': t['revenue'],
        'inv': now.get('inventory'),
        'eq_neg': None if eq is None else eq <= 0,
        'eq_prev_neg': None if eq_prev is None else eq_prev <= 0,
        'wide': wide,
        'equation_gap': None,
    }
    if None not in (now.get('assets'), now.get('liabilities'), eq):
        extra['equation_gap'] = now['assets'] - now['liabilities'] - eq
        extra['assets'] = now['assets']
    return {'m': m, 'nm': nm, **extra}


def growth(a, b):
    return None if a is None or b is None or b <= 0 else a / b - 1


def flags(cur: dict, prev: dict, stage: str = '', th: dict = THRESHOLDS) -> list:
    """compute() 의 올해·1년 전 결과 → [{k, label, why}] (급한 순: 자료 오류 > 적자 > 나머지)"""
    out, m, p = [], cur['m'], prev['m']
    add = lambda k, label, why: out.append({'k': k, 'label': label, 'why': why})
    diff = lambda key: None if m.get(key) is None or p.get(key) is None else m[key] - p[key]
    gap = cur.get('equation_gap')
    if gap is not None and abs(gap) >= th['equation_floor'] and abs(gap) > abs(cur['assets']) * th['equation_tol']:
        add('error', '자료 오류', f'자산 − 부채 − 자본 = {gap / 1e8:,.0f}억(통화 단위)')
    if cur.get('loss'):
        add('loss', '적자', '최근 4분기 당기순손실')
    if m.get('current_ratio') is not None and m['current_ratio'] < th['current_ratio_min']:
        add('liquidity', '유동성 주의', f"유동비율 {m['current_ratio'] * 100:.0f}% (< {th['current_ratio_min'] * 100:.0f}%)")
    if cur.get('eq_neg'):
        add('leverage', '자본잠식', '자본총계가 0 이하')
    elif m.get('debt_ratio') is not None and m['debt_ratio'] >= th['debt_ratio_max']:
        add('leverage', '레버리지 주의', f"부채비율 {m['debt_ratio'] * 100:.0f}% (≥ {th['debt_ratio_max'] * 100:.0f}%)")
    d = diff('dso')
    if d is not None and d >= th['dso_up_days']:
        add('receivable', '채권 악화', f"DSO {p['dso']:.0f}일 → {m['dso']:.0f}일")
    gi, gr = growth(cur.get('inv'), prev.get('inv')), growth(cur.get('rev_ttm'), prev.get('rev_ttm'))
    if gi is not None and gr is not None and gi - gr >= th['inv_over_rev_pp']:
        add('inventory', '재고 쌓임', f'재고 {gi * 100:+.0f}% vs 매출 {gr * 100:+.0f}% (1년 전 대비)')
    dg, do = diff('gross_margin'), diff('op_margin')
    if dg is not None and dg <= -th['gm_down_pp']:
        add('margin', '마진 압박', f'매출총이익률 {dg * 100:+.1f}%p (1년 전 대비)')
    elif stage in th['sga_stages'] and dg is not None and do is not None and abs(dg) <= th['sga_gm_band_pp'] and do <= -th['sga_opm_down_pp']:
        add('sga', '판관비 확대', f'매출총이익률은 {dg * 100:+.1f}%p 인데 영업이익률 {do * 100:+.1f}%p')
    return out


def company(reports_by_fs: dict, stage: str = '', th: dict = THRESHOLDS, financial: bool = False) -> dict | None:
    """reports_by_fs = {'CFS': {(year, reprt): extract()}, 'OFS': {...}} → 그 회사의 최근 분기 결과. 자료가 없으면 None"""
    qs = {fs: quarterize(r) for fs, r in reports_by_fs.items() if r}
    qs = {fs: v for fs, v in qs.items() if v}
    if not qs:
        return None
    latest = max(max(v) for v in qs.values())
    full = [fs for fs in ('CFS', 'OFS') if latest in qs.get(fs, {}) and ttm(qs[fs], latest, 'revenue') is not None]
    basis = full[0] if full else 'CFS' if latest in qs.get('CFS', {}) else 'OFS'
    quarters = qs[basis]
    q = max(quarters)
    cur, prev = compute(quarters, q), compute(quarters, shift(q, -4))
    if financial:
        for side in (cur, prev):
            for k in NOT_FOR_FINANCIAL:
                side['m'][k] = None
            side['inv'] = None
        cur['nm'].update({k: '금융업은 해당 없음' for k in NOT_FOR_FINANCIAL})
        cur['wide'] = []
    return {'q': q, 'fs': basis, 'm': cur['m'], 'prev': prev['m'], 'nm': cur['nm'], 'wide': cur['wide'],
            'flags': flags(cur, prev, stage, th)}


def medians(rows: list, keys: tuple) -> dict:
    """값이 있는 것만의 중앙값"""
    out = {}
    for k in keys:
        v = [r['m'][k] for r in rows if r['m'].get(k) is not None]
        out[k] = median(v) if v else None
    return out
