"""
장 마감 데일리 → 텔레그램 (자동 발송은 daily_send.py, 네이버 수급 받자마자)

짧은 글 한 통 + 차트 묶음 + PDF. 차트와 PDF 는 daily_report.py 가 먼저 만들어 둔 것을 붙인다.
2026-12-30 사용자 요청으로 바꿈: 두 통에 나눠 담던 긴 글은 PDF 와 데일리 탭으로 옮기고, 글은 한 통으로 줄였다.

  python3 daily_tg.py 2026-12-29                  # 글과 미리보기만 (logs/daily/YYMMDD/tg/msg1.html, preview.html)
  python3 daily_tg.py 2026-12-29 --send           # @beomjun_stock_bot 으로 보냄. 보낸 날은 tg/sent.txt
  python3 daily_tg.py 2026-12-29 --send --force   # 이미 보낸 날도 다시
"""
import html
import json
import sys
from datetime import date, datetime
from pathlib import Path

import daily_close as dc
import market_days

ROOT = Path(__file__).resolve().parent
PAGE = ROOT / 'public' / 'data' / 'daily'
PUBLIC_URL = 'https://kimbob0604-cmyk.github.io/beoms-dashboard/daily.html?date='
SEC_SHORT = {'반도체와반도체장비': '반도체', '항공화물운송과물류': '항공화물·물류', '전자장비와기기': '전자장비',
             '가정용기기와용품': '가정용기기', '상업서비스와공급품': '상업서비스', '건강관리장비와용품': '의료장비',
             '석유와가스': '석유·가스', '디스플레이장비및부품': '디스플레이장비', '생명과학도구및서비스': '생명과학도구',
             '화장품': '화장품', '에너지장비및서비스': '에너지장비', '우주항공과국방': '우주항공, 국방', '섬유,의류,신발,호화품': '섬유, 의류', '건강관리기술': '헬스케어기술', '건강관리업체및서비스': '헬스케어서비스', '양방향미디어와서비스': '인터넷'}


def short(g):
    return SEC_SHORT.get(g, g)


def e(s):
    return html.escape(str(s), quote=False)


# ───────────────────────── 글 ─────────────────────────
def picks(rows, n=6):
    """글에 이름을 적을 신고가: 이유가 확인된 것 중 52주 이상과 거래가 많이 붙은 것부터"""
    ok = [x for x in rows if x['grade'] == '확인' or (x['ax'] in ('hist', 'w52') and (x.get('vx') or 0) >= dc.VOL_X)]
    return sorted(ok, key=lambda x: -((x.get('vx') or 0) + (2 if x['ax'] in ('hist', 'w52') else 0) + min(abs(x.get('ch') or 0), 30) / 10))[:n]


def message(P, rows, has_pdf=True):
    """한 통. 숫자 → 한 줄 결론 → 움직인 까닭 셋 → 신고가 이유 → 내일 볼 숫자. 나머지는 PDF 에 있다"""
    import daily_report as rp
    d, ks, kq, b = P['date'], P['index']['KOSPI'], P['index']['KOSDAQ'], rp.brief(P)
    t = lambda s: e(rp.dot(s))  # noqa: E731
    B = [f"<b>{dc.md(d)}({dc.wd(d)}) 장 마감</b>\n코스피 {ks['close']:,.2f}  <b>{dc.pct(ks['change_pct'], 2)}</b>\n코스닥 {kq['close']:,.2f}  <b>{dc.pct(kq['change_pct'], 2)}</b>\n"
         f"외국인 {dc.eok(ks['frgn'])}, 기관 {dc.eok(ks['org'])}, 개인 {dc.eok(ks['ind'])}",
         f"<b>{t(b['one'])}</b>",
         '\n'.join(f"{i}. <b>{t(x['h'])}</b>\n{t(x['t'])}" for i, x in enumerate(b['why'], 1))]
    if rows:
        g = {k: sum(x['grade'] == k for x in rows) for k in ('확인', '연결', '수급')}
        L = [f"<b>신고가 {len(rows)}종목, 왜 올랐나</b>", ', '.join(f'{c} {len(v)}' for c, v in rp.groups(rows)[:5])]
        L += [f"\n<b>{e(x['n'])}</b> {dc.pct(x['ch'])}\n{t(x['line'])}" for x in picks(rows)]
        L.append(f"\n<i>확실한 정도: 직접 재료 {g['확인']}, 테마나 업종으로 연결 {g['연결']}, 수급만 {g['수급']}</i>")
        B.append('\n'.join(L))
    if b.get('next'):
        B.append(f"<b>{market_days.next_label(d, P.get('next_day'))} 확인할 숫자</b>\n" + '\n'.join(f"{i}. <b>{t(x['what'])}</b>\n이어짐: {t(x['up'])}\n꺾임: {t(x['down'])}" for i, x in enumerate(b['next'], 1)))
    B.append(('차트와 전 종목 이유는 아래 PDF\n' if has_pdf else '') + f'<a href="{PUBLIC_URL}{d}">범스보드 데일리</a>'
             + ('' if P.get('confirmed') else '\n<i>한국거래소 확정 전 숫자. 매수나 매도 권유가 아님</i>'))
    return pack(B)


def pack(blocks, cap=3900):
    """칸 덩어리를 텔레그램 한 통(4,096자) 안으로 묶는다. 넘치면 칸 경계에서 다음 통으로"""
    out, cur = [], ''
    for b in blocks:
        if cur and len(cur) + 2 + len(b) > cap:
            out.append(cur)
            cur = b
        else:
            cur = f'{cur}\n\n{b}' if cur else b
    if cur:
        out.append(cur)
    return out


def preview(msg, imgs, path):
    body = '</div><div class="b">'.join(msg)
    pics = ''.join(f'<img src="{p.as_uri()}">' for p in imgs)
    path.write_text(f"""<!doctype html><meta charset="utf-8"><title>데일리 텔레그램 미리보기</title>
<style>body{{background:#8fa7b8;margin:0;padding:24px;font:15px/1.45 -apple-system,'Apple SD Gothic Neo',sans-serif}}
.w{{max-width:400px;margin:auto}}.b{{background:#fff;border-radius:14px;padding:10px 12px;margin-bottom:10px;
box-shadow:0 1px 1px rgba(0,0,0,.15);white-space:pre-wrap}}
blockquote{{margin:4px 0;padding:2px 0 2px 10px;border-left:3px solid #2481cc;background:#eef5fb;border-radius:4px;white-space:pre-wrap}}img{{width:100%;border-radius:10px;display:block;margin-bottom:6px}}
a{{color:#2481cc}}</style><div class="w"><div class="b">{body}</div><div class="b">{pics}</div></div>""",
                    encoding='utf-8')


def send(msg, imgs, pdf, out, title):
    """글 → 차트 묶음 → PDF. 어디까지 갔는지 step.json 에 적어, 중간에 끊기면 다음에 남은 것만 보낸다"""
    import requests
    import config  # noqa: F401  (.env → 환경변수)
    from flow_intraday import tg_target
    tok, chat = tg_target()
    if not tok or not chat:
        print('봇 열쇠나 방이 없어 보내지 않음')
        return 1
    api, log = f'https://api.telegram.org/bot{tok}', out / 'step.json'
    done = [] if '--force' in sys.argv or not log.exists() else json.loads(log.read_text())

    def go(key, method, data, files=None):
        if key in done:
            return True
        try:
            r = requests.post(f'{api}/{method}', data={'chat_id': chat, **data}, files=files, timeout=90)
            ok = r.status_code == 200 and r.json().get('ok')
        except (requests.RequestException, ValueError) as err:       # 오류 글에 봇 열쇠가 든 주소가 섞이므로 종류만 적는다
            print(f'{key} 보내기 실패 {type(err).__name__}')
            return False
        if not ok:
            print(f'{key} 보내기 실패 HTTP {r.status_code} {r.text[:200]}')
            return False
        done.append(key)
        log.write_text(json.dumps(done))
        return True
    for i, m in enumerate(msg, 1):
        if not go(f'글{i}', 'sendMessage', {'text': m, 'parse_mode': 'HTML', 'disable_web_page_preview': 'true'}):
            return 1
    ok = True
    if imgs:
        media = [{'type': 'photo', 'media': f'attach://p{i}'} for i in range(len(imgs))]
        ok = go('차트', 'sendMediaGroup', {'media': json.dumps(media)}, {f'p{i}': (p.name, p.read_bytes(), 'image/png') for i, p in enumerate(imgs)})
    if pdf:
        ok = go('PDF', 'sendDocument', {'caption': title}, {'document': (pdf.name, pdf.read_bytes(), 'application/pdf')}) and ok
    if not ok:
        return 1
    (out / 'sent.txt').write_text(datetime.now().isoformat(timespec='seconds'), encoding='utf-8')
    print(f"보냄: 글 {len(msg)}통, 차트 {len(imgs)}장, PDF {'1개' if pdf else '없음'}")
    return 0


def main():
    import daily_report as rp
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    d = args[0] if args else max(p.stem for p in PAGE.glob('20*.json'))
    P = json.loads((PAGE / f'{d}.json').read_text(encoding='utf-8'))
    out = ROOT / 'logs' / 'daily' / date.fromisoformat(d).strftime('%y%m%d') / 'tg'
    out.mkdir(parents=True, exist_ok=True)
    imgs, pdf = rp.files(d)
    msg = message(P, rp.high_rows(P), bool(pdf))
    for f in out.glob('msg*.html'):
        f.unlink()
    for i, m in enumerate(msg, 1):
        (out / f'msg{i}.html').write_text(m, encoding='utf-8')
    preview(msg, imgs, out / 'preview.html')
    print(f"{out}  글 {' + '.join(str(len(m)) for m in msg)}자, 차트 {len(imgs)}장, PDF {'있음' if pdf else '없음'}")
    if '--send' in sys.argv:
        if (out / 'sent.txt').exists() and '--force' not in sys.argv:
            print('이미 보낸 날 (다시 보내려면 --force)')
            return 0
        return send(msg, imgs, pdf, out, f'{dc.md(d)}({dc.wd(d)}) 장 마감, 차트와 신고가 전 종목 이유')
    return 0


if __name__ == '__main__':
    sys.exit(main())
