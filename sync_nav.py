"""
상단 탭을 한 곳에서 관리한다. 상위 탭 4개(오늘, 신고가, 종목, 흐름)와 그 아래 하위 화면 줄을
`python3 sync_nav.py` 로 public/*.html 의 <nav class="tabs"> 에 모두 반영한다.

배정은 2026-12-18 화면 20개 매니페스트를 따른다. study.html과 pnl.html(로컬 전용)과
revision.html(옛 주소 넘김)은 건드리지 않는다. tests/test_nav.py 가 어긋난 파일을 잡는다.
"""

import re
import sys
from pathlib import Path

PUBLIC = Path(__file__).resolve().parent / 'public'

# (상위 탭 이름, 대표 주소, [(하위 주소, 하위 이름), ...])
GROUPS = [
    ('오늘', './', [
        ('./', '홈'),
        ('daily.html', '데일리'),
        ('event.html', '이벤트'),
    ]),
    ('신고가', 'high.html', [
        ('high.html', '신고가'),
        ('turn.html', '정점과 빈 수급'),
    ]),
    ('종목', 'list.html', [
        ('list.html', '공부 리스트'),
        ('terminal.html', '터미널'),
        ('thesis.html', '논지 추적'),
        ('growth.html', '이익과 컨센'),
        ('dart.html', '공시'),
        ('report.html', '리포트'),
        ('fund.html', '펀더'),
        ('visit.html', '탐방'),
    ]),
    ('흐름', 'flow.html', [
        ('flow.html', '수급'),
        ('season.html', '계절성'),
        ('semi.html', '반도체'),
        ('strategy.html', '전략'),
        ('backtest.html', '조건 백테스트'),
    ]),
]
TABS = [tab for _, _, subs in GROUPS for tab in subs]
ON = {'index.html': './'}   # 그 밖은 파일 이름 = 켜진 하위 탭
SKIP = {'study.html', 'pnl.html', 'revision.html'}
NAV = re.compile(r'(?P<ind>[ \t]*)<nav class="tabs"[^>]*>.*?</nav>', re.S)


def group_of(on: str):
    for name, href, subs in GROUPS:
        if any(h == on for h, _ in subs):
            return name, href, subs
    return GROUPS[0]


def nav_html(on: str, ind: str = '  ') -> str:
    gname, _, subs = group_of(on)
    top = ''.join(
        f'<a class="tab tab-top{" on" if name == gname else ""}" href="{href}">{name}</a>'
        for name, href, _ in GROUPS)
    sub = ''.join(
        f'<a class="tab tab-sub{" on" if href == on else ""}" href="{href}">{label}</a>'
        for href, label in subs)
    return (f'{ind}<nav class="tabs" aria-label="상위 탭">\n'
            f'{ind}  <div class="tabs-top">{top}</div>\n'
            f'{ind}  <div class="tabs-sub">{sub}</div>\n'
            f'{ind}</nav>')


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
