// 화면 상태 공통: 자리표시 · 자료 상태(정상/갱신 중/오류/오래됨) · 경고 띠와 '다시 받기' · 알림 · 붙는 머리. 2026-12-13
// 화면 코드는 고치지 않는다 — fetch 를 감싸 data/ 받기를 세고 기준 시각을 읽는다. 잠금 스크립트(lock.js)가 있으면 그 뒤에 부른다.
// script 태그로 부른다(src="js/state.js"). data-stale: 몇 시간 넘으면 '오래됨' · data-built: 자료를 안 받는 화면의 기준 시각
(() => {
  const me = document.currentScript;
  const STALE = Number(me?.dataset.stale) || 48;
  const LABEL = { ok: '정상', busy: '갱신 중', error: '오류', stale: '오래됨' };
  const DATA = /(^|\/)(data\/[^?#]*\.(json|enc|bin)|data\.json)(\?|#|$)/;
  const KEY = 'uik.retry';
  let built = null, pending = 0, seen = 0, settled = false, badge, banner, toasts, sk, idle = 0, cap = 0;
  const failed = new Set();

  const parse = t => {
    if (!t) return null;
    let s = String(t).trim().replace(' ', 'T').replace(/\s*KST$/, '');
    if (/^\d{4}-\d\d-\d\d$/.test(s)) s += 'T23:59';
    if (!/^\d{4}-\d\d-\d\dT/.test(s)) return null;
    if (!/[zZ]|[+-]\d\d:?\d\d$/.test(s)) s += '+09:00';
    const d = new Date(s);
    return isNaN(d) ? null : d;
  };
  const note = t => { const d = parse(t); if (d && (!built || d > built)) { built = d; paint(); } };
  const when = d => new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }).format(d);

  // ---------- 받기 세기 ----------
  const orig = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const url = typeof input === 'string' ? input : input?.url || String(input);
    if (!DATA.test(url) || /lock\.json/.test(url)) return orig(input, init);
    const path = url.split('?')[0];
    pending++; seen++; clearTimeout(idle); paint(); showSkeleton();
    try {
      const r = await orig(input, init);
      if (r.ok) {
        failed.delete(path);
        if (/\.json(\?|#|$)/.test(url)) r.clone().json().then(j => note(j && (j.built || j.updated_at || j.updated || j.generated || j.generated_at || j.asof))).catch(() => {});
      } else if (r.status !== 404) failed.add(path);       // 404 = 그 자료가 없는 것
      return r;
    } catch (e) { failed.add(path); throw e; }
    finally {
      if (--pending === 0) idle = setTimeout(() => { settled = true; hideSkeleton(); report(); paint(); }, 500);
      paint();
    }
  };

  // ---------- 자리표시 ----------
  const bar = (w, h) => `<i style="width:${w};height:${h}px"></i>`;
  function showSkeleton() {
    if (sk || settled || !document.body || document.querySelector('input[type=password]')) return;
    const main = document.querySelector('main') || document.body;
    sk = document.createElement('div');
    sk.className = 'uik-sk';
    sk.setAttribute('aria-busy', 'true');
    sk.setAttribute('aria-label', '불러오는 중');
    sk.innerHTML = `<div>${bar('180px', 18)}${bar('72%', 12)}${[92, 78, 64, 85].map(w => bar(w + '%', 13)).join('')}</div>
      <div class="tbl">${Array.from({ length: 30 }, (_, i) => bar(i % 5 ? '62%' : '88%', 13)).join('')}</div>`;
    if (main === document.body) { const h = document.querySelector('header'); h ? h.after(sk) : main.prepend(sk); } else main.prepend(sk);
    cap = setTimeout(hideSkeleton, 12000);               // 끝내 안 오면 띠가 대신 알린다
  }
  function hideSkeleton() { clearTimeout(cap); sk?.remove(); sk = null; }

  // ---------- 상태 표시 + 띠 ----------
  let painted = '';
  function paint() {
    if (!badge) return;
    const old = built && (Date.now() - built.getTime()) / 36e5 > STALE;
    const s = failed.size ? 'error' : pending && !settled ? 'busy' : old ? 'stale' : 'ok';
    if (badge.dataset.state !== s) { badge.dataset.state = s; badge.innerHTML = `<i aria-hidden="true"></i>${LABEL[s]}`; }
    badge.title = built ? `자료 ${when(built)} 기준 · ${STALE}시간 넘으면 '오래됨'` : '';
    badge.hidden = !built && !seen;                       // 아는 것이 없으면 '정상'이라고 하지 않는다
    if (s === 'busy') return;
    if (s === 'ok') { banner.hidden = true; banner.textContent = ''; painted = ''; return; }
    const text = s === 'stale' ? `마지막 갱신이 ${when(built)} 입니다. ${STALE}시간 넘게 새 자료가 없습니다.`
      : `자료 ${failed.size}개를 받지 못했습니다.${built ? ` 화면에 남은 숫자는 ${when(built)} 기준일 수 있습니다.` : ''}`;
    if (painted !== s + text) {
      painted = s + text;
      banner.dataset.state = s;
      banner.innerHTML = `<span><b>${LABEL[s]}</b> ${text}</span><button type="button">다시 받기</button>`;
      banner.querySelector('button').onclick = () => { try { sessionStorage.setItem(KEY, location.pathname); } catch (e) {} location.reload(); };
    }
    banner.hidden = false;
  }

  // ---------- 알림 ----------
  function toast(msg, kind = 'ok') {
    if (!toasts) return;
    const el = document.createElement('div');
    el.className = 'uik-toast';
    el.dataset.kind = kind;
    el.innerHTML = `<span><b>${{ ok: '완료', error: '실패', info: '알림' }[kind]}</b> </span><button type="button" aria-label="알림 닫기">×</button>`;
    el.firstChild.append(msg);
    el.querySelector('button').onclick = () => el.remove();
    toasts.replaceChildren(el);
    if (kind !== 'error') setTimeout(() => el.remove(), 3500);
  }
  function report() {                                     // '다시 받기'로 새로 고친 뒤 결과를 알린다
    let k = null;
    try { k = sessionStorage.getItem(KEY); if (k === location.pathname) sessionStorage.removeItem(KEY); } catch (e) {}
    if (k !== location.pathname) return;
    if (failed.size) toast('다시 받지 못했습니다. 연결을 확인하고 한 번 더 눌러 주세요.', 'error');
    else toast(`다시 받았습니다${built ? ` — 자료 ${when(built)} 기준` : ''}`);
  }

  function mount() {
    toasts = document.createElement('div');
    toasts.className = 'uik-toasts';
    toasts.setAttribute('aria-live', 'polite');
    document.body.append(toasts);
    badge = document.createElement('span');
    badge.className = 'uik-status';
    badge.setAttribute('role', 'status');
    badge.hidden = true;
    banner = document.createElement('div');
    banner.className = 'uik-banner';
    banner.setAttribute('role', 'alert');
    banner.hidden = true;
    const place = () => {
      const head = document.querySelector('header'), main = document.querySelector('main') || document.body;
      if (head) head.classList.add('uik-head');
      const brand = document.querySelector('header .brand, header h1, .brand');
      if (brand) brand.append(badge); else if (head) head.append(badge); else main.prepend(badge);
      if (main === document.body) { head ? head.after(banner) : main.prepend(banner); } else main.prepend(banner);
      paint();
    };
    place();
    // 머리를 스크립트가 만드는 화면: 머리가 생기면 다시 붙인다
    if (!document.querySelector('header')) {
      const mo = new MutationObserver(() => { if (document.querySelector('header')) { mo.disconnect(); place(); } });
      mo.observe(document.body, { childList: true, subtree: true });
    }
    note(me?.dataset.built);
    if (pending) showSkeleton();
    setTimeout(() => { if (!pending) { settled = true; hideSkeleton(); report(); paint(); } }, 2500);
    setInterval(paint, 5 * 60000);
  }
  window.UIKit = { built: note, toast };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount); else mount();
})();
