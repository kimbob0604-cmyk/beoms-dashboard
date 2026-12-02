#!/bin/zsh
# 해외 실적 봇(@beomjun_US_Coporate_bot) — 맥 예약(launchd/com.kimbob.beomdashboard.usearn.plist)이 부른다.
# 07:40 화~토 = 전날(미국) 장전·장후 발표분 요약, 22:20 월~금 = 그날 장전 대형주. 둘 다 끝에 Motley Fool 녹취록이 올라온 회사의 컨콜 보강.
cd "/Users/beomjun/Beom's Dashboard" || exit 1
/opt/homebrew/bin/python3 us_earn.py auto
