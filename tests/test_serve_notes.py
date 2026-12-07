import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

import list_notes as LN
import serve as S


class Handle(unittest.TestCase):
    def test_put_del_bulk(self):
        n = {}
        r = S.handle_note({'op': 'put', 'c': '005930', 'why': '가', 'tier': 2}, n, '2026-12-08')
        self.assertEqual((r['ok'], n['005930']['tier']), (True, 2))
        self.assertTrue(S.handle_note({'op': 'del', 'c': '005930'}, n)['removed'])
        n['000660'] = {'status': '보유'}
        r = S.handle_note({'op': 'bulk', 'items': [{'c': '000660', 'why': '덮지 않음'}, {'c': '005930', 'why': '관심종목에서', 'status': '공부 전'}]}, n)
        self.assertEqual(r['added'], ['005930'])
        self.assertNotIn('why', n['000660'])
        S.handle_note({'op': 'put', 'c': '005930', 'next': '문의', 'due': '2026-12-10'}, n)
        r = S.handle_note({'op': 'done', 'c': '005930', 'memo': '함'}, n, '2026-12-11')
        self.assertEqual(r['note']['hist'][0]['t'], '문의')
        with self.assertRaises(ValueError):
            S.handle_note({'op': 'done', 'c': '000660'}, n)
        S.handle_note({'op': 'del', 'c': '005930'}, n)
        for bad in ({'op': 'x'}, {'op': 'put', 'c': 'zz'}, {'op': 'bulk', 'items': 'a'}, {'op': 'bulk', 'items': ['a']}, {'op': 'bulk', 'items': [1]},
                    {'op': 'put', 'c': '005930', 'why': ['x']}, {'op': 'done', 'c': '005930', 'memo': {'a': 1}},
                    {'op': 'bulk', 'items': [{'c': '005930', 'why': {'a': 1}}]}):
            with self.assertRaises(ValueError):
                S.handle_note(bad, {})

    def test_host_check(self):
        self.assertTrue(S._host_ok('127.0.0.1:8765'))
        self.assertTrue(S._host_ok('http://localhost:8765'))
        self.assertFalse(S._host_ok('evil.com'))
        self.assertFalse(S._host_ok('http://127.0.0.1.evil.com'))
        self.assertFalse(S._host_ok(''))


class Live(unittest.TestCase):
    """실제 서버를 임시 포트·임시 파일로 띄워서"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.old = LN.FILE
        LN.FILE = Path(cls.tmp.name) / '.private' / 'list_notes.json'
        import functools
        import http.server
        cls.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(S.Handler, directory=cls.tmp.name))
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        LN.FILE = cls.old
        cls.tmp.cleanup()

    def call(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        h = {'Content-Type': 'application/json'} if body is not None else {}
        h.update(headers or {})
        c.request(method, path, json.dumps(body) if body is not None else None, h)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, (json.loads(data) if r.getheader('Content-Type', '').startswith('application/json') else data)

    def test_roundtrip_writes_only_notes_file(self):
        st, r = self.call('POST', '/api/list_note', {'op': 'put', 'c': '005930', 'why': '가', 'tier': 1})
        self.assertEqual((st, r['ok']), (200, True))
        st, r = self.call('GET', '/api/list_notes')
        self.assertEqual(r['stocks']['005930']['tier'], 1)
        files = sorted(p.name for p in Path(self.tmp.name).rglob('*') if p.is_file())
        self.assertEqual(files, ['list_notes.json'])
        self.assertEqual(self.call('POST', '/api/list_note', {'op': 'del', 'c': '005930'})[0], 200)

    def test_rejects(self):
        self.assertEqual(self.call('POST', '/api/list_note', {'op': 'put', 'c': '005930'}, {'Origin': 'https://evil.com'})[0], 403)
        self.assertEqual(self.call('POST', '/api/list_note', {'op': 'put', 'c': '005930'}, {'Host': 'evil.com'})[0], 403)
        self.assertEqual(self.call('GET', '/api/list_notes', None, {'Origin': 'https://evil.com'})[0], 403)
        self.assertEqual(self.call('POST', '/api/list_note', {'op': 'put', 'c': '005930'}, {'Content-Type': 'text/plain'})[0], 415)
        self.assertEqual(self.call('POST', '/api/list_note', {'op': 'put', 'c': 'bad'})[0], 400)
        self.assertEqual(self.call('POST', '/other', {'a': 1})[0], 404)
        self.assertFalse(LN.FILE.exists() and '005930' in LN.load())


if __name__ == '__main__':
    unittest.main()
