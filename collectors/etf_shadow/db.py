from __future__ import annotations
import json, sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from .config import guard_shadow_path
from .models import Change, EtfDay, EtfMeta, EtfType, Fund, HoldingRow, Quality, SplitEvent
KST=timezone(timedelta(hours=9))
def now_kst(): return datetime.now(KST)
class ShadowDb:
    def __init__(self,path):
        self.path=guard_shadow_path(Path(path)); self.path.parent.mkdir(parents=True,exist_ok=True)
        self.con=sqlite3.connect(self.path,timeout=30); self.con.row_factory=sqlite3.Row
        self.con.execute("PRAGMA journal_mode=WAL"); self.con.execute("PRAGMA busy_timeout=30000")
    def init(self):
        self.con.executescript((Path(__file__).parent/"schema.sql").read_text())
        self.con.execute("INSERT INTO schema_meta VALUES('schema_version','1') ON CONFLICT(key) DO NOTHING")
        self.con.commit()
        self._migrate_change_log()
    def _migrate_change_log(self):
        """변동 이력 키에 asof(스냅 기준일)를 넣는다(schema_version 2). 옛 키(run_date, fund_id, stock_code, change_type)로는
        같은 실행일에 한 펀드의 서로 다른 스냅 짝을 함께 둘 수 없어, 늦게 온 PDF 로 다시 돌리면 앞 짝의 이력이 지워졌다."""
        pk=[r["name"] for r in self.con.execute("PRAGMA table_info(change_log)") if r["pk"]]
        if "asof" in pk: return
        ddl=self.con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='change_log'").fetchone()[0]
        new=(ddl.replace("CREATE TABLE change_log","CREATE TABLE change_log_new",1)
                .replace("asof TEXT,","asof TEXT NOT NULL DEFAULT '',",1)
                .replace("PRIMARY KEY(run_date,fund_id,stock_code,change_type)","PRIMARY KEY(run_date,fund_id,stock_code,change_type,asof)",1))
        if new.count("change_type,asof)")!=1: raise RuntimeError("change_log 스키마를 알아보지 못해 옮기지 않았다")
        cols=",".join(r["name"] for r in self.con.execute("PRAGMA table_info(change_log)"))
        before=self.con.execute("SELECT count(*) FROM change_log").fetchone()[0]
        try:
            self.con.execute("BEGIN IMMEDIATE")
            self.con.execute(new)
            self.con.execute(f"INSERT INTO change_log_new({cols}) SELECT {cols.replace('asof','coalesce(asof,\'\')',1)} FROM change_log")
            after=self.con.execute("SELECT count(*) FROM change_log_new").fetchone()[0]
            if after!=before: raise RuntimeError(f"change_log 옮기기 행 수 불일치 {before} -> {after}")
            self.con.execute("DROP TABLE change_log"); self.con.execute("ALTER TABLE change_log_new RENAME TO change_log")
            self.con.execute("INSERT INTO schema_meta VALUES('schema_version','2') ON CONFLICT(key) DO UPDATE SET value='2'")
            self.con.commit()
        except Exception:
            self.con.rollback(); raise
    def close(self): self.con.close()
    # fund와 meta
    def funds(self):
        return {r["fund_id"]:Fund(r["fund_id"],r["issuer_key"],r["fund_key"],r["ticker"],r["name"],r["theme"],
            bool(r["is_active"]),r["depth"],bool(r["is_tracked"]),r["empty_streak"],r["source"] or "")
            for r in self.con.execute("SELECT * FROM fund")}
    def upsert_funds(self,funds):
        ts=now_kst().isoformat()
        self.con.executemany("""INSERT INTO fund VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
          ON CONFLICT(fund_id) DO UPDATE SET ticker=excluded.ticker,name=excluded.name,theme=excluded.theme,
          is_active=excluded.is_active,depth=excluded.depth,is_tracked=excluded.is_tracked,
          empty_streak=excluded.empty_streak,source=excluded.source,last_seen_at=excluded.last_seen_at""",
          [(f.fund_id,f.issuer,f.fund_key,f.ticker,f.name,f.theme,int(f.is_active),f.depth,int(f.track),
            f.empty_streak,f.source,None,ts) for f in funds]); self.con.commit()
    def meta(self):
        out={}
        for r in self.con.execute("SELECT * FROM meta"):
            out[r["ticker"]]=EtfMeta(r["ticker"],r["name"],r["issuer"],r["brand"],r["theme"],
              EtfType(r["etf_type"]) if r["etf_type"] else None,r["leverage"],r["base_index"],
              date.fromisoformat(r["listed_on"]) if r["listed_on"] else None,
              date.fromisoformat(r["delisted_on"]) if r["delisted_on"] else None,r["source"] or "",Quality.OK)
        return out
    def upsert_meta(self,metas):
        ts=now_kst().isoformat()
        self.con.executemany("""INSERT INTO meta VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
          ON CONFLICT(ticker) DO UPDATE SET name=excluded.name,issuer=excluded.issuer,brand=excluded.brand,
          theme=excluded.theme,etf_type=excluded.etf_type,leverage=excluded.leverage,
          base_index=excluded.base_index,listed_on=excluded.listed_on,delisted_on=excluded.delisted_on,
          source=excluded.source,updated_at=excluded.updated_at""",
          [(m.code,m.name,m.issuer,m.brand,m.theme,m.etf_type.value if m.etf_type else None,m.leverage,
            m.base_index,m.listed_on.isoformat() if m.listed_on else None,
            m.delisted_on.isoformat() if m.delisted_on else None,m.source,ts) for m in metas]); self.con.commit()
    # holding
    def put_holdings(self,fund_id,basis,rows):
        ts=now_kst().isoformat()
        self.con.executemany("INSERT OR REPLACE INTO holding VALUES(?,?,?,?,?,?,?,?,?,?)",
          [(fund_id,basis.isoformat(),h.code,h.name,h.qty,h.wt,h.val,h.quality.value,h.source,ts) for h in rows])
        self.con.execute("UPDATE fund SET last_basis_date=? WHERE fund_id=? AND (last_basis_date IS NULL OR last_basis_date<?)",
          (basis.isoformat(),fund_id,basis.isoformat())); self.con.commit(); return len(rows)
    def put_holdings_bulk(self,items):
        """seed 이력 일괄 적재. items는 (fund_id, basis_date, HoldingRow) 목록.
        fund별 last_basis_date를 최대 기준일로 올린다. 재실행 멱등."""
        ts=now_kst().isoformat()
        self.con.executemany("INSERT OR REPLACE INTO holding VALUES(?,?,?,?,?,?,?,?,?,?)",
          [(fid,basis.isoformat(),h.code,h.name,h.qty,h.wt,h.val,h.quality.value,h.source,ts)
           for fid,basis,h in items])
        latest={}
        for fid,basis,_ in items:
            if fid not in latest or basis>latest[fid]: latest[fid]=basis
        self.con.executemany(
          "UPDATE fund SET last_basis_date=? WHERE fund_id=? AND (last_basis_date IS NULL OR last_basis_date<?)",
          [(b.isoformat(),fid,b.isoformat()) for fid,b in latest.items()])
        self.con.commit(); return len(items)
    def holding_dates(self):
        out={}
        for r in self.con.execute("SELECT DISTINCT fund_id,basis_date FROM holding ORDER BY basis_date"):
            out.setdefault(r["fund_id"],[]).append(date.fromisoformat(r["basis_date"]))
        return out
    def holdings(self,fund_id,basis):
        return {r["stock_code"]:HoldingRow(r["stock_code"],r["stock_name"],r["quantity"],r["weight_pct"],
          r["market_value"],r["source"] or "",Quality(r["quality"]))
          for r in self.con.execute("SELECT * FROM holding WHERE fund_id=? AND basis_date=?",(fund_id,basis.isoformat()))}
    def put_changes(self,run_date,changes,engine_version,pairs=None):
        """pairs 가 없으면 그 실행일 이력을 통째로 바꾼다(seed 적재). pairs={(fund_id, asof)} 를 주면 이번에 다시 계산한
        스냅 짝의 행만 바꾸고, 같은 실행일에 다른 기준일로 남아 있던 이력(늦게 온 PDF 의 앞 짝)은 그대로 둔다."""
        if pairs is None:
            self.con.execute("DELETE FROM change_log WHERE run_date=?",(run_date.isoformat(),))
        else:
            self.con.executemany("DELETE FROM change_log WHERE run_date=? AND fund_id=? AND asof=?",
              [(run_date.isoformat(),f,a.isoformat()) for f,a in sorted(pairs)])
        self.con.executemany("INSERT OR REPLACE INTO change_log VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
          [(c.run_date.isoformat(),c.fund_id,c.code,c.kind,c.name,c.asof.isoformat(),c.prev_asof.isoformat(),
            c.gap_days,c.prev_qty,c.cur_qty,c.prev_wt,c.cur_wt,c.qty_pct,c.qty_pct_adj,engine_version) for c in changes])
        self.con.commit(); return len(changes)
    # etf_daily
    def upsert_etf_days(self,days):
        ts=now_kst().isoformat()
        self.con.executemany("INSERT OR REPLACE INTO etf_daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
          [(d.code,d.date.isoformat(),d.source,d.name,d.close,d.nav,d.list_shrs,d.net_asset,d.turnover,
            d.volume,d.mktcap,d.base_index,d.quality.value,ts) for d in days]); self.con.commit(); return len(days)
    def etf_days(self,upto=None,last_n_dates=None):
        q="SELECT * FROM etf_daily"; args=[]
        if upto: q+=" WHERE trade_date<=?"; args.append(upto.isoformat())
        q+=" ORDER BY ticker,trade_date"
        out={}
        for r in self.con.execute(q,args):
            out.setdefault(r["ticker"],[]).append(EtfDay(r["ticker"],date.fromisoformat(r["trade_date"]),r["name"],
              r["close_price"],r["nav"],r["listed_shares"],r["net_assets"],r["trade_value"],r["trade_volume"],
              r["market_cap"],r["base_index"],r["source"],"KRX",Quality(r["quality"])))
        if last_n_dates:
            dates=sorted({d.date for rows in out.values() for d in rows})[-last_n_dates:]
            keep=set(dates); out={k:[d for d in v if d.date in keep] for k,v in out.items()}
        return out
    def split_events(self):
        out={}
        for r in self.con.execute("SELECT * FROM split_event"):
            out.setdefault(r["ticker"],[]).append(SplitEvent(r["ticker"],date.fromisoformat(r["effective_date"]),
              r["ratio"],r["detected_by"],r["note"] or "",r["source"] or "",Quality.OK))
        return out
    def upsert_split(self,ev):
        # 수기 행이 감지 행보다 우선: manual이 있으면 detected로 덮지 않는다
        cur=self.con.execute("SELECT detected_by FROM split_event WHERE ticker=? AND effective_date=?",
          (ev.code,ev.effective_date.isoformat())).fetchone()
        if cur and cur[0]=="manual" and ev.origin!="manual": return False
        self.con.execute("INSERT OR REPLACE INTO split_event VALUES(?,?,?,?,?,?)",
          (ev.code,ev.effective_date.isoformat(),ev.ratio,ev.origin,ev.note,ev.source)); self.con.commit(); return True
    def put_ledger_checks(self,checks):
        self.con.executemany("INSERT OR REPLACE INTO ledger_check VALUES(?,?,?,?,?,?,?)",
          [(c.code,c.trade_date.isoformat(),c.check_id,c.domain,c.residual,json.dumps(dict(c.detail),ensure_ascii=False),
            c.checked_at.isoformat()) for c in checks]); self.con.commit(); return len(checks)
    # run 기록
    def start_run(self,kind,basis=None):
        cur=self.con.execute("INSERT INTO collect_run(kind,started_at,status,basis_date) VALUES(?,?,?,?)",
          (kind,now_kst().isoformat(),"running",basis.isoformat() if basis else None)); self.con.commit(); return cur.lastrowid
    def finish_run(self,run_id,status,detail):
        self.con.execute("UPDATE collect_run SET finished_at=?,status=?,detail_json=? WHERE run_id=?",
          (now_kst().isoformat(),status,json.dumps(detail,ensure_ascii=False,default=str),run_id)); self.con.commit()
    def issuer_run(self,run_id,key,status,total,ok,empty,failed,error=None):
        self.con.execute("INSERT OR REPLACE INTO issuer_run VALUES(?,?,?,?,?,?,?,?)",
          (run_id,key,status,total,ok,empty,failed,error)); self.con.commit()
    def counts(self):
        return {t:self.con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("fund","holding","etf_daily","meta","split_event","change_log","ledger_check")}
