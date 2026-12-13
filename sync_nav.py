"""
상단 탭 줄을 한 곳에서 관리: 아래 TABS 를 고치고 `python3 sync_nav.py` → public/*.html 의 <nav class="tabs"> 를 모두 바꾼다.

탭 하나를 바꿀 때 html 18개를 손으로 고치다 빠뜨리는 일을 막는다. tests/test_nav.py 가 어긋난 파일을 잡는다.
study.html·pnl.html(로컬 전용, 다른 탭 줄)과 revision.html(옛 주소 넘김)은 건드리지 않는다.
"""

import re
import sys
from pathlib import Path

PUBLIC = Path(__file__).resolve().parent / 'public'

TABS = [
    ('./', '홈'),
    ('daily.html', '데일리'),
    ('list.html', '공부 리스트'),
    ('thesis.html', '논지 추적'),
    ('growth.html', '이익·컨센'),
    ('high.html', '신고가'),
    ('turn.html', '정점·빈 수급'),
    ('flow.html', '수급'),
    ('etf.html', 'ETF'),
    ('dart.html', '공시'),
    ('report.html', '리포트'),
    ('fund.html', '펀더'),
    ('strategy.html', '전략'),
    ('event.html', '이벤트'),
    ('season.html', '계절성'),
    ('semi.html', '반도체'),
    ('visit.html', '탐방'),
]
ON = {'index.html': './', 'backtest.html': 'strategy.html'}   # 그 밖은 파일 이름 = 켜진 탭
SKIP = {'study.html', 'pnl.html', 'revision.html'}
NAV = re.compile(r'(?P<ind>[ \t]*)<nav class="tabs">.*?</nav>', re.S)


def nav_html(on: str, ind: str = '  ') -> str:
    rows = [f'{ind}  <a class="tab{" on" if href == on else ""}" href="{href}">{label}</a>' for href, label in TABS]
    return f'{ind}<nav class="tabs">\n' + '\n'.join(rows) + f'\n{ind}</nav>'


def pages():
    return [p for p in sorted(PUBLIC.glob('*.html')) if p.name not in SKIP]


def synced(path: Path) -> str:
    s = path.read_text(encoding='utf-8')
    m = NAV.search(s)
    if not m:
        return s
    return s[:m.start()] + nav_html(ON.get(path.name, path.name), m.group('ind')) + s[m.end():]


def main(check=False) -> int:
    bad = []
    for p in pages():
        new = synced(p)
        if new != p.read_text(encoding='utf-8'):
            bad.append(p.name)
            if not check:
                p.write_text(new, encoding='utf-8')
    print(('다른 파일: ' if check else '바꾼 파일: ') + (', '.join(bad) or '없음'))
    return 1 if check and bad else 0


if __name__ == '__main__':
    sys.exit(main(check='--check' in sys.argv))
