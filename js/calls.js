// 컨콜 전문 전체 번역: 색인(data/calls_index.json, 본문 없음)으로 배지를 달고,
// 본문(data/calls/*.json.enc)은 기존 Study 암호로 브라우저 안에서만 푼다. 열쇠는 study_key 공유.
const Calls = (() => {
  let idx = null, loading = null;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const b64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));

  function load() {
    if (!loading) loading = fetch('data/calls_index.json').then(r => (r.ok ? r.json() : { calls: [] }))
      .then(j => { idx = j.calls || []; return idx; }).catch(() => { idx = []; return idx; });
    return loading;
  }
  const find = sym => (idx || []).find(c => c.sym === sym) || null;

  // 신고가 행과 해외 종목 옆 배지. 색인이 아직 없으면 빈 문자열이고, load 뒤 다시 그리는 쪽이 채운다.
  function badge(sym) {
    const c = find(sym);
    return c ? `<button type="button" class="badge call-badge" data-call="${esc(sym)}" title="컨콜 전문 전체 번역 ${esc(c.date)} ${c.paras}문단">컨콜 전문</button>` : '';
  }

  async function keyFromPassword(pw, lock) {
    const base = await crypto.subtle.importKey('raw', new TextEncoder().encode(pw), 'PBKDF2', false, ['deriveKey']);
    return crypto.subtle.deriveKey({ name: 'PBKDF2', hash: 'SHA-256', salt: b64(lock.salt), iterations: lock.iter },
      base, { name: 'AES-GCM', length: 256 }, true, ['decrypt']);
  }
  async function keyOk(k, lock) {
    try { const c = b64(lock.check); await crypto.subtle.decrypt({ name: 'AES-GCM', iv: c.slice(0, 12) }, k, c.slice(12)); return true; }
    catch (e) { return false; }
  }
  async function savedKey(lock) {
    const saved = localStorage.getItem('study_key');
    if (!saved) return null;
    try {
      const k = await crypto.subtle.importKey('raw', b64(saved), 'AES-GCM', false, ['decrypt']);
      return (await keyOk(k, lock)) ? k : null;
    } catch (e) { return null; }
  }

  function modal(html) {
    let el = document.getElementById('call-modal');
    if (!el) {
      el = document.createElement('div');
      el.id = 'call-modal';
      el.innerHTML = '<div class="call-scrim"></div><section class="call-box" role="dialog" aria-label="컨콜 전문"></section>';
      document.body.appendChild(el);
      el.querySelector('.call-scrim').addEventListener('click', close);
    }
    el.querySelector('.call-box').innerHTML = html;
    el.hidden = false;
    return el.querySelector('.call-box');
  }
  function close() { const el = document.getElementById('call-modal'); if (el) el.hidden = true; }

  async function open(sym) {
    await load();
    const c = find(sym);
    if (!c) return;
    const box = modal(`<header class="call-head"><h3>${esc(c.name)} (${esc(c.sym)}) 컨콜 전문</h3>
      <button type="button" class="icon-btn call-close" aria-label="닫기">×</button></header>
      <p class="muted small">${esc(c.date)} 발표분 · ${c.paras}문단 · <a href="${esc(c.url)}" target="_blank" rel="noopener">원문(Motley Fool)</a></p>
      <div class="call-body"><p class="muted">불러오는 중…</p></div>`);
    box.querySelector('.call-close').addEventListener('click', close);
    const body = box.querySelector('.call-body');
    let lock;
    try { lock = await (await fetch('data/calls_lock.json')).json(); }
    catch (e) { body.innerHTML = '<p class="muted">잠금 정보가 없어 전문을 열 수 없습니다. 다음 배포 뒤 다시 보세요.</p>'; return; }
    const show = async k => {
      const buf = new Uint8Array(await (await fetch(c.file)).arrayBuffer());
      const plain = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: buf.slice(0, 12) }, k, buf.slice(12));
      const d = JSON.parse(new TextDecoder().decode(plain));
      body.innerHTML = d.paras_ko.map((ko, i) =>
        `<article class="call-para"><span class="muted small">${i + 1}</span><p>${esc(ko)}</p>
         <details><summary class="muted small">원문</summary><p class="muted">${esc(d.paras_en[i] || '')}</p></details></article>`).join('')
        + (d.missing_number_paras?.length ? `<p class="muted small">숫자 대조에서 빠진 문단: ${d.missing_number_paras.join(', ')}</p>` : '');
    };
    const k = await savedKey(lock);
    if (k) { try { await show(k); return; } catch (e) { /* 암호 입력으로 */ } }
    body.innerHTML = `<form class="call-unlock"><p class="muted small">전문은 기존 Study 암호로 잠겨 있습니다.</p>
      <input type="password" placeholder="암호" autocomplete="current-password"><button type="submit">열기</button>
      <span class="small call-msg"></span></form>`;
    body.querySelector('form').addEventListener('submit', async e => {
      e.preventDefault();
      const kk = await keyFromPassword(body.querySelector('input').value, lock);
      if (!(await keyOk(kk, lock))) { body.querySelector('.call-msg').textContent = '암호가 맞지 않습니다'; return; }
      try {
        const raw = await crypto.subtle.exportKey('raw', kk);
        localStorage.setItem('study_key', btoa(String.fromCharCode(...new Uint8Array(raw))));
      } catch (err) { /* 이번만 */ }
      await show(kk);
    });
  }

  // 종목 상세 패널 안 컨콜 섹션. 해당 종목 전문이 있을 때만 그린다.
  function sectionHtml(sym) {
    const c = find(sym);
    if (!c) return '';
    return `<section class="st-sec st-call"><div class="st-sec-head"><h3>컨콜 전문 전체 번역
      <small class="muted">${esc(c.date)} · ${c.paras}문단</small></h3></div>
      <button type="button" class="badge call-badge" data-call="${esc(sym)}">전문 열기</button></section>`;
  }

  document.addEventListener('click', e => {
    const b = e.target.closest('[data-call]');
    if (b) { e.preventDefault(); open(b.dataset.call); }
  });
  load();
  return { load, find, badge, open, sectionHtml };
})();
