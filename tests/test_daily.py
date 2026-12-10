"""daily.py 가 잠든 맥(DarkWake)에서 줄줄이 실패하지 않고 깰 때까지 기다리는지 (2026-12-02)"""

import io
import unittest
from unittest import mock

import requests

import daily
from collectors import krx


class FakeClock:
    """wall = 벽시계(time.time), up = 깨어 있던 시간(time.monotonic, 잠든 동안 멈춤)"""

    def __init__(self):
        self.wall = 1_000_000.0
        self.up = 100.0
        self.naps = []          # sleep() 을 부를 때마다 하나씩 꺼내 그만큼 '잠든' 시간을 벽시계에만 더한다

    def time(self):
        return self.wall

    def monotonic(self):
        return self.up

    def sleep(self, dt):
        self.wall += dt
        self.up += dt
        if self.naps:
            self.wall += self.naps.pop(0)


class WaitAwakeTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        p = mock.patch.object(daily, 'time', self.clock)
        p.start()
        self.addCleanup(p.stop)
        daily._marks = daily._now_marks()

    def test_awake_and_online_passes_quietly(self):
        log = io.StringIO()
        with mock.patch.object(daily, 'online', return_value=True):
            self.assertTrue(daily.wait_awake(log, '시작'))
        self.assertEqual(log.getvalue(), '')
        waited = self.clock.wall - 1_000_000.0
        self.assertGreaterEqual(waited, daily.AWAKE_STABLE)
        self.assertLess(waited, daily.AWAKE_STABLE + 30)

    def test_darkwake_naps_reset_the_stable_window(self):
        # DarkWake: 몇 초 깨고 길게 잔다 → 잠들 때마다 처음부터 다시 센다
        self.clock.naps = [600, 0, 900, 0, 0, 1200]
        log = io.StringIO()
        with mock.patch.object(daily, 'online', return_value=True):
            self.assertTrue(daily.wait_awake(log, '시작'))
        self.assertIn('깰 때까지 기다림', log.getvalue())
        self.assertIn('이어서 진행', log.getvalue())
        self.assertEqual(self.clock.naps, [])   # 마지막 잠 뒤에도 AWAKE_STABLE 을 채웠다

    def test_offline_gives_up_after_max(self):
        log = io.StringIO()
        with mock.patch.object(daily, 'online', return_value=False):
            self.assertFalse(daily.wait_awake(log, '시작'))
        self.assertIn('건너뜀', log.getvalue())

    def test_run_retries_step_that_failed_while_asleep(self):
        codes = iter([3, 0])

        def fake_exec(step, args, log, cwd):
            self.clock.wall += 3600    # 단계 도중 한 시간 잠듦
            return next(codes)

        log = io.StringIO()
        with mock.patch.object(daily, 'online', return_value=True), \
                mock.patch.object(daily, '_exec', side_effect=fake_exec) as ex:
            self.assertEqual(daily.run('네이버', ['collect_naver.py', 'all'], log), 0)
        self.assertEqual(ex.call_count, 2)
        self.assertIn('다시 실행', log.getvalue())

    def test_run_does_not_retry_real_failure(self):
        log = io.StringIO()
        with mock.patch.object(daily, 'online', return_value=True), \
                mock.patch.object(daily, '_exec', return_value=3) as ex:
            self.assertEqual(daily.run('네이버', ['collect_naver.py', 'all'], log), 3)
        self.assertEqual(ex.call_count, 1)

    def test_run_raises_when_never_wakes(self):
        log = io.StringIO()
        with mock.patch.object(daily, 'online', return_value=False):
            with self.assertRaises(daily.Asleep):
                daily.run('가격', ['collect_prices.py'], log)


class KrxRetryTest(unittest.TestCase):
    def test_retries_connection_errors(self):
        ok = mock.Mock(status_code=200)
        ok.json.return_value = {'OutBlock_1': []}
        session = mock.Mock()
        session.get.side_effect = [requests.ConnectionError('dns'), requests.ReadTimeout('slow'), ok]
        with mock.patch.object(krx.time, 'sleep') as sl:
            self.assertEqual(krx.fetch_daily(session, 'k', '20261201', 'KOSPI'), [])
        self.assertEqual(session.get.call_count, 3)
        self.assertEqual(sl.call_count, 2)

    def test_gives_up_after_retries(self):
        session = mock.Mock()
        session.get.side_effect = requests.ConnectionError('dns')
        with mock.patch.object(krx.time, 'sleep'):
            with self.assertRaises(requests.ConnectionError):
                krx.fetch_daily(session, 'k', '20261201', 'KOSPI')
        self.assertEqual(session.get.call_count, len(krx.RETRY_WAITS) + 1)


if __name__ == '__main__':
    unittest.main()
