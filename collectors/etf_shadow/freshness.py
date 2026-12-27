"""기준일 후퇴 검사와 원자적 쓰기. 실패하면 옛 산출물을 보존한다."""
from __future__ import annotations
import json, os, tempfile
from pathlib import Path
from .config import guard_shadow_path
class FreshnessError(Exception): pass
def atomic_write_json(path,obj,basis_key="basis_date"):
    path=guard_shadow_path(Path(path)); path.parent.mkdir(parents=True,exist_ok=True)
    new_basis=str(obj.get(basis_key) or "")
    if path.exists() and new_basis:
        try: old=json.loads(path.read_text())
        except Exception: old={}
        old_basis=str(old.get(basis_key) or "")
        if old_basis and new_basis<old_basis:
            raise FreshnessError(f"기준일 후퇴 쓰기 거부 새 {new_basis} 기존 {old_basis} {path.name}")
    fd,tmp=tempfile.mkstemp(dir=path.parent,suffix=".tmp")
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f: json.dump(obj,f,ensure_ascii=False,indent=1)
        json.loads(Path(tmp).read_text()); os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    return path
