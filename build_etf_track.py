"""
ETF 트래커(ETF 탭) — 국내 ETF 카드(현재가, 일간 등락, 스파크라인, 상위 보유 종목)와
액티브 ETF 보유 종목 변화(신규편입, 비중확대, 비중축소, 편출) → public/data/etf_track.json

원자료: KBJ 컨테이너(kbj-scheduler-1)에서 kbj_etf_track.py 로 받는다.
  종가, NAV, 순자산 = KBJ ETF 일별(krx.daily), 운용사 PDF = prv_etf.holding, 액티브 여부 = prv_etf.fund.is_active
설정: etf_track_config.json (테마별 그룹, 운용사 표시명, 문턱값). 화면에 나오는 ETF 는 이 파일의 그룹에 든 것뿐이다.

계산 (docs/etf-tracker-plan.md):
  일간 등락액 = C(t) − C(t−1), 일간 등락률 = (C(t) ÷ C(t−1) − 1) × 100. C = 시장 종가, t−1 = 종가가 있는 직전 거래일
  비중 변화 Δpp = w(기준 PDF) − w(비교 PDF), 단위 %p. 반올림 전 값으로 분류하고 마지막에 소수 둘째 자리로 반올림
  분류: 이전 비중 없음 → 신규편입, 현재 비중 없음 → 편출, Δpp ≥ +문턱 → 비중확대, Δpp ≤ −문턱 → 비중축소, 그 사이 → 변화 작음(개수만)
  보조: 1 CU 당 수량 변화율(%). 비중은 바뀌었는데 수량이 그대로면 가격효과로 표시
  비교 PDF = 기준 PDF 날짜에서 k 거래일 앞(1, 5, 20) 날짜 이하 가운데 가장 최근 PDF

예외: 같은 종목 코드 여러 줄은 비중, 수량을 더한다. 현금, 예금, 선물 등은 '기타 자산'으로 따로 모은다.
  비중이 비어 있고 평가금액이 있으면 평가금액 비율로 비중을 채운다. 종목명이 바뀌면 최신 이름을 쓰고 옛 이름을 함께 싣는다.
  PDF 가 가격 기준일보다 stale_days 달력일 넘게 묵으면 stale. 상장폐지된 ETF 는 카드에서 빼고 목록에 남긴다.

  python3 build_etf_track.py                       # KBJ 컨테이너에서 받아 만든다 (컨테이너가 꺼져 있으면 4로 건너뜀)
  python3 build_etf_track.py --raw PATH            # 저장해 둔 원자료로 만든다
  python3 build_etf_track.py --save-raw PATH       # 받은 원자료를 PATH 에 남긴다
"""

import json
import re
import subprocess
import sys
from collections import Counter
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / 'etf_track_config.json'
OUT = ROOT / 'public' / 'data' / 'etf_track.json'
CONTAINER = 'kbj-scheduler-1'
NAME_ACTIVE = '액티브'
OTHER_RE = re.compile(r'현금|예금|원화|설정현금|미지급|미수|선물|스왑|증거금|콜론|RP매수|CASH|KRW', re.I)
EPS = 1e-9
DEFAULT_PARAMS = {'spark_days': 20, 'periods': [1, 5, 20], 'default_period': 5, 'threshold_pp': 0.05, 'top_n': 10, 'stale_days': 7}


# ---------- 숫자 ----------
def rnd(v, nd=2):
    """사사오입(0.005 → 0.01, −0.005 → −0.01). −0.0 은 0.0"""
    if v is None:
        return None
    q = Decimal(str(v)).quantize(Decimal(1).scaleb(-nd), rounding=ROUND_HALF_UP)
    f = float(q)
    return 0.0 if f == 0 else f


def load_config(path: Path = CONFIG) -> dict:
    cfg = json.loads(path.read_text(encoding='utf-8'))
    cfg['params'] = {**DEFAULT_PARAMS, **(cfg.get('params') or {})}
    return cfg


def config_codes(cfg) -> list:
    out = []
    for g in cfg.get('groups', []):
        for c in g.get('etfs', []):
            if c not in out:
                out.append(c)
    return out


# ---------- 가격 ----------
def daily(cl, days):
    """(현재가, 가격 날짜, 직전 종가, 등락액, 등락률 %). 모르면 None"""
    idx = [i for i, v in enumerate(cl) if v]
    if not idx:
        return None, None, None, None, None
    i = idx[-1]
    if len(idx) < 2:
        return cl[i], days[i], None, None, None
    p = cl[idx[-2]]
    return cl[i], days[i], p, rnd(cl[i] - p, 2), rnd((cl[i] / p - 1) * 100, 2)


def spark(cl, days, n):
    """최근 n 거래일 (n + 1 개 점, 빈 날은 뺀다) → {d: [날짜], v: [종가], chg: 기간 등락률 %}"""
    pts = [(d, v) for d, v in zip(days[-(n + 1):], cl[-(n + 1):]) if v]
    if len(pts) < 2:
        return None
    return {'n': n, 'd': [d for d, _ in pts], 'v': [v for _, v in pts], 'chg': rnd((pts[-1][1] / pts[0][1] - 1) * 100, 2)}


# ---------- 구분 ----------
def brand_of(name, issuers):
    for b in sorted(issuers, key=len, reverse=True):
        if (name or '').upper().startswith(b.upper()):
            return b
    return None


def issuer_of(name, e, issuers):
    """설정의 브랜드 → 운용사 표시명이 먼저, 없으면 KBJ meta.issuer"""
    b = brand_of(name, issuers)
    if b:
        return issuers[b], 'config'
    if e.get('issuer'):
        return e['issuer'], 'kbj'
    return None, None


def active_of(name, e):
    """KBJ prv_etf.fund.is_active 가 먼저, 없으면 이름의 '액티브' 표기"""
    if e.get('act') is not None:
        return bool(e['act']), 'kbj'
    return NAME_ACTIVE in (name or ''), 'name'


def is_other(code, name):
    return bool(OTHER_RE.search(name or '')) or bool(OTHER_RE.fullmatch(code or '')) or (code or '').upper().startswith('KR4')


# ---------- PDF ----------
def clean(rows, etf):
    """PDF 줄 → ({종목: {n, w, q}}, 기타 자산 비중 %, 합친 중복 줄 수)"""
    vals = [r[4] for r in rows if r[4]]
    tot_val = sum(vals) if vals else 0
    agg, other, dup = {}, 0.0, 0
    for code, name, q, w, v in rows:
        if code == etf:
            continue
        if w is None and v and tot_val:
            w = v / tot_val * 100
        if w is None:
            continue
        if is_other(code, name):
            other += w
            continue
        if w <= 0:
            continue
        a = agg.get(code)
        if a is None:
            agg[code] = {'n': name or code, 'w': w, 'q': q}
        else:
            dup += 1
            a['w'] += w
            a['q'] = None if a['q'] is None or q is None else a['q'] + q
            if not a['n'] or a['n'] == code:
                a['n'] = name or code
    return agg, other, dup


def calendar(days, snap_dates):
    """거래일 달력 = KBJ 거래일 + 평일인 PDF 날짜(마지막 거래일 다음 날 PDF 도 자리를 갖게)"""
    s = set(days) | {d for d in snap_dates if date.fromisoformat(d).weekday() < 5}
    return sorted(s)


def compare_date(snap_dates, base, k, cal):
    """기준 PDF 에서 k 거래일 앞 날짜 이하의 가장 최근 PDF. 없으면 None"""
    if base not in cal:
        return None
    i = cal.index(base) - k
    if i < 0:
        return None
    target = cal[i]
    c = [d for d in snap_dates if d <= target and d < base]
    return max(c) if c else None


def diff(now, prev, th):
    """{new, up, down, out: [[코드, 종목명, 이전 %, 현재 %, Δpp, 수량 변화 %, 옛 이름]], flat: 변화 작음 개수}"""
    out = {'new': [], 'up': [], 'down': [], 'out': [], 'flat': 0}
    for code in set(now) | set(prev):
        a, b = now.get(code), prev.get(code)
        wn, wp = (a or {}).get('w'), (b or {}).get('w')
        if wp is None:
            kind, d = 'new', wn
        elif wn is None:
            kind, d = 'out', -wp
        else:
            d = wn - wp
            if d >= th - EPS:
                kind = 'up'
            elif d <= -th + EPS:
                kind = 'down'
            else:
                out['flat'] += 1
                continue
        qn, qp = (a or {}).get('q'), (b or {}).get('q')
        dq = rnd((qn / qp - 1) * 100, 1) if qn is not None and qp else None
        name = (a or b)['n']
        old = b['n'] if a and b and b['n'] and b['n'] != a['n'] else None
        out[kind].append([code, name, rnd(wp), rnd(wn), rnd(d), dq, old, d])
    for k in ('new', 'up', 'down', 'out'):
        out[k].sort(key=lambda r: (-abs(r[7]), -((r[3] if r[3] is not None else r[2]) or 0), r[1] or ''))
        for r in out[k]:
            r.pop()
    return out


# ---------- 조립 ----------
def build(raw, cfg, built_at=None):
    P = cfg['params']
    days, end = raw['days'], raw['end']
    etfs, missing, delisted = {}, [], []
    for code in config_codes(cfg):
        e = raw['etfs'].get(code)
        if e is None:
            missing.append(code)
            continue
        name = e.get('n') or code
        if e.get('delisted') and e['delisted'] <= end:
            delisted.append([code, name, e['delisted']])
            continue
        px, pd, prev, chg, pct = daily(e.get('cl') or [], days)
        mgr, mgr_src = issuer_of(name, e, cfg.get('issuers', {}))
        act, act_src = active_of(name, e)
        x = {'n': name, 'mgr': mgr, 'mgr_src': mgr_src, 'act': act, 'act_src': act_src, 'lv': e.get('lv'),
             'px': px, 'pd': pd, 'prev': prev, 'chg': chg, 'pct': pct,
             'na': None if e.get('na') is None else rnd(e['na'] / 1e8, 0),
             'sp': spark(e.get('cl') or [], days, P['spark_days']),
             'hold_asof': None, 'stale': False, 'n_hold': 0, 'top': [], 'tot': None, 'other': None, 'dup': 0, 'ch': None}
        snaps = raw.get('snap', {}).get(code) or {}
        dates = sorted(snaps)
        if dates:
            base = dates[-1]
            now, other, dup = clean(snaps[base], code)
            x.update({'hold_asof': base, 'stale': (date.fromisoformat(end) - date.fromisoformat(base)).days > P['stale_days'],
                      'n_hold': len(now), 'dup': dup, 'other': rnd(other), 'tot': rnd(sum(v['w'] for v in now.values())),
                      'top': [[c, v['n'], rnd(v['w'])] for c, v in sorted(now.items(), key=lambda kv: (-kv[1]['w'], kv[0]))[:P['top_n']]]})
            if act:
                cal = calendar(days, dates)
                ch = {}
                for k in P['periods']:
                    cd = compare_date(dates, base, k, cal)
                    if cd is None:
                        ch[str(k)] = {'k': k, 'cmp': None}
                        continue
                    prev_h, _, _ = clean(snaps[cd], code)
                    ch[str(k)] = {'k': k, 'cmp': cd, **diff(now, prev_h, P['threshold_pp'])}
                x['ch'] = ch
        etfs[code] = x
    groups = []
    for g in cfg.get('groups', []):
        cs = [c for c in g.get('etfs', []) if c in etfs]
        ho = Counter(etfs[c]['hold_asof'] for c in cs if etfs[c]['hold_asof'])
        groups.append({'id': g['id'], 'name': g['name'], 'etfs': cs, 'hold_asof': ho.most_common(1)[0][0] if ho else None})
    return {'built': built_at or datetime.now().isoformat(timespec='seconds'), 'asof': end, 'params': P,
            'groups': groups, 'etfs': etfs, 'missing': missing, 'delisted': delisted,
            'notes': ['운용사 PDF 날짜 D 의 바스켓은 D 직전 거래일 장 마감 뒤 것',
                      '비중 변화에는 주가만 움직여 생긴 가격효과가 섞인다. 수량 변화(1 CU 당)를 함께 본다',
                      'KBJ 가 PDF 를 받는 운용사의 ETF 만 보유 종목이 나온다']}


# ---------- 받기 ----------
def container_up() -> bool:
    try:
        r = subprocess.run(['docker', 'inspect', '-f', '{{.State.Running}}', CONTAINER], capture_output=True, text=True, timeout=20)
        return r.returncode == 0 and r.stdout.strip() == 'true'
    except (OSError, subprocess.SubprocessError):
        return False


def fetch(n, codes) -> dict:
    script = (ROOT / 'kbj_etf_track.py').read_text(encoding='utf-8')
    r = subprocess.run(['docker', 'exec', '-i', CONTAINER, 'python', '-', str(n), *codes], input=script,
                       capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        raise RuntimeError(f'kbj_etf_track 실패 (종료 {r.returncode}): {r.stderr.strip().splitlines()[-1:]}')
    return json.loads(r.stdout)


def arg(name):
    a = sys.argv
    return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else None


def main() -> int:
    cfg = load_config()
    raw_path = arg('--raw')
    if raw_path:
        raw = json.loads(Path(raw_path).read_text(encoding='utf-8'))
    else:
        if not container_up():
            print(f'KBJ 컨테이너({CONTAINER})가 꺼져 있어 ETF 트래커를 건너뜁니다 (지난 {OUT.name} 그대로)')
            return 4
        n = max(cfg['params']['spark_days'], max(cfg['params']['periods']))
        try:
            raw = fetch(n, config_codes(cfg))
        except (RuntimeError, subprocess.SubprocessError, ValueError) as e:
            print(f'KBJ 에서 받기 실패: {type(e).__name__} {e}')
            return 1
        if arg('--save-raw'):
            Path(arg('--save-raw')).write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
    data = build(raw, cfg)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    na = sum(1 for x in data['etfs'].values() if x['act'])
    print(f"etf_track.json: 가격 {data['asof']}, ETF {len(data['etfs'])}개(액티브 {na}), 그룹 {len(data['groups'])}개"
          + (f", KBJ 에 없는 코드 {', '.join(data['missing'])}" if data['missing'] else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())
