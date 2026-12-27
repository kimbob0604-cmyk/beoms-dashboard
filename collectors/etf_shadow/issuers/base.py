"""운용사 어댑터 공통. 파싱 도우미는 kbj base.py 그대로, HTTP는 http_client.IssuerHttp.
국내 상장 종목 6자리 코드만 남긴다. 현금, 해외 티커, 선물, 채권 코드는 어댑터가 거른다(is_kr_code).
현금 라인은 shadow에도 남기지 않는다. kbj와 같은 처리이며 의도된 차이가 아니다."""
from __future__ import annotations
import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from typing import ClassVar, Final, Literal, Mapping, Protocol
from ..http_client import IssuerError, IssuerHttp, Reply, UA
from ..models import HoldingRow, Quality
__all__=["KRCODE","UA","FundRef","IssuerAdapter","IssuerError","IssuerHttp","Reply","holding",
 "is_kr_code","isin_to_code","parse_num","rows_from_table","source_of","today_kst","unescape_basic","ymd","add_holding","table_cells"]
KRCODE: Final = re.compile(r"[0-9A-Z]{6}")
SOURCE: Final = "ETF_ISSUERS"
KST=timezone(timedelta(hours=9))
@dataclass(frozen=True)
class FundRef:
    """운용사 목록의 펀드 하나 — fund_key 는 운용사 고유 키(PDF 조회에 쓴다)."""

    fund_key: str
    ticker: str | None
    name: str | None


class IssuerAdapter(Protocol):
    KEY: ClassVar[str]
    NAME: ClassVar[str]
    DEPTH: ClassVar[Literal["full", "top10"]]
    HISTORY: ClassVar[bool]  # 과거 기준일 조회가 되는가

    def universe(self) -> list[FundRef]: ...

    def holdings(self, fund_key: str, day: date) -> tuple[dict[str, HoldingRow], date]: ...


# ── 파싱 도우미 (ET collectors.py 그대로) ─────────────────────────────────────────────────


def parse_num(v: object) -> float:
    """'1,234.5' → 1234.5. 읽지 못하면 0.0(ET `_f` — 빈 칸·'-' 를 0 으로)."""
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return 0.0


def is_kr_code(code: str | None) -> bool:
    """국내 상장 종목코드인지. 'ABT US EQUITY' 같은 해외 티커와 현금성 자산(KRD…) 배제."""
    c = (code or "").strip()
    return bool(KRCODE.fullmatch(c)) and any(ch.isdigit() for ch in c) and not c.startswith("KRD")


_TR: Final = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
_CELL: Final = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.S)
_TAG: Final = re.compile(r"<[^>]+>")


def table_cells(html: str) -> list[list[str]]:
    """HTML 표 → 행마다 칸 글자(태그를 지우고 앞뒤 공백을 턴다)."""
    return [[_TAG.sub("", x).strip() for x in _CELL.findall(tr)] for tr in _TR.findall(html)]


def rows_from_table(
    html: str,
    issuer: str,
    col_code: int = 0,
    col_name: int = 1,
    col_qty: int = 2,
    col_val: int = 3,
    col_wt: int = 4,
) -> dict[str, HoldingRow]:
    """표의 국내 종목 행 → {코드: HoldingRow}(ET `_rows_from_table`)."""
    out: dict[str, HoldingRow] = {}
    need = max(col_code, col_name, col_qty, col_val, col_wt)
    for c in table_cells(html):
        if len(c) > need and is_kr_code(c[col_code]):
            out[c[col_code]] = holding(
                issuer, c[col_code], c[col_name], parse_num(c[col_qty]), parse_num(c[col_wt]),
                parse_num(c[col_val]),
            )  # fmt: skip
    return out


# 우선주 ISIN → 단축코드 보정표.
# ISIN 본체 6번째 자리가 우선주 차수(1·2·3)인데 실제 단축코드 끝자리는 5·7·9 다.
#   삼성전자우 KR7005931001 → '005931' 이 아니라 005935
#   현대차우   KR7005381005 → 005385   현대차2우B KR7005382003 → 005387
# 이걸 안 고치면 같은 종목이 소스마다 다른 코드로 잡혀 합쳐지지 않는다.
_PREF: Final[Mapping[str, str]] = {"1": "5", "2": "7", "3": "9"}
_ISIN_KR: Final = re.compile(r"KR7([0-9A-Z]{5})([0-9])[0-9]{3}")


def isin_to_code(isin: str | None) -> str | None:
    """국내 주식·ETF ISIN(KR7…) → 6자리 단축코드. 그 외에는 None."""
    m = _ISIN_KR.fullmatch((isin or "").strip().upper())
    if not m:
        return None
    code = m.group(1) + _PREF.get(m.group(2), m.group(2))
    return code if is_kr_code(code) else None


def ymd(d: object) -> date | None:
    """'2026.08.04'·'20260804'·'2026-08-04' → date. 아니면 None."""
    s = str(d or "").replace(".", "").replace("-", "").strip()
    if len(s) != 8 or not s.isdigit():
        return None
    try:
        return date(int(s[:4]), int(s[4:6]), int(s[6:8]))
    except ValueError:
        return None


def unescape_basic(s: str) -> str:
    """ET `_unesc` — &amp; &lt; &gt; &quot; 만."""
    return s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')


def source_of(issuer: str) -> str:
    return f"{SOURCE}:{issuer}"


def holding(
    issuer: str, code: str, name: str | None, qty: float, wt: float, val: float | None
) -> HoldingRow:
    """어댑터가 만드는 구성종목 행 — source `ETF_ISSUERS:<운용사>`, 품질 ok. 응답에 평가금액이 없는
    운용사는 val=None(0 이 아니다 — 화면에 '0원'으로 나오지 않게)."""
    nm = (name or "").strip() or None
    return HoldingRow(code=code, name=nm, qty=qty, wt=wt, val=val, source=source_of(issuer),
                      quality=Quality.OK)  # fmt: skip


def add_holding(rows: dict[str, HoldingRow], h: HoldingRow) -> None:
    """같은 코드가 또 오면 수량·비중·금액을 합친다(채권형 종목분류코드 중복 — ET ACE 주의 6)."""
    old = rows.get(h.code)
    if old is None:
        rows[h.code] = h
        return
    rows[h.code] = replace(
        old,
        qty=(old.qty or 0.0) + (h.qty or 0.0),
        wt=(old.wt or 0.0) + (h.wt or 0.0),
        val=None if old.val is None and h.val is None else (old.val or 0.0) + (h.val or 0.0),
    )


def today_kst() -> date:
    return datetime.now(KST).date()


