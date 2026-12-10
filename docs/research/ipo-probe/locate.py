"""신고서 원문(XML)에서 목차·표를 잘라 핵심 표 위치를 찾는다 (0단계 시험용)"""
import re, html, sys, json, glob, os
def clean(s): return re.sub(r'\s+',' ',html.unescape(re.sub(r'<[^>]+>',' ',s))).strip()
def sections(t):
    # TITLE 위치로 구간 나누기
    pos=[(m.start(), clean(m.group(1))) for m in re.finditer(r'<TITLE[^>]*>(.*?)</TITLE>',t,re.S)]
    out=[]
    for i,(p,ti) in enumerate(pos):
        e=pos[i+1][0] if i+1<len(pos) else len(t)
        out.append((ti,t[p:e]))
    return out
def tables(chunk):
    res=[]
    for m in re.finditer(r'<TABLE[^>]*>(.*?)</TABLE>',chunk,re.S):
        rows=[]
        for r in re.findall(r'<TR[^>]*>(.*?)</TR>',m.group(1),re.S):
            cells=[clean(c) for c in re.findall(r'<T[DHEU][^>]*>(.*?)</T[DHEU]>',r,re.S)]
            if any(cells): rows.append(cells)
        before=clean(chunk[max(0,m.start()-600):m.start()])[-160:]
        res.append({'rows':rows,'before':before})
    return res
TARGETS={
 '공모가_요약표': lambda txt: ('적용산식' in txt or '평가모형' in txt) and '할인' in txt,
 '유사기업_PER': lambda txt: ('유사기업' in txt or '비교기업' in txt or '유사회사' in txt) and 'PER' in txt and ('배' in txt),
 '추정손익': lambda txt: '추정' in txt and '매출' in txt and ('순이익' in txt or '영업이익' in txt) and re.search(r'20\d\dF|20\d\dE|20\d\d년\s*\(?E|추정',txt) is not None,
 '수요예측_가격분포': lambda txt: '참여건수' in txt and '신청수량' in txt,
 '확약기간별': lambda txt: '확약' in txt and ('미확약' in txt) and ('6개월' in txt or '3개월' in txt or '15일' in txt),
 '유통가능_보호예수': lambda txt: ('유통가능' in txt or '유통 가능' in txt or '매각제한' in txt or '의무보유' in txt) and ('개월' in txt or '년' in txt) and '주식수' in txt.replace(' ',''),
 '자금용도': lambda txt: ('사용목적' in txt.replace(' ','') or '자금용도' in txt.replace(' ','') or '시설자금' in txt) and ('운영자금' in txt or '시설자금' in txt or '연구개발' in txt),
 '청약결과': lambda txt: '청약' in txt and ('경쟁률' in txt) and ('배정' in txt or '청약수량' in txt.replace(' ','')),
 '구주매출': lambda txt: '매출' in txt and ('구주' in txt or '매출인' in txt or '매출주식' in txt.replace(' ','')) and '주식수' in txt.replace(' ',''),
}
def run(path):
    t=open(path,encoding='utf-8',errors='ignore').read()
    secs=sections(t)
    found={}
    for ti,ch in secs:
        for tb in tables(ch):
            txt=' '.join(' '.join(r) for r in tb['rows'])+' '+tb['before']
            for k,f in TARGETS.items():
                if f(txt):
                    found.setdefault(k,[]).append({'sec':ti,'n_rows':len(tb['rows']),'head':tb['rows'][:3],'before':tb['before'][-90:]})
    # 본문 문장에서 기관 경쟁률
    full=clean(t)
    comp=re.findall(r'[^.]{0,80}경쟁률[^.]{0,80}\d[\d,\.]*\s*(?:대|:)\s*1[^.]{0,30}',full)[:3]
    return secs, found, comp
if __name__=='__main__':
    summ={}
    for p in sorted(glob.glob('docs/*.xml')):
        secs,found,comp=run(p)
        name=os.path.basename(p)[:-4]
        summ[name]={k:len(v) for k,v in found.items()}
        print('=====',name,'목차',len(secs))
        for k in TARGETS:
            v=found.get(k,[])
            if not v: print(f'  [{k}] 없음'); continue
            x=v[0]; print(f'  [{k}] {len(v)}개, 첫 위치: {x["sec"][:30]} | 행 {x["n_rows"]} | {str(x["head"][:2])[:230]}')
        for c in comp[:2]: print('  [경쟁률 문장]', c[:220])
    json.dump(summ,open('locate_summary.json','w'),ensure_ascii=False,indent=1)
