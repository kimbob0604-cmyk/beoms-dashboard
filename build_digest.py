"""
리포트 탭 JSON: public/data/digest/{작성일}.json + dates.json — 그날 나온 증권사 종목 리포트 정리

- stocks   종목별 묶음: 리포트마다 증권사·의견(직전 대비 변경)·목표가(같은 증권사 직전 대비)·상승여력·소제목·요약·키워드
           init  = 이 증권사가 이 종목을 처음 다룸(데이터 범위 안에서) · lone = 최근 90일 이 종목 첫 리포트(소외주)
- kws      그날 리포트들이 많이 쓴 말 (최근 90일 리포트 대비 그날 유난히 많이 나온 말 순)
- sum      건수·종목·증권사 수, 목표가 상향·하향·유지, 의견 상향·하향, 업종 분포

+ data/digest_index.json   날짜별 요약 (건수·목표가 상향/하향·많이 쓴 말·목표가 변화 큰 리포트·많이 다룬 종목)
+ data/digest_weekly.json  주간 핵심: 주(월~일)마다 목표가 변경률(같은 증권사 직전 대비)이 가장 큰 리포트 상향·하향 각 10개 (종목당 한 건, 같은 방향 다른 증권사는 more).
                           종목의 지금 컨센서스 리비전(내년 영업이익 1주·1개월)을 같이 싣는다 (과거 컨센서스 기록은 11/3부터라 순위에는 안 씀)

네이버 수집분에 없는 @DOC_POOL 종목 리포트(build_naver.pool_only)도 출처(src='pool')를 밝혀 일별 보기에 함께 싣는다.
그쪽은 본문이 없어 요약·소제목·키워드는 비우고 제목·증권사·의견·목표가만 싣는다. 날짜는 채널에 올라온 날,
작성일이 다르면 rd 에 적는다. 주간 핵심(목표가 변경 순위)은 네이버 기준으로 둔다.

  python3 build_digest.py      # build_naver.py 뒤
"""

import json
import math
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

import db
import keywords as K
from build_home import latest_json
from build_naver import DATA, market_info, opinion, pool_only, public, report_text, write_json

OUT = DATA / 'digest'
KEEP_DAYS = 30            # 화면에 둘 작성일 수
CORPUS_DAYS = 90          # 키워드 기준이 되는 기간
LONE_DAYS = 90
WEEKS = 5                 # 주간 핵심을 낼 주 수
WEEK_TOP = 10
OP_RANK = {'매도': 0, '중립': 1, '매수': 2}


def summary_of(body, width=200):
    """본문 요약의 앞 두 문장 (width 자 안쪽)"""
    out = ''
    # 마침표 뒤 공백에서 나눈다 (keywords.sentences 는 짧은 문장을 빼므로 요약에는 안 맞음)
    for s in re.split(r'(?<=[.!?])\s+', (body or '').strip()):
        s = s.strip()
        if not s:
            continue
        if out and len(out) + len(s) > width:
            break
        out = f'{out} {s}'.strip()
        if len(out) >= width * 0.6:
            break
    return out[:width + 40]


def history(conn, extra=()):
    """작성일·id 순 전체 리포트 + 같은 증권사 직전 목표가·의견, 첫 리포트 여부.
    extra: 네이버에 없는 @DOC_POOL 리포트(pool_only 행) — 직전 목표가·소외주 판정에 함께 쓴다"""
    rows = sorted([dict(r) for r in conn.execute('SELECT * FROM research ORDER BY date, id')] + list(extra),
                  key=lambda r: (r['date'], r['id']))
    first_day = rows[0]['date'] if rows else None
    last, last_any = {}, {}
    for r in rows:
        key = (r['code'], r['broker'])
        prev = last.get(key)
        r['pg'] = prev and prev['goal']
        r['opn'] = opinion(r['opinion']) or (r['opinion'] if r.get('src') == 'pool' else None)
        r['pop'] = prev and (opinion(prev['opinion']) or (prev['opinion'] if prev.get('src') == 'pool' else None))
        # 데이터가 1년 넘게 쌓인 뒤에만 '첫 커버'로 본다 (증권사가 몇 달 쉬었다 쓰는 일이 흔해서)
        r['init'] = prev is None and first_day is not None and \
            (date.fromisoformat(r['date']) - date.fromisoformat(first_day)).days >= 365
        p_any = last_any.get(r['code'])
        r['lone'] = p_any is not None and (date.fromisoformat(r['date']) - date.fromisoformat(p_any)).days > LONE_DAYS
        if r['goal']:
            last[key] = {'goal': r['goal'], 'opinion': r['opinion']}
        elif prev is None or r['opinion']:
            last[key] = {'goal': prev and prev['goal'], 'opinion': r['opinion'] or (prev and prev['opinion'])}
        last_any[r['code']] = r['date']
    return rows


def day_keywords(docs, df, n_docs, vocab, names, top=15):
    """그날 여러 리포트가 쓴 말: 문서 수 × idf. 종목명·너무 흔한 말은 뺀다"""
    cnt, where = Counter(), defaultdict(set)
    for d in docs:
        for t in set(K.doc_terms(d['text'], vocab)):
            if not K.keep(t) or any(K._in_name(t, n) for n in names):
                continue
            cnt[t] += 1
            where[t].add(d['n'])
    scored = []
    for t, c in cnt.items():
        if c < 2 or len(where[t]) < 2:   # 한 종목 리포트들만 쓴 말은 그 종목 이야기
            continue
        idf = math.log((n_docs + 1) / (df.get(t, 0) + 1)) + 1
        scored.append((t, c * idf, c, sorted(where[t])[:6]))
    scored.sort(key=lambda x: (-x[1], x[0]))
    out, used = [], []
    for t, _, c, ns in scored:
        if any(t in u or u in t for u in used):   # 'HBM'·'HBM4' 같은 겹침은 하나만
            continue
        used.append(t)
        out.append({'kw': t, 'n': c, 'stocks': ns})
        if len(out) >= top:
            break
    return out


def weekly(rows, info):
    """주(월요일 시작)별 목표가 변경률 상위 리포트. 같은 증권사 직전 목표가가 있는 리포트만"""
    growth = latest_json('growth') or {}
    cns = {s['c']: ((s.get('k') or {}).get('y0') or {}).get('op') or {} for s in growth.get('stocks', [])}
    last = date.fromisoformat(rows[-1]['date'])
    start = last - timedelta(days=last.weekday() + 7 * (WEEKS - 1))
    weeks = defaultdict(list)
    for r in rows:
        if r.get('src') == 'pool':   # 주간 목표가 변경 순위는 네이버 기준
            continue
        d = date.fromisoformat(r['date'])
        if d >= start:
            weeks[(d - timedelta(days=d.weekday())).isoformat()].append(r)
    out = []
    for wk in sorted(weeks, reverse=True):
        reps = weeks[wk]
        rated = [r for r in reps if r['goal'] and r['pg'] and r['goal'] != r['pg']]

        def card(r):
            i = info.get(r['code'], {})
            op = cns.get(r['code'], {})
            return {'id': r['id'], 'd': r['date'], 'c': r['code'], 'n': i.get('n') or r['name'], 'mk': i.get('mk'),
                    'w': i.get('w'), 'mc': i.get('mc'), 'p': i.get('p'), 'ch': i.get('ch'),
                    'b': r['broker'], 'op': r['opn'], 'pop': r['pop'] if r['pop'] != r['opn'] else None,
                    'pg': r['pg'], 'g': r['goal'], 'r': round(r['goal'] / r['pg'] - 1, 4), 't': r['title'],
                    'h': json.loads(r['heads'] or '[]')[:2], 's': summary_of(r['body'], 160), 'pdf': r['pdf'],
                    'cw1': op.get('w1'), 'cm1': op.get('m1')}
        def top(side, key):
            """종목마다 변경률이 가장 큰 리포트 하나 (같은 방향 다른 리포트는 'more' 로)"""
            best, others = {}, defaultdict(list)
            for r in sorted((r for r in rated if side(r)), key=key):
                if r['code'] in best:
                    others[r['code']].append(r['broker'])
                else:
                    best[r['code']] = r
            return [(r, others[r['code']]) for r in list(best.values())[:WEEK_TOP]]
        up = top(lambda r: r['goal'] > r['pg'], lambda r: -(r['goal'] / r['pg']))
        dn = top(lambda r: r['goal'] < r['pg'], lambda r: r['goal'] / r['pg'])
        end = (date.fromisoformat(wk) + timedelta(days=6)).isoformat()
        out.append({'week': wk, 'end': end, 'n': len(reps), 'rated': len(rated),
                    'nup': sum(r['goal'] > r['pg'] for r in rated), 'ndn': sum(r['goal'] < r['pg'] for r in rated),
                    'up': [{**card(r), 'more': m} for r, m in up], 'dn': [{**card(r), 'more': m} for r, m in dn]})
    return out


def build(conn):
    latest = conn.execute('SELECT MAX(date) FROM price_daily').fetchone()[0]
    info, _ = market_info(conn, latest)
    # @DOC_POOL 전용 리포트는 최근 400일치만 (직전 목표가 비교용. 그보다 옛것은 네이버 이력이 대부분 덮는다)
    pool_since = (date.fromisoformat(latest) - timedelta(days=400)).isoformat() if latest else '2000-01-01'
    pool_until = max(filter(None, [latest, date.today().isoformat(),
                                   conn.execute('SELECT MAX(date) FROM research').fetchone()[0]]))
    rows = history(conn, pool_only(conn, info, pool_since, pool_until) if pool_until else [])
    if not rows:
        return []
    days = sorted({r['date'] for r in rows}, reverse=True)[:KEEP_DAYS]
    OUT.mkdir(parents=True, exist_ok=True)
    built = datetime.now().isoformat(timespec='seconds')
    info = {c: public(i) for c, i in info.items()}
    # 키워드 기준(어휘·문서 빈도)은 한 번만: 가장 오래된 표시일 90일 전부터 (날마다 다시 만들면 30배 느림)
    since = (date.fromisoformat(days[-1]) - timedelta(days=CORPUS_DAYS)).isoformat()
    corpus = [r for r in rows if r['date'] >= since]
    texts = {r['id']: report_text(r) for r in corpus if r.get('src') != 'pool'}   # 키워드는 본문 있는 네이버만
    vocab = K.build_vocab(texts.values())
    df = K.doc_freq(K.doc_terms(t, vocab) for t in texts.values())
    n_docs = len(texts)
    index = []
    for day in days:
        todays = [r for r in corpus if r['date'] == day]
        by_code = defaultdict(list)
        for r in todays:
            by_code[r['code']].append(r)
        stocks = []
        for code, reps in by_code.items():
            i = info.get(code, {})
            name = i.get('n') or reps[0]['name']
            items = []
            for r in reps:
                op = r['opn']
                item = {
                    'id': r['id'], 'b': r['broker'], 't': r['title'], 'op': op, 'pop': r['pop'] if r['pop'] != op else None,
                    'g': r['goal'], 'pg': r['pg'] if r['pg'] != r['goal'] else None, 'same': bool(r['pg'] and r['pg'] == r['goal']),
                    'p': r['price'], 'h': json.loads(r['heads'] or '[]')[:3], 's': summary_of(r['body']),
                    'kw': K.report_keywords(texts[r['id']], df, n_docs, vocab, name=name)
                          if r.get('src') != 'pool' else [],
                    'init': r['init'], 'pdf': r['pdf'],
                }
                if r.get('src') == 'pool':
                    item['src'] = 'pool'
                    if r.get('rd'):
                        item['rd'] = r['rd']
                items.append(item)
            stocks.append({'c': code, 'n': name, 'mk': i.get('mk'), 'w': i.get('w'), 'mc': i.get('mc'),
                           'p': i.get('p'), 'ch': i.get('ch'), 'lone': any(r['lone'] for r in reps), 'r': items})
        chg = lambda it: abs(it['g'] / it['pg'] - 1) if it['g'] and it['pg'] else 0
        stocks.sort(key=lambda s: (-len(s['r']), -max(chg(x) for x in s['r']), -(s['mc'] or 0)))
        allr = [x for s in stocks for x in s['r']]
        sec = Counter(s['w'] for s in stocks if s['w'])
        summ = {
            'n': len(allr), 'stocks': len(stocks), 'brokers': len({x['b'] for x in allr}),
            'up': sum(1 for x in allr if x['g'] and x['pg'] and x['g'] > x['pg']),
            'dn': sum(1 for x in allr if x['g'] and x['pg'] and x['g'] < x['pg']),
            'keep': sum(1 for x in allr if x['same']),
            'opu': sum(1 for x in allr if x['op'] in OP_RANK and x['pop'] in OP_RANK and OP_RANK[x['op']] > OP_RANK[x['pop']]),
            'opd': sum(1 for x in allr if x['op'] in OP_RANK and x['pop'] in OP_RANK and OP_RANK[x['op']] < OP_RANK[x['pop']]),
            'pool': sum(1 for x in allr if x.get('src') == 'pool'),
            'init': sum(1 for x in allr if x['init']), 'lone': sum(1 for s in stocks if s['lone']),
            'sec': sec.most_common(12),
        }
        docs = [{'n': info.get(r['code'], {}).get('n') or r['name'], 'text': texts[r['id']]}
                for r in todays if r.get('src') != 'pool']
        names = {d['n'] for d in docs}
        kws = day_keywords(docs, df, n_docs, vocab, names)
        write_json(OUT / f'{day}.json', {'date': day, 'built': built, 'sum': summ, 'kws': kws, 'stocks': stocks})
        movers, seen = [], set()   # 목표가 변화 큰 리포트, 종목당 하나
        for s_, x in sorted(((s_, x) for s_ in stocks for x in s_['r'] if x['g'] and x['pg']),
                            key=lambda t: -abs(t[1]['g'] / t[1]['pg'] - 1)):
            if s_['c'] not in seen and len(movers) < 5:
                seen.add(s_['c'])
                movers.append((s_, x))
        index.append({'date': day, **{k: summ[k] for k in ('n', 'stocks', 'brokers', 'up', 'dn', 'keep', 'lone', 'pool')},
                      'kws': [k['kw'] for k in kws[:6]],
                      'movers': [{'c': s_['c'], 'n': s_['n'], 'b': x['b'], 'pg': x['pg'], 'g': x['g'],
                                  'r': round(x['g'] / x['pg'] - 1, 4)} for s_, x in movers],
                      'most': [{'c': s['c'], 'n': s['n'], 'k': len(s['r'])} for s in stocks[:3]]})
    write_json(DATA / 'digest_index.json', {'built': built, 'days': index})
    write_json(DATA / 'digest_weekly.json', {'built': built, 'weeks': weekly(rows, info)})
    (OUT / 'dates.json').write_text(json.dumps(days))
    for p in OUT.glob('20*.json'):
        if p.stem not in days:
            p.unlink()
    return days


def main():
    days = build(db.connect())
    print(f"digest: {len(days)}일 ({days[-1] if days else '-'} ~ {days[0] if days else '-'})")


if __name__ == '__main__':
    main()
