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


class ComposeTest(unittest.TestCase):
    def day(self):
        api = FakeApi()
        return {'date': DAY, 'series': F.scan(api, list(TARGETS['codes']), gap=0), 'sub': {'5': F.scan_sub(api)}, 'sent': {}}

    def test_amounts_and_rank(self):
        rows = {r['code']: r for r in F.rows_at(self.day(), TARGETS, 5, PRICES)}
        self.assertAlmostEqual(rows['000660']['f'], 738_000 * 1_209_000 / 1e8)   # 수량 × 현재가 = 8,922억
        self.assertAlmostEqual(rows['000660']['fd'], (738_000 - 657_000) * 1_209_000 / 1e8)
        buy = F.top(list(rows.values()), 'o', True)
        self.assertEqual([r['code'] for r in buy], ['039490'])
        self.assertEqual([r['code'] for r in F.top(list(rows.values()), 'f', True)], ['000660'])   # 작은회사 1억은 잡음이라 뺀다

    def test_message_bold_and_tags(self):
        msgs = F.compose(self.day(), TARGETS, 5, PRICES)
        self.assertEqual(len(msgs), 1)
        m = msgs[0]
        self.assertIn('<b>14:30</b>', m)
        self.assertIn('<b>키움증권</b>  <b>+242억</b>', m)
        self.assertIn('연기금 +120 · 투신 +80', m)
        self.assertIn('13:20比 +34억', m)
        self.assertIn('4일째 매수 이어감', m)       # 기관 연속 매수 4일
        self.assertIn('<b>SK하이닉스</b>  <b>+8,922억</b>', m)
        self.assertIn('2일째 매수 이어감', m)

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
            s.write('targets.json', {**TARGETS, 'v': F.TARGETS_V, 'extra': list(TARGETS['codes'])})   # 새 형식이면 맥이 DB 로 다시 만들지 않는다
        self.sent = []
        self._send, F.tg_send = F.tg_send, lambda texts: self.sent.append(texts) or True
        self._local, F.mark_local = F.mark_local, lambda *a: None
        self._ld, F.local_done = F.local_done, lambda day: set()
        self._lock, F.lock = F.lock, lambda name: object()   # 맥에서 실제 실행이 잠금을 쥐고 있어도 시험은 돈다
        self.quotes = base / 'quotes.json'
        import json
        self.quotes.write_text(json.dumps({'_d': DAY, **PRICES}))
        self.out = base / 'flowi.json'

    def tearDown(self):
        F.tg_send, F.mark_local, F.local_done, F.lock = self._send, self._local, self._ld, self._lock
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
