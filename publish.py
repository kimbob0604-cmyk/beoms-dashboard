"""
GitHub Pages 배포: public/ 화면 + 최근 KEEP_DAYS일 데이터 → origin 의 gh-pages 브랜치

- 날짜별 데이터(growth·flow·high·dart)는 최근 KEEP_DAYS개만, 종목 상세(stocks)·차트(chart)·리포트(reports)·홈(home.json)은 현재 파일 그대로.

매번 gh-pages 를 커밋 하나짜리로 새로 만들어 강제 푸시한다. 매일 수십 MB 의 JSON 이 바뀌어도
저장소 히스토리가 불어나지 않게 하기 위해서다. 코드(main 브랜치)는 건드리지 않는다.
배포용 저장소(.publish/)를 지워 없애지 않고 두어, 원격에 이미 있는 파일은 다시 올리지 않는다
(장중 1분마다 home.json 만 바뀔 때 몇 KB 만 올라간다).
푸시한 뒤 배포 워크플로(.github/workflows/pages.yml)를 부른다 — Pages 소스가 'GitHub Actions' 라 푸시만으로는 사이트가 안 바뀐다
(브랜치 배포의 시간당 10회 한도를 피하려고 2026-11-19 에 바꿈).

  python3 publish.py
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / 'public'
DATA = PUBLIC / 'data'
DATED = ('growth', 'flow', 'high', 'highx', 'dart', 'digest', 'docpool', 'daily')   # 날짜별 JSON + dates.json (docpool = 리포트 탭 @DOC_POOL 글 목록 — 제목·증권사·의견·목표가·링크만, 2026-11-17 사용자 승인으로 공개, daily = 데일리 탭(daily_close.py → daily_page.py), 2026-12-09 사용자 승인으로 공개)
CURRENT = ('stocks', 'chart', 'reports', 'events', 'bt', 'st', 'vchart', 'earn', 'fund', 'etf')   # 최신 파일만 (vchart = 탐방 탭 차트, earn = 실적 발표 덱 1년, etf = 종목별 ETF 편입)
FILES = ('home.json', 'names.json', 'quotes.json', 'events.json', 'digest_index.json', 'digest_weekly.json',
         'etf_flow.json', 'calls_index.json', 'rebal.json', 'semi.json', 'live_base.json', 'live_high.json', 'flowi.json', 'season.json', 'turn.json', 'ratios.json')   # season.json = 계절성 판(build_season.py, 집계 통계만), turn.json = 정점·빈 수급(build_turn.py)   # semi.json = 반도체·AI 인프라 탭, live_base.json·live_high.json = 맥이 잘 때 Actions 장중 갱신 기준(cloud_live.py — 홈·시세, 신고가)   # rebal.json = 수급 탭 지수 정기변경 칸(build_rebal.py)   # flowi.json = 수급 탭 장중 잠정 칸(flow_intraday.py)   # 최신 단일 파일. 소비재(consumer·trends·naver_trends·news·altdata)는 2026-11-26 Beom's Consumer(로컬 사이트)로 옮겨 올리지 않는다. 바이오(bio.json·bio.html)도 2026-11-30 Beom's Bio(로컬)로 옮겨 올리지 않는다
# 공개용으로 따로 만든 파일 → 배포본에서의 이름. 탐방 탭: 이 컴퓨터용 visits.json(1:1 대화·공개 채널 원문 포함)은 올리지 않고
# build_visits.public_view 가 줄인 visits_pub.json 을 data/visits.json 으로 올린다
# 공부 리스트: 암호 배포 사이트(컨슈머·IPO·PQC)에서 온 신호의 숫자를 뺀 list_pub.json 을 data/list.json 으로 올린다 (listsig.public_view)
# 논지 추적: 밴드·메모·내가 고른 종목·잠긴 사이트(컨슈머·PQC) 값을 뺀 thesis_pub.json 을 data/thesis.json 으로 올린다 (thesis.public_view)
RENAMED = {'visits_pub.json': 'visits.json', 'list_pub.json': 'list.json', 'thesis_pub.json': 'thesis.json'}
KEEP_DAYS = 90
BRANCH = 'gh-pages'
REPO = ROOT / '.publish'   # 배포용 작업 저장소 (gitignore)
PAGES_WORKFLOW = 'pages.yml'                   # gh-pages → GitHub Pages 배포 워크플로 (main 브랜치)
DISPATCHED = REPO / '.git' / 'pages_dispatched'   # 배포 워크플로를 마지막으로 부른 gh-pages 커밋
# 아직 공개하면 안 되는 화면·데이터 (public/ 기준 경로, 한 줄에 하나). 이 파일이 있으면 배포에서 빼고,
# 다른 화면의 탭 링크도 지운다. 공개해도 되면 해당 줄(또는 파일)을 지우면 된다.
HOLD_FILE = ROOT / 'publish_hold.txt'


def git(*args, cwd):
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def stamp_assets(out: Path):
    """HTML 의 js/css 주소에 내용 해시를 붙인다 (?v=…). GitHub Pages 가 10분 캐시하므로,
    배포 직후 옛 스크립트와 새 데이터가 섞여 화면이 깨지는 것을 막는다."""
    def ver(m):
        f = out / m.group(2)
        if not f.exists():
            return m.group(0)
        h = hashlib.sha1(f.read_bytes()).hexdigest()[:8]
        return f'{m.group(1)}{m.group(2)}?v={h}"'
    for page in out.glob('*.html'):
        s = page.read_text(encoding='utf-8')
        page.write_text(re.sub(r'((?:src|href)=")((?:js|css)/[\w.-]+\.(?:js|css))"', ver, s), encoding='utf-8')


def held() -> set:
    if not HOLD_FILE.exists():
        return set()
    return {ln.strip() for ln in HOLD_FILE.read_text(encoding='utf-8').splitlines()
            if ln.strip() and not ln.startswith('#')}


def apply_hold(out: Path, hold: set):
    """보류한 파일을 지우고, 다른 화면에서 그 화면으로 가는 탭 링크를 뺀다"""
    for rel in hold:
        f = out / rel
        if f.is_file():
            f.unlink()
        elif f.is_dir():      # 데이터 폴더째 보류 (예: data/st)
            shutil.rmtree(f)
    pages = [h for h in hold if h.endswith('.html')]
    if not pages:
        return
    pat = re.compile(r'\n?[ \t]*<a class="tab[^"]*" href="(?:' + '|'.join(map(re.escape, pages)) + r')">[^<]*</a>')
    for page in out.glob('*.html'):
        s = page.read_text(encoding='utf-8')
        page.write_text(pat.sub('', s), encoding='utf-8')


def stage(out: Path) -> int:
    """배포할 파일을 out 에 모은다. 이익 성장 데이터 날짜 수를 돌려준다."""
    shutil.copytree(PUBLIC, out, ignore=shutil.ignore_patterns('data'), dirs_exist_ok=True)
    counts = {}
    for folder in DATED:
        src, dst = DATA / folder, out / 'data' / folder
        dates = sorted((p.stem for p in src.glob('20*.json')), reverse=True)[:KEEP_DAYS]
        dst.mkdir(parents=True)
        for d in dates:
            shutil.copy2(src / f'{d}.json', dst / f'{d}.json')
        (dst / 'dates.json').write_text(json.dumps(dates))
        counts[folder] = len(dates)
    if (DATA / 'dart' / 's').exists():   # 종목별 최근 공시
        shutil.copytree(DATA / 'dart' / 's', out / 'data' / 'dart' / 's')
    for folder in CURRENT:
        if (DATA / folder).exists():
            shutil.copytree(DATA / folder, out / 'data' / folder)
    for f in FILES:
        if (DATA / f).exists():
            shutil.copy2(DATA / f, out / 'data' / f)
    for src, dst in RENAMED.items():
        if (DATA / src).exists():
            shutil.copy2(DATA / src, out / 'data' / dst)
    # 탐방 전체판(이 컴퓨터용 visits.json: 1:1·공개 채널 원문 포함)은 STUDY_PASS 로 잠가 data/visits_full.json.enc 로 함께 올린다.
    # 화면(visit.js)이 data/visits_lock.json 을 보고 암호를 물어 브라우저 안에서 푼다. 암호가 없으면 공개판만 (2026-11-20 사용자 요청)
    try:
        import study_crypt
        pw = study_crypt.password()
        if pw and (DATA / 'visits.json').exists():
            n = study_crypt.seal_file(DATA / 'visits.json', out / 'data' / 'visits_full.json.enc', pw, 'visits_full.json')
            (out / 'data' / 'visits_lock.json').write_text(json.dumps(study_crypt.lock_obj(pw)))
            print(f'탐방 전체판 잠금 배포: {n / 1e6:.1f}MB')
    except Exception as e:
        print(f'탐방 전체판 잠금 실패(공개판만 배포): {e}')
    # 컨콜 전문 전체 번역(.private/calls)은 STUDY_PASS 로 잠가 data/calls/*.json.enc 로만 올린다.
    # 색인(calls_index.json)에는 본문이 없다. 암호가 없으면 전문은 올리지 않는다.
    try:
        import study_crypt
        pw = study_crypt.password()
        src = ROOT / '.private' / 'calls'
        if pw and src.exists():
            n = 0
            for f in sorted(src.glob('*.json')):
                study_crypt.seal_file(f, out / 'data' / 'calls' / (f.name + '.enc'), pw, f'calls/{f.name}')
                n += 1
            if n:
                (out / 'data' / 'calls_lock.json').write_text(json.dumps(study_crypt.lock_obj(pw)))
                print(f'컨콜 전문 잠금 배포: {n}건')
    except Exception as e:
        print(f'컨콜 전문 잠금 실패(전문 없이 배포): {e}')
    hold = held()   # Beom's Study 는 늘 보류 — 다른 사이트(beoms-study)로 publish_study.py 가 올린다
    if hold:
        apply_hold(out, hold)
        print('공개 보류:', ', '.join(sorted(hold)))
    stamp_assets(out)
    (out / '.nojekyll').touch()   # Jekyll 처리 없이 파일 그대로 서빙
    print('배포 데이터:', ', '.join(f'{k} {v}일' for k, v in counts.items()),
          f"· 종목 상세 {len(list((out / 'data' / 'stocks').glob('*.json')))}개")
    return counts['growth']


def ensure_repo(remote: str):
    if not (REPO / '.git').exists():
        REPO.mkdir(exist_ok=True)
        git('init', '-q', '-b', BRANCH, cwd=REPO)
        git('config', 'core.logAllRefUpdates', 'false', cwd=REPO)   # 지난 배포 커밋을 붙잡아 두지 않게
        git('remote', 'add', 'origin', remote, cwd=REPO)
    git('remote', 'set-url', 'origin', remote, cwd=REPO)
    # 원격 gh-pages 를 받아 두면 push 가 이미 있는 파일을 빼고 보낸다
    try:   # 받기 실패는 원래도 무시한다. 연결이 끊긴 채 멈추지만 않게
        subprocess.run(['git', 'fetch', '-q', '--depth', '1', 'origin', BRANCH], cwd=REPO, capture_output=True, timeout=600,
                       env={**os.environ, 'GIT_HTTP_LOW_SPEED_LIMIT': '1000', 'GIT_HTTP_LOW_SPEED_TIME': '60'})
    except subprocess.TimeoutExpired:
        print('fetch 시간 초과(600초), 받지 않고 계속')


def repo_slug(remote: str) -> str | None:
    m = re.search(r'github\.com[:/]([^/]+/[^/.]+)', remote)
    return m.group(1) if m else None


def gh_env() -> dict:
    """.env 의 GITHUB_TOKEN 은 대시보드 저장소 내용 쓰기 전용이라 워크플로 호출·실행 조회 권한이 없을 수 있다 → 본인 gh 로그인(keyring)"""
    return {k: v for k, v in os.environ.items() if k not in ('GITHUB_TOKEN', 'GH_TOKEN')}


def dispatch(remote: str, commit: str) -> bool:
    """GitHub Pages 배포 워크플로(.github/workflows/pages.yml)를 부른다. 그 워크플로가 gh-pages 의 최신 내용을 올린다.
    브랜치 배포(legacy)는 시간당 10회 한도가 있어 2026-11-19 부터 Pages 소스를 Actions 로 바꾸고 1분마다 이렇게 부른다."""
    slug = repo_slug(remote)
    if not slug:
        return False
    try:
        r = subprocess.run(['gh', 'workflow', 'run', PAGES_WORKFLOW, '-R', slug, '--ref', 'main'],
                           capture_output=True, text=True, timeout=60, env=gh_env())
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f'배포 워크플로 호출 실패: {e}')
        return False
    if r.returncode != 0:
        print(f'배포 워크플로 호출 실패: {r.stderr.strip()[:200]}')
        return False
    DISPATCHED.write_text(commit)
    return True


def redeploy_reason(remote: str, head: str) -> str | None:
    """내용이 같아도 배포 워크플로를 다시 불러야 하는 까닭. 없으면 None.
    - 지금 gh-pages 커밋으로 워크플로를 부른 적이 없다 (지난번 호출 실패 등)
    - 가장 최근 배포 실행이 실패·취소로 끝났다 — 배포가 실패하면 사이트는 옛 상태로 남는데, 내용이 같으면 다시 올리지 않아
      그대로 굳는 문제가 있었다(2026-11-09 11:38). gh 가 없거나 확인이 안 되면 다시 부르지 않는다."""
    slug = repo_slug(remote)
    if not slug or not head:
        return None
    try:
        sent = DISPATCHED.read_text().strip()
    except OSError:
        sent = ''
    if sent != head:
        return '지금 gh-pages 로 배포 워크플로를 부른 기록이 없음'
    try:
        r = subprocess.run(['gh', 'run', 'list', '-R', slug, '--workflow', PAGES_WORKFLOW, '-L', '1',
                            '--json', 'status,conclusion'], capture_output=True, text=True, timeout=30, env=gh_env())
        runs = json.loads(r.stdout or '[]')
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    if runs and runs[0]['status'] == 'completed' and runs[0]['conclusion'] in ('failure', 'cancelled', 'timed_out', 'startup_failure'):
        return f"지난 배포 실행이 {runs[0]['conclusion']}"
    return None


def main() -> int:
    # daily.py 와 live.py 가 동시에 배포하면 .publish 작업 저장소가 엉킨다 → 배포는 한 번에 하나 (앞의 배포가 끝날 때까지 기다린다)
    import fcntl
    (ROOT / 'logs').mkdir(exist_ok=True)
    lock = open(ROOT / 'logs' / 'publish.lock', 'w')
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        rc = _publish()
        try:   # Beom's Study 는 따로 beoms-study 사이트로 (STUDY_PASS 가 있을 때만). 바뀐 파일이 없으면 올리지 않는다
            import publish_study
            publish_study.main()
        except Exception as e:
            print(f'Study 사이트 배포 실패: {e}')
        return rc
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)


def _publish() -> int:
    remote = git('remote', 'get-url', 'origin', cwd=ROOT)
    name = git('config', 'user.name', cwd=ROOT)
    email = git('config', 'user.email', cwd=ROOT)
    ensure_repo(remote)
    for p in REPO.iterdir():   # .git 만 남기고 비운 뒤 새로 채운다
        if p.name != '.git':
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    if not stage(REPO):
        print('배포할 데이터 없음 (build_growth.py 먼저)')
        return 1
    git('add', '-A', cwd=REPO)
    tree = git('write-tree', cwd=REPO)
    remote_tree = subprocess.run(['git', 'rev-parse', f'refs/remotes/origin/{BRANCH}^{{tree}}'], cwd=REPO,
                                 capture_output=True, text=True).stdout.strip()
    if tree == remote_tree and '--always' not in sys.argv:
        head = subprocess.run(['git', 'rev-parse', f'refs/remotes/origin/{BRANCH}'], cwd=REPO,
                              capture_output=True, text=True).stdout.strip()
        why = redeploy_reason(remote, head)
        if not why:
            print('바뀐 파일 없음, 배포 건너뜀')
            return 0
        print(f'바뀐 파일 없음, 다시 배포: {why}')
        return 0 if dispatch(remote, head) else 1
    env = {'GIT_AUTHOR_NAME': name, 'GIT_AUTHOR_EMAIL': email, 'GIT_COMMITTER_NAME': name, 'GIT_COMMITTER_EMAIL': email}
    commit = subprocess.run(['git', 'commit-tree', tree, '-m', f'데이터 갱신 {datetime.now():%Y-%m-%d %H:%M}'],
                            cwd=REPO, check=True, capture_output=True, text=True,
                            env={**os.environ, **env}).stdout.strip()
    git('update-ref', f'refs/heads/{BRANCH}', commit, cwd=REPO)
    # .env 의 GITHUB_TOKEN 으로 푸시하면 403(2026-11-20 부터 권한 거부) → 본인 gh 로그인으로 (publish_study·cloud_sync 와 같음)
    # 연결이 끊긴 채 끝없이 기다리지 않게: 1KB/s 아래 60초면 git 이 끊고, 전체 600초면 여기서 끊는다
    # (2026-12-09 범스 컨슈머 push 가 22시간 멈춰 daily.py 가 막혔다). 다음 실행이 다시 시도한다
    try:
        subprocess.run(['git', 'push', '-q', '--force', 'origin', f'{BRANCH}:{BRANCH}'], cwd=REPO, check=True,
                       capture_output=True, text=True, timeout=600,
                       env={**gh_env(), 'GIT_HTTP_LOW_SPEED_LIMIT': '1000', 'GIT_HTTP_LOW_SPEED_TIME': '60'})
    except subprocess.TimeoutExpired:
        print('푸시 시간 초과(600초), 다음 실행 때 다시 시도')
        return 1
    git('update-ref', f'refs/remotes/origin/{BRANCH}', commit, cwd=REPO)
    subprocess.run(['git', 'prune', '--expire=now'], cwd=REPO, capture_output=True)   # 지난 배포의 파일 정리
    if not dispatch(remote, commit):   # 푸시만으로는 사이트가 안 바뀐다 (Pages 소스 = Actions). 실패하면 다음 차례에 redeploy_reason 이 다시 부른다
        return 1
    print(f'{BRANCH} 푸시·배포 워크플로 호출 완료')
    return 0


if __name__ == '__main__':
    sys.exit(main())
