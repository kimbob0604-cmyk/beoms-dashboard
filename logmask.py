"""로그에 남은 API 키를 가린다. 요청이 실패하면 오류 글에 주소가 통째로 들어가고, 그 안에 키가 있다(2026-12-29).

실행기가 단계 하나를 끝낼 때마다 그 단계가 쓴 구간만 훑는다. 수집기마다 따로 가리지 않아도 된다.
키 글자만 같은 길이의 * 로 덮으므로 로그의 나머지 내용과 크기는 그대로다."""
import re

KEYS = (rb'(?:(?:crtfc_key|serviceKey|AUTH_KEY|appkey|appsecret|secretkey|access_token|approval_key|api_?key)=|/bot\d{6,}:)'
        rb'([^&\s)\'"<>/]{16,})')
PATTERN = re.compile(KEYS, re.I)


def mask_file(path, start: int = 0) -> int:
    """path 의 start 바이트 뒤에서 키를 덮고 덮은 개수를 돌려준다. 실패해도 실행을 멈추지 않는다"""
    try:
        with open(path, 'r+b') as f:
            f.seek(start)
            found = [m.span(1) for m in PATTERN.finditer(f.read())]
            for a, b in found:
                f.seek(start + a)
                f.write(b'*' * (b - a))
        return len(found)
    except OSError as e:
        print(f'로그 키 가리기 실패: {type(e).__name__}', flush=True)
        return 0
