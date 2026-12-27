"""kbj seed 적재. fund와 meta에 더해 holding, etf_daily, split_event, change_log 이력을 적재한다.

입력 두 가지:
1. 단일 JSON 파일 {"fund":[...],"meta":[...]} 기존 형식. holding, etf_daily,
   split_event, change_log 배열 키가 있으면 함께 적재한다.
2. seed 내보내기 폴더. manifest.json과 표별 JSONL(fund.jsonl, meta.jsonl,
   holding.jsonl, etf_daily.jsonl, split_event.jsonl, change_log.jsonl)을 읽는다.
   fund_meta.json만 있고 JSONL이 없으면 그 파일의 fund와 meta를 쓴다.

모든 행을 먼저 파싱하고 검증한 뒤에 쓴다. 검증 실패 시 아무것도 적재하지 않는다.
재실행은 멱등이다. split_event는 detected를 먼저, manual을 나중에 넣어
수기 행 우선 규칙(db.upsert_split)을 파일 순서와 무관하게 지킨다.
change_log는 run_date 단위로 기존 행을 교체한다(db.put_changes 에 pairs 를 주지 않는 seed 규칙).
게시 경로 차단은 ShadowDb 생성 시 guard_shadow_path가 그대로 맡는다.
"""
from __future__ import annotations
import hashlib, json
from datetime import date
from pathlib import Path
from .models import Change, EtfDay, EtfMeta, EtfType, Fund, HoldingRow, Quality, SplitEvent

TABLES = ("fund", "meta", "holding", "etf_daily", "split_event", "change_log")
CHUNK = 5000

def _date(v, field):
    if v is None or v == "":
        return None
    s = str(v).strip()
    try:
        if len(s) == 8 and s.isdigit():
            return date(int(s[:4]), int(s[4:6]), int(s[6:8]))
        return date.fromisoformat(s[:10])
    except ValueError:
        raise ValueError(f"{field} 날짜 형식 오류: {v!r}")

def _req_date(v, field):
    d = _date(v, field)
    if d is None:
        raise ValueError(f"{field} 필수 날짜 없음")
    return d

def _num(v, field, cast=float):
    if v is None or v == "":
        return None
    try:
        return cast(v)
    except (TypeError, ValueError):
        raise ValueError(f"{field} 숫자 형식 오류: {v!r}")

def _bool(v, default=False):
    if v is None:
        return default
    if isinstance(v, str):
        return v.strip().lower() in ("true", "t", "1", "yes", "y")
    return bool(v)

def _quality(v):
    if v is None or v == "":
        return Quality.OK
    try:
        return Quality(str(v).strip().lower())
    except ValueError:
        raise ValueError(f"quality 값 오류: {v!r}")

def _req(v, field):
    if v is None or v == "":
        raise ValueError(f"{field} 필수 값 없음")
    return v

def parse_fund(r):
    return Fund(str(_req(r.get("fund_id"), "fund.fund_id")),
                str(_req(r.get("issuer"), "fund.issuer")),
                str(_req(r.get("fund_key"), "fund.fund_key")),
                r.get("ticker"), r.get("name"), r.get("theme"),
                _bool(r.get("is_active")), r.get("depth") or "full",
                _bool(r.get("track"), True), int(_num(r.get("empty_streak"), "fund.empty_streak") or 0),
                r.get("source") or "")

def parse_meta(r):
    return EtfMeta(str(_req(r.get("code"), "meta.code")), r.get("name"), r.get("issuer"),
                   r.get("brand"), r.get("theme"),
                   EtfType(r["etf_type"]) if r.get("etf_type") else None,
                   _num(r.get("leverage"), "meta.leverage"), r.get("base_index"),
                   _date(r.get("listed_on"), "meta.listed_on"),
                   _date(r.get("delisted_on"), "meta.delisted_on"),
                   r.get("source") or "seed", _quality(r.get("quality")))

def parse_holding(r):
    """(fund_id, basis_date, HoldingRow) 반환."""
    return (str(_req(r.get("fund_id"), "holding.fund_id")),
            _req_date(r.get("basis_date"), "holding.basis_date"),
            HoldingRow(str(_req(r.get("code"), "holding.code")), r.get("name"),
                       _num(r.get("qty"), "holding.qty"), _num(r.get("wt"), "holding.wt"),
                       _num(r.get("val"), "holding.val"), r.get("source") or "seed",
                       _quality(r.get("quality"))))

def parse_etf_day(r):
    return EtfDay(str(_req(r.get("code"), "etf_daily.code")),
                  _req_date(r.get("date"), "etf_daily.date"), r.get("name"),
                  _num(r.get("close"), "etf_daily.close"), _num(r.get("nav"), "etf_daily.nav"),
                  _num(r.get("list_shrs"), "etf_daily.list_shrs", int),
                  _num(r.get("net_asset"), "etf_daily.net_asset", int),
                  _num(r.get("turnover"), "etf_daily.turnover", int),
                  _num(r.get("volume"), "etf_daily.volume", int),
                  _num(r.get("mktcap"), "etf_daily.mktcap", int),
                  r.get("base_index"), r.get("source") or "seed",
                  r.get("venue") or "KRX", _quality(r.get("quality")))

def parse_split(r):
    origin = r.get("origin") or r.get("detected_by") or "detected"
    if origin not in ("detected", "manual"):
        raise ValueError(f"split_event.origin 값 오류: {origin!r}")
    ratio = _num(_req(r.get("ratio"), "split_event.ratio"), "split_event.ratio")
    if ratio <= 0:
        raise ValueError("split_event.ratio는 0보다 커야 한다")
    return SplitEvent(str(_req(r.get("code"), "split_event.code")),
                      _req_date(r.get("effective_date"), "split_event.effective_date"),
                      ratio, origin, r.get("note") or "", r.get("source") or "seed",
                      _quality(r.get("quality")))

def parse_change(r):
    kind = str(_req(r.get("kind"), "change_log.kind"))
    if kind not in ("NEW", "DROP", "IN10", "OUT10", "ADD", "CUT"):
        raise ValueError(f"change_log.kind 값 오류: {kind!r}")
    return Change(_req_date(r.get("run_date"), "change_log.run_date"),
                  str(_req(r.get("fund_id"), "change_log.fund_id")),
                  str(_req(r.get("code"), "change_log.code")), kind, r.get("name"),
                  _req_date(r.get("asof"), "change_log.asof"),
                  _req_date(r.get("prev_asof"), "change_log.prev_asof"),
                  int(_num(r.get("gap_days"), "change_log.gap_days") or 0),
                  _num(r.get("prev_qty"), "change_log.prev_qty"),
                  _num(r.get("cur_qty"), "change_log.cur_qty"),
                  _num(r.get("prev_wt"), "change_log.prev_wt"),
                  _num(r.get("cur_wt"), "change_log.cur_wt"),
                  _num(r.get("qty_pct"), "change_log.qty_pct"),
                  _num(r.get("qty_pct_adj"), "change_log.qty_pct_adj"))

PARSERS = {"fund": parse_fund, "meta": parse_meta, "holding": parse_holding,
           "etf_daily": parse_etf_day, "split_event": parse_split, "change_log": parse_change}

def _read_jsonl(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise ValueError(f"{path.name} {i}행 JSON 오류: {e}")
    return rows

def read_seed_source(path):
    """(표별 원본 행 dict, 출처 해시, 출처 이름) 반환. 쓰기는 하지 않는다."""
    p = Path(path)
    if p.is_dir():
        raw = {t: [] for t in TABLES}
        found = []
        for t in TABLES:
            f = p / f"{t}.jsonl"
            if f.exists():
                raw[t] = _read_jsonl(f)
                found.append(f.name)
        if not found:
            combined = p / "fund_meta.json"
            if not combined.exists():
                raise ValueError(f"seed 폴더에 JSONL도 fund_meta.json도 없음: {p}")
            data = json.loads(combined.read_bytes())
            for t in TABLES:
                raw[t] = data.get(t, []) or []
            found.append(combined.name)
        manifest = p / "manifest.json"
        if manifest.exists():
            digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
            found.append(manifest.name)
        else:
            h = hashlib.sha256()
            for name in sorted(found):
                h.update((p / name).read_bytes())
            digest = h.hexdigest()
        return raw, digest, p.name
    raw_bytes = p.read_bytes()
    data = json.loads(raw_bytes)
    if not isinstance(data, dict):
        raise ValueError("seed JSON 최상위는 객체여야 한다")
    raw = {t: data.get(t, []) or [] for t in TABLES}
    return raw, hashlib.sha256(raw_bytes).hexdigest(), p.name

def _range(dates):
    ds = sorted(d for d in dates if d is not None)
    return [ds[0].isoformat(), ds[-1].isoformat()] if ds else None

def load_seed(db, path):
    """seed 적재 후 detail dict 반환. 검증 실패 시 ValueError, 부분 적재 없음."""
    raw, digest, source_name = read_seed_source(path)
    parsed = {}
    for t in TABLES:
        rows = []
        for i, r in enumerate(raw[t]):
            if not isinstance(r, dict):
                raise ValueError(f"{t} {i}행이 객체가 아님")
            try:
                rows.append(PARSERS[t](r))
            except ValueError as e:
                raise ValueError(f"{t} {i}행: {e}")
        parsed[t] = rows

    run_id = db.start_run("seed")
    try:
        funds, metas = parsed["fund"], parsed["meta"]
        db.upsert_funds(funds)
        db.upsert_meta(metas)
        holding_rows = db.put_holdings_bulk(parsed["holding"])
        days = parsed["etf_daily"]
        for i in range(0, len(days), CHUNK):
            db.upsert_etf_days(days[i:i + CHUNK])
        split_applied = split_skipped = 0
        for ev in sorted(parsed["split_event"], key=lambda e: e.origin != "manual"):
            if db.upsert_split(ev):
                split_applied += 1
            else:
                split_skipped += 1
        by_run = {}
        for c in parsed["change_log"]:
            by_run.setdefault(c.run_date, []).append(c)
        change_rows = 0
        for run_date in sorted(by_run):
            change_rows += db.put_changes(run_date, by_run[run_date], "seed")

        counts = {"fund": len(funds), "meta": len(metas), "holding": holding_rows,
                  "etf_daily": len(days), "split_event": len(parsed["split_event"]),
                  "change_log": change_rows}
        ranges = {"holding_basis_date": _range(d for _, d, _ in parsed["holding"]),
                  "etf_daily_date": _range(d.date for d in days),
                  "split_event_effective_date": _range(e.effective_date for e in parsed["split_event"]),
                  "change_log_run_date": _range(c.run_date for c in parsed["change_log"])}
        meta_kv = {"seed_sha256": digest, "seed_source": source_name}
        for t in TABLES:
            meta_kv[f"seed_{t}_rows"] = str(counts[t])
        for k, v in ranges.items():
            if v:
                meta_kv[f"seed_{k}_range"] = f"{v[0]}..{v[1]}"
        for k, v in meta_kv.items():
            db.con.execute("INSERT INTO schema_meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
        db.con.commit()
        by = {}
        for f in funds:
            by[f.issuer] = by.get(f.issuer, 0) + 1
        detail = {"fund_rows": len(funds), "meta_rows": len(metas), "by_issuer": by,
                  "sha256": digest, "source": source_name,
                  "tracked": sum(1 for f in funds if f.track),
                  "no_ticker": sum(1 for f in funds if not f.ticker),
                  "holding_rows": holding_rows, "etf_daily_rows": len(days),
                  "split_event_rows": len(parsed["split_event"]),
                  "split_applied": split_applied, "split_skipped_manual_priority": split_skipped,
                  "change_log_rows": change_rows, "ranges": ranges,
                  "db_counts": db.counts()}
        db.finish_run(run_id, "success", detail)
        return detail
    except Exception as e:
        db.finish_run(run_id, "failed", {"error": str(e)})
        raise
