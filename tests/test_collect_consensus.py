import unittest

import db
from collect_consensus import covered_codes


def add_snapshot(conn, as_of, codes):
    with conn:
        conn.executemany(
            """INSERT INTO consensus_annual (as_of, code, fy, fy_month, is_estimate, op)
               VALUES (?, ?, 2027, 12, 1, 1)""", [(as_of, c) for c in codes])


class CoveredCodesTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(':memory:')
        self.all = [f'{i:06d}' for i in range(200)]
        with self.conn:
            self.conn.executemany("INSERT INTO collect_log (as_of, code, status) VALUES ('2026-11-01', ?, 'ok')",
                                  [(c,) for c in self.all])

    def test_no_previous_snapshot_means_all(self):
        self.assertEqual(covered_codes(self.conn, '2026-11-24', self.all), self.all)

    def test_uses_previous_snapshot(self):
        add_snapshot(self.conn, '2026-11-23', self.all[:100])
        self.assertEqual(covered_codes(self.conn, '2026-11-24', self.all), self.all[:100])

    def test_skips_cut_off_snapshot(self):
        # 11/25 수집이 네트워크 오류로 30종목에서 끊김 → 11/26 은 11/24 의 100종목을 기준으로 받는다
        add_snapshot(self.conn, '2026-11-24', self.all[:100])
        add_snapshot(self.conn, '2026-11-25', self.all[:30])
        self.assertEqual(covered_codes(self.conn, '2026-11-26', self.all), self.all[:100])


if __name__ == '__main__':
    unittest.main()
