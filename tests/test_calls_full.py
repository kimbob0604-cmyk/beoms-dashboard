import unittest

import calls_full


class CallsFullTest(unittest.TestCase):
    def test_paragraphs_split(self):
        self.assertEqual(calls_full.paragraphs('a\n\nb\nc\n'), ['a', 'b', 'c'])

    def test_translate_keeps_count_and_retries(self):
        calls = {'n': 0}
        def ask(prompt):
            calls['n'] += 1
            return {'paras': ['하나']} if calls['n'] == 1 else {'paras': ['하나', '둘']}
        self.assertEqual(calls_full.translate(['one', 'two'], ask), ['하나', '둘'])

    def test_translate_fails_on_count_mismatch(self):
        with self.assertRaises(ValueError):
            calls_full.translate(['one', 'two'], lambda p: {'paras': ['하나']})

    def test_missing_numbers(self):
        self.assertEqual(calls_full.missing_numbers(['Revenue $3.5B, up 12%'], ['매출 12% 증가']), [1])
        self.assertEqual(calls_full.missing_numbers(['Revenue $3.5B'], ['매출 $3.5B']), [])


if __name__ == '__main__':
    unittest.main()
