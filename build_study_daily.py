#!/usr/bin/env python3
"""Study '날짜별' 화면 데이터: 받은 편지함(study_src/inbox/<날짜>.json) → public/data/study/daily.json

  python3 build_study_daily.py      # build_study.py 가 빌드 끝에, study_tg_night.sh 가 22:00 수집 뒤에 부른다

받은 날짜로 묶고, 중복(dup)과 '이미 들어간' 리포트는 뺀다. 하우스·제목·섹터는 텔레그램 요약(study_tg_brief.py)과 같은 규칙.
"""
import json
import re
import sys

import study_tg_brief as T

OUT = T.ROOT / 'public' / 'data' / 'study' / 'daily.json'


def flow_keys() -> set:
    """흐름 화면에 리포트 한 장(?r=)이 있는 키"""
    return {k for f in (T.ROOT / 'study' / 'flow').glob('*.json') for k in T.load(f).get('reports', {})}


def build(inbox=None) -> list:
    reports = {k: v for k, v in T.load(T.ROOT / 'study' / 'reports.json').items() if not k.startswith('_')}
    doc_sec, _ = T.sectors()
    names = {s['id']: s['name'] for s in T.load(T.ROOT / 'study' / 'tree.json')['sectors']}
    flows = flow_keys()
    days = []
    for p in sorted((inbox or T.INBOX).glob('????-??-??.json'), reverse=True):
        items = []
        for row in T.load(p):
            if row.get('dup') or str(row.get('skip') or '').startswith('이미'):
                continue
            house, analyst, title = T.who(row, reports)
            txt = str(row.get('done') or '')
            docs = sorted((d for d in doc_sec if re.search(rf'(?<![\w-]){re.escape(d)}(?![\w-])', txt)), key=txt.find)
            docs = [d for d in docs if doc_sec[d][0] != 'company']
            sid = doc_sec[docs[0]][0] if docs else row.get('sector')
            items.append({'house': house, 'analyst': analyst, 'title': title,
                          'sector': sid if sid in names else None, 'sector_name': names.get(sid, '기타'),
                          'brief': row.get('brief') or '', 'call': row.get('call') or '',
                          'state': 'done' if row.get('done') else 'skip' if row.get('skip') else 'wait',
                          'report': row['key'] if row['key'] in flows else None,
                          'doc': docs[0] if docs else None})
        if items:
            days.append({'date': p.stem, 'items': items})
    return days


def main() -> int:
    days = build()
    if not days:          # 편지함이 없는 곳(클라우드 복제본)에서는 있던 파일을 비우지 않는다
        print('받은 편지함 없음, daily.json 그대로')
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({'days': days}, ensure_ascii=False)
    if not OUT.exists() or OUT.read_text(encoding='utf-8') != text:
        OUT.write_text(text, encoding='utf-8')
    print(f'날짜별: {len(days)}일, 리포트 {sum(len(d["items"]) for d in days)}건')
    return 0


if __name__ == '__main__':
    sys.exit(main())
