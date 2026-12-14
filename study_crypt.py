#!/usr/bin/env python3
"""Study 데이터를 암호로 잠근다 (publish_study.py 가 Study 전용 사이트에 올릴 때 부른다)

- 암호는 .env 의 STUDY_PASS (본인이 직접 적는다). 없으면 Study 사이트는 배포되지 않는다(대시보드 사이트에는 늘 올리지 않음).
- public/data/study/** 파일마다 AES-256-GCM 으로 잠가 <같은 경로>.enc 로 둔다. 원래 이름의 파일은 올리지 않는다.
  열쇠 = PBKDF2-SHA256(암호, salt, 25만 번). salt·반복 횟수·확인용 조각은 data/study/lock.json (비밀 아님).
- 같은 파일은 늘 같은 암호문이 나오게 IV 를 HMAC(열쇠, 경로+내용 해시)로 정한다 → 바뀌지 않은 그림은 다시 올라가지 않는다.
- 그림(img/**.png)은 잠그기 전에 무손실 WebP 로 다시 압축한다(Pages 1GB 한도, 2026-12-15). 화소는 그대로이고 파일 이름도
  .png 그대로라 글 데이터는 고치지 않는다. 화면(study.js)은 파일 앞머리를 보고 형식을 정한다. 원본 public/data/study 는 안 바뀐다.
- 잠근 결과는 .cache/study_enc/ 에 두고 원본의 크기·수정 시각이 같으면 다시 잠그지 않는다(장중 10분 배포가 가볍게).
- 화면(study.js)은 lock.json 이 있으면 암호를 물어 브라우저 안에서 풀고, 열쇠를 그 기기에 기억한다.

  python3 study_crypt.py --check     # 암호가 있는지, 잠글 파일 수·크기만 확인
"""
import base64
import hashlib
import hmac
import io
import json
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = Path(__file__).resolve().parent
SRC = ROOT / 'public' / 'data' / 'study'
CACHE = ROOT / '.cache' / 'study_enc'
SALT = ROOT / '.cache' / 'study_salt.bin'
ITER = 250_000
CHECK = b'beoms-study-ok'
FMT = 'webp1'            # 잠그기 전 변환 방식. 바꾸면 값을 올려 캐시를 다시 만든다


def password() -> str:
    try:
        import config  # noqa: F401  (.env → 환경변수)
    except Exception:
        pass
    return os.environ.get('STUDY_PASS', '').strip()


def _key(pw: str) -> tuple[bytes, bytes]:
    SALT.parent.mkdir(parents=True, exist_ok=True)
    if not SALT.exists():
        SALT.write_bytes(os.urandom(16))
    salt = SALT.read_bytes()
    return hashlib.pbkdf2_hmac('sha256', pw.encode('utf-8'), salt, ITER, dklen=32), salt


def _seal(key: bytes, rel: str, data: bytes) -> bytes:
    iv = hmac.new(key, rel.encode() + hashlib.sha256(data).digest(), hashlib.sha256).digest()[:12]
    return iv + AESGCM(key).encrypt(iv, data, None)


def _payload(f: Path, rel: str) -> bytes:
    """잠글 내용. 그림 PNG 는 무손실 WebP 가 더 작으면 그것으로, 나머지는 원본 그대로"""
    data = f.read_bytes()
    if not (rel.startswith('img/') and rel.endswith('.png')):
        return data
    from PIL import Image
    with Image.open(io.BytesIO(data)) as im:
        # 16비트, 팔레트, 움직이는 그림 등은 건드리지 않는다
        if im.format != 'PNG' or im.mode not in ('RGB', 'RGBA') or getattr(im, 'n_frames', 1) > 1:
            return data
        out = io.BytesIO()
        im.save(out, 'WEBP', lossless=True, quality=80, method=4, exact=True, icc_profile=im.info.get('icc_profile'))
    return out.getvalue() if out.tell() < len(data) else data


def _need_webp():
    """변환을 못 하는 파이썬으로 돌리면 1GB 넘는 원본이 올라가므로 배포를 멈춘다"""
    try:
        from PIL import features
        ok = features.check('webp')
    except ImportError:
        ok = False
    if not ok:
        raise SystemExit('Study 그림 압축에 Pillow(WebP)가 필요합니다. /opt/homebrew/bin/python3.14 로 실행하세요')


def encrypt_into(out_study: Path, pw: str) -> tuple[int, int]:
    """public/data/study → out_study/**.enc + lock.json. (파일 수, 바이트) 를 돌려준다."""
    _need_webp()
    key, salt = _key(pw)
    tag = f'{hashlib.sha256(key).hexdigest()[:16]}-{FMT}'   # 암호, salt, 변환 방식이 바뀌면 캐시를 버린다
    man_path = CACHE / 'manifest.json'
    man = json.loads(man_path.read_text()) if man_path.exists() else {}
    if man.get('_tag') != tag:
        shutil.rmtree(CACHE, ignore_errors=True)
        man = {}
    man['_tag'] = tag
    files = [(f, f.relative_to(SRC).as_posix()) for f in sorted(SRC.rglob('*')) if f.is_file()]

    def seal_one(item):
        f, rel = item
        st = f.stat()
        sig = f'{st.st_size}:{st.st_mtime_ns}'
        enc = CACHE / (rel + '.enc')
        if man.get(rel) != sig or not enc.exists():
            enc.parent.mkdir(parents=True, exist_ok=True)
            enc.write_bytes(_seal(key, rel, _payload(f, rel)))
        return rel, sig, enc

    n = size = 0
    seen = set()
    with ThreadPoolExecutor(max_workers=os.cpu_count() or 4) as pool:   # 첫 변환이 그림 6천 장이라 나눠 돌린다
        for rel, sig, enc in pool.map(seal_one, files):
            man[rel] = sig
            dst = out_study / (rel + '.enc')
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(enc, dst)                             # 같은 디스크면 복사 없이 연결
            except OSError:
                shutil.copy2(enc, dst)
            seen.add(rel)
            n += 1
            size += enc.stat().st_size
    for rel in [k for k in man if k != '_tag' and k not in seen]:   # 지워진 원본의 캐시 정리
        (CACHE / (rel + '.enc')).unlink(missing_ok=True)
        man.pop(rel)
    man_path.write_text(json.dumps(man))
    # 확인용 조각의 iv 를 열쇠에서 고정으로 뽑는다 — 난수면 lock.json 이 매번 달라져 바뀐 게 없어도 10분마다 사이트 전체를 다시 배포했다
    civ = hmac.new(key, b'lock-check', hashlib.sha256).digest()[:12]
    lock = {'v': 1, 'kdf': 'PBKDF2-SHA256', 'iter': ITER, 'salt': base64.b64encode(salt).decode(),
            'check': base64.b64encode(civ + AESGCM(key).encrypt(civ, CHECK, None)).decode()}
    (out_study / 'lock.json').write_text(json.dumps(lock))
    return n, size


def lock_obj(pw: str) -> dict:
    """화면이 암호를 확인할 때 쓰는 조각 (Study lock.json 과 같은 열쇠)"""
    key, salt = _key(pw)
    civ = hmac.new(key, b'lock-check', hashlib.sha256).digest()[:12]
    return {'v': 1, 'kdf': 'PBKDF2-SHA256', 'iter': ITER, 'salt': base64.b64encode(salt).decode(),
            'check': base64.b64encode(civ + AESGCM(key).encrypt(civ, CHECK, None)).decode()}


def seal_file(src: Path, dst: Path, pw: str, rel: str) -> int:
    """파일 하나를 Study 와 같은 열쇠로 잠가 dst 에 쓴다 (탐방 전체판 등). 쓴 바이트 수를 돌려준다"""
    key, _ = _key(pw)
    enc = _seal(key, rel, Path(src).read_bytes())
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(enc)
    return len(enc)


def main():
    pw = password()
    if '--check' in sys.argv:
        files = [f for f in SRC.rglob('*') if f.is_file()]
        print(f"STUDY_PASS {'있음' if pw else '없음 (.env 에 STUDY_PASS=... 를 적어야 Study 사이트가 배포된다)'}")
        print(f'잠글 파일 {len(files)}개, {sum(f.stat().st_size for f in files) / 1e6:.0f}MB')
        return 0
    if not pw:
        print('STUDY_PASS 가 없습니다 (.env)')
        return 2
    out = ROOT / '.cache' / 'study_test'
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    n, size = encrypt_into(out, pw)
    print(f'잠금 {n}개, {size / 1e6:.0f}MB → {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
