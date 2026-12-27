"""경로와 수치. 비밀 값은 읽지 않고 환경 변수 이름만 참조한다."""
from __future__ import annotations
import os
from pathlib import Path
# 범스보드 루트: ETF_SHADOW_ROOT 환경 변수, 없으면 이 패키지에서 두 단계 위(collectors/etf_shadow -> 루트)
ROOT=Path(os.environ.get("ETF_SHADOW_ROOT") or Path(__file__).resolve().parents[2])
DB_PATH=Path(os.environ.get("ETF_SHADOW_DB") or ROOT/"db"/"etf_shadow.db")
OUT_DIR=Path(os.environ.get("ETF_SHADOW_OUT") or ROOT/"shadow"/"etf")
KRX_KEY_ENV="KRX_API_KEY"  # 범스보드 기존 .env 이름. 값은 로그에 남기지 않는다
# kbj 실측 수치
RATE_PER_HOST=1.0        # config/limits.yaml etf_issuers rate
EMPTY_LIMIT=3; DOWN_AFTER=5; FILL_DAYS=5; WHOLE_EMPTY_MIN=2
FAIL_SHARE_MAX=0.5; PARTIAL_SHARE=0.1
HOLDINGS_CFG=dict(qty_floor=100,action_pp=2.0,max_gap_days=14,min_base_for_cu=5)  # config/markets.yaml etf.holdings
ENGINE_VERSION="kbj.engines.etf.holdings/1"
MAX_ISSUER_WORKERS=4     # 설계 상한. kbj는 운용사 수만큼 스레드, 호스트 제한기가 속도를 정한다
def guard_shadow_path(p:Path)->Path:
    """게시 경로 쓰기 차단. shadow 또는 db/etf_shadow 계열만 허용."""
    s=str(p)
    if "public/data" in s or s.endswith("db/etf_flow.db") or "/public/" in s:
        raise ValueError(f"게시 경로 쓰기 금지: {p}")
    return p
