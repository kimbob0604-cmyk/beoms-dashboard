"""
KBJ 컨테이너 안에서 도는 읽기 전용 스크립트 — ETF 트래커(ETF 탭)용 원자료를 JSON 으로 내보낸다.

build_etf_track.py 가 `docker exec -i kbj-scheduler-1 python - [일수] [ETF 코드 ...]` 로 이 파일을 넘겨 실행한다.
코드를 주지 않으면 KBJ 가 아는 ETF 전부를 내보낸다(파일이 커진다. 보통은 설정 파일의 코드만 준다).

내보내는 것 (stdout, 한 줄 JSON. 로그는 stderr. DB 에 쓰지 않는다):
  end    마지막 ETF 거래일
  days   거래일 목록(일수 + 1개, 첫날은 등락 기준용)
  etfs   {코드: {n 이름, cl 종가[], nav NAV[], na 순자산(원), lv 배수(1배면 None), issuer 운용사(prv_etf.meta), brand, theme,
                 act 액티브 여부(prv_etf.fund.is_active, 펀드 표에 없으면 None), delisted 상장폐지일}}
  snap   {코드: {PDF 날짜: [[종목 코드, 종목명, 1 CU 당 수량, 비중 %, 평가금액 원], ...]}}
         기간 첫날보다 BACK 달력일 앞까지. 종목 코드 형식으로 거르지 않는다(해외 종목, 현금, 선물 줄도 그대로).
         분류는 build_etf_track.py 가 한다.

이 파일은 KBJ 파이썬(kbj 패키지)으로만 돈다. 대시보드 쪽에서 import 하지 않는다.
"""
import json
import sys
from datetime import timedelta

BACK = 14       # 비교일에 PDF 가 없을 때 앞 스냅으로 물러날 수 있게 이만큼(달력일) 앞까지 받는다


def main(n, codes):
    from kbj.config.settings import Settings
    from kbj.services.api.app import create_app
    from kbj.services.api.cache import PgDataVersionSource
    from kbj.services.api.readers.etf import _window
    from kbj.services.runtime.heartbeat import connect_redis
    from kbj.store.db import connect
    from kbj.store.repos import pg_repos

    s = Settings()
    conn = lambda: connect(s, service='api')     # noqa: E731
    app = create_app(s, redis=connect_redis(s.redis_url), repos=pg_repos(conn),
                     data_versions=PgDataVersionSource(conn), static_dir=False)
    ctx = app.state.kbj.read
    days, _flows, meta, tds = _window(ctx, n, ctx.today())
    tds = tds[-(n + 1):]
    idx = {d: i for i, d in enumerate(tds)}
    want = set(codes) if codes else None
    etfs = {}
    for code, rows in days.items():
        if want is not None and code not in want:
            continue
        m = meta.get(code)
        cl, nav = [None] * len(tds), [None] * len(tds)
        last = None
        for r in rows:
            if r.date in idx:
                i = idx[r.date]
                cl[i], nav[i] = r.close, r.nav
                last = r
        etfs[code] = {'n': (m.name if m is not None else None) or (last.name if last else None),
                      'cl': cl, 'nav': nav, 'na': last.net_asset if last else None,
                      'lv': m.leverage if m is not None and m.leverage not in (None, 1.0) else None,
                      'issuer': m.issuer if m is not None else None,
                      'brand': m.brand if m is not None else None,
                      'theme': m.theme if m is not None else None,
                      'delisted': m.delisted_on.isoformat() if m is not None and m.delisted_on else None,
                      'act': None}
    snap = {}
    with conn() as c:
        for ticker, act in c.execute(b"SELECT ticker, is_active FROM prv_etf.fund WHERE ticker IS NOT NULL"):
            if ticker in etfs:
                etfs[ticker]['act'] = bool(act)
        q = c.execute(
            b"SELECT f.ticker, h.asof, h.code, h.name, h.qty, h.wt, h.val FROM prv_etf.holding h "
            b"JOIN prv_etf.fund f USING (fund_id) WHERE h.asof >= %s AND h.quality <> 'invalid'",
            (tds[0] - timedelta(days=BACK),))
        for etf, asof, code, name, qty, wt, val in q:
            if etf not in etfs or code == etf:
                continue
            snap.setdefault(etf, {}).setdefault(asof.isoformat(), []).append(
                [code, name, None if qty is None else float(qty), None if wt is None else round(float(wt), 6),
                 None if val is None else round(float(val))])
    print(f'{tds[-1]} ETF {len(etfs)}, PDF 스냅 ETF {len(snap)}', file=sys.stderr)
    json.dump({'end': tds[-1].isoformat(), 'days': [d.isoformat() for d in tds], 'etfs': etfs, 'snap': snap},
              sys.stdout, ensure_ascii=False, separators=(',', ':'))


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 20, sys.argv[2:])
