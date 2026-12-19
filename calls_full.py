"""Motley Fool 컨콜 전문 전체 번역 저장 (2026-12-20).

us_earn.calls 가 녹취록을 찾으면 이 모듈이 전문을 문단 단위로 나눠 한국어로 전부 번역해
.private/calls/{티커}_{발표일}.json 에 둔다. 공개 색인(public/data/calls_index.json)에는
티커, 회사, 날짜, 원문 주소, 문단 수만 싣고 본문은 싣지 않는다. 본문은 publish.py 가
기존 Study 암호(STUDY_PASS)로 잠가 data/calls/*.json.enc 로만 올린다. 약관상 재배포가
금지돼 있어 평문 공개는 하지 않는다.

번역 규칙: 문단 수를 그대로 유지하고, 발언자 표기와 숫자, 금액, 비율, 단위는 원문 표기를
유지하며, 망설임과 반복과 완곡 표현과 가이던스 조건을 지우지 않는다. 문단 수가 어긋나면
한 번 다시 번역하고, 그래도 어긋나면 저장하지 않고 실패로 남긴다.
"""

import json
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
PRIVATE = ROOT / '.private' / 'calls'
INDEX = ROOT / 'public' / 'data' / 'calls_index.json'
CHUNK = 10          # 한 번에 번역할 문단 수
NUM = re.compile(r'\d[\d,]*\.?\d*%?')

PROMPT = """아래 영어 컨콜 녹취록 문단 {n}개를 한국어로 전부 번역한다.
규칙:
- JSON 한 개만 출력한다. 칸은 paras 하나이고, 값은 번역 문단 {n}개의 배열이다. 문단 순서를 바꾸지 않는다.
- 요약하지 않는다. 문단을 합치거나 나누거나 빼지 않는다.
- 발언자 이름과 직함 표기는 원문 그대로 둔다.
- 숫자, 금액, 비율, 단위는 원문 표기를 그대로 둔다.
- 망설임, 반복, 완곡 표현, 가이던스의 조건과 단서를 지우지 않는다. 원문의 어감이 살아야 한다.
- 회사명과 제품명은 원문 표기를 유지한다.

문단:
{body}"""


def paragraphs(text: str) -> list:
    return [p.strip() for p in re.split(r'\n\s*\n|\n', text or '') if p.strip()]


def number_tokens(paras: list) -> list:
    return [NUM.findall(p) for p in paras]


def translate(paras: list, ask) -> list:
    """ask(prompt)->dict 로 문단 전체를 번역한다. 문단 수가 어긋나면 한 번 재시도한다."""
    out = []
    for i in range(0, len(paras), CHUNK):
        chunk = paras[i:i + CHUNK]
        body = '\n\n'.join(f'[{j + 1}] {p}' for j, p in enumerate(chunk))
        got = None
        for _ in range(2):
            j = ask(PROMPT.format(n=len(chunk), body=body))
            cand = j.get('paras') if isinstance(j, dict) else None
            if isinstance(cand, list) and len(cand) == len(chunk) and all(str(x).strip() for x in cand):
                got = [str(x).strip() for x in cand]
                break
        if got is None:
            raise ValueError(f'번역 문단 수 불일치: 원문 {len(chunk)}개 구간 {i // CHUNK + 1}')
        out.extend(got)
    if len(out) != len(paras):
        raise ValueError(f'번역 문단 수 불일치: 원문 {len(paras)} 번역 {len(out)}')
    return out


def missing_numbers(src: list, dst: list) -> list:
    """원문 문단의 숫자 토큰이 번역 문단에 빠진 문단 번호(1부터)."""
    bad = []
    for i, (a, b) in enumerate(zip(number_tokens(src), number_tokens(dst)), 1):
        rest = list(b)
        for tok in a:
            if tok in rest:
                rest.remove(tok)
            else:
                bad.append(i)
                break
    return bad


def save(sym: str, name: str, day: str, url: str, text: str, ask, universe: str = '') -> dict:
    paras = paragraphs(text)
    if len(paras) < 5:
        raise ValueError(f'녹취록 문단이 너무 적음: {len(paras)}')
    ko = translate(paras, ask)
    bad = missing_numbers(paras, ko)
    doc = {
        'sym': sym, 'name': name or sym, 'date': day, 'url': url, 'universe': universe,
        'built_at': datetime.now(ZoneInfo('Asia/Seoul')).isoformat(timespec='seconds'),
        'paras_en': paras, 'paras_ko': ko, 'missing_number_paras': bad,
    }
    PRIVATE.mkdir(parents=True, exist_ok=True)
    (PRIVATE / f'{sym}_{day}.json').write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
    rebuild_index()
    return {'sym': sym, 'date': day, 'paras': len(paras), 'missing_number_paras': bad}


def rebuild_index() -> dict:
    rows = []
    if PRIVATE.exists():
        for f in sorted(PRIVATE.glob('*.json')):
            try:
                d = json.loads(f.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            rows.append({'sym': d['sym'], 'name': d.get('name') or d['sym'], 'date': d['date'],
                         'url': d.get('url', ''), 'paras': len(d.get('paras_ko') or []),
                         'file': f'data/calls/{f.name}.enc', 'built_at': d.get('built_at', '')})
    rows.sort(key=lambda r: (r['date'], r['sym']), reverse=True)
    idx = {'built_at': datetime.now(ZoneInfo('Asia/Seoul')).isoformat(timespec='seconds'), 'calls': rows}
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    INDEX.write_text(json.dumps(idx, ensure_ascii=False), encoding='utf-8')
    return idx


def already(sym: str, day: str) -> bool:
    return (PRIVATE / f'{sym}_{day}.json').exists()
