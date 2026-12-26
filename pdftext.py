"""증권사 리포트 PDF → 글자. macOS PDFKit(osascript)로 읽고 .cache/reports/<id>.txt 에 남겨 다시 받지 않는다.

전략 리포트 수집(collect_strategy.py)이 쓴다. 2026-11-30 바이오 탭을 Beom's Bio 로 옮기면서 bio_reports.pdf_text 를 여기로 떼어 냄.
"""
import subprocess
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / '.cache' / 'reports'
JS = """ObjC.import('PDFKit');
function run(argv) {
  const doc = $.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(argv[0]));
  if (!doc || doc.isNil()) return '';
  return ObjC.unwrap(doc.string);
}"""


def pdf_rows(url: str, rid, need=('제안', '코드')) -> str:
    """표를 줄 단위로 읽는다 (PDFKit 글자는 칸이 뒤섞이는 표용). need 의 낱말이 모두 있는 쪽만, 같은 높이의 낱말을 왼→오로 한 줄."""
    import pymupdf
    CACHE.mkdir(parents=True, exist_ok=True)
    txt = CACHE / f'{rid}.txt'
    if txt.exists():
        return txt.read_text(encoding='utf-8')
    r = requests.get(url, timeout=60, headers={'User-Agent': 'Mozilla/5.0 (compatible; BeomDashboard)'})
    r.raise_for_status()
    lines = []
    with pymupdf.open(stream=r.content, filetype='pdf') as doc:
        for page in doc:
            if not all(k in page.get_text() for k in need):
                continue
            row, y = [], None
            for w in sorted(page.get_text('words'), key=lambda w: ((w[1] + w[3]) / 2, w[0])):
                mid = (w[1] + w[3]) / 2
                if y is not None and mid - y > 3:
                    lines.append(' '.join(t for _, t in sorted(row)))
                    row = []
                row.append((w[0], w[4]))
                y = mid
            if row:
                lines.append(' '.join(t for _, t in sorted(row)))
    out = '\n'.join(lines)
    txt.write_text(out, encoding='utf-8')
    return out


def pdf_text(url: str, rid) -> str:
    CACHE.mkdir(parents=True, exist_ok=True)
    txt = CACHE / f'{rid}.txt'
    if txt.exists():
        return txt.read_text(encoding='utf-8')
    pdf = CACHE / f'{rid}.pdf'
    r = requests.get(url, timeout=60, headers={'User-Agent': 'Mozilla/5.0 (compatible; BeomDashboard)'})
    r.raise_for_status()
    pdf.write_bytes(r.content)
    js = CACHE / 'pdftext.js'
    if not js.exists():
        js.write_text(JS, encoding='utf-8')
    out = subprocess.run(['osascript', '-l', 'JavaScript', str(js), str(pdf)], capture_output=True, text=True, timeout=120).stdout
    pdf.unlink(missing_ok=True)
    txt.write_text(out, encoding='utf-8')
    return out
