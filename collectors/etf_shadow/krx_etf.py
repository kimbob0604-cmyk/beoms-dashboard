"""KRX etp/etf_bydd_trd 수집. 범스보드 collectors/krx.py 접속 방식 재사용:
BASE https://data-dbg.krx.co.kr/svc/apis, AUTH_KEY 헤더, basDd 파라미터, 재시도 대기 5초와 20초.
필드명은 kbj krx models KrxEtfDaily 별칭 그대로."""
from __future__ import annotations
import json, os, time, urllib.error, urllib.parse, urllib.request
from datetime import date, datetime
from .config import KRX_KEY_ENV
from .engine.types import typed_meta
from .models import EtfDay, EtfMeta, Quality
BASE="https://data-dbg.krx.co.kr/svc/apis"; ENDPOINT="etp/etf_bydd_trd"
SOURCE="KRX:etp/etf_bydd_trd"; RETRY_WAITS=(5,20)

def _num(v):
    s=str(v or "").replace(",","").strip()
    if s in ("","-"): return None
    try: return float(s)
    except ValueError: return None
def _int(v):
    n=_num(v); return None if n is None else int(n)
def _code(v):
    c=str(v or "").strip()
    return c if len(c)==6 else None

def parse_etf_daily(payload,day):
    rows=payload.get("OutBlock_1")
    if rows is None: raise ValueError("OutBlock_1 없음")
    out=[]; bad=0
    for r in rows:
        code=_code(r.get("ISU_SRT_CD") or r.get("ISU_CD"))
        bas=str(r.get("BAS_DD") or "")
        if not code: bad+=1; continue
        d=date(int(bas[:4]),int(bas[4:6]),int(bas[6:8])) if len(bas)==8 and bas.isdigit() else day
        out.append(EtfDay(code,d,r.get("ISU_ABBRV") or r.get("ISU_NM"),_num(r.get("TDD_CLSPRC")),
          _num(r.get("NAV")),_int(r.get("LIST_SHRS")),_int(r.get("INVSTASST_NETASST_TOTAMT")),
          _int(r.get("ACC_TRDVAL")),_int(r.get("ACC_TRDVOL")),_int(r.get("MKTCAP")),
          r.get("IDX_IND_NM") or None,SOURCE,"KRX",Quality.OK))
    return out,bad

def fetch_etf_daily(day,key=None,timeout=30,opener=None):
    key=key or os.environ.get(KRX_KEY_ENV)
    if not key: raise RuntimeError(f"환경 변수 {KRX_KEY_ENV} 없음. 값은 로그에 남기지 않는다")
    url=f"{BASE}/{ENDPOINT}?"+urllib.parse.urlencode({"basDd":day.strftime("%Y%m%d")})
    last=None
    for wait in (*RETRY_WAITS,None):
        try:
            req=urllib.request.Request(url,headers={"AUTH_KEY":key})
            with (opener.open if opener else urllib.request.urlopen)(req,timeout=timeout) as r:
                return parse_etf_daily(json.loads(r.read().decode("utf-8","replace")),day)
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"KRX {ENDPOINT} HTTP {e.code} 키 승인 여부 확인 필요") from None
        except Exception as e:
            last=e
            if wait is None: raise
            time.sleep(wait)
    raise last

NET_ASSET_WAIT="순자산 공표 전"
def net_assets_ready(days):
    """순자산총액이 절반 넘는 행에 들어 있는가. 상장폐지 직전 ETF 처럼 몇 행만 0 인 것은 그대로 받는다."""
    return bool(days) and sum(1 for d in days if d.net_asset)*2>len(days)

def meta_for(days,old):
    """kbj krx_daily _meta 규칙: 이름과 기초지수만 KRX 값, 나머지는 있던 값.
    처음 보는 ETF나 유형이 빈 행만 typed_meta로 분류."""
    out=[]
    for d in days:
        o=old.get(d.code)
        m=EtfMeta(d.code,d.name,None if o is None else o.issuer,None if o is None else o.brand,
          None if o is None else o.theme,None if o is None else o.etf_type,
          None if o is None else o.leverage,d.base_index if d.base_index is not None else (None if o is None else o.base_index),
          None if o is None else o.listed_on,None if o is None else o.delisted_on,SOURCE,Quality.OK)
        out.append(typed_meta(m) if o is None or o.etf_type is None else m)
    return out

def run_daily(db,day,key=None):
    run_id=db.start_run("daily",day)
    try:
        days,bad=fetch_etf_daily(day,key)
        if not days: raise RuntimeError(f"{ENDPOINT} {day} 빈 응답 아직 공표 전이거나 휴장일")
        wrong=[d.code for d in days if d.date!=day]
        if wrong: raise RuntimeError(f"기준일 불일치 {len(wrong)}건 요청일 {day}")
        # KRX 는 가장 최근 거래일의 순자산총액을 다음 영업일 아침까지 0 으로 준다(실측 2026-12-26, 12-27: 12-24 치 1,206행 전부 0).
        # 그대로 저장하면 순유입 계산이 순자산 0 을 전액 환매로 읽는다. 공표 전으로 보고 저장하지 않는다
        if not net_assets_ready(days):
            raise RuntimeError(f"{ENDPOINT} {day} {NET_ASSET_WAIT} (순자산 0 인 행 {sum(1 for d in days if not d.net_asset)}/{len(days)})")
        db.upsert_etf_days(days); db.upsert_meta(meta_for(days,db.meta()))
        detail={"etfs":len(days),"bad_rows":bad,"basis_date":str(day)}
        # 분할 감지와 검산 3 기록
        detail.update(record_flow_checks(db,day))
        db.finish_run(run_id,"success",detail); return 0,detail
    except Exception as e:
        detail={"error":f"{type(e).__name__}: {e}"}; db.finish_run(run_id,"failed",detail); return 1,detail

def record_flow_checks(db,day):
    """kbj record_flow_checks 이식: 검산 3은 LAG_MAX 거래일 전 흐름, 분할 감지는 그날."""
    from .engine.flows import LAG_MAX, c3_checks, window_flows
    from .engine.splits import detect_split
    by_code=db.etf_days(upto=day,last_n_dates=LAG_MAX+2)
    tdays=sorted({d.date for rows in by_code.values() for d in rows})
    if len(tdays)<2 or tdays[-1]!=day: return {"flows":0,"split_detected":0,"c3_failed":0}
    meta=db.meta(); events=db.split_events(); detected=0
    for code,rows in by_code.items():
        rows=sorted(rows,key=lambda d:d.date)
        if len(rows)>=2 and rows[-1].date==day:
            cand=detect_split(rows[-2],rows[-1])
            if cand is not None and db.upsert_split(cand.to_event()): detected+=1
    check_day=tdays[-(LAG_MAX+1)] if len(tdays)>=LAG_MAX+2 else None
    flows=[]
    if check_day is not None:
        for code,rows in by_code.items():
            rows=sorted(rows,key=lambda d:d.date)
            m=meta.get(code)
            flows.extend(window_flows(rows,1,trading_days=tdays,splits=events.get(code,())))
        flows=[f for f in flows if getattr(f,"date",None)==check_day]
    checks=c3_checks(flows,datetime.now().astimezone()) if flows else []
    if checks: db.put_ledger_checks(checks)
    return {"flows":len(flows),"split_detected":detected,"c3_failed":len(checks),"check_day":str(check_day)}
