"""반도체 탭 구조 그림(public/figs) 점검: SVG 문법·번호 표지와 범례 번호 일치·국내 이름·출처 필드."""
import json
import re
import xml.dom.minidom
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIGS = ROOT / "public" / "figs"
IDS = ["dram", "hbm", "pkg", "tray", "rack", "dc", "dcgrid", "fdc", "space", "sld"]
NAMES = {row[1] for row in json.loads((ROOT / "public" / "data" / "names.json").read_text())}
CALLOUT = re.compile(r'<circle[^>]*r="10"[^>]*/>\s*<text[^>]*>\s*(\d+)\s*</text>')


def load(i):
    return (FIGS / f"{i}.svg").read_text(), json.loads((FIGS / f"{i}.json").read_text())


def test_all_figures_exist_and_parse():
    for i in IDS:
        svg, js = load(i)
        xml.dom.minidom.parseString(svg)          # SVG 문법
        assert js["parts"], i


def test_callouts_match_parts():
    for i in IDS:
        svg, js = load(i)
        drawn = {int(n) for n in CALLOUT.findall(svg)}
        listed = {int(p["n"]) for p in js["parts"]}
        assert listed <= drawn, f"{i}: 표에만 있는 번호 {sorted(listed - drawn)}"


def test_pattern_ids_prefixed_and_unique():
    seen = {}
    for i in IDS:
        svg, _ = load(i)
        for pid in re.findall(r'<pattern[^>]*id="([^"]+)"', svg):
            assert pid not in seen, f"{i}: 패턴 id {pid} 가 {seen.get(pid)} 와 겹침"
            seen[pid] = i


def test_domestic_names_exist():
    for i in IDS:
        _, js = load(i)
        names = [n for p in js["parts"] for n in p.get("kr") or []]
        names += [n for t in js.get("types") or [] for n in t.get("kr") or []]
        bad = [n for n in names if n not in NAMES]
        assert not bad, f"{i}: names.json 에 없는 국내 이름 {bad}"


def test_tam_has_source():
    for i in IDS:
        _, js = load(i)
        for p in js["parts"]:
            if p.get("tam"):
                assert p.get("src") or p.get("url"), f"{i} #{p['n']}: 출처 없는 시장 규모"


def test_assets_cells_valid():
    """semi_assets.json: 모든 종목의 칸이 실제 칸이고, also 는 칸 id 이거나 dc: 꼬리표, 그림 FIGS 의 칸도 실제 칸"""
    import re
    a = json.loads((ROOT / 'semi_assets.json').read_text(encoding='utf-8'))
    cells = {c['id'] for c in a['cells']}
    stages = {s['id'] for s in a['stages']}
    assert all(c['stage'] in stages for c in a['cells'])
    assert len(cells) == len(a['cells']), '칸 id 중복'
    for s in a['stocks']:
        k = s.get('code') or s.get('tk')
        assert s['cell'] in cells, (k, s['cell'])
        for x in s.get('also', []):
            assert x in cells or x.startswith('dc:'), (k, x)
    keys = [s.get('code') or s.get('tk') for s in a['stocks']]
    assert len(keys) == len(set(keys)), '종목 중복'
    js = (ROOT / 'public' / 'js' / 'semi.js').read_text(encoding='utf-8')
    for m in re.finditer(r"cells: \[([^\]]*)\]", js):
        for x in re.findall(r"'([^']+)'", m.group(1)):
            assert x in cells or x.startswith('dc:'), ('semi.js FIGS', x)


FIGNO = {'dram': '1', 'hbm': '2', 'pkg': '3', 'tray': '4', 'rack': '5',
         'dc': '6-1', 'dcgrid': '6-2', 'fdc': '6-3', 'space': '6-4', 'sld': '7'}
TOKENS = {'--fg', '--fg2', '--fg3', '--bg', '--m-si', '--m-cu', '--m-sol', '--m-mold', '--m-sub',
          '--m-ox', '--m-metal', '--m-cool', '--m-hv', '--m-lv', '--m-hl'}


def test_style_guide():
    """docs/figs-style.md 양식: 제목 번호 = 탭 번호, 그림끼리 참조도 탭 번호, 글자 9 이상, 색 토큰, id 참조는 같은 그림 안,
    금지 요소 없음, JSON 키(tools 포함), 단선도는 '축척 없음'"""
    for fid, no in FIGNO.items():
        s = (FIGS / f'{fid}.svg').read_text(encoding='utf-8')
        js = json.loads((FIGS / f'{fid}.json').read_text(encoding='utf-8'))
        titles = re.findall(r'>그림 ([\w-]+)\.', s)
        assert titles and titles[0] == no, (fid, titles[:1], no)
        allnums = set(FIGNO.values())
        for x in re.findall(r'그림 ([A-Z]?\d[\d-]*)(?=[.)\s]|으로|로|참고)', s + json.dumps(js, ensure_ascii=False)):
            assert x in allnums, (fid, '그림 번호', x)
        sizes = [float(x) for x in re.findall(r'font-size[=:]"?\s*([\d.]+)', s)]
        assert min(sizes) >= 9, (fid, min(sizes))
        toks = set(re.findall(r'var\((--[a-z0-9-]+)', s))
        assert toks <= TOKENS, (fid, toks - TOKENS)
        ids = set(re.findall(r'\sid="([^"]+)"', s))
        refs = set(re.findall(r'url\(#([^)]+)\)', s))
        assert refs <= ids, (fid, refs - ids)
        assert all(r.startswith(fid + '-') for r in refs), fid
        for bad in ('linearGradient', 'radialGradient', '<filter', '<image', 'foreignObject', '<script'):
            assert bad not in s, (fid, bad)
        for k in ('id', 'title', 'view', 'basis', 'stage', 'parts'):
            assert k in js, (fid, k)
        assert js['id'] == fid
        for p in js['parts']:
            for k in ('n', 'name', 'role', 'kr', 'os', 'tools'):
                assert k in p, (fid, p.get('n'), k)
        assert re.search(r'≈|과장|축척|µm|mm', s), (fid, '치수·축척 표기 없음')


def test_supplier_logos():
    """그림·종류표의 공급사 이름마다 로고 파일이 있고, 출처가 적혀 있고, SVG 에 스크립트가 없다 (2026-12-03 눈 대조 완료)."""
    logos = ROOT / "public" / "logos"
    m = json.loads((logos / "map.json").read_text())
    miss = []
    for i in IDS:
        js = load(i)[1]
        for p in js.get("parts", []) + js.get("types", []):
            miss += [f"{i}:kr:{n}" for n in p.get("kr", []) if n not in m["kr"]]
            for n in p.get("os", []):
                miss += [f"{i}:os:{b}" for b in re.sub(r"\s*\(.*$", "", n).split("·") if b.strip() not in m["os"]]
    assert not miss, miss
    files = set(m["kr"].values()) | set(m["os"].values())
    assert all((logos / f).exists() for f in files), [f for f in files if not (logos / f).exists()]
    assert all(m["src"].get(f) for f in files), [f for f in files if not m["src"].get(f)]
    for f in files:
        if f.endswith(".svg"):
            t = (logos / f).read_text(errors="ignore").lower()
            assert "<script" not in t and "onload=" not in t, f
