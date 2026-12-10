"""
공부 리스트 내 메모 (.private/list_notes.json — 종목 코드 → 의도·질문·조건·다음 행동·상태·티어 고정). 계획 docs/tier-list-plan.md 2-4

파일은 git 에도 공개 사이트에도 올리지 않는다(.private/ 는 비공개 저장소 작업 폴더). 메모는 list.json(이 컴퓨터용)에만 들어가고
list_pub.json(공개판)에는 들어가지 않는다 (build_list.py · listsig.apply_notes / public_view).
화면 입력 칸은 로컬 serve.py 의 저장 주소(127.0.0.1 만)가 이 모듈로 같은 파일을 쓴다.

메모 항목
  why     왜 보는지        ask   회사에 물어볼 것        cond  지금 안 본다면 어떤 조건이면 볼지
  next    다음 행동        due   다음 행동 날짜(YYYY-MM-DD)
  status  공부 전 / 공부 중 / 보유 / 제외 (제외 = 리스트에서 뺌)
  tier    1~3 이면 티어 고정 (사람이 고정한 티어가 자동 티어를 이긴다), 없으면 자동

  python3 list_notes.py add 005930 --why "HBM 공급 확대" --ask "증설 일정" --cond "추정 상향 이어질 때" --next "IR 문의" --due 2026-12-15 --status 공부 중 --tier 1
  python3 list_notes.py list [--due] [--status 보유]     # --due: 다음 행동 날짜가 오늘 이전인 것만
  python3 list_notes.py done 005930 ["한 일 메모"]       # 다음 행동을 끝낸 것으로 (기록 hist 에 남기고 next·due 비움)
  python3 list_notes.py rm 005930                        # 메모 지우기
"""

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FILE = ROOT / '.private' / 'list_notes.json'
_DEFAULT = FILE
NAMES = ROOT / 'public' / 'data' / 'names.json'
STATUS = ('공부 전', '공부 중', '보유', '제외')
TEXT = ('why', 'ask', 'cond', 'next')        # 글 칸 (MAX_LEN 자까지)
MAX_LEN = 600
CODE = re.compile(r'^[0-9A-Z]{6}$')
DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def norm_code(c) -> str:
    c = str(c or '').strip().upper()
    if not CODE.match(c):
        raise ValueError(f'종목 코드는 6자리여야 합니다: {c!r}')
    return c


def _vault_on(path: Path) -> bool:
    """기본 파일을 쓸 때만, 볼트(~/Beom's Vault)가 있으면 볼트가 원본 (docs/vault-plan.md 2단계). 시험·다른 경로는 JSON 그대로"""
    if path != _DEFAULT:
        return False
    try:
        import vault
        return vault.VAULT.exists()
    except Exception:
        return False


def load(path: Path = None, use_vault: bool = True) -> dict:
    """코드 → 메모. 볼트가 있으면 종목 노트 속성에서 읽고 JSON 사본을 다시 쓴다. 파일이 없거나 깨졌으면 빈 dict"""
    path = path or FILE
    if use_vault and _vault_on(path):
        import vault
        notes = vault.read_mine()
        _write_json(notes, path)
        return notes
    try:
        d = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    s = d.get('stocks') if isinstance(d, dict) else None
    return s if isinstance(s, dict) else {}


def save(notes: dict, path: Path = None) -> None:
    """JSON 에 쓰고, 볼트가 있으면 종목 노트 속성(공부 리스트 칸)에도 쓴다"""
    path = path or FILE
    _write_json(notes, path)
    if _vault_on(path):
        import vault
        vault.write_mine(notes, names=_names())


def _write_json(notes: dict, path: Path) -> None:
    """임시 파일에 쓰고 바꿔치기 (쓰다 끊겨도 옛 파일이 남는다)"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.list_notes.', suffix='.tmp', dir=str(path.parent))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump({'v': 1, 'stocks': notes}, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def clean(fields: dict) -> dict:
    """들어온 항목 중 아는 것만, 값을 검사해서 돌려준다. 빈 글·None 은 '비움'으로 남긴다 (put 이 지운다)"""
    out = {}
    for k in TEXT:
        if k in fields:
            v = str(fields[k] or '').strip()
            if len(v) > MAX_LEN:
                raise ValueError(f'{k} 가 너무 깁니다 ({len(v)}자 > {MAX_LEN}자)')
            out[k] = v
    if 'due' in fields:
        v = str(fields['due'] or '').strip()
        if v:
            if not DATE.match(v):
                raise ValueError(f'날짜는 YYYY-MM-DD: {v!r}')
            date.fromisoformat(v)
        out['due'] = v
    if 'status' in fields:
        v = str(fields['status'] or '').strip()
        if v not in STATUS:
            raise ValueError(f'상태는 {" / ".join(STATUS)} 중 하나: {v!r}')
        out['status'] = v
    if 'tier' in fields:
        v = fields['tier']
        if v in (None, '', 0, '0'):
            out['tier'] = None
        else:
            try:
                v = int(v)
            except (TypeError, ValueError):
                raise ValueError(f'티어는 1~3: {v!r}')
            if v not in (1, 2, 3):
                raise ValueError(f'티어는 1~3: {v!r}')
            out['tier'] = v
    return out


def put(notes: dict, code: str, fields: dict, today: str = None) -> dict:
    """메모 한 건 넣기·고치기 (notes 를 직접 바꾸고 그 메모를 돌려준다). 줄 때 준 항목만 바뀐다"""
    c = norm_code(code)
    f = clean(fields)
    n = dict(notes.get(c) or {})
    n.setdefault('status', '공부 전')
    for k, v in f.items():
        if v in ('', None):
            n.pop(k, None)
        else:
            n[k] = v
    n.setdefault('status', '공부 전')
    n['upd'] = today or date.today().isoformat()
    notes[c] = n
    return n


def done(notes: dict, code: str, memo: str = '', today: str = None) -> dict:
    """다음 행동을 끝낸 것으로: 기록(hist)에 남기고 next·due 를 비운다"""
    c = norm_code(code)
    n = notes.get(c)
    if not n:
        raise KeyError(f'{c} 메모가 없습니다')
    today = today or date.today().isoformat()
    what = (n.get('next') or '').strip()
    if not what and not n.get('due'):
        raise ValueError(f'{c} 에 끝낼 다음 행동이 없습니다')
    n.setdefault('hist', []).append({'d': today, 'due': n.get('due', ''), 't': what, 'memo': str(memo or '').strip()[:MAX_LEN]})
    n.pop('next', None)
    n.pop('due', None)
    n['upd'] = today
    return n


def remove(notes: dict, code: str) -> bool:
    return notes.pop(norm_code(code), None) is not None


def is_due(n: dict, today: str) -> bool:
    """다음 행동 날짜가 오늘이거나 지났고 제외한 종목이 아니면 도래"""
    return bool(n.get('due')) and n['due'] <= today and n.get('status') != '제외'


def due_list(notes: dict, today: str) -> list:
    """다음 행동 날짜가 도래한 것 [(코드, 메모)], 오래된 날짜 먼저"""
    return sorted(((c, n) for c, n in notes.items() if is_due(n, today)), key=lambda x: (x[1]['due'], x[0]))


def _names() -> dict:
    try:
        return {c: n for c, n, _ in json.loads(NAMES.read_text(encoding='utf-8'))}
    except (OSError, ValueError):
        return {}


def line(c: str, n: dict, name: str = '') -> str:
    head = f"{c} {name or ''} [{n.get('status', '')}]" + (f" · {n['tier']}티어 고정" if n.get('tier') else '')
    rows = [head]
    for k, lab in (('why', '왜'), ('ask', '물어볼 것'), ('cond', '볼 조건')):
        if n.get(k):
            rows.append(f'    {lab}: {n[k]}')
    if n.get('next') or n.get('due'):
        rows.append(f"    다음: {n.get('next', '')} ({n.get('due') or '날짜 없음'})")
    return '\n'.join(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='공부 리스트 내 메모')
    sub = ap.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('add', help='메모 넣기·고치기 (준 항목만 바뀜, 빈 글 "" 이면 지움)')
    a.add_argument('code')
    a.add_argument('--why')
    a.add_argument('--ask')
    a.add_argument('--cond')
    a.add_argument('--next')
    a.add_argument('--due')
    a.add_argument('--status', choices=STATUS)
    a.add_argument('--tier', help='1~3 고정, 0 이면 고정 해제')
    ls = sub.add_parser('list', help='메모 목록')
    ls.add_argument('--due', action='store_true', help='다음 행동 날짜가 오늘 이전인 것만')
    ls.add_argument('--status', choices=STATUS)
    d = sub.add_parser('done', help='다음 행동 끝냄')
    d.add_argument('code')
    d.add_argument('memo', nargs='?', default='')
    r = sub.add_parser('rm', help='메모 지움')
    r.add_argument('code')
    args = ap.parse_args(argv)

    notes = load()
    today = date.today().isoformat()
    try:
        if args.cmd == 'add':
            f = {k: getattr(args, k) for k in ('why', 'ask', 'cond', 'next', 'due', 'status', 'tier') if getattr(args, k) is not None}
            if f.get('next') and DATE.match(f['next']) and 'due' not in f:     # --next 2026-12-15 처럼 날짜만 주면 날짜 칸으로
                f['due'] = f.pop('next')
            n = put(notes, args.code, f, today)
            save(notes)
            print(line(norm_code(args.code), n, _names().get(norm_code(args.code), '')))
        elif args.cmd == 'list':
            nm = _names()
            items = due_list(notes, today) if args.due else sorted(notes.items())
            items = [(c, n) for c, n in items if not args.status or n.get('status') == args.status]
            for c, n in items:
                print(line(c, n, nm.get(c, '')))
            print(f'-- {len(items)}건' + (f' (다음 행동 {today} 이전)' if args.due else ''))
        elif args.cmd == 'done':
            n = done(notes, args.code, args.memo, today)
            save(notes)
            print(f'{norm_code(args.code)} 다음 행동 끝냄 (기록 {len(n["hist"])}건)')
        elif args.cmd == 'rm':
            ok = remove(notes, args.code)
            save(notes)
            print('지웠습니다' if ok else '메모가 없습니다')
    except (ValueError, KeyError) as e:
        print(f'오류: {e.args[0] if e.args else e}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
