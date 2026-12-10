"""
옵시디언 볼트(~/Beom's Vault) — 종목 노트에 내 메모를 쓰고, 대시보드 숫자는 노트의 자동 칸에 붙인다. 계획 docs/vault-plan.md

볼트는 이 컴퓨터에만 있다(공개 저장소·사이트에 안 올림, 원격 없는 로컬 git). 이 파일은 코드만 들고 있다.

노트 속성(frontmatter)
  내 칸   status · tier · why · ask · cond · next · due · thesis · wrong_if · base_year · hist   ← 스크립트가 덮지 않음
  자동 칸 code · name · auto_tier · mcap · por · sector · signals · updated                     ← build 가 매일 다시 씀
본문: '## 내 메모'(손대지 않음) + <!-- 자동 시작 --> … <!-- 자동 끝 --> 블록(build 가 통째로 바꿈)

  python3 vault.py init      # 볼트 폴더·_사용법·Bases·로컬 git (이미 있으면 빠진 것만)
  python3 vault.py build     # 종목 노트 만들기·자동 칸 갱신 (build_thesis.py 끝에서도 부름)
  python3 vault.py pull      # 어사이드 떨굼 폴더(~/.aside/u/0/beom-inbox) → 수집함, 노트 갱신
  python3 vault.py inbox     # 어사이드 수집함 점검(코드·원문 주소·종류·중복)
  python3 vault.py journal [YYYY-MM-DD]   # 일지 한 장만 다시
  python3 vault.py migrate   # 처음 한 번: .private 의 메모·논지 글을 노트로
  python3 vault.py status    # 노트 수·내 칸이 찬 노트·할 일
"""

import json
import os
import re
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'public' / 'data'
VAULT = Path(os.environ.get('BEOM_VAULT') or Path.home() / "Beom's Vault")
STOCKS = '종목'
INBOX = '수집함'
JOURNAL = '일지'

MINE = ('status', 'tier', 'why', 'ask', 'cond', 'next', 'due', 'thesis', 'wrong_if', 'base_year', 'hist')
AUTO = ('code', 'name', 'auto_tier', 'mcap', 'por', 'sector', 'signals', 'updated')
ORDER = ('code', 'name', 'status', 'tier', 'why', 'ask', 'cond', 'next', 'due', 'thesis', 'wrong_if', 'base_year', 'hist',
         'auto_tier', 'mcap', 'por', 'sector', 'signals', 'updated')
A0, A1 = '<!-- 자동 시작: 이 아래는 매일 다시 써짐 -->', '<!-- 자동 끝 -->'
BAD = re.compile(r'[\\/:*?"<>|#^\[\]]')


# ---------- 노트 읽고 쓰기 ----------
def norm_code(c) -> str:
    s = str(c or '').strip().upper()
    return s.zfill(6) if s.isdigit() else s


def _plain(v):
    """YAML 이 날짜·숫자로 읽은 값을 JSON 에 맞게"""
    if isinstance(v, (date, datetime)):
        return v.isoformat()[:10]
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return v


def split(text: str):
    """'---\\n속성\\n---\\n본문' → (속성 dict, 본문). 속성이 깨졌으면 ({}, 전체)"""
    if text.startswith('---'):
        m = re.match(r'^---\r?\n(.*?)\r?\n---\r?\n?', text, re.S)
        if m:
            try:
                fm = yaml.safe_load(m.group(1)) or {}
            except yaml.YAMLError:
                return None, text
            if isinstance(fm, dict):
                return {k: _plain(v) for k, v in fm.items()}, text[m.end():]
    return {}, text


class Quoted(str):
    pass


yaml.SafeDumper.add_representer(Quoted, lambda d, v: d.represent_scalar('tag:yaml.org,2002:str', v, style='"'))


def join(fm: dict, body: str) -> str:
    keys = [k for k in ORDER if k in fm] + [k for k in fm if k not in ORDER]
    clean = {k: fm[k] for k in keys if fm[k] not in (None, '', [])}
    if 'code' in clean:                          # 005930 을 옵시디언(YAML 1.2)이 숫자 5930 으로 읽지 않게
        clean['code'] = Quoted(norm_code(clean['code']))
    head = yaml.safe_dump(clean, allow_unicode=True, sort_keys=False, default_flow_style=False, width=1000).rstrip('\n')
    return f'---\n{head}\n---\n{body.lstrip(chr(10))}'


def read_note(p: Path):
    fm, body = split(p.read_text(encoding='utf-8'))
    return fm, body


def write_if_changed(p: Path, text: str) -> bool:
    try:
        if p.read_text(encoding='utf-8') == text:
            return False
    except OSError:
        pass
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name('.' + p.name + '.tmp')
    tmp.write_text(text, encoding='utf-8')
    os.replace(tmp, p)
    return True


def index(vault: Path = None) -> dict:
    """종목 코드 → 노트 경로 (속성 code 기준, 없으면 파일 이름의 '(코드)')"""
    out = {}
    for p in sorted(((vault or VAULT) / STOCKS).glob('*.md')):
        try:
            fm, _ = read_note(p)
        except OSError:
            continue
        c = norm_code((fm or {}).get('code'))
        if not c:
            m = re.search(r'\(([0-9A-Z]{6})\)\.md$', p.name)
            c = m.group(1) if m else ''
        if c and c not in out:
            out[c] = p
    return out


def note_name(code: str, name: str) -> str:
    return f"{BAD.sub(' ', name or code).strip()} ({code}).md"


def set_auto_block(body: str, block: str) -> str:
    new = f'{A0}\n{block.strip()}\n{A1}'
    if A0 in body and A1 in body:
        i, j = body.index(A0), body.index(A1) + len(A1)
        return body[:i] + new + body[j:]
    return body.rstrip() + '\n\n' + new + '\n'


NEW_BODY = '## 내 메모\n\n\n'


# ---------- 자동 칸 ----------
def eok(v) -> str:
    if v is None:
        return '–'
    return f'{v / 1e4:,.1f}조' if abs(v) >= 1e4 else f'{v:,.0f}억'


def pct(v, nd=1) -> str:
    return '–' if v is None else f'{v * 100:+.{nd}f}%'


def _read(p: Path):
    try:
        return json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def context() -> dict:
    """대시보드 JSON 들 → 종목별로 찾기 좋게 (이 컴퓨터용 판 — 메모·탐방 원문 포함)"""
    L = _read(DATA / 'list.json') or {}
    T = _read(DATA / 'thesis.json') or {}
    V = _read(DATA / 'visits.json') or {}
    names = {}
    for r in _read(DATA / 'names.json') or []:
        if isinstance(r, dict) and r.get('c'):
            names[r['c']] = r
        elif isinstance(r, list) and r:
            names[r[0]] = {'c': r[0], 'n': r[1] if len(r) > 1 else r[0]}
    alerts = {}
    for a in T.get('alerts') or []:
        alerts.setdefault(a['c'], []).append(a)
    return {'date': L.get('date') or date.today().isoformat(),
            'list': {r['c']: r for r in L.get('stocks') or []},
            'thesis': {r['c']: r for r in T.get('stocks') or []},
            'alerts': alerts,
            'visits': {r['c']: r for r in V.get('cos') or []},
            'names': names}


def stock_file(c: str) -> dict:
    return _read(DATA / 'stocks' / f'{c}.json') or {}


def auto_fields(c: str, ctx: dict, sf: dict) -> dict:
    r = ctx['list'].get(c) or {}
    t = ctx['thesis'].get(c) or {}
    nm = r.get('n') or sf.get('n') or t.get('n') or (ctx['names'].get(c) or {}).get('n') or c
    mc = r.get('mc') or sf.get('mc') or t.get('mc')
    return {'code': c, 'name': nm,
            'auto_tier': r.get('auto', r.get('tier')) if r else None,
            'mcap': round(mc) if mc else None,
            'por': round(r['por'], 1) if r.get('por') is not None else None,
            'sector': r.get('w') or sf.get('w') or t.get('w'),
            'signals': len(r.get('sig') or []) or None,
            'updated': ctx['date']}


def auto_block(c: str, ctx: dict, sf: dict, inbox: list = ()) -> str:
    r = ctx['list'].get(c) or {}
    t = ctx['thesis'].get(c) or {}
    out = []
    mc = r.get('mc') or sf.get('mc')
    head = [f"시총 {eok(mc)}" if mc else None,
            f"POR {r['por']:.1f}배" if r.get('por') is not None else None,
            f"공부 리스트 {r['tier']}티어" if r.get('tier') else '공부 리스트 밖',
            f"3개월 {pct(r.get('r3'))} (시장 대비 {pct(r.get('rel3'))})" if r.get('r3') is not None else None,
            r.get('w') or sf.get('w')]
    out.append(f"### 숫자 · {ctx['date']}\n" + ' · '.join(x for x in head if x))
    ops = ((sf.get('pv') or {}).get('ops')) or []
    if ops:
        out.append('영업이익 ' + ' → '.join(f"{y}{'E' if e else ''} {eok(v)}" for y, v, e in ops))
    tg = sf.get('tgt') or {}
    if tg.get('n'):
        out.append(f"목표가 평균 {tg['avg']:,.0f}원 ({tg['n']}곳, 범위 {tg.get('lo') or 0:,.0f}~{tg.get('hi') or 0:,.0f}) · 최근 상향 {tg.get('up', 0)} · 하향 {tg.get('dn', 0)}")
    sig = sorted(r.get('sig') or [], key=lambda s: s.get('d') or '', reverse=True)[:8]
    if sig:
        out.append('### 신호\n' + '\n'.join(f"- {s.get('d', '')} {s.get('t', '')}" for s in sig))
    if t:
        lines = []
        if t.get('thesis'):
            lines.append(f"- 논지: {t['thesis']}")
        for k, lab in (('op', '영업이익 전년비'), ('rev', '매출 전년비')):
            a = (t.get('accel') or {}).get(k) or {}
            if a.get('word'):
                lines.append(f"- {lab} {a['word']} ({a.get('q', '')})")
        for ch in (t.get('charts') or [])[:3]:
            if ch.get('text'):
                lines.append(f"- {ch['text']} · {ch.get('band_note', '')}")
        for a in (ctx['alerts'].get(c) or [])[:3]:
            lines.append(f"- 알림 {a['d']} {a['t']}")
        if lines:
            out.append('### 논지 추적\n' + '\n'.join(lines))
    reps = (sf.get('reports') or [])[:3]
    if reps:
        out.append('### 최근 리포트\n' + '\n'.join(
            f"- {x.get('d', '')} {x.get('b', '')} [{x.get('t', '')}]({x['pdf']})" if x.get('pdf') else f"- {x.get('d', '')} {x.get('b', '')} {x.get('t', '')}"
            + (f" · {x['op']}" if x.get('op') else '') + (f" · 목표 {x['g']:,.0f}" if x.get('g') else '') for x in reps))
    vs = sorted((ctx['visits'].get(c) or {}).get('notes') or [], key=lambda n: n.get('d') or '', reverse=True)[:5]
    if vs:
        lines = []
        for n in vs:
            room = (n.get('rooms') or [''])[0]
            title = (n.get('t') or '').strip().replace('\n', ' ')[:80]
            lines.append(f"- {n.get('d', '')} {room} · [{title}]({n['link']})" if n.get('link') else f"- {n.get('d', '')} {room} · {title}")
        out.append('### 탐방·텔레그램\n' + '\n'.join(lines))
    if inbox:
        out.append('### 수집함\n' + '\n'.join(f"- [[{p}]]" + ('' if ok else ' · 확인 필요(링크 없음)') for p, ok in inbox))
    return '\n\n'.join(out)


def targets(ctx: dict, extra=()) -> list:
    """노트를 만들 종목: 공부 리스트 1티어 + 내 메모·논지 설정 종목 + extra(수집함 등)"""
    cs = {c for c, r in ctx['list'].items() if r.get('tier') == 1}
    cs |= {c for c, r in ctx['thesis'].items() if r.get('src') == 'watch'}
    cs |= {norm_code(c) for c in extra}
    return sorted(c for c in cs if c)


# ---------- 2단계: 노트 내 칸 ↔ 공부 리스트 메모(list_notes)·논지 추적(thesis_watch) ----------
LIST_KEYS = ('status', 'tier', 'why', 'ask', 'cond', 'next', 'due', 'hist')
THESIS_KEYS = ('thesis', 'wrong_if', 'base_year')


def hist_to_note(h: list) -> list:
    """list_notes hist [{d, due, t, memo}] → 노트 목록 ['2026-12-15 · IR 문의 · 메모']"""
    out = []
    for x in h or []:
        if isinstance(x, dict):
            out.append(' · '.join(v for v in (x.get('d', ''), x.get('t', ''), x.get('memo', '')) if v))
        elif x:
            out.append(str(x))
    return out


def hist_from_note(h) -> list:
    out = []
    for x in (h if isinstance(h, list) else [h] if h else []):
        parts = [p.strip() for p in str(x).split(' · ', 2)]
        d = parts[0] if re.match(r'^\d{4}-\d{2}-\d{2}$', parts[0]) else ''
        rest = parts[1:] if d else parts
        out.append({'d': d, 'due': '', 't': rest[0] if rest else '', 'memo': rest[1] if len(rest) > 1 else ''})
    return out


def read_mine(vault: Path = None, warn=print) -> dict:
    """볼트 → list_notes 형식 {코드: 메모}. 공부 리스트 칸이 하나라도 찬 노트만. 값이 틀린 칸은 빼고 알린다"""
    import list_notes as LN
    out = {}
    for c, p in index(vault or VAULT).items():
        try:
            fm, _ = read_note(p)
        except OSError:
            continue
        if not fm or not any(fm.get(k) not in (None, '', []) for k in LIST_KEYS):
            continue
        n = {}
        for k in ('status', 'tier', 'why', 'ask', 'cond', 'next', 'due'):
            if fm.get(k) in (None, '', []):
                continue
            try:
                n.update({kk: vv for kk, vv in LN.clean({k: fm[k]}).items() if vv not in ('', None)})
            except ValueError as e:
                warn(f'볼트 {p.name}: {e} — 이 칸은 빼고 읽음')
        n.setdefault('status', '공부 전')
        if fm.get('hist'):
            n['hist'] = hist_from_note(fm['hist'])
        out[c] = n
    return out


def write_mine(notes: dict, vault: Path = None, names: dict = None) -> int:
    """list_notes 형식 → 노트 속성(공부 리스트 칸만). 메모가 없어진 종목은 그 칸을 비운다. 바뀐 노트 수"""
    v = vault or VAULT
    idx = index(v)
    names = names or {}
    n_changed = 0
    for c in sorted(set(notes) | set(idx)):
        n = notes.get(c)
        p = idx.get(c)
        if p:
            fm, body = read_note(p)
            if fm is None:
                continue
        elif n:
            p = v / STOCKS / note_name(c, names.get(c) or c)
            fm, body = {'code': c, 'name': names.get(c) or c}, NEW_BODY
        else:
            continue
        new = {k: val for k, val in fm.items() if k not in LIST_KEYS}
        for k in LIST_KEYS:
            if n and n.get(k) not in (None, '', []):
                new[k] = hist_to_note(n[k]) if k == 'hist' else n[k]
        if new != fm and write_if_changed(p, join(new, body)):
            n_changed += 1
    return n_changed


def thesis_overlay(watch: dict, vault: Path = None) -> dict:
    """thesis_watch(밴드·키차트) 위에 노트의 논지·틀린조건·기준연도를 얹는다 — 노트가 이긴다. 새 종목도 더한다"""
    v = vault or VAULT
    if not v.exists():
        return watch
    w = json.loads(json.dumps(watch or {}))
    st = w.setdefault('stocks', {})
    for c, p in index(v).items():
        try:
            fm, _ = read_note(p)
        except OSError:
            continue
        if not fm or not any(fm.get(k) not in (None, '') for k in THESIS_KEYS):
            continue
        row = st.setdefault(c, {})
        for k in THESIS_KEYS:
            if fm.get(k) not in (None, ''):
                row[k] = int(fm[k]) if k == 'base_year' and str(fm[k]).isdigit() else fm[k]
        if row.get('status', '').startswith('예시'):
            row['status'] = fm.get('status') or '공부 중'
    return w


def migrate(vault: Path = None, log=print) -> dict:
    """처음 한 번: .private/list_notes.json 메모와 thesis_watch.json 논지 글을 노트로 옮긴다(노트에 이미 값이 있으면 노트가 이김)"""
    import list_notes as LN
    v = vault or VAULT
    old = LN.load(LN.FILE, use_vault=False)
    have = read_mine(v, warn=lambda *_: None)
    merged = {**old, **have}
    names = {c: (stock_file(c).get('n') or c) for c in merged}
    n1 = write_mine(merged, v, names)
    w = _read(ROOT / '.private' / 'thesis_watch.json') or {}
    n2 = 0
    idx = index(v)
    for c, row in (w.get('stocks') or {}).items():
        if str(row.get('status', '')).startswith('예시'):
            continue
        p = idx.get(c)
        if not p:
            p = v / STOCKS / note_name(c, stock_file(c).get('n') or c)
            fm, body = {'code': c, 'name': stock_file(c).get('n') or c}, NEW_BODY
        else:
            fm, body = read_note(p)
            if fm is None:
                continue
        add = {k: row[k] for k in THESIS_KEYS if row.get(k) not in (None, '') and fm.get(k) in (None, '')}
        if add and write_if_changed(p, join({**fm, **add}, body)):
            n2 += 1
    log(f'볼트로 옮김: 공부 리스트 메모 {n1}건 · 논지 {n2}건')
    return {'list': n1, 'thesis': n2}


# ---------- 3단계: 일지 ----------
def journal(vault: Path = None, ctx: dict = None, day: str = None) -> Path:
    """일지/날짜.md — 자동 블록(장 요약·내일 볼 것·할 일·1티어 새 신호·새 탐방 글) + '## 내 판단'(손대지 않음)"""
    v = vault or VAULT
    ctx = ctx or context()
    day = day or ctx['date']
    idx = index(v)
    link = lambda c: f"[[{idx[c].stem}]]" if c in idx else ((ctx['list'].get(c) or {}).get('n') or c)
    out = []
    dl = sorted(p for p in (DATA / 'daily').glob('20*.json') if p.stem <= day)
    D = _read(dl[-1]) if dl else None
    if D:
        lab = '' if D.get('date') == day else f" ({D.get('date')} 장)"
        if D.get('head'):
            out.append(f'### 장 요약{lab}\n' + '\n'.join(f'- {x}' for x in D['head']))
        nxt = (D.get('judge') or {}).get('next') or []
        if nxt:
            out.append('### 다음에 볼 것\n' + '\n'.join(f'- {x}' for x in nxt))
    due = []
    for c, p in idx.items():
        try:
            fm, _ = read_note(p)
        except OSError:
            continue
        if fm and fm.get('due') and str(fm['due']) <= day:
            due.append((str(fm['due']), c, fm.get('next') or ''))
    if due:
        out.append('### 할 일 (기한 지남·오늘)\n' + '\n'.join(f'- {d} {link(c)} — {t}' for d, c, t in sorted(due)))
    sig = [(c, x) for c, r in ctx['list'].items() if r.get('tier') == 1 for x in r.get('sig') or [] if x.get('d') == day]
    if sig:
        out.append('### 1티어 새 신호\n' + '\n'.join(f"- {link(c)} {x.get('t', '')}" for c, x in sig[:30]))
    mine = set(idx)
    vs = [(c, n) for c, r in ctx['visits'].items() for n in r.get('notes') or [] if n.get('d') == day]
    vs.sort(key=lambda t: (t[0] not in mine, t[0]))
    if vs:
        out.append('### 새 탐방·텔레그램 글\n' + '\n'.join(
            f"- {link(c)} · {(n.get('rooms') or [''])[0]} · " + (f"[{(n.get('t') or '').strip()[:60]}]({n['link']})" if n.get('link') else (n.get('t') or '').strip()[:60])
            for c, n in vs[:20]) + (f'\n- 외 {len(vs) - 20}건' if len(vs) > 20 else ''))
    if not out:
        out.append('오늘 자동으로 붙일 것이 없음')
    p = v / JOURNAL / f'{day}.md'
    if p.exists():
        fm, body = read_note(p)
        fm = fm or {}
    else:
        fm, body = {}, '## 내 판단\n\n'
    fm.update({'date': day, 'type': '일지'})
    body = set_auto_block(body, '\n\n'.join(out))
    if not p.exists():                                   # 새 일지는 자동 블록을 위에, 내 판단을 아래에
        body = body.replace('## 내 판단\n\n', '').rstrip() + '\n\n## 내 판단\n\n'
    write_if_changed(p, join(fm, body))
    return p


# ---------- 4단계: 어사이드 수집함 ----------
ASIDE = '_어사이드'
KINDS = ('영상', 'IR', '리포트', '기사', '기타')
WATCH_N = 10

ASIDE_GUIDE = """
## 어사이드 (Aside 브라우저 에이전트)
- 설정(2026-12-10): 메모리 소스 = 이 볼트(**먼저 묻기**), 권한 = 확인받기, 읽기 허용 = 볼트 전체, 쓰기 허용 = `수집함`.
- 어사이드는 볼트에 직접 쓰지 못한다(메모리 소스가 '먼저 묻기'라 무인 루틴은 승인을 못 받음). 그래서 루틴은 어사이드 기본 쓰기 폴더
  `~/.aside/u/0/beom-inbox/` 에 파일을 떨구고, `python3 vault.py pull`(평일 09:40·13:10 launchd com.kimbob.beomdashboard.vaultpull, 매일 밤 daily 에서도)이 `수집함/` 으로 옮긴 뒤
  종목 노트 자동 블록에 링크를 단다. 같은 원문 주소가 이미 있으면 버린다.
- Claude Code(범스보드 폴더)에는 `aside mcp` 가 연결돼 있다(`claude mcp remove aside -s local` 로 뗄 수 있음).
- 무료: 주 125크레딧·루틴 3개. 맥이 깨어 있고 Aside 가 열려 있어야 루틴이 돈다.
- 관심 종목 목록 `_어사이드/관심종목.md` 은 매일 자동으로 다시 써진다(내 종목 먼저, 없으면 1티어 중 신호 많은 순 10개).

### 루틴 1 — 평일 08:30, 권한 Guard
```
~/Beom's Vault/_어사이드/관심종목.md 의 종목마다, 그 회사의 공식 IR 페이지·공식 유튜브 채널·DART 에서 지난 24시간 안에 올라온
새 자료(실적 발표, IR 자료, 영상, 공시 설명)를 찾아라. 새 자료 하나마다 ~/.aside/u/0/beom-inbox/ 에 'YYYY-MM-DD 회사명 제목.md' 파일을 만든다(볼트에는 직접 쓰지 않는다).
파일 맨 위 속성: code(6자리 종목 코드, 따옴표), kind(영상/IR/리포트/기사/기타 중 하나), src(사이트 이름), url(원문 주소), date(자료 날짜 YYYY-MM-DD), checked: false
본문: 핵심 3~5줄. 숫자는 원문에 있는 그대로 단위와 함께 쓰고, 원문에 없는 숫자는 만들지 않는다. 영상은 몇 분 몇 초에 나온 말인지 적는다.
이미 같은 url 의 파일이 ~/Beom's Vault/수집함/ 에 있으면 만들지 않는다. 새 자료가 없으면 아무 파일도 만들지 않는다. 사이트에 글을 쓰거나 로그인 정보를 바꾸지 않는다.
```

### 루틴 2 — 토 10:00, 권한 Guard (로그인 필요한 사이트 — 사이트는 직접 골라 넣기)
```
내가 로그인해 둔 [사이트 이름·주소] 에서 지난 7일 새 글 중 ~/Beom's Vault/_어사이드/관심종목.md 종목이 나오는 글만 골라,
글마다 ~/.aside/u/0/beom-inbox/ 에 루틴 1과 같은 형식으로 파일을 만든다. 본문은 요약 3줄과 원문 주소만, 원문을 길게 옮기지 않는다.
```

### 루틴 3 — 비워 둠 (무료는 3개까지)
"""


def watch_list(vault: Path, ctx: dict) -> list:
    """어사이드가 볼 종목: 내 종목(상태 공부 중·보유, 논지 있음) 먼저, 모자라면 1티어 중 신호 많은 순"""
    mine = []
    for c, p in index(vault).items():
        try:
            fm, _ = read_note(p)
        except OSError:
            continue
        if fm and (fm.get('status') in ('공부 중', '보유') or fm.get('thesis')):
            mine.append(c)
    t1 = sorted((c for c, r in ctx['list'].items() if r.get('tier') == 1 and c not in mine),
                key=lambda c: (-len(ctx['list'][c].get('sig') or []), -(ctx['list'][c].get('mc') or 0)))
    return (mine + t1)[:max(WATCH_N, len(mine))]


def write_watch(vault: Path, ctx: dict) -> Path:
    cs = watch_list(vault, ctx)
    nm = lambda c: (ctx['list'].get(c) or {}).get('n') or (ctx['names'].get(c) or {}).get('n') or c
    lines = [f'# 어사이드 관심 종목 ({ctx["date"]} 자동 — 고치지 말고 종목 노트의 status 를 바꿀 것)', '']
    lines += [f'- {nm(c)} ({c})' for c in cs]
    p = vault / ASIDE / '관심종목.md'
    write_if_changed(p, '\n'.join(lines) + '\n')
    return p


# 어사이드는 볼트(메모리 소스 '먼저 묻기')에 직접 못 쓴다 — 무인 루틴은 승인을 받을 수 없어서. 그래서 어사이드 기본 쓰기 폴더에
# 떨군 파일을 여기서 수집함으로 옮긴다(2026-12-10 시험에서 확인). 볼트는 계속 '먼저 묻기'로 둔다.
DROP = Path(os.environ.get('BEOM_ASIDE_DROP') or Path.home() / '.aside' / 'u' / '0' / 'beom-inbox')


def pull(vault: Path = None, drop: Path = None, log=print) -> list:
    """어사이드 떨굼 폴더의 .md → 수집함. 같은 원문 주소가 이미 있으면 버림. 옮긴 파일 이름 목록"""
    v, d = vault or VAULT, drop or DROP
    if not d.exists():
        return []
    have = {}
    for q in (v / INBOX).glob('*.md'):
        try:
            fm, _ = read_note(q)
        except OSError:
            continue
        if fm and fm.get('url'):
            have[str(fm['url']).strip()] = q.name
    moved = []
    for src in sorted(d.glob('*.md')):
        try:
            text = src.read_text(encoding='utf-8')
        except OSError:
            continue
        fm, _ = split(text)
        url = str((fm or {}).get('url') or '').strip()
        if url and url in have:
            src.unlink()
            log(f'  수집함에 이미 있음(같은 주소) → 버림: {src.name}')
            continue
        name = BAD.sub(' ', src.stem).strip() or 'untitled'
        dst = v / INBOX / f'{name}.md'
        i = 2
        while dst.exists():
            dst = v / INBOX / f'{name} ({i}).md'
            i += 1
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text, encoding='utf-8')
        src.unlink()
        if url:
            have[url] = dst.name
        moved.append(dst.name)
    if moved:
        log(f'어사이드 → 수집함 {len(moved)}건: ' + ', '.join(moved[:5]))
    return moved


def inbox_check(vault: Path = None) -> list:
    """수집함 노트 점검 → [(파일, 문제)] — 속성 없음·코드 없음·원문 주소 없음·종류 틀림·같은 주소 두 번"""
    v = vault or VAULT
    probs, seen = [], {}
    for p in sorted((v / INBOX).glob('*.md')):
        try:
            fm, _ = read_note(p)
        except OSError:
            continue
        if not fm:
            probs.append((p.name, '속성 없음'))
            continue
        codes = fm.get('code') if isinstance(fm.get('code'), list) else [fm.get('code')]
        if not any(re.match(r'^[0-9A-Z]{6}$', norm_code(c)) for c in codes if c):
            probs.append((p.name, '종목 코드 없음'))
        url = str(fm.get('url') or '')
        if not url.startswith('http'):
            probs.append((p.name, '원문 주소 없음'))
        elif url in seen:
            probs.append((p.name, f'같은 주소가 {seen[url]} 에도 있음'))
        else:
            seen[url] = p.name
        if fm.get('kind') and fm['kind'] not in KINDS:
            probs.append((p.name, f"종류 '{fm['kind']}' (영상/IR/리포트/기사/기타)"))
    return probs


# ---------- 명령 ----------
GUIDE = """# 사용법

이 볼트는 범스보드(~/Beom's Dashboard)의 짝이다. 이 컴퓨터에만 있고 인터넷에 올라가지 않는다.

## 종목 노트 (`종목/이름 (코드).md`)
- 위쪽 속성 중 **내 칸**만 쓴다. 매일 대시보드가 읽어 공부 리스트·논지 추적에 반영한다.
  - `status`: 공부 전 / 공부 중 / 보유 / 제외  ·  `tier`: 1~3 이면 티어 고정(비우면 자동)
  - `why` 왜 보는지 · `ask` 회사에 물어볼 것 · `cond` 어떤 조건이면 볼지
  - `next` 다음 행동 · `due` 날짜(YYYY-MM-DD) — 지나면 `할 일` 표에 뜬다
  - `thesis` 논지 한 줄 · `wrong_if` 틀렸다고 볼 조건 · `base_year` 밸류 기준 연도 → 논지 추적
  - `hist` 끝낸 행동 기록(`python3 list_notes.py done 코드 "메모"` 가 한 줄 더함)
- **자동 칸**(`code` `name` `auto_tier` `mcap`(억원) `por` `sector` `signals` `updated`)과 본문의 `자동 시작`~`자동 끝` 블록은 매일 다시 써지니 고치지 않는다.
- 자유 글은 `## 내 메모` 아래에 쓴다.
- 노트가 생기는 종목: 공부 리스트 1티어 + 내 칸이 찬 종목 + 논지 설정 종목 + 수집함에 코드가 붙은 종목. 티어가 내려가도 노트는 남는다.
- 새 종목 노트를 직접 만들 때는 이름을 `종목명 (005930)` 처럼 짓고 내 칸만 채우면 다음 갱신 때 자동 칸이 붙는다.

## 표 (Bases)
- `종목.base`: 1티어 / 내 종목 / 전체  ·  `할 일.base`: `due` 가 오늘 이전인 노트  ·  `수집함.base`: 어사이드가 넣은 자료

## 일지 (`일지/날짜.md`)
- 매일 자동: 기한 지난 할 일, 1티어 새 신호, 새 탐방 글. 아래 `## 내 판단` 칸에 쓴다.

## 수집함 (`수집함/`) — 어사이드가 넣는 곳
속성: `code`(종목 코드, 여러 개면 목록) · `kind`(영상 / IR / 리포트 / 기사 / 기타) · `src`(사이트 이름) · `url`(원문 주소, 필수) · `date`(자료 날짜) · `checked`(내가 확인했으면 true)
본문: 요약 3~5줄. 숫자는 원문에 있는 그대로 단위와 함께. 원문 주소가 없으면 종목 노트에 '확인 필요'로만 붙는다.
"""

BASES = {
    '종목.base': """filters:
  and:
    - file.inFolder("종목")
properties:
  note.status:
    displayName: 상태
  note.tier:
    displayName: 티어 고정
  note.auto_tier:
    displayName: 자동 티어
  note.mcap:
    displayName: 시총(억)
  note.por:
    displayName: POR
  note.sector:
    displayName: 업종
  note.signals:
    displayName: 신호
  note.next:
    displayName: 다음 행동
  note.due:
    displayName: 기한
  note.thesis:
    displayName: 논지
views:
  - type: table
    name: 1티어
    filters:
      and:
        - auto_tier == 1
    sort:
      - property: mcap
        direction: DESC
    order:
      - file.name
      - status
      - sector
      - mcap
      - por
      - signals
      - next
      - due
  - type: table
    name: 내 종목
    filters:
      or:
        - status == "공부 중"
        - status == "보유"
        - '!tier.isEmpty()'
        - '!thesis.isEmpty()'
    sort:
      - property: status
        direction: ASC
    order:
      - file.name
      - status
      - tier
      - auto_tier
      - thesis
      - next
      - due
      - mcap
  - type: table
    name: 전체
    sort:
      - property: mcap
        direction: DESC
    order:
      - file.name
      - status
      - auto_tier
      - sector
      - mcap
      - por
      - signals
""",
    '할 일.base': """filters:
  and:
    - file.inFolder("종목")
    - '!due.isEmpty()'
properties:
  note.next:
    displayName: 다음 행동
  note.due:
    displayName: 기한
  note.status:
    displayName: 상태
views:
  - type: table
    name: 기한 지남·오늘
    filters:
      and:
        - date(due) <= today()
    sort:
      - property: due
        direction: ASC
    order:
      - file.name
      - next
      - due
      - status
  - type: table
    name: 전부
    sort:
      - property: due
        direction: ASC
    order:
      - file.name
      - next
      - due
      - status
""",
    '수집함.base': """filters:
  and:
    - file.inFolder("수집함")
properties:
  note.kind:
    displayName: 종류
  note.src:
    displayName: 출처
  note.date:
    displayName: 날짜
  note.checked:
    displayName: 확인
views:
  - type: table
    name: 확인 안 함
    filters:
      and:
        - checked != true
    sort:
      - property: date
        direction: DESC
    order:
      - file.name
      - code
      - kind
      - src
      - date
      - url
  - type: table
    name: 전부
    sort:
      - property: date
        direction: DESC
    order:
      - file.name
      - code
      - kind
      - src
      - date
      - checked
""",
}


def git(vault: Path, *args, check=False):
    return subprocess.run(['git', '-C', str(vault), *args], capture_output=True, text=True, check=check)


def init(vault: Path = None) -> list:
    """볼트 폴더·사용법·Bases·로컬 git — 이미 있는 파일은 건드리지 않는다. 만든 것 목록"""
    v = vault or VAULT
    made = []
    for d in (STOCKS, INBOX, JOURNAL):
        if not (v / d).exists():
            (v / d).mkdir(parents=True)
            made.append(d + '/')
    if not (v / ASIDE).exists():
        (v / ASIDE).mkdir(parents=True)
        made.append(ASIDE + '/')
    files = {'_사용법.md': GUIDE + ASIDE_GUIDE, **BASES,
             '.gitignore': '.obsidian/workspace*.json\n.obsidian/cache\n.trash/\n*.tmp\n.DS_Store\n'}
    for name, text in files.items():
        p = v / name
        if not p.exists():
            p.write_text(text, encoding='utf-8')
            made.append(name)
    g = v / '_사용법.md'
    if g.exists() and '## 어사이드' not in g.read_text(encoding='utf-8'):
        g.write_text(g.read_text(encoding='utf-8').rstrip() + '\n' + ASIDE_GUIDE, encoding='utf-8')
        made.append('_사용법.md 어사이드 칸')
    if not (v / '.git').exists():
        git(v, 'init', '-q')
        git(v, 'config', 'user.name', 'vault')
        git(v, 'config', 'user.email', 'vault@localhost')
        made.append('.git (로컬 전용, 원격 없음)')
    return made


def commit(vault: Path, msg: str) -> bool:
    if not (vault / '.git').exists():
        return False
    git(vault, 'add', '-A')
    r = git(vault, 'commit', '-q', '-m', msg)
    return r.returncode == 0


def inbox_items(vault: Path) -> dict:
    """수집함 노트 → 코드별 [(노트 이름, 원문 주소 있음)]"""
    out = {}
    for p in sorted((vault / INBOX).glob('*.md')):
        try:
            fm, _ = read_note(p)
        except OSError:
            continue
        if not fm:
            continue
        codes = fm.get('code')
        codes = codes if isinstance(codes, list) else [codes]
        ok = bool(str(fm.get('url') or '').startswith('http'))
        for c in codes:
            c = norm_code(c)
            if c:
                out.setdefault(c, []).append((p.stem, ok))
    return out


def build(vault: Path = None, ctx: dict = None, log=print) -> dict:
    """종목 노트 만들기·자동 칸 갱신. {'new': n, 'upd': n, 'skip': [깨진 노트]}"""
    v = vault or VAULT
    if not v.exists():
        return {'new': 0, 'upd': 0, 'skip': [], 'off': True}
    init(v)
    ctx = ctx or context()
    idx = index(v)
    try:                                     # 떨굼 폴더는 진짜 볼트로만 (시험용 임시 볼트가 진짜 파일을 가져가지 않게)
        if v == VAULT:
            pull(v, log=log)
    except Exception as e:
        log(f'어사이드 떨굼 폴더 옮기기 실패: {e}')
    inbox = inbox_items(v)
    mine = [c for c, p in idx.items()]
    res = {'new': 0, 'upd': 0, 'skip': []}
    for c in sorted(set(targets(ctx, inbox)) | set(mine)):
        sf = stock_file(c)
        af = auto_fields(c, ctx, sf)
        p = idx.get(c)
        if p:
            fm, body = read_note(p)
            if fm is None:                       # 속성이 깨진 노트는 건드리지 않는다
                res['skip'].append(p.name)
                continue
        else:
            p = v / STOCKS / note_name(c, af['name'])
            fm, body = {}, NEW_BODY
        new_fm = {**{k: fm[k] for k in fm if k not in AUTO}, **{k: val for k, val in af.items() if val is not None}}
        if fm.get('code'):
            new_fm['code'] = fm['code'] if norm_code(fm['code']) == c else c
        text = join(new_fm, set_auto_block(body, auto_block(c, ctx, sf, inbox.get(c, []))))
        existed = p.exists()
        if write_if_changed(p, text):
            res['upd' if existed else 'new'] += 1
    try:
        write_watch(v, ctx)
        res['inbox_probs'] = inbox_check(v)
    except Exception as e:
        log(f'어사이드 목록·수집함 점검 실패: {e}')
    try:
        res['journal'] = journal(v, ctx).name
    except Exception as e:                       # 일지가 실패해도 종목 노트는 그대로
        log(f'일지 실패: {e}')
    if commit(v, f"자동 갱신 {ctx['date']}"):
        res['commit'] = True
    if res.get('inbox_probs'):
        log(f"  수집함 확인 필요 {len(res['inbox_probs'])}건: " + ' · '.join(f'{f} {w}' for f, w in res['inbox_probs'][:3]))
    log(f"볼트 {v}: 새 노트 {res['new']} · 갱신 {res['upd']}" + (f" · 속성 깨져 건너뜀 {len(res['skip'])}: {', '.join(res['skip'][:5])}" if res['skip'] else ''))
    return res


def status(vault: Path = None) -> dict:
    v = vault or VAULT
    idx = index(v)
    today = date.today().isoformat()
    filled, due = 0, []
    for c, p in idx.items():
        fm, _ = read_note(p)
        fm = fm or {}
        if any(fm.get(k) not in (None, '', []) for k in MINE if k != 'status') or fm.get('status') not in (None, '공부 전'):
            filled += 1
        if fm.get('due') and str(fm['due']) <= today:
            due.append((str(fm['due']), fm.get('name') or c, fm.get('next') or ''))
    return {'notes': len(idx), 'filled': filled, 'due': sorted(due)}


def main(argv=None) -> int:
    a = (argv if argv is not None else sys.argv[1:]) or ['build']
    if a[0] == 'init':
        made = init()
        print(f'볼트 {VAULT}: ' + (', '.join(made) if made else '이미 다 있음'))
        return 0
    if a[0] == 'build':
        if not VAULT.exists():
            print(f'볼트 {VAULT} 없음 — python3 vault.py init 먼저')
            return 1
        build()
        return 0
    if a[0] == 'pull':                         # 떨굼 폴더 → 수집함 → 종목 노트 링크까지 (launchd 평일 09:40·13:10)
        if not VAULT.exists():
            return 1
        build()
        return 0
    if a[0] == 'inbox':
        pull()
        probs = inbox_check()
        print(f'수집함 {len(list((VAULT / INBOX).glob("*.md")))}건 · 확인 필요 {len(probs)}건')
        for f, w in probs:
            print(f'  {f}: {w}')
        return 0
    if a[0] == 'journal':
        print(journal(day=a[1] if len(a) > 1 else None))
        return 0
    if a[0] == 'migrate':
        init()
        migrate()
        return 0
    if a[0] == 'status':
        s = status()
        print(f"노트 {s['notes']} · 내 칸 찬 노트 {s['filled']} · 기한 지난 할 일 {len(s['due'])}")
        for d, n, t in s['due']:
            print(f'  {d} {n} — {t}')
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main())
