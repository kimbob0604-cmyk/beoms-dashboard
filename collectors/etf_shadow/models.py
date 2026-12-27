"""kbj core.rows 중 ETF 관련 행 정의 이식(필드 이름과 순서 유지, 검증은 최소)."""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any, Final, Literal, Mapping

class Quality(StrEnum):
    OK="ok"; ESTIMATED="estimated"; STALE="stale"; INVALID="invalid"
def worst_quality(qs):
    order=[Quality.OK,Quality.ESTIMATED,Quality.STALE,Quality.INVALID]
    got=[q for q in qs if q is not None]
    return max(got,key=order.index) if got else None

_ETF_TYPE_LABELS={}
class EtfType(StrEnum):
    KR_INDEX="kr_index"; KR_THEME="kr_theme"; OVERSEAS="overseas"
    LEVERAGED_INVERSE="leveraged_inverse"; BOND_CASH="bond_cash"; COMMODITY="commodity"; OTHER="other"
    @property
    def label(self): return _ETF_TYPE_LABELS[self]
_ETF_TYPE_LABELS.update({EtfType.KR_INDEX:"국내 대표지수",EtfType.KR_THEME:"국내 테마",EtfType.OVERSEAS:"해외주식",
 EtfType.LEVERAGED_INVERSE:"레버리지 인버스",EtfType.BOND_CASH:"채권 현금",EtfType.COMMODITY:"원자재",EtfType.OTHER:"기타"})

@dataclass(frozen=True)
class HoldingRow:
    code:str; name:str|None; qty:float|None; wt:float|None; val:float|None; source:str; quality:Quality=Quality.OK
@dataclass(frozen=True)
class Fund:
    fund_id:str; issuer:str; fund_key:str; ticker:str|None; name:str|None; theme:str|None
    is_active:bool; depth:Literal["full","top10"]; track:bool; empty_streak:int; source:str
@dataclass(frozen=True)
class EtfDay:
    code:str; date:date; name:str|None; close:float|None; nav:float|None; list_shrs:int|None
    net_asset:int|None; turnover:int|None; volume:int|None; mktcap:int|None; base_index:str|None
    source:str; venue:str="KRX"; quality:Quality=Quality.OK
@dataclass(frozen=True)
class EtfMeta:
    code:str; name:str|None; issuer:str|None; brand:str|None; theme:str|None
    etf_type:EtfType|None; leverage:float|None; base_index:str|None
    listed_on:date|None; delisted_on:date|None; source:str; quality:Quality=Quality.OK
    def __post_init__(self):
        if self.etf_type is not None and not isinstance(self.etf_type,EtfType):
            object.__setattr__(self,"etf_type",EtfType(self.etf_type))
@dataclass(frozen=True)
class SplitEvent:
    code:str; effective_date:date; ratio:float; origin:Literal["detected","manual"]; note:str; source:str; quality:Quality=Quality.OK
@dataclass(frozen=True)
class Change:
    run_date:date; fund_id:str; code:str; kind:Literal["NEW","DROP","IN10","OUT10","ADD","CUT"]
    name:str|None; asof:date; prev_asof:date; gap_days:int; prev_qty:float|None; cur_qty:float|None
    prev_wt:float|None; cur_wt:float|None; qty_pct:float|None; qty_pct_adj:float|None
@dataclass(frozen=True)
class LedgerCheck:
    domain:Literal["stock","etf"]; trade_date:date; code:str; check_id:Literal["c1","c2","c3"]
    residual:float|None; checked_at:datetime; detail:Mapping[str,Any]=field(default_factory=dict)

ETF_MAP_PERIODS:Final=("1D","1W","1M","3M")
@dataclass(frozen=True)
class EtfMapCell:
    code:str; name:str|None; etf_type:str|None; theme:str|None; net_asset:int|None
    ret_pct:float|None; period:str; leveraged:bool; new_listing:bool; asof:date; source:str; quality:Quality
