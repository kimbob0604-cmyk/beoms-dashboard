"""IssuerHttp 이식: httpx와 Redis 대신 표준 라이브러리 urllib와 로컬 제한기.
수치와 규칙은 kbj base.py 그대로: 호스트별 1/s(config/limits.yaml), 운용사별 cap(KODEX 0.3, SOL 0.3, KoAct 0.5),
재시도 3회, 백오프 1.5초 배수, 일시 오류 408 425 429 500 502 503 504, 응답 16MiB, 전체 60초."""
from __future__ import annotations
import json as _json, ssl, time, urllib.error, urllib.parse, urllib.request
from dataclasses import dataclass
from typing import Any, Final, Mapping
from .rate_limit import LocalRateLimiter
try:
    from .issuers.ca_extra import CA_EXTRA_PEM
except Exception:
    CA_EXTRA_PEM=""

UA:Final=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
MAX_BYTES:Final=16*1024*1024; TOTAL_S:Final=60.0
RETRY_STATUS:Final=frozenset({408,425,429,500,502,503,504})
RETRIES:Final=3; BACKOFF_S:Final=1.5; SOURCE:Final="ETF_ISSUERS"

class IssuerError(Exception):
    def __init__(self,issuer,status,reason):
        super().__init__(f"{SOURCE}:{issuer} status={status} {reason}")
        self.issuer=issuer; self.status=status; self.reason=reason

@dataclass(frozen=True)
class Reply:
    status:int; body:bytes; encoding:str="utf-8"
    @property
    def text(self): return self.body.decode(self.encoding or "utf-8",errors="replace")

def _ssl():
    ctx=ssl.create_default_context()
    if CA_EXTRA_PEM:
        try: ctx.load_verify_locations(cadata=CA_EXTRA_PEM)
        except Exception: pass
    return ctx

class IssuerHttp:
    def __init__(self, limiter=None, transport=None, sleep=time.sleep, **kw):
        # transport: 테스트용 callable(method,url,params,data,json_body,headers)->(status,body,encoding)
        self.limiter=limiter if limiter is not None else LocalRateLimiter()
        self.transport=transport; self.sleep=sleep
        self.max_bytes=kw.get("max_bytes",MAX_BYTES); self.total_s=kw.get("total_s",TOTAL_S)
        self.retries=kw.get("retries",RETRIES); self.backoff_s=kw.get("backoff_s",BACKOFF_S)
        self._opener=urllib.request.build_opener(urllib.request.ProxyHandler(),urllib.request.HTTPSHandler(context=_ssl()))
    @classmethod
    def local(cls,db_path=None,**kw):
        return cls(LocalRateLimiter(db_path=db_path),**kw)
    def close(self): pass
    def cap_rate(self,host,rate): self.limiter.cap_rate(host,rate)
    def _once(self,method,url,params,data,json_body,headers,total_s,issuer):
        if self.transport is not None:
            return self.transport(method,url,params,data,json_body,headers)
        if params:
            sep="&" if "?" in url else "?"
            url=url+sep+urllib.parse.urlencode(params,doseq=True)
        body=None; hdrs={"User-Agent":UA,"Accept-Language":"ko-KR,ko;q=0.9"}
        hdrs.update(headers or {})
        if json_body is not None:
            body=_json.dumps(json_body).encode(); hdrs.setdefault("Content-Type","application/json")
        elif data is not None:
            body=urllib.parse.urlencode(data,doseq=True).encode()
            hdrs.setdefault("Content-Type","application/x-www-form-urlencoded")
        req=urllib.request.Request(url,data=body,headers=hdrs,method=method)
        try:
            with self._opener.open(req,timeout=total_s) as r:
                raw=r.read(self.max_bytes+1); status=r.status
                enc=r.headers.get_content_charset() or "utf-8"
        except urllib.error.HTTPError as e:
            raw=e.read(self.max_bytes+1); status=e.code
            enc=e.headers.get_content_charset() if e.headers else "utf-8"
        if len(raw)>self.max_bytes:
            raise IssuerError(issuer,status,f"응답이 {self.max_bytes}B 보다 크다")
        return status,raw,enc or "utf-8"
    def request(self,issuer,method,url,*,params=None,data=None,json_body=None,headers=None,
                total_s=None,ok=frozenset({200}),retry_wait_s=None,limit_status=frozenset()):
        host=urllib.parse.urlsplit(url).hostname or ""
        if not host: raise ValueError(f"절대 URL 이어야 한다: {url!r}")
        last=""; status=None; limited=False
        for i in range(self.retries):
            self.limiter.acquire(host)
            try:
                status,body,enc=self._once(method,url,params,data,json_body,headers,total_s or self.total_s,issuer)
            except IssuerError: raise
            except Exception as e:
                status,last,limited=None,f"{type(e).__name__}: {e}",False
            else:
                if status in ok: return Reply(status,body,enc)
                snippet=" ".join(body[:2000].decode(enc or "utf-8",errors="replace").split())[:200]
                last=f"HTTP {status} {snippet}"; limited=status==429 or status in limit_status
                if status not in RETRY_STATUS and not limited:
                    raise IssuerError(issuer,status,f"{host}{urllib.parse.urlsplit(url).path} {last}")
                if limited: self.limiter.on_rate_limited(host)
            if i<self.retries-1:
                wait=retry_wait_s if limited and retry_wait_s is not None else self.backoff_s
                self.sleep(wait*(i+1))
        raise IssuerError(issuer,status,f"{host}{urllib.parse.urlsplit(url).path} 재시도 소진 {last}")
    def text(self,issuer,url,**kw): return self.request(issuer,"GET",url,**kw).text
    def json(self,issuer,url,*,method="GET",retry_non_json=False,allow_404=False,**kw):
        ok=frozenset({200,404}) if allow_404 else frozenset({200})
        tries=self.retries if retry_non_json else 1; last=""
        for i in range(tries):
            rep=self.request(issuer,method,url,ok=ok,**kw)
            if rep.status==404: return None
            try: return _json.loads(rep.text)
            except ValueError: last=rep.text[:200]
            if i<tries-1:
                wait=kw.get("retry_wait_s"); self.sleep((wait if wait is not None else self.backoff_s)*(i+1))
        raise IssuerError(issuer,200,f"200 이지만 JSON 이 아니다 {last}")
