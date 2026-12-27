"""구성종목 수집 오케스트레이션. kbj etf_holdings.py의 collect_issuer, _fund_rows, _streaks,
fill_plan, accept 규칙을 그대로 옮기고 저장만 ShadowDb로 바꾼다."""
from __future__ import annotations
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from .config import (DOWN_AFTER, EMPTY_LIMIT, ENGINE_VERSION, FAIL_SHARE_MAX, FILL_DAYS,
                     HOLDINGS_CFG, MAX_ISSUER_WORKERS, PARTIAL_SHARE, WHOLE_EMPTY_MIN)
from .engine.holdings import analyze, fund_pairs
from .engine.types import classify, domestic_leveraged, is_active, typed_meta
from .issuers.base import FundRef, source_of
from .models import EtfMeta, EtfType, Fund, HoldingRow
TRACKED_TYPES=frozenset({EtfType.KR_INDEX,EtfType.KR_THEME})
DOWN_REASON="운용사 응답 없음 앞 펀드 오류가 이어져 부르지 않았다"
EMPTY_UNIVERSE="목록이 0건 사이트 모양이 바뀌었을 수 있다(저장된 추적 펀드로 받는다)"
WHOLE_EMPTY_REASON="추적 펀드 전부 빈 응답 운용사 장애나 응답 모양 변경으로 본다(빈 연속에 세지 않는다)"

@dataclass
class IssuerRun:
    key:str; name:str=""
    funds:dict[str,Fund]=field(default_factory=dict)
    snaps:list=field(default_factory=list); empty:set=field(default_factory=set)
    errors:dict=field(default_factory=dict); universe_error:str|None=None
    skipped:int=0; down_skipped:int=0; fills:list=field(default_factory=list); fill_errors:int=0
    @property
    def attempted(self): return len(self.snaps)+len(self.empty)+len(self.errors)
    @property
    def partial(self):
        n=self.attempted; return not self.failed and n>0 and len(self.errors)>PARTIAL_SHARE*n
    @property
    def whole_empty(self): return not self.snaps and len(self.empty)>=WHOLE_EMPTY_MIN
    @property
    def failed(self):
        if self.whole_empty: return True
        if self.universe_error is not None and not self.snaps and not self.empty: return True
        return self.attempted>0 and not self.snaps and not self.empty

def accept(name,base_index):
    t=None
    from .engine.types import etf_type
    t=etf_type(name,base_index)
    if t is EtfType.LEVERAGED_INVERSE and domestic_leveraged(name,base_index):
        theme=classify(base_index or "")
        return None if theme is None else (theme,is_active(name))
    if t not in TRACKED_TYPES: return None
    theme=classify(name)
    return None if theme is None else (theme,is_active(name))

def _fund_rows(adapter,refs,meta,old):
    out={}; skipped=0
    for ref in refs:
        fid=f"{adapter.KEY}:{ref.fund_key}"; m=meta.get(ref.ticker or "")
        name=((m.name if m else None) or ref.name or "").strip(); prev=old.get(fid)
        a=accept(name,None if m is None else m.base_index) if name else None
        if a is None:
            skipped+=1
            if prev is not None and prev.track: out[fid]=replace(prev,track=False)
            continue
        theme,active=a
        out[fid]=Fund(fid,adapter.KEY,ref.fund_key,ref.ticker,name,theme,active,adapter.DEPTH,
                      True if prev is None else prev.track,0 if prev is None else prev.empty_streak,
                      source_of(adapter.KEY))
    return out,skipped

def collect_issuer(adapter,day,meta,old_funds,fill=None,limit_funds=None):
    res=IssuerRun(adapter.KEY,str(getattr(adapter,"NAME","") or adapter.KEY))
    mine={k:f for k,f in old_funds.items() if f.issuer==adapter.KEY}
    try: refs=adapter.universe()
    except Exception as e:
        res.universe_error=f"{type(e).__name__}: {e}"; res.funds=dict(mine)
    else:
        if refs: res.funds,res.skipped=_fund_rows(adapter,refs,meta,mine)
        else: res.universe_error=EMPTY_UNIVERSE; res.funds=dict(mine)
    streak=0; tried=0
    for fid in sorted(res.funds):
        f=res.funds[fid]
        if not f.track: continue
        if limit_funds is not None and tried>=limit_funds: break
        tried+=1
        if streak>=DOWN_AFTER:
            res.errors[fid]=DOWN_REASON; res.down_skipped+=1; continue
        try: rows,real=adapter.holdings(f.fund_key,day)
        except Exception as e:
            res.errors[fid]=f"{type(e).__name__}: {e}"; streak+=1; continue
        streak=0
        if real>day:
            res.errors[fid]=f"기준일 {real} 이 요청일 {day} 보다 뒤 받지 않았다"; continue
        if not rows: res.empty.add(fid); continue
        res.snaps.append((fid,real,list(rows.values())))
    if fill and getattr(adapter,"HISTORY",False) and streak<DOWN_AFTER and limit_funds is None:
        _fill_gaps(adapter,res,fill)
    return res

def _fill_gaps(adapter,res,fill):
    streak=0
    for fid in sorted(fill):
        f=res.funds.get(fid)
        if f is None or not f.track: continue
        for d in fill[fid]:
            if streak>=DOWN_AFTER: return
            try: rows,real=adapter.holdings(f.fund_key,d)
            except Exception: res.fill_errors+=1; streak+=1; continue
            streak=0
            if real==d and rows: res.fills.append((fid,real,list(rows.values())))

def _streaks(res,limit=EMPTY_LIMIT,count_empty=True):
    """count_empty=False 면 빈 응답을 연속 횟수에 세지 않는다(같은 날 두 번째 실행부터. 하루에 여러 번 돌려도
    빈 연속은 하루 한 번만 늘어야 kbj 의 하루 한 번 실행과 같은 뜻이 된다)."""
    if res.whole_empty or not count_empty:
        got={fid for fid,_,_ in res.snaps}
        return [replace(res.funds[f],empty_streak=0) if f in got and not res.whole_empty else res.funds[f] for f in sorted(res.funds)],0
    got={fid for fid,_,_ in res.snaps}; out=[]; dropped=0
    for fid in sorted(res.funds):
        f=res.funds[fid]
        if fid in got: f=replace(f,empty_streak=0)
        elif fid in res.empty:
            n=f.empty_streak+1; off=f.track and n>=limit; dropped+=int(off)
            f=replace(f,empty_streak=n,track=f.track and not off)
        out.append(f)
    return out,dropped

def recent_weekdays(day,n):
    """거래일 달력 대체: 평일 기준. 휴장일은 빈 응답이나 기준일 불일치로 걸러진다.
    범스보드 거래일 달력 연결은 맥북 반영 단계에서 교체 지점이다."""
    out=[]; d=day
    while len(out)<n:
        d-=timedelta(days=1)
        if d.weekday()<5: out.append(d)
    return out

def fill_plan(have,funds,days):
    out={}
    for fid,f in funds.items():
        got=have.get(fid)
        if not f.track or not got: continue
        first,seen=min(got),set(got)
        miss=[d for d in days if d>=first and d not in seen]
        if miss: out[fid]=miss
    return out

def classify_meta(db):
    meta=db.meta(); changed=[t for m in meta.values() if (t:=typed_meta(m))!=m]
    if changed:
        db.upsert_meta(changed); meta={**meta,**{m.code:m for m in changed}}
    return meta,len(changed)

def analyze_changes(db,run_date,funds,etf_codes,pairs_out=None):
    """pairs_out(집합)을 주면 분석한 스냅 짝 (fund_id, asof) 를 담는다. put_changes 가 그 짝의 행만 바꿔 쓴다."""
    cfg=HOLDINGS_CFG; out=[]
    for pair in fund_pairs(db.holding_dates(),cfg["max_gap_days"]):
        f=funds.get(pair.fund_id)
        if f is None: continue
        if pairs_out is not None: pairs_out.add((pair.fund_id,pair.asof))
        out.extend(analyze(pair,db.holdings(pair.fund_id,pair.asof),db.holdings(pair.fund_id,pair.prev_asof),
            run_date=run_date,depth=f.depth,etf_codes=etf_codes,qty_floor=cfg["qty_floor"],
            action_pp=cfg["action_pp"],min_base=cfg["min_base_for_cu"]))
    return out

def run_collect(db,adapters,day,limit_funds=None,count_empty=True):
    """종료 코드: 0 전부 성공, 3 부분 성공, 1 절반 초과 통째 실패."""
    run_id=db.start_run("holdings",day)
    meta,n_typed=classify_meta(db); old=db.funds()
    fill=fill_plan(db.holding_dates(),old,recent_weekdays(day,FILL_DAYS))
    jobs=[lambda a=a: collect_issuer(a,day,meta,old,fill,limit_funds) for a in adapters]
    if len(jobs)>1 and limit_funds is None:
        with ThreadPoolExecutor(max_workers=min(MAX_ISSUER_WORKERS,len(jobs))) as ex:
            results=list(ex.map(lambda j:j(),jobs))
    else: results=[j() for j in jobs]
    detail={"meta_typed":n_typed,"issuers":{}}; failed=[]; partial=[]; rows=0
    for res in results:
        funds,dropped=_streaks(res,count_empty=count_empty); db.upsert_funds(funds)
        for fid,asof,hs in [*res.snaps,*res.fills]: rows+=db.put_holdings(fid,asof,hs)
        status="failed" if res.failed else ("partial" if res.partial or res.errors or res.universe_error else "success")
        db.issuer_run(run_id,res.key,status,sum(1 for f in funds if f.track),len(res.snaps),
                      len(res.empty),len(res.errors),res.universe_error)
        detail["issuers"][res.key]={"tracked":sum(1 for f in funds if f.track),"snapshots":len(res.snaps),
          "basis_dates":sorted({str(a) for _,a,_ in res.snaps}),"empty":len(res.empty),
          "errors":dict(list(sorted(res.errors.items()))[:8]),"dropped":dropped,"skipped":res.skipped,
          "down_skipped":res.down_skipped,"filled":len(res.fills),"fill_errors":res.fill_errors,
          "universe_error":res.universe_error,"status":status}
        if res.failed: failed.append(res.key)
        elif status!="success": partial.append(res.key)
    pairs=set(); changes=analyze_changes(db,day,db.funds(),set(meta),pairs)
    db.put_changes(day,changes,ENGINE_VERSION,pairs); detail["changes"]=len(changes); detail["rows"]=rows
    detail["failed_issuers"]=failed; detail["partial_issuers"]=partial
    if failed and len(failed)>FAIL_SHARE_MAX*len(results): code,status=1,"failed"
    elif failed or partial: code,status=3,"partial"
    else: code,status=0,"success"
    db.finish_run(run_id,status,detail)
    return code,detail
