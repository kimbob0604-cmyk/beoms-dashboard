"""로컬 호스트별 예약 방식 제한기. Redis scoped 리미터(rate 1.0/s, config/limits.yaml etf_issuers) 대체.
상태는 SQLite http_rate_state에 남겨 프로세스 재시작 뒤에도 간격을 이어받는다."""
from __future__ import annotations
import random, sqlite3, threading, time
from datetime import datetime, timezone

class LocalRateLimiter:
    def __init__(self, db_path=None, rate=1.0, jitter=0.2, clock=time.time, sleep=time.sleep):
        self.db_path=str(db_path) if db_path else None
        self.rate=rate; self.jitter=jitter; self.clock=clock; self.sleep=sleep
        self._caps={}; self._next={}; self._lock=threading.Lock(); self._penalty={}
    def cap_rate(self,host,rate):
        if rate<=0: raise ValueError("rate 는 0 보다 커야 한다")
        with self._lock: self._caps[host]=min(rate,self.rate) if host not in self._caps else min(self._caps[host],rate)
    def _interval(self,host): return 1.0/self._caps.get(host,self.rate)
    def acquire(self,host):
        interval=self._interval(host); now=self.clock()
        with self._lock:
            if self.db_path:
                con=sqlite3.connect(self.db_path,timeout=30)
                try:
                    con.execute("PRAGMA busy_timeout=30000")
                    con.execute("CREATE TABLE IF NOT EXISTS http_rate_state(host TEXT PRIMARY KEY,next_available_at REAL NOT NULL,interval_seconds REAL NOT NULL,updated_at TEXT NOT NULL)")
                    con.execute("BEGIN IMMEDIATE")
                    row=con.execute("SELECT next_available_at FROM http_rate_state WHERE host=?",(host,)).fetchone()
                    nxt=max(now,row[0] if row else 0.0,self._penalty.get(host,0.0))
                    con.execute("INSERT INTO http_rate_state VALUES(?,?,?,?) ON CONFLICT(host) DO UPDATE SET next_available_at=excluded.next_available_at,interval_seconds=excluded.interval_seconds,updated_at=excluded.updated_at",
                        (host,nxt+interval,interval,datetime.now(timezone.utc).isoformat()))
                    con.commit()
                finally: con.close()
            else:
                nxt=max(now,self._next.get(host,0.0),self._penalty.get(host,0.0))
                self._next[host]=nxt+interval
        wait=nxt-now
        if wait>0: self.sleep(wait+random.uniform(0,interval*self.jitter))
        return nxt
    def on_rate_limited(self,host,retry_after=None):
        # kbj Redis 리미터 감속 재현: 최소 2배 간격만큼 밀고, Retry-After가 있으면 그만큼
        delay=retry_after if retry_after else self._interval(host)*2
        with self._lock: self._penalty[host]=max(self._penalty.get(host,0.0),self.clock()+delay)
