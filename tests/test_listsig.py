import json
import unittest

import listsig as L


class Extract(unittest.TestCase):
    def test_high(self):
        day = {'date': '2026-12-07', 'today': [{'c': '000080', 'ax': 'w52', 'n20': 3}, {'c': '003490', 'ax': 'd60', 'n20': 1}]}
        s = L.from_high(day)
        self.assertEqual(s[0]['id'], 'high:000080:2026-12-07')
        self.assertEqual(s[0]['t'], '52주 신고가 · 3번째')
        self.assertEqual(s[1]['t'], '60일 신고가')
        self.assertTrue(all(x['g'] == 'px' for x in s))

    def test_flow_buy_only(self):
        day = {'date': '2026-12-07', 'sig_streak': 3, 'sig': {'dual_buy': ['011200'], 'dual_sell': ['000660'], 'streak_buy': ['051910'], 'reversal': ['053800']}}
        s = L.from_flow(day)
        self.assertEqual([x['c'] for x in s], ['011200', '051910'])

    def test_home_spike_up_days_and_target(self):
        home = {'date': '2026-12-07', 'spike': {'d': None, 'list': [{'c': 'A', 'ch': 19.3, 'x': 69.3}, {'c': 'B', 'ch': -5.0, 'x': 10}]},
                'tgt': {'up': [{'c': 'C', 'd': '2026-12-04', 'b': '신한', 'r': 0.158}, {'c': 'D', 'd': '2026-12-04', 'b': 'iM', 'r': 0.02}]}}
        s = L.from_home(home)
        self.assertEqual([(x['c'], x['k']) for x in s], [('A', 'spike'), ('C', 'tgt_up')])
        self.assertEqual(s[0]['d'], '2026-12-07')
        self.assertEqual(s[1]['t'], '목표가 +16% (신한)')

    def test_growth_revision_threshold(self):
        def st(c, m1):
            return {'c': c, 'k': {'y0': {'op': {'m1': m1}}}}
        g = {'date': '2026-12-05', 'cns_date': '2026-12-04', 'stocks': [st('A', 0.12), st('B', 0.01), st('C', -0.08), {'c': 'D', 'k': {}}]}
        s = L.from_growth(g)
        self.assertEqual([(x['c'], x['g'], x['k']) for x in s], [('A', 'num', 'rev_up'), ('C', 'warn', 'rev_dn')])
        self.assertEqual(s[0]['id'], 'rev_up:A')          # 상태 신호: id 에 날짜 없음
        self.assertEqual(s[0]['d'], '2026-12-04')

    def test_earn(self):
        day = {'date': '2026-11-20', 'cards': [{'c': 'A', 'per': '2026Q3', 'rd': '2026-11-23', 'case': 'both'},
                                               {'c': 'B', 'per': '2026Q3', 'case': 'miss'}, {'c': 'C', 'per': '2026Q3', 'case': 'inline'}]}
        s = L.from_earn(day)
        self.assertEqual([(x['c'], x['g'], x['d']) for x in s], [('A', 'num', '2026-11-23'), ('B', 'warn', '2026-11-20')])

    def test_dart(self):
        day = {'date': '2026-12-07', 'items': [
            {'no': '1', 'k': 'contract', 'c': 'A', 'd': {'pct': 9.25}},
            {'no': '2', 'k': 'contract', 'c': 'B', 'd': {'pct': 31.0}},
            {'no': '3', 'k': 'rights', 'c': 'C', 'd': {}},
            {'no': '4', 'k': 'ir', 'c': 'D', 'd': None},
            {'no': '5', 'k': 'cancel', 'c': 'E', 'd': {}},
            {'no': '6', 'k': 'dividend', 'c': 'F', 'd': {}},
            {'no': '7', 'k': 'rights', 'c': 'G', 't': '[기재정정]유상증자결정(종속회사의주요경영사항)', 'd': {}},
            {'no': '8', 'k': 'contract', 'c': 'H', 't': '단일판매ㆍ공급계약체결(자회사의 주요경영사항)', 'd': {'pct': 40.0}}]}
        s = L.from_dart(day)
        self.assertEqual([(x['c'], x['g']) for x in s], [('B', 'num'), ('C', 'warn'), ('D', 'meet'), ('E', 'evt')])

    def test_visits_window(self):
        v = {'cos': [{'c': 'A', 'last': '2026-12-07', 'notes': [{'d': '2026-12-07'}, {'d': '2026-11-20'}, {'d': '2026-09-01'}]},
                     {'c': 'B', 'last': '2026-09-01', 'notes': [{'d': '2026-09-01'}]}]}
        s = L.from_visits(v, '2026-12-08')
        self.assertEqual(len(s), 1)
        self.assertEqual(s[0]['t'], '탐방·자료 2건 (30일)')

    def test_turn(self):
        t = {'date': '2026-12-04',
             'peak': [{'c': 'A', 'd': '2026-12-03', 'k': 'sellon', 't': '셀온 후보 · 거래대금 10배'}],
             'empty': [{'c': 'B', 'd': '2026-12-04', 't': '소외주 · 조짐 거래대금 회복'}, {'c': 'C', 'd': '2026-12-04', 't': '소외주 · 1년 대비 거래대금 24%'}],
             'empty_rows': [{'c': 'B', 'signs': ['vol']}, {'c': 'C', 'signs': []}]}
        s = L.from_turn(t)
        self.assertEqual([(x['c'], x['g'], x['k']) for x in s], [('A', 'warn', 'peak_sellon'), ('B', 'px', 'empty')])   # 조짐 없는 C 는 뺀다
        self.assertEqual(L.tier(x['g'] for x in s if x['c'] == 'B'), 3)
        self.assertIsNone(L.tier(x['g'] for x in s if x['c'] == 'A'))                                                  # 경고만으로는 리스트에 못 든다
        self.assertEqual(L.from_turn({}), [])

    def test_thesis(self):
        t = {'alerts': [{'c': 'A', 'd': '2026-12-07', 'k': 'rev', 'tone': 'good', 't': '27E 영업이익 추정 2회 연속 상향'},
                        {'c': 'A', 'd': '2026-11-14', 'k': 'accel', 'tone': 'bad', 't': '영업이익 전년비 둔화'},
                        {'c': 'B', 'd': '2026-12-05', 'k': 'band', 'tone': 'check', 't': '시총 Bull 위'}]}
        s = L.from_thesis(t)
        self.assertEqual([(x['c'], x['g'], x['k']) for x in s], [('A', 'num', 'thesis_rev'), ('A', 'warn', 'thesis_accel'), ('B', 'warn', 'thesis_band')])
        self.assertEqual([bool(x.get('priv')) for x in s], [False, False, True])
        row = {'c': 'B', 'tier': 1, 'sig': [], 'warn': [s[2]], 'n': 'b'}
        self.assertEqual(L.public_view({'stocks': [row]})['stocks'][0]['warn'], [])        # 밴드 알림은 공개판에 안 나간다

    def test_rebal(self):
        r = {'event': {'id': '2026-12', 'announced': '2026-11-18', 'effective': '2026-12-11'},
             'idx': {'K200': {'name': '코스피200', 'new': [{'c': 'A'}], 'out': [{'c': 'B'}]}}}
        s = L.from_rebal(r)
        self.assertEqual([(x['c'], x['g'], x['until']) for x in s], [('A', 'evt', '2026-12-11'), ('B', 'warn', '2026-12-11')])
        self.assertEqual(s[0]['t'], '코스피200 편입 (12/11)')

    def test_pqc_pass_links_and_signal_rows(self):
        p = {'asof': '2026-12-07', 'series': {'x': {'name': '변압기 수출'}},
             'companies': [{'code': 'A', 'links': [{'sid': 'x', 'pass': True, 'state': '바닥 탈출', 'last': '2026-10'},
                                                   {'sid': 'x', 'pass': False, 'state': '개선', 'last': '2026-10'}]},
                           {'code': 'B', 'links': [{'sid': 'x', 'pass': True, 'state': '악화', 'last': '2026-10'}]}],
             'signals': [{'id': 's1', 'name': '계열 모멘텀 · 시총 부진', 'rows': [{'code': 'C', 'sid': 'x', 'last': '2026-10'}]}]}
        s = L.from_pqc(p)
        self.assertEqual([(x['c'], x['g'], x['k']) for x in s], [('A', 'biz', 'pqc'), ('B', 'warn', 'pqc_bad'), ('C', 'biz', 'pqc_sig')])
        self.assertEqual(s[0]['t'], '변압기 수출 바닥 탈출 (2026-10)')

    def test_consumer_locked_source(self):
        c = {'date': '2026-12-07', 'last_ym': '2026-10',
             'stocks': [{'c': 'A', 'nc': {'q': '2026Q4', 'yoy': 0.25}}, {'c': 'B', 'nc': {'q': '2026Q4', 'yoy': 0.02}}, {'c': 'C', 'nc': None}],
             'surge': [{'label': '기초·메이크업', 'hs6': '330499', 'sgg': '강남구', 'yoy3': 0.795, 'stocks': ['동국제약', '없는회사']}]}
        s = L.from_consumer(c, {'동국제약': '086450'})
        self.assertEqual([(x['c'], x['k']) for x in s], [('A', 'cons_nc'), ('086450', 'cons_surge')])
        self.assertTrue(all(x['src'] == 'consumer' and x['pub'] for x in s))

    def test_ipo(self):
        i = {'today': '2026-12-07',
             'unlocks': [{'d': '2026-12-15', 'c': 'A', 'pct': 0.157}, {'d': '2026-12-30', 'c': 'B', 'pct': 0.2},
                         {'d': '2026-12-10', 'c': 'C', 'pct': 0.01}, {'d': '2026-11-30', 'c': 'D', 'pct': 0.3}],
             'listed': [{'c': 'E', 'td': 5, 'rank': 20, 'rank_cut': 30}, {'c': 'F', 'td': 5, 'rank': 977, 'rank_cut': 30},
                        {'c': 'G', 'td': 40, 'rank': 10, 'rank_cut': 30}]}
        s = L.from_ipo(i, '2026-12-08')
        self.assertEqual([(x['c'], x['k']) for x in s], [('A', 'unlock'), ('E', 'ipo_idx')])
        self.assertEqual(s[0]['until'], '2026-12-15')


class Book(unittest.TestCase):
    def test_merge_keeps_latest_date_and_first_seen(self):
        old = [{'id': 'rev_up:A', 'c': 'A', 'g': 'num', 'k': 'rev_up', 'd': '2026-12-01', 't': '+5%', 'f': '2026-11-20'}]
        new = [L.sig('rev_up:A', 'A', 'num', 'rev_up', '2026-12-04', '+7%'), L.sig('high:A:2026-12-04', 'A', 'px', 'high', '2026-12-04', 'x')]
        b = L.merge(old, new)
        self.assertEqual((b['rev_up:A']['d'], b['rev_up:A']['f'], b['rev_up:A']['t']), ('2026-12-04', '2026-11-20', '+7%'))
        self.assertEqual(b['high:A:2026-12-04']['f'], '2026-12-04')

    def test_merge_does_not_move_date_back(self):
        old = [{'id': 'x', 'c': 'A', 'g': 'num', 'k': 'k', 'd': '2026-12-05', 't': 'a'}]
        b = L.merge(old, [L.sig('x', 'A', 'num', 'k', '2026-12-01', 'b')])
        self.assertEqual(b['x']['d'], '2026-12-05')

    def test_active_window_and_until(self):
        book = [{'id': '1', 'd': '2026-11-01'}, {'id': '2', 'd': '2026-11-20'}, {'id': '3', 'd': '2026-10-01', 'until': '2026-12-11'},
                {'id': '4', 'd': '2026-10-01', 'until': '2026-12-01'}]
        self.assertEqual([s['id'] for s in L.active(book, '2026-11-10', '2026-12-08')], ['2', '3'])


class Tier(unittest.TestCase):
    def test_rules(self):
        self.assertEqual(L.tier(['num', 'px']), 1)
        self.assertEqual(L.tier(['biz', 'px', 'warn']), 1)
        self.assertEqual(L.tier(['num']), 2)
        self.assertEqual(L.tier(['biz', 'meet']), 2)
        self.assertEqual(L.tier(['px']), 3)
        self.assertEqual(L.tier(['meet']), 3)
        self.assertEqual(L.tier(['evt', 'warn']), 3)
        self.assertIsNone(L.tier(['warn']))
        self.assertIsNone(L.tier([]))

    def test_weak_only_is_out(self):
        info = {'A': {'n': '가', 'mc': 5000}, 'B': {'n': '나', 'mc': 5000}}
        sigs = [L.sig('1', 'A', 'meet', 'ir', '2026-12-01', 'IR'), L.sig('2', 'B', 'meet', 'ir', '2026-12-01', 'IR'),
                L.sig('3', 'B', 'meet', 'visit', '2026-12-02', '탐방')]
        r = L.rows(sigs, info, 1000)
        self.assertEqual([x['c'] for x in r], ['B'])
        self.assertEqual(len(r[0]['sig']), 2)                         # 칩에는 IR 도 보인다
        self.assertEqual(r[0]['last'], '2026-12-02')

    def test_collapse_repeats(self):
        ss = [L.sig('a', 'A', 'px', 'dual', '2026-12-01', 'd'), L.sig('b', 'A', 'px', 'dual', '2026-12-03', 'd'),
              L.sig('c', 'A', 'px', 'dual', '2026-11-20', 'd'), L.sig('d', 'A', 'px', 'high', '2026-12-02', 'h'),
              L.sig('e', 'A', 'num', 'earn_beat', '2026-11-15', 'e'), L.sig('f', 'A', 'num', 'tgt_up', '2026-12-04', 't1'),
              L.sig('g', 'A', 'num', 'tgt_up', '2026-12-01', 't2')]
        c = L.collapse(ss)
        self.assertEqual([(x['id'], x.get('n')) for x in c], [('f', None), ('b', 3), ('d', None), ('g', None), ('e', None)])

    def test_priced(self):
        self.assertEqual(L.priced(0.20, 0.08), 0.4)                  # 추정 +20%, 시장 대비 +8% → 덜 반영
        self.assertEqual(L.priced(0.10, -0.05), -0.5)
        self.assertIsNone(L.priced(0.01, 0.3))       # 추정이 거의 안 변함
        self.assertIsNone(L.priced(-0.2, -0.3))      # 하향
        self.assertIsNone(L.priced(None, 0.1))

    def test_rows(self):
        info = {'A': {'n': '가', 'mc': 50000, 'r3': 0.2, 'mc3': -0.1, 'rel3': 0.1}, 'B': {'n': '나', 'mc': 2000}, 'C': {'n': '다', 'mc': 500},
                'D': {'n': '라', 'mc': 9000}}
        sigs = [L.sig('1', 'A', 'num', 'rev_up', '2026-12-04', 'a'), L.sig('2', 'A', 'px', 'high', '2026-12-07', 'b'),
                L.sig('3', 'A', 'warn', 'cb', '2026-12-05', 'c'),
                L.sig('4', 'B', 'px', 'high', '2026-12-07', 'b'), L.sig('5', 'C', 'num', 'rev_up', '2026-12-04', 'a'),
                L.sig('6', 'D', 'warn', 'rev_dn', '2026-12-04', 'a'), L.sig('7', 'Z', 'px', 'high', '2026-12-07', 'b')]
        r = L.rows(sigs, info, 1000)
        self.assertEqual([(x['c'], x['tier']) for x in r], [('A', 1), ('B', 3)])      # C 시총 미달, D 경고만, Z 정보 없음
        a = r[0]
        self.assertTrue(a['big'])
        self.assertEqual([s['id'] for s in a['sig']], ['2', '1'])                     # 최근 순
        self.assertEqual([s['id'] for s in a['warn']], ['3'])
        self.assertEqual(a['last'], '2026-12-07')
        self.assertEqual(a['pr'], 0.5)                                                # 시장 대비 값(rel3)을 쓴다
        self.assertEqual(a['ng'], 2)

    def test_public_view_strips_locked_numbers(self):
        data = {'stocks': [{'c': 'A', 'sig': [L.sig('1', 'A', 'biz', 'cons_nc', '2026-12-07', '매출 +25%', src='consumer', pub='매출 증가'),
                                               L.sig('2', 'A', 'px', 'high', '2026-12-07', '52주 신고가')],
                            'warn': [L.sig('3', 'A', 'warn', 'unlock', '2026-12-07', '해제 12/15 · 16%', src='ipo', pub='해제 12/15')]}]}
        p = L.public_view(data)['stocks'][0]
        self.assertEqual(p['sig'][0]['t'], '매출 증가')
        self.assertEqual(p['sig'][0]['lock'], 'consumer')
        self.assertNotIn('src', p['sig'][0])
        self.assertEqual(p['sig'][1]['t'], '52주 신고가')
        self.assertEqual(p['warn'][0]['t'], '해제 12/15')
        self.assertEqual(data['stocks'][0]['sig'][0]['t'], '매출 +25%')               # 원본은 그대로


class Notes(unittest.TestCase):
    """내 메모·티어 고정 (3단계): 사람이 고정한 티어가 이기고, 공개판에는 절대 안 나간다"""

    def setUp(self):
        self.info = {'A': {'n': '가', 'mc': 50000, 'mk': 'KOSPI'}, 'B': {'n': '나', 'mc': 2000, 'mk': 'KOSDAQ'},
                     'C': {'n': '다', 'mc': 700, 'mk': 'KOSDAQ'}, 'D': {'n': '라', 'mc': 9000, 'mk': 'KOSPI'}}
        self.sigs = [L.sig('1', 'A', 'num', 'rev_up', '2026-12-04', 'a'), L.sig('2', 'A', 'px', 'high', '2026-12-07', 'b'),
                     L.sig('3', 'B', 'px', 'high', '2026-12-07', 'b'), L.sig('4', 'C', 'px', 'high', '2026-12-07', 'b')]
        self.base = L.rows(self.sigs, self.info, 1000)             # A 1티어, B 3티어 (C 는 시총 미달)

    def apply(self, notes):
        return {r['c']: r for r in L.apply_notes(self.base, notes, self.sigs, self.info)}

    def test_pin_beats_auto(self):
        r = self.apply({'A': {'tier': 3, 'status': '공부 중'}, 'B': {'tier': 1}})
        self.assertEqual((r['A']['tier'], r['A']['auto'], r['A']['pin']), (3, 1, 3))
        self.assertEqual((r['B']['tier'], r['B']['auto'], r['B']['pin']), (1, 3, 1))
        self.assertEqual(r['B']['sig'][0]['k'], 'high')                    # 신호는 그대로 보인다

    def test_no_note_keeps_auto(self):
        r = self.apply({})
        self.assertEqual((r['A']['tier'], r['A']['auto']), (1, 1))
        self.assertNotIn('note', r['A'])
        self.assertNotIn('pin', r['A'])

    def test_note_without_pin_keeps_auto_tier(self):
        r = self.apply({'A': {'status': '보유', 'why': '메모'}})
        self.assertEqual(r['A']['tier'], 1)
        self.assertEqual(r['A']['note']['why'], '메모')
        self.assertNotIn('pin', r['A'])

    def test_excluded_goes_out(self):
        r = self.apply({'A': {'status': '제외', 'tier': 1}})
        self.assertEqual((r['A']['tier'], r['A']['out'], r['A']['auto']), (0, 'ex', 1))
        self.assertNotIn('pin', r['A'])

    def test_memo_only_and_pinned_without_signal(self):
        r = self.apply({'D': {'status': '공부 전'}, 'Z': {'tier': 2}})
        self.assertEqual((r['D']['tier'], r['D']['out'], r['D']['auto']), (0, 'memo', None))
        self.assertNotIn('Z', r)                                            # 정보 없는 코드는 붙일 데가 없다
        r2 = self.apply({'D': {'tier': 2}})
        self.assertEqual((r2['D']['tier'], r2['D']['pin'], r2['D']['quiet']), (2, 2, True))
        self.assertEqual(r2['D']['sig'], [])

    def test_below_min_mc_noted_stock_keeps_signals(self):
        r = self.apply({'C': {'tier': 2}})
        self.assertEqual((r['C']['tier'], r['C']['auto']), (2, None))
        self.assertEqual(len(r['C']['sig']), 1)

    def test_sorted_zero_last(self):
        out = L.apply_notes(self.base, {'D': {'status': '공부 전'}, 'B': {'tier': 1}}, self.sigs, self.info)
        self.assertEqual([(r['c'], r['tier']) for r in out], [('A', 1), ('B', 1), ('D', 0)])

    def test_public_view_never_has_notes_or_pins(self):
        notes = {'A': {'tier': 3, 'why': '비밀 메모 문장', 'ask': '비밀 질문', 'next': '비밀 행동', 'status': '보유'},
                 'B': {'status': '제외', 'why': '또 다른 비밀'}, 'C': {'tier': 1, 'why': '시총 미달 종목 메모'}, 'D': {'status': '공부 전', 'why': '메모만'}}
        full = {'counts': {'1': 1, '2': 0, '3': 1},
                'stocks': L.apply_notes(self.base, notes, self.sigs, self.info)}
        pub = L.public_view(full)
        text = json.dumps(pub, ensure_ascii=False)
        for secret in ('비밀', '메모만', '시총 미달 종목 메모', '"note"', '"pin"', '"quiet"', '"out"', '"auto"'):
            self.assertNotIn(secret, text)
        self.assertEqual([(r['c'], r['tier']) for r in pub['stocks']], [('A', 1), ('B', 3)])     # 자동 티어 그대로, 자동 리스트에 없던 C·D 는 빠짐
        self.assertEqual(pub['counts'], {'1': 1, '2': 0, '3': 1})
        self.assertIn('note', full['stocks'][0])                                                  # 원본(이 컴퓨터용)에는 남아 있다


if __name__ == '__main__':
    unittest.main()
