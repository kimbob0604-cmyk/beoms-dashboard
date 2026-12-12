"""ratios.py·collect_dart_fs.py 시험: 계정 매핑, 분기 단독값, TTM·평균잔액, N/M, 배지 경계, 연결·별도 선택, 정정 보관."""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect_dart_fs as F  # noqa: E402
import ratios as R  # noqa: E402

REPRT = ('11013', '11012', '11014', '11011')


def line(sj, aid, nm, cur, add=None):
    return {'sj': sj, 'account_id': aid, 'account_nm': nm, 'cur': cur, 'cur_add': add}


def reports(years=(2024, 2025, 2026), flows=None, bal=None, upto=(2026, 3)):
    """분기마다 같은 값: 손익은 분기당 flows, 잔액 bal. DART 처럼 누적을 함께 넣고 사업보고서는 1년 치"""
    flows = {'revenue': 100, 'cogs': 60, 'op': 20, 'ni': 10, 'ni_parent': 10, **(flows or {})}
    bal = {'assets': 1000, 'liabilities': 400, 'equity': 600, 'equity_parent': 600, 'cur_assets': 500, 'cur_liab': 250,
           'inventory': 120, 'ar': 100, 'ap': 60, **(bal or {})}
    out = {}
    for y in years:
        for i, rp in enumerate(REPRT, 1):
            if (y, i) > upto:
                continue
            r = {k: (v, None) for k, v in bal.items()}
            for k, v in flows.items():
                r[k] = (v * 4, None) if i == 4 else (v, v * i)
            out[(y, rp)] = r
    return out


class ExtractTest(unittest.TestCase):
    def test_account_id_beats_name(self):
        got = R.extract([line('CIS', 'ifrs-full_Revenue', '수익', 100, 300), line('CIS', 'ifrs-full_ProfitLoss', '분기순이익', 9, 27)])
        self.assertEqual(got['revenue'], (100, 300))
        self.assertEqual(got['ni'], (9, 27))

    def test_name_fallback_only_for_nonstandard_code(self):
        got = R.extract([line('BS', '-표준계정코드 미사용-', '매출채권', 5), line('BS', 'ifrs-full_Other', '매입채무', 7)])
        self.assertEqual(got['ar'], (5, None))
        self.assertNotIn('ap', got)

    def test_income_statement_preferred_over_comprehensive(self):
        got = R.extract([line('CIS', 'ifrs-full_ProfitLoss', '당기순이익', 1), line('IS', 'ifrs-full_ProfitLoss', '당기순이익', 2)])
        self.assertEqual(got['ni'][0], 2)

    def test_wide_code_with_pure_name_is_pure(self):
        got = R.extract([line('BS', 'ifrs-full_TradeAndOtherCurrentReceivables', '매출채권', 8),
                         line('BS', 'ifrs-full_TradeAndOtherCurrentPayables', '매입채무 및 기타 유동 채무', 6)])
        self.assertEqual(got['ar'], (8, None))
        self.assertNotIn('ap', got)
        self.assertEqual(got['ap_wide'], (6, None))

    def test_parent_profit_picked_by_identity(self):
        nc = '-표준계정코드 미사용-'
        got = R.extract([line('CIS', 'ifrs-full_ProfitLoss', '당기순이익', 100, 100),
                         line('CIS', nc, '지배기업의 소유주지분', 180, 180), line('CIS', nc, '비지배지분', -10, -10),   # 총포괄이익 쪽
                         line('CIS', nc, '지배기업의 소유지분', 103, 103), line('CIS', nc, '비지배지분', -3, -3),
                         line('BS', 'ifrs-full_NoncontrollingInterests', '비지배지분', 5)])
        self.assertEqual(got['ni_parent'][0], 103)

    def test_profit_filled_when_no_nci(self):
        got = R.extract([line('CIS', 'ifrs-full_ProfitLossAttributableToOwnersOfParent', '지배', 11, 30)])
        self.assertEqual(got['ni'], (11, 30))
        got = R.extract([line('CIS', 'ifrs-full_ProfitLoss', '당기순이익', 11, 30), line('BS', 'ifrs-full_NoncontrollingInterests', '비지배', 4)])
        self.assertNotIn('ni_parent', got)                  # 비지배지분이 있는데 지배분이 없으면 지어내지 않는다


class QuarterTest(unittest.TestCase):
    def test_q4_is_annual_minus_three_quarters(self):
        r = {(2025, '11013'): {'revenue': (10, 10)}, (2025, '11012'): {'revenue': (12, 22)},
             (2025, '11014'): {'revenue': (13, 35)}, (2025, '11011'): {'revenue': (50, None)}}
        q = R.quarterize(r)
        self.assertEqual([q[f'2025Q{i}']['revenue'] for i in range(1, 5)], [10, 12, 13, 15])

    def test_cumulative_difference_beats_three_month_column(self):
        q = R.quarterize({(2025, '11013'): {'revenue': (10, 10)}, (2025, '11012'): {'revenue': (99, 22)}})
        self.assertEqual(q['2025Q2']['revenue'], 12)        # 1분기 정정분이 반기 누적에 흡수된다

    def test_missing_quarter_gives_no_q4_or_ttm(self):
        q = R.quarterize({(2025, '11011'): {'revenue': (50, None)}})
        self.assertNotIn('revenue', q['2025Q4'])
        self.assertIsNone(R.ttm(q, '2025Q4', 'revenue'))

    def test_shift(self):
        self.assertEqual(R.shift('2026Q1', -1), '2025Q4')
        self.assertEqual(R.shift('2026Q3', -4), '2025Q3')


class ComputeTest(unittest.TestCase):
    def test_values(self):
        m = R.compute(R.quarterize(reports()), '2026Q3')['m']
        self.assertAlmostEqual(m['gross_margin'], 0.4)
        self.assertEqual(m['op_amt'], 80)
        self.assertAlmostEqual(m['op_margin'], 0.2)
        self.assertAlmostEqual(m['ni_margin'], 0.1)
        self.assertAlmostEqual(m['roe'], 40 / 600)
        self.assertAlmostEqual(m['roa'], 40 / 1000)
        self.assertAlmostEqual(m['debt_ratio'], 400 / 600)
        self.assertAlmostEqual(m['current_ratio'], 2.0)
        self.assertAlmostEqual(m['quick_ratio'], (500 - 120) / 250)
        self.assertAlmostEqual(m['dso'], 100 / 400 * 365)
        self.assertAlmostEqual(m['dio'], 120 / 240 * 365)
        self.assertAlmostEqual(m['dpo'], 60 / 240 * 365)
        self.assertAlmostEqual(m['ccc'], m['dso'] + m['dio'] - m['dpo'])

    def test_average_uses_balance_four_quarters_earlier(self):
        q = R.quarterize(reports())
        q['2025Q3']['ar'] = 300
        self.assertAlmostEqual(R.compute(q, '2026Q3')['m']['dso'], 200 / 400 * 365)

    def test_roe_uses_parent_and_roa_uses_total(self):
        q = R.quarterize(reports(flows={'ni': 15, 'ni_parent': 9}, bal={'equity_parent': 450, 'nci': 150}))
        m = R.compute(q, '2026Q3')['m']
        self.assertAlmostEqual(m['roe'], 36 / 450)
        self.assertAlmostEqual(m['roa'], 60 / 1000)

    def test_negative_equity_is_nm(self):
        r = R.compute(R.quarterize(reports(bal={'equity': -10, 'equity_parent': -10, 'liabilities': 1010})), '2026Q3')
        self.assertIsNone(r['m']['roe'])
        self.assertIsNone(r['m']['debt_ratio'])
        self.assertEqual(r['nm']['roe'], '자본이 0 이하')

    def test_zero_denominator_is_nm(self):
        r = R.compute(R.quarterize(reports(flows={'revenue': 0, 'cogs': 0})), '2026Q3')
        for k in ('gross_margin', 'op_margin', 'dso', 'dio', 'dpo', 'ccc'):
            self.assertIsNone(r['m'][k], k)

    def test_wide_receivable_is_used_and_labelled(self):
        rep = reports()
        for v in rep.values():
            v['ar_wide'] = v.pop('ar')
        r = R.compute(R.quarterize(rep), '2026Q3')
        self.assertIsNotNone(r['m']['dso'])
        self.assertEqual(r['wide'], ['dso'])


def pair(cur=None, prev=None, **extra):
    base = {'gross_margin': 0.4, 'op_margin': 0.2, 'dso': 60.0, 'current_ratio': 2.0, 'debt_ratio': 0.5}
    c = {'m': {**base, **(cur or {})}, 'loss': False, 'eq_neg': False, 'inv': 100, 'rev_ttm': 100, 'equation_gap': 0, 'assets': 1e12, **extra}
    p = {'m': {**base, **(prev or {})}, 'inv': 100, 'rev_ttm': 100}
    return c, p


def keys(c, p, stage='브랜드'):
    return [f['k'] for f in R.flags(c, p, stage)]


class FlagTest(unittest.TestCase):
    def test_nothing_when_healthy(self):
        self.assertEqual(keys(*pair()), [])

    def test_liquidity_boundary(self):
        self.assertEqual(keys(*pair({'current_ratio': 1.0})), [])
        self.assertEqual(keys(*pair({'current_ratio': 0.999})), ['liquidity'])

    def test_leverage_boundary(self):
        self.assertEqual(keys(*pair({'debt_ratio': 1.999})), [])
        self.assertEqual(keys(*pair({'debt_ratio': 2.0})), ['leverage'])

    def test_dso_boundary(self):
        self.assertEqual(keys(*pair({'dso': 69.9})), [])
        self.assertEqual(keys(*pair({'dso': 70.0})), ['receivable'])

    def test_inventory_boundary(self):
        self.assertEqual(keys(*pair(inv=109)), [])
        self.assertEqual(keys(*pair(inv=111)), ['inventory'])

    def test_margin_boundary(self):
        self.assertEqual(keys(*pair({'gross_margin': 0.3701})), [])
        self.assertEqual(keys(*pair({'gross_margin': 0.3699})), ['margin'])

    def test_sga_only_for_brand_with_flat_gross_margin(self):
        c, p = pair({'op_margin': 0.169})
        self.assertEqual(keys(c, p), ['sga'])
        self.assertEqual(keys(c, p, 'ODM·OEM'), [])
        self.assertEqual(keys(*pair({'op_margin': 0.171})), [])
        self.assertEqual(keys(*pair({'op_margin': 0.1, 'gross_margin': 0.38})), [])      # 매출총이익률이 ±1%p 밖

    def test_error_and_loss_come_first(self):
        c, p = pair({'current_ratio': 0.5}, loss=True, equation_gap=5e10)
        self.assertEqual(keys(c, p), ['error', 'loss', 'liquidity'])

    def test_small_rounding_gap_is_not_error(self):
        self.assertEqual(keys(*pair(equation_gap=1e8)), [])

    def test_thresholds_are_adjustable(self):
        c, p = pair({'current_ratio': 1.2})
        self.assertEqual([f['k'] for f in R.flags(c, p, th={**R.THRESHOLDS, 'current_ratio_min': 1.5})], ['liquidity'])


class BasisTest(unittest.TestCase):
    def test_consolidated_is_default(self):
        self.assertEqual(R.company({'CFS': reports(), 'OFS': reports()})['fs'], 'CFS')

    def test_separate_when_latest_has_no_consolidated(self):
        got = R.company({'CFS': reports(upto=(2025, 4)), 'OFS': reports()})
        self.assertEqual((got['fs'], got['q']), ('OFS', '2026Q3'))

    def test_separate_when_consolidated_history_too_short(self):
        got = R.company({'CFS': {(2026, '11014'): reports()[(2026, '11014')]}, 'OFS': reports()})
        self.assertEqual(got['fs'], 'OFS')

    def test_no_data(self):
        self.assertIsNone(R.company({'CFS': {}, 'OFS': {}}))

    def test_median_skips_missing(self):
        rows = [{'m': {'dso': 10}}, {'m': {'dso': None}}, {'m': {'dso': 30}}]
        self.assertEqual(R.medians(rows, ('dso',)), {'dso': 20})


class CollectTest(unittest.TestCase):
    def test_due(self):
        today, recent = date(2026, 12, 12), {(2026, '11014')}
        self.assertTrue(F.due(None, 2026, '11014', today, recent))
        self.assertFalse(F.due(('ok', '2026-12-10'), 2026, '11014', today, recent))
        self.assertTrue(F.due(('ok', '2026-12-01'), 2026, '11014', today, recent))      # 최근 칸은 7일마다(정정)
        self.assertFalse(F.due(('ok', '2025-01-01'), 2024, '11013', today, recent))
        self.assertTrue(F.due(('none', '2026-12-11'), 2026, '11014', today, recent))     # 갓 지난 분기는 하루 한 번
        self.assertFalse(F.due(('none', '2026-12-11'), 2024, '11013', today, recent))    # 오래 빈 칸은 30일

    def test_periods_only_past_quarter_ends(self):
        self.assertEqual(F.periods(date(2024, 7, 1)), [(2024, '11013'), (2024, '11012')])

    def test_correction_keeps_history_and_empty_does_not_erase(self):
        c = F.connect(Path(':memory:'))
        row = lambda v, r: [('BS', 1, 'ifrs-full_Assets', '자산총계', v, None, 'KRW', r)]
        F.save(c, 'A', 2026, '11014', 'CFS', 'ok', row(1, 'r1'), 'r1', '2026-11-14')
        F.save(c, 'A', 2026, '11014', 'CFS', 'ok', row(2, 'r2'), 'r2', '2026-12-01')
        F.save(c, 'A', 2026, '11014', 'CFS', 'none', [], None, '2026-12-08')
        self.assertEqual(c.execute('SELECT cur, rcept FROM fs_line').fetchall(), [(2.0, 'r2')])
        self.assertEqual(c.execute('SELECT cur, rcept FROM fs_hist').fetchall(), [(1.0, 'r1')])
        self.assertEqual(c.execute('SELECT status, rcept FROM fs_meta').fetchone(), ('ok', 'r2'))


class EpsTest(unittest.TestCase):
    def company(self, **kw):
        return R.company({'CFS': reports(flows={'eps': 100, **kw.pop('flows', {})}), 'OFS': {}}, **kw)

    def test_ttm_is_sum_of_four_quarters(self):
        self.assertEqual(self.company(flows={'ni_parent': 1000})['m']['eps'], 400)

    def test_share_count_jump_gives_no_value(self):
        data = reports(flows={'eps': 100, 'ni_parent': 1000})
        data[(2026, '11014')]['eps'] = (60, 260)                     # 같은 이익에 EPS 가 100 → 60 — 주식 수가 늘어난 분기
        got = R.company({'CFS': data})
        self.assertIsNone(got['m']['eps'])
        self.assertIn('주식 수', got['nm']['eps'])

    def test_one_quarter_eps_off_from_profit_gives_no_value(self):
        data = reports(flows={'eps': 100, 'ni_parent': 100000})
        data[(2026, '11014')]['eps'] = (3, 203)                      # 순이익은 그대로인데 EPS 만 3원 (원자료 오류)
        got = R.company({'CFS': data})
        self.assertIsNone(got['m']['eps'])

    def test_zero_total_is_read_as_missing(self):
        got = R.extract([line('BS', 'ifrs-full_Assets', '자산총계', 0), line('BS', 'ifrs-full_Liabilities', '부채총계', 0)])
        self.assertNotIn('assets', got)
        self.assertNotIn('liabilities', got)

    def test_missing_quarter_gives_no_value(self):
        data = reports(flows={'eps': 100})
        del data[(2026, '11013')]['eps']
        self.assertIsNone(R.company({'CFS': data})['m']['eps'])

    def test_extract_reads_basic_eps(self):
        got = R.extract([line('CIS', 'ifrs-full_BasicEarningsLossPerShare', '기본주당이익', 1551, 2000),
                         line('CIS', 'ifrs-full_DilutedEarningsLossPerShare', '희석주당이익', 1500)])
        self.assertEqual(got['eps'], (1551, 2000))

    def test_financial_company_hides_structure_ratios_and_their_flags(self):
        data = reports(bal={'liabilities': 9000, 'equity': 600, 'assets': 9600, 'cur_assets': 100, 'cur_liab': 250})
        plain = R.company({'CFS': data})
        self.assertIn('leverage', [f['k'] for f in plain['flags']])
        fin = R.company({'CFS': data}, financial=True)
        self.assertEqual(fin['flags'], [])
        self.assertIsNone(fin['m']['debt_ratio'])
        self.assertIsNotNone(fin['m']['roe'])
        self.assertEqual(fin['nm']['debt_ratio'], '금융업은 해당 없음')


class BuildTest(unittest.TestCase):
    def test_build_keys_by_code_and_blanks_foreign_currency_eps(self):
        import sqlite3
        import build_ratios as B
        c = sqlite3.connect(':memory:')
        c.executescript(F.SCHEMA)
        for y in (2025, 2026):
            for n, rp in enumerate(REPRT, 1):
                if (y, n) > (2026, 3):
                    continue
                for sj, aid, v in (('CIS', 'ifrs-full_Revenue', 100), ('CIS', 'ifrs-full_BasicEarningsLossPerShare', 5),
                                   ('BS', 'ifrs-full_Assets', 100)):
                    val = v * 4 if n == 4 and sj == 'CIS' else v
                    c.execute('INSERT INTO fs_line VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                              ('000001', y, rp, 'CFS', sj, 1, aid, 'x', val, None if n == 4 or sj == 'BS' else v * n, 'USD', 'r'))
        d = B.build(c, [{'c': '000001', 'n': '가', 'w': '화학'}, {'c': '000002', 'n': '나', 'w': '화학'}])
        self.assertEqual(list(d['rows']), ['000001'])
        self.assertIsNone(d['rows']['000001']['m']['eps'])
        self.assertIn('USD', d['rows']['000001']['nm']['eps'])
        self.assertEqual(d['universe'], 2)


if __name__ == '__main__':
    unittest.main(verbosity=1)
