"""
공부 리스트: 여러 탭·사이트의 신호를 종목 코드로 모으고 티어를 정한다 (순수 함수 — 네트워크·DB 없음). 계획 docs/tier-list-plan.md

신호 한 건 = {'id', 'c', 'g', 'k', 'd', 't'} (+ 'until', 'src')
  id     같은 신호를 가리는 이름. 사건은 날짜가 들어가고(신고가:코드:날짜), 상태는 날짜가 없다(리비전 상향:코드) → 상태는 볼 때마다 d 가 새 날짜로 바뀐다
  c      종목 코드
  g      묶음: px 가격·수급 / num 숫자(실적·추정) / biz 업황 / meet 접촉(탐방·IR) / evt 이벤트 / warn 경고
  k      종류 (high, dual, streak, spike, rev_up, earn_beat, tgt_up, contract, pqc, pqc_sig, cons_nc, cons_surge, visit, ir, rebal_in, …)
  d      신호 날짜 YYYY-MM-DD
  t      화면 칩 글
  until  앞으로 올 일(보호예수 해제·편입일)이면 그 날짜 — 그날까지는 창 밖이어도 살아 있다
  src    자료가 잠긴 사이트에서 왔으면 'consumer'·'ipo' — 공개판에서는 숫자를 뺀 글(pub)만 쓴다

티어 (점수 합산 없음, 화면에 문장으로 적는 규칙):
  1  숫자 또는 업황 신호가 있고 가격·수급 신호도 있다
  2  숫자 또는 업황 신호만 있다
  3  가격·수급, 접촉, 이벤트 신호만 있다
  None  경고만 있거나 약한 신호(기업설명회 공시)만 있다 (리스트 밖)
"""

from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional

GROUPS = {'px': '가격·수급', 'num': '숫자', 'biz': '업황', 'meet': '접촉', 'evt': '이벤트', 'warn': '경고'}
AX_LABEL = {'hist': '역사적', 'w52': '52주', 'd120': '120일', 'd60': '60일'}
REV_MIN = 0.03            # 내년 영업이익 추정치 1개월 변화가 이만큼 넘으면 상향·하향 신호
CONTRACT_MIN = 10.0       # 수주: 매출 대비 %
TGT_MIN = 0.05            # 목표가: 같은 증권사 직전 대비
NC_MIN = 0.10             # 컨슈머 수출 기반 분기 매출 추정 전년비
UNLOCK_DAYS = 14          # 보호예수 해제: 앞으로 며칠 안
UNLOCK_PCT = 0.05         # 보호예수 해제: 상장주식 대비
VISIT_DAYS = 30
BIG_MC = 30000            # 대형주: 시총 3조(억원) 이상
PQC_GOOD = ('개선', '바닥 탈출')
PQC_BAD = ('악화',)
EARN_BEAT = {'op': '영업이익', 'both': '매출·영업이익', 'sales': '매출'}
WEAK = ('ir',)            # 칩으로는 보이지만 이것만으로는 리스트에 못 들어온다 (기업설명회 공시는 너무 흔하다)
REPEAT = ('high', 'dual', 'streak', 'spike', 'ir', 'contract', 'cancel')   # 창 안에서 여러 번 나오면 가장 최근 것 하나 + 횟수
SKIP_TITLE = ('자회사', '종속회사', '정정')   # 공시 제목에 이 말이 있으면 뺀다 (이벤트 스터디와 같은 기준)
DART_WARN = {'rights': '유상증자', 'cb': '전환사채', 'eb': '교환사채', 'bw': '신주인수권부사채', 'holder': '최대주주 변경'}


def _pct(v: float, nd: int = 0) -> str:
    return f'{v * 100:+.{nd}f}%'


def _md(d: str) -> str:
    return f'{int(d[5:7])}/{int(d[8:10])}'


def sig(id_: str, c: str, g: str, k: str, d: str, t: str, **kw) -> dict:
    s = {'id': id_, 'c': c, 'g': g, 'k': k, 'd': d, 't': t}
    s.update({a: b for a, b in kw.items() if b is not None})
    return s


# ---------- 범스보드 ----------

def from_high(day: dict) -> List[dict]:
    """신고가 탭 하루치 → 그날 신고가를 낸 종목"""
    d = day['date']
    out = []
    for s in day.get('today', []):
        lab = AX_LABEL.get(s.get('ax'), '')
        n20 = s.get('n20') or 1
        t = f'{lab} 신고가' + (f' · {n20}번째' if n20 > 1 else '')
        out.append(sig(f"high:{s['c']}:{d}", s['c'], 'px', 'high', d, t))
    return out


def from_flow(day: dict) -> List[dict]:
    """수급 탭 하루치 신호 목록 → 외국인·기관 동반 순매수, 연속 순매수"""
    d = day['date']
    sg = day.get('sig') or {}
    out = [sig(f'dual:{c}:{d}', c, 'px', 'dual', d, '외국인·기관 동반 순매수') for c in sg.get('dual_buy', [])]
    out += [sig(f'streak:{c}:{d}', c, 'px', 'streak', d, f"{day.get('sig_streak', 3)}일 넘게 연속 순매수")
            for c in sg.get('streak_buy', [])]
    return out


def from_home(home: dict) -> List[dict]:
    """홈 JSON → 거래대금 급증(오른 날만), 목표가 상향"""
    out = []
    sp = home.get('spike') or {}
    d = sp.get('d') or home.get('date')
    for s in sp.get('list', []):
        if (s.get('ch') or 0) > 0 and d:
            out.append(sig(f"spike:{s['c']}:{d}", s['c'], 'px', 'spike', d, f"거래대금 평소의 {s['x']:.0f}배"))
    for s in (home.get('tgt') or {}).get('up', []):
        if s.get('r') is not None and s['r'] >= TGT_MIN:
            out.append(sig(f"tgt:{s['c']}:{s['d']}:{s.get('b', '')}", s['c'], 'num', 'tgt_up', s['d'],
                           f"목표가 {_pct(s['r'])} ({s.get('b', '')})"))
    return out


def from_growth(g: dict) -> List[dict]:
    """이익 성장 JSON → 내년 영업이익 추정치 1개월 상향·하향 (상태 신호: 조건이 이어지는 동안 날짜가 따라온다)"""
    d = g.get('cns_date') or g['date']
    out = []
    for s in g.get('stocks', []):
        op = ((s.get('k') or {}).get('y0') or {}).get('op') or {}
        m1 = op.get('m1')
        if m1 is None:
            continue
        if m1 >= REV_MIN:
            out.append(sig(f"rev_up:{s['c']}", s['c'], 'num', 'rev_up', d, f'내년 영업이익 추정 1개월 {_pct(m1)}'))
        elif m1 <= -REV_MIN:
            out.append(sig(f"rev_dn:{s['c']}", s['c'], 'warn', 'rev_dn', d, f'내년 영업이익 추정 1개월 {_pct(m1)}'))
    return out


def from_earn(day: dict) -> List[dict]:
    """실적 발표 덱 하루치 → 예상 상회·하회"""
    out = []
    for x in day.get('cards', []):
        d = x.get('rd') or day['date']
        case = x.get('case')
        if case in EARN_BEAT:
            out.append(sig(f"earn:{x['c']}:{x.get('per')}", x['c'], 'num', 'earn_beat', d, f"{x.get('per', '')} {EARN_BEAT[case]} 예상 상회"))
        elif case == 'miss':
            out.append(sig(f"earn:{x['c']}:{x.get('per')}", x['c'], 'warn', 'earn_miss', d, f"{x.get('per', '')} 실적 예상 하회"))
    return out


def from_dart(day: dict) -> List[dict]:
    """공시 탭 하루치 → 큰 수주, 자사주 소각, IR 일정, 자금조달·최대주주 변경"""
    d = day['date']
    out = []
    for x in day.get('items', []):
        c, k = x.get('c'), x.get('k')
        if not c or any(w in (x.get('t') or '') for w in SKIP_TITLE):
            continue
        det = x.get('d') or {}
        if k == 'contract' and (det.get('pct') or 0) >= CONTRACT_MIN:
            out.append(sig(f"contract:{x['no']}", c, 'num', 'contract', d, f"수주 매출 대비 {det['pct']:.0f}%"))
        elif k == 'cancel':
            out.append(sig(f"cancel:{x['no']}", c, 'evt', 'cancel', d, '자사주 소각'))
        elif k == 'ir':
            out.append(sig(f'ir:{c}:{d}', c, 'meet', 'ir', d, '기업설명회 공시'))
        elif k in DART_WARN:
            out.append(sig(f"{k}:{x['no']}", c, 'warn', k, d, DART_WARN[k]))
    return out


def from_visits(v: dict, today: str) -> List[dict]:
    """탐방 노트 → 최근 30일 글 수 (글 내용은 싣지 않는다 — 공개판 규칙과 같다)"""
    cut = (date.fromisoformat(today) - timedelta(days=VISIT_DAYS)).isoformat()
    out = []
    for co in v.get('cos', []):
        n = sum(1 for x in co.get('notes', []) if (x.get('d') or '') >= cut)
        if n and co.get('c'):
            out.append(sig(f"visit:{co['c']}", co['c'], 'meet', 'visit', co['last'], f'탐방·자료 {n}건 ({VISIT_DAYS}일)'))
    return out


def from_rebal(r: dict) -> List[dict]:
    """지수 정기변경 → 편입(이벤트)·편출(경고). 편입일까지 살아 있다"""
    ev = r.get('event') or {}
    d, until = ev.get('announced'), ev.get('effective')
    if not d:
        return []
    out = []
    for ix in (r.get('idx') or {}).values():
        name = ix.get('name', '')
        when = f' ({_md(until)})' if until else ''
        for s in ix.get('new', []):
            out.append(sig(f"rebal_in:{s['c']}:{ev.get('id')}", s['c'], 'evt', 'rebal_in', d, f'{name} 편입{when}', until=until))
        for s in ix.get('out', []):
            out.append(sig(f"rebal_out:{s['c']}:{ev.get('id')}", s['c'], 'warn', 'rebal_out', d, f'{name} 편출{when}', until=until))
    return out


def from_turn(t: dict) -> List[dict]:
    """정점·빈 수급(build_turn.py 의 turn.json) → 정점 주의·셀온 후보(경고), 돌아서는 조짐이 있는 소외주(가격·수급).
    조짐이 없는 소외주(수백 종목)는 리스트에 넣지 않는다 — 수급이 비었다는 것만으로는 볼 이유가 못 된다"""
    out = []
    for x in t.get('peak') or []:
        out.append(sig(f"turn_{x['k']}:{x['c']}:{x['d']}", x['c'], 'warn', f"peak_{x['k']}", x['d'], x['t']))
    signed = {r['c'] for r in t.get('empty_rows') or [] if r.get('signs')}
    for x in t.get('empty') or []:
        if x['c'] in signed:
            out.append(sig(f"turn_empty:{x['c']}", x['c'], 'px', 'empty', x['d'], x['t']))
    return out


THESIS_TONE = {'good': 'num', 'bad': 'warn', 'check': 'warn'}


def from_thesis(t: dict) -> List[dict]:
    """논지 추적(build_thesis.py 의 thesis.json) 알림 → 가속·연속 상향(숫자), 둔화·연속 하향·밴드 점검(경고).
    밴드 알림(k=band)은 내가 적은 밴드에서 나온 것이라 priv 표시를 달아 공개판에서 뺀다"""
    out = []
    for a in t.get('alerts') or []:
        g = THESIS_TONE.get(a.get('tone'))
        if not g:
            continue
        kw = {'priv': 1} if a.get('k') == 'band' else {}
        out.append(sig(f"thesis_{a['k']}:{a['c']}:{a['d']}:{a['t']}", a['c'], g, f"thesis_{a['k']}", a['d'], a['t'], **kw))
    return out


# ---------- 다른 사이트 (형제 폴더 JSON 을 읽기만) ----------

def from_pqc(p: dict) -> List[dict]:
    """범스 PQC(암호 배포) → 검증을 통과한 연결(pass)의 계열 상태, 시그널 표(s1·s2)에 든 종목. 공개판에는 계열 이름·상태만(기준 달 없이, lock 표시)"""
    d = (p.get('asof') or '')[:10]
    names = {k: v.get('name', k) for k, v in (p.get('series') or {}).items()}
    out = []
    for co in p.get('companies', []):
        for l in co.get('links', []):
            if not l.get('pass'):
                continue
            nm, stt, last = names.get(l['sid'], l['sid']), l.get('state'), l.get('last', '')
            if stt in PQC_GOOD:
                out.append(sig(f"pqc:{co['code']}:{l['sid']}:{stt}:{last}", co['code'], 'biz', 'pqc', d, f'{nm} {stt} ({last})', src='pqc', pub=f'{nm} {stt}'))
            elif stt in PQC_BAD:
                out.append(sig(f"pqc:{co['code']}:{l['sid']}:{stt}:{last}", co['code'], 'warn', 'pqc_bad', d, f'{nm} {stt} ({last})', src='pqc', pub=f'{nm} {stt}'))
    for sg in p.get('signals', []):
        for r in sg.get('rows', []):
            if r.get('code'):
                nm = names.get(r['sid'], r['sid'])
                out.append(sig(f"pqc_sig:{r['code']}:{sg['id']}:{r['sid']}:{r.get('last')}", r['code'], 'biz', 'pqc_sig', d,
                               f"{sg.get('name', sg['id'])} — {nm} ({r.get('last', '')})", src='pqc', pub=f"{sg.get('name', sg['id'])} — {nm}"))
    return out


def from_consumer(c: dict, name2code: Dict[str, str]) -> List[dict]:
    """범스 컨슈머(암호 배포) → 수출 기반 분기 매출 추정이 크게 느는 종목, 수출 급증 품목에 걸린 종목"""
    d = c.get('date')
    if not d:
        return []
    out = []
    for s in c.get('stocks', []):
        nc = s.get('nc') or {}
        if nc.get('yoy') is not None and nc['yoy'] >= NC_MIN and not nc.get('range'):
            out.append(sig(f"cons_nc:{s['c']}:{nc.get('q')}", s['c'], 'biz', 'cons_nc', d,
                           f"수출로 본 {nc.get('q', '')} 매출 전년비 {_pct(nc['yoy'])}", src='consumer',
                           pub=f"수출로 본 {nc.get('q', '')} 매출 증가"))
    for x in c.get('surge', []):
        for nm in x.get('stocks', []):
            code = name2code.get(nm)
            if code:
                out.append(sig(f"cons_surge:{code}:{x.get('hs6')}:{x.get('sgg')}:{c.get('last_ym')}", code, 'biz', 'cons_surge', d,
                               f"{x.get('label', '')} {x.get('sgg', '')} 수출 3개월 {_pct(x.get('yoy3') or 0)}", src='consumer',
                               pub=f"{x.get('label', '')} 수출 급증 지역"))
    return out


def from_ipo(i: dict, today: str) -> List[dict]:
    """범스 IPO(암호 배포) → 앞으로 14일 안 보호예수 해제(경고), 신규상장 특례 편입권(이벤트)"""
    out = []
    lim = (date.fromisoformat(today) + timedelta(days=UNLOCK_DAYS)).isoformat()
    for u in i.get('unlocks', []):
        if today <= (u.get('d') or '') <= lim and (u.get('pct') or 0) >= UNLOCK_PCT:
            out.append(sig(f"unlock:{u['c']}:{u['d']}", u['c'], 'warn', 'unlock', today,
                           f"보호예수 해제 {_md(u['d'])} · 주식의 {u['pct'] * 100:.0f}%", until=u['d'], src='ipo',
                           pub=f"보호예수 해제 {_md(u['d'])}"))
    for s in i.get('listed', []):
        if (s.get('td') or 99) <= 15 and s.get('rank') and s.get('rank_cut') and s['rank'] <= s['rank_cut']:
            out.append(sig(f"ipo_idx:{s['c']}", s['c'], 'evt', 'ipo_idx', i.get('today') or today,
                           f"신규상장 특례 편입권 (시총 {s['rank']}위, 문턱 {s['rank_cut']}위)", src='ipo',
                           pub='신규상장 특례 편입권'))
    return out


# ---------- 모으기·티어 ----------

def merge(old: Iterable[dict], new: Iterable[dict]) -> Dict[str, dict]:
    """신호 장부 합치기: 같은 id 는 새 글로 덮되 날짜는 더 늦은 쪽, 처음 본 날(f)은 더 이른 쪽을 남긴다"""
    book = {s['id']: dict(s) for s in old}
    for s in new:
        prev = book.get(s['id'])
        row = dict(s)
        row['f'] = min(prev.get('f', prev['d']), s['d']) if prev else s['d']
        if prev and prev['d'] > s['d']:
            row['d'] = prev['d']
        book[s['id']] = row
    return book


def active(book: Iterable[dict], cutoff: str, today: str) -> List[dict]:
    """창 안(cutoff 이후)이거나 아직 안 온 일(until ≥ today)인 신호"""
    return [s for s in book if s['d'] >= cutoff or (s.get('until') or '') >= today]


def tier(groups: Iterable[str]) -> Optional[int]:
    g = set(groups)
    fund = bool(g & {'num', 'biz'})
    if fund and 'px' in g:
        return 1
    if fund:
        return 2
    if g & {'px', 'meet', 'evt'}:
        return 3
    return None


def priced(rev3: Optional[float], rel3: Optional[float]) -> Optional[float]:
    """반영 정도 = 시총 3개월 변화(시장 대비) ÷ 내년 영업이익 추정 3개월 변화.
    추정 변화가 +3% 미만이면 비운다(하향·제자리에는 뜻이 없다). 0 이하 = 추정은 올랐는데 시장보다 못 오름"""
    if rev3 is None or rel3 is None or rev3 < REV_MIN:
        return None
    return round(rel3 / rev3, 2)


def collapse(ss: List[dict]) -> List[dict]:
    """같은 종류가 창 안에서 여러 번 나오면(REPEAT) 가장 최근 것 하나만 남기고 횟수 n 을 붙인다. 최근 순"""
    ss = sorted(ss, key=lambda s: s['d'], reverse=True)
    out, seen = [], {}
    for s in ss:
        if s['k'] in REPEAT:
            if s['k'] in seen:
                seen[s['k']]['n'] += 1
                continue
            s = dict(s, n=1)
            seen[s['k']] = s
        out.append(s)
    for s in seen.values():
        if s['n'] == 1:
            del s['n']
    return out


def rows(sigs: Iterable[dict], info: Dict[str, dict], min_mc: float) -> List[dict]:
    """종목별 한 줄. info[코드] = {n, mk, w, mc, r3, mc3, rel3, …}. 시총을 모르거나 문턱 아래면 뺀다. 경고·약한 신호만 있는 종목도 뺀다"""
    by: Dict[str, List[dict]] = {}
    for s in sigs:
        by.setdefault(s['c'], []).append(s)
    out = []
    for c, ss in by.items():
        base = info.get(c)
        if not base or (base.get('mc') or 0) < min_mc:
            continue
        t = tier(s['g'] for s in ss if s['k'] not in WEAK)
        if t is None:
            continue
        good = collapse([x for x in ss if x['g'] != 'warn'])
        rel = base.get('rel3') if base.get('rel3') is not None else base.get('mc3')
        row = dict(base)
        row.update({'c': c, 'tier': t, 'big': (base.get('mc') or 0) >= BIG_MC,
                    'sig': good, 'warn': collapse([x for x in ss if x['g'] == 'warn']),
                    'last': max(x['d'] for x in good if x['k'] not in WEAK),
                    'ng': len({x['g'] for x in good if x['k'] not in WEAK}),
                    'pr': priced(base.get('r3'), rel)})
        out.append(row)
    out.sort(key=lambda r: (r['tier'], -(r.get('mc') or 0)))
    return out


def apply_notes(stocks: List[dict], notes: Dict[str, dict], sigs: Iterable[dict], info: Dict[str, dict]) -> List[dict]:
    """내 메모(.private/list_notes.json)를 얹는다. 사람이 고정한 티어(note.tier)가 자동 티어를 이기고, 상태 '제외'는 리스트 밖(tier 0).
    stocks 는 rows() 결과(자동 티어 = auto 로 남는다). 메모는 있는데 줄에 없는 종목은 신호가 있으면 그 신호로, 없으면 신호 없이 붙인다 (tier 0 = 리스트 밖).
    이 값들(note·pin·quiet·out·auto 가 None 인 줄)은 이 컴퓨터용 list.json 에만 들어가고 public_view 가 모두 걷어 낸다."""
    sigs = list(sigs)
    out = []
    seen = set()
    for r in stocks:
        r = dict(r, auto=r['tier'])
        n = notes.get(r['c'])
        seen.add(r['c'])
        out.append(_pin(r, n))
    for c, n in notes.items():
        if c in seen or c not in info:
            continue
        mine = rows([s for s in sigs if s['c'] == c], info, 0)
        if mine:
            r = dict(mine[0], auto=None)                 # 시총 문턱 아래라 자동 리스트엔 없던 종목 — 신호는 그대로 보인다
        else:
            base = info[c]
            rel = base.get('rel3') if base.get('rel3') is not None else base.get('mc3')
            r = dict(base, c=c, tier=0, auto=None, big=(base.get('mc') or 0) >= BIG_MC, sig=[], warn=[], last=None, ng=0,
                     pr=priced(base.get('r3'), rel))
        out.append(_pin(r, n))
    out.sort(key=lambda r: (r['tier'] == 0, r['tier'], -(r.get('mc') or 0)))
    return out


def _pin(r: dict, n: Optional[dict]) -> dict:
    if not n:
        r.setdefault('auto', r.get('tier'))
        return r
    r['note'] = n
    if n.get('status') == '제외':
        r['tier'], r['out'] = 0, 'ex'
    elif n.get('tier') in (1, 2, 3):
        r['tier'], r['pin'] = n['tier'], n['tier']
    elif r.get('auto') is None:
        r['tier'], r['out'] = 0, 'memo'
    else:
        r['tier'] = r['auto']
    if r.get('pin') and not r['sig']:
        r['quiet'] = True                                   # 고정했지만 최근 신호가 없다 (고정은 안 내려간다, 표시만)
    return r


PRIVATE = ('note', 'pin', 'quiet', 'out')     # 공개판에 절대 넣지 않는 항목 (내 메모·사람이 고정한 티어)


def public_view(data: dict) -> dict:
    """공개판: ① 내 메모·고정 티어는 전부 걷어 내고 자동 티어로 되돌린다(자동 리스트에 없던 줄은 뺀다)
    ② 잠긴 사이트(컨슈머·IPO·PQC)에서 온 신호는 숫자를 뺀 글(pub)로 바꾼다 ③ priv 표시가 달린 신호(내 밴드에서 나온 논지 알림)는 뺀다"""
    def strip(s: dict) -> dict:
        x = {k: v for k, v in s.items() if k not in ('pub', 'src', 'priv')}
        if s.get('src'):
            x['t'] = s.get('pub') or GROUPS.get(s['g'], '')
            x['lock'] = s['src']
        return x
    out = dict(data)
    rs = []
    for r in data['stocks']:
        if 'auto' in r:
            if r['auto'] is None:
                continue
            r = dict(r, tier=r['auto'])
        rs.append(dict({k: v for k, v in r.items() if k not in PRIVATE and k != 'auto'},
                       sig=[strip(s) for s in r['sig'] if not s.get('priv')], warn=[strip(s) for s in r['warn'] if not s.get('priv')]))
    rs.sort(key=lambda r: (r.get('tier', 0), -(r.get('mc') or 0)))
    out['stocks'] = rs
    if 'counts' in data:
        out['counts'] = {str(t): sum(1 for r in rs if r.get('tier') == t) for t in (1, 2, 3)}
    return out
