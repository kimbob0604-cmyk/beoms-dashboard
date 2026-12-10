"""
탐방 노트 정리 (순수 함수, tests/test_visits.py)

텔레그램 글 본문 → 탐방 노트인지 판별 · 어느 종목 글인지 · 제목 · 핵심 숫자 줄 · 여러 방에 전달된 같은 글 묶기.
수집은 collect_visits.py, 시총·POR 을 붙여 화면 JSON 을 만드는 일은 build_visits.py 가 한다.
"""

import hashlib
import re
from datetime import date
from typing import Dict, List, Optional, Tuple

KEYWORD = '탐방'
# 탐방 탭이 고르는 글: '탐방' 또는 NDR(Non-Deal Roadshow, 상장사가 기관을 찾아가는 IR — 탐방과 같은 성격의 자리).
# NDR 은 대소문자를 가리지 않고, 앞뒤에 영문·숫자가 붙은 경우(laundry·Sandra·NDRC 같은 다른 낱말)는 뺀다.
# 한글이 바로 붙는 'NDR후기'·'NDR에서' 는 잡는다. (2026-11-30 추가)
# NDR 은 제목 구역(처음 세 줄)에 있을 때만 탐방 글로 친다: 본문에만 있는 NDR 은 거의 IR 개최 공시('IR 목적: NDR')나
# 신고가 알림의 리포트 목록 한 줄이라, 받으면 한 해에 천 건 넘게 쌓여 탭을 덮는다.
_NDR = r'(?<![0-9A-Za-z])NDR(?![0-9A-Za-z])|non[\s-]?deal\s*road\s*show|논딜\s*로드쇼'
NDR_RX = re.compile(_NDR, re.I)
VISIT_RX = re.compile('탐방|' + _NDR, re.I)
MIN_LEN = 150          # 이보다 짧으면 잡담("탐방 다녀오신 분?")으로 본다
MIN_LINES = 3
TITLE_LINES = 3        # 제목 구역: 비어 있지 않은 처음 몇 줄
MAX_KEY_LINES = 8

# 종목명이지만 글에서 보통 다른 뜻으로 쓰이는 말. 제목 구역에 있거나 코드가 붙어 있을 때만 종목으로 본다.
COMMON_WORDS = {
    '대상', '선진', '전방', '미래', '상보', '신원', '진도', '서원', '대원', '국보', '남성', '세하', '나무', '레이',
    '동방', '부국', '한창', '대동', '신흥', '동원', '우진', '태양', '인지', '유니온', '동성', '성안', '원익', '코스모',
    '디아이', '서울', '경동', '삼양', '한솔', '대성', '시공', '정상', '가온', '아세아', '에스엠', '이마트', '기아',
}

_HANGUL_OR_WORD = re.compile(r'[0-9A-Za-z가-힣]')
# 짧거나 흔한 이름 뒤에 붙어도 되는 글자: 조사·괄호 (그 밖의 한글이 붙으면 다른 낱말 — '태양광' 속 '태양')
_JOSA = set('은는이가을를의에도와과로랑만')
_URL = re.compile(r'https?://\S+')
_CODE = re.compile(r'(?<![0-9A-Za-z])A?(\d{6})(?![0-9])')
# 핵심 숫자 줄: 숫자 + 단위가 있고 실적·수주·증설 같은 말이 들어간 줄
_NUM = re.compile(r'\d[\d,.]*\s?(?:조|억|만|천|원|%|배|톤|대|개|GW|MW|GWh|MWh|K|k|M|bp|달러|불)')
_TOPIC = re.compile(
    r'매출|영업이익|영익|OP\b|OPM|이익률|마진|순이익|가이던스|목표|전망|예상|컨센|수주|잔고|백로그|CAPA|캐파|케파|증설|'
    r'가동률|ASP|판가|단가|출하|물량|점유율|M/S|시총|밸류|PER|POR|PBR|배당|자사주|CB|유증|투자|CAPEX|capex|'
    r'분기|[1-4]Q|\d{2}년|20\d{2}', re.I)
_BULLET = re.compile(r'^\s*(?:[\-–—•·▶▷►■□●○◆◇*#>✅✔☑📌🔹🔸▪➡→\ufe0f]+\s*|\d{1,2}[.)]\s+)+')   # 머리 기호·번호 (본문 숫자는 남긴다)


def has_keyword(text: str, keywords=VISIT_RX) -> bool:
    """keywords: 정규식(기본 VISIT_RX — 탐방·NDR) 또는 낱말 목록(부분 일치, 예: 컨슈머의 컨콜 낱말)"""
    if not text:
        return False
    if hasattr(keywords, 'search'):
        return keywords.search(text) is not None
    return any(k in text for k in keywords)


def is_note(text: str, keywords=VISIT_RX) -> bool:
    """노트로 볼 만한 글인가: 키워드(기본 '탐방'·NDR)가 있고, 잡담이 아닐 만큼 길다.
    기본 키워드일 때 NDR 은 제목 구역에 있어야 한다 ('탐방'은 본문 어디든 — 기존 그대로)"""
    if not text or not has_keyword(text, keywords):
        return False
    if keywords is VISIT_RX and KEYWORD not in text and not NDR_RX.search('\n'.join(head_lines(text))):
        return False
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return len(text.strip()) >= MIN_LEN and len(lines) >= MIN_LINES


def clean_line(ln: str) -> str:
    return _BULLET.sub('', ln).strip(' :：-–—')


def head_lines(text: str) -> List[str]:
    return [ln for ln in text.splitlines() if ln.strip()][:TITLE_LINES]


def kind(text: str, keywords=VISIT_RX) -> str:
    """'note' = 제목 구역(처음 세 줄)에 '탐방'(또는 NDR)이 있는 글 (탐방·NDR 노트·후기 자체),
    'mention' = 본문 어딘가에서 탐방을 언급만 한 글 (신고가 알림의 '탐방노트: …' 한 줄, 뉴스, 리포트 목록)"""
    head = '\n'.join(head_lines(text))
    return 'note' if has_keyword(head, keywords) else 'mention'


def keyword_line(text: str, keywords=VISIT_RX) -> str:
    """키워드가 처음 나오는 줄 (언급 글에서 보여 줄 한 줄)"""
    for ln in text.splitlines():
        if has_keyword(ln, keywords):
            t = clean_line(ln)
            return t if len(t) <= 160 else t[:159] + '…'
    return ''


def title(text: str) -> str:
    """첫 줄(머리 기호 제거). 주소뿐인 줄(노션 링크 등)은 건너뛰고, 모두 주소면 첫 주소. 너무 길면 자른다"""
    first = ''
    for ln in text.splitlines():
        t = clean_line(ln)
        if len(t) < 2:
            continue
        if _URL.fullmatch(t):
            first = first or t
            continue
        return t if len(t) <= 80 else t[:79] + '…'
    return first[:80]


def dedupe_key(text: str) -> str:
    """여러 방에 전달된 같은 글을 묶는 키: 공백·기호를 뺀 앞 400자"""
    core = re.sub(r'[^0-9A-Za-z가-힣]', '', text)[:400]
    return hashlib.sha1(core.encode('utf-8')).hexdigest()[:16]


def key_lines(text: str, limit: int = MAX_KEY_LINES) -> List[str]:
    """숫자와 실적·수주·증설 같은 말이 함께 있는 줄 (제목 줄 제외, 나온 순서대로)"""
    out, seen = [], set()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    for ln in lines[1:]:
        t = clean_line(ln)
        if not (12 <= len(t) <= 160) or t in seen:
            continue
        if _NUM.search(t) and _TOPIC.search(t):
            seen.add(t)
            out.append(t)
            if len(out) >= limit:
                break
    return out


class Matcher:
    """종목명 → 코드. names: {이름: 코드} (현재 KRX 보통주 + 옛 이름)"""

    def __init__(self, names: Dict[str, str]):
        self.names = {n: c for n, c in names.items() if len(n) >= 2}
        self.codes = {}
        for n, c in self.names.items():
            self.codes.setdefault(c, n)
        # 긴 이름 먼저: '삼성전자'가 '삼성'보다 먼저 잡힌다
        alts = sorted(self.names, key=len, reverse=True)
        self.rx = re.compile('|'.join(map(re.escape, alts))) if alts else None

    def _hits(self, s: str) -> List[Tuple[str, int]]:
        """(이름, 위치). 앞 글자가 한글·영숫자면 다른 낱말의 일부로 본다 (현대상선 속 '대상')"""
        if not self.rx:
            return []
        out = []
        for m in self.rx.finditer(s):
            if m.start() and _HANGUL_OR_WORD.match(s[m.start() - 1]):
                continue
            name = m.group(0)
            nxt = s[m.end():m.end() + 1]
            if name.isascii() and nxt and re.match(r'[0-9A-Za-z]', nxt):   # 영문 이름은 뒤도 본다 (LG ≠ LGD)
                continue
            if (len(name) <= 2 or name in COMMON_WORDS) and nxt and '가' <= nxt <= '힣' and nxt not in _JOSA:
                continue                                                  # 짧은 이름 뒤 한글 (태양광 ≠ 태양)
            out.append((name, m.start()))
        return out

    def find(self, text: str) -> List[Dict]:
        """
        글에 나온 종목 [{c, n, score, head}] 점수순. 첫 번째가 그 글의 종목.
        제목 구역에 있으면 +10, 코드가 함께 적혀 있으면 +10, 본문 언급 1회당 +1.
        짧거나 흔한 말은 제목 구역·코드 표기가 있을 때만, 그 밖의 이름은 제목 구역이거나 2회 이상일 때만 인정한다.
        """
        lines = [ln for ln in text.splitlines() if ln.strip()]
        head = '\n'.join(lines[:TITLE_LINES])
        coded = {c for c in _CODE.findall(text) if c in self.codes}
        score, in_head, used = {}, set(), {}
        for name, _ in self._hits(text):
            c = self.names[name]
            score[c] = score.get(c, 0) + 1
            used.setdefault(c, set()).add(name)
        for name, _ in self._hits(head):
            in_head.add(self.names[name])
        for c in coded:
            score.setdefault(c, 0)
        out = []
        for c, n_hit in score.items():
            name = self.codes[c]
            weak = all(nm in COMMON_WORDS or len(nm) <= 2 for nm in used.get(c, ()))   # 코드만 적힌 종목은 strong
            strong = c in in_head or c in coded
            if weak and not strong:
                continue
            if not strong and n_hit < 2:
                continue
            out.append({'c': c, 'n': name, 'score': n_hit + (10 if c in in_head else 0) + (10 if c in coded else 0),
                        'head': c in in_head})
        out.sort(key=lambda x: -x['score'])
        return out


def primary(found: List[Dict]) -> Optional[Dict]:
    """글의 주인 종목. 제목 구역에 여러 종목이 나란히 있으면(탐방 일정 공지·여러 종목 묶음) 정하지 않는다."""
    if not found:
        return None
    heads = [f for f in found if f['head']]
    if len(heads) >= 4:
        return None
    top = found[0]
    if len(found) > 1 and found[1]['score'] == top['score'] and not top['head']:
        return None
    return top


def group_dupes(msgs: List[Dict]) -> List[Dict]:
    """
    같은 글(dedupe_key)이 여러 방에 있으면 가장 먼저 올라온 것 하나로 묶고 방 목록을 붙인다.
    msgs: [{'text', 'date', 'chat', ...}] → 같은 dict 에 'rooms': [방 이름…] 추가, 날짜 최신순.
    """
    by = {}
    for m in sorted(msgs, key=lambda x: x['date']):
        k = dedupe_key(m['text'])
        if k in by:
            if m['chat'] not in by[k]['rooms']:
                by[k]['rooms'].append(m['chat'])
        else:
            by[k] = {**m, 'rooms': [m['chat']]}
    return sorted(by.values(), key=lambda x: x['date'], reverse=True)


SAME_CO_DAYS = 7       # 같은 방·같은 종목 글을 이 날수 안에서 하나로 묶는다 (2026-11-30)
REL_KEYS = ('id', 'd', 'tm', 't', 'k', 'link', 'x', 'pub', 'dm', 'sum')


def _rep_score(n: Dict):
    """묶음의 대표 글: 탐방 노트(제목 구역) > 요약 있음 > 핵심 줄 많음 > 본문 긺 > 최신"""
    return (n.get('k') == 'note', bool(n.get('sum')), len(n.get('lines') or []), len(n.get('x') or ''), n['d'], n.get('tm') or '')


def group_same_co(items: List[Dict], days: int = SAME_CO_DAYS) -> List[Dict]:
    """
    한 종목의 화면 글 목록에서, 같은 방(rooms[0])에 며칠(days) 안에 올라온 글을 한 건으로 묶는다.
    한 방이 탐방 하나를 노트·보고서·영상·LIVE 예고로 여러 번 올리거나, 같은 회사의 리포트 여러 건을 하루이틀 새 옮겨 올 때
    종목 카드가 그 방 글로 덮이지 않게 하려는 것. 묶음의 첫 글 날짜부터 days 안이면 같은 묶음이다(사슬로 늘어나지 않는다).
    대표 글(_rep_score)만 남기고, 나머지는 대표 글의 'rel'(최신순)에 제목·날짜·링크·원문을 붙인다.
    증권사 자료(src='doc')는 묶지 않는다. 돌려주는 목록은 날짜(같은 날이면 시각) 최신순.
    """
    out, by_room = [], {}
    for n in items:
        if n.get('src') == 'doc' or not n.get('rooms'):
            out.append(n)
        else:
            by_room.setdefault(n['rooms'][0], []).append(n)
    for ns in by_room.values():
        groups = []
        for n in sorted(ns, key=lambda n: (n['d'], n.get('tm') or '')):
            if groups and (_day(n['d']) - _day(groups[-1][0]['d'])) <= days:
                groups[-1].append(n)
            else:
                groups.append([n])
        for g in groups:
            rep = max(g, key=_rep_score)
            rel = [{k: m.get(k) for k in REL_KEYS} for m in g if m is not rep]
            out.append({**rep, 'rel': sorted(rel, key=lambda m: (m['d'], m['tm'] or ''), reverse=True)} if rel else rep)
    return sorted(out, key=lambda n: (n['d'], n.get('tm') or ''), reverse=True)


def _day(s: str) -> int:
    return date.fromisoformat(s[:10]).toordinal()
