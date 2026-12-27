# ETF shadow 패키지

kbj Docker ETF 이관 shadow 수집기. 게시 경로는 쓰지 않는다. shadow 경로와 shadow DB에만 쓴다.

## 구성

| 경로 | 내용 |
|---|---|
| collectors/etf_shadow/issuers | 운용사 어댑터 11곳 이식본과 등록부. TIMEFOLIO 포함 |
| collectors/etf_shadow/engine | 순유입, 메타 분류, 변동 분석, 분할, 종목 몫, 맵 엔진 이식본 |
| collectors/etf_shadow/holdings_collect.py | 구성종목 수집 오케스트레이션 |
| collectors/etf_shadow/krx_etf.py | KRX etp/etf_bydd_trd 수집과 검산 기록 |
| collectors/etf_shadow/db.py, schema.sql | SQLite shadow 저장소 |
| collectors/etf_shadow/rate_limit.py | Redis 제한기 대체 로컬 예약 방식 제한기 |
| collectors/etf_shadow/queries.py, export_shadow.py, final_builder.py | 빌더 입력 교체 지점, 중간 산출 4개와 최종 모양 shadow/etf/etf_flow.json 산출. 게시 경로는 guard 차단. manifest에 집계에 쓴 티커 기준일 범위와 티커별 기준일 기록 |
| collectors/etf_shadow/stock_turnover.py | pct 분모인 종목별 구간 거래대금 합 입력 계약. pct는 퍼센트 단위 숫자다. JSON 계약 또는 dashboard.db 읽기 전용, trd_val 단위 명시 필수. 입력 없으면 pct는 None이고 tp는 단위와 분자 확인 전 활성화 보류라 항상 None |
| tests/test_shadow.py, tests/test_final_builder.py, tests/test_stock_turnover.py | 단위 시험 9건과 최종 파일 합성 시험 10건과 분모와 manifest 합성 시험 8건 |
| orig | 맥북 원본 사본. 반영 대상 아님 |

## 맥북 반영 절차

daily 실행이 끝난 뒤, AgentB 조작과 겹치지 않을 때 수행한다.

1. 이 폴더의 collectors/etf_shadow를 범스보드 collectors/etf_shadow로 복사한다. 기존 collectors 파일은 건드리지 않는다.
2. tests/test_shadow.py와 tests/test_final_builder.py와 tests/test_stock_turnover.py를 범스보드 tests 아래로 복사한다. orig 폴더는 복사하지 않는다.
3. 범스보드 루트에서 python3 -m unittest discover -s tests -p test_shadow.py 를 실행한다.
4. python3 -m collectors.etf_shadow.cli init 를 실행한다. db/etf_shadow.db만 생겨야 한다.
5. seed 원본이 있으면 python3 -m collectors.etf_shadow.cli seed --from 내보내기파일 을 실행하고 운용사별 행 수를 대조한다.
6. 단일 운용사 시험: python3 -m collectors.etf_shadow.cli collect-holdings --issuer timefolio --limit-funds 3
7. KRX 시험: KRX 키가 든 기존 .env를 로드한 셸에서 python3 -m collectors.etf_shadow.cli collect-daily --date 전거래일
8. python3 -m collectors.etf_shadow.cli build-shadow 를 실행하고 shadow/etf 아래에만 중간 산출 4개와 etf_flow.json과 manifest.json이 생겼는지, 게시 파일 수정 시각이 그대로인지 확인한다. 종목 거래대금 분모를 연결할 때는 --stock-turnover-json 계약 파일 또는 --market-db db/dashboard.db --market-db-trd-val-unit eok 처럼 단위를 명시한다. 분모 정의 검증 전에는 연결하지 않고 pct None을 유지한다. 연결해도 pct는 퍼센트 단위이고 tp는 단위와 분자 확인 전 보류라 None이다.

환경 변수: ETF_SHADOW_ROOT, ETF_SHADOW_DB, ETF_SHADOW_OUT, KRX_API_KEY. 값은 로그에 남기지 않는다.
launchd 등록, 전환, kbj 중지, 삭제는 각각 별도 승인 전 금지다.

## 전환 상태 (2026-12-27)

사용자 지시("전환작업을 계획에 맞게 진행")로 범스보드의 ETF 원천을 KBJ 컨테이너에서 이 저장소로 바꿨다. KBJ 와 Docker 는 2026-12-26 에 내렸다.

| 무엇 | 어디 |
|---|---|
| 매일 수집 | 범스보드 루트 collect_etf_shadow.py. daily.py 가 ETF 기계적 수급 앞에서 부른다. KRX ETF 일별은 빠진 거래일, 구성종목은 평일 8시 이후 하루 한 번 |
| 빌더 입력 | 범스보드 루트 etf_shadow_source.py. KBJ 읽기 함수(etf_stock_flows)와 보조 스크립트 세 개(kbj_etf_days, kbj_etf_periods, kbj_etf_by_stock)를 그대로 옮긴 것. build_etf_flow.py 와 build_etf_by_stock.py 가 컨테이너가 없으면 이쪽을 읽는다 |
| 아직 KBJ 에 묶인 것 | build_rebal.py (kbj-db-1 에 psql). 컨테이너가 없으면 4 로 건너뛴다. 다음 정기변경 전에 옮겨야 한다 |
| 이 패키지의 queries.py, export_shadow.py, final_builder.py | 병행 대조용이었다. 게시 빌드는 쓰지 않는다. queries.py 는 KBJ 정의와 네 군데 다르다(최신 PDF 를 과거 날에도 씀, holdings_asof 최대값, 종목 거르기 없음, tp 없음). 새 코드는 etf_shadow_source.py 를 쓴다 |

대조 결과(2026-12-27)
- 기준일 12-18 기간 표(1일, 5일, 20일)를 KBJ 정상 게시 파일과 견줌: 순유입 몫(in)은 756행 전부 일치, pct 와 tp 는 1일과 5일 전부 일치, 20일은 12-02 하루의 종목 거래대금 차이(KBJ 값이 확정치보다 작음)만큼 0.1~0.7% 다름.
- 하루 값 43일: 구성종목 스냅이 같은 날은 종목별 몫이 전부 일치. 10-26~11-26 과 12-04, 12-11 은 KBJ 가 계산한 뒤에 늦게 온 PDF(RISE, ACE)와 메운 스냅 때문에 다르다(shadow 쪽 덮은 비율이 더 높다).
- seed 가 2026-10-20 부터라 10-19 스냅만 있던 HANARO Fn K-메타버스MZ(402460) 한 개가 빠진다. n_etfs 가 1, n_total 이 4~5 작고 holdings_asof 가 10-20 으로 나온다.

고친 것
- 변동 이력: put_changes 가 실행일 전체를 지우던 것을 이번에 다시 계산한 스냅 짝 (fund_id, asof) 만 바꾸게 했다. change_log 키에 asof 를 넣었다(schema_version 2, init 때 옮김).
- KRX 는 가장 최근 거래일의 순자산총액을 다음 영업일 아침까지 0 으로 준다. 그런 날은 저장하지 않고(krx_etf.net_assets_ready), 이미 들어간 날은 읽을 때 뺀다(etf_shadow_source.ready_dates). 12-24 치가 그 상태로 들어 있다. 다음 영업일 수집이 덮어쓴다.
- 빈 응답 연속 세기는 하루 한 번만(run_collect count_empty).

남은 것: plus(주소가 회사 소개 화면으로 넘어감)와 oneq(중간 인증서 누락) 어댑터, build_rebal.py 옮기기.
전환 전 사본: db/etf_shadow.bak-20261227.db, db/etf_flow.bak-20261227.db, shadow/backup/.
