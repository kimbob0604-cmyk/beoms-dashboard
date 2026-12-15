#!/usr/bin/env python3
"""공개 화면 상태 점검: 응답, 자료 날짜, 정적 링크, 배포 용량.

    python3.14 site_health.py --config logs/site_health.json

표준 라이브러리만 쓰고 읽기만 한다. 문제가 있으면 종료 코드 1.
설정 파일 모양은 site_health.example.json 참고. 사이트 목록은 공개 저장소에 올리지 않는다(logs/ 는 git 제외).
날짜 나이는 평일 수로 센다. 공휴일은 모르므로 연휴 직후에는 늦음으로 보일 수 있다.
"""
import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

KST = timezone(timedelta(hours=9))
UA = {'User-Agent': 'site-health'}
MAX_LINKS = 200


def fetch(url: str, method: str = 'GET', timeout: int = 30):
    """(상태, 헤더, 본문). 연결 실패는 상태 0"""
    try:
        url = quote(url, safe=':/?&=%+,;@()~')   # 한글 파일 이름
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA, method=method), timeout=timeout) as r:
            return r.status, r.headers, r.read() if method == 'GET' else b''
    except urllib.error.HTTPError as e:
        return e.code, e.headers, b''
    except Exception as e:  # DNS, 시간 초과, TLS 등
        return 0, {}, str(e).encode()


def weekdays_since(day: date, today: date) -> int:
    """day 다음 날부터 today 까지의 평일 수"""
    n = 0
    while day < today:
        day += timedelta(days=1)
        n += day.weekday() < 5
    return n


def stamp_date(text: str):
    """'2026-12-14T21:43:45', '2026-11-16 01:26' 같은 값의 날짜. 없으면 None"""
    text = str(text or '')
    if re.search(r'T.*(Z|\+00:?00)$', text):   # UTC 표기는 한국 날짜로
        try:
            return datetime.fromisoformat(text.replace('Z', '+00:00')).astimezone(KST).date()
        except ValueError:
            pass
    m = re.search(r'(\d{4})-(\d{2})-(\d{2})', text)
    return date(*map(int, m.groups())) if m else None


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out = []

    def handle_starttag(self, tag, attrs):
        for k, v in attrs:
            if k in ('href', 'src') and v:
                self.out.append(v)


def local_links(html: str, base: str) -> list:
    """같은 사이트 안을 가리키는 정적 주소(스크립트가 만드는 링크는 못 봄)"""
    p = Links()
    p.feed(html)
    root = urlsplit(base)
    out = []
    for v in p.out:
        if v.startswith(('#', 'data:', 'mailto:', 'javascript:')) or '${' in v:
            continue
        u = urlsplit(urljoin(base, v))
        if u.netloc == root.netloc and u.path.startswith(root.path.rsplit('/', 1)[0] + '/'):
            out.append(u._replace(fragment='').geturl())
    return sorted(set(out))


def check_site(site: dict, today: date) -> dict:
    name, url = site['name'], site['url']
    problems, info = [], []
    status, headers, body = fetch(url)
    if status != 200:
        return {'name': name, 'ok': False, 'info': '', 'problems': [f'첫 화면 응답 {status or "연결 실패"}']}
    links = local_links(body.decode('utf-8', 'replace'), url)
    if len(links) > MAX_LINKS:
        info.append(f'링크 {len(links)}개 중 {MAX_LINKS}개만 확인')
        links = links[:MAX_LINKS]
    with ThreadPoolExecutor(8) as ex:
        for link, (s, _, _) in zip(links, ex.map(lambda x: fetch(x, 'HEAD'), links)):
            if s != 200:
                problems.append(f'깨진 링크 {s} {link[len(url):] or link}')
    for st in site.get('stamps', [{}]):
        target = urljoin(url, st.get('file', ''))
        s, h, b = fetch(target) if st.get('file') else (status, headers, body)
        label = st.get('file') or '배포'
        if s != 200:
            problems.append(f'{label} 응답 {s}')
            continue
        value = None
        if st.get('key'):
            try:
                value = json.loads(b)
                for k in st['key'].split('.'):
                    value = value[k]
            except (ValueError, KeyError, TypeError):
                problems.append(f'{label} 에 {st["key"]} 없음')
                continue
        elif h.get('last-modified'):
            value = parsedate_to_datetime(h['last-modified']).astimezone(KST).isoformat()
        d = stamp_date(value)
        if not d:
            problems.append(f'{label} 날짜를 읽지 못함')
            continue
        info.append(f'{label} {d.isoformat()}')
        limit = st.get('max_weekdays')
        if limit is not None and weekdays_since(d, today) > limit:
            problems.append(f'{label} 자료가 {d.isoformat()} 에서 멈춤 (평일 {weekdays_since(d, today)}일 지남, 허용 {limit}일)')
    size = site.get('size')
    if size:
        s, _, b = fetch(f'https://api.github.com/repos/{size["repo"]}/git/trees/{size.get("branch", "gh-pages")}?recursive=1', timeout=60)
        if s == 200:
            tree = json.loads(b)
            mb = sum(x.get('size', 0) for x in tree.get('tree', [])) / 1e6
            info.append(f'배포본 {mb:,.0f}MB{" 이상(목록 잘림)" if tree.get("truncated") else ""}')
            if mb > size['max_mb']:
                problems.append(f'배포본 {mb:,.0f}MB 가 한도 {size["max_mb"]:,}MB 초과')
            if tree.get('truncated'):
                problems.append('배포 목록이 잘려 용량을 다 못 셈')
        else:
            problems.append(f'용량 확인 실패({s})')
    return {'name': name, 'ok': not problems, 'info': ', '.join(info), 'problems': problems}


def table(rows: list) -> str:
    out = ['| 화면 | 판정 | 자료 | 문제 |', '|---|---|---|---|']
    for r in rows:
        out.append(f'| {r["name"]} | {"정상" if r["ok"] else "확인 필요"} | {r["info"]} | {"<br>".join(r["problems"][:6])} |')
    return '\n'.join(out)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--config', default='logs/site_health.json')
    ap.add_argument('--out', help='표를 저장할 파일')
    a = ap.parse_args(argv)
    cfg = json.loads(Path(a.config).read_text(encoding='utf-8'))
    today = datetime.now(KST).date()
    with ThreadPoolExecutor(6) as ex:
        rows = list(ex.map(lambda s: check_site(s, today), cfg['sites']))
    text = table(rows)
    print(text)
    if a.out:
        Path(a.out).write_text(text + '\n', encoding='utf-8')
    return 0 if all(r['ok'] for r in rows) else 1


if __name__ == '__main__':
    sys.exit(main())
