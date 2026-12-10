"""
대시보드 로컬 서버: public/ 을 http://127.0.0.1:8765 로 연다.
수집 데이터는 재배포 금지라 이 컴퓨터에서만 접속되게 127.0.0.1 에만 붙는다.

공부 리스트 메모 저장 주소 두 개만 읽고 쓴다 (그 밖의 POST 는 거절):
  GET  /api/list_notes   → {"stocks": {코드: 메모}}                      (.private/list_notes.json)
  POST /api/list_note    → {"op":"put","c":코드, …항목} | {"op":"del","c":코드} | {"op":"done","c":코드,"memo":…} | {"op":"bulk","items":[{"c":…, …}]}
내 수익률(2026-12-09): GET /api/pnl[?refresh=1] → 키움 잔고 × 장중 시세 (pnl.view, .private/pnl/). 조회만 한다.
  GET /api/pnl_chart?c=코드 → 그 종목 일봉 + 내 매수·매도 타점 (pnl.chart_view)
127.0.0.1 요청만 받고(Host·Origin 도 로컬이어야 함), 쓰는 파일은 .private/list_notes.json 과 .private/pnl/ 뿐이다.
공개 사이트(정적 호스팅)에는 이 주소가 없어서 화면이 입력 칸을 숨긴다.

  python3 serve.py            # 기본 포트 8765
  python3 serve.py 9000
"""

import functools
import json
import os
import http.server
import sys
import threading
from pathlib import Path
from urllib.parse import urlparse

import list_notes as LN

ROOT = Path(__file__).parent / 'public'
NOTE_LOCK = threading.Lock()
MAX_BODY = 200_000        # 바이트 (관심종목 한꺼번에 옮겨도 이 안)


def _host_ok(value: str) -> bool:
    """Host·Origin 머리글이 로컬 주소인지 (DNS 리바인딩·다른 사이트에서 몰래 보내기 막기)"""
    h = urlparse(value if '//' in value else f'//{value}').hostname or ''
    return h in ('127.0.0.1', 'localhost', '::1')


def _text_only(d: dict):
    """글 칸에 목록·객체가 오면 거절한다 (그대로 문자열로 굳어 저장되지 않게)"""
    for k in ('c', 'why', 'ask', 'cond', 'next', 'due', 'status', 'memo'):
        if isinstance(d.get(k), (list, dict)):
            raise ValueError(f'{k} 는 글이어야 합니다')


def handle_note(op_body: dict, notes: dict, today: str = None) -> dict:
    """저장 요청 한 건을 notes 에 반영하고 응답 내용을 돌려준다 (파일은 부르는 쪽이 쓴다). 잘못되면 ValueError"""
    op = op_body.get('op')
    _text_only(op_body)
    if op == 'put':
        fields = {k: v for k, v in op_body.items() if k not in ('op', 'c')}
        n = LN.put(notes, op_body.get('c'), fields, today)
        return {'ok': True, 'c': LN.norm_code(op_body['c']), 'note': n}
    if op == 'del':
        return {'ok': True, 'c': LN.norm_code(op_body.get('c')), 'removed': LN.remove(notes, op_body.get('c'))}
    if op == 'done':                           # 다음 행동 끝냄 (기록에 남기고 다음 행동·날짜 비움)
        try:
            n = LN.done(notes, op_body.get('c'), op_body.get('memo', ''), today)
        except KeyError as e:
            raise ValueError(e.args[0])
        return {'ok': True, 'c': LN.norm_code(op_body['c']), 'note': n}
    if op == 'bulk':                           # 관심종목(☆) 옮기기: 이미 메모가 있는 종목은 건드리지 않는다
        items = op_body.get('items')
        if not isinstance(items, list) or len(items) > 500:
            raise ValueError('items 는 500건 이하 목록이어야 합니다')
        added = []
        for it in items:
            if not isinstance(it, dict):
                raise ValueError('items 의 항목은 객체여야 합니다')
            _text_only(it)
            c = LN.norm_code(it.get('c'))
            if c in notes:
                continue
            LN.put(notes, c, {k: v for k, v in it.items() if k != 'c'}, today)
            added.append(c)
        return {'ok': True, 'added': added}
    raise ValueError('op 는 put·del·done·bulk')


class Handler(http.server.SimpleHTTPRequestHandler):
    def _json(self, code: int, obj: dict):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _local_only(self) -> bool:
        if self.client_address[0] not in ('127.0.0.1', '::1'):
            return False
        if not _host_ok(self.headers.get('Host', '')):
            return False
        origin = self.headers.get('Origin')
        return origin is None or _host_ok(origin)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == '/api/pnl':
            if not self._local_only():
                return self._json(403, {'ok': False, 'err': '이 컴퓨터에서만'})
            import pnl
            try:
                return self._json(200, pnl.view(refresh='refresh=1' in (u.query or '')))
            except Exception as e:      # 화면에 이유를 보여 준다 (서버는 계속 돈다)
                return self._json(500, {'ok': False, 'err': f'{type(e).__name__}: {e}'})
        if u.path == '/api/pnl_chart':
            if not self._local_only():
                return self._json(403, {'ok': False, 'err': '이 컴퓨터에서만'})
            import pnl
            from urllib.parse import parse_qs
            c = (parse_qs(u.query or '').get('c') or [''])[0]
            if not (len(c) == 6 and c.isalnum()):
                return self._json(400, {'ok': False, 'err': '종목코드 6자리'})
            try:
                return self._json(200, pnl.chart_view(c))
            except Exception as e:
                return self._json(500, {'ok': False, 'err': f'{type(e).__name__}: {e}'})
        if u.path == '/api/list_notes':
            if not self._local_only():
                return self._json(403, {'ok': False, 'err': '이 컴퓨터에서만'})
            return self._json(200, {'stocks': LN.load()})
        return super().do_GET()

    def do_POST(self):
        if urlparse(self.path).path != '/api/list_note':
            return self._json(404, {'ok': False, 'err': '없는 주소'})
        if not self._local_only():
            return self._json(403, {'ok': False, 'err': '이 컴퓨터에서만'})
        if 'application/json' not in (self.headers.get('Content-Type') or ''):
            return self._json(415, {'ok': False, 'err': 'JSON 만'})
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            n = -1
        if not 0 < n <= MAX_BODY:
            return self._json(413, {'ok': False, 'err': '본문 크기'})
        try:
            body = json.loads(self.rfile.read(n).decode('utf-8'))
            if not isinstance(body, dict):
                raise ValueError('JSON 객체여야 합니다')
            with NOTE_LOCK:                 # 읽고-고쳐-쓰기는 한 번에 하나 (스레드 서버라 겹치면 앞 저장이 사라진다)
                notes = LN.load()
                res = handle_note(body, notes)
                LN.save(notes)
        except (ValueError, UnicodeDecodeError, AttributeError, TypeError, KeyError) as e:
            return self._json(400, {'ok': False, 'err': str(e)})
        except OSError as e:
            return self._json(500, {'ok': False, 'err': f'저장 실패: {e}'})
        return self._json(200, res)


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else int(os.environ.get('PORT') or 8765)   # PORT: 미리보기 도구가 정해 주는 포트
    handler = functools.partial(Handler, directory=str(ROOT))
    with http.server.ThreadingHTTPServer(('127.0.0.1', port), handler) as httpd:
        print(f'http://127.0.0.1:{port}  (종료: Ctrl+C)', flush=True)
        httpd.serve_forever()


if __name__ == '__main__':
    main()
