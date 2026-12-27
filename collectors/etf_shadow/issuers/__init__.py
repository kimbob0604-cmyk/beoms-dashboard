"""어댑터 등록부. kbj registry.py와 같은 11곳, 같은 순서. TIMEFOLIO 포함."""
from __future__ import annotations
from collections.abc import Callable, Collection
from datetime import date
from typing import Final
from .ace import Ace
from .base import IssuerAdapter, IssuerHttp, today_kst
from .hanaro import Hanaro
from .kiwoom import Kiwoom
from .koact import KoAct
from .kodex import Kodex
from .oneq import OneQ
from .plus import Plus
from .rise import Rise
from .sol import Sol
from .tiger import Tiger
from .timefolio import TimeFolio
__all__=["ADAPTERS","KEYS","build"]
ADAPTERS:Final=(Kodex,Tiger,TimeFolio,Sol,Ace,Hanaro,KoAct,Plus,Rise,Kiwoom,OneQ)
KEYS:Final[tuple[str,...]]=tuple(a.KEY for a in ADAPTERS)
def build(http:IssuerHttp,keys:Collection[str]|None=None,*,today:Callable[[],date]=today_kst)->list[IssuerAdapter]:
    if keys is not None:
        unknown=sorted(set(keys)-set(KEYS))
        if unknown: raise ValueError(f"모르는 운용사 키: {unknown}")
    out=[]
    for cls in ADAPTERS:
        if keys is not None and cls.KEY not in keys: continue
        out.append(Rise(http,today=today) if cls is Rise else cls(http))
    return out
