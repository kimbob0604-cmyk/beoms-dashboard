#!/bin/zsh
# 리포트 봇(@beomjun_report_bot) 밤 안전망 — 맥 예약이 매일 22:00 에 부른다(launchd/com.kimbob.beomdashboard.studybrief.plist).
# 18시 Study 정리 세션이 늦게 끝나거나 멈춰도(사용량 한도 등) 그날 받은 리포트 요약을 그날 밤에 보낸다.
# 1) 새 리포트를 받아 두고(로그인이 풀렸으면 종료 코드 4 — 재로그인은 사용자만) 2) 최근 3일 중 안 보낸 날짜를 보낸다.
cd "/Users/beomjun/Beom's Dashboard" || exit 1
PY=/opt/homebrew/bin/python3.14
echo "=== $(date '+%Y-%m-%d %H:%M:%S')"
$PY study_tg_daily.py; echo "수집 종료 코드 $?"
$PY build_study_daily.py   # 날짜별 화면: 방금 받은 리포트도 바로 보이게 (live.py 가 올린다)
$PY study_tg_brief.py --catchup 3
