"""장중 외국인·기관 잠정 수급 (flow_intraday.py)"""
import sqlite3
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import flow_intraday as F

DAY = '2026-11-30'
TARGETS = {'date': DAY, 'codes': {
    '000660': ['SK하이닉스', 'KOSPI', 728_002_365, 2, -1],
    '039490': ['키움증권', 'KOSPI', 25_000_000, -3, 4],
    '123456': ['작은회사', 'KOSDAQ', 10_000_000, 0, 0],
}}
PRICES = {'000660': [1_209_000, 8.9], '039490': [230_000, 9.9], '123456': [10_000, -2.0]}


def est(gb, f, o):
    return {'bsop_hour_gb': str(gb), 'frgn_fake_ntby_qty': f'{f:018d}' if f >= 0 else f'-{-f:017d}',
            'orgn_fake_ntby_qty': f'{o:018d}' if o >= 0 else f'-{-o:017d}', 'sum_fake_ntby_qty': '0'}


class FakeApi:
    def __init__(self, upto=5):
        self.upto = upto
        self.calls = 0

    def estimate(self, code):
        self.calls += 1
        data = {'000660': [(103_000, 0), (253_000, -53_000), (413_000, -108_000), (657_000, -139_000), (738_000, -140_000)],
                '039490': [(0, 0), (-5_000, 20_000), (-8_000, 60_000), (-9_000, 90_000), (-10_000, 105_000)],
                '123456': [(0, 0), (0, 0), (0, 0), (0, 0), (1_000, 0)]}[code if code != F.PROBE else '000660']
        return F.parse_estimate([est(g, *data[g - 1]) for g in range(self.upto, 0, -1)])

    def ranking(self, iscd, etc, sort, div='1'):
        if iscd == '0000' and sort == '0' and div == '1':
            return [{'mksc_shrn_iscd': '039490', 'fund_ntby_tr_pbmn': '12000', 'ivtr_ntby_tr_pbmn': '8000',
                     'insu_ntby_tr_pbmn': '30', 'bank_ntby_tr_pbmn': '0'}]
        return []


class SlotTest(unittest.TestCase):
    def test_due_slot(self):
        d = datetime(2026, 11, 30)
        self.assertIsNone(F.due_slot(d.replace(hour=9, minute=40), 'mac'))        # 09:30 은 보내지 않는다
        self.assertIsNone(F.due_slot(d.replace(hour=10, minute=2), 'mac'))
        self.assertEqual(F.due_slot(d.replace(hour=10, minute=3), 'mac'), 2)
        self.assertIsNone(F.due_slot(d.replace(hour=10, minute=8), 'cloud'))      # 클라우드는 맥보다 늦게
        self.assertEqual(F.due_slot(d.replace(hour=10, minute=9), 'cloud'), 2)
        self.assertEqual(F.due_slot(d.replace(hour=12, minute=0), 'mac'), 3)
        self.assertEqual(F.due_slot(d.replace(hour=15, minute=10), 'mac'), 5)
        self.assertIsNone(F.due_slot(d.replace(hour=15, minute=40), 'mac'))       # 장 끝나면 확정판 몫
        self.assertIsNone(F.due_slot(datetime(2026, 11, 28, 11, 0), 'mac'))        # 토요일

    def test_parse_estimate_signs(self):
        p = F.parse_estimate([est(5, 738_000, -140_000), {'bsop_hour_gb': '9'}])
        self.assertEqual(p, {5: (738_000.0, -140_000.0)})

    def test_scan_codes_cut_by_live_mcap(self):
        t = {'date': DAY, 'v': F.TARGETS_V, 'extra': ['333333'], 'codes': {
            '111111': ['하나에어로', 'KOSDAQ', 17_730_000, 0, 0],    # 어제 970억 → 오늘 6,940원이면 1,230억: 들어간다
            '222222': ['내린회사', 'KOSDAQ', 10_000_000, 0, 0],      # 9,000원 → 900억: 빠진다
            '333333': ['리포트종목', 'KOSDAQ', 1_000_000, 0, 0],     # 시총은 작아도 extra 라 들어간다
            '444444': ['시세없음', 'KOSDAQ', 50_000_000, 0, 0]}}
        prices = {'111111': [6_940, 30.0], '222222': [9_000, -5.0], '333333': [5_000, 1.0]}
        self.assertEqual(F.scan_codes(t, prices), ['111111', '333333'])
        self.assertEqual(F.scan_codes(TARGETS, {}), list(TARGETS['codes']))   # 옛 형식은 그대로

    def test_min_mcap_matches_flow_tab(self):
        from collect_naver import FLOW_MIN_MCAP
        self.assertEqual(F.MIN_MCAP, FLOW_MIN_MCAP)

    def test_parse_sub_drops_small(self):
        s = F.parse_sub([{'mksc_shrn_iscd': '039490', 'fund_ntby_tr_pbmn': '12000', 'insu_ntby_tr_pbmn': '30'}])
        self.assertEqual(s, {'039490': {'연기금': 120.0}})

    def test_corp_is_separate_from_institution(self):
        """기타법인은 기관계 밖: 투신에 섞지 않고 '|' 뒤에 따로, 1억 미만(-0)은 뺀다"""
        s = F.parse_sub([{'mksc_shrn_iscd': '340450', 'ivtr_ntby_tr_pbmn': '4374', 'insu_ntby_tr_pbmn': '-50',
                          'etc_orgt_ntby_tr_pbmn': '0', 'etc_corp_ntby_tr_pbmn': '743'}])['340450']
        self.assertEqual(s, {'투신': 43.7, '기타법인': 7.4})
        self.assertEqual(F.who_txt(s), '투신 +44 | 기타법인 +7')
        big = {'투신': 10.0, '연기금': 9.0, '보험': 8.0, '은행': 7.0, '기타법인': 2.0}
        self.assertEqual(F.who_txt(big), '투신 +10, 연기금 +9, 보험 +8 | 기타법인 +2')   # 금액이 작아도 빠지지 않는다
        self.assertEqual(F.who_txt({'기타법인': -12.0}), '기타법인 -12')
        t = {'date': DAY, 'codes': TARGETS['codes']}
        day = {'date': DAY, 'series': {'039490': {'f': [0] * 5, 'o': [None, 1, 2, 3, 100_000]}},
               'sub': {'5': {'039490': {'투신': 43.7, '기타법인': 7.4}}}}
        row = F.site_json(day, t, PRICES)['rows']['039490']
        self.assertEqual((row['sub'], row['corp']), ({'투신': 43.7}, 7.4))


class ComposeTest(unittest.TestCase):
    def day(self):
        api = FakeApi()
        return {'date': DAY, 'series': F.scan(api, list(TARGETS['codes']), gap=0), 'sub': {'5': F.scan_sub(api, gap=0)}, 'sent': {}}

    def test_amounts_and_rank(self):
        rows = {r['code']: r for r in F.rows_at(self.day(), TARGETS, 5, PRICES)}
        self.assertAlmostEqual(rows['000660']['f'], 738_000 * 1_209_000 / 1e8)   # 수량 × 현재가 = 8,922억
        self.assertAlmostEqual(rows['000660']['fd'], (738_000 - 657_000) * 1_209_000 / 1e8)
        buy = F.top(list(rows.values()), 'o', True)
        self.assertEqual([r['code'] for r in buy], ['039490'])
        self.assertEqual([r['code'] for r in F.top(list(rows.values()), 'f', True)], ['000660'])   # 작은회사 1억은 잡음이라 뺀다

    def test_three_messages_by_investor(self):
        """한 시점에 3통: 투신, 외국인, 연기금. 각 통은 그 주체의 순매수, 순매도이고 다른 주체는 아래 줄에"""
        day = self.day()
        day['sub']['4'] = {'039490': {'연기금': 100.0, '투신': 40.0}}
        day['spx'] = {'4': {'039490': 200_000}, '5': {'039490': 230_000}}
        m = F.compose(day, TARGETS, 5, PRICES)
        self.assertEqual([x.split('</b>')[0] for x in m], ['🏛 <b>투신 수급 잠정', '🌏 <b>외국인 수급 잠정', '🏦 <b>연기금 수급 잠정'])
        for x in m:
            self.assertIn('<b>14:30</b>', x)
            self.assertNotIn('·', x)
        self.assertIn('<b>키움증권</b>  <b>+80억</b>', m[0])
        self.assertIn('└ 외국인 -23, 연기금 +120\n', m[0])
        self.assertIn('13:20比 +34억', m[0])     # 40억(20만원) → 80억(23만원): 늘어난 수량만 34억
        self.assertIn('<b>SK하이닉스</b>  <b>+8,922억</b>', m[1])
        self.assertIn('2일째 매수 이어감', m[1])
        self.assertIn('<b>키움증권</b>  <b>+120억</b>', m[2])
        self.assertIn('└ 외국인 -23, 투신 +80\n', m[2])
        self.assertIn('13:20比 +5.0억', m[2])

    def test_sub_streak_from_targets(self):
        t = {'date': DAY, 'codes': {'039490': ['키움증권', 'KOSPI', 25_000_000, -3, 4, 6, -2]}}
        day = {'date': DAY, 'series': {}, 'sub': {'5': {'039490': {'연기금': 120.0, '투신': 80.0}}}}
        self.assertEqual(F.who_rows(day, t, 5, PRICES, '투신')[0]['st'], 6)
        self.assertEqual(F.who_rows(day, t, 5, PRICES, '연기금')[0]['st'], -2)

    def test_scan_sub_sweeps_sectors(self):
        seen = []

        class Api:
            def ranking(self, iscd, etc, sort, div='1'):
                seen.append((iscd, sort, div))
                if iscd == '0013':
                    return [{'mksc_shrn_iscd': '000660', 'fund_ntby_tr_pbmn': '500'}]
                return []
        self.assertEqual(F.scan_sub(Api(), gap=0), {'000660': {'연기금': 5.0}})
        self.assertEqual(len([x for x in seen if x[0] == '0013']), 4)
        self.assertEqual(len([x for x in seen if x[0] == '0002']), 1)   # 빈 코드는 한 번만 부르고 넘어간다

    def test_site_json(self):
        s = F.site_json(self.day(), TARGETS, PRICES)
        self.assertEqual([g for g, _ in s['slots']], [1, 2, 3, 4, 5])
        self.assertEqual(s['rows']['039490']['sub'], {'연기금': 120.0, '투신': 80.0})
        self.assertNotIn('123456', s['rows'])   # 1억 미만만 있는 종목은 뺀다

    def test_streaks(self):
        conn = sqlite3.connect(':memory:')
        conn.execute('CREATE TABLE flow_daily (date TEXT, code TEXT, frgn REAL, org REAL)')
        for d, f, o in (('2026-11-27', 5, -1), ('2026-11-26', 3, -2), ('2026-11-25', -1, 4), ('2026-11-30', 9, 9)):
            conn.execute('INSERT INTO flow_daily VALUES (?, ?, ?, ?)', (d, 'A', f, o))
        self.assertEqual(F.streaks(conn, ['A', 'B'], DAY), {'A': [2, -2], 'B': [0, 0]})


class FinalTest(unittest.TestCase):
    def test_final_rows_without_same_day_price(self):
        """price_daily 에 그날 치가 아직 없어도 flow_daily 종가 × 주식 수로 확정판을 만든다"""
        conn = sqlite3.connect(':memory:')
        conn.execute('CREATE TABLE flow_daily (date TEXT, code TEXT, frgn REAL, org REAL, ind REAL, close REAL, frgn_ratio REAL)')
        conn.execute(f"CREATE TABLE flow_detail (date TEXT, code TEXT, frgn REAL, org REAL, {', '.join(k + ' REAL' for k, _ in F.SUB_DB)})")
        conn.execute('CREATE TABLE price_daily (date TEXT, code TEXT, name TEXT, shares REAL)')
        conn.executemany('INSERT INTO price_daily VALUES (?,?,?,?)', [('2026-11-27', 'A', '큰회사', 10_000_000), ('2026-11-27', 'B', '작은회사', 1_000_000)])
        conn.executemany('INSERT INTO flow_daily VALUES (?,?,?,?,?,?,?)', [
            ('2026-11-30', 'A', 0, 0, 0, 10_000, 0), ('2026-12-01', 'A', 100_000, -50_000, 0, 11_000, 0),
            ('2026-12-01', 'B', 1_000, 0, 0, 11_000, 0)])
        conn.execute(f"INSERT INTO flow_detail VALUES ('2026-12-01', 'A', 1200, -600, {', '.join(['0'] * len(F.SUB_DB))})")
        rows = F.final_rows(conn, '2026-12-01')
        self.assertEqual(set(rows), {'A'})                      # B 는 시총 110억이라 빠진다
        self.assertAlmostEqual(rows['A']['mc'], 1100)            # 11,000원 × 1,000만 주
        self.assertAlmostEqual(rows['A']['c'], 10.0)             # 직전 종가 10,000 대비
        self.assertEqual((rows['A']['f'], rows['A']['o']), (12.0, -6.0))   # KIS 세부 금액(백만원)이 있으면 그것
        self.assertIn('B', F.final_rows(conn, '2026-12-01', extra=['B']))
        conn.execute("UPDATE flow_detail SET trust = 300, corp = 900")
        r = F.final_rows(conn, '2026-12-01')['A']
        self.assertEqual(r['sub'], {'투신': 3.0, '기타법인': 9.0})
        msgs = F.compose_final({'date': '2026-12-01'}, {}, {'A': r})
        self.assertEqual(len(msgs), 3)
        self.assertIn('<b>큰회사</b>  <b>+3.0억</b>', msgs[0])          # 투신 순매수
        self.assertIn('외국인 +12 | 기타법인 +9', msgs[0])
        self.assertIn('<b>큰회사</b>  <b>+12억</b>', msgs[1])           # 외국인
        self.assertIn('투신 +3 | 기타법인 +9', msgs[1])
        self.assertNotIn('·', ''.join(msgs))
        self.assertNotIn('만 받음', ''.join(msgs))
        half = {'A': r, 'B': {**r, 'detail': False, 'sub': {}}}
        msgs = F.compose_final({'date': '2026-12-01'}, {}, half)
        self.assertIn('주체별 확정치를 2종목 중 1종목만 받음', msgs[0])
        self.assertIn('만 받음', msgs[2])
        self.assertNotIn('만 받음', msgs[1])   # 외국인은 flow_daily 값이 있다

    def test_trading_spikes(self):
        """직전 20거래일 평균 대비 배수 순, 거래대금 100억 미만과 이력이 모자란 종목은 뺀다. 당일은 quote_live"""
        conn = sqlite3.connect(':memory:')
        conn.execute('CREATE TABLE price_daily (date TEXT, code TEXT, trd_val REAL)')
        conn.execute('CREATE TABLE quote_live (code TEXT, date TEXT, trd_val REAL)')
        for i in range(1, 21):
            for code, v in (('A', 100), ('B', 50), ('C', 1), ('D', 100)):
                if code != 'D' or i > 5:
                    conn.execute('INSERT INTO price_daily VALUES (?,?,?)', (f'2026-11-{i:02d}', code, v))
        conn.executemany('INSERT INTO quote_live VALUES (?, ?, ?)',
                         [(c, '2026-12-01', v) for c, v in (('A', 300), ('B', 400), ('C', 90), ('D', 999))])
        fin = {c: {'n': c, 'c': 1.0, 'mc': 2000, 'f': 5.0, 'o': 0.0, 'sub': {'연기금': 3.0}} for c in 'ABCD'}
        got = F.trading_spikes(conn, '2026-12-01', fin)
        self.assertEqual([(r['code'], round(r['x'], 1)) for r in got], [('B', 8.0), ('A', 3.0)])
        msg = F.compose_final({'date': '2026-12-01'}, {}, fin, got)[-1]
        self.assertIn('<b>B</b>  <b>8.0배</b>, 거래대금 400억 (평균 50억)', msg)
        self.assertIn('└ 외국인 +5, 연기금 +3', msg)
        self.assertNotIn('·', msg)


class NewListingTest(unittest.TestCase):
    """상장 첫날 종목: price_daily(전날까지)에 없어도 KIND 신규상장·장중 시세로 대상에 들어간다 (2026-12-11 엔키화이트햇)"""
    DAY = '2026-12-11'

    def dbs(self):
        tmp = Path(tempfile.mkdtemp())
        ipo = tmp / 'ipo.db'
        c = sqlite3.connect(ipo)
        c.execute('CREATE TABLE kind_listing (name TEXT, list_date TEXT, sec_type TEXT, shares REAL, isur_cd TEXT)')
        c.executemany('INSERT INTO kind_listing VALUES (?,?,?,?,?)', [
            ('엔키화이트햇', '2026-12-11', '주권', 10_598_414, '0091L'),
            ('어제상장', '2026-12-10', '주권', 20_000_000, '11111'),
            ('오래전상장', '2026-11-01', '주권', 5_000_000, '22222'),
            ('시세없는상장', '2026-12-08', '주권', 5_000_000, '66666'),   # 코넥스 등 — price_daily 에 없다
            ('리츠', '2026-12-11', '부동산투자회사', 1_000_000, '33333')])
        c.commit()
        c.close()
        conn = sqlite3.connect(':memory:')
        conn.row_factory = sqlite3.Row
        conn.execute('CREATE TABLE price_daily (date TEXT, code TEXT, name TEXT, market TEXT, shares REAL, mcap REAL)')
        conn.execute('CREATE TABLE quote_live (code TEXT, name TEXT, market TEXT, date TEXT, close REAL, mcap REAL)')
        conn.executemany('INSERT INTO price_daily VALUES (?,?,?,?,?,?)', [
            ('2026-12-10', '000660', 'SK하이닉스', 'KOSPI', 728_002_365, 1), ('2026-12-10', '111110', '어제상장', 'KOSDAQ', 20_000_000, 1),
            ('2026-12-09', '444440', '정지풀림', 'KOSDAQ', 1_000_000, 1)])
        conn.executemany('INSERT INTO quote_live VALUES (?,?,?,?,?,?)', [
            ('0091L0', '엔키화이트햇', 'KOSDAQ', self.DAY, 48_250, 5113.734755),
            ('555550', 'IPO에없는새종목', 'KOSPI', self.DAY, 10_000, 2000.0),   # 범스 IPO 가 못 받은 날: 시총 ÷ 현재가
            ('444440', '정지풀림', 'KOSDAQ', self.DAY, 5_000, 50.0),
            ('000660', 'SK하이닉스', 'KOSPI', self.DAY, 1_209_000, 1)])
        meta = {r['code']: r for r in conn.execute("SELECT * FROM price_daily WHERE date = '2026-12-10'")}
        return conn, meta, ipo

    def test_new_listings(self):
        conn, meta, ipo = self.dbs()
        new = F.new_listings(conn, self.DAY, meta, F.ipo_listings(self.DAY, ipo))
        self.assertEqual(new['0091L0'], ['엔키화이트햇', 'KOSDAQ', 10_598_414, '2026-12-11', 1])   # KIND 상장 주식 수
        self.assertEqual(new['111110'][3:], ['2026-12-10', 2])        # 어제 상장: price_daily 에 하루 쌓임 → 2일째
        self.assertEqual(new['555550'], ['IPO에없는새종목', 'KOSPI', 20_000_000, self.DAY, 1])
        self.assertNotIn('222220', new)     # 14일 넘게 지난 상장
        self.assertNotIn('333330', new)     # 주권 아님
        self.assertNotIn('666660', new)     # 지난날 상장인데 시세를 안 받는 종목
        self.assertNotIn('444440', new)     # price_daily 에 있던 종목(거래정지 풀림)
        self.assertNotIn('000660', new)

    def test_first_day_stock_ranked(self):
        """첫날 종목이 대상·시총 컷·순위·메시지까지 들어가고, 연속 표시는 '상장 첫날'"""
        targets = {'date': self.DAY, 'v': F.TARGETS_V, 'extra': [], 'new': {'0091L0': ['2026-12-11', 1]}, 'codes': {
            '000660': ['SK하이닉스', 'KOSPI', 728_002_365, 2, -1],
            '0091L0': ['엔키화이트햇', 'KOSDAQ', 10_598_414, 0, 0]}}
        prices = {'000660': [1_209_000, 1.0], '0091L0': [48_250, 192.4]}
        self.assertIn('0091L0', F.scan_codes(targets, prices))       # 48,250원 × 1,060만 주 = 5,114억
        q = lambda f, o: {'f': [None, f, f, None, None], 'o': [None, o, o, None, None]}
        day = {'date': self.DAY, 'series': {'000660': q(10_000, 0), '0091L0': q(100_000, 50_000)}, 'sub': {}, 'sent': {}}
        rows = {r['code']: r for r in F.rows_at(day, targets, 3, prices)}
        self.assertAlmostEqual(rows['0091L0']['mcap'], 48_250 * 10_598_414 / 1e8)
        self.assertAlmostEqual(rows['0091L0']['f'], 100_000 * 48_250 / 1e8)   # 48.25억
        self.assertEqual(F.top(list(rows.values()), 'f', True)[0]['code'], '0091L0')   # 시총 대비 0.94% → 1위
        m = F.compose(day, targets, 3, prices)[1]   # 외국인
        self.assertIn('<b>엔키화이트햇</b>  <b>+48억</b>, 시총 0.94%', m)
        self.assertIn('상장 첫날', m)
        self.assertEqual(F.site_json(day, targets, prices)['rows']['0091L0']['nl'], 1)

    def test_listed_txt_and_streak_first(self):
        self.assertEqual(F.listed_txt(1), '상장 첫날')
        self.assertEqual(F.listed_txt(3), '상장 3일째')
        self.assertEqual(F.listed_txt(None), '')
        r = {'name': 'A', 'v': 10.0, 'mcap': 1000, 'chg': 1.0, 'st': 2, 'nth': 3}
        self.assertIn('2일째 매수 이어감', F.line(1, r, True, None))   # 연속 이력이 있으면 그것 먼저
        self.assertNotIn('상장', F.line(1, r, True, None))

    def test_missing_ipo_db(self):
        self.assertEqual(F.ipo_listings(self.DAY, Path('/nonexistent/ipo.db')), {})

    def test_final_rows_fallback_shares(self):
        """저녁 확정판: price_daily 에 아직 없는 첫날 종목은 targets 의 주식 수로"""
        conn = sqlite3.connect(':memory:')
        conn.execute('CREATE TABLE flow_daily (date TEXT, code TEXT, frgn REAL, org REAL, ind REAL, close REAL, frgn_ratio REAL)')
        conn.execute(f"CREATE TABLE flow_detail (date TEXT, code TEXT, frgn REAL, org REAL, {', '.join(k + ' REAL' for k, _ in F.SUB_DB)})")
        conn.execute('CREATE TABLE price_daily (date TEXT, code TEXT, name TEXT, shares REAL)')
        conn.execute("INSERT INTO flow_daily VALUES ('2026-12-11', '0091L0', 100000, 0, 0, 48250, 0)")
        self.assertEqual(F.final_rows(conn, '2026-12-11'), {})
        rows = F.final_rows(conn, '2026-12-11', fallback={'0091L0': ('엔키화이트햇', 10_598_414)})
        self.assertAlmostEqual(rows['0091L0']['mc'], 48_250 * 10_598_414 / 1e8)


class MergeTest(unittest.TestCase):
    def test_merge_keeps_first_sender_and_fills(self):
        mine = {'date': DAY, 'series': {'A': {'f': [1, 2, None, None, None], 'o': [0, 1, None, None, None]}},
                'sent': {'3': 'cloud 11:30'}, 'sub': {'3': {'A': {'투신': 1}}}}
        theirs = {'date': DAY, 'series': {'A': {'f': [1, 2, 3, None, None], 'o': [0, 1, 2, None, None]}},
                  'sent': {'3': 'mac 11:24'}}
        m = F.merge_day(mine, theirs)
        self.assertEqual(m['sent']['3'], 'mac 11:24')
        self.assertEqual(m['series']['A']['f'], [1, 2, 3, None, None])
        self.assertEqual(m['sub']['3'], {'A': {'투신': 1}})


class StoreTest(unittest.TestCase):
    """flowi 브랜치: 먼저 표식을 올린 쪽만 보낸다 (맥·클라우드 두 작업 폴더 + 로컬 맨 저장소)"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.remote = base / 'remote.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(self.remote)], check=True)
        self.mac, self.cloud = F.Store(base / 'mac', str(self.remote)), F.Store(base / 'cloud', str(self.remote))
        for s in (self.mac, self.cloud):
            s.sync()
            s.write('targets.json', {**TARGETS, 'v': F.TARGETS_V, 'extra': list(TARGETS['codes']), 'new': {}})   # 새 형식이면 맥이 DB 로 다시 만들지 않는다
        self.sent = []
        self._send, F.tg_send = F.tg_send, lambda texts: self.sent.append(texts) or True
        self._local, F.mark_local = F.mark_local, lambda *a: None
        self._ld, F.local_done = F.local_done, lambda day: set()
        self._sub, F.scan_sub = F.scan_sub, lambda api, gap=0, prices_out=None, f=F.scan_sub: f(api, 0, prices_out)   # 업종 조회 대기 없이
        self._lock, F.lock = F.lock, lambda name: object()   # 맥에서 실제 실행이 잠금을 쥐고 있어도 시험은 돈다
        self.quotes = base / 'quotes.json'
        import json
        self.quotes.write_text(json.dumps({'_d': DAY, **PRICES}))
        self.out = base / 'flowi.json'

    def tearDown(self):
        F.tg_send, F.mark_local, F.local_done, F.lock = self._send, self._local, self._ld, self._lock
        F.scan_sub = self._sub
        self.tmp.cleanup()

    def go(self, store, cloud, now):
        self.assertEqual(store.push('targets'), 'ok') if store.git('rev-parse', '-q', '--verify', 'HEAD').returncode else None
        return F.run(cloud, str(store.path), str(self.quotes), str(self.out), api=FakeApi(), now=now)

    def test_only_one_side_sends(self):
        rc = F.run(False, str(self.mac.path), str(self.quotes), str(self.out), api=FakeApi(), now=datetime(2026, 11, 30, 14, 34))
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.sent), 1)
        rc = F.run(True, str(self.cloud.path), str(self.quotes), str(self.out), api=FakeApi(), now=datetime(2026, 11, 30, 14, 40))
        self.assertEqual(rc, F.NO_WORK)          # 맥이 이미 보냄
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.out.exists())

    def test_waits_until_input_appears(self):
        rc = F.run(False, str(self.mac.path), str(self.quotes), str(self.out), api=FakeApi(upto=4), now=datetime(2026, 11, 30, 14, 34))
        self.assertEqual(rc, F.NO_WORK)
        self.assertEqual(self.sent, [])


if __name__ == '__main__':
    unittest.main()
