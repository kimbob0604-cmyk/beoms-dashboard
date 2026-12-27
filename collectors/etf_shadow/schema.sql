PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=30000;
CREATE TABLE IF NOT EXISTS schema_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fund(fund_id TEXT PRIMARY KEY,issuer_key TEXT NOT NULL,fund_key TEXT NOT NULL,
 ticker TEXT,name TEXT,theme TEXT,is_active INTEGER NOT NULL DEFAULT 0,depth TEXT NOT NULL DEFAULT 'full',
 is_tracked INTEGER NOT NULL DEFAULT 1,empty_streak INTEGER NOT NULL DEFAULT 0,source TEXT,
 last_basis_date TEXT,last_seen_at TEXT,UNIQUE(issuer_key,fund_key));
CREATE INDEX IF NOT EXISTS idx_fund_ticker ON fund(ticker);
CREATE TABLE IF NOT EXISTS holding(fund_id TEXT NOT NULL,basis_date TEXT NOT NULL,stock_code TEXT NOT NULL,
 stock_name TEXT,quantity REAL,weight_pct REAL,market_value REAL,quality TEXT NOT NULL DEFAULT 'ok',
 source TEXT,received_at TEXT NOT NULL,PRIMARY KEY(fund_id,basis_date,stock_code));
CREATE INDEX IF NOT EXISTS idx_holding_date ON holding(basis_date);
CREATE TABLE IF NOT EXISTS etf_daily(ticker TEXT NOT NULL,trade_date TEXT NOT NULL,source TEXT NOT NULL DEFAULT 'KRX:etp/etf_bydd_trd',
 name TEXT,close_price REAL,nav REAL,listed_shares INTEGER,net_assets INTEGER,trade_value INTEGER,
 trade_volume INTEGER,market_cap INTEGER,base_index TEXT,quality TEXT NOT NULL DEFAULT 'ok',
 received_at TEXT NOT NULL,PRIMARY KEY(ticker,trade_date,source));
CREATE INDEX IF NOT EXISTS idx_etf_daily_date ON etf_daily(trade_date);
CREATE TABLE IF NOT EXISTS meta(ticker TEXT PRIMARY KEY,name TEXT,issuer TEXT,brand TEXT,theme TEXT,
 etf_type TEXT,leverage REAL,base_index TEXT,listed_on TEXT,delisted_on TEXT,source TEXT,updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS split_event(ticker TEXT NOT NULL,effective_date TEXT NOT NULL,ratio REAL NOT NULL,
 detected_by TEXT NOT NULL,note TEXT,source TEXT,PRIMARY KEY(ticker,effective_date));
CREATE TABLE IF NOT EXISTS change_log(run_date TEXT NOT NULL,fund_id TEXT NOT NULL,stock_code TEXT NOT NULL,
 change_type TEXT NOT NULL,name TEXT,asof TEXT NOT NULL DEFAULT '',prev_asof TEXT,gap_days INTEGER,prev_quantity REAL,
 curr_quantity REAL,prev_weight_pct REAL,curr_weight_pct REAL,qty_pct REAL,qty_pct_adj REAL,
 engine_version TEXT NOT NULL,PRIMARY KEY(run_date,fund_id,stock_code,change_type,asof));
CREATE TABLE IF NOT EXISTS ledger_check(ticker TEXT NOT NULL,trade_date TEXT NOT NULL,check_type TEXT NOT NULL,
 domain TEXT,residual REAL,detail TEXT,checked_at TEXT,PRIMARY KEY(ticker,trade_date,check_type));
CREATE TABLE IF NOT EXISTS collect_run(run_id INTEGER PRIMARY KEY,kind TEXT NOT NULL,started_at TEXT NOT NULL,
 finished_at TEXT,status TEXT NOT NULL,basis_date TEXT,detail_json TEXT);
CREATE TABLE IF NOT EXISTS issuer_run(run_id INTEGER NOT NULL,issuer_key TEXT NOT NULL,status TEXT NOT NULL,
 funds_total INTEGER NOT NULL DEFAULT 0,funds_ok INTEGER NOT NULL DEFAULT 0,funds_empty INTEGER NOT NULL DEFAULT 0,
 funds_failed INTEGER NOT NULL DEFAULT 0,error TEXT,PRIMARY KEY(run_id,issuer_key));
CREATE TABLE IF NOT EXISTS http_rate_state(host TEXT PRIMARY KEY,next_available_at REAL NOT NULL,
 interval_seconds REAL NOT NULL,updated_at TEXT NOT NULL);
