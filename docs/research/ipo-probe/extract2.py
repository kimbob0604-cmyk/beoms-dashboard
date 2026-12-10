"""0단계 2차: 표 모양에 맞춘 파서로 표본 전부 다시 뽑기"""
import re, glob, os, json
from locate import clean, tables
def n(s):
    m=re.search(r'-?[\d,]+(?:\.\d+)?',s or ''); return float(m.group(0).replace(',','')) if m else None
def price_formula(tbs):
    for tb in tbs:
        rows=tb['rows']
        if not rows or rows[0][0]!='평가방법': continue
        d={'모형':next((r[1] for r in rows if r[0]=='평가모형' and len(r)>1),None)}
        for r in rows:
            j=' | '.join(r)
            if r[0] in ('①','②','③','④','⑤') and len(r)>=3:
                d[r[0]]=f'{r[1]} = {r[2]}'
            if r[0].replace(' ','').startswith('주당평가') and len(r)>1: d['주당평가가액']=r[1]
            if r[0].replace(' ','') in ('공모가산정결과','희망공모가액','희망공모가액밴드') and len(r)>1: d['밴드']=r[1]
        return d
def commit(tbs):
    out=[]
    for tb in tbs:
        rows=tb['rows']
        lab=[r[0].replace(' ','') for r in rows if r]
        if '미확약' in lab and '합계' in lab:
            def q(r): return sum(n(c) or 0 for c in r[2::3] if c not in ('-',''))
            unc=q(next(r for r in rows if r[0].replace(' ','')=='미확약')); tot=q(next(r for r in rows if r[0].replace(' ','')=='합계'))
            per={r[0].replace(' ',''):q(r) for r in rows if r and re.search(r'확약$',r[0].replace(' ','')) and r[0].replace(' ','')!='미확약'}
            out.append({'합계':tot,'확약 비율':round(1-unc/tot,4) if tot else None,'기간별':per})
    return out or None
def bookbuild(tbs):
    for tb in tbs:
        txt=' '.join(' '.join(r) for r in tb['rows'])
        if '참여건수' in txt and '신청수량' in txt:
            for r in tb['rows']:
                if r and r[0].replace(' ','') in ('합계','계','총계'): return {'건수':n(r[1]),'신청수량':n(r[3]) if len(r)>3 else None}
def alloc_inst(t):
    full=clean(t)
    m=re.search(r'기관투자자\s*배정\s*주식수\s*[:：]?\s*([\d,]+)\s*주',full)
    return n(m.group(1)) if m else None
def float_sentence(t):
    full=clean(t)
    m=re.search(r'유통\s*가능\s*(?:물량|주식수?)[^.%]{0,80}?([\d,]{5,})\s*주\s*\(([^)]{0,40}?)([\d\.]+)\s*%',full)
    return {'주식수':n(m.group(1)),'비율%':float(m.group(3)),'문장':m.group(0)[:120]} if m else None
def float_table(tbs):
    for tb in tbs:
        rows=tb['rows']; 
        if len(rows)<4: continue
        head=' '.join(' '.join(r) for r in rows[:2]).replace(' ','')
        body=' '.join(r[0] for r in rows).replace(' ','')
        if ('매각제한' in head or '보호예수' in head or '의무보유' in head or '유통제한' in head or '유통가능' in head) and ('최대주주' in body or '벤처' in body or '우리사주' in body) and '주식수' in head:
            return {'머리':' / '.join(rows[0])[:140],'줄':[r[0][:16] for r in rows[1:12]]}
def estimates(tbs):
    for tb in tbs:
        rows=tb['rows']
        if len(rows)<3: continue
        head=' '.join(rows[0])
        if not re.search(r'20\d\d\s*년?\s*\(?\s*E\s*\)?|20\d\dF',head): continue
        labs={r[0].replace(' ',''):r for r in rows if r}
        want={k:v for k,v in labs.items() if k in ('매출액','영업이익','당기순이익','영업수익')}
        if len(want)>=2:
            return {'머리':[c[:14] for c in rows[0]],**{k:v[1:] for k,v in want.items()}}
def peers(tbs):
    for tb in tbs:
        rows=tb['rows']
        if len(rows)<3: continue
        head=' '.join(rows[0])
        if re.search(r'회사명|기업명|비교기업|유사기업|종목명',head) and re.search(r'PER|EV/EBITDA|PBR|PSR',' '.join(' '.join(r) for r in rows)):
            names=[r[0] for r in rows[1:] if r and len(r)>2 and re.search(r'[가-힣A-Za-z]',r[0]) and not re.search(r'평균|합계|구분|적용|산출|주\)|단위',r[0])]
            if 2<=len(names)<=12: return {'머리':[c[:12] for c in rows[0]][:6],'회사':names}
def use_funds(tbs):
    for tb in tbs:
        rows=tb['rows']
        if rows and rows[0][:2]==['시설자금','영업양수자금']:
            return dict(zip(rows[0], rows[1] if len(rows)>1 else []))
F=dict(공모가식=price_formula,수요예측=bookbuild,확약=commit,유통표=float_table,추정손익=estimates,유사기업=peers,자금=use_funds)
res={}
for p in sorted(glob.glob('docs/*.xml')):
    name=os.path.basename(p)[:-4]; t=open(p,encoding='utf-8',errors='ignore').read(); tbs=tables(t)
    r={k:f(tbs) for k,f in F.items()}; r['유통문장']=float_sentence(t); r['기관배정주식']=alloc_inst(t)
    if r['수요예측'] and r['기관배정주식']: r['기관경쟁률(계산)']=round(r['수요예측']['신청수량']/r['기관배정주식'],1)
    res[name]=r
    print('=====',name)
    for k,v in r.items(): print(f'  {k}: {json.dumps(v,ensure_ascii=False)[:260]}')
json.dump(res,open('extract2_result.json','w'),ensure_ascii=False,indent=1)
