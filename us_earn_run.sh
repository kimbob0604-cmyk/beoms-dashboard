#!/bin/zsh
# 해외 실적 봇(@beomjun_US_Coporate_bot) — 맥 예약이 부른다.
#   com.kimbob.beomdashboard.usearn          → auto     07:40 화~토 = 전날(미국) 장전·장후 발표분 요약, 22:20 월~금 = 그날 장전 대형주. 둘 다 끝에 Fool 녹취록 컨콜 보강
#   com.kimbob.beomdashboard.usearn-upcoming → upcoming 18:00 월~금 = 그날(미국) 발표 예정 — 오늘 밤 장전·내일 새벽 장후 (2026-12-03)
#   com.kimbob.beomdashboard.usearn-catchup  → catchup  맥 로그인 때 한 번 = 꺼져 있던 동안 건너뛴 실행 따라잡기 (2026-12-07)
#   com.kimbob.beomdashboard.usearn-weekly   → weekly   토 10:00 = 지난주 복기 + 다음 주 일정 두 통. 일 10:00 은 토요일 실패분 재시도 (2026-12-14)
cd "/Users/beomjun/Beom's Dashboard" || exit 1
/opt/homebrew/bin/python3.14 us_earn.py "${1:-auto}"
