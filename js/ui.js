// 화면 상태 공통: 자리표시(skeleton) · 자료 상태(정상/갱신 중/오류/오래됨)와 경고 띠 · 알림(toast) · 붙어 다니는 머리·필터. 2026-12-12
// Beom's Consumer 의 ui.js 를 이 사이트 구조에 맞춘 것. util.js 다음에 불러오면 스스로 붙는다(화면 스크립트는 고칠 것이 없다).
//  · 자료 기준 시각 = data/home.json 의 built (맥·클라우드가 자료를 새로 만들 때마다 바뀐다). STALE_HOURS 를 넘으면 '오래됨'
//  · 오류 = 화면이 읽는 자료를 못 받음(U.on). 404 는 '그 종목 자료 없음' 처럼 정상일 수 있어 빼고, 화면의 본문 안내(#msg)가 맡는다
//  · 자리표시 = HTML 의 data-sk="모양:숫자,숫자" (chips·lines·card·table·cards·chart)
(() => {
  const STALE_HOURS = 48;   // 매일 갱신(월~토)의 가장 긴 공백 토 12:10 → 월 07:10 = 43시간
  const LABEL = { ok: '정상', busy: '갱신 중', error: '오류', stale: '오래됨' };
  const when = at => String(at).replace('T', ' ').slice(5, 16);

  // ---------- 자리표시 ----------
  const bar = (w, h) => `<i class="sk-b" style="width:${w};height:${h}px"></i>`;
  const many = (n, f) => Array.from({ length: n }, (_, i) => f(i)).join('');
  const grid = (rows, cols) => `<div class="sk-tbl" style="--cols:${cols}">${many(rows * cols, i => bar(i % cols ? '62%' : '84%', 13))}</div>`;
  const SHAPES = {
    chips: (n = 4) => ['sk-chips', many(n, () => bar('78px', 32))],
    lines: (n = 3, h = 13) => ['sk-lines', many(n, i => bar(`${94 - (i % 3) * 13}%`, h))],
    card: (n = 4) => ['sk-card', bar('180px', 18) + many(n, i => bar(`${92 - (i % 3) * 14}%`, 12))],
    table: (rows = 8, cols = 6) => ['sk-card', bar('160px', 18) + grid(rows + 1, cols)],
    cards: (n = 4, min = 120) => ['sk-grid', many(n, () => `<span class="sk-card" style="min-height:${min}px">${bar('55%', 15)}${bar('40%', 24)}${bar('80%', 11)}</span>`)],
    chart: (h = 220) => ['sk-card', bar('200px', 18) + bar('100%', h)],
  };
  const watchers = new Map();       // 칸 → MutationObserver
  function done(el) {
    el.querySelectorAll(':scope > .sk').forEach(x => x.remove());
    el.removeAttribute('aria-busy');
    watchers.get(el)?.disconnect();
    watchers.delete(el);
  }
  function skeleton(el, shape, ...args) {
    const [cls, inner] = SHAPES[shape](...args);
    el.innerHTML = `<div class="sk ${cls}" aria-hidden="true">${inner}</div>`;
    el.setAttribute('aria-busy', 'true');
    const w = new MutationObserver(() => { if (!el.querySelector(':scope > .sk') || el.childElementCount > 1) done(el); });   // 화면이 그리면 저절로 걷힌다
    w.observe(el, { childList: true });
    watchers.set(el, w);
  }
  const settle = () => [...watchers.keys()].forEach(done);       // 끝까지 안 그린 칸(해당 없음·오류)의 자리표시를 치운다

  // ---------- 알림 ----------
  // 같은 key 는 쌓지 않고 바꿔 쓴다. 성공은 3.5초 뒤 사라지고, 실패와 버튼 있는 알림은 닫을 때까지 남는다. 초점은 옮기지 않는다
  const open = new Map();
  let box = null;
  const mountBox = () => {
    if (box) return;
    box = document.createElement('div');
    box.className = 'ui-toasts';
    box.setAttribute('aria-live', 'polite');
    document.body.appendChild(box);
  };
  function toast(msg, { kind = 'ok', key = msg, ms = null, label = '', onClick = null } = {}) {
    mountBox();
    if (ms == null) ms = kind === 'error' || label ? 0 : 3500;
    let t = open.get(key);
    if (t) clearTimeout(t.timer);
    else { t = { el: document.createElement('div'), timer: 0 }; open.set(key, t); box.appendChild(t.el); }
    const close = () => { clearTimeout(t.timer); t.el.remove(); if (open.get(key) === t) open.delete(key); };
    const arm = () => { clearTimeout(t.timer); if (ms) t.timer = setTimeout(close, ms); };
    t.el.className = 'ui-toast';
    t.el.dataset.kind = kind;
    t.el.innerHTML = `<span><b>${{ ok: '완료', error: '실패', info: '알림' }[kind]}</b> </span>${label ? '<button type="button" class="act"></button>' : ''}<button type="button" class="x" aria-label="알림 닫기">×</button>`;
    t.el.firstChild.append(msg);
    if (label) { const b = t.el.querySelector('.act'); b.textContent = label; b.onclick = () => { close(); onClick?.(); }; }
    t.el.querySelector('.x').onclick = close;
    t.el.onmouseenter = t.el.onfocusin = () => clearTimeout(t.timer);
    t.el.onmouseleave = t.el.onfocusout = arm;
    arm();
    return close;
  }

  // ---------- 자료 상태 ----------
  let badge = null, banner = null, built = null, pending = 0, painted = '', settled = false, told = false;
  const RETRY = 'ui.retry';
  function report() {                            // '다시 받기'로 새로 고친 뒤 성공/실패를 한 번 알린다
    if (told) return;
    let k = null;
    try { k = sessionStorage.getItem(RETRY); if (k === location.pathname) sessionStorage.removeItem(RETRY); } catch (e) {}
    told = true;
    if (k !== location.pathname) return;
    if (failed.size) toast('다시 받지 못했습니다. 연결을 확인하고 한 번 더 눌러 주세요.', { kind: 'error', key: 'retry' });
    else toast(`다시 받았습니다${built ? ` — 자료 ${when(built)} 기준` : ''}`, { key: 'retry' });
  }
  const failed = new Set();
  function paint() {
    if (!badge) return;
    const s = failed.size ? 'error' : pending && !settled ? 'busy' : built && (Date.now() - new Date(built).getTime()) / 36e5 > STALE_HOURS ? 'stale' : 'ok';
    if (badge.dataset.state !== s) { badge.dataset.state = s; badge.innerHTML = `<i aria-hidden="true"></i>${LABEL[s]}`; }
    badge.title = built ? `사이트 자료 ${when(built)} 기준 · ${STALE_HOURS}시간 넘으면 '오래됨'` : '';
    if (s === 'busy') return;
    if (s === 'ok') { banner.hidden = true; banner.innerHTML = ''; painted = ''; return; }
    const text = s === 'stale' ? `마지막 갱신이 ${when(built)} 입니다. ${STALE_HOURS}시간 넘게 새 자료가 없습니다.`
      : `자료 ${failed.size}개를 받지 못했습니다.${built ? ` 화면에 남은 숫자는 ${when(built)} 기준일 수 있습니다.` : ''}`;
    if (painted !== s + text) {          // 같은 글은 다시 쓰지 않는다 — 화면 낭독기가 되풀이해 읽지 않게
      painted = s + text;
      banner.dataset.state = s;
      banner.innerHTML = `<span><b>${LABEL[s]}</b> ${text}</span><button type="button">다시 받기</button>`;
      banner.querySelector('button').onclick = () => { try { sessionStorage.setItem(RETRY, location.pathname); } catch (e) {} location.reload(); };
    }
    banner.hidden = false;
  }
  async function stamp() {                       // 사이트 자료의 기준 시각
    try {
      const r = await fetch(`data/home.json?t=${Math.floor(Date.now() / 60000)}`, { cache: 'no-store' });
      if (!r.ok) throw new Error(r.status);
      built = (await r.json()).built || built;
      failed.delete('data/home.json');
    } catch (e) { failed.add('data/home.json'); }
    paint();
  }
  let idle = 0;
  const onLoad = (ev, url, status) => {
    clearTimeout(idle);
    if (ev === 'start') pending++;
    else {
      pending = Math.max(0, pending - 1);
      if (ev === 'ok') failed.delete(url);
      else if (status !== 404) failed.add(url);
    }
    if (!pending) idle = setTimeout(() => { settled = true; settle(); paint(); report(); }, 600);
    paint();
  };

  // ---------- 붙어 다니는 머리·필터 ----------
  function sticky() {
    const top = document.querySelector('header.top'), bars = document.querySelector('main .filters');
    if (!top) return;
    const tabs = top.querySelector('.tabs'), on = tabs?.querySelector('.tab.on');
    const fit = () => {
      if (on) {                                  // 탭 줄이 좁아져도 지금 탭이 잘리지 않게
        const over = on.getBoundingClientRect().right - tabs.getBoundingClientRect().right;
        if (over > 0) tabs.scrollLeft += over + 4;
      }
      const h = top.offsetHeight;
      document.documentElement.style.setProperty('--top-h', `${h}px`);
      // 좁은 화면: 머리 + 필터가 화면의 1/3 을 넘으면 필터는 붙이지 않는다(본문이 가려진다)
      if (bars) bars.classList.toggle('ui-stick', bars.offsetHeight > 0 && h + bars.offsetHeight <= innerHeight * 0.34);
    };
    const ro = new ResizeObserver(fit);
    ro.observe(top);
    if (tabs) ro.observe(tabs);
    if (bars) ro.observe(bars);
    addEventListener('resize', fit);
    fit();
  }

  function chips() {
    const bars = [...document.querySelectorAll('main .filters')];
    if (!bars.length) return;
    const row = document.createElement('div');
    row.className = 'ui-chips';
    row.setAttribute('aria-label', '고른 필터');
    row.hidden = true;
    bars[bars.length - 1].after(row);
    const all = t => /전체/.test(t || '');
    const picked = () => bars.flatMap(bar => [
      ...[...bar.querySelectorAll('.seg')].flatMap(seg => {
        const [first, ...rest] = seg.querySelectorAll('button');
        const on = rest.find(b => b.classList.contains('on'));
        return on && first && all(first.textContent) ? [{ text: on.textContent.trim(), clear: () => first.click() }] : [];
      }),
      ...[...bar.querySelectorAll('select')].filter(s => s.selectedIndex > 0 && all(s.options[0]?.textContent)).map(s => ({
        text: s.options[s.selectedIndex].textContent.trim(), clear: () => { s.selectedIndex = 0; s.dispatchEvent(new Event('change', { bubbles: true })); } })),
      ...[...bar.querySelectorAll('input[type="search"]')].filter(i => i.value.trim()).map(i => ({
        text: `검색 ${i.value.trim()}`, clear: () => { i.value = ''; i.dispatchEvent(new Event('input', { bubbles: true })); } })),
    ]);
    let drawn = '';
    const draw = () => {
      const xs = picked(), key = xs.map(x => x.text).join('|');
      if (key === drawn) return;
      drawn = key;
      row.hidden = !xs.length;
      row.textContent = '';
      for (const x of xs) {
        const b = document.createElement('button');
        b.type = 'button'; b.textContent = `${x.text} ×`; b.setAttribute('aria-label', `${x.text} 필터 빼기`);
        b.onclick = () => { x.clear(); setTimeout(draw, 0); };
        row.append(b);
      }
      if (xs.length) {
        const r = document.createElement('button');
        r.type = 'button'; r.className = 'reset'; r.textContent = '초기화';
        r.onclick = () => { for (let i = 0; i < 12; i++) { const x = picked()[0]; if (!x) break; x.clear(); } setTimeout(draw, 0); };
        row.append(r);
      }
    };
    const later = () => setTimeout(draw, 30);
    for (const bar of bars) {
      ['click', 'change', 'input'].forEach(ev => bar.addEventListener(ev, later));
      new MutationObserver(later).observe(bar, { childList: true, subtree: true });
    }
    later();
  }

  function mount() {
    mountBox();                      // 알림 영역은 미리 있어야 화면 낭독기가 첫 알림을 읽는다
    document.querySelectorAll('[data-sk]').forEach(el => {
      if (el.childElementCount || el.hidden) return;
      const [shape, args = ''] = el.dataset.sk.split(':');
      skeleton(el, shape, ...args.split(',').filter(Boolean).map(Number));
    });
    const brand = document.querySelector('header.top .brand'), main = document.querySelector('main');
    if (brand && main) {
      badge = document.createElement('span');
      badge.className = 'ui-status';
      badge.setAttribute('role', 'status');
      brand.append(badge);                 // 이름 옆 — 오른쪽 칸(검색·보기·기준일)은 좁은 화면에서 이미 꽉 찬다
      banner = document.createElement('div');
      banner.className = 'ui-banner';
      banner.setAttribute('role', 'alert');
      banner.hidden = true;
      main.prepend(banner);
      paint();                             // 화면이 먼저 요청을 시작했으면 '갱신 중'
      stamp();
      setInterval(() => { if (!document.hidden) stamp(); }, 5 * 60000);
      document.addEventListener('visibilitychange', () => { if (!document.hidden) stamp(); });
    }
    sticky();
    chips();
    setTimeout(() => { settled = true; if (!pending) { settle(); report(); } paint(); }, 4000);     // 아무것도 안 읽는 화면의 안전망
  }

  if (typeof U !== 'undefined') {           // util.js 의 U 는 const 라 window.U 로는 안 보인다
    U.on(onLoad);                    // 화면 스크립트보다 먼저 걸어야 첫 요청부터 센다
    U.toast = (msg, label, onClick) => toast(msg, { kind: 'info', key: 'u-toast', label, onClick });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount);
  else mount();
  window.UI = { skeleton, settle, toast, STALE_HOURS };
})();
