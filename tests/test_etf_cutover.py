"""KBJ 컨테이너에서 shadow 저장소로 원천을 바꾼 부분의 시험.

- etf_shadow_source.Source: KBJ 읽기 함수와 같은 정의(그날 기준 PDF, 종목 거르기, pct 와 tp 퍼센트, holdings_asof 최소값)
- build_etf_flow: shadow 로 받을 때 다시 계산하는 날, 뒤처짐 표시
- collect_etf_shadow: KRX 를 받을 날, 구성종목을 받을 때
- collectors.etf_shadow: 변동 이력이 다른 기준일 짝을 지우지 않는다, 옛 스키마 옮기기, 빈 응답 세기
"""
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import build_etf_flow
import collect_etf_shadow
import etf_shadow_source
from collectors.etf_shadow.db import ShadowDb
from collectors.etf_shadow.holdings_collect import IssuerRun, _streaks
from collectors.etf_shadow.models import Change, EtfDay, EtfMeta, EtfType, Fund, HoldingRow

KST = timezone(timedelta(hours=9))
D1, D2, D3, D4 = date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 16), date(2026, 12, 17)


def etf_day(code, d, shares, nav=10000.0, turnover=1_000_000_000):
    return EtfDay(code, d, f'ETF {code}', nav, nav, shares, int(shares * nav), turnover, 1000, int(shares * nav), '지수', 'KRX:test')


def make_shadow(path: Path) -> ShadowDb:
    """ETF 둘(A 는 PDF 있음, B 는 없음), 사흘 치 일별. A 는 D2 에 100만 좌 설정(순유입 100억), D3 에 50만 좌 환매"""
    db = ShadowDb(path)
    db.init()
    db.upsert_etf_days([
        etf_day('AAAAAA', D1, 10_000_000), etf_day('AAAAAA', D2, 11_000_000), etf_day('AAAAAA', D3, 10_500_000),
        etf_day('BBBBBB', D1, 5_000_000), etf_day('BBBBBB', D2, 5_500_000), etf_day('BBBBBB', D3, 5_500_000),
    ])
    db.upsert_meta([EtfMeta('AAAAAA', 'ETF A', None, None, None, EtfType.KR_INDEX, None, '지수', None, None, 'test'),
                    EtfMeta('BBBBBB', 'ETF B', None, None, None, EtfType.KR_INDEX, None, '지수', None, None, 'test')])
    db.upsert_funds([Fund('x:a', 'x', 'a', 'AAAAAA', 'ETF A', '지수', False, 'full', True, 0, 'test')])
    h = lambda code, name, wt: HoldingRow(code, name, 1.0, wt, 1.0, 'test')  # noqa: E731
    # D1 기준 PDF: 삼성 50%, 현금 10%, 다른 ETF(B) 5% / D3 기준 PDF: 삼성 20%, 하이닉스 30%
    db.put_holdings('x:a', D1, [h('005930', '삼성전자', 50.0), h('CASH00', '현금', 10.0), h('BBBBBB', 'ETF B', 5.0)])
    db.put_holdings('x:a', D3, [h('005930', '삼성전자', 20.0), h('000660', 'SK하이닉스', 30.0)])
    return db


def make_market(path: Path, days=(D1, D2, D3)):
    con = sqlite3.connect(str(path))
    con.execute('CREATE TABLE price_daily(date TEXT, code TEXT, name TEXT, market TEXT, close REAL, change_pct REAL, '
                'mcap REAL, shares REAL, trd_val REAL)')
    for d in days:      # trd_val 은 억: 삼성 1,000억, 하이닉스 500억
        con.execute('INSERT INTO price_daily VALUES(?,?,?,?,?,?,?,?,?)', (d.isoformat(), '005930', '삼성전자', 'KOSPI', 1, 0, 1, 1, 1000.0))
        con.execute('INSERT INTO price_daily VALUES(?,?,?,?,?,?,?,?,?)', (d.isoformat(), '000660', 'SK하이닉스', 'KOSPI', 1, 0, 1, 1, 500.0))
    con.commit()
    con.close()


class SourceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        make_shadow(root / 'etf_shadow.db').close()
        make_market(root / 'dashboard.db')
        self.src = etf_shadow_source.Source(root / 'etf_shadow.db', root / 'dashboard.db')

    def tearDown(self):
        self.src.close()
        self.tmp.cleanup()

    def test_uses_pdf_as_of_that_day_not_latest(self):
        # D2 를 계산할 때는 D1 기준 PDF(삼성 50%)를 써야 한다. 나중에 받은 D3 PDF(삼성 20%)를 쓰면 과거 값이 바뀐다
        x = self.src.stock_flows(D2, 1)
        rows = {r['code']: r for r in x['rows']}
        self.assertEqual(x['end'], D2)
        self.assertEqual(rows['005930']['inflow'], 5_000_000_000)      # 100억 × 50%
        self.assertNotIn('000660', rows)
        self.assertEqual(x['holdings_asof'], D1)

    def test_drops_cash_and_etf_rows(self):
        # 시세에 없는 코드(현금)와 다른 ETF 행은 종목으로 세지 않는다
        x = self.src.stock_flows(D2, 1)
        self.assertEqual({r['code'] for r in x['rows']}, {'005930'})
        self.assertEqual(x['n_total'], 1)

    def test_pct_and_tp_are_percent_of_stock_turnover(self):
        # pct = 순유입 몫 ÷ 종목 구간 거래대금 × 100, tp = ETF 거래대금 몫 ÷ 같은 분모 × 100
        r = self.src.stock_flows(D2, 1)['rows'][0]
        self.assertEqual(r['stock_turnover'], 100_000_000_000)        # 1,000억
        self.assertAlmostEqual(r['inflow_pct'], 5.0)
        self.assertAlmostEqual(r['turnover_pct'], 0.5)               # ETF 거래대금 10억 × 50% ÷ 1,000억

    def test_coverage_counts_only_etfs_with_pdf(self):
        # B 는 PDF 가 없다: A 100억, B 50억 가운데 A 만 덮는다
        x = self.src.stock_flows(D2, 1)
        self.assertEqual(x['n_etfs_known'], 1)
        self.assertAlmostEqual(x['coverage_pct'], 100 / 150 * 100)

    def test_period_sums_window_and_turnover(self):
        # 2일 구간(D2~D3): 순유입 100억 − 50억 = 50억, D3 기준 PDF(삼성 20%, 하이닉스 30%)
        x = self.src.stock_flows(D3, 2)
        rows = {r['code']: r for r in x['rows']}
        self.assertEqual((x['start'], x['end']), (D2, D3))
        self.assertEqual(rows['005930']['inflow'], 1_000_000_000)
        self.assertEqual(rows['000660']['inflow'], 1_500_000_000)
        self.assertEqual(rows['005930']['stock_turnover'], 200_000_000_000)
        self.assertEqual(rows['005930']['etf_turnover'], 400_000_000)    # 이틀 20억 × 20%

    def test_fetch_days_shape_and_holiday_dedupe(self):
        # kbj_etf_days.py 와 같은 모양. 휴장일(D4)을 물으면 앞 거래일(D3)이 나오므로 한 번만 싣는다
        out = self.src.fetch_days([D2.isoformat(), D3.isoformat(), D4.isoformat()])
        self.assertEqual([x['date'] for x in out], [D2.isoformat(), D3.isoformat()])
        first = out[0]
        self.assertEqual(set(first['meta']), {'coverage', 'n_etfs', 'n_total', 'holdings_asof'})
        self.assertEqual(first['rows'][0][:3], ['005930', '삼성전자', 5_000_000_000])
        self.assertEqual(first['rows'][0][6], [['AAAAAA', 'ETF A', 5_000_000_000]])
        self.assertEqual(first['stale'], {})

    def test_stale_marks_old_pdf(self):
        # 그날보다 7일 넘게 오래된 PDF 를 쓴 ETF 는 stale 에 적힌다
        root = Path(self.tmp.name)
        db = ShadowDb(root / 'etf_shadow.db')
        late = date(2026, 12, 28)
        db.upsert_etf_days([etf_day('AAAAAA', late - timedelta(days=1), 10_500_000), etf_day('AAAAAA', late, 10_600_000)])
        db.close()
        src = etf_shadow_source.Source(root / 'etf_shadow.db', root / 'dashboard.db')
        try:
            out = src.fetch_days([late.isoformat()])
        finally:
            src.close()
        self.assertEqual(out[0]['stale'], {'AAAAAA': D3.isoformat()})

    def test_fetch_periods_matches_builder_contract(self):
        # build_etf_flow.build 가 그대로 읽을 수 있어야 한다
        live = self.src.fetch_periods(top=100, upto=D3)
        self.assertEqual(set(live), {f'{p}:{s}' for p in (1, 5, 20) for s in ('in', 'out', 'pct')})
        self.assertEqual(live['1:in']['as_of'], '2026-12-16T15:30:00+09:00')
        data = build_etf_flow.build(live=live)
        self.assertEqual(data['as_of'], '2026-12-16T15:30:00+09:00')
        self.assertEqual(data['holdings_asof'], D3.isoformat())
        rows = {r['c']: r for r in data['periods']['1']['rows']}
        self.assertEqual(rows['000660']['in'], -15.0)                 # −50억 × 30% = −15억
        self.assertAlmostEqual(rows['000660']['pct'], -3.0)           # −15억 ÷ 500억
        self.assertEqual(rows['000660']['top'], [['ETF A', -15.0]])

    def test_fetch_by_stock_matches_kbj_helper_shape(self):
        # kbj_etf_by_stock.py 와 같은 모양: 첫 칸은 등락률 기준일이라 순설정 None, 종목이 아닌 행(현금, 다른 ETF)은 스냅에서 뺀다
        x = self.src.fetch_by_stock(2, upto=D3)
        self.assertEqual(set(x), {'end', 'days', 'etfs', 'hold', 'snap', 'names'})
        self.assertEqual((x['end'], x['days']), (D3.isoformat(), [D1.isoformat(), D2.isoformat(), D3.isoformat()]))
        a = x['etfs']['AAAAAA']
        self.assertEqual(a['f'], [None, 10_000_000_000, -5_000_000_000])
        self.assertEqual(a['ls'], [10_000_000, 11_000_000, 10_500_000])
        self.assertEqual((a['n'], a['na'], a['bi'], a['lv']), ('ETF A', 105_000_000_000, '지수', None))
        self.assertEqual(list(x['hold']), ['AAAAAA'])
        self.assertEqual(x['hold']['AAAAAA']['asof'], D3.isoformat())
        self.assertEqual(sorted(x['hold']['AAAAAA']['w']), [['000660', 'SK하이닉스', 30.0], ['005930', '삼성전자', 20.0]])
        self.assertEqual(sorted(x['snap']['AAAAAA']), [D1.isoformat(), D3.isoformat()])
        self.assertEqual(x['snap']['AAAAAA'][D1.isoformat()], [['005930', 1.0, 50.0, 1]])
        self.assertEqual(x['names'], {'005930': '삼성전자', '000660': 'SK하이닉스'})

    def test_no_data_before_first_day(self):
        with self.assertRaises(etf_shadow_source.NoData):
            self.src.stock_flows(date(2026, 1, 2), 1)
        self.assertEqual(self.src.fetch_days(['2026-01-02']), [])

    def test_available(self):
        root = Path(self.tmp.name)
        self.assertTrue(etf_shadow_source.available(root / 'etf_shadow.db'))
        self.assertFalse(etf_shadow_source.available(root / 'none.db'))


class NetAssetWaitTest(unittest.TestCase):
    """KRX 는 가장 최근 거래일의 순자산총액을 다음 영업일 아침까지 0 으로 준다(2026-12-24 치로 실제 겪음)"""

    def zero_day(self, code, d, shares):
        x = etf_day(code, d, shares)
        return EtfDay(x.code, x.date, x.name, x.close, x.nav, x.list_shrs, 0, x.turnover, x.volume, x.mktcap, x.base_index,
                      'KRX:etp/etf_bydd_trd')

    def test_day_without_net_assets_is_not_used(self):
        # 순자산 0 인 날을 쓰면 좌수가 0 으로 읽혀 전액 환매(삼성 몫 −525억)로 나온다. 그날은 없는 날로 보고 앞 거래일까지만 쓴다
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db = make_shadow(root / 'etf_shadow.db')
            db.upsert_etf_days([self.zero_day('AAAAAA', D4, 10_500_000), self.zero_day('BBBBBB', D4, 5_500_000)])
            db.close()
            make_market(root / 'dashboard.db', days=(D1, D2, D3, D4))
            src = etf_shadow_source.Source(root / 'etf_shadow.db', root / 'dashboard.db')
            try:
                self.assertEqual(src.last_day(), D3)
                x = src.stock_flows(D4, 1)
                out = src.fetch_days([D4.isoformat()])
            finally:
                src.close()
        self.assertEqual(x['end'], D3)
        self.assertEqual({r['code']: r['inflow'] for r in x['rows']}, {'005930': -1_000_000_000, '000660': -1_500_000_000})
        self.assertEqual([d['date'] for d in out], [D3.isoformat()])

    def test_collector_refuses_to_store_and_refetches_later(self):
        from collectors.etf_shadow import krx_etf
        good = [etf_day('AAAAAA', D4, 1), etf_day('BBBBBB', D4, 1), self.zero_day('CCCCCC', D4, 1)]
        self.assertTrue(krx_etf.net_assets_ready(good))                 # 몇 행만 0 인 것은 받는다
        self.assertFalse(krx_etf.net_assets_ready([self.zero_day('AAAAAA', D4, 1), self.zero_day('BBBBBB', D4, 1)]))
        self.assertFalse(krx_etf.net_assets_ready([]))
        with tempfile.TemporaryDirectory() as td:
            db = make_shadow(Path(td) / 'etf_shadow.db')
            old = krx_etf.fetch_etf_daily
            krx_etf.fetch_etf_daily = lambda day, key=None: ([self.zero_day('AAAAAA', day, 1), self.zero_day('BBBBBB', day, 1)], 0)
            try:
                code, detail = krx_etf.run_daily(db, D4)
            finally:
                krx_etf.fetch_etf_daily = old
            stored = db.con.execute('SELECT count(*) FROM etf_daily WHERE trade_date=?', (D4.isoformat(),)).fetchone()[0]
            # 전에 0 으로 들어간 날은 받은 날로 치지 않아 다시 받을 날에 든다
            db.upsert_etf_days([self.zero_day('AAAAAA', D4, 1), self.zero_day('BBBBBB', D4, 1)])
            have = {date.fromisoformat(d) for d in etf_shadow_source.ready_dates(db.con)}
            db.close()
        self.assertEqual((code, stored), (1, 0))
        self.assertIn(krx_etf.NET_ASSET_WAIT, detail['error'])
        self.assertTrue(any(w in detail['error'] for w in collect_etf_shadow.NOT_READY))
        self.assertEqual(collect_etf_shadow.daily_targets(have, [D1, D2, D3, D4], D4 + timedelta(days=1)), [D4])


class BuilderTest(unittest.TestCase):
    def test_refresh_days_only_up_to_last_shadow_day(self):
        days = ['2026-12-21', '2026-12-22', '2026-12-23', '2026-12-24', '2026-12-25']
        have = set(days[:4])
        self.assertEqual(build_etf_flow.refresh_days(have, days, '2026-12-24', 2), ['2026-12-23', '2026-12-24'])
        self.assertEqual(build_etf_flow.refresh_days({'2026-12-21'}, days, '2026-12-24', 2), [])

    def test_collect_from_shadow_fills_gaps_and_refreshes(self):
        class Fake:
            def __init__(self):
                self.asked = None

            def last_day(self):
                return date.today()

            def fetch_days(self, days):
                self.asked = list(days)
                return [{'date': d, 'meta': {'coverage': 1.0, 'n_etfs': 1, 'n_total': 1, 'holdings_asof': d}, 'stale': {},
                         'rows': [['005930', '삼성전자', 1, 2, 3, 1, []]]} for d in days]

        conn = sqlite3.connect(':memory:')
        conn.executescript(build_etf_flow.SCHEMA)
        fake = Fake()
        n = build_etf_flow.collect(conn, shadow=fake)
        days = build_etf_flow.trading_days(build_etf_flow.FIRST_DAY, date.today())
        self.assertEqual(n, len(days))
        self.assertEqual(conn.execute('SELECT count(*) FROM etf_day').fetchone()[0], len(days))
        # 두 번째 실행: 빈 날은 없고 최근 REFRESH_SHADOW 거래일만 다시 계산한다
        build_etf_flow.collect(conn, shadow=fake)
        self.assertEqual(fake.asked, days[-build_etf_flow.REFRESH_SHADOW:])

    def test_shadow_lag_counts_market_days_after_last_shadow_day(self):
        with tempfile.TemporaryDirectory() as td:
            make_market(Path(td) / 'dashboard.db', days=(D1, D2, D3, D4))

            class Fake:
                def last_day(self):
                    return D2

            old = build_etf_flow.MARKET_DB
            build_etf_flow.MARKET_DB = Path(td) / 'dashboard.db'
            try:
                self.assertEqual(build_etf_flow.shadow_lag(Fake()), 2)
            finally:
                build_etf_flow.MARKET_DB = old


class CollectStepTest(unittest.TestCase):
    def test_daily_targets_backfills_gap_and_skips_today(self):
        mdays = [date(2026, 12, 16), date(2026, 12, 17), date(2026, 12, 18), date(2026, 12, 21)]
        have = {date(2026, 12, 16), date(2026, 12, 18)}
        # 12-17 은 빠진 거래일, 12-21 은 새 거래일, 12-22(화)는 시세보다 뒤의 평일. 오늘(12-23)은 뺀다
        got = collect_etf_shadow.daily_targets(have, mdays, date(2026, 12, 23))
        self.assertEqual(got, [date(2026, 12, 17), date(2026, 12, 21), date(2026, 12, 22)])

    def test_daily_targets_skips_weekend_and_nothing_to_do(self):
        mdays = [date(2026, 12, 23), date(2026, 12, 24)]
        have = set(mdays)
        # 12-25 금요일은 평일이라 물어보고(휴장이면 빈 응답), 토요일은 묻지 않는다
        self.assertEqual(collect_etf_shadow.daily_targets(have, mdays, date(2026, 12, 27)), [date(2026, 12, 25)])
        self.assertEqual(collect_etf_shadow.daily_targets(have, mdays, date(2026, 12, 25)), [])

    def test_daily_targets_limits_backfill_window(self):
        mdays = [date(2026, 11, 2) + timedelta(days=i) for i in range(30)]
        got = collect_etf_shadow.daily_targets({mdays[-1]}, mdays, mdays[-1] + timedelta(days=1), backfill=3)
        self.assertEqual(got, mdays[-3:-1])

    def test_holdings_due_once_a_day_after_eight_on_weekdays(self):
        with tempfile.TemporaryDirectory() as td:
            db = ShadowDb(Path(td) / 'etf_shadow.db')
            db.init()
            mon = lambda h: datetime(2026, 12, 28, h, 10, tzinfo=KST)  # noqa: E731
            self.assertEqual(collect_etf_shadow.holdings_due(db, mon(7))[0], False)
            self.assertEqual(collect_etf_shadow.holdings_due(db, mon(12)), (True, '', True))
            self.assertEqual(collect_etf_shadow.holdings_due(db, datetime(2026, 12, 26, 12, 10, tzinfo=KST))[0], False)   # 토요일
            # 오늘 끝난 실행이 있으면 다시 받지 않고, 강제로 받을 때는 빈 응답을 세지 않는다
            db.con.execute("INSERT INTO collect_run(kind, started_at, finished_at, status, basis_date) VALUES('holdings', ?, ?, 'partial', ?)",
                           ('2026-12-28T12:10:00+09:00', '2026-12-28T12:15:00+09:00', '2026-12-28'))
            db.con.commit()
            self.assertEqual(collect_etf_shadow.holdings_due(db, mon(20))[0], False)
            self.assertEqual(collect_etf_shadow.holdings_due(db, mon(20), force=True), (True, '강제 실행', False))
            db.close()


def change(run, fund, code, asof, kind='ADD'):
    return Change(run, fund, code, kind, '종목', asof, asof - timedelta(days=1), 1, 1.0, 2.0, 1.0, 2.0, 100.0, 100.0)


class ChangeLogTest(unittest.TestCase):
    def test_rerun_keeps_other_basis_date_rows(self):
        # 실제로 있던 일: run_date 12-24 에 ace 의 12-23 짝 이력이 있는데, 늦게 온 12-24 PDF 로 다시 돌리자 그 이력이 지워졌다
        run, a23, a24 = date(2026, 12, 24), date(2026, 12, 23), date(2026, 12, 24)
        with tempfile.TemporaryDirectory() as td:
            db = ShadowDb(Path(td) / 'etf_shadow.db')
            db.init()
            db.put_changes(run, [change(run, 'ace:1', '005930', a23), change(run, 'kodex:1', '000660', a24)], 'seed')
            # 다시 실행: ace 는 새 짝(12-24), kodex 는 같은 짝을 다시 계산했는데 변동이 달라졌다
            db.put_changes(run, [change(run, 'ace:1', '005930', a24), change(run, 'kodex:1', '035420', a24)], 'v1',
                           pairs={('ace:1', a24), ('kodex:1', a24)})
            got = sorted(tuple(r) for r in db.con.execute('SELECT fund_id, stock_code, asof FROM change_log'))
            db.close()
        self.assertEqual(got, [('ace:1', '005930', '2026-12-23'), ('ace:1', '005930', '2026-12-24'),
                               ('kodex:1', '035420', '2026-12-24')])

    def test_same_pair_with_no_changes_clears_old_rows(self):
        run, a = date(2026, 12, 24), date(2026, 12, 24)
        with tempfile.TemporaryDirectory() as td:
            db = ShadowDb(Path(td) / 'etf_shadow.db')
            db.init()
            db.put_changes(run, [change(run, 'kodex:1', '000660', a)], 'v1', pairs={('kodex:1', a)})
            db.put_changes(run, [], 'v1', pairs={('kodex:1', a)})
            n = db.con.execute('SELECT count(*) FROM change_log').fetchone()[0]
            db.close()
        self.assertEqual(n, 0)

    def test_without_pairs_replaces_whole_run_date(self):
        # seed 적재 규칙은 그대로다
        run = date(2026, 12, 24)
        with tempfile.TemporaryDirectory() as td:
            db = ShadowDb(Path(td) / 'etf_shadow.db')
            db.init()
            db.put_changes(run, [change(run, 'ace:1', '005930', date(2026, 12, 23))], 'seed')
            db.put_changes(run, [change(run, 'kodex:1', '000660', run)], 'seed')
            got = [tuple(r) for r in db.con.execute('SELECT fund_id FROM change_log')]
            db.close()
        self.assertEqual(got, [('kodex:1',)])

    def test_old_schema_is_migrated_without_losing_rows(self):
        old = ("CREATE TABLE change_log(run_date TEXT NOT NULL,fund_id TEXT NOT NULL,stock_code TEXT NOT NULL,\n"
               " change_type TEXT NOT NULL,name TEXT,asof TEXT,prev_asof TEXT,gap_days INTEGER,prev_quantity REAL,\n"
               " curr_quantity REAL,prev_weight_pct REAL,curr_weight_pct REAL,qty_pct REAL,qty_pct_adj REAL,\n"
               " engine_version TEXT NOT NULL,PRIMARY KEY(run_date,fund_id,stock_code,change_type))")
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'etf_shadow.db'
            con = sqlite3.connect(str(path))
            con.execute(old)
            con.executemany('INSERT INTO change_log VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            [('2026-12-24', 'ace:1', '005930', 'ADD', '삼성전자', '2026-12-23', '2026-12-22', 1, 1, 2, 1, 2, 100, 100, 'seed'),
                             ('2026-12-24', 'rise:1', '000660', 'CUT', 'SK하이닉스', '2026-12-24', '2026-12-23', 1, 2, 1, 2, 1, -50, -50, 'v1')])
            con.commit()
            con.close()
            db = ShadowDb(path)
            db.init()
            pk = [r['name'] for r in db.con.execute('PRAGMA table_info(change_log)') if r['pk']]
            rows = sorted(tuple(r) for r in db.con.execute('SELECT fund_id, stock_code, asof, engine_version FROM change_log'))
            ver = db.con.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0]
            db.init()       # 두 번째는 아무 일도 하지 않는다
            again = db.con.execute('SELECT count(*) FROM change_log').fetchone()[0]
            db.close()
        self.assertIn('asof', pk)
        self.assertEqual(rows, [('ace:1', '005930', '2026-12-23', 'seed'), ('rise:1', '000660', '2026-12-24', 'v1')])
        self.assertEqual((ver, again), ('2', 2))


class EmptyStreakTest(unittest.TestCase):
    def fund(self, streak=2):
        return Fund('x:a', 'x', 'a', 'AAAAAA', 'ETF A', '지수', False, 'full', True, streak, 'test')

    def test_second_run_of_the_day_does_not_count_empty(self):
        # 하루에 여러 번 돌려도 빈 연속은 하루 한 번만 는다. 세 번째 빈 응답에서 추적을 끄는 규칙이 하루 만에 걸리면 안 된다
        res = IssuerRun('x', funds={'x:a': self.fund(2), 'x:b': self.fund(0)}, empty={'x:a'}, snaps=[('x:b', D1, [])])
        out, dropped = _streaks(res, count_empty=False)
        self.assertEqual((out[0].empty_streak, out[0].track, dropped), (2, True, 0))

    def test_first_run_counts_and_drops_at_limit(self):
        res = IssuerRun('x', funds={'x:a': self.fund(2), 'x:b': self.fund(0)}, empty={'x:a'}, snaps=[('x:b', D1, [])])
        out, dropped = _streaks(res)
        self.assertEqual((out[0].empty_streak, out[0].track, dropped), (3, False, 1))

    def test_snap_resets_streak_even_when_not_counting(self):
        res = IssuerRun('x', funds={'x:a': self.fund(2)}, snaps=[('x:a', D1, [])])
        out, _ = _streaks(res, count_empty=False)
        self.assertEqual(out[0].empty_streak, 0)


if __name__ == '__main__':
    unittest.main()
