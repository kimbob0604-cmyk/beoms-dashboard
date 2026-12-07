import unittest

import list_review as R

# 거래일 0..99 (가짜 날짜 문자열), 시총·지수는 직접 정한다
DATES = [f'd{i:03d}' for i in range(100)]
MC = {}
IDX = {}


def mcap(c, d):
    return MC.get((c, d))


def idx(m, d):
    return IDX.get((m, d))


class Review(unittest.TestCase):
    def setUp(self):
        MC.clear()
        IDX.clear()
        for i, d in enumerate(DATES):
            IDX[('KOSPI', d)] = 100 + i * 0.1          # 지수: 하루 +0.1
            MC[('A', d)] = 1000 * (1 + 0.01 * i)       # A: 하루 +1%p (선형) — 시장보다 잘 오름
            MC[('B', d)] = 1000 * (1 - 0.002 * i)      # B: 시장보다 못함

    def test_entries_skip_baseline(self):
        log = {'d001': {'A': 1, 'B': 2}, 'd002': {'A': 1, 'B': 1, 'C': 3}, 'd003': {'A': 2, 'B': 1}}
        self.assertEqual(sorted(R.entries(log)), [('d002', 'B', 1), ('d002', 'C', 3), ('d003', 'A', 2)])
        self.assertEqual(R.entries({'d001': {'A': 1}}), [])
        self.assertEqual(R.entries({}), [])

    def test_fwd(self):
        r = R.fwd(DATES, 'd010', 20, 'A', 'KOSPI', mcap, idx)
        self.assertAlmostEqual(r['raw'], 1300 / 1100 - 1, 6)                    # 1000*(1.30) / 1000*(1.10)
        bench = (100 + 3.0) / (100 + 1.0) - 1
        self.assertAlmostEqual(r['ex'], (1 + r['raw']) / (1 + bench) - 1, 6)
        self.assertIsNone(R.fwd(DATES, 'd090', 20, 'A', 'KOSPI', mcap, idx))   # 아직 20거래일이 안 지남
        self.assertIsNone(R.fwd(DATES, 'd010', 20, 'ZZ', 'KOSPI', mcap, idx))  # 시총 자료 없음
        self.assertIsNone(R.fwd(DATES, 'd010', 20, 'A', 'KOSDAQ', mcap, idx)['ex'])   # 지수 자료 없으면 초과수익 못 냄
        self.assertIsNotNone(R.fwd(DATES, 'd0105', 20, 'A', 'KOSPI', mcap, idx))      # 날짜 모양이 달라도 그 앞 거래일로 (d0105 > d010)

    def test_entry_before_data_uses_previous_trading_day(self):
        r = R.fwd(DATES, 'd0105', 5, 'A', 'KOSPI', mcap, idx)                  # 'd0105' 는 d010 과 d011 사이로 정렬된다
        self.assertAlmostEqual(r['raw'], 1150 / 1100 - 1, 6)

    def test_stats(self):
        s = R.stats([{'raw': 0.1, 'ex': 0.05}, {'raw': -0.1, 'ex': -0.02}, {'raw': 0.3, 'ex': 0.2}, {'raw': 0.0, 'ex': None}], waiting=2)
        self.assertEqual((s['n'], s['wait'], s['ok']), (3, 2, False))
        self.assertEqual(s['med'], 0.05)
        self.assertAlmostEqual(s['hit'], 0.667, 3)
        self.assertEqual(s['raw'], 0.05)
        e = R.stats([])
        self.assertEqual((e['n'], e['med'], e['hit'], e['raw'], e['ok']), (0, None, None, None, False))

    def test_review_small_sample_is_flagged(self):
        log = {'d001': {'A': 3}, 'd002': {'A': 1}, 'd003': {'A': 1, 'B': 1}}
        r = R.review(log, DATES, {'A': 'KOSPI', 'B': 'KOSPI'}, mcap, idx)
        self.assertEqual((r['log_days'], r['entries']), (3, 2))
        t1 = {x['h']: x for x in r['rows'] if x['tier'] == 1}
        self.assertEqual((t1[20]['entered'], t1[20]['n'], t1[20]['wait']), (2, 2, 0))
        self.assertFalse(t1[20]['ok'])                                          # n=2 < MIN_N → 표본 부족
        self.assertEqual(t1[20]['hit'], 0.5)                                    # A 는 시장 이김, B 는 짐
        self.assertEqual(len(r['rows']), 6)                                     # 3티어 × 2기간

    def test_review_enough_samples(self):
        n = R.MIN_N
        log = {'d001': {}, 'd002': {f'S{i}': 1 for i in range(n)}}
        for i in range(n):
            for k, d in enumerate(DATES):
                MC[(f'S{i}', d)] = 1000 * (1 + 0.01 * k)
        r = R.review(log, DATES, {f'S{i}': 'KOSPI' for i in range(n)}, mcap, idx)
        x = [x for x in r['rows'] if x['tier'] == 1 and x['h'] == 60][0]
        self.assertTrue(x['ok'])
        self.assertEqual((x['n'], x['hit']), (n, 1.0))

    def test_review_empty_log(self):
        r = R.review({}, DATES, {}, mcap, idx)
        self.assertEqual((r['log_days'], r['entries'], r['first']), (0, 0, None))
        self.assertTrue(all(x['n'] == 0 and not x['ok'] for x in r['rows']))


if __name__ == '__main__':
    unittest.main()
