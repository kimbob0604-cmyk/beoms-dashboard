import unittest

import numpy as np

import highx as X


class SectorTest(unittest.TestCase):
    def test_kind_by_count_or_share(self):
        self.assertEqual(X.sector_kind(3, 100), 'sector')          # 3종목 이상
        self.assertEqual(X.sector_kind(2, 10), 'sector')           # 20% ≥ 15%
        self.assertEqual(X.sector_kind(2, 20), 'single')           # 10%
        self.assertEqual(X.sector_kind(1, 5), 'single')            # 20% 여도 1종목은 동반이 아니다
        self.assertEqual(X.sector_kind(2, 13), 'sector')           # 15.4%
        self.assertEqual(X.sector_kind(2, 14), 'single')           # 14.3%

    def test_sector_day_weighted_change(self):
        hit = np.array([True, True, False, True])
        sec = ['반도체', '반도체', '반도체', '은행']
        w = np.array([300.0, 100.0, 600.0, 50.0])
        r = np.array([0.10, 0.02, 0.0, np.nan])
        out = X.sector_day(hit, sec, w, r)
        self.assertEqual(set(out), {'반도체', '은행'})
        s = out['반도체']
        self.assertEqual((s['n'], s['tot']), (2, 3))
        self.assertAlmostEqual(s['chg'], (0.10 * 300 + 0.02 * 100) / 1000 * 100, places=2)   # 시총 가중
        self.assertEqual(s['kind'], 'sector')                      # 2/3 ≥ 15%
        self.assertIsNone(out['은행']['chg'])                      # 수익률이 없으면 값 없음

    def test_first_day_needs_no_sector_in_prior_5_days(self):
        on = {'A': {'kind': 'sector'}}
        off = {'A': {'kind': 'single'}}
        days = [off] * 6 + [on]
        self.assertEqual(X.mark_first(days, 6), ['A'])
        days = [on] + [off] * 5 + [on]                             # 6일 전 동반 → 5일 안에는 없음 → 첫날
        self.assertEqual(X.mark_first(days, 6), ['A'])
        days = [off] * 2 + [on] + [off] * 3 + [on]                 # 4일 전 동반 → 첫날 아님
        self.assertEqual(X.mark_first(days, 6), [])
        self.assertEqual(X.mark_first([on], 0), ['A'])             # 이력이 짧으면 있는 만큼만 본다


class RelativeStrengthTest(unittest.TestCase):
    def test_index_and_ratio(self):
        n, span = 6, 70
        R = np.zeros((2 * n, span))
        R[:n] = 0.01                                               # 업종 A: 매일 +1%
        sec = ['A'] * n + ['B'] * n
        w = np.ones(2 * n)
        idx = X.sector_index(R, sec, w, span)
        self.assertAlmostEqual(idx['A'][-1], 1.01 ** span)
        self.assertAlmostEqual(idx['B'][-1], 1.0)
        bench = np.ones(span + 1)
        rows = X.relative_strength(idx, bench)
        self.assertEqual([r['w'] for r in rows], ['A', 'B'])
        self.assertAlmostEqual(rows[0]['r20'], (1.01 ** 20 - 1) * 100, places=1)
        self.assertEqual((rows[0]['rk20'], rows[1]['rk20']), (1, 2))
        self.assertEqual(len(rows[0]['spark']), X.SPARK_DAYS + 1)
        self.assertEqual(rows[0]['spark'][0], 100.0)

    def test_small_sector_has_no_index(self):
        R = np.full((3, 10), 0.01)
        self.assertEqual(X.sector_index(R, ['A', 'A', 'A'], np.ones(3), 10), {})

    def test_missing_return_drops_out_of_weight(self):
        n = X.MIN_RS_N
        R = np.full((n, 3), 0.02)
        R[0, :] = np.nan
        idx = X.sector_index(R, ['A'] * n, np.ones(n), 3)
        self.assertAlmostEqual(idx['A'][-1], 1.02 ** 3)


class HoldTest(unittest.TestCase):
    def series(self, n=120, seed=1):
        rng = np.random.default_rng(seed)
        m = rng.normal(0, 0.012, n)
        m[:10] = -0.02                                             # 하락일 보장
        m[10:20] = 0.02
        return m

    def test_holds_up_on_down_days(self):
        m = self.series()
        r = np.where(m <= -0.01, 0.005, m + 0.001)                 # 하락일에는 +0.5%, 그 밖에는 지수 따라감
        st = X.hold_stats(r, m)
        self.assertEqual(st['tag'], X.TAG_HOLD)
        self.assertGreater(st['dn'], 0)
        self.assertGreater(st['cor'], X.CORR_MIN)
        self.assertEqual(st['nd'], int((m <= X.DOWN_DAY).sum()))
        self.assertEqual(st['nu'], int((m >= X.UP_DAY).sum()))

    def test_counter_market(self):
        m = self.series()
        st = X.hold_stats(-m, m)
        self.assertEqual(st['tag'], X.TAG_COUNTER)
        self.assertLess(st['cor'], 0)

    def test_follows_market_down_is_neither(self):
        m = self.series()
        st = X.hold_stats(m * 1.5, m)                              # 하락일에 더 빠진다
        self.assertIsNone(st['tag'])
        self.assertLess(st['dn'], 0)

    def test_low_beta_alone_is_not_hold(self):
        m = self.series()
        st = X.hold_stats(m * 0.3, m)                              # 덜 빠지지만 오를 때도 못 따라간다
        self.assertGreater(st['dn'], 0)
        self.assertAlmostEqual(st['dc'], 0.3, places=2)
        self.assertAlmostEqual(st['uc'], 0.3, places=2)
        self.assertIsNone(st['tag'])
        st = X.hold_stats(np.where(m < 0, m * 0.3, m * 0.8), m)    # 덜 빠지고, 오를 때는 따라간다
        self.assertEqual(st['tag'], X.TAG_HOLD)

    def test_needs_observations_and_down_days(self):
        m = self.series()
        r = m.copy()
        r[:80] = np.nan                                            # 비교 가능한 날 40 < MIN_OBS
        self.assertIsNone(X.hold_stats(r, m)['tag'])
        self.assertIsNone(X.hold_stats(r, m)['cor'])
        calm = np.full(120, 0.001) + np.arange(120) % 2 * 0.001    # 하락일 없음
        st = X.hold_stats(calm * 2, calm)
        self.assertEqual(st['nd'], 0)
        self.assertIsNone(st['dn'])
        self.assertIsNone(st['tag'])


if __name__ == '__main__':
    unittest.main()
