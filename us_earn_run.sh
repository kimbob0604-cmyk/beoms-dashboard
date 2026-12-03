#!/bin/zsh
# 해외 실적 봇(@beomjun_US_Coporate_bot) — 맥 예약이 부른다.
#   com.kimbob.beomdashboard.usearn          → auto     07:40 화~토 = 전날(미국) 장전·장후 발표분 요약, 22:20 월~금 = 그날 장전 대형주. 둘 다 끝에 Fool 녹취록 컨콜 보강
#   com.kimbob.beomdashboard.usearn-upcoming → upcoming 18:00 월~금 = 그날(미국) 발표 예정 — 오늘 밤 장전·내일 새벽 장후 (2026-12-03)
cd "/Users/beomjun/Beom's Dashboard" || exit 1
/opt/homebrew/bin/python3 us_earn.py "${1:-auto}"
