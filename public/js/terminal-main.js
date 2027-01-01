// 종목 터미널: 패널을 묶는다. 패널마다 따로 읽고 따로 실패한다 — 한 파일이 404 거나 늦어도 나머지는 그대로 보인다
(() => {
  const $ = id => document.getElementById(id);
  const root = $('term'), LAYOUT = 'term.layout', SLOW_MS = 6000;
  const body = k => root.querySelector(`[data-panel="${k}"] .t-body`);
  let names = null, ticks = 0, bar = null, fromStorage = {};
  try { fromStorage = JSON.parse(localStorage.getItem(LAYOUT)) || {}; } catch (e) { /* 기본 배치 */ }
  const folded = new Set(Array.isArray(fromStorage.folded) ? fromStorage.folded : []);

  // ---------- 패널 하나 읽어 그리기: 읽는 중 → (늦으면 지연) → 값 | 오류 ----------
  async function run(k, sel, load, paint, quiet) {
    const el = body(k), box = el.closest('.t-panel');
    if (!quiet) { el.innerHTML = '<p class="muted small t-empty">불러오는 중…</p>'; box.dataset.state = 'busy'; }
    const slow = quiet ? 0 : setTimeout(() => {
      if (TState.live(sel)) { box.dataset.state = 'late'; el.innerHTML = '<p class="small t-empty">응답이 늦어지고 있습니다. 도착하면 바로 표시합니다.</p>'; }
    }, SLOW_MS);
    try {
      const x = await load();
      if (!TState.live(sel)) return;
      await paint(el, x);
      box.dataset.state = 'ok';
    } catch (e) {
      if (!TState.live(sel) || quiet) return;
      box.dataset.state = 'error';
      el.innerHTML = '<p class="small t-err">자료를 받지 못했습니다. <button type="button" class="t-btn" data-retry>다시 받기</button></p>';
    } finally { clearTimeout(slow); }
  }

  const known = c => !names || names.has(c);
  // 가격은 여러 패널이 쓰므로 한 번만 만든다
  async function priceOf(sel) {
    const [ch, k, q] = await Promise.all([TData.chart(sel.code), TData.capK(sel.code), sel.asof ? null : TData.quote(sel.code)]);
    const chart = TData.cutChart(ch, sel.asof);
    return { chart, capK: k, px: TData.price(chart, q, sel.asof, k), days: ch?.d || [] };
  }

  function show(sel, quiet = false) {
    root.querySelectorAll('.t-tabs [role="tab"]').forEach(b => { b.disabled = !sel.code; });
    run('watch', sel, async () => null, el => TWatch.watch(el, sel), quiet);
    run('signals', sel, async () => null, el => TWatch.signals(el, sel, names), quiet);
    if (!sel.code || !known(sel.code)) {
      const msg = sel.code ? `<b>${U.esc(sel.code)}</b> 는 이 사이트에 없는 종목입니다. 국내 보통주만 다룹니다 (ETF·우선주 제외).` : '종목을 골라 주세요. 위쪽 검색(/)이나 왼쪽 목록에서 고를 수 있습니다.';
      bar = null;
      $('t-bar').innerHTML = `<p class="t-guide">${msg}</p>`;
      for (const k of ['chart', 'fund', 'flow', 'events']) { body(k).innerHTML = '<p class="muted small t-empty">종목을 고르면 표시합니다.</p>'; body(k).closest('.t-panel').dataset.state = 'ok'; }
      document.title = "터미널 · Beom's Dashboard";
      return;
    }
    const price = priceOf(sel), soft = price.catch(() => ({ px: null }));   // 가격이 없어도 실적·수급은 보인다
    if (!quiet) paintBar(sel, null);
    price.then(p => { if (TState.live(sel)) paintBar(sel, p); }, () => { if (TState.live(sel) && !quiet) paintBar(sel, { failed: true }); });
    const st = () => TData.stock(sel.code);
    run('chart', sel, () => Promise.all([price, st().catch(() => null)]), (el, [p, s]) => TChart.render(el, { sel, ...p, flow: s?.flow }), quiet);
    run('fund', sel, () => Promise.all([TData.growth(sel.asof), st(), TData.fund(sel.code).catch(() => null), soft]),
      (el, [growth, s, fund, p]) => { el.innerHTML = TFund.html({ sel, growth, reports: s?.reports, fund, px: p.px }); }, quiet);
    run('flow', sel, () => Promise.all([TData.flow(sel.asof), soft]), (el, [flow, p]) => { el.innerHTML = TFlow.html({ sel, flow, px: p.px }); }, quiet);
    run('events', sel, async () => {
      const [d, s] = await Promise.allSettled([TData.dart(sel.code), st()]);
      if (d.status === 'rejected' && s.status === 'rejected') throw d.reason;
      return { dart: d.value, reports: s.value?.reports, err: d.status === 'rejected' ? '공시' : s.status === 'rejected' ? '리포트' : '' };
    }, (el, x) => TEvents.render(el, { sel, ...x }), quiet);
  }

  // ---------- 위쪽 줄: 종목명 · 가격 · 기준일 ----------
  function priceState(px, asof) {
    if (asof) return `${U.dateLabel(px.day)} 종가`;
    const hm = px.t?.slice(11, 16);
    if (px.t && U.marketHours()) return U.minsAgo(px.t) > 20 ? `<b class="t-err">갱신 지연</b> 마지막 ${hm}` : `장중 ${hm} 수신`;
    if (px.t) return `${U.dateLabel(px.day)} 장중 ${hm} 시세 (종가 반영 전)`;
    return `${U.dateLabel(px.day)} 종가${U.marketHours() && px.day < TState.today() ? ' · 오늘 시세 없음(휴장이거나 갱신 전)' : ''}`;
  }
  function paintBar(sel, p) {
    const info = names?.get(sel.code), on = Stock.watchList().some(w => w.c === sel.code), px = p?.px;
    bar = { sel, p };
    const days = (p?.days || []).map(TData.dash), cur = px?.day;
    const i = days.indexOf(cur), prev = i > 0 ? days[i - 1] : null, next = sel.asof && i >= 0 && i < days.length - 1 ? days[i + 1] : null;
    const val = px?.p == null ? (p ? `<span class="muted">${p.failed ? '가격을 받지 못했습니다' : '가격 없음'}</span>` : '<span class="muted">…</span>')
      : `<b>${U.price(px.p)}</b><span class="${U.cls(px.ch)}">${px.ch == null ? '' : `${px.ch > 0 ? '+' : ''}${px.ch.toFixed(2)}%`}</span>
        <small class="muted">${px.mc ? `시총 ${U.eok(px.mc)}${sel.asof ? '(환산)' : ''} · ` : ''}${priceState(px, sel.asof)}</small>`;
    const focus = document.activeElement?.closest?.('#t-bar') ? document.activeElement.id : '';
    $('t-bar').innerHTML = `<button type="button" id="t-drawer" class="t-btn t-only-m" aria-expanded="${root.classList.contains('open')}" aria-controls="t-left">관심·신호</button>
      <div class="t-name"><h1>${U.esc(info?.n || sel.code)}</h1><small class="muted">${sel.code}${info ? ` · ${info.mk === 'KOSPI' ? '코스피' : '코스닥'}` : ''}</small>
        <button type="button" id="t-star" class="icon-btn${on ? ' on' : ''}" aria-pressed="${on}" aria-label="관심종목">${on ? '★' : '☆'}</button></div>
      <div class="t-price">${val}</div>
      <div class="t-date"><button type="button" id="t-prev" class="t-btn" aria-label="이전 거래일"${prev ? ` data-asof="${prev}"` : ' disabled'}>‹</button>
        <label><span class="t-sr">기준일</span><input type="date" id="t-asof" max="${TState.today()}" value="${sel.asof || cur || ''}"></label>
        <button type="button" id="t-next" class="t-btn" aria-label="다음 거래일"${next ? ` data-asof="${next}"` : ' disabled'}>›</button>
        <button type="button" id="t-latest" class="t-btn${sel.asof ? '' : ' on'}" aria-pressed="${!sel.asof}">최신</button></div>
      <button type="button" id="t-reset" class="t-btn" title="패널 접기·차트 설정을 처음으로 (관심종목은 그대로)">배치 초기화</button>`;
    if (focus) $(focus)?.focus();
    root.classList.toggle('past', !!sel.asof);
    document.title = `${info?.n || sel.code} · 터미널`;
  }
  $('t-bar').addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.asof) TState.select({ asof: b.dataset.asof });
    else if (b.id === 't-latest') TState.select({ asof: null });
    else if (b.id === 't-star') {
      const c = TState.get().code, n = names?.get(c);
      const has = () => Stock.watchList().some(w => w.c === c), before = has();
      Stock.toggleWatch({ c, n: n?.n || c, mk: n?.mk });
      if (before === has()) U.toast('이 브라우저가 저장을 막아 관심종목을 바꾸지 못했습니다');
    } else if (b.id === 't-drawer') drawer(!root.classList.contains('open'));
    else if (b.id === 't-reset') reset();
  });
  $('t-bar').addEventListener('change', e => { if (e.target.id === 't-asof' && e.target.value) TState.select({ asof: e.target.value }); });

  // ---------- 패널 접기 · 크게 보기 · 탭 · 서랍 ----------
  let big = null;
  function save() { try { localStorage.setItem(LAYOUT, JSON.stringify({ v: 1, folded: [...folded] })); } catch (e) { /* 이번만 */ } }
  function paintFold() {
    root.querySelectorAll('.t-panel').forEach(p => {
      const off = folded.has(p.dataset.panel), b = p.querySelector('[data-fold-panel]');
      p.classList.toggle('folded', off);
      b.setAttribute('aria-expanded', !off);
      b.textContent = off ? '펼치기' : '접기';
    });
  }
  function enlarge(p) {
    const was = big;
    if (was) { was.classList.remove('big'); was.querySelector('[data-big]').textContent = '크게'; if (was.dataset.panel === 'chart') TChart.setTall(false); }
    big = was === p ? null : p;
    document.body.classList.toggle('t-lock', !!big);
    if (big) { folded.delete(big.dataset.panel); paintFold(); big.classList.add('big'); big.querySelector('[data-big]').textContent = '닫기'; if (big.dataset.panel === 'chart') TChart.setTall(true); }
    (big || was)?.querySelector('[data-big]').focus();
  }
  function drawer(v) {
    root.classList.toggle('open', v);
    $('t-drawer')?.setAttribute('aria-expanded', v);
    if (v) root.querySelector('#t-left button')?.focus();
  }
  function reset() {
    if (big) enlarge(big);
    folded.clear();
    try { localStorage.removeItem(LAYOUT); } catch (e) { /* 없음 */ }
    paintFold();
    TChart.reset();
    tab('chart');
  }
  const mid = matchMedia('(min-width: 768px) and (max-width: 1023px)');
  function tab(k) {
    if (mid.matches && k === 'chart') k = 'fund';     // 태블릿은 차트가 늘 보이므로 분석 탭만 고른다
    root.dataset.tab = k;
    root.querySelectorAll('.t-tabs [role="tab"]').forEach(b => { const on = b.dataset.t === k; b.setAttribute('aria-selected', on); b.tabIndex = on ? 0 : -1; });
  }
  mid.addEventListener('change', () => tab(mid.matches ? root.dataset.tab : 'chart'));
  root.addEventListener('click', e => {
    const t = e.target, f = t.closest('[data-fold-panel]'), g = t.closest('[data-big]'), pick = t.closest('[data-pick]'), tb = t.closest('[data-t]');
    if (f) { const k = f.closest('.t-panel').dataset.panel; if (big) enlarge(big); folded.has(k) ? folded.delete(k) : folded.add(k); save(); paintFold(); }
    else if (g) enlarge(g.closest('.t-panel'));
    else if (pick) { drawer(false); TState.select({ code: pick.dataset.pick }); }
    else if (tb) tab(tb.dataset.t);
    else if (t.closest('[data-retry]')) show(TState.get());
    else if (t.id === 't-scrim') drawer(false);
  });
  root.querySelector('.t-tabs').addEventListener('keydown', e => {
    if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
    const bs = [...e.currentTarget.querySelectorAll('[role="tab"]')].filter(b => b.offsetParent), i = bs.indexOf(document.activeElement);
    const b = bs[(i + (e.key === 'ArrowRight' ? 1 : bs.length - 1)) % bs.length];
    tab(b.dataset.t);
    b.focus();
  });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    if (big) enlarge(big);
    else if (root.classList.contains('open')) { drawer(false); $('t-drawer')?.focus(); }
  });

  // ---------- 시작 ----------
  Stock.onPick((c) => { drawer(false); TState.select({ code: c }); });      // 머리 검색은 상세 패널 대신 여기 종목을 바꾼다
  U.initTheme($('theme'));
  paintFold();
  tab('chart');
  TWatch.bind(() => {
    const sel = TState.get();
    run('watch', sel, async () => null, el => TWatch.watch(el, sel), true);
    if (bar) paintBar(bar.sel, bar.p);
  });
  // 최신을 볼 때만 1분마다 확인 (화면이 가려지면 U.live 가 쉰다). 타이머는 이것 하나뿐이고 종목을 바꿔도 늘지 않는다
  const loaded = [];
  U.on((ev, url) => { if (ev === 'ok' && !loaded.includes(url)) loaded.push(url); });
  U.live(() => {
    const s = TState.get();
    if (!s.code || s.asof) return [];
    const mine = [`data/stocks/${s.code}.json`, `data/chart/${s.code}.json`, `data/dart/s/${s.code}.json`, 'data/flow/dates.json', 'data/growth/dates.json', 'data/high/dates.json'];
    if (++ticks % 5 === 0) mine.push(...['growth', 'flow', 'high'].map(f => loaded.filter(u => u.startsWith(`data/${f}/20`)).sort().pop()).filter(Boolean));
    return mine.filter(u => loaded.includes(u));
  }, () => { const s = TState.get(); if (s.code && !s.asof && !document.querySelector('.t-plot .pl-cross[visibility="visible"]')) show(s, true); });

  (async () => {
    try { names = await TData.loadNames(); } catch (e) { names = null; U.toast('종목 목록을 받지 못해 이름 없이 엽니다'); }
    TState.on(sel => show(sel));
    const p = TState.start(Stock.watchList());
    if (p.bad) U.toast(p.bad);
  })();
})();
