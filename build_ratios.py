"""
db/dart_fs.db(원본 줄) + ratios.py(계산) → public/data/ratios.json (이익·컨센 탭 '재무비율' 보기와 종목 창이 읽는다)

  python3 build_ratios.py

원본(DB)과 계산값(JSON)은 따로 둔다. JSON 에는 산식 버전과 배지 기준을 함께 적는다. 종료 코드 0 정상, 4 원본이 아직 없음
"""
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import collect_dart_fs as F
import ratios as R

ROOT = Path(__file__).resolve().parent
OUT = ROOT / 'public' / 'data' / 'ratios.json'
KEYS = ('roe', 'op_margin', 'debt_ratio', 'current_ratio', 'eps', 'ccc', 'dso', 'dio', 'dpo', 'gross_margin')


def load(c: sqlite3.Connection, code: str) -> tuple:
    """→ ({'CFS': {(year, reprt): extract()}, 'OFS': {...}}, {fs: 통화})"""
    raw, cur = {}, {}
    for year, reprt, fs, sj, aid, nm, v, va, ccy in c.execute(
            'SELECT year, reprt, fs, sj, account_id, account_nm, cur, cur_add, currency FROM fs_line WHERE code=? ORDER BY year, reprt, fs, sj, ord', (code,)):
        raw.setdefault((fs, year, reprt), []).append({'sj': sj, 'account_id': aid, 'account_nm': nm, 'cur': v, 'cur_add': va})
        cur[fs] = ccy
    out = {'CFS': {}, 'OFS': {}}
    for (fs, year, reprt), lines in raw.items():
        out[fs][(year, reprt)] = R.extract(lines)
    return out, cur


def rnd(k, v):
    return None if v is None else round(v) if k == 'eps' else round(v, 4)


def build(c: sqlite3.Connection, stocks: list) -> dict:
    """stocks = growth.json 의 [{c, n, w, mc(억), p(원)}]"""
    rows = {}
    for s in stocks:
        data, ccy = load(c, s['c'])
        r = R.company(data, financial=s.get('w') in R.FINANCIAL)
        if not r:
            continue
        eps = r['m'].get('eps')
        if eps and abs(eps) >= 100 and s.get('mc') and s.get('p'):          # 시총(억) ÷ 주가 = 지금 상장 주식 수
            ni = R.ttm(R.quarterize(data[r['fs']]), r['q'], 'ni_parent')
            if ni and not .5 <= (ni / eps) / (s['mc'] * 1e8 / s['p']) <= 1.5:
                r['m']['eps'] = r['prev']['eps'] = None
                r['nm']['eps'] = '지금 상장 주식 수와 크게 다름(분할·병합·증자)'
        money = ccy.get(r['fs'], 'KRW')
        if money != 'KRW':                                    # EPS 는 원화 재무제표만 (환산하지 않는다)
            r['m']['eps'] = r['prev']['eps'] = None
            r['nm']['eps'] = f'{money} 재무제표 — 원화 아님'
        rows[s['c']] = {'q': r['q'], 'fs': r['fs'], **({'ccy': money} if money != 'KRW' else {}),
                        'm': {k: rnd(k, r['m'].get(k)) for k in KEYS}, 'prev': {k: rnd(k, r['prev'].get(k)) for k in KEYS},
                        'nm': {k: v for k, v in r['nm'].items() if k in KEYS}, **({'wide': r['wide']} if r['wide'] else {}), 'flags': r['flags']}
    return {'built_at': datetime.now().isoformat(timespec='seconds'), 'version': R.FORMULA_VERSION, 'thresholds': R.THRESHOLDS,
            'universe': len(stocks), 'rows': rows}


def main() -> int:
    if not F.DB.exists():
        print('재무제표 원본(db/dart_fs.db)이 아직 없음 — 건너뜀')
        return 4
    files = sorted((ROOT / 'public' / 'data' / 'growth').glob('2*.json'))
    if not files:
        print('이익·컨센 데이터가 없음 — 건너뜀')
        return 4
    c = sqlite3.connect(f'file:{F.DB}?mode=ro', uri=True)
    d = build(c, json.loads(files[-1].read_text(encoding='utf-8'))['stocks'])
    if not d['rows']:
        print('계산할 종목이 없음 — 직전 결과 유지')
        return 4
    tmp = OUT.with_suffix('.tmp')
    tmp.write_text(json.dumps(d, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    tmp.replace(OUT)
    print(f"ratios.json: {len(d['rows'])}/{d['universe']}종목 · 배지 {sum(len(x['flags']) for x in d['rows'].values())}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
