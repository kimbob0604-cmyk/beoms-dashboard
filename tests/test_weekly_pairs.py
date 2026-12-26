import json
import unittest

import numpy as np
import pandas as pd

import weekly_pairs as P


def series(y):
    return pd.Series(np.exp(y), index=[d.date().isoformat() for d in pd.bdate_range('2025-01-01', periods=len(y))])


class Pairs(unittest.TestCase):
    def setUp(self):
        """로그로 매일 0.01 씩 내려오는 선에 20일마다 닿다가 160번째 날부터 선 위로 넘는 값"""
        t = np.arange(200)
        y = -0.01 * t - 0.15 * np.abs(np.sin(np.pi * t / 20))
        y[160:] = -0.01 * 160 + 0.02 * (t[160:] - 159)
        self.s = series(y)

    def test_line_break(self):
        o = P.line_info(self.s, 'R', self.s.index[20], self.s.index[140])
        self.assertAlmostEqual(o['m'], -0.01, places=6)
        self.assertGreaterEqual(o['touch'], 5)
        self.assertIn(o['brk'], self.s.index[160:165])
        self.assertGreater(o['gap'], 0)
        self.assertAlmostEqual(P.line_at(self.s, o, 210), float(np.exp(-2.10)), places=6)

    def test_auto_pick_when_no_spec(self):
        ls = P.pick_lines(self.s, [])
        self.assertTrue(ls and all(o['auto'] for o in ls))
        r = next(o for o in ls if o['k'] == 'R')
        self.assertAlmostEqual(r['m'], -0.01, places=3)

    def test_spec_kept_and_old_date_falls_back(self):
        d = self.s.index
        self.assertFalse(P.pick_lines(self.s, [['R', d[20], d[140]]])[0]['auto'])
        self.assertTrue(P.pick_lines(self.s, [['R', '2020-01-01', d[140]]])[0]['auto'])

    def test_false_break(self):
        y = np.log(self.s.values)
        y[100:104] = -0.01 * np.arange(100, 104) + 0.03
        s = series(y)
        o = dict(i=20, m=-0.01, brk=s.index[160])
        r = P.false_breaks(s, o)
        self.assertEqual([(a, b) for a, b, _ in r], [(s.index[100], s.index[103])])

    def test_weeks(self):
        self.assertEqual(P.fridays('2026-12-24', 2), ['2026-12-11', '2026-12-18', '2026-12-25'])
        self.assertEqual(P.fridays('2026-12-18', 1), ['2026-12-11', '2026-12-18'])
        s = pd.Series([100, 110, 99], index=['2026-12-11', '2026-12-17', '2026-12-24'])
        self.assertEqual([round(x, 6) for x in P.weekly(s, P.fridays('2026-12-24', 2))], [10, -10])

    def test_symbol(self):
        self.assertEqual(P.symbol({'long': ['CBOE:IGV'], 'short': ['NASDAQ:SOXX']}), 'CBOE:IGV/NASDAQ:SOXX')
        self.assertEqual(P.symbol({'long': ['KRX:1', 'KRX:2'], 'short': ['KRX:3']}), '1000*(KRX:1*KRX:2)^(1/2)/KRX:3')

    def test_tv_close(self):
        self.assertEqual(P.tv_close('IGV/SOXX 0.7398 ▲ +2.22%'), 0.7398)
        self.assertEqual(P.tv_close('X 1,234.5 ▼ −1%'), 1234.5)
        self.assertIsNone(P.tv_close('TradingView'))

    def test_config(self):
        c = json.loads(P.CONF.read_text(encoding='utf-8'))
        keys = [p['key'] for p in c['pairs']]
        self.assertEqual(len(keys), len(set(keys)))
        for p in c['pairs']:
            self.assertEqual(len({x.startswith('KRX:') for x in p['long'] + p['short']}), 1, p['key'])
            self.assertTrue(all(k in 'RB' and a < b for k, a, b in p['lines']), p['key'])


if __name__ == '__main__':
    unittest.main()
