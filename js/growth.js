// 이익·컨센 탭 (2026-12-10 이익 성장 + 컨센 리비전 합침)
// - 이익 성장·추정치 리비전: data/growth/{기준일}.json → 필터·정렬·합계·종목 목록
// - 목표가: data/reports/recent.json (최근 30일 리포트, 같은 증권사 직전 목표가와 비교)
(() => {
  const BUCKETS = [
    ['turnaround', '흑자전환'], ['g100', '100% 이상'], ['g50', '50~100%'],
    ['g0', '0~50%'], ['decline', '감익'], ['loss', '적자 지속'],
  ];
  const METRICS = { op: ['영업이익', 'POR'], ni: ['순이익', 'PER'], revenue: ['매출', 'PSR'], eps: ['EPS', 'PER'] };
  const REV_PERIODS = { w1: '1주', m1: '1개월', m3: '3개월' };
  const CAPS = { L: [10000, Infinity], M: [3000, 10000], S: [0, 3000] };   // 억
  const MARKETS = { KOSPI: '코스피', KOSDAQ: '코스닥' };
  const DEFAULTS = {
    date: '', period: 'y0', metric: 'op', sort: 'g', dir: '', market: 'all', cap: 'all', sector: '', bucket: '', q: '',
    nolb: '', st: '', rp: 'm1', rv: '', view: '', tdir: 'up', tdays: '7',
  };
  const PAGE = 40;           // 목록: 시장별 처음 보이는 수
  const PAGE_T = 100;        // 표: 처음 보이는 행 수
  const STREAK_MIN = 3;      // 연속 증익 배지: 화면 5개 연도 중 3년 이상
  const FLAT = 0.001;        // 리비전: ±0.1% 미만은 변화 없음

  const $ = id => document.getElementById(id);
  let state = readState();
  let dates = [];
  let data = null;
  let reports = null;
  let ratios;                // data/ratios.json — 재무비율 보기를 처음 고를 때 받는다 (undefined: 아직, null: 실패)
  let shown = {};

  // ---------- 상태 ↔ URL ----------
  function readState() {
    const p = new URLSearchParams(location.search);
    const s = { ...DEFAULTS };
    for (const k in s) if (p.has(k)) s[k] = p.get(k);
    // 옛 주소: ?up=1(상향만) → 리비전 상향, ?sort=m3 → 3개월 리비전 순
    if (p.get('up') && !p.has('rv')) s.rv = 'up';
    if (s.sort === 'm3') Object.assign(s, { sort: 'rev', rp: 'm3' });
    return s;
  }

  function writeState() {
    const p = new URLSearchParams();
    for (const k in state) {
      if (state[k] === DEFAULTS[k] || (k === 'date' && state.date === dates[0])) continue;
      p.set(k, state[k]);
    }
    const qs = p.toString();
    history.replaceState(null, '', qs ? `?${qs}` : location.pathname);
  }

  function set(patch) {
    Object.assign(state, patch);
    shown = {};
    writeState();
    render();
  }

  const isTgt = () => state.view === 'tgt';
  const isFin = () => state.view === 'fin';
  const finOf = s => ratios?.rows?.[s.c];

  // ---------- 계산 ----------
  // 현재 기간·지표의 계산값 (없으면 undefined)
  const pick = s => s.k[state.period]?.[state.metric];
  // 도착 연도(내년 또는 내후년) 추정치의 선택 기간 리비전
  const rev = s => pick(s)?.[state.rp];
  const isEps = () => state.metric === 'eps';
  const fmtVal = (v, signed) => (isEps() ? U.won(v, signed) : U.eok(v, signed));
  const streakYears = s => s.st[state.metric]?.years ?? 0;
  const fy2 = fy => String(fy).slice(2);
  const baseFy = () => data.fy0 + (state.period === 'y1' ? 1 : 0);   // 헤더 표기용 출발 연도
  const nextFy = () => baseFy() + 1;
  const RP = () => REV_PERIODS[state.rp];
  // 변화율에서 이전 값 되돌리기 (이전 값이 양수일 때만 정확)
  const prevOf = (now, r) => (now != null && r != null && r > -1 ? now / (1 + r) : null);

  // 올해·내년·내후년 추정치의 리비전 (선택 기간). 도착 연도 말고 나머지 두 해를 줄에 붙인다.
  function yearRevs(s) {
    const y0 = s.k.y0?.[state.metric], y1 = s.k.y1?.[state.metric];
    const rp = state.rp, brp = `b${rp}`;
    return [
      [s.fy0, y0?.[brp]], [s.fy0 + 1, y0?.[rp] ?? y1?.[brp]], [s.fy0 + 2, y1?.[rp]],
    ];
  }

  // skip: 이 화면 요소에는 적용하지 않을 필터 (예: 요약 카운트는 구간·리비전 필터 무시)
  function filtered(skip = []) {
    const q = state.q.trim().toLowerCase();
    const cap = CAPS[state.cap];
    return data.stocks.filter(s => {
      const v = pick(s);
      if (!v) return false;
      if (state.market !== 'all' && s.mk !== state.market) return false;
      if (cap && (s.mc < cap[0] || s.mc >= cap[1])) return false;
      if (state.nolb && v.lb) return false;
      if (state.st && !(streakYears(s) >= STREAK_MIN)) return false;
      if (!skip.includes('rv') && state.rv) {
        const r = v[state.rp];
        if (r == null || (state.rv === 'up' ? r < FLAT : r > -FLAT)) return false;
      }
      if (!skip.includes('sector') && state.sector && s.w !== state.sector) return false;
      if (!skip.includes('q') && q && !s.n.toLowerCase().includes(q) && !s.c.includes(q)) return false;
      if (!skip.includes('bucket') && state.bucket && v.k !== state.bucket) return false;
      return true;
    });
  }

  // 합계 성장률 = Σ내년 / Σ올해 − 1. EPS는 더할 수 없어서 중앙값.
  function aggregate(list) {
    if (isEps()) {
      const gs = list.map(s => pick(s).g).filter(g => g != null).sort((a, b) => a - b);
      if (!gs.length) return { g: null };
      const m = gs.length >> 1;
      return { g: gs.length % 2 ? gs[m] : (gs[m - 1] + gs[m]) / 2 };
    }
    let b = 0, n = 0;
    for (const s of list) { const v = pick(s); b += v.b; n += v.n; }
    return { b, n, g: b > 0 ? (n - b) / b : null };
  }

  // 리비전 폭: 상향·하향·변화 없음 종목 수 + 도착 연도 추정치 합계 변화 (이전 값이 적자면 합계에서 뺌)
  function breadth(list) {
    let up = 0, dn = 0, m = 0, now = 0, prev = 0;
    for (const s of list) {
      const v = pick(s), r = v[state.rp];
      if (r == null) continue;
      m++;
      if (r >= FLAT) up++; else if (r <= -FLAT) dn++;
      const p = prevOf(v.n, r);
      if (!isEps() && v.n > 0 && p > 0) { now += v.n; prev += p; }
    }
    return { up, dn, flat: m - up - dn, m, g: prev > 0 ? now / prev - 1 : null, now, prev };
  }

  // ---------- 정렬 ----------
  // 각 키의 기본 방향(desc=큰 값 먼저)이 있고, dir='r'이면 뒤집는다. 값 없는 종목은 방향과 상관없이 맨 뒤.
  const reversed = () => state.dir === 'r';
  const byKey = (f, desc) => (a, b) => {
    const x = f(a), y = f(b);
    if (x == null) return y == null ? 0 : 1;
    if (y == null) return -1;
    return (typeof desc === 'function' ? desc() : desc) !== reversed() ? y - x : x - y;
  };
  // 성장률 순: 흑자전환 → 성장률 높은 순 → 기저(출발값이 작아 성장률 과장) → 적자 지속.
  // 흑자전환·적자는 성장률이 정의 안 돼서 증가액 순.
  const group = v => (v.k === 'turnaround' ? 0 : v.k === 'loss' ? 3 : v.lb ? 2 : 1);
  const growthCmp = (a, b) => {
    const x = pick(a), y = pick(b);
    return (group(x) - group(y))
      || (x.g != null && y.g != null ? y.g - x.g : (y.n - y.b) - (x.n - x.b));
  };
  // 리비전 순: 하향만 보고 있으면 많이 내려간 순이 기본
  const revDesc = () => state.rv !== 'dn';
  const SORTS = {
    g: (a, b) => (reversed() ? growthCmp(b, a) : growthCmp(a, b)),
    por: byKey(s => pick(s).mn, false),
    // 내년 배수 ÷ 성장률(%) — PEG처럼 낮을수록 성장 대비 싸다. 역성장·적자는 뒤로.
    peg: byKey(s => { const v = pick(s); return v.g > 0 && v.mn != null ? v.mn / (v.g * 100) : null; }, false),
    rev: byKey(rev, revDesc),
    delta: byKey(s => { const v = pick(s); return v.n - v.b; }, true),
    mc: byKey(s => s.mc, true),
    ch: byKey(s => s.ch, true),
    st: byKey(s => streakYears(s) || null, true),
    name: (a, b) => (reversed() ? -1 : 1) * a.n.localeCompare(b.n, 'ko'),
  };
  const finCol = key => key.startsWith('f_') && Ratios.COLS.find(c => c.k === key.slice(2));
  // 표의 열: g_revenue / g_op / g_ni (다른 지표 성장률), r_w1 / r_m1 / r_m3 (기간별 리비전)
  function sorter(key) {
    if (SORTS[key]) return SORTS[key];
    if (finCol(key)) return byKey(s => finOf(s)?.m[key.slice(2)], finCol(key).good);
    if (key.startsWith('g_') && METRICS[key.slice(2)]) return byKey(s => s.k[state.period]?.[key.slice(2)]?.g, true);
    if (key.startsWith('r_') && REV_PERIODS[key.slice(2)]) return byKey(s => pick(s)[key.slice(2)], true);
    return SORTS.g;
  }
  const DESC = key => (key === 'rev' ? revDesc() : finCol(key) ? finCol(key).good : ['g', 'delta', 'mc', 'ch', 'st'].includes(key) || /^[gr]_/.test(key));

  function sortLabel() {
    const mult = METRICS[state.metric][1];
    const labels = {
      g: '성장률 순', por: `${mult} 낮은 순`, peg: `성장률+${mult} 순`, rev: `${RP()} 리비전 ${revDesc() ? '상향' : '하향'} 큰 순`,
      delta: '증가액 순', mc: '시총 순', ch: '등락률 순', st: '연속 증익 순', name: '이름 순',
    };
    const k = state.sort;
    const label = labels[k]
      || (finCol(k) ? `${finCol(k).label} ${finCol(k).good ? '높은' : '낮은'} 순` : '')
      || (k.startsWith('g_') ? `${METRICS[k.slice(2)]?.[0] ?? ''} 성장률 순`
        : k.startsWith('r_') ? `${REV_PERIODS[k.slice(2)] ?? ''} 리비전 순` : '성장률 순');
    return label + (reversed() ? ' (역순)' : '');
  }

  // ---------- 필터 ----------
  function seg(key, opts) {
    return `<div class="seg" role="group">${opts.map(([val, label, title]) =>
      `<button data-k="${key}" data-v="${val}" class="${state[key] === val ? 'on' : ''}"${title ? ` title="${title}"` : ''}>${label}</button>`).join('')}</div>`;
  }

  function chk(key, label, title) {
    return `<label class="chk${state[key] ? ' on' : ''}" title="${title}"><input type="checkbox" data-chk="${key}"${state[key] ? ' checked' : ''}> ${label}</label>`;
  }

  const marketSeg = () => seg('market', [['all', '전체'], ['KOSPI', '코스피'], ['KOSDAQ', '코스닥']]);
  const capSeg = () => seg('cap', [['all', '시총 전체'], ['L', '1조 이상'], ['M', '3천억~1조'], ['S', '3천억 미만']]);
  const qBox = () => `<input id="q" type="search" aria-label="종목명·코드 검색" placeholder="종목명·코드 검색" value="${U.esc(state.q)}" autocomplete="off">`;

  function renderFilters() {
    $('view').innerHTML = seg('view', [['', '목록'], ['compact', '간단히', '연도별 실적 줄 숨기기'],
      ['table', '표', '한 줄에 한 종목, 열 제목으로 정렬'], ['fin', '재무비율', 'ROE·영업이익률·부채비율·유동비율·EPS·현금회전일수 (DART)'], ['tgt', '목표가', '최근 리포트의 목표가 변경']]);
    if (isTgt()) {
      $('filters').innerHTML = `<div class="frow">
        ${seg('tdir', [['up', '목표가 상향'], ['dn', '목표가 하향']])}
        ${seg('tdays', [['1', '오늘'], ['7', '1주'], ['30', '1개월']])}
        ${qBox()}
      </div>` + U.more(`<div class="frow">${marketSeg()}${capSeg()}</div>`, ['market', 'cap'].filter(k => (state[k] || '') !== (DEFAULTS[k] || '')).length);
      return;
    }
    const mult = METRICS[state.metric][1];
    const sectors = {};
    for (const s of data.stocks) if (pick(s) && s.w) sectors[s.w] = (sectors[s.w] || 0) + 1;
    const sectorOpts = Object.keys(sectors).sort((a, b) => a.localeCompare(b, 'ko'))
      .map(w => `<option value="${U.esc(w)}"${w === state.sector ? ' selected' : ''}>${U.esc(w)} (${sectors[w]})</option>`).join('');
    if (isFin()) {                    // 재무비율 보기: 성장·리비전 조건은 해당 없어 시장·시총·업종·검색만 (정렬은 표의 열 제목)
      $('filters').innerHTML = `<div class="frow">${marketSeg()}${capSeg()}
        <select id="sector" aria-label="업종"><option value="">업종 전체</option>${sectorOpts}</select>${qBox()}</div>`;
      return;
    }
    // 밖: 기간·지표·정렬, 리비전 기간·방향·검색 / 접기(U.more): 시장·시총·업종·연속 증익·기저 제외
    const nMore = ['market', 'cap', 'sector', 'st', 'nolb'].filter(k => (state[k] || '') !== (DEFAULTS[k] || '')).length;
    $('filters').innerHTML = `
      <div class="frow">
        ${seg('period', [['y0', '올해→내년'], ['y1', '내년→내후년']])}
        ${seg('metric', Object.entries(METRICS).map(([k, [l]]) => [k, l]))}
        ${seg('sort', [['g', '성장률 순'], ['por', `${mult} 낮은 순`], ['peg', `성장률+${mult}`, `내년 ${mult} ÷ 성장률(%) 낮은 순`],
          ['rev', '리비전 순', `FY${fy2(nextFy())}E 추정치의 ${RP()} 변화 큰 순`]])}
      </div>
      <div class="frow">
        ${seg('rp', Object.entries(REV_PERIODS).map(([k, l]) => [k, `${l} 리비전`, `FY${fy2(nextFy())}E 추정치를 ${l} 전과 비교`]))}
        ${seg('rv', [['', '리비전 전체'], ['up', '상향만', '±0.1% 이상 올라간 종목'], ['dn', '하향만', '±0.1% 이상 내려간 종목']])}
        ${qBox()}
      </div>` + U.more(`
      <div class="frow">
        ${marketSeg()}${capSeg()}
        <select id="sector" aria-label="업종"><option value="">업종 전체</option>${sectorOpts}</select>
      </div>
      <div class="frow">
        ${chk('st', '연속 증익만', `화면 5개 연도 중 ${STREAK_MIN}년 이상 연속 증가`)}
        ${chk('nolb', '기저 제외', '출발값이 30억 미만이거나 시총의 1% 미만인 종목')}
      </div>`, nMore);
  }

  const onSeg = e => {
    const b = e.target.closest('button[data-k]');
    if (!b) return;
    const k = b.dataset.k, v = b.dataset.v;
    if (k === 'sort') return set({ sort: v, dir: '' });
    // 표에서 고른 열 정렬은 표 밖에선 없는 버튼이라 기본으로 돌린다
    if (k === 'view' && state.view === 'table' && v !== 'table' && /^[gr]_/.test(state.sort)) return set({ view: v, sort: 'g', dir: '' });
    if (k === 'view' && state.view === 'fin' && v !== 'fin' && /^f_/.test(state.sort)) return set({ view: v, sort: 'g', dir: '' });
    if (k === 'view' && v === 'fin' && state.view !== 'fin') return set({ view: v, sort: 'f_roe', dir: '' });
    set({ [k]: v });
  };
  $('filters').addEventListener('click', onSeg);
  $('view').addEventListener('click', onSeg);
  $('filters').addEventListener('change', e => {
    if (e.target.id === 'sector') set({ sector: e.target.value });
    if (e.target.dataset.chk) set({ [e.target.dataset.chk]: e.target.checked ? '1' : '' });
  });
  let qTimer;
  $('filters').addEventListener('input', e => {
    if (e.target.id !== 'q') return;
    clearTimeout(qTimer);
    qTimer = setTimeout(() => {
      Object.assign(state, { q: e.target.value });
      shown = {};
      writeState();
      renderBody();   // 검색창 포커스를 유지하려고 필터 영역은 다시 그리지 않음
    }, 150);
  });

  // ---------- 요약 ----------
  const revBar = (b, sm) => `<span class="rv-bar${sm ? ' sm' : ''}">${b.m ? `<i class="up-bg" style="width:${b.up / b.m * 100}%"></i><i class="flat-bg" style="width:${b.flat / b.m * 100}%"></i><i class="dn-bg" style="width:${b.dn / b.m * 100}%"></i>` : ''}</span>`;

  function renderSummary() {
    const list = filtered(['bucket']);
    const counts = Object.fromEntries(BUCKETS.map(([k]) => [k, 0]));
    for (const s of list) counts[pick(s).k]++;
    const mName = METRICS[state.metric][0];
    const mult = METRICS[state.metric][1];
    const fy = baseFy();

    $('summary-head').innerHTML = `<h2>FY${fy2(fy)}→FY${fy2(fy + 1)} ${mName} 성장률 · ${RP()} 리비전</h2>
      <span class="muted small">컨센 ${U.dateLabel(data.cns_date)} 기준</span>`;

    // 리비전 폭은 상향만·하향만 필터를 빼고 센다 (켜 두면 한쪽이 0이 되니까)
    const revList = filtered(['bucket', 'rv']);
    const mks = Object.entries(MARKETS).map(([m, label]) => {
      const l = list.filter(s => s.mk === m);
      const rl = revList.filter(s => s.mk === m);
      if (!l.length && !rl.length) return '';
      const a = aggregate(l), b = breadth(rl);
      const detail = isEps() ? `${l.length}종목, EPS 성장률 중앙값` : `${l.length}종목, ${U.eok(a.b)} → ${U.eok(a.n)}`;
      return `<div class="rv-mk">
        <div class="rv-mk-head"><b>${label}</b><span>합계 성장 <b class="${U.cls(a.g)}">${U.pct(a.g)}</b></span><span class="muted small">(${detail})</span></div>
        ${revBar(b)}
        <div class="rv-cnt small"><span>${RP()} 상향 <b class="up">${b.up}</b></span><span class="muted">변화 없음 ${b.flat}</span><span>하향 <b class="down">${b.dn}</b></span>
          ${isEps() ? '' : `<span title="FY${fy2(nextFy())}E 추정치 합계 ${U.eok(b.prev)} → ${U.eok(b.now)}">추정치 합계 <b class="${U.cls(b.g)}">${U.pct(b.g, 2)}</b></span>`}</div>
      </div>`;
    }).join('');

    const multNote = state.metric === 'eps'
      ? 'PER = 주가 ÷ 그해 EPS 추정치.'
      : `${mult} = 시가총액 ÷ 그해 ${mName} 추정치 (${['순이익이면 PER', '매출이면 PSR', 'EPS면 주가 ÷ EPS'].filter(t => !t.startsWith(mName)).join(', ')}).`;

    $('summary').innerHTML = `
      <p class="sub">컨센서스는 <b>${U.dateLabel(data.cns_date)} 기준</b>입니다 (FnGuide 기준일). 마지막 확인 ${U.timeLabel(data.checked_at)}.</p>
      <div class="sum-row">
        <div class="buckets">${BUCKETS.map(([k, label]) => `
          <button class="bk ${k}${state.bucket === k ? ' on' : ''}" data-b="${k}" title="누르면 이 구간만 보기">
            <span>${label}</span><b>${counts[k]}<small>종목</small></b>
          </button>`).join('')}
        </div>
        <div class="dist">${BUCKETS.map(([k, label]) =>
          counts[k] ? `<i class="${k}" style="flex:${counts[k]}" title="${label} ${counts[k]}종목"></i>` : '').join('')}</div>
      </div>
      <div class="rv-mks">${mks || '<span class="muted">해당 종목 없음</span>'}</div>
      <p class="note">${multNote} 기저 = 출발 연도 이익이 30억 미만이거나 시총의 1% 미만이라 성장률이 과장될 수 있는 종목.
        리비전 = FY${fy2(nextFy())}E 추정치를 ${RP()} 전과 비교, ±0.1% 미만은 변화 없음. 추정치 합계는 이전 값이 적자인 종목을 뺀 합.</p>`;
  }

  $('summary').addEventListener('click', e => {
    const b = e.target.closest('[data-b]');
    if (b) set({ bucket: state.bucket === b.dataset.b ? '' : b.dataset.b });
  });

  // ---------- 업종별 합계 ----------
  function renderSectors() {
    $('sectors').hidden = isTgt();
    if (isTgt()) return;
    const byRev = state.sort === 'rev';
    $('sectors-head').innerHTML = `<b>업종별 합계 성장률 · ${RP()} 리비전</b> <span class="muted">${isEps() ? 'EPS 성장률 중앙값' : `${METRICS[state.metric][0]} 합계`} 기준, 2종목 이상, ${byRev ? (revDesc() ? '상향−하향 종목 수 순' : '하향−상향 종목 수 순') : '성장률 순'} · 누르면 업종 필터</span>`;
    const groups = {};
    for (const s of filtered(['sector', 'bucket', 'q', 'rv'])) if (s.w) (groups[s.w] ||= []).push(s);
    const rows = Object.entries(groups).filter(([, l]) => l.length >= 2)
      .map(([w, l]) => ({ w, l, a: aggregate(l), b: breadth(l) }))
      .sort(byRev
        ? (x, y) => (revDesc() ? 1 : -1) * ((y.b.up - y.b.dn) - (x.b.up - x.b.dn) || (y.b.g ?? 0) - (x.b.g ?? 0))
        : (x, y) => (y.a.g ?? -Infinity) - (x.a.g ?? -Infinity));
    const maxAbs = Math.max(...rows.map(r => Math.abs(r.a.g ?? 0)), 0.01);

    $('sector-list').innerHTML = rows.length ? `<div class="sec-grid">${rows.map(r => `
      <button class="sec${r.w === state.sector ? ' on' : ''}" data-w="${U.esc(r.w)}"
        title="${isEps() ? '' : `${METRICS[state.metric][0]} ${U.eok(r.a.b)} → ${U.eok(r.a.n)} · `}${RP()} 리비전 상향 ${r.b.up} · 변화 없음 ${r.b.flat} · 하향 ${r.b.dn}">
        <span class="sec-name">${U.esc(r.w)} <small class="muted">${r.l.length}</small></span>
        <span class="sec-val"><span class="up">▲${r.b.up}</span> <span class="down">▼${r.b.dn}</span></span>
        ${byRev ? revBar(r.b, true) : `<span class="sec-bar"><i style="width:${Math.min(100, Math.abs(r.a.g ?? 0) / maxAbs * 100)}%"></i></span>`}
        <b class="${U.cls(r.a.g)}">${U.pct(r.a.g)}</b>
      </button>`).join('')}</div>` : '<p class="muted">해당 업종 없음</p>';
  }

  $('sector-list').addEventListener('click', e => {
    const b = e.target.closest('[data-w]');
    if (b) set({ sector: state.sector === b.dataset.w ? '' : b.dataset.w });
  });

  // ---------- 종목 목록 ----------
  function growthText(v) {
    if (v.k === 'turnaround') return '흑자전환';
    if (v.k === 'loss') return '적자 지속';
    if (v.n <= 0) return '적자전환';
    return U.pct(v.g);
  }

  const gClass = v => (v.k === 'turnaround' ? 'up' : v.k === 'loss' ? 'down' : U.cls(v.g));
  const naverLink = s => Stock.link(s);   // 누르면 종목 상세 패널, ⌘/Ctrl+클릭은 네이버 새 탭
  const chHtml = s => `<span class="${U.cls(s.ch)}">${s.ch > 0 ? '+' : ''}${s.ch?.toFixed(2) ?? '–'}%</span>`;
  const streakBadge = s => {
    const st = s.st[state.metric];
    return st && st.years >= STREAK_MIN
      ? `<span class="badge">FY${fy2(st.from)}부터 ${st.years}년 연속 ${state.metric === 'revenue' ? '성장' : '증익'}</span>` : '';
  };
  const lowBadge = v => (v.lb ? '<span class="pill" title="출발값이 작아 성장률이 과장될 수 있음">기저</span>' : '');

  // FY24 484억 +37% · FY25 565억 +17% · ...
  function seriesHtml(s) {
    const arr = s.s[state.metric];
    return arr.map(([fy, val, est], i) => {
      const prev = i ? arr[i - 1][1] : null;
      const yoy = prev > 0 && val != null ? (val - prev) / prev : null;
      return `<span class="yr">FY${fy2(fy)}${est ? 'E' : ''} <b>${fmtVal(val)}</b>${yoy == null ? '' : ` <span class="${U.cls(yoy)}">${U.pct(yoy, 0)}</span>`}</span>`;
    }).join('');
  }

  // FY27E 추정치 1주 · 1개월 · 3개월 | FY26 · FY28 (선택 기간)
  function revLine(s, v) {
    const nfy = s.fy0 + (state.period === 'y1' ? 2 : 1);
    const others = yearRevs(s).filter(([fy, r]) => fy !== nfy && r != null)
      .map(([fy, r]) => `<span class="muted">FY${fy2(fy)}</span> <b class="${U.cls(r)}">${U.pct(r)}</b>`);
    return `<div class="r-rev" title="추정치의 1주·1개월·3개월 전 대비 변화 (다른 연도는 ${RP()})">FY${fy2(nfy)}E 추정치
      ${Object.entries(REV_PERIODS).map(([k, l]) =>
        `<span class="chip${k === state.rp ? ' on' : ''}">${l} <b class="${U.cls(v[k])}">${U.pct(v[k])}</b></span>`).join('')}
      ${others.length ? `<span class="muted small">· ${RP()}</span> ${others.join(' ')}` : ''}
      ${lowBadge(v)}
    </div>`;
  }

  function rowHtml(s, rank) {
    const v = pick(s);
    const [mName, mult] = METRICS[state.metric];
    return `<article class="row" ${Stock.hintAttr(s)}>
      ${Stock.rankLogo(rank, s)}
      <div class="r-main">
        <div class="r-top">
          <div class="r-name">${naverLink(s)}${s.w ? `<span class="tag">${U.esc(s.w)}</span>` : ''}<span class="muted">${U.eok(s.mc)}</span>${streakBadge(s)}</div>
          <div class="r-growth"><small>${fmtVal(v.n - v.b, true)}</small><b class="${gClass(v)}">${growthText(v)}</b></div>
        </div>
        <div class="r-line">${mName} ${fmtVal(v.b)} → <b>${fmtVal(v.n)}</b>, ${mult} ${U.mult(v.mb)} → <b>${U.mult(v.mn)}</b>${isEps() ? `, 주가 ${U.price(s.p)}` : ` <span class="muted">(시총 ${U.eok(s.mc)} ÷ ${mName})</span>`}</div>
        <div class="r-series">${seriesHtml(s)}</div>
        ${revLine(s, v)}
      </div>
    </article>`;
  }

  // ---------- 표 ----------
  function th(key, label, cls = '', title = '') {
    if (!key) return `<th class="${cls}">${label}</th>`;
    const on = state.sort === key;
    const arrow = on ? (DESC(key) !== reversed() ? ' ↓' : ' ↑') : '';
    return `<th class="sortable ${cls}${on ? ' on' : ''}" data-s="${key}"${title ? ` title="${title}"` : ''}>${label}${arrow}</th>`;
  }

  function renderTable(list) {
    const [mName, mult] = METRICS[state.metric];
    const fy = baseFy();
    const others = ['revenue', 'op', 'ni'].filter(m => m !== state.metric);
    const n = shown.table || PAGE_T;
    const rows = list.slice(0, n).map((s, i) => {
      const v = pick(s);
      const st = streakYears(s);
      const otherCells = others.map(m => {
        const o = s.k[state.period]?.[m];
        return `<td class="num ${o ? gClass(o) : ''}">${o ? growthText(o) : '–'}</td>`;
      }).join('');
      return `<tr ${Stock.hintAttr(s)}>
        <td class="num muted">${i + 1}</td>
        <td class="name-cell">${naverLink(s)}<small class="muted">${MARKETS[s.mk]} · ${U.esc(s.w || '')}</small></td>
        <td class="num">${U.eok(s.mc)}</td>
        <td class="num" title="주가 ${U.price(s.p)}원">${chHtml(s)}</td>
        <td class="num">${fmtVal(v.b)} → <b>${fmtVal(v.n)}</b></td>
        <td class="num strong ${gClass(v)}">${growthText(v)}</td>
        <td class="num muted">${fmtVal(v.n - v.b, true)}</td>
        ${otherCells}
        <td class="num">${U.mult(v.mb)} → ${U.mult(v.mn)}</td>
        ${Object.keys(REV_PERIODS).map(k => `<td class="num ${U.cls(v[k])}">${U.pct(v[k])}</td>`).join('')}
        <td class="num">${st >= STREAK_MIN ? `${st}년` : ''}</td>
        <td>${lowBadge(v)}</td>
      </tr>`;
    }).join('');
    const cols = 13 + others.length;
    $('table').innerHTML = `<div class="tbl-wrap card">
      <div class="col-head"><h3>전체 <span class="muted">${list.length}종목, ${sortLabel()} · 열 제목을 누르면 정렬, 한 번 더 누르면 반대로</span></h3></div>
      <table class="tbl">
      <thead><tr>
        ${th('', '#', 'num')}${th('name', '종목')}${th('mc', '시총', 'num')}${th('ch', '등락률', 'num')}
        ${th('', `${mName} FY${fy2(fy)}→${fy2(fy + 1)}E`, 'num')}${th('g', `${mName} 성장`, 'num')}${th('delta', '증가액', 'num')}
        ${others.map(m => th(`g_${m}`, `${METRICS[m][0]} 성장`, 'num', `같은 기간 ${METRICS[m][0]} 성장률`)).join('')}
        ${th('por', mult, 'num')}
        ${Object.entries(REV_PERIODS).map(([k, l]) => th(`r_${k}`, `컨센 ${{ w1: '1W', m1: '1M', m3: '3M' }[k]}`, 'num', `FY${fy2(fy + 1)}E 추정치 ${l} 변화`)).join('')}
        ${th('st', '연속', 'num')}${th('', '')}
      </tr></thead>
      <tbody>${rows || `<tr><td colspan="${cols}" class="muted empty">해당 종목 없음</td></tr>`}</tbody>
    </table></div>
    ${list.length > n ? `<button class="more" data-m="table">더 보기 (${list.length - n}개 남음)</button>` : ''}`;
  }

  // ---------- 재무비율 ----------
  const median = v => { const a = [...v].sort((x, y) => x - y), n = a.length; return n ? (a[(n - 1) >> 1] + a[n >> 1]) / 2 : null; };
  function renderFin(list) {
    if (ratios === undefined) {
      $('table').innerHTML = '<div class="card"><p class="muted empty">재무비율을 불러오는 중…</p></div>';
      Ratios.load().then(x => { ratios = x; if (isFin()) renderList(); });
      return;
    }
    if (ratios === null) {
      ratios = undefined;                  // 다음에 다시 시도
      $('table').innerHTML = '<div class="card"><p class="muted empty">재무비율 자료를 받지 못했습니다. 새로고침해 주세요.</p></div>';
      return;
    }
    const have = list.filter(finOf), n = shown.table || PAGE_T;
    const cards = Ratios.COLS.map(c => {
      const v = have.map(s => finOf(s).m[c.k]).filter(x => x != null);
      return `<div title="${U.esc(c.tip)}"><span>${c.label}</span><b>${Ratios.fmt(c, median(v))}</b><small class="muted">${v.length}종목 중앙값</small></div>`;
    }).join('');
    const flagged = have.filter(s => finOf(s).flags.length).length;
    const rows = list.slice(0, n).map((s, i) => {
      const r = finOf(s);
      const cells = Ratios.COLS.map(c => {
        const v = r?.m[c.k];
        return `<td class="num"${v == null && r?.nm[c.k] ? ` title="${U.esc(r.nm[c.k])}"` : ''}>${Ratios.fmt(c, v)}</td>`;
      }).join('');
      return `<tr ${Stock.hintAttr(s)}>
        <td class="num muted">${i + 1}</td>
        <td class="name-cell">${naverLink(s)}<small class="muted">${MARKETS[s.mk]} · ${U.esc(s.w || '')}</small></td>
        <td class="num">${U.eok(s.mc)}</td>${cells}
        <td class="rt-cell">${r ? Ratios.flags(r) : ''}</td>
        <td class="num muted small">${r ? `${r.q.slice(2)}${r.fs === 'OFS' ? ' 별도' : ''}` : '–'}</td>
      </tr>`;
    }).join('');
    $('table').innerHTML = `<div class="rt-cards card"><p class="muted small">필터된 ${list.length}종목 중 계산된 ${have.length}종목 · 배지 있는 종목 ${flagged}</p><div class="rt-grid">${cards}</div></div>
    <div class="tbl-wrap card">
      <div class="col-head"><h3>재무비율 <span class="muted">${list.length}종목, ${sortLabel()} · 열 제목을 누르면 정렬</span></h3></div>
      <table class="tbl">
      <thead><tr>${th('', '#', 'num')}${th('name', '종목')}${th('mc', '시총', 'num')}
        ${Ratios.COLS.map(c => th(`f_${c.k}`, c.label, 'num', c.tip)).join('')}${th('', '주의')}${th('', '분기', 'num')}</tr></thead>
      <tbody>${rows || '<tr><td colspan="11" class="muted empty">해당 종목 없음</td></tr>'}</tbody>
    </table></div>
    ${list.length > n ? `<button class="more" data-m="table">더 보기 (${list.length - n}개 남음)</button>` : ''}
    <p class="muted small">DART 정기보고서(연결 우선, 없으면 별도). 손익은 최근 4분기 합. 금융업은 유동·부채·회전 지표를 비웁니다. 배지 기준: 유동비율 &lt; 100% · 부채비율 ≥ 200% · DSO +10일 · 재고증가율 − 매출증가율 ≥ 10%p · 매출총이익률 −3%p.</p>`;
  }

  $('table').addEventListener('click', e => {
    const h = e.target.closest('th[data-s]');
    if (h) set(state.sort === h.dataset.s ? { dir: state.dir ? '' : 'r' } : { sort: h.dataset.s, dir: '' });
    if (e.target.closest('.more')) {
      shown.table = (shown.table || PAGE_T) + PAGE_T * 2;
      renderList();
    }
  });

  function renderList() {
    const list = filtered().sort(sorter(state.sort));
    const table = state.view === 'table' || isFin();
    const cols = document.querySelector('.cols');
    $('table').hidden = !table;
    cols.hidden = table;
    if (table) return isFin() ? renderFin(list) : renderTable(list);
    cols.classList.toggle('compact', state.view === 'compact');
    for (const [m, label] of Object.entries(MARKETS)) {
      const col = $(`col-${m}`);
      const items = list.filter(s => s.mk === m);
      const n = shown[m] || PAGE;
      col.hidden = state.market !== 'all' && state.market !== m;
      col.innerHTML = `<div class="col-head"><h3>${label} <span class="muted">${items.length}종목, ${sortLabel()}</span></h3></div>
        ${items.slice(0, n).map((s, i) => rowHtml(s, i + 1)).join('') || '<p class="muted empty">해당 종목 없음</p>'}
        ${items.length > n ? `<button class="more" data-m="${m}">더 보기 (${items.length - n}개 남음)</button>` : ''}`;
    }
  }

  document.querySelector('.cols').addEventListener('click', e => {
    const b = e.target.closest('.more');
    if (!b) return;
    shown[b.dataset.m] = (shown[b.dataset.m] || PAGE) + PAGE * 2;
    isTgt() ? renderTgt() : renderList();
  });

  // ---------- 목표가 ----------
  function tgtList(skipDir) {
    const since = new Date(new Date(reports.date + 'T00:00:00') - (+state.tdays - 1) * 864e5).toISOString().slice(0, 10);
    const q = state.q.trim().toLowerCase();
    const cap = CAPS[state.cap];
    return reports.reports.filter(r => {
      if (r.d < since || !r.g) return false;
      if (state.market !== 'all' && r.mk !== state.market) return false;
      if (cap && (r.mc == null || r.mc < cap[0] || r.mc >= cap[1])) return false;
      if (q && !r.n.toLowerCase().includes(q) && !r.c.includes(q)) return false;
      if (skipDir) return true;
      return r.pg && (state.tdir === 'up' ? r.g > r.pg : r.g < r.pg);
    });
  }

  function renderTgtSummary() {
    const list = tgtList(true);
    const up = list.filter(r => r.pg && r.g > r.pg), dn = list.filter(r => r.pg && r.g < r.pg);
    const same = list.filter(r => r.pg && r.g === r.pg).length, first = list.filter(r => !r.pg).length;
    const label = { 1: '오늘', 7: '최근 1주', 30: '최근 1개월' }[state.tdays];
    // 목표가를 올린(내린) 증권사가 많은 종목
    const cnt = {};
    for (const r of (state.tdir === 'up' ? up : dn)) (cnt[r.c] ||= { r, n: 0 }).n++;
    const top = Object.values(cnt).sort((a, b) => b.n - a.n).slice(0, 12);
    $('summary-head').innerHTML = `<h2>목표가 변경 <span class="muted small">${label} 리포트</span></h2>
      <span class="muted small">${U.dateLabel(reports.date)}까지</span>`;
    $('summary').innerHTML = `
      <p class="sub">${label} 나온 리포트 ${list.length}건 중 목표가 상향 <b class="up">${up.length}</b> · 하향 <b class="down">${dn.length}</b> · 유지 ${same} · 직전 비교 없음 ${first}</p>
      ${top.length ? `<div class="tgt-top">${top.map(({ r, n }) =>
        `<span class="chip" ${Stock.hintAttr({ n: r.n, mk: r.mk, w: r.w, mc: r.mc, p: r.cp })}>${Stock.link({ c: r.c, n: r.n })} <b class="${state.tdir === 'up' ? 'up' : 'down'}">${n}건</b></span>`).join('')}</div>` : ''}
      <p class="note">직전 목표가 = 같은 증권사가 최근 90일 안에 낸 바로 앞 리포트의 목표가. 그 기간에 앞 리포트가 없으면 비교하지 않습니다.</p>`;
  }

  function tgtRow(r) {
    const ch = r.g / r.pg - 1;
    const upside = r.cp ? r.g / r.cp - 1 : null;
    const k = r.mc && r.cp ? r.mc / r.cp : null;   // 주가 1원당 시총(억): 목표가 → 목표 시총 (지금 주식 수 기준)
    return `<article class="row" ${Stock.hintAttr({ n: r.n, mk: r.mk, w: r.w, mc: r.mc, p: r.cp })}>
      <div class="r-main">
        <div class="r-top">
          <div class="r-name">${Stock.link({ c: r.c, n: r.n })}${r.w ? `<span class="tag">${U.esc(r.w)}</span>` : ''}<span class="muted">${U.eok(r.mc)}</span></div>
          <div class="r-growth"><small title="목표가 ${U.price(r.pg)} → ${U.price(r.g)}원">${k ? `목표 시총 ${U.eok(r.pg * k)} → ${U.eok(r.g * k)}` : `${U.price(r.pg)} → ${U.price(r.g)}`}</small><b class="${U.cls(ch)}">${U.pct(ch)}</b></div>
        </div>
        <div class="r-line"><span class="muted">${U.md(r.d)}</span> <b>${U.esc(r.b)}</b>${r.op ? ` · ${r.op}` : ''} · ${U.esc(r.t)}</div>
        <div class="r-sub">${k ? `<span>지금 시총 <b>${U.eok(r.mc)}</b></span>` : `<span>현재가 <b>${U.price(r.cp)}</b></span>`}${upside != null ? `<span>목표 ${k ? '시총' : '가'}까지 <b class="${U.cls(upside)}">${U.pct(upside)}</b></span>` : ''}</div>
      </div>
    </article>`;
  }

  function renderTgt() {
    const cols = document.querySelector('.cols');
    $('table').hidden = true;
    cols.hidden = false;
    cols.classList.remove('compact');
    const list = tgtList().sort((a, b) => (b.d > a.d ? 1 : b.d < a.d ? -1 : Math.abs(b.g / b.pg - 1) - Math.abs(a.g / a.pg - 1)));
    for (const [m, label] of Object.entries(MARKETS)) {
      const items = list.filter(r => r.mk === m);
      const n = shown[m] || PAGE;
      const col = $(`col-${m}`);
      col.hidden = state.market !== 'all' && state.market !== m;
      col.innerHTML = `<div class="col-head"><h3>${label} <span class="muted">${items.length}건, 최신순</span></h3></div>
        ${items.slice(0, n).map(tgtRow).join('') || '<p class="muted empty">해당 리포트 없음</p>'}
        ${items.length > n ? `<button class="more" data-m="${m}">더 보기 (${items.length - n}개 남음)</button>` : ''}`;
    }
  }

  // ---------- 출처 ----------
  function renderFoot() {
    const d = U.dateLabel(data.date);
    $('foot').innerHTML = `
      <p>컨센서스: FnGuide 종목별 컨센서스(네이버 종목분석, 연결 우선·없으면 별도), 기준일 ${U.dateLabel(data.cns_date)}. 1주·1개월·3개월 리비전은 FnGuide의 그 시점 값과 비교.</p>
      <p>목표가: 네이버 증권 리서치 종목분석 리포트(증권사 제공), 같은 증권사 직전 리포트 대비.</p>
      <p>시세: ${d} KRX 종가(KRX Open API). KRX가 자료를 여는 다음 날 아침 전까지는 네이버 시세(시간외 거래 포함)로 임시 표시. 시총은 보통주+우선주.</p>
      <p>업종: WICS(네이버 금융). 금액 단위 억원, EPS·주가 원. 변화율 = (현재 − 이전) ÷ |이전|.</p>
      <p>컨센서스 데이터의 권리는 FnGuide에, 리포트의 권리는 각 증권사에 있습니다. 투자 판단의 참고용이며 정확성을 보장하지 않습니다.</p>`;
  }

  // ---------- 진입 ----------
  function renderBody() {
    if (isTgt()) {
      renderSectors();
      if (!reports) {
        $('summary-head').innerHTML = '<h2>목표가 변경</h2>';
        $('summary').innerHTML = '<p class="muted">리포트를 불러오는 중…</p>';
        for (const m of Object.keys(MARKETS)) $(`col-${m}`).innerHTML = '';
        return;
      }
      renderTgtSummary();
      return renderTgt();
    }
    renderSummary();
    renderSectors();
    renderList();
  }

  function render() {
    renderFilters();
    renderBody();
    renderFoot();
  }

  function showError(msg) {
    $('msg').hidden = false;
    $('msg').textContent = msg;
  }

  async function loadDate(d) {
    try {
      data = await U.json(`data/growth/${d}.json`);
    } catch (e) {
      showError(`${d} 데이터를 불러오지 못했습니다. (${e.message})`);
      return;
    }
    $('msg').hidden = true;
    render();
  }

  $('date').addEventListener('change', e => {
    state.date = e.target.value;
    shown = {};
    writeState();
    loadDate(state.date);
  });

  U.initTheme($('theme'));

  // 요약·업종 합계 펼침 상태 기억 (요약은 기본 펼침, 업종은 기본 접힘)
  for (const [id, key, dflt] of [['summary-box', 'summaryOpen', '1'], ['sectors', 'sectorsOpen', '']]) {
    try { $(id).open = (localStorage.getItem(key) ?? dflt) === '1'; } catch (e) {}
    $(id).addEventListener('toggle', () => {
      try { localStorage.setItem(key, $(id).open ? '1' : ''); } catch (e) {}
    });
  }

  (async () => {
    try {
      dates = await U.json('data/growth/dates.json');
      // 1분마다: 최신 날짜를 보고 있으면 새 날짜로 넘어가고, 같은 날 데이터·시세가 바뀌면 다시 그린다 (2026-11-19)
      U.watch('growth', dates[0], async (q, newer) => {
        if (newer) {
          const onLatest = state.date === dates[0];
          dates = newer;
          if (onLatest) { state.date = dates[0]; writeState(); }
          $('date').innerHTML = dates.map(d => `<option value="${d}"${d === state.date ? ' selected' : ''}>${U.dateLabel(d)} 기준</option>`).join('');
          if (onLatest) loadDate(state.date);
          return onLatest;
        }
        if (state.date !== dates[0]) return;
        try { if (await U.fresh(`data/growth/${state.date}.json`) || q) loadDate(state.date); } catch (e) { /* 다음 때 */ }
      });
    } catch (e) {
      showError('데이터 목록을 불러오지 못했습니다. 로컬 서버로 열었는지 확인하세요: python3 serve.py');
      return;
    }
    if (!dates.length) return showError('빌드된 날짜가 없습니다. python3 build_growth.py 를 먼저 실행하세요.');
    if (!dates.includes(state.date)) state.date = dates[0];
    $('date').innerHTML = dates.map(d => `<option value="${d}"${d === state.date ? ' selected' : ''}>${U.dateLabel(d)} 기준</option>`).join('');
    U.json('data/reports/recent.json').then(r => { reports = r; if (isTgt() && data) render(); }).catch(() => {});
    loadDate(state.date);
  })();
})();
