"""키움 REST API — 내 계좌 조회 전용 (주문 주소는 부르지 않는다)

열쇠: .env 의 KIWOOM_APP_KEY · KIWOOM_SECRET_KEY (사용자가 직접 넣는다, 2026-12-09).
키움은 사용신청 화면에 등록한 IP 에서 온 요청만 받는다(최대 10개) — 맥에서만 돈다(GitHub Actions 에서는 못 부른다).
학교·집처럼 맥을 들고 다니는 곳마다 그곳 IP 를 한 번씩 등록한다. 등록 안 된 곳이면 오류 글에 지금 IP 를 붙여 보여 준다.
토큰은 .private/kiwoom/token.json 에 둔다(공개 저장소에 올라가지 않는 폴더).

조회만 허용(ALLOWED): 접근토큰 au10001 · 계좌평가잔고 kt00018 · 예수금 kt00001 · 일별잔고수익률 ka01690 ·
일별계좌수익률상세 kt00016 · 일자별실현손익 ka10074 · 위탁종합거래내역 kt00015(내 매매 타점) ·
주식일봉 ka10081. 그 밖의 api-id 는 부르기 전에 거절한다.
명세: https://openapi.kiwoom.com/guide/apiguide (계좌 조회는 초당 1회 한도)

  python3 kiwoom.py check      # 토큰·잔고 조회가 되는지 (보유 종목 수만 찍고 금액은 안 찍는다)
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests

import config  # noqa: F401  (.env → KIWOOM_*)

BASE = 'https://api.kiwoom.com'
ACNT = '/api/dostk/acnt'
ALLOWED = {'au10001', 'kt00018', 'kt00001', 'ka01690', 'kt00016', 'ka10074', 'kt00015', 'ka10081', 'ka10170'}
CHART = '/api/dostk/chart'
DIR = Path(__file__).parent / '.private' / 'kiwoom'
TOKEN = DIR / 'token.json'
GAP = 1.1          # 초 — 계좌 조회는 초당 1회
HINT = {
    '8050': '이 컴퓨터의 IP 가 키움에 등록되지 않았습니다. 가상 윈도우에서 openapi.kiwoom.com → API 사용신청 → 계좌 App Key 관리에서 지금 IP 를 추가하세요.',
    '8010': '토큰을 받은 IP 와 지금 IP 가 다릅니다(망이 바뀜). 토큰을 새로 받습니다.',
    '8005': '토큰이 만료됐습니다. 새로 받습니다.',
    '8001': '앱키·시크릿키가 맞지 않습니다. .env 의 KIWOOM_APP_KEY·KIWOOM_SECRET_KEY 를 확인하세요.',
}
_last = 0.0


class KiwoomError(Exception):
    def __init__(self, msg, code=''):
        super().__init__(msg)
        self.code = code


def keys():
    a, s = os.environ.get('KIWOOM_APP_KEY', ''), os.environ.get('KIWOOM_SECRET_KEY', '')
    if not a or not s:
        raise KiwoomError('열쇠 없음: .env 에 KIWOOM_APP_KEY · KIWOOM_SECRET_KEY 를 넣어 주세요', 'nokey')
    return a, s


def num(v) -> float:
    """'000000012345' · '-00000000196888' · '+59000' · '46.25' → 숫자. 빈 값은 0"""
    if v is None:
        return 0.0
    s = str(v).strip().replace(',', '')
    if s in ('', '+', '-'):
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def my_ip() -> str:
    """지금 이 맥의 바깥 IP (키움에 등록할 값). 못 알아내면 빈 글"""
    try:
        return requests.get('https://api.ipify.org', timeout=5).text.strip()
    except requests.RequestException:
        return ''


def _err(j: dict) -> KiwoomError:
    msg = str(j.get('return_msg') or '')
    code = ''
    if '[' in msg and ':' in msg:
        code = msg.split('[', 1)[1].split(':', 1)[0]
    text = HINT.get(code, msg or '키움 응답 오류')
    if code == '8050':
        ip = my_ip()
        text += f' 지금 IP: {ip}' if ip else ''
    return KiwoomError(text, code)


def _new_token() -> str:
    a, s = keys()
    r = requests.post(BASE + '/oauth2/token', json={'grant_type': 'client_credentials', 'appkey': a, 'secretkey': s},
                      headers={'Content-Type': 'application/json;charset=UTF-8'}, timeout=15)
    j = r.json()
    if j.get('return_code') not in (0, '0') or not j.get('token'):
        raise _err(j)
    DIR.mkdir(parents=True, exist_ok=True)
    TOKEN.write_text(json.dumps({'token': j['token'], 'expires_dt': j.get('expires_dt', '')}), encoding='utf-8')
    os.chmod(TOKEN, 0o600)
    return j['token']


def token(force=False) -> str:
    if not force and TOKEN.exists():
        try:
            t = json.loads(TOKEN.read_text(encoding='utf-8'))
            exp = datetime.strptime(t['expires_dt'], '%Y%m%d%H%M%S')
            if exp - datetime.now() > timedelta(minutes=10):
                return t['token']
        except (ValueError, KeyError):
            pass
    return _new_token()


def call(api_id: str, body: dict, path: str = ACNT, list_key: str = None, retry=True) -> dict:
    """조회 한 번(연속조회는 이어 붙임). list_key 가 있으면 그 목록을 모든 쪽에서 모은다"""
    global _last
    if api_id not in ALLOWED:
        raise KiwoomError(f'{api_id} 는 조회 허용 목록에 없습니다(주문 등은 부르지 않음)')
    out, cont, nxt = None, 'N', ''
    for _ in range(20):
        wait = GAP - (time.time() - _last)
        if wait > 0:
            time.sleep(wait)
        h = {'Content-Type': 'application/json;charset=UTF-8', 'api-id': api_id,
             'authorization': f'Bearer {token()}', 'cont-yn': cont, 'next-key': nxt}
        for k in range(4):                  # 한도 초과(429)·빈 응답이면 잠깐 쉬고 다시 (화면과 예약이 같은 열쇠를 나눠 씀)
            r = requests.post(BASE + path, json=body, headers=h, timeout=20)
            _last = time.time()
            try:
                j = r.json()
                break
            except ValueError:
                if k == 3:
                    raise KiwoomError(f'키움 응답이 비었습니다(HTTP {r.status_code}). 잠시 뒤 다시 시도하세요', str(r.status_code))
                time.sleep(2 * (k + 1))
        if j.get('return_code') not in (0, '0', None):
            e = _err(j)
            if retry and e.code in ('8005', '8010', '8103'):
                token(force=True)
                return call(api_id, body, path, list_key, retry=False)
            raise e
        if out is None:
            out = j
        elif list_key:
            out.setdefault(list_key, []).extend(j.get(list_key) or [])
        cont, nxt = r.headers.get('cont-yn', 'N'), r.headers.get('next-key', '')
        if cont != 'Y' or not list_key:
            break
    return out or {}


def holdings() -> dict:
    """계좌평가잔고(kt00018): 종목별 보유·평단·전일종가·현재가 + 계좌 합계. 종목명 앞 * (키움의 신용 표시)는 뗀다"""
    j = call('kt00018', {'qry_tp': '1', 'dmst_stex_tp': 'KRX'}, list_key='acnt_evlt_remn_indv_tot')
    rows = []
    for x in j.get('acnt_evlt_remn_indv_tot') or []:
        q = num(x.get('rmnd_qty'))
        if q <= 0:
            continue
        code = str(x.get('stk_cd') or '').strip()
        rows.append({'c': code[1:] if len(code) == 7 and code[0].isalpha() else code,
                     'n': (x.get('stk_nm') or '').strip().lstrip('*'), 'q': q,
                     'avg': abs(num(x.get('pur_pric'))), 'buy': abs(num(x.get('pur_amt'))),
                     'prev': abs(num(x.get('pred_close_pric'))), 'cur': abs(num(x.get('cur_prc'))),
                     'tdy_b': num(x.get('tdy_buyq')), 'tdy_s': num(x.get('tdy_sellq')),
                     'fee': num(x.get('sum_cmsn')) + num(x.get('tax')),
                     'crd': (x.get('crd_tp') or '00').strip()})
    return {'rows': rows, 'buy': num(j.get('tot_pur_amt')), 'eval': num(j.get('tot_evlt_amt')),
            'pl': num(j.get('tot_evlt_pl')), 'asset': num(j.get('prsm_dpst_aset_amt')),
            'loan': num(j.get('tot_loan_amt')) + num(j.get('tot_crd_loan_amt'))}


def cash() -> dict:
    """예수금(kt00001, 추정조회): 예수금과 D+2 추정예수금"""
    j = call('kt00001', {'qry_tp': '3'})
    return {'entr': num(j.get('entr')), 'd2': num(j.get('d2_entra')), 'ord': num(j.get('ord_alow_amt'))}


def trades_all(years: int = 5, since: str = '') -> list:
    """trades 를 1년씩 끊어 거슬러 받는다(키움 한도 1년). since(YYYYMMDD) 가 있으면 그날부터만"""
    end = datetime.now().date()
    stop = datetime.strptime(since, '%Y%m%d').date() if since else end - timedelta(days=365 * years)
    out = []
    while end >= stop:
        start = max(stop, end - timedelta(days=364))
        out = trades(start.strftime('%Y%m%d'), end.strftime('%Y%m%d')) + out
        end = start - timedelta(days=1)
    return out


def trades(start: str, end: str) -> list:
    """위탁종합거래내역(kt00015, 매매만): 날짜·종목·매수/매도·수량·단가. start·end = YYYYMMDD, 1년 이내"""
    j = call('kt00015', {'strt_dt': start, 'end_dt': end, 'tp': '3', 'stk_cd': '', 'crnc_cd': '', 'gds_tp': '1',
                         'frgn_stex_code': '', 'dmst_stex_tp': '%', 'qry_sort_tp': '2'},
             list_key='trst_ovrl_trde_prps_array')
    out = []
    for x in j.get('trst_ovrl_trde_prps_array') or []:
        q = abs(num(x.get('trde_qty_jwa_cnt')))
        code = str(x.get('stk_cd') or '').strip()
        nm = (x.get('rmrk_nm') or '') + (x.get('io_tp_nm') or '')
        side = 'S' if '매도' in nm else 'B' if '매수' in nm else ''
        if not q or not side:
            continue
        out.append({'d': x.get('cntr_dt') or x.get('trde_dt'), 'c': code[1:] if len(code) == 7 and code[0].isalpha() else code,
                    'n': (x.get('stk_nm') or '').strip().lstrip('*'), 'side': side, 'q': q, 'px': abs(num(x.get('trde_unit'))),
                    'no': f"{x.get('trde_dt')}-{x.get('trde_no')}", 'crd': (x.get('crd_deal_tp_nm') or '').strip()})
    return out


def daily(code: str, base_dt: str) -> list:
    """주식일봉(ka10081, 수정주가) 한 쪽: [(YYYYMMDD, 시, 고, 저, 종)] 오래된 순"""
    j = call('ka10081', {'stk_cd': code, 'base_dt': base_dt, 'upd_stkpc_tp': '1'}, path=CHART)
    rows = {x['dt']: (x['dt'], abs(num(x.get('open_pric'))), abs(num(x.get('high_pric'))), abs(num(x.get('low_pric'))),
                      abs(num(x.get('cur_prc')))) for x in j.get('stk_dt_pole_chart_qry') or [] if x.get('dt')}
    return [rows[d] for d in sorted(rows)]


def diary(day: str) -> list:
    """당일매매일지(ka10170, 최근 2달): 그날 종목별 매수·매도 수량과 평균가. kt00015 에 아직 안 잡힌 며칠을 메운다"""
    j = call('ka10170', {'base_dt': day, 'ottks_tp': '2', 'ch_crd_tp': '0'}, list_key='tdy_trde_diary')
    out = []
    for x in j.get('tdy_trde_diary') or []:
        code = str(x.get('stk_cd') or '').strip()[-6:]
        if not code:
            continue
        for side, q, px in (('B', x.get('buy_qty'), x.get('buy_avg_pric')), ('S', x.get('sell_qty'), x.get('sel_avg_pric'))):
            if num(q):
                out.append({'d': day, 'c': code, 'n': (x.get('stk_nm') or '').strip().lstrip('*'), 'side': side,
                            'q': abs(num(q)), 'px': abs(num(px)), 'no': f'diary-{day}-{code}-{side}', 'crd': ''})
    return out


def main():
    if len(sys.argv) < 2 or sys.argv[1] != 'check':
        print(__doc__)
        return 0
    try:
        h = holdings()
        c = cash()
    except KiwoomError as e:
        print('실패:', e)
        return 1
    except requests.RequestException as e:
        print('접속 실패:', e)
        return 1
    print(f'됨: 보유 {len(h["rows"])}종목, 예수금 조회 {"됨" if c else "안 됨"} (금액은 화면에서) · 지금 IP {my_ip()}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
