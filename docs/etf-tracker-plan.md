# ETF 트래커(ETF 탭) 계획과 구현 메모

브랜치 feat/etf-tracker (main 779deb3 에서 분기). 병합, 배포는 사용자 승인 뒤에만. publish_hold.txt 로 공개 보류 중.

## 범위와 결정 (2026-12-13 사용자 확정)
- 대상: 국내 ETF. 원자료는 KBJ(kbj-scheduler-1) — 종가, NAV, 순자산(ETF 일별), 운용사 PDF(prv_etf.holding)
- 그룹: etf_track_config.json 에서 직접 관리하는 테마별 그룹. 화면 순서 = 설정 순서
- 액티브 판별: KBJ prv_etf.fund.is_active 우선, 펀드 표에 없으면 이름의 '액티브' 표기
- 운용사: 설정 파일 issuers(브랜드 → 운용사 표시명) 우선, 없으면 KBJ prv_etf.meta.issuer
- 비교일 기본 5거래일 전(1, 5, 20 선택). 분류 주 지표 = 비중 변화 pp, 보조 = 1 CU 당 수량 변화율
- 현재가 = 종가. 카드와 그룹 머리에 가격 기준일과 PDF 기준일을 따로 적는다
- 새 탭 'ETF' (수급 탭 다음)
- 한계: 'Chart Book 의 Active ETFs Tracker' 원본 양식은 확인하지 못했다(Beom's Macro chartbook.py 에도 없음). 화면은 이 명세 기준

## 파일
| 파일 | 내용 |
|---|---|
| kbj_etf_track.py | KBJ 컨테이너 안 읽기 전용 내보내기 (종가, NAV, 순자산, meta, is_active, PDF 스냅) |
| build_etf_track.py | 계산과 조립 → public/data/etf_track.json. 컨테이너가 꺼져 있으면 4로 건너뜀 |
| etf_track_config.json | 그룹, 운용사 표시명, 문턱값 |
| public/etf.html, public/js/etf.js, public/css/etf.css | 화면 |
| tests/test_etf_track.py | 계산, 예외, 가운뎃점 린트 시험 |
| daily.py | build_etf_by_stock.py 다음에 'ETF 트래커' 단계 |
| publish.py | FILES 에 etf_track.json |
| publish_hold.txt | ETF 탭 공개 보류 4줄 |
| sync_nav.py, public/*.html | TABS 에 ('etf.html', 'ETF') 추가 뒤 python3 sync_nav.py 로 탭 줄 맞춤 |

## 스키마 (etf_track.json)
```
{ built, asof(가격 기준일), params{spark_days, periods, default_period, threshold_pp, top_n, stale_days},
  groups: [{id, name, etfs[코드], hold_asof(그룹에서 가장 많은 PDF 날짜)}],
  etfs: {코드: {n, mgr, mgr_src(config|kbj), act, act_src(kbj|name), lv,
               px, pd(가격 날짜), prev, chg(원), pct(%), na(억),
               sp{n, d[], v[], chg}, hold_asof, stale, n_hold, top[[코드, 종목명, 비중]], tot, other, dup,
               ch{"1"|"5"|"20": {k, cmp, new[], up[], down[], out[], flat}} | null}},
  missing[코드], delisted[[코드, 이름, 날짜]], notes[] }
변화 행 = [종목 코드, 종목명, 이전 비중 %, 현재 비중 %, Δpp, 1 CU 수량 변화 %, 옛 이름]
```

## 계산
- 일간 등락액 = C(t) − C(t−1), 등락률 = (C(t) ÷ C(t−1) − 1) × 100. C = 종가, t−1 = 종가가 있는 직전 거래일. 없으면 '일간 등락 자료 없음'
- 스파크라인 = 최근 spark_days 거래일(점 spark_days + 1 개, 빈 날 제외). 선 색 = 기간 등락 부호(상승 빨강, 하락 파랑)
- Δpp = w(기준 PDF) − w(비교 PDF). 반올림 전 값으로 분류, 표시는 사사오입 소수 둘째 자리, 늘 부호(0.00 은 부호 없음)
- 분류: 이전 없음 → 신규편입 / 현재 없음 → 편출 / Δ ≥ +0.05 → 확대 / Δ ≤ −0.05 → 축소 / 그 사이 → 변화 작음(개수만)
- 정렬: 분류마다 |Δpp| 큰 순, 같으면 현재(없으면 이전) 비중 큰 순, 종목명 순
- 비교 PDF = 거래일 달력(KBJ 거래일 + 평일 PDF 날짜)에서 기준 PDF 보다 k 거래일 앞 날짜 이하의 가장 최근 PDF

## 예외
- 같은 종목 코드 여러 줄: 비중, 수량 합산(dup 에 개수)
- 현금, 예금, 선물(KR4 로 시작하는 코드 포함), 스왑 등: '기타 자산'으로 따로 합산
- 비중이 비고 평가금액이 있으면 평가금액 비율로 비중을 채움
- 해외 종목: 코드 형식으로 거르지 않아 그대로 남음
- 종목명 변경: 코드로 대조, 최신 이름 + 옛 이름 표시
- 상장폐지 종목: 편출로 잡힘(종목 상장폐지 목록은 아직 없어 꼬리표 없음)
- ETF 상장폐지(meta.delisted_on ≤ 가격 기준일): 카드에서 빼고 바닥글 목록
- 설정에 있는데 KBJ 에 없는 코드: 바닥글 목록
- PDF 가 가격 기준일보다 7 달력일 넘게 묵음: 'PDF 오래됨'
- 비교 PDF 없음: '비교할 이전 PDF 가 없습니다' 빈 상태

## 시험
- python3 -m pytest -q tests/test_etf_track.py
- python3 build_etf_track.py --save-raw /tmp/etf_raw.json   (KBJ 컨테이너가 켜진 맥에서)
- python3 build_etf_track.py --raw /tmp/etf_raw.json
- python3 serve.py 뒤 http://127.0.0.1:<포트>/etf.html 에서 1280px, 390px 확인
- 액티브 ETF 2개를 운용사 홈페이지 PDF 와 손으로 대조

## 남은 확인
- 그룹 초기값은 public/data/etf/*.json 에 나온 코드에서 골랐다. 테마 구성은 사용자가 고친다
- 공용 탭 줄(sync_nav.py)의 기존 탭 이름 두 개('이익, 컨센'과 '정점, 빈 수급'에 해당)는 원래 가운뎃점으로 적혀 있어 ETF 화면 탭 줄에도 그대로 보인다. 탭 줄은 모든 화면이 같아야 해서(tests/test_nav.py) 바꾸려면 sync_nav.TABS 를 고쳐 사이트 전체를 바꿔야 한다. 별도 승인 사항
