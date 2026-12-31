"""
장 마감 데일리 → 슬랙 #시장 에 하루 한 글로 쌓기 (요약 글, 차트와 PDF 는 그 글의 스레드)

  python3 daily_slack.py setup                 # #시장 채널을 만들고 설정에 적는다 (처음 한 번, 사용자 승인 뒤)
  python3 daily_slack.py 2026-12-29            # 글만 만들어 logs/daily/YYMMDD/report/slack.txt 에 둔다
  python3 daily_slack.py 2026-12-29 --send     # 올린다. 올린 날은 slack_sent.json 으로 한 번만 (--force 로 다시)

보내는 길은 위클리와 같은 weekly4/slack_notify.py 를 불러 쓴다 (토큰은 .private/slack/config.json 한 곳에만).
#시장 은 docs/slack-plan.md 1절에서 정한 채널이다. 슬랙 무료 요금제는 90일 지난 글을 숨기므로 원본은 logs/daily 에 남긴다.
"""
import json
import re
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import daily_report as rp

ROOT = Path(__file__).resolve().parent
KEY, NAME = 'market', '시장'
WAITS = (1, 2, 5, 10)                                      # 연결이 끊기면 이만큼(분) 쉬고 다시. 12/30 에 1분 끊겨 그날 글이 통째로 빠졌다


def client():
    sys.path.insert(0, str(ROOT / 'weekly4'))
    try:
        import slack_notify
        return slack_notify
    except ImportError:
        return None


def mrkdwn(s):
    """텔레그램 HTML → 슬랙 표기"""
    s = re.sub(r'<a href="([^"]+)">([^<]*)</a>', r'<\1|\2>', s)
    s = re.sub(r'<b>\s*(.*?)\s*</b>', r'*\1*', s)
    s = re.sub(r'<i>\s*(.*?)\s*</i>', r'_\1_', s)
    s = re.sub(r'</?(?:blockquote|u|code)>', '', s)
    return s.strip()


def setup(sn):
    conf = sn.load_conf()
    tok = conf.get('bot_token')
    if not tok:
        raise sn.SlackError('토큰이 없음')
    if (conf.get('channels', {}).get(KEY) or {}).get('id'):
        print(f'#{NAME} 이미 있음')
        return 0
    found, cur = None, ''
    while not found:
        r = sn.call('conversations.list', tok, {'types': 'public_channel', 'exclude_archived': 'true', 'limit': 200, 'cursor': cur}, as_json=False)
        found = next((c['id'] for c in r['channels'] if c['name'] == NAME), None)
        cur = (r.get('response_metadata') or {}).get('next_cursor')
        if not cur:
            break
    if not found:
        found = sn.call('conversations.create', tok, {'name': NAME})['channel']['id']
        people = [m['id'] for m in sn.call('users.list', tok, {'limit': 200}, as_json=False)['members']
                  if not m.get('is_bot') and not m.get('deleted') and m['id'] != 'USLACKBOT']
        if len(people) == 1:
            sn.call('conversations.invite', tok, {'channel': found, 'users': people[0]})
    conf = sn.load_conf()                                 # 그 사이 다른 작업이 고쳤을 수 있어 다시 읽고 한 칸만 더한다
    conf.setdefault('channels', {})[KEY] = {'name': NAME, 'id': found}
    sn.save_conf(conf)
    print(f'#{NAME} 준비됨')
    return 0


def found_ts(sn, tok, cid, text, since):
    """답을 못 받고 끊긴 글이 실제로는 올라갔는지 채널에서 찾는다. 첫 줄(날짜와 요일)로 알아본다"""
    got = sn.call('conversations.history', tok, {'channel': cid, 'oldest': f'{since:.6f}', 'limit': 50}, as_json=False)
    first = text.split('\n')[0]
    return next((m['ts'] for m in got.get('messages', []) if m.get('bot_id') and (m.get('text') or '').split('\n')[0] == first), None)


def thread_files(sn, tok, cid, ts):
    got = sn.call('conversations.replies', tok, {'channel': cid, 'ts': ts, 'limit': 100}, as_json=False)
    return {unicodedata.normalize('NFC', f.get('name') or '') for m in got.get('messages', []) for f in m.get('files') or []}


def post(sn, d, text, charts, pdf, out, force=False):
    """글 → 스레드에 PDF, 차트. 끊긴 뒤 다시 부르면 이미 올라간 글과 파일은 두고 남은 것만 올린다"""
    conf = sn.load_conf()
    tok, cid = conf.get('bot_token'), (conf.get('channels', {}).get(KEY) or {}).get('id')
    if not tok or not cid:
        print(f'#{NAME} 채널이 아직 없어 올리지 않음 (글은 {out.name}/slack.txt). 처음 한 번: python3 daily_slack.py setup')
        return 0
    log = out / 'slack_sent.json'
    st = json.loads(log.read_text()) if log.exists() else {}
    if st.get('done') and not force:
        print('이미 올린 날')
        return 0
    if force:
        st = {}
    if st.get('ts'):                                       # 앞에서 끊긴 날: 스레드에 이미 있는 파일은 다시 올리지 않는다
        there = thread_files(sn, tok, cid, st['ts'])
        st['files'] += [p.name for p in [pdf, *charts] if p and p.name not in st['files'] and unicodedata.normalize('NFC', p.name) in there]
    else:
        ts = found_ts(sn, tok, cid, text, st['try'] - 60) if st.get('try') else None
        if not ts:
            log.write_text(json.dumps({'try': st.get('try') or time.time()}))
            ts = sn.call('chat.postMessage', tok, {'channel': cid, 'text': text, 'unfurl_links': False})['ts']
        st = {'ts': ts, 'files': [], 'at': datetime.now().isoformat(timespec='seconds')}
        log.write_text(json.dumps(st))
    for p in sn.guard_files([x for x in [pdf, *charts] if x]):
        if p.name in st['files']:
            continue
        sn.upload(tok, cid, p, thread=st['ts'])
        st['files'].append(p.name)
        log.write_text(json.dumps(st, ensure_ascii=False))
    st['done'] = True
    log.write_text(json.dumps(st, ensure_ascii=False))
    print(f"올림: 글 1통, 파일 {len(st['files'])}개")
    return 0


def dropped(sn, e):
    """잠깐 뒤 다시 하면 될 오류인가 (연결 끊김, 슬랙 쪽 5xx, 잦은 호출). 권한이나 채널 오류는 다시 해도 같다"""
    return bool(re.search(r'연결 실패|HTTP (5\d\d|429)', str(e))) if isinstance(e, sn.SlackError) else True


def post_retry(sn, *a, force=False, sleep=time.sleep):
    for i, w in enumerate((*WAITS, None)):
        try:
            return post(sn, *a, force=force and i == 0)
        except (sn.SlackError, OSError) as e:
            if w is None or not dropped(sn, e):
                raise
            print(f'{datetime.now():%H:%M:%S} 슬랙 끊김: {e}. {w}분 뒤 다시 ({i + 1}/{len(WAITS)})', flush=True)
            sleep(w * 60)


def main():
    a = sys.argv[1:]
    sn = client()
    if sn is None:
        print('weekly4/slack_notify.py 가 없어 건너뜀')
        return 0
    try:
        if 'setup' in a:
            return setup(sn)
        d = next((x for x in a if re.fullmatch(r'\d{4}-\d\d-\d\d', x)), None) or max(p.stem for p in rp.PAGE.glob('20*.json'))
        out = rp.folder(d)
        msg = out.parent / 'tg' / 'msg1.html'
        if not msg.exists():
            print(f'{d} 텔레그램 글이 아직 없음')
            return 1
        text = mrkdwn(msg.read_text(encoding='utf-8'))
        out.mkdir(parents=True, exist_ok=True)
        (out / 'slack.txt').write_text(text, encoding='utf-8')
        if '--send' not in a:
            print(text)
            return 0
        return post_retry(sn, d, text, *rp.files(d), out, force='--force' in a)
    except (sn.SlackError, OSError) as e:
        print(f'슬랙 실패: {e}')
        return 1


if __name__ == '__main__':
    sys.exit(main())
