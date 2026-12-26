// 리포트 탭: data/digest/{작성일}.json — 그날 나온 증권사 종목 리포트를 종목별 카드로
//   네이버 수집분에 없는 @DOC_POOL 종목 리포트(src='pool')도 출처를 밝혀 함께 나온다 (제목은 텔레그램 글로)
// + '@DOC_POOL 자료' 보기: data/docpool/{올라온 날}.json — 텔레그램 @DOC_POOL 채널에 올라온 리포트 글의 제목 목록
//   (build_docpool.py. 이 데이터가 없으면 보기 버튼이 나오지 않는다)
(() => {
  const CAPS = { L: [10000, Infinity], M: [3000, 10000], S: [0, 3000] };
  const GROUPS = {
    all: ['전체', () => true],
    up: ['목표가 상향', r => r.g && r.pg && r.g > r.pg],
    dn: ['목표가 하향', r => r.g && r.pg && r.g < r.pg],
    op: ['의견 변경', r => !!r.pop],
  };
  const SORTS = {
    n: ['리포트 많은 순', s => s.r.length * 1e6 + (s.mc || 0) / 1e6],
    chg: ['목표가 변화 큰 순', s => Math.max(...s.r.map(r => (r.g && r.pg ? Math.abs(r.g / r.pg - 1) : 0)))],
    mc: ['시총 순', s => s.mc || 0],
  };
  const SHOW = 3;   // 카드에 처음 보일 리포트 수
  const SHOW_O = 6;   // @DOC_POOL 보기의 증권사 카드(산업·전략·시황)에 처음 보일 글 수
  // pd·pk·pb·pn: @DOC_POOL 보기의 올라온 날 · 종류 · 증권사 · '네이버에 없는 것만'
  // w: 업종(WICS). 옛 보기(날짜별 한눈에 = 날짜 선택과 같음, 주간 목표가 Top10 = 이익·컨센 '목표가' 보기)는 지웠다
  const DEFAULTS = { date: '', v: 'day', g: 'all', market: 'all', cap: 'all', sort: 'n', q: '', w: '', lone: '',
    pd: '', pk: 'all', pb: '', pn: '' };
  const VIEWS = [['day', '일별']];
  const TGT_LINK = '<a class="rp-tgtlink" href="growth.html?view=tgt">목표가 변경 순위는 이익·컨센 → 목표가 보기 ›</a>';
  let pool = null, poolData = null;   // data/docpool/dates.json (없으면 null) · 고른 날의 글 목록
  const $ = id => document.getElementById(id);
  const pg = U.page(DEFAULTS, (patch, typing) => (typing ? renderBody() : render()));
  const st = pg.state;
  let data = null;
  const open = new Set();   // '더 보기'를 연 종목

  const researchUrl = id => `https://m.stock.naver.com/research/company/${id}`;
  const tgUrl = id => `https://t.me/DOC_POOL/${id}`;
  const chgPct = r => (r.g && r.pg ? r.g / r.pg - 1 : null);
  // 목표 시총 = 목표가 × (시총 ÷ 현재가). 시총·현재가가 없으면 null
  const capOf = (g, s) => (g && s.mc && s.p ? g * s.mc / s.p : null);
  const mkName = mk => (mk === 'KOSPI' ? '코스피' : mk === 'KOSDAQ' ? '코스닥' : '');
  // 카드 머리 오른쪽: 시총 + 그날 등락률 (주가 대신)
  const capHead = s => `<div class="rp-px">${s.mc != null ? `<b>${U.eok(s.mc)}</b>` : ''}${s.ch != null ? `<span class="${U.cls(s.ch)}">${s.ch > 0 ? '+' : ''}${s.ch.toFixed(2)}%</span>` : ''}</div>`;
  // 상승여력 = 목표 시총 ÷ 시총 − 1 (= 목표가 ÷ 현재가 − 1), 계산식을 숫자로
  function upHtml(g, s) {
    if (!g || !s.p) return '';
    const up = g / s.p - 1, tc = capOf(g, s);
    return `<span class="rp-up">상승여력 <b class="${U.cls(up)}">${U.pct(up, 0)}</b>${tc != null ? ` <span class="muted">(${U.eok(tc)} ÷ ${U.eok(s.mc)})</span>` : ''}</span>`;
  }

  function filtered() {
    const q = st.q.trim().toLowerCase();
    const cap = CAPS[st.cap];
    const want = GROUPS[st.g][1];
    const out = data.stocks.map(s => ({ ...s, r: s.r.filter(want) }))
      .filter(s => s.r.length
        && (st.market === 'all' || s.mk === st.market)
        && (!st.w || s.w === st.w)
        && (!cap || (s.mc != null && s.mc >= cap[0] && s.mc < cap[1]))
        && (!st.lone || s.lone)
        && (!q || s.n.toLowerCase().includes(q) || s.c.includes(q)));
    const key = SORTS[st.sort][1];
    return out.sort((a, b) => key(b) - key(a));
  }

  function renderFilters() {
    const views = pg.seg('v', pool ? [...VIEWS, ['pool', '@DOC_POOL 자료', '텔레그램 @DOC_POOL 채널에 올라온 리포트 글 목록']] : VIEWS);
    if (st.v === 'pool') {
      const pd = poolDay();
      const nMore = ['pb', 'cap', 'pn'].filter(k => st[k] !== DEFAULTS[k]).length;
      $('filters').innerHTML = `<div class="frow">${views}
          <select data-sel="pd" aria-label="올라온 날">${pool.map(d => `<option value="${d}"${d === pd ? ' selected' : ''}>${U.dateLabel(d)} 올라온 글</option>`).join('')}</select>
          ${pg.seg('pk', [['all', '전체'], ['stock', '종목 리포트'], ['other', '산업·전략·시황']])}
          <input type="search" data-q="q" aria-label="종목명·제목 검색" placeholder="종목명·제목 검색" value="${U.esc(st.q)}" autocomplete="off"></div>
        ${U.more(`<div class="frow">
          <select data-sel="pb" aria-label="증권사"><option value="">증권사 전체</option>${(poolData ? poolData.brokers : []).map(([b, n]) => `<option value="${U.esc(b)}"${b === st.pb ? ' selected' : ''}>${U.esc(b)} ${n}</option>`).join('')}</select>
          ${pg.seg('cap', [['all', '시총 전체'], ['L', '1조 이상'], ['M', '3천억~1조'], ['S', '3천억 미만']])}
          ${pg.chk('pn', '네이버에 없는 것만', '같은 리포트가 네이버 증권 리서치 수집분에 없는 글만')}
        </div>`, nMore)}`;
      return;
    }
    // 업종: 그날 리포트가 나온 업종만 (리포트 수 순)
    const secs = {};
    for (const x of data.stocks) if (x.w) secs[x.w] = (secs[x.w] || 0) + x.r.length;
    if (st.w && !(st.w in secs)) secs[st.w] = 0;   // 다른 날로 옮겨도 고른 업종이 보이게
    const secOpts = Object.entries(secs).sort((p, q) => q[1] - p[1]);
    const nMore = ['sort', 'market', 'cap', 'w', 'lone'].filter(k => st[k] !== DEFAULTS[k]).length;
    $('filters').innerHTML = `
      <div class="frow">${pool ? views : ''}
        ${pg.seg('g', Object.entries(GROUPS).map(([k, [l]]) => [k, l]))}
        <input type="search" data-q="q" aria-label="종목명·코드 검색" placeholder="종목명·코드 검색" value="${U.esc(st.q)}" autocomplete="off">
        <button class="btn-copy" id="copy" title="보이는 리포트를 종목별 글로 복사">글로 복사</button>
      </div>
      ${U.more(`<div class="frow">
        ${pg.seg('sort', Object.entries(SORTS).map(([k, [l]]) => [k, l]))}
        <select data-sel="w" aria-label="업종"><option value="">업종 전체</option>${secOpts.map(([w, n]) => `<option value="${U.esc(w)}"${w === st.w ? ' selected' : ''}>${U.esc(w)} ${n}</option>`).join('')}</select>
        ${pg.chk('lone', '소외주 첫 리포트', '최근 90일 동안 리포트가 없던 종목')}
      </div>
      <div class="frow">
        ${pg.seg('market', [['all', '전체'], ['KOSPI', '코스피'], ['KOSDAQ', '코스닥']])}
        ${pg.seg('cap', [['all', '시총 전체'], ['L', '1조 이상'], ['M', '3천억~1조'], ['S', '3천억 미만']])}
      </div>`, nMore)}`;
  }

  function renderSummary(stocks) {
    const s = data.sum;
    const n = stocks.reduce((a, x) => a + x.r.length, 0);
    $('summary').innerHTML = `
      <div class="dt-sum-head">
        <div><h2>${DartFmt.md(data.date)} 신규 리포트 <span class="muted small">${s.n}건${s.pool ? ` (@DOC_POOL 전용 ${s.pool}건 포함)` : ''} · ${s.stocks}종목 · 증권사 ${s.brokers}곳 · 보이는 것 ${n}건</span></h2>
          <p class="muted small">${U.timeLabel(data.built)} 갱신 · 장중 10분마다</p></div>
        <div class="dt-kpis">
          <div><span>목표가 상향</span><b class="up">${s.up}</b></div>
          <div><span>목표가 하향</span><b class="down">${s.dn}</b></div>
          <div><span>유지</span><b>${s.keep}</b></div>
          <div><span>의견 변경</span><b>${s.opu + s.opd}</b></div>
          <div><span>소외주 첫 리포트</span><b>${s.lone}</b></div>
        </div>
      </div>
      <p class="small rp-tgtrow">${TGT_LINK}</p>`;
  }

  // 목표가 → 목표 시총. 직전 목표(같은 증권사)가 있으면 '직전 → 지금 (변화율)'
  function goalHtml(r, s) {
    if (!r.g) return '<span class="muted">목표가 없음</span>';
    const tc = capOf(r.g, s), c = chgPct(r);
    if (tc == null) return '';   // 시총·현재가가 없으면 상승여력만 (아래 줄)
    const tip = `목표가 ${U.price(r.g)}원 × (시총 ${U.eok(s.mc)} ÷ 현재가 ${U.price(s.p)}원) = 목표 시총 ${U.eok(tc)}${r.pg ? ` · 직전 목표가 ${U.price(r.pg)}원` : ''}`;
    const now = `<span class="muted">목표 시총</span> <b>${U.eok(tc)}</b>`;
    if (c == null) return `<span title="${tip}">${now}${r.same ? ' <span class="muted">유지</span>' : ''}</span>`;
    return `<span title="${tip}"><span class="muted">목표 시총 ${U.eok(capOf(r.pg, s))} →</span> <b>${U.eok(tc)}</b> <span class="pill-ch ${U.cls(c)}">${U.pct(c, 0)}</span></span>`;
  }

  // 제목·소제목을 먼저, 본문 요약은 접어 둔다
  function reportHtml(r, s) {
    const up = upHtml(r.g, s);
    const pool = r.src === 'pool';   // 네이버에 없어 @DOC_POOL에서 가져온 리포트 (본문 요약 없음)
    return `<div class="rp-rep">
      <div class="rp-meta"><b>${U.esc(r.b)}</b>
        ${r.op ? `<span class="pill${r.pop ? ' rp-opchg' : ''}">${r.pop ? `${U.esc(r.pop)} → ` : ''}${U.esc(r.op)}</span>` : ''}
        ${r.init ? '<span class="dt-tag up">첫 커버</span>' : ''}
        ${pool ? '<span class="dt-tag" title="네이버 증권 리서치 수집분에 없어 텔레그램 @DOC_POOL 채널에서 가져온 리포트입니다. 제목을 누르면 텔레그램 글이 열립니다">@DOC_POOL</span>' : ''}
        <span class="rp-goal">${goalHtml(r, s)}</span></div>
      <a class="rp-title" href="${pool ? tgUrl(r.id) : researchUrl(r.id)}" target="_blank" rel="noopener">${U.esc(r.t)}</a>
      ${r.h?.length ? `<ul class="rp-heads">${r.h.map(h => `<li>${U.num(h)}</li>`).join('')}</ul>` : ''}
      ${r.s ? `<details class="rp-sumd"><summary>요약</summary><p class="rp-sum">${U.num(r.s)}</p></details>` : ''}
      ${up || r.pdf || r.rd ? `<div class="rp-foot">${r.rd ? `<span class="muted small">작성 ${U.md(r.rd)}</span>` : ''}${up}
        ${r.pdf ? `<a class="muted small" href="${U.url(r.pdf)}" target="_blank" rel="noopener">PDF ↗</a>` : ''}</div>` : ''}
    </div>`;
  }

  function cardHtml(s) {
    const ups = s.r.filter(r => chgPct(r) > 0).length, dns = s.r.filter(r => chgPct(r) < 0).length;
    const all = open.has(s.c);
    return `<article class="rp-card" ${Stock.hintAttr(s)}>
      <header class="rp-head">
        <div class="rp-name">${Stock.link(s)}<small class="muted">${[mkName(s.mk), s.w].filter(Boolean).map(U.esc).join(' · ')}</small></div>
        ${capHead(s)}
      </header>
      <div class="rp-badges"><span class="chip">리포트 ${s.r.length}건</span>
        ${ups ? `<span class="dt-tag up">목표가 ↑${ups}</span>` : ''}${dns ? `<span class="dt-tag down">목표가 ↓${dns}</span>` : ''}
        ${s.lone ? '<span class="dt-tag">소외주 첫 리포트</span>' : ''}</div>
      ${(all ? s.r : s.r.slice(0, SHOW)).map(r => reportHtml(r, s)).join('')}
      ${s.r.length > SHOW ? `<button class="more rp-more" data-open="${s.c}">${all ? '접기' : `리포트 ${s.r.length - SHOW}건 더`}</button>` : ''}
    </article>`;
  }

  function renderBody() {
    if (st.v === 'pool') return renderPool();
    const stocks = filtered();
    renderSummary(stocks);
    $('deck').innerHTML = stocks.length ? stocks.map(cardHtml).join('') : '<p class="msg">조건에 맞는 리포트가 없습니다.</p>';
  }

  function renderFoot() {
    if (st.v === 'pool') {
      $('foot').innerHTML = `
        <p>텔레그램 @DOC_POOL 공개 채널 · 제목·증권사·의견·목표가만 (원문은 제목 → 텔레그램) · 네이버 ✓ = 같은 증권사·종목 리포트가 3일 안 네이버 수집분에도 있음 · 목표 시총 = 목표가 × (시총 ÷ 현재가)</p>`;
      return;
    }
    $('foot').innerHTML = `<p>네이버 증권 리서치(증권사 종목분석) + 네이버에 없는 @DOC_POOL 종목 리포트(출처 표시, 제목·증권사·의견·목표가만) · 목표가 변화 = 같은 증권사 직전 대비 · 목표 시총 = 목표가 × (시총 ÷ 현재가) · 소외주 첫 리포트 = 최근 90일 리포트 없던 종목</p>`;
  }

  function render() {
    if (st.v !== 'day') return renderOther();
    if (!data) return load(st.date);   // 다른 보기로 시작했다가 일별로 바꾼 경우
    $('date').hidden = false;
    renderFilters();
    renderBody();
    renderFoot();
  }

  // ---------- @DOC_POOL 보기 ----------
  async function renderOther() {
    $('date').hidden = true;
    try {
      if (st.v === 'pool') {
        if (!pool) { st.v = 'day'; pg.write(); return render(); }
        const next = await U.json(`data/docpool/${poolDay()}.json`);
        if (!poolData || next.date !== poolData.date) open.clear();   // 날을 바꾸면 '더 보기'는 접는다
        poolData = next;
      }
    } catch (e) {
      $('deck').innerHTML = `<p class="msg">불러오지 못했습니다. (${e.message})</p>`;
      return;
    }
    renderFilters();
    renderPool();
    renderFoot();
  }

  // ---------- @DOC_POOL 자료 ----------
  const poolDay = () => (pool.includes(st.pd) ? st.pd : pool[0]);

  function poolFiltered() {
    const q = st.q.trim().toLowerCase();
    const cap = CAPS[st.cap];
    const okR = r => (!st.pb || r.b === st.pb) && (!st.pn || !r.nv);
    const stocks = st.pk === 'other' ? [] : poolData.stocks
      .map(s => ({ ...s, r: s.r.filter(r => okR(r) && (!q || s.n.toLowerCase().includes(q) || s.c.includes(q) || r.ti.toLowerCase().includes(q))) }))
      .filter(s => s.r.length && (!cap || (s.mc != null && s.mc >= cap[0] && s.mc < cap[1])));
    // 시총 필터는 종목 리포트에만 뜻이 있어서, 고르면 종목 아닌 글은 숨긴다
    const others = st.pk === 'stock' || cap ? [] : poolData.others.filter(r => okR(r) && (!q || `${r.tp} ${r.ti}`.toLowerCase().includes(q)));
    return { stocks, others };
  }

  // s 가 있으면 종목 카드 안(증권사를 보여 줌), 없으면 증권사 카드 안(주제를 보여 줌)
  function poolRepHtml(r, s) {
    const up = s ? upHtml(r.g, s) : '';
    const tc = s ? capOf(r.g, s) : null;
    return `<div class="rp-rep">
      <div class="rp-meta"><span class="muted">${r.t}</span>
        ${s ? `<b>${U.esc(r.b || '증권사 미상')}</b>` : (r.tp ? `<span class="chip">${U.esc(r.tp)}</span>` : '')}
        ${r.op ? `<span class="pill">${U.esc(r.op)}</span>` : ''}
        ${r.nv ? `<a class="dt-tag" href="${researchUrl(r.nv)}" target="_blank" rel="noopener" title="같은 리포트가 네이버 증권 리서치 수집분에도 있습니다 (눌러서 네이버에서 보기)">네이버 ✓</a>` : ''}
        ${tc != null ? `<span class="rp-goal" title="목표가 ${U.price(r.g)}원 × (시총 ${U.eok(s.mc)} ÷ 현재가 ${U.price(s.p)}원)"><span class="muted">목표 시총</span> <b>${U.eok(tc)}</b></span>`
          : r.g && !s ? `<span class="rp-goal"><span class="muted">목표가</span> <b>${U.price(r.g)}</b></span>` : ''}</div>
      <a class="rp-title" href="${tgUrl(r.id)}" target="_blank" rel="noopener">${U.esc(r.ti || '(제목 없음)')}</a>
      ${up || r.rd ? `<div class="rp-foot">${r.rd ? `<span class="muted small">작성 ${U.md(r.rd)}</span>` : ''}${up}</div>` : ''}
    </div>`;
  }

  function poolStockCard(s) {
    const all = open.has(s.c);
    const only = s.r.filter(r => !r.nv).length;
    return `<article class="rp-card" ${Stock.hintAttr(s)}>
      <header class="rp-head">
        <div class="rp-name">${Stock.link(s)}<small class="muted">${[mkName(s.mk), s.w].filter(Boolean).map(U.esc).join(' · ')}</small></div>
        ${capHead(s)}
      </header>
      <div class="rp-badges"><span class="chip">리포트 ${s.r.length}건</span>${only ? `<span class="dt-tag up">네이버에 없음 ${only}</span>` : ''}</div>
      ${(all ? s.r : s.r.slice(0, SHOW)).map(r => poolRepHtml(r, s)).join('')}
      ${s.r.length > SHOW ? `<button class="more rp-more" data-open="${s.c}">${all ? '접기' : `리포트 ${s.r.length - SHOW}건 더`}</button>` : ''}
    </article>`;
  }

  function poolBrokerCard(b, rows) {
    const key = `o:${b}`, all = open.has(key);
    return `<article class="rp-card">
      <header class="rp-head"><div class="rp-name"><b class="rp-date">${U.esc(b || '증권사 미상')}</b>
        <small class="muted">산업·전략·시황 ${rows.length}건</small></div></header>
      ${(all ? rows : rows.slice(0, SHOW_O)).map(r => poolRepHtml(r)).join('')}
      ${rows.length > SHOW_O ? `<button class="more rp-more" data-open="${U.esc(key)}">${all ? '접기' : `${rows.length - SHOW_O}건 더`}</button>` : ''}
    </article>`;
  }

  function renderPool() {
    const s = poolData.sum;
    const { stocks, others } = poolFiltered();
    const shown = stocks.reduce((a, x) => a + x.r.length, 0) + others.length;
    $('summary').innerHTML = `<div class="dt-sum-head">
      <div><h2>${DartFmt.md(poolData.date)} @DOC_POOL 자료 <span class="muted small">${s.n}건 · 종목 리포트 ${s.stock}건(${s.stocks}종목) · 증권사 ${s.brokers}곳 · 보이는 것 ${shown}건</span></h2>
        <p class="muted small">${U.timeLabel(poolData.built)} 갱신 · 텔레그램 @DOC_POOL 채널에 이날 올라온 리포트 글의 제목 목록입니다. 제목을 누르면 텔레그램 글이 열립니다 · 하루 세 번 새 글을 받습니다</p></div>
      <div class="dt-kpis">
        <div><span>종목 리포트</span><b>${s.stock}</b></div>
        <div><span>네이버에도 있음</span><b>${s.nv}</b></div>
        <div><span>네이버에 없음</span><b class="up">${s.only}</b></div>
        <div><span>산업·전략·시황</span><b>${s.other}</b></div>
      </div></div>`;
    const byBroker = new Map();
    for (const r of others) byBroker.set(r.b, [...(byBroker.get(r.b) || []), r]);
    const cards = stocks.map(poolStockCard).concat([...byBroker].sort((a, b) => b[1].length - a[1].length).map(([b, rows]) => poolBrokerCard(b, rows)));
    $('deck').innerHTML = cards.length ? cards.join('') : '<p class="msg">조건에 맞는 글이 없습니다.</p>';
  }

  // 글로 복사: 종목별로 증권사 | 의견 | 목표가 | 제목 + 소제목
  function digest(stocks) {
    const s = data.sum;
    const out = [`[${DartFmt.md(data.date)} 신규 리포트 · ${s.n}건 / ${s.stocks}종목]`, `목표가 상향 ${s.up} · 하향 ${s.dn} · 유지 ${s.keep}`];
    for (const x of stocks) {
      out.push('', `■ ${x.n} (${x.mc != null ? DartFmt.eok(x.mc) : '시총 –'}) — ${x.r.length}건`);
      for (const r of x.r) {
        const c = chgPct(r);
        const goal = r.g ? (c != null ? `목표가 ${U.price(r.pg)} → ${U.price(r.g)} (${U.pct(c, 0)})` : `목표가 ${U.price(r.g)}${r.same ? ' 유지' : ''}`) : '목표가 없음';
        out.push(`- ${r.b}${r.src === 'pool' ? ' (@DOC_POOL)' : ''} | ${r.pop ? `${r.pop}→${r.op}` : r.op || '의견 없음'} | ${goal} | ${r.t}`);
        for (const h of r.h.slice(0, 2)) out.push(`  · ${h}`);
      }
    }
    return out.join('\n');
  }

  $('filters').addEventListener('click', async e => {
    const b = e.target.closest('#copy');
    if (!b) return;
    try {
      await navigator.clipboard.writeText(digest(filtered()));
      b.textContent = '복사됨 ✓';
      UI.toast('리포트 글을 복사했습니다', { key: 'copy' });
    } catch (err) {
      b.textContent = '복사 실패';
      UI.toast('복사하지 못했습니다 — 브라우저의 클립보드 권한을 확인하세요', { kind: 'error', key: 'copy' });
    }
    setTimeout(() => { b.textContent = '글로 복사'; }, 1600);
  });
  // 카드의 '리포트 N건 더'
  $('deck').addEventListener('click', e => {
    const m = e.target.closest('[data-open]');
    if (m) {
      open.has(m.dataset.open) ? open.delete(m.dataset.open) : open.add(m.dataset.open);
      renderBody();
    }
  });

  async function load(d) {
    try {
      data = await U.json(`data/digest/${d}.json`);
    } catch (e) {
      $('msg').hidden = false;
      $('msg').textContent = `${d} 리포트를 불러오지 못했습니다. (${e.message})`;
      return;
    }
    $('msg').hidden = true;
    open.clear();
    render();
  }

  pg.bind($('filters'));
  U.initTheme($('theme'));
  (async () => {
    try {      // @DOC_POOL 데이터가 있는 곳에서만 그 보기를 연다
      const ds = await U.json('data/docpool/dates.json');
      pool = ds.length ? ds : null;
    } catch (e) { pool = null; }
    if (st.v !== 'day' && (st.v !== 'pool' || !pool)) { st.v = 'day'; pg.write(); }   // 옛 주소(?v=dates·week) 포함
    try {
      // 같은 날 갱신(새 리포트·시세)은 펼친 '더 보기'를 그대로 두고 다시 그린다
      await U.dates('digest', pg, $('date'), load, async d => {
        if (st.v !== 'day') return;
        try { data = await U.json(`data/digest/${d}.json`); } catch (e) { return; }
        render();
      });
    } catch (e) {
      $('msg').textContent = '리포트 목록을 불러오지 못했습니다.';
      return;
    }
    if (st.v === 'day') load(st.date); else render();
    // @DOC_POOL 자료: 1분마다 새 날짜·새 글을 확인한다 (맥이 5분마다 받는다)
    U.live(() => (pool ? ['data/docpool/dates.json', `data/docpool/${poolDay()}.json`] : ['data/docpool/dates.json']), async () => {
      try { const ds = await U.json('data/docpool/dates.json'); pool = ds.length ? ds : null; } catch (e) { /* 그대로 */ }
      if (st.v !== 'day') renderOther();
    });
  })();
})();
