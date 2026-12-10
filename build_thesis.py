"""
논지 추적 JSON: public/data/thesis.json (이 컴퓨터용 — 밴드·메모 포함) · thesis_pub.json (공개판 — 배포 때 thesis.json 으로 올라간다). 계획 docs/memo-roadmap.md S6, 규칙 thesis.py

- 대상: .private/thesis_watch.json 에 적은 종목(설정 — 없으면 이 폴더의 예시 thesis_watch.json) + 공부 리스트 1티어 종목(자동 초안, list.json 이 없으면 설정 종목만)
- 자동 초안 키차트: 내년 영업이익 추정 추이 · 분기 영업이익 전년비 · POR · 연결된 PQC 계열 하나. 밴드는 비운다('밴드 미설정')
- 자료 (모두 읽기만)
  컨센 스냅샷  db/dashboard.db consensus_annual (받은 날마다 한 벌) — 추정 추이·리비전
  이익 성장    public/data/growth/{최근}.json — 결산연도(fy0)·연도별 순이익·영업이익 추정(PER 대 성장률)·1·3개월 변화
  분기 실적    db/history.db fin (DART, 공시일부터 반영) — 없으면 public/data/fund/{코드}.json
  시총         db/history.db hp (일봉, 억원) + 수급 JSON 최근 날 시총
  범스 PQC     ../Beom's PQC/public/data/pqc.json(연결·판정) · series.json(계열 이력)
  범스 컨슈머  ../Beom's Consumer/public/data/consumer.json — 암호 배포 사이트라 숫자를 싣지 않는다(방향·밴드 위치만, lock 표시)
- 공개판: 밴드·메모·논지 글, 밴드 이탈 판정과 밴드 알림을 뺀다 (thesis.public_view)

공부 리스트 빌드(build_list.py) 뒤에 돌린다 — 그때 있는 list.json 의 1티어를 읽는다.

  python3 build_thesis.py
"""

import json
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import thesis as T

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'public' / 'data'
WATCH = ROOT / '.private' / 'thesis_watch.json'      # 내 설정(밴드·논지 글) — 이 저장소는 공개라 .private/(gitignore, 비공개 저장소로 백업)에 둔다
WATCH_EXAMPLE = ROOT / 'thesis_watch.json'           # 형식 예시 (내 설정 파일이 없을 때만 읽는다)
DASH_DB = ROOT / 'db' / 'dashboard.db'
HISTORY_DB = ROOT / 'db' / 'history.db'
SIBLING = {
    'pqc': ROOT.parent / "Beom's PQC" / 'public' / 'data' / 'pqc.json',
    'pqc_series': ROOT.parent / "Beom's PQC" / 'public' / 'data' / 'series.json',
    'consumer': ROOT.parent / "Beom's Consumer" / 'public' / 'data' / 'consumer.json',
}
PUB_LOCK = ('consumer', 'pqc')     # 공개판에서 숫자를 뺄 사이트 (둘 다 암호 배포 — PQC 계열 값·차트도 공개판에는 안 싣는다, 2026-12-08)


def read(p: Path):
    try:
        return json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def latest(folder: str):
    ps = sorted((DATA / folder).glob('20*.json'))
    return read(ps[-1]) if ps else None


def ro(path: Path):
    return sqlite3.connect(f'file:{path}?mode=ro', uri=True)


def _in(codes) -> str:
    return ','.join('?' * len(codes))


# ---------- 자료 읽기 ----------

def load_cons(codes: list) -> dict:
    """{코드: {결산연도: [(받은 날, 영업이익 추정 억원)]}} — 같은 날 결산월이 둘이면 큰 쪽"""
    out = {}
    if not DASH_DB.exists() or not codes:
        return out
    conn = ro(DASH_DB)
    try:
        rows = conn.execute(f'SELECT as_of, code, fy, fy_month, op FROM consensus_annual WHERE is_estimate = 1 AND code IN ({_in(codes)}) '
                            'ORDER BY as_of, fy_month', codes).fetchall()
    finally:
        conn.close()
    tmp = {}
    for as_of, c, fy, _, op in rows:
        tmp.setdefault(c, {}).setdefault(fy, {})[as_of] = op
    for c, ys in tmp.items():
        out[c] = {fy: sorted(v.items()) for fy, v in ys.items()}
    return out


def load_fin(codes: list) -> dict:
    out = {}
    if not HISTORY_DB.exists() or not codes:
        return out
    conn = ro(HISTORY_DB)
    try:
        for c in codes:
            rows = conn.execute('SELECT year, reprt, fs, acc, cur, cur_add, prev, prev_add, rcept FROM fin WHERE code = ?', (c,)).fetchall()
            if rows:
                out[c] = T.quarters_from_fin(rows)
    finally:
        conn.close()
    return out


def quarters(c: str, fin: dict) -> tuple:
    """(분기 목록, 출처) — DART fin 과 펀더 탭 JSON 중 마지막 분기가 더 최근인 쪽 (같으면 fin)"""
    a = fin.get(c) or []
    f = read(DATA / 'fund' / f'{c}.json')
    b = T.quarters_from_fund(f) if f else []
    ka = (a[-1]['y'], a[-1]['q']) if a else (0, 0)
    kb = (b[-1]['y'], b[-1]['q']) if b else (0, 0)
    if not a and not b:
        return [], None
    return (a, 'fin') if ka >= kb else (b, 'fund')


def load_mcap(codes: list, since: str, extra: dict) -> dict:
    """{코드: [(날짜, 시총 억원)]} — hp, 그 뒤 날짜는 price_daily, 마지막으로 수급 JSON 최근 날 (extra: {코드: (날짜, 시총)})"""
    out = {c: {} for c in codes}
    if HISTORY_DB.exists() and codes:
        conn = ro(HISTORY_DB)
        try:
            for d, c, m in conn.execute(f'SELECT date, code, mcap FROM hp WHERE date >= ? AND code IN ({_in(codes)}) AND mcap > 0',
                                        [since] + codes):
                out[c][d] = m
        finally:
            conn.close()
    if DASH_DB.exists() and codes:
        last = max((max(v) for v in out.values() if v), default=since)
        conn = ro(DASH_DB)
        try:
            for d, c, m in conn.execute(f'SELECT date, code, mcap FROM price_daily WHERE date > ? AND code IN ({_in(codes)}) AND mcap > 0',
                                        [last] + codes):
                out[c][d] = m
        finally:
            conn.close()
    for c, (d, m) in extra.items():
        if c in out and m and (not out[c] or d > max(out[c])):
            out[c][d] = m
    return {c: sorted(v.items()) for c, v in out.items()}


def month_known(ym: str) -> str:
    """월 자료가 알려지는 날 ≈ 다음 달 1일 (알림 날짜를 일 단위로 맞추려고)"""
    y, m = int(ym[:4]), int(ym[5:7])
    return f'{y + (m == 12)}-{(m % 12) + 1:02d}-01'


# ---------- 키차트 한 칸 ----------

def eok(v) -> str:
    if v is None:
        return '–'
    return f'{v / 10000:,.1f}조' if abs(v) >= 10000 else f'{v:,.0f}억'


def pct(v, nd=1) -> str:
    return '–' if v is None else f'{v * 100:+.{nd}f}%'


def _band(spec: dict, points: list, last_day: str, nd: int = 4):
    """설정의 band → (밴드 dict 또는 None, 설명)"""
    b = spec.get('band')
    if b == 'auto':
        if not T.KINDS[spec['k']][4]:
            return None, '이력이 짧아 자동 밴드를 만들지 않습니다'
        ab = T.auto_band(points, last_day, nd=nd)
        if not ab:
            return None, f'자동 밴드 관측 부족 (최근 {T.AUTO_YEARS}년 {T.AUTO_MIN_N}개 미만)'
        return ab, f"최근 {T.AUTO_YEARS}년 관측 {ab['n']}개({ab['from']}~{ab['to']})의 25·50·75 분위 — 기계적으로 뽑은 값"
    if isinstance(b, dict) and T.band_ok(b):
        band = {k: float(b[k]) for k in ('bear', 'base', 'bull')}
        band['src'] = 'set'
        return band, b.get('note') or spec.get('band_note') or '설정한 밴드'
    return None, '밴드 미설정'


def make_chart(spec: dict, ctx: dict) -> dict:
    """설정 한 칸 + 종목 자료 → 화면 한 칸 {k, label, unit, x, v, v2, now, text, band, check, …}"""
    k = spec['k']
    if spec.get('err'):
        return {'k': k, 'label': T.KINDS.get(k, (k,))[0], 'err': spec['err']}
    label, unit = T.KINDS[k][0], T.KINDS[k][1]
    ch = {'k': k, 'label': label, 'unit': unit, 'out': spec['out'], 'persist': spec['persist'], 'obs': T.UNIT_OBS[k]}
    if spec.get('memo'):
        ch['memo'] = spec['memo']
    points, nd = [], 4
    fy0 = ctx['fy0']
    today = ctx['today']

    if k == 'op_est':
        y = int(spec.get('year') or fy0 + 1)
        snaps = (ctx['cons'] or {}).get(y) or []
        ch.update(label=f'{str(y)[2:]}E 영업이익 추정', year=y)
        if not snaps:
            ch['nodata'] = '컨센서스 스냅샷 없음'
            return ch
        ch.update(x=[d for d, _ in snaps], v=[v for _, v in snaps], now=snaps[-1][1], now_d=snaps[-1][0])
        g = ctx.get('gop') or {}
        tail = f" · 1개월 {pct(g.get('m1'))} · 3개월 {pct(g.get('m3'))} (FnGuide)" if y == fy0 + 1 and g.get('m1') is not None else ''
        ch['text'] = f"{str(y)[2:]}E 영업이익 컨센 {eok(snaps[-1][1])} ({snaps[-1][0]}){tail}"
        points, nd = snaps, 1

    elif k in ('op_yoy', 'rev_yoy'):
        acc, other = ('op', 'rev') if k == 'op_yoy' else ('rev', 'op')
        ys = ctx['ys'][acc][-T.YOY_QUARTERS:]
        if not [r for r in ys if r['v'] is not None]:
            ch['nodata'] = '분기 실적 없음' if not ys else '전년 같은 분기가 0 이하 — 전년비 없음'
            if ys:
                ch['text'] = f"{ys[-1]['q']} {ys[-1]['note'] or ''}"
            return ch
        om = {r['q']: r['v'] for r in ctx['ys'][other]}
        ch.update(x=[r['q'] for r in ys], v=[r['v'] for r in ys], v2=[om.get(r['q']) for r in ys],
                  v2_label='매출 전년비' if acc == 'op' else '영업이익 전년비', notes=[r['note'] for r in ys])
        last = ys[-1]
        name = '영업이익' if acc == 'op' else '매출'
        ch.update(now=last['v'], now_d=last['q'])
        ch['text'] = (f"{last['q']} {name} {eok(last['cur'])} ÷ 전년 {eok(last['py'])} − 1 = {pct(last['v'], 0)}" if last['v'] is not None
                      else f"{last['q']} {name} {eok(last['cur'])} · {last['note']}")
        points = [(r['d'] or '', r['v']) for r in ys]

    elif k == 'por':
        basis = spec.get('basis', 'fwd')
        mc, ttm = ctx['mc'], ctx['ttm']
        cut = (date.fromisoformat(today) - timedelta(days=365 * T.CHART_YEARS)).isoformat()
        por_t = T.por_series([p for p in mc if p[0] >= cut], ttm) if ttm else []
        y = int(spec.get('year') or fy0 + 1)
        snaps = (ctx['cons'] or {}).get(y) or []
        por_f = T.por_series([p for p in mc if snaps and p[0] >= snaps[0][0]], snaps) if snaps else []
        ch.update(basis=basis, year=y, label='POR (최근 4분기 실적)' if basis == 'ttm' else f'POR ({str(y)[2:]}E 추정)')
        wk = T.weekly(por_t) if por_t else T.weekly(por_f)
        if not wk:
            ch['nodata'] = '시총 또는 영업이익 자료 없음'
            return ch
        fm = dict(por_f)
        ch.update(x=[d for d, _ in wk], v=[v for _, v in wk] if por_t else [None] * len(wk),
                  v2=[fm.get(d) for d, _ in wk], v_label='실적 기준(최근 4분기)', v2_label=f'추정 기준({str(y)[2:]}E)')
        m_now = mc[-1] if mc else None
        main = por_t if basis == 'ttm' else por_f
        if main and main[-1][1] is not None:
            ch.update(now=main[-1][1], now_d=main[-1][0])
        parts = []
        if por_f and m_now:
            op = snaps[-1][1]
            parts.append(f"추정 POR = 시총 {eok(m_now[1])} ÷ {str(y)[2:]}E 영업이익 {eok(op)} = "
                         + (f'{m_now[1] / op:.1f}배' if op and op > 0 else '적자'))
        if ttm and m_now:
            t = T.asof_value(ttm, m_now[0])
            parts.append(f"실적 POR = 시총 {eok(m_now[1])} ÷ 최근 4분기 영업이익 {eok(t)} = " + (f'{m_now[1] / t:.1f}배' if t and t > 0 else '적자'))
        ch['text'] = ' · '.join(parts) or '–'
        points, nd = main, 2

    elif k == 'mcap':
        mc = ctx['mc']
        if not mc:
            ch['nodata'] = '시총 자료 없음'
            return ch
        cut = (date.fromisoformat(today) - timedelta(days=365 * T.CHART_YEARS)).isoformat()
        wk = T.weekly([p for p in mc if p[0] >= cut])
        ch.update(x=[d for d, _ in wk], v=[v for _, v in wk], now=mc[-1][1], now_d=mc[-1][0])
        ch['text'] = f"시총 {eok(mc[-1][1])} ({mc[-1][0]})"
        points, nd = [p for p in mc if p[0] >= cut], 0

    elif k == 'pqc':
        sid = spec['sid']
        meta = (ctx['pqc_meta'] or {}).get(sid) or {}
        hist = (ctx['pqc_hist'] or {}).get(sid) or []
        link = next((l for l in ctx['pqc_links'] if l.get('sid') == sid), {}) if ctx['pqc_links'] else {}
        ch.update(sid=sid, label=meta.get('name') or sid, src_name='범스 PQC')
        if not hist:
            ch['nodata'] = 'PQC 계열 자료 없음'
            return ch
        hs = hist[-T.PQC_MONTHS:]
        ch.update(x=[m for m, _ in hs], v=[v for _, v in hs])
        lv = next(((m, v) for m, v in reversed(hist) if v is not None), None)
        if lv:
            ch.update(now=lv[1], now_d=lv[0])
        bits = [f"3개월 합 전년비 {pct(lv[1], 0) if lv else '–'} ({lv[0] if lv else '–'})"]
        if meta.get('state'):
            bits.append(f"상태 {meta['state']}")
        if link.get('verdict'):
            bits.append(f"판정 {link['verdict']}" + (f" · 노출도 {link['w']:.2f}" if link.get('w') else ''))
        ch['text'] = ' · '.join(bits)
        ch['state'] = meta.get('state')
        points = [(month_known(m), v) for m, v in hist]

    elif k == 'cons':
        fid = spec['fid']
        fl = next((f for f in ctx['cons_flows'] if f.get('id') == fid), None)
        ch.update(fid=fid, lock='consumer', src_name='범스 컨슈머')
        if not fl:
            ch['nodata'] = '컨슈머 수출 묶음 없음'
            return ch
        ch['label'] = f"수출 — {fl.get('label', fid)}"
        ser = T.yoy3_monthly(fl.get('usd') or [], ctx['cons_months'])
        lv = next(((m, v) for m, v in reversed(ser) if v is not None), None)
        if lv:
            ch['now_d'] = lv[0]
            ch['dir'] = '증가' if lv[1] > 0 else '감소' if lv[1] < 0 else '제자리'
        ch['text'] = f"3개월 합 전년비 {ch.get('dir', '–')} ({lv[0] if lv else '–'}) — 숫자는 범스 컨슈머(잠긴 자료)에서"
        points = [(month_known(m), v) for m, v in ser]

    band, note = _band(spec, points, ctx['last_day'], nd)
    ch['band_note'] = note
    if band:
        ch['band'] = band
        ck = T.band_check(points, band, spec['out'], spec['persist'])
        if ck:
            ch['check'] = ck
    if k == 'cons':                                    # 잠긴 자료: 숫자(값·밴드 경계·위치)를 싣지 않는다
        if ch.get('band'):
            ch['band'] = {'src': ch['band'].get('src'), 'hidden': True}
        if ch.get('check'):
            ch['check'] = {x: ch['check'][x] for x in ('zone', 'side', 'run', 'since', 'state', 'counted')}
    return ch


# ---------- 종목 한 줄 ----------

def stock_row(c: str, cfg: dict, lrow: dict, ctx_all: dict) -> dict:
    g = ctx_all['growth'].get(c) or {}
    nm = ctx_all['names'].get(c) or {}
    mc = ctx_all['mcap'].get(c) or []
    row = {'c': c, 'n': (lrow or {}).get('n') or g.get('n') or nm.get('n') or c, 'mk': (lrow or {}).get('mk') or g.get('mk') or nm.get('mk'),
           'w': (lrow or {}).get('w') or g.get('w'), 'mc': mc[-1][1] if mc else (lrow or {}).get('mc') or g.get('mc'),
           'mc_d': mc[-1][0] if mc else None, 'src': 'watch' if cfg else 'auto'}
    if lrow:
        row['tier'] = lrow.get('tier')
        row['auto1'] = lrow.get('auto', lrow.get('tier')) == 1
    fy0 = g.get('fy0') or ctx_all['fy0']
    row['fy0'] = fy0
    if cfg:
        for key in ('thesis', 'wrong_if', 'status', 'base_year', 'memo'):
            if cfg.get(key) not in (None, ''):
                row[key] = cfg[key]

    qs, qsrc = quarters(c, ctx_all['fin'])
    row['qsrc'] = qsrc
    if qs:
        row['last_q'] = T.qlabel(qs[-1]['y'], qs[-1]['q'])
    ys = {'op': T.yoy_series(qs, 'op'), 'rev': T.yoy_series(qs, 'sales')}
    row['accel'] = {k: T.accel(v) for k, v in ys.items()}

    cons = ctx_all['cons'].get(c) or {}
    snaps = cons.get(fy0 + 1) or []
    evs = T.revisions(snaps)
    rv = T.rev_streak(evs, snaps)
    gop = ((g.get('k') or {}).get('y0') or {}).get('op') or {}
    rv.update(fy=str(fy0 + 1)[2:], m1=gop.get('m1'), m3=gop.get('m3'), events=evs[-4:])
    row['rev'] = rv
    row['peg'] = T.peg(g.get('s') or {}, row['mc'], fy0) if g else None

    pco = ctx_all['pqc_co'].get(c) or {}
    links = pco.get('links') or []
    if cfg and cfg.get('charts'):
        specs = [T.chart_spec(x) for x in cfg['charts'][:T.MAX_CHARTS]]
        if len(cfg['charts']) > T.MAX_CHARTS:
            row['warn'] = f"키차트는 {T.MAX_CHARTS}개까지 — 뒤의 {len(cfg['charts']) - T.MAX_CHARTS}개는 뺐습니다"
    else:
        pk = T.pick_pqc_link(links)
        specs = T.default_charts(pk['sid'] if pk else None)
    cflows = next((s.get('flows') for s in ctx_all['consumer'].get('stocks', []) if s.get('c') == c), None) or []
    ctx = {'today': ctx_all['today'], 'last_day': row['mc_d'] or ctx_all['today'], 'fy0': fy0, 'cons': cons, 'gop': gop,
           'ys': ys, 'mc': mc, 'ttm': T.ttm_points(qs, 'op'), 'pqc_meta': ctx_all['pqc_meta'], 'pqc_hist': ctx_all['pqc_hist'],
           'pqc_links': links, 'cons_flows': cflows, 'cons_months': ctx_all['consumer'].get('months') or []}
    row['charts'] = [make_chart(s, ctx) for s in specs]
    return row


def build(today: str = None) -> dict:
    today = today or date.today().isoformat()
    watch = read(WATCH) or read(WATCH_EXAMPLE) or {}
    try:                                   # 옵시디언 종목 노트의 논지·틀린조건·기준연도가 이긴다 (docs/vault-plan.md 2단계)
        import vault
        watch = vault.thesis_overlay(watch)
    except Exception as e:
        print(f'  볼트 논지 읽기 실패: {e}')
    wst = {c: v for c, v in (watch.get('stocks') or {}).items() if not c.startswith('_')}
    lst = read(DATA / 'list.json')
    lrows = {r['c']: r for r in (lst or {}).get('stocks', [])}
    tier1 = [r['c'] for r in (lst or {}).get('stocks', []) if r.get('tier') == 1]
    codes = list(wst) + [c for c in tier1 if c not in wst]

    growth = latest('growth') or {}
    flow = latest('flow') or {}
    names = {c: {'n': n, 'mk': mk} for c, n, mk in read(DATA / 'names.json') or []}
    extra = {s['c']: (flow.get('date'), s.get('mc')) for s in flow.get('stocks', []) if s.get('c') in codes and flow.get('date')}
    since = (date.fromisoformat(today) - timedelta(days=365 * (T.AUTO_YEARS + 1))).isoformat()

    pqc = read(SIBLING['pqc']) or {}
    ser = read(SIBLING['pqc_series']) or {}
    pqc_hist = {sid: v.get('yoy3') or [] for sid, v in (ser.get('series') or {}).items()}
    consumer = read(SIBLING['consumer']) or {}

    ctx_all = {
        'today': today, 'fy0': growth.get('fy0') or date.fromisoformat(today).year,
        'growth': {s['c']: s for s in growth.get('stocks', [])}, 'names': names,
        'cons': load_cons(codes), 'fin': load_fin(codes), 'mcap': load_mcap(codes, since, extra),
        'pqc_co': {co['code']: co for co in pqc.get('companies', [])}, 'pqc_meta': pqc.get('series') or {}, 'pqc_hist': pqc_hist,
        'consumer': consumer,
    }
    stocks = [stock_row(c, wst.get(c), lrows.get(c), ctx_all) for c in codes]
    alerts = sorted((a for s in stocks for a in T.alerts_for(s, today)), key=lambda a: (a['d'], a['c']), reverse=True)

    def cnt(f):
        return sum(1 for s in stocks if f(s))
    counts = {
        'stocks': len(stocks), 'watch': cnt(lambda s: s['src'] == 'watch'), 'auto': cnt(lambda s: s['src'] == 'auto'),
        'op_up': cnt(lambda s: (s['accel'].get('op') or {}).get('st') == '가속'),
        'op_dn': cnt(lambda s: (s['accel'].get('op') or {}).get('st') == '둔화'),
        'op_na': cnt(lambda s: not s['accel'].get('op')),
        'rev_up2': cnt(lambda s: (s['rev'].get('st') or '').endswith('상향')),
        'rev_dn2': cnt(lambda s: (s['rev'].get('st') or '').endswith('하향')),
        'peg_flag': cnt(lambda s: (s.get('peg') or {}).get('flag')),
        'peg_n': cnt(lambda s: (s.get('peg') or {}).get('mult') is not None),
        'band_set': sum(1 for s in stocks for ch in s['charts'] if ch.get('band')),
        'band_out': sum(1 for s in stocks for ch in s['charts'] if (ch.get('check') or {}).get('state') in ('down', 'up')),
        'alerts': len(alerts),
    }
    cons_days = sorted({d for v in ctx_all['cons'].values() for ys in v.values() for d, _ in ys})
    mc_last = max((v[-1][0] for v in ctx_all['mcap'].values() if v), default=None)
    return {
        'date': mc_last or today, 'built': datetime.now().isoformat(timespec='seconds'), 'today': today,
        'rules': {'max_charts': T.MAX_CHARTS, 'accel_pp': T.ACCEL_PP, 'rev_step': T.REV_STEP, 'rev_streak': T.REV_STREAK,
                  'peg_x': T.PEG_X, 'auto_years': T.AUTO_YEARS, 'auto_min_n': T.AUTO_MIN_N, 'alert_days': T.ALERT_DAYS,
                  'yoy_quarters': T.YOY_QUARTERS, 'pqc_months': T.PQC_MONTHS, 'chart_years': T.CHART_YEARS,
                  'kinds': {k: {'label': v[0], 'unit': v[1], 'out': v[2], 'persist': v[3], 'auto': v[4], 'obs': T.UNIT_OBS[k]}
                            for k, v in T.KINDS.items()}},
        'src': {'list': (lst or {}).get('date'), 'growth': growth.get('cns_date') or growth.get('date'),
                'cons': [cons_days[0], cons_days[-1], len(cons_days)] if cons_days else None, 'mcap': mc_last,
                'pqc': (pqc.get('asof') or '')[:10] or None, 'consumer': consumer.get('date'), 'watch': len(wst)},
        'counts': counts,
        'alerts': alerts,
        'stocks': stocks,
    }


def lock_public(data: dict) -> dict:
    """공개판: thesis.public_view + 잠긴 사이트(PUB_LOCK) 칸은 글·방향도 빼고 '잠긴 자료' 표시만"""
    out = T.public_view(data)
    for s in out['stocks']:
        for ch in s['charts']:
            site = ch.get('lock') or ('pqc' if ch.get('k') == 'pqc' else None)
            if site in PUB_LOCK:
                for k in ('dir', 'text', 'now_d', 'now', 'x', 'v', 'state', 'band_note'):
                    ch.pop(k, None)
                ch['lock'] = site
                ch['text'] = f"잠긴 자료 — {ch.get('src_name', '')}에서 봅니다"
    return out


def main() -> int:
    data = build()
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / 'thesis.json').write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    (DATA / 'thesis_pub.json').write_text(json.dumps(lock_public(data), ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    c = data['counts']
    print(f"논지 추적 {data['date']}: {c['stocks']}종목 (설정 {c['watch']} · 자동 초안 {c['auto']})")
    print(f"  영업이익 전년비 가속 {c['op_up']} · 둔화 {c['op_dn']} · 판정 없음 {c['op_na']}")
    print(f"  리비전 {T.REV_STREAK}회 연속 상향 {c['rev_up2']} · 하향 {c['rev_dn2']}")
    print(f"  PER > 성장률×{T.PEG_X} {c['peg_flag']} / 배수 있는 {c['peg_n']}종목")
    print(f"  밴드 {c['band_set']}칸 · 이탈 {c['band_out']}칸 · 알림 {c['alerts']}건")
    for a in data['alerts'][:8]:
        print(f"    {a['d']} {a['c']} {a['t']}")
    try:                                   # 옵시디언 볼트 종목 노트 자동 칸 (docs/vault-plan.md) — 볼트가 없거나 실패해도 논지 추적은 성공
        import vault
        if vault.VAULT.exists():
            vault.build()
    except Exception as e:
        print(f'  볼트 갱신 실패: {e}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
