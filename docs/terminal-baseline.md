# 종목 터미널: 기준선과 배포 점검 (T01, T04) — 2027-01-01

- 기본 브랜치 `main` e486a9a, 실제 작업 브랜치 `feat/study` a307679(main 보다 앞섬), 배포본 `gh-pages` 354191b(2027-01-01 09:11). 터미널은 `feat/study` 에서 딴 `feat/terminal` 에서 만들었다.
- `calls.js` 는 배포본 전용이 아니라 `feat/study` 소스에 있다(3ecb287). 자료는 `publish.py` 가 `.private/calls` 를 암호로 잠가 `data/calls/*.json.enc` 로 올린다. `main` 에는 없다.

## 배포본에는 있고 GitHub 소스에는 없는 것 (덮어쓰기 주의)
- `js/stock.js`: 종목 패널 맨 위의 컨콜 전문 칸(`Calls.sectionHtml`) 한 줄
- `css/app.css`: 하위 줄이 없는 한 줄 메뉴용 규칙 3줄

맥에만 있는 미푸시 변경으로 보인다. **배포는 반드시 그 변경이 있는 맥의 작업 폴더에 `feat/terminal` 을 병합한 뒤** `publish.py` 로 한다. 이 브랜치만 체크아웃해서 배포하면 위 둘이 사라진다.

## 기존 동선 다섯 개
| 동선 | 재현 | 결과 |
|---|---|---|
| 홈 | `index.html` | 정상 |
| 검색 | `/` → 이름·코드·초성 → Enter | 정상 |
| 상세 | 종목 이름 클릭, `#코드` 직접 링크 | 정상 |
| 관심 | 패널 ☆ → 홈 관심종목 카드 | 정상 |
| 과거일 | `flow.html?date=…&who=o` | 정상 |

실패 목록: 기능 실패 없음. `sync_nav.py` 는 정규식이 `aria-label` 이 붙은 `<nav>` 를 못 찾아 탭 추가가 반영되지 않았고 `test_nav` 도 이를 놓쳤다. 이번에 고쳤다.

## 배포 경로 (푸시·워크플로 실행 없이 확인)
- `publish.stage` 를 임시 폴더에서 변경 전·후로 돌려 비교: 추가 10개(터미널 화면), 삭제 0개, `data/` 차이 0개, 보류 파일(pnl, study, altdata) 0개.
- 새 JS 를 고치면 그 파일의 `?v=` 만 바뀐다(`tests/test_terminal.py`). 새 파일은 모두 `js/`, `css/` 바로 아래라 `stamp_assets` 를 고칠 필요가 없다.
- `cloud-live.yml`, `cloud-data.yml` 은 `gh-pages` 의 `data/` 만 커밋한다. 화면 파일은 지우지 않는다.
- 맥 `publish.py` 는 `gh-pages` 를 통째로 새로 만들어 강제 푸시한다. 그래서 **맥의 작업 폴더에 병합되기 전에는 터미널이 남지 않는다.** 맥의 배포끼리는 `logs/publish.lock` 으로 줄을 서고, 클라우드는 맥이 깨어 있으면 쉰다.

## 배포 후보와 원복
1. 맥에서 미커밋 변경을 먼저 커밋하거나 보관한다. `git merge feat/terminal`. 겹칠 수 있는 파일: `public/js/stock.js`, `public/js/home.js`, `sync_nav.py`, 종목 그룹 HTML 7개의 메뉴 줄(충돌하면 `python3 sync_nav.py`).
2. `python3 -m pytest -q tests`, `node tests/browser/terminal.cjs`.
3. 배포 전 `gh-pages` 커밋과 `home.json` 의 `built` 를 적고 `python3 publish.py`.
4. 실제 주소에서 `terminal.html?code=005930`, 홈, 상세 패널, `pnl.html`·`study.html` 404 를 확인한다.
5. 원복: 터미널 커밋을 `git revert` 하고 `publish.py` 를 다시 돌린다. 데이터는 최신 그대로 남는다. `gh-pages` 를 옛 커밋으로 되감지 않는다.
