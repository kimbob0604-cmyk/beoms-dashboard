"""배포 전 코드 시험. 커밋된 시험만 돌린다.

폴더 전체를 돌리면 다른 작업이 만들고 있는 시험 파일 하나가 배포를 막는다(2026-12-30 전략 보고서 시험 2개).
git 을 못 부르면 폴더 전체를 돌린다.  실행: python3 run_tests.py
"""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TESTS = ROOT / 'tests'


def names(root: Path = ROOT) -> list:
    """커밋된 tests/test_*.py 의 모듈 이름. 모르면 폴더에 있는 것 전부"""
    try:
        r = subprocess.run(['git', 'ls-files', 'tests/test_*.py'], cwd=root, capture_output=True, text=True, timeout=30)
        files = r.stdout.split('\n') if r.returncode == 0 else []
    except (OSError, subprocess.TimeoutExpired):
        files = []
    found = [Path(f) for f in files if f and (root / f).exists()] or sorted((root / 'tests').glob('test_*.py'))
    return [p.stem for p in found]


def main() -> int:
    sys.path[:0] = [str(TESTS), str(ROOT)]
    todo = names()
    if not todo:
        print('돌릴 시험이 없음')
        return 1
    result = unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromNames(todo))
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
