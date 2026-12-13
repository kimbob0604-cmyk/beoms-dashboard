"""build_etf_track — ETF 트래커 계산(일간 등락, 스파크라인, PDF 정리, 비중 변화 pp 분류) 합성 데이터 시험"""
import unittest
from pathlib import Path

import build_etf_track as b

ROOT = Path(__file__).resolve().parent.parent
DAYS = ['2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04', '2026-12-07', '2026-12-08', '2026-12-09']
END = DAYS[-1]


def cfg(groups=None, issuers=None, **params):
    c = {'issuers': issuers if issuers is not None else {'KoAct': '삼성액티브자산운용', 'TIME': '타임폴리오자산운용'},
         'params': {**b.DEFAULT_PARAMS, 'spark_days': 5, 'periods': [1, 5], **params},
         'groups': groups or [{'id': 'g', 'name': '시험', 'etfs': ['A00001', 'P00001']}]}
    return c


def etf(name, cl=None, act=None, **kw):
    return {'n': name, 'cl': cl or [10000, 10100, 10200, 10150, 10300, 10250, 10400], 'nav': None, 'na': 123_456_000_000,
            'lv': None, 'issuer': kw.get('issuer'), 'brand': None, 'theme': None, 'delisted': kw.get('delisted'), 'act': act}


def raw(etfs, snap):
    return {'end': END, 'days': DAYS, 'etfs': etfs, 'snap': snap}


class NumberTest(unittest.TestCase):
    def test_round_half_up_and_no_negative_zero(self):
        assert b.rnd(0.005) == 0.01 and b.rnd(-0.005) == -0.01
        assert b.rnd(-0.004) == 0.0 and str(b.rnd(-0.004)) == '0.0'

    def test_daily_change(self):
        px, pd, prev, chg, pct = b.daily([100, 110, None, 99], ['d1', 'd2', 'd3', 'd4'])
        assert (px, pd, prev, chg, pct) == (99, 'd4', 110, -11, -10.0)

    def test_daily_without_previous_close(self):
        assert b.daily([None, None, 100], ['d1', 'd2', 'd3'])[2:] == (None, None, None)
        assert b.daily([None, None], ['d1', 'd2'])[0] is None

    def test_spark_skips_missing_days_and_reports_period(self):
        s = b.spark([1, 2, None, 4, 5], ['a', 'b', 'c', 'd', 'e'], 3)
        assert s['d'] == ['b', 'd', 'e'] and s['v'] == [2, 4, 5] and s['chg'] == 150.0 and s['n'] == 3


class HoldingTest(unittest.TestCase):
    def test_duplicates_are_summed_and_cash_is_other(self):
        rows = [['005930', '삼성전자', 10, 20.0, None], ['005930', '삼성전자', 5, 5.0, None],
                ['CASH', '원화예금', None, 3.0, None], ['KR4101000001', '코스피200 선물', 1, 2.0, None],
                ['NVDA', 'NVIDIA', 3, 10.0, None]]
        h, other, dup = b.clean(rows, 'X')
        assert h['005930']['w'] == 25.0 and h['005930']['q'] == 15 and dup == 1
        assert other == 5.0 and 'NVDA' in h          # 해외 종목은 코드 형식이 달라도 남긴다

    def test_weight_from_value_when_missing(self):
        h, _, _ = b.clean([['000001', 'A', 1, None, 300], ['000002', 'B', 1, None, 100]], 'X')
        assert h['000001']['w'] == 75.0 and h['000002']['w'] == 25.0

    def test_compare_date_falls_back_to_earlier_pdf(self):
        dates = ['2026-12-01', '2026-12-03', '2026-12-08']
        cal = b.calendar(DAYS, dates)
        assert b.compare_date(dates, '2026-12-08', 1, cal) == '2026-12-03'   # 12-07 PDF 없음 → 앞 PDF
        assert b.compare_date(dates, '2026-12-08', 5, cal) == '2026-12-01'
        assert b.compare_date(dates, '2026-12-08', 20, cal) is None

    def test_next_day_pdf_gets_a_calendar_slot(self):
        cal = b.calendar(DAYS, ['2026-12-10'])
        assert cal[-1] == '2026-12-10' and b.compare_date(['2026-12-09', '2026-12-10'], '2026-12-10', 1, cal) == '2026-12-09'


class DiffTest(unittest.TestCase):
    def h(self, **kw):
        return {c: {'n': n, 'w': w, 'q': q} for c, (n, w, q) in kw.items()}

    def test_four_kinds_threshold_and_order(self):
        prev = self.h(A=('가', 10.0, 100), B=('나', 5.0, 50), C=('다', 3.0, 30), D=('라', 2.0, 20), E=('마', 1.0, 10))
        now = self.h(A=('가', 10.05, 100), B=('나', 6.0, 60), C=('다', 2.951, 30), F=('바', 0.5, 5), E=('마', 0.7, 7))
        d = b.diff(now, prev, 0.05)
        assert [r[0] for r in d['up']] == ['B', 'A']          # |Δ| 큰 순, 경계값 +0.05 는 확대
        assert d['flat'] == 1                                  # C: −0.049 는 변화 작음
        assert [r[0] for r in d['down']] == ['E'] and d['down'][0][4] == -0.3
        assert d['new'] == [['F', '바', None, 0.5, 0.5, None, None]]
        assert d['out'] == [['D', '라', 2.0, None, -2.0, None, None]]

    def test_price_effect_shows_zero_quantity_change(self):
        d = b.diff(self.h(A=('가', 12.0, 100)), self.h(A=('가', 10.0, 100)), 0.05)
        assert d['up'][0][4] == 2.0 and d['up'][0][5] == 0.0   # 비중은 +2pp, 수량은 그대로 → 가격효과

    def test_name_change_keeps_old_name(self):
        d = b.diff(self.h(A=('새이름', 6.0, 10)), self.h(A=('옛이름', 5.0, 10)), 0.05)
        assert d['up'][0][1] == '새이름' and d['up'][0][6] == '옛이름'


class BuildTest(unittest.TestCase):
    def data(self, **kw):
        snap = {'A00001': {'2026-12-01': [['000001', '가', 100, 10.0, None], ['000002', '나', 50, 5.0, None]],
                           '2026-12-08': [['000001', '가', 120, 12.0, None], ['000003', '다', 30, 3.0, None],
                                          ['CASH', '현금', None, 1.0, None]]},
                'P00001': {'2026-11-20': [['000001', '가', 1, 30.0, None]]}}
        etfs = {'A00001': etf('KoAct 시험액티브', act=True), 'P00001': etf('KODEX 시험', act=None, issuer='삼성')}
        etfs.update(kw.get('extra', {}))
        return b.build(raw(etfs, snap), cfg(**kw.get('cfg', {})), built_at='2026-12-09T20:00:00')

    def test_card_fields(self):
        d = self.data()
        a = d['etfs']['A00001']
        assert a['mgr'] == '삼성액티브자산운용' and a['mgr_src'] == 'config' and a['act'] and a['act_src'] == 'kbj'
        assert (a['px'], a['pd'], a['chg'], a['pct']) == (10400, END, 150, 1.46)
        assert a['sp']['n'] == 5 and a['sp']['d'][0] == '2026-12-02' and a['na'] == 1235
        assert a['top'][0] == ['000001', '가', 12.0] and a['other'] == 1.0 and a['tot'] == 15.0 and a['n_hold'] == 2

    def test_active_changes_by_period(self):
        ch = self.data()['etfs']['A00001']['ch']
        assert ch['5']['cmp'] == '2026-12-01' and [r[0] for r in ch['5']['new']] == ['000003']
        assert [r[0] for r in ch['5']['out']] == ['000002'] and [r[0] for r in ch['5']['up']] == ['000001']
        assert ch['1']['cmp'] == '2026-12-01'          # 12-07 PDF 가 없어 앞 PDF 로 물러난다

    def test_passive_fallbacks_and_stale(self):
        p = self.data()['etfs']['P00001']
        assert p['act'] is False and p['act_src'] == 'name' and p['ch'] is None
        assert p['mgr'] == '삼성' and p['mgr_src'] == 'kbj' and p['stale'] is True

    def test_missing_and_delisted(self):
        d = self.data(extra={'Z00001': etf('없어진 ETF', delisted='2026-12-05')},
                      cfg={'groups': [{'id': 'g', 'name': '시험', 'etfs': ['A00001', 'Q00001', 'Z00001']}]})
        assert d['missing'] == ['Q00001'] and d['delisted'] == [['Z00001', '없어진 ETF', '2026-12-05']]
        assert d['groups'][0]['etfs'] == ['A00001'] and d['groups'][0]['hold_asof'] == '2026-12-08'

    def test_name_fallback_marks_active(self):
        e = etf('TIME 이름만액티브', act=None)
        assert b.active_of(e['n'], e) == (True, 'name')


class NoMiddleDotTest(unittest.TestCase):
    """ETF 탭에서 새로 만든 파일과 화면 문구에는 가운뎃점(U+00B7)을 쓰지 않는다"""
    FILES = ['build_etf_track.py', 'kbj_etf_track.py', 'etf_track_config.json', 'public/etf.html', 'public/js/etf.js',
             'public/css/etf.css', 'docs/etf-tracker-plan.md', 'tests/test_etf_track.py']

    def test_files(self):
        import re
        dot = chr(0xB7)
        for f in self.FILES:
            p = ROOT / f
            if p.exists():
                s = p.read_text(encoding='utf-8')
                if f.endswith('.html'):      # 공용 탭 줄은 sync_nav.py 가 모든 화면에 똑같이 쓴다 (기존 탭 이름은 이 작업 범위 밖)
                    s = re.sub(r'<nav class="tabs">.*?</nav>', '', s, flags=re.S)
                assert dot not in s, f

    def test_built_json(self):
        import json
        d = BuildTest().data()
        assert chr(0xB7) not in json.dumps(d, ensure_ascii=False)


if __name__ == '__main__':
    unittest.main()
