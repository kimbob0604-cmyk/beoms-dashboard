"""진입점. 하위 명령 init, seed, collect-holdings, collect-daily, build-shadow, status.
launchd 등록은 하지 않는다. 수동 실행 전용."""
from __future__ import annotations
import argparse, json, sys
from datetime import date, timedelta
from pathlib import Path
from .config import DB_PATH, OUT_DIR
from .db import ShadowDb
from .export_shadow import build_shadow
from .holdings_collect import run_collect
from .http_client import IssuerHttp
from .issuers import build
from .krx_etf import run_daily
from .stock_turnover import load_turnover_json, load_turnover_sqlite

def _db(args):
    db=ShadowDb(args.db); db.init(); return db

def seed(db,path):
    """kbj seed 적재. 단일 JSON {"fund":[...],"meta":[...]} 기존 형식과
    seed 내보내기 폴더(manifest와 표별 JSONL)를 모두 받는다. holding, etf_daily,
    split_event, change_log 이력이 있으면 함께 적재한다. 상세는 seed_load 참조."""
    from .seed_load import load_seed
    try:
        return 0,load_seed(db,path)
    except (ValueError,KeyError,json.JSONDecodeError) as e:
        return 2,{"error":f"seed 적재 중단: {e}"}

def main(argv=None):
    ap=argparse.ArgumentParser(prog="etf_shadow")
    ap.add_argument("--db",default=str(DB_PATH)); ap.add_argument("--out",default=str(OUT_DIR))
    sub=ap.add_subparsers(dest="cmd",required=True)
    sub.add_parser("init"); sub.add_parser("status")
    b=sub.add_parser("build-shadow")
    b.add_argument("--stock-turnover-json")
    b.add_argument("--market-db")
    b.add_argument("--market-db-trd-val-unit",choices=("eok","won"))
    s=sub.add_parser("seed"); s.add_argument("--from",dest="src",required=True)
    h=sub.add_parser("collect-holdings"); h.add_argument("--issuer"); h.add_argument("--limit-funds",type=int)
    h.add_argument("--date")
    d=sub.add_parser("collect-daily"); d.add_argument("--date")
    args=ap.parse_args(argv); db=_db(args)
    try:
        if args.cmd=="init": print(json.dumps({"db":str(db.path),"counts":db.counts()},ensure_ascii=False)); return 0
        if args.cmd=="status": print(json.dumps(db.counts(),ensure_ascii=False)); return 0
        if args.cmd=="seed":
            code,detail=seed(db,args.src)
        elif args.cmd=="collect-holdings":
            day=date.fromisoformat(args.date) if args.date else date.today()-timedelta(days=1)
            http=IssuerHttp.local(db_path=db.path)
            adapters=build(http,[args.issuer] if args.issuer else None)
            code,detail=run_collect(db,adapters,day,args.limit_funds)
        elif args.cmd=="collect-daily":
            day=date.fromisoformat(args.date) if args.date else date.today()-timedelta(days=1)
            code,detail=run_daily(db,day)
        else:
            turnover=None; source=None
            if args.stock_turnover_json and args.market_db:
                print(json.dumps({"error":"stock-turnover-json과 market-db는 함께 쓸 수 없음"},ensure_ascii=False)); return 2
            if args.stock_turnover_json:
                turnover,source=load_turnover_json(args.stock_turnover_json)
            elif args.market_db:
                if not args.market_db_trd_val_unit:
                    print(json.dumps({"error":"market-db 사용 시 trd_val 단위 eok 또는 won 명시 필요"},ensure_ascii=False)); return 2
                turnover,source=load_turnover_sqlite(args.market_db,args.market_db_trd_val_unit)
            code,detail=build_shadow(db,args.out,stock_turnover=turnover,stock_turnover_source=source)
        print(json.dumps(detail,ensure_ascii=False,default=str)); return code
    finally: db.close()
if __name__=="__main__": sys.exit(main())
