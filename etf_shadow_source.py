"""
shadow 저장소(db/etf_shadow.db)에서 종목별 ETF 수급을 계산한다.

KBJ 컨테이너를 내린 뒤(2026-12-26) build_etf_flow.py 와 build_etf_by_stock.py 가 컨테이너 보조 스크립트 세 개
(kbj_etf_days.py, kbj_etf_periods.py, kbj_etf_by_stock.py) 대신 이 파일을 부른다. 내는 모양은 그 스크립트들과 같다.

계산은 KBJ 읽기 함수(kbj/services/api/readers/etf.py 의 etf_stock_flows)를 그대로 옮겼다.
- 구간: 기준일 이하 마지막 (기간 + 1) 거래일의 ETF 일별 행. 흐름은 엔진 이식본(window_flows, period_totals).
- 구성 비중: 펀드마다 기준일 이하 마지막 운용사 PDF (그날 기준, 최신 PDF 가 아니다).
- 종목 거르기: 구간 거래일에 범스보드 시세(price_daily)에 있는 코드만 종목으로 본다(현금, 선물, 다른 ETF 행 제외).
- pct(inflow_pct) = 순유입 몫 ÷ 종목 구간 거래대금 합 × 100, tp(turnover_pct) = ETF 거래대금 몫 ÷ 같은 분모 × 100.
  둘 다 퍼센트 단위다. KBJ 원본 _ratio 정의와 같다.
- holdings_asof = 집계에 쓴 ETF 들의 PDF 기준일 가운데 가장 옛 날(min). KBJ 원본 정의와 같다.
- 순자산이 아직 공표되지 않은 날(KRX 가 0 으로 준 날)은 없는 날로 본다. ready_dates 참고.

종목 거래대금은 범스보드 dashboard.db 의 price_daily.trd_val(억) 이다. KBJ 가 쓰던 KRX 값과 원 단위까지 같다
(2026-12-18 SK하이닉스 4,646,053,874,000원으로 대조).

저장소는 읽기 전용으로 연다. 쓰는 것은 collect_etf_shadow.py 와 collectors/etf_shadow 쪽이다.
"""

import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from collectors.etf_shadow.engine.flows import period_totals, window_flows
from collectors.etf_shadow.engine.stock_flows import EtfSide, aggregate, coverage
from collectors.etf_shadow.models import EtfDay, Quality, SplitEvent

ROOT = Path(__file__).resolve().parent
SHADOW_DB = ROOT / 'db' / 'etf_shadow.db'
MARKET_DB = ROOT / 'db' / 'dashboard.db'
KST = timezone(timedelta(hours=9))
STALE_DAYS = 7          # 그날보다 이만큼 오래된 PDF 를 쓴 ETF 는 '비중 오래됨' (kbj_etf_days.py 와 같다)
SNAP_BACK = 14          # 기간 첫날에 PDF 가 없는 ETF 를 위해 이만큼(달력일) 앞 스냅까지 싣는다 (kbj_etf_by_stock.py 와 같다)
PERIODS = (1, 5, 20)
SORTS = ('in', 'out', 'pct')
NOTES = [
    'ETF 기간 값 × 구성종목 비중(운용사 PDF). 순유입 몫은 설정과 환매로 생긴 바스켓 매매 추정, '
    '거래대금 몫은 ETF 장내 거래의 노출분',
    '선물, 스왑, 현금, 다른 ETF 행은 넣지 않는다',
]


class NoData(Exception):
    """그날 ETF 일별 행이나 구성종목이 없다"""


def ready_dates(con) -> list:
    """ETF 일별이 쓸 수 있게 들어온 날(오름차순). 순자산총액이 절반 넘는 행에 있어야 한다.

    KRX 는 가장 최근 거래일의 순자산을 다음 영업일 아침까지 0 으로 준다. 그런 날을 쓰면 순유입 계산이 순자산 0 을
    전액 환매로 읽어 전 종목이 큰 유출로 나온다(2026-12-24 치로 실제 겪음). 그런 날은 아직 없는 날로 본다."""
    return [r[0] for r in con.execute('SELECT trade_date FROM etf_daily GROUP BY trade_date '
                                      'HAVING sum(net_assets > 0) * 2 > count(*) ORDER BY trade_date')]


def _ro(path: Path):
    con = sqlite3.connect(f'{path.resolve().as_uri()}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    return con


def _won(v):
    return None if v is None else round(v)


def _ratio(a, b):
    return None if a is None or not b else a / b * 100


def _sum_known(values):
    total, seen = 0, False
    for v in values:
        if v is not None:
            total += v
            seen = True
    return total if seen else None


class Source:
    """shadow 저장소와 범스보드 시세를 한 번 열어 여러 날, 여러 구간을 계산한다"""

    def __init__(self, shadow_db: Path = SHADOW_DB, market_db: Path = MARKET_DB):
        self.con = _ro(shadow_db)
        self.mkt = _ro(market_db) if Path(market_db).exists() else None
        self._dates = [date.fromisoformat(d) for d in ready_dates(self.con)]
        self._meta = {r['ticker']: (r['name'], date.fromisoformat(r['delisted_on']) if r['delisted_on'] else None, r['leverage'])
                      for r in self.con.execute('SELECT ticker, name, delisted_on, leverage FROM meta')}
        self._splits = {}
        for r in self.con.execute('SELECT * FROM split_event'):
            self._splits.setdefault(r['ticker'], []).append(
                SplitEvent(r['ticker'], date.fromisoformat(r['effective_date']), r['ratio'], r['detected_by'],
                           r['note'] or '', r['source'] or '', Quality.OK))
        self._tickers = {r['fund_id']: r['ticker'] for r in
                         self.con.execute("SELECT fund_id, ticker FROM fund WHERE ticker IS NOT NULL AND ticker <> ''")}

    def close(self):
        self.con.close()
        if self.mkt is not None:
            self.mkt.close()

    # ---------- 저장소 읽기 ----------
    def last_day(self, upto: date | None = None):
        """upto 이하 마지막 ETF 일별 기준일. 없으면 None"""
        ds = [d for d in self._dates if upto is None or d <= upto]
        return ds[-1] if ds else None

    def etf_days(self, end: date, n: int) -> dict:
        """{ETF: [일별 행]} — end 이하 마지막 n 거래일. 같은 (ETF, 날짜)에 원천이 둘이면 늦게 받은 행"""
        ds = [d for d in self._dates if d <= end][-n:]
        if not ds:
            return {}
        best, ok = {}, {d.isoformat() for d in ds}
        for r in self.con.execute('SELECT * FROM etf_daily WHERE trade_date BETWEEN ? AND ? ORDER BY ticker, trade_date, received_at',
                                  (ds[0].isoformat(), end.isoformat())):
            if r['trade_date'] in ok:
                best[(r['ticker'], r['trade_date'])] = r
        out = {}
        for (code, d), r in sorted(best.items()):
            out.setdefault(code, []).append(
                EtfDay(code, date.fromisoformat(d), r['name'], r['close_price'], r['nav'], r['listed_shares'],
                       r['net_assets'], r['trade_value'], r['trade_volume'], r['market_cap'], r['base_index'],
                       r['source'], 'KRX', Quality(r['quality'])))
        return out

    def latest_holdings(self, asof: date) -> dict:
        """{ETF: (PDF 기준일, {종목: (이름, 비중 %)})} — 상장 코드가 있는 펀드마다 asof 이하 마지막 스냅"""
        out = {}
        for r in self.con.execute(
                'SELECT h.fund_id, h.basis_date, h.stock_code, h.stock_name, h.weight_pct FROM holding h '
                'JOIN (SELECT fund_id, max(basis_date) AS basis_date FROM holding WHERE basis_date <= ? GROUP BY fund_id) l '
                'ON l.fund_id = h.fund_id AND l.basis_date = h.basis_date', (asof.isoformat(),)):
            t = self._tickers.get(r['fund_id'])
            if not t:
                continue
            _, held = out.setdefault(t, (date.fromisoformat(r['basis_date']), {}))
            held[r['stock_code']] = (r['stock_name'], r['weight_pct'])
        return out

    def stock_snapshot(self, win) -> tuple:
        """구간 거래일의 종목 (코드 집합, 이름, 거래대금 합 원). 시세가 없는 날은 건너뛴다"""
        stocks, names, turn = set(), {}, {}
        if self.mkt is None or not win:
            return stocks, names, turn
        qs = ','.join('?' * len(win))
        for r in self.mkt.execute(f'SELECT date, code, name, trd_val FROM price_daily WHERE date IN ({qs}) ORDER BY date',
                                  [d.isoformat() for d in win]):
            c = r['code']
            stocks.add(c)
            if r['name']:
                names[c] = r['name']
            if r['trd_val'] is not None:
                turn[c] = turn.get(c, 0) + round(r['trd_val'] * 1e8)
        return stocks, names, turn

    # ---------- 계산 (KBJ etf_stock_flows 와 같은 순서) ----------
    def stock_flows(self, upto: date, period: int) -> dict:
        end = self.last_day(upto)
        if end is None:
            raise NoData('ETF 일별 행 없음')
        days = self.etf_days(end, period + 1)
        tds = sorted({d.date for rows in days.values() for d in rows})
        win = tds[-period:]
        if not win:
            raise NoData('ETF 일별 행 없음')
        start = win[0]
        flows = []
        for code, rows in sorted(days.items()):
            m = self._meta.get(code)
            flows += window_flows(rows, period, trading_days=tds, splits=self._splits.get(code, ()),
                                  delisted_on=None if m is None else m[1])
        totals = period_totals(flows)
        sides = {}
        for code, rows in days.items():
            p = totals.get(code)
            m = self._meta.get(code)
            sides[code] = EtfSide(
                code=code,
                name=(m[0] if m is not None else None) or (rows[-1].name if rows else None),
                inflow=p.net_inflow if p is not None and p.days else None,
                turnover=_sum_known(d.turnover for d in rows if d.date >= start))
        held = self.latest_holdings(end)
        if not any(c in sides for c in held):
            raise NoData('구성종목 없음')
        stocks, names, s_turn = self.stock_snapshot(win)
        stocks -= set(sides)
        agg = aggregate(sides, {etf: rows for etf, (_, rows) in held.items()}, stocks=stocks or None)
        n_known, cov = coverage(sides, held)
        rows_out = []
        for code, a in agg.items():
            st = s_turn.get(code)
            rows_out.append({
                'code': code, 'name': names.get(code) or a.name, 'n_etfs': a.n_etfs,
                'inflow': _won(a.inflow), 'inflow_pct': _ratio(a.inflow, st),
                'etf_turnover': _won(a.turnover), 'turnover_pct': _ratio(a.turnover, st),
                'stock_turnover': st,
                'top_etfs': [{'code': e, 'name': n, 'inflow': round(v)} for e, n, v in a.top()]})
        asofs = [d for etf, (d, _) in held.items() if etf in sides]
        notes = list(NOTES)
        if cov is not None and cov < 80:
            notes.append(f'구성종목을 아는 ETF 가 순유입의 {cov:.0f}% 만 덮는다 — 나머지는 빠졌다')
        return {'period': period, 'start': start, 'end': end, 'n_total': len(rows_out), 'n_etfs_known': n_known,
                'coverage_pct': cov, 'holdings_asof': min(asofs) if asofs else None, 'rows': rows_out,
                'held': held, 'notes': notes, 'market_days': len(win) if stocks else 0}

    # ---------- build_etf_flow.py 가 부르는 두 함수 ----------
    def fetch_days(self, days) -> list:
        """kbj_etf_days.py 와 같은 모양: [{date, meta, stale, rows}] — 날짜별 1일 순유입 몫, 전 종목"""
        out, seen = [], set()
        for d in days:
            try:
                x = self.stock_flows(date.fromisoformat(str(d)), 1)
            except NoData:
                continue
            end = x['end'].isoformat()
            if end in seen:             # 휴장일은 앞 거래일과 같은 값이 나온다
                continue
            seen.add(end)
            cut = x['end'] - timedelta(days=STALE_DAYS)
            stale = {etf: a.isoformat() for etf, (a, _) in x['held'].items() if a < cut}
            out.append({
                'date': end,
                'meta': {'coverage': x['coverage_pct'], 'n_etfs': x['n_etfs_known'], 'n_total': x['n_total'],
                         'holdings_asof': x['holdings_asof'].isoformat() if x['holdings_asof'] else None},
                'stale': stale,
                'rows': [[r['code'], r['name'], r['inflow'], r['etf_turnover'], r['stock_turnover'], r['n_etfs'],
                          [[e['code'], e['name'], e['inflow']] for e in r['top_etfs']]] for r in x['rows'] if r['inflow']],
            })
        return out

    def fetch_by_stock(self, n: int = 20, upto: date | None = None) -> dict:
        """kbj_etf_by_stock.py 와 같은 모양: {end, days, etfs, hold, snap, names} — build_etf_by_stock.py 의 입력

        etfs = ETF 마다 최근 n+1 거래일의 종가(cl), 상장좌수(ls), NAV(nav), 일별 순설정과 환매(f, 원. 첫 칸은 등락률 기준일이라 None),
        순자산(na), 기초지수(bi), 레버리지 배수(lv, 1배면 None). hold = 마지막 거래일 기준 PDF 비중, snap = 기간 안 PDF 스냅 전부."""
        end = self.last_day(upto or date.today())
        if end is None:
            raise NoData('ETF 일별 행 없음')
        days = self.etf_days(end, n + 1)
        tds = sorted({d.date for rows in days.values() for d in rows})[-(n + 1):]
        if len(tds) < 2:
            raise NoData('ETF 일별이 이틀 치가 안 된다')
        idx = {d: i for i, d in enumerate(tds)}
        etfs = {}
        for code, rows in days.items():
            m = self._meta.get(code)
            cl, ls, nav = [None] * len(tds), [None] * len(tds), [None] * len(tds)
            last = None
            for r in rows:
                if r.date in idx:
                    i = idx[r.date]
                    cl[i], ls[i], nav[i] = r.close, r.list_shrs, r.nav
                    last = r
            etfs[code] = {'n': (m[0] if m is not None else None) or (last.name if last else None),
                          'cl': cl, 'na': last.net_asset if last else None, 'bi': last.base_index if last else None,
                          'f': [None] * len(tds), 'ls': ls, 'nav': nav,
                          'lv': m[2] if m is not None and m[2] not in (None, 1.0) else None}
            for f in window_flows(rows, n, trading_days=tds, splits=self._splits.get(code, ()),
                                  delisted_on=None if m is None else m[1]):
                if f.date in idx and f.counted:
                    etfs[code]['f'][idx[f.date]] = round(f.net_inflow or 0.0)
        hold = {}
        for etf, (asof, rows) in self.latest_holdings(tds[-1]).items():
            if etf not in etfs:
                continue
            w = [[c, name, float(wt)] for c, (name, wt) in rows.items() if wt is not None and wt > 0 and c != etf]
            if w:
                hold[etf] = {'asof': asof.isoformat(), 'w': w}
        snap, names = {}, {}
        since = (tds[1] - timedelta(days=SNAP_BACK)).isoformat()
        for r in self.con.execute('SELECT fund_id, basis_date, stock_code, quantity, weight_pct, market_value, stock_name FROM holding '
                                  'WHERE basis_date >= ? AND basis_date <= ? AND quantity IS NOT NULL AND quantity <> 0 '
                                  'ORDER BY fund_id, basis_date, stock_code', (since, date.today().isoformat())):
            etf, code = self._tickers.get(r['fund_id']), r['stock_code']
            if etf not in etfs or code == etf or not _stock_code(code):
                continue
            if r['stock_name']:
                names[code] = r['stock_name']
            snap.setdefault(etf, {}).setdefault(r['basis_date'], []).append(
                [code, float(r['quantity']), None if r['weight_pct'] is None else round(float(r['weight_pct']), 4),
                 None if r['market_value'] is None else round(float(r['market_value']))])
        return {'end': tds[-1].isoformat(), 'days': [d.isoformat() for d in tds], 'etfs': etfs, 'hold': hold, 'snap': snap, 'names': names}

    def fetch_periods(self, top: int = 100, upto: date | None = None) -> dict:
        """kbj_etf_periods.py 와 같은 모양: {"기간:정렬": 사이트 내보내기 모양}"""
        upto = upto or date.today()
        now = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
        out = {}
        for p in PERIODS:
            try:
                x = self.stock_flows(upto, p)
            except NoData:
                continue
            as_of = datetime.combine(x['end'], time(15, 30), tzinfo=KST).isoformat()
            for s in SORTS:
                rows = sorted(x['rows'], key=lambda r, s=s: _sort_key(s, r))[:top]
                out[f'{p}:{s}'] = {
                    'as_of': as_of, 'generated_at': now, 'notes': x['notes'],
                    'data': {'sort': s, 'period': p, 'start': x['start'].isoformat(), 'end': x['end'].isoformat(),
                             'n_total': x['n_total'], 'n_etfs_known': x['n_etfs_known'], 'coverage_pct': x['coverage_pct'],
                             'holdings_asof': x['holdings_asof'].isoformat() if x['holdings_asof'] else None,
                             'rows': [{k: r[k] for k in ('code', 'name', 'n_etfs', 'inflow', 'inflow_pct', 'etf_turnover',
                                                         'turnover_pct', 'stock_turnover', 'top_etfs')} for r in rows]}}
        return out


def _stock_code(code: str) -> bool:
    """kbj_etf_by_stock.py 의 종목 코드 조건(^[0-9][0-9A-Z]{5}$)"""
    return len(code) == 6 and code[0].isdigit() and all(ch.isdigit() or 'A' <= ch <= 'Z' for ch in code)


def _sort_key(sort: str, r: dict):
    val = {'in': r['inflow'], 'out': None if r['inflow'] is None else -r['inflow'], 'pct': r['inflow_pct']}[sort]
    return (val is None, -(val or 0), r['code'])


def available(shadow_db: Path = SHADOW_DB) -> bool:
    """shadow 저장소에 ETF 일별 행과 구성종목이 있는가"""
    if not Path(shadow_db).exists():
        return False
    try:
        con = _ro(Path(shadow_db))
        try:
            return bool(con.execute('SELECT 1 FROM etf_daily LIMIT 1').fetchone()
                        and con.execute('SELECT 1 FROM holding LIMIT 1').fetchone())
        finally:
            con.close()
    except sqlite3.Error:
        return False
