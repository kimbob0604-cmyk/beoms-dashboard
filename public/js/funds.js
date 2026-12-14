// 펀더 탭: data/fund/index.json — 분기 비용 구조를 쌓아 둔 종목. 줄을 누르면 위에 표·브리지·리포트 문장이 열린다 (fund.js)
(() => {
  const $ = id => document.getElementById(id);
  const DEFAULTS = { q: '', sort: 'dy', c: '', ix: 'all', ec: 'all', w: '', view: 'list' };
  // @darthacking 실적 글 기준 판정 (실적 발표 덱과 같은 기준: 매출 ±5%, 영업이익 ±10%·흑적자 전환)
  const CASE = { both: ['동반 서프', 'up'], op: ['영업이익 서프', 'up'], sales: ['매출 서프', 'up'], miss: ['영업이익 미스', 'down'], inline: ['부합', 'muted'] };
  const pg = U.page(DEFAULTS, (patch, typing) => { if ('c' in patch) openDetail(); renderTable(); if (!typing) renderFilters(); });
  const st = pg.state;
  let data = null;
  const pp = v => (v == null ? '–' : `${v > 0 ? '+' : ''}${v.toFixed(1)}%p`);

  const NOW = '업종 없음';
  // 매출 YoY(ry)는 build_fund.py 가 index 에 넣어야 생긴다 — 없으면 매출 금액 열로 대신
  const hasRy = () => data.stocks.some(s => s.ry != null);
  const sec = s => s.w || NOW;
  function renderFilters() {
    const cnt = {};
    data.stocks.forEach(s => { cnt[sec(s)] = (cnt[sec(s)] || 0) + 1; });
    const opts = Object.entries(cnt).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'ko'))
      .map(([w, n]) => `<option value="${U.esc(w)}"${st.w === w ? ' selected' : ''}>${U.esc(w)} (${n})</option>`).join('');
    // 밖: 보기·업종·검색 / 안(필터 더 보기): 지수·실적·정렬
    const nMore = ['ix', 'ec', 'sort'].filter(k => st[k] !== DEFAULTS[k]).length;
    $('filters').innerHTML = `<div class="frow">
      ${pg.seg('view', [['list', '종목'], ['sector', '업종별 요약']])}
      <select data-sel="w" aria-label="업종"><option value="">업종 전체 (${Object.keys(cnt).length}개)</option>${opts}</select>
      <input type="search" data-q="q" aria-label="종목명·코드 검색" placeholder="종목명·코드 검색" value="${U.esc(st.q)}" autocomplete="off">
      <span class="muted small">${data.stocks.length}종목${data.pending ? ` · 받는 중 ${data.pending}` : ''} · ${U.timeLabel(data.built)} 갱신</span>
    </div>` + U.more(`<div class="frow"><span class="flabel">지수</span>${pg.seg('ix', [['all', '전체'], ['코스피200', '코스피200'], ['코스닥150', '코스닥150'], ['etc', '그 밖']])}</div>
      <div class="frow"><span class="flabel">실적</span>${pg.seg('ec', [['all', '전체'], ['beat', '서프'], ['miss', '미스'], ['inline', '부합'], ['none', '예상치 없음']])}</div>
      <div class="frow"><span class="flabel">정렬</span>${pg.seg('sort', [['dy', 'OPM 변화(전년 동기)'], ['dq', 'OPM 변화(직전 분기)'], ...(hasRy() ? [['ry', '매출 YoY']] : []), ['mc', '시총'], ['opm', 'OPM']])}</div>`, nMore);
  }

  // 업종별 요약: 업종마다 종목 수, 최근 분기 OPM·변화 중앙값, @darthacking 판정 수, 시총 큰 종목. 줄을 누르면 그 업종 종목 목록으로
  const med = a => { const v = a.filter(x => x != null).sort((x, y) => x - y); return v.length ? (v.length % 2 ? v[(v.length - 1) / 2] : (v[v.length / 2 - 1] + v[v.length / 2]) / 2) : null; };
  function renderSectors(list, cur) {
    const by = {};
    list.forEach(s => (by[sec(s)] = by[sec(s)] || []).push(s));
    const beat = s => cur(s) && ['both', 'op', 'sales'].includes(s.eq.case), miss = s => cur(s) && s.eq.case === 'miss';
    const rows = Object.entries(by).map(([w, a]) => ({ w, a, mc: a.reduce((t, s) => t + (s.mc || 0), 0), opm: med(a.map(s => s.opm)), dq: med(a.map(s => s.dq)), dy: med(a.map(s => s.dy)),
      b: a.filter(beat).length, m: a.filter(miss).length, i: a.filter(s => cur(s) && s.eq.case === 'inline').length }))
      .sort((x, y) => (st.sort === 'mc' ? y.mc - x.mc : st.sort === 'opm' ? (y.opm ?? -1e9) - (x.opm ?? -1e9) : Math.abs(y[st.sort] ?? 0) - Math.abs(x[st.sort] ?? 0)));
    $('table').innerHTML = `<div class="col-head"><h3>업종별 요약 <span class="muted">${rows.length}개 업종 · ${list.length}종목</span></h3>
        <span class="muted small">네이버 증권 업종 기준 · 값은 업종 안 종목의 중앙값 · 줄을 누르면 그 업종 종목만 봅니다</span></div>
      <div class="tbl-wrap"><table class="tbl fd-list fd-sec-list">
        <thead><tr><th>업종</th><th class="num">종목</th><th class="num">시총 합</th><th class="num">OPM</th><th class="num">직전 분기 대비</th><th class="num">전년 동기 대비</th><th title="@darthacking 실적 글 기준 최근 분기 판정 수">서프 · 미스 · 부합</th><th>시총 큰 종목</th></tr></thead>
        <tbody>${rows.map(r => `<tr data-w="${U.esc(r.w)}"><td class="name-cell"><b>${U.esc(r.w)}</b></td><td class="num">${r.a.length}</td><td class="num">${U.eok(r.mc)}</td>
          <td class="num">${r.opm == null ? '–' : r.opm.toFixed(1) + '%'}</td><td class="num"><b class="${U.cls(r.dq)}">${pp(r.dq)}</b></td><td class="num"><b class="${U.cls(r.dy)}">${pp(r.dy)}</b></td>
          <td>${r.b ? `<span class="fd-chip up">서프 ${r.b}</span>` : ''}${r.m ? `<span class="fd-chip down">미스 ${r.m}</span>` : ''}${r.i ? `<span class="fd-chip">부합 ${r.i}</span>` : ''}${!r.b && !r.m && !r.i ? '<small class="muted">예상치 없음</small>' : ''}</td>
          <td class="small">${r.a.slice().sort((x, y) => (y.mc || 0) - (x.mc || 0)).slice(0, 4).map(s => `<span ${Stock.hintAttr(s)}>${Stock.link(s)}</span>`).join(' · ')}</td></tr>`).join('') || '<tr><td colspan="8" class="muted">해당 종목 없음</td></tr>'}
        </tbody></table></div>`;
  }

  function renderTable() {
    const q = st.q.trim().toLowerCase();
    const key = st.sort;
    const inIx = s => st.ix === 'all' || (st.ix === 'etc' ? !(s.ix || []).length : (s.ix || []).includes(st.ix));
    const latest = data.stocks.reduce((m, s) => (s.eq && s.eq.q.slice(2) + s.eq.q[0] > m ? s.eq.q.slice(2) + s.eq.q[0] : m), '');
    const cur = s => s.eq && s.eq.q.slice(2) + s.eq.q[0] === latest;       // 가장 최근 분기의 판정만 필터에 쓴다
    const inEc = s => st.ec === 'all' || (st.ec === 'none' ? !cur(s) : cur(s) && (st.ec === 'beat' ? ['both', 'op', 'sales'].includes(s.eq.case) : s.eq.case === st.ec));
    const inW = s => !st.w || sec(s) === st.w;
    if (st.view === 'sector') return renderSectors(data.stocks.filter(s => inIx(s) && inEc(s) && (!q || s.n.toLowerCase().includes(q) || s.c.includes(q))), cur);
    const rows = data.stocks.filter(s => inIx(s) && inEc(s) && inW(s) && (!q || s.n.toLowerCase().includes(q) || s.c.includes(q)))
      .sort((a, b) => (key === 'mc' || key === 'opm' || key === 'ry' ? (b[key] ?? -1e9) - (a[key] ?? -1e9) : Math.abs(b[key] ?? 0) - Math.abs(a[key] ?? 0)));
    // 핵심 열만: 종목·시총·최근 분기·매출 YoY·영업이익·OPM·OPM 변화(정렬 기준을 따라 전년 동기 ↔ 직전 분기)·실적 vs 예상 (2026-12-10 정리)
    const ry = hasRy(), dk = key === 'dq' ? 'dq' : 'dy';
    const eqCell = s => {
      if (!s.eq || !CASE[s.eq.case]) return '<td class="muted">–</td>';
      const [lbl, cls] = CASE[s.eq.case], old = !cur(s);
      const or = s.eq.or == null ? '' : ` <small class="muted" title="영업이익 예상 대비">영익 ${(s.eq.or > 0 ? '+' : '') + (s.eq.or * 100).toFixed(0)}%</small>`;
      return `<td${old ? ' class="fd-old" title="최근 분기 판정 아님"' : ''}><span class="fd-chip ${old ? '' : cls}">${s.eq.q !== s.ql || old ? `${s.eq.q} ` : ''}${lbl}</span>${or}</td>`;
    };
    $('table').innerHTML = `<div class="col-head"><h3>${st.w ? `${U.esc(st.w)} <button class="icon-btn fd-wclear" title="업종 필터 풀기">✕</button>` : '쌓아 둔 종목'} <span class="muted">${rows.length}</span></h3>
        <span class="muted small">줄을 누르면 분기 비용 표 · 종목명은 종목 설명</span></div>
      <div class="tbl-wrap"><table class="tbl fd-list">
        <thead><tr><th>종목</th><th class="num">시총</th><th class="num">최근 분기</th><th class="num">${ry ? '매출 YoY' : '매출(억)'}</th><th class="num">영업이익(억)</th><th class="num">OPM</th>
          <th class="num" title="영업이익률 변화 — 정렬을 '직전 분기'로 바꾸면 직전 분기 대비">OPM ${dk === 'dq' ? '직전 분기' : '전년 동기'} 대비</th><th title="@darthacking 실적 글의 예상치 대비 · 매출 ±5%, 영업이익 ±10%">실적 vs 예상</th></tr></thead>
        <tbody>${rows.map(s => `<tr data-c="${s.c}" class="${st.c === s.c ? 'on' : ''}" ${Stock.hintAttr(s)}>
          <td class="name-cell"><b>${Stock.link(s)}</b>${(s.ix || []).map(x => `<span class="tag">${x}</span>`).join('')}${s.w ? `<small class="muted fd-w" data-w="${U.esc(s.w)}" title="이 업종만 보기">${U.esc(s.w)}</small>` : ''}${s.chk ? `<i class="fd-warn" title="검증이 어긋난 분기 ${s.chk}개 — 종목을 열면 사유가 보입니다">!</i>` : ''}</td>
          <td class="num">${s.mc != null ? U.eok(s.mc) : '–'}</td><td class="num" title="쌓은 분기 ${s.nq}개">${s.ql}</td>
          ${ry ? `<td class="num"><b class="${U.cls(s.ry)}">${s.ry == null ? '–' : (s.ry > 0 ? '+' : '') + s.ry.toFixed(1) + '%'}</b></td>` : `<td class="num">${s.rev == null ? '–' : Math.round(s.rev).toLocaleString('ko-KR')}</td>`}
          <td class="num ${s.op < 0 ? 'down' : ''}">${s.op == null ? '–' : Math.round(s.op).toLocaleString('ko-KR')}</td>
          <td class="num">${s.opm == null ? '–' : Math.abs(s.opm) > 100 ? `<span class="muted" title="OPM ${s.opm.toFixed(0)}% — 매출이 아주 작아 비교 의미 없음 (OPM 변화 계산에서 뺌)">n/m</span>` : s.opm.toFixed(1) + '%'}</td>
          <td class="num"><b class="${U.cls(s[dk])}">${pp(s[dk])}</b></td>
          ${eqCell(s)}</tr>`).join('') || '<tr><td colspan="8" class="muted">해당 종목 없음</td></tr>'}
        </tbody></table></div>
      ${data.skipped?.length ? `<details class="fd-skip"><summary class="muted small">비용 주석을 찾지 못한 종목 ${data.skipped.length}개 ▾</summary><p class="muted small">
        금융사(이 주석이 없음): ${data.skipped.filter(x => x.fin).map(x => U.esc(x.n)).join(' · ') || '없음'}<br>
        그 밖: ${data.skipped.filter(x => !x.fin).map(x => U.esc(x.n)).join(' · ') || '없음'}</p></details>` : ''}`;
  }

  async function openDetail() {
    const box = $('detail');
    if (!st.c) { box.hidden = true; return; }
    const d = await Fund.load(st.c);
    if (!d) { box.hidden = true; return; }
    box.hidden = false;
    box.innerHTML = `<div class="fd-dhead"><h2>${Stock.link({ c: d.c, n: d.n })} <span class="muted small">${d.mc != null ? U.eok(d.mc) : ''} · ${d.q.length}분기</span></h2>
      <button class="icon-btn" id="fd-close" title="닫기">✕</button></div><div id="fd-body"></div>`;
    Fund.render($('fd-body'), d);
    box.scrollIntoView({ block: 'start', behavior: 'smooth' });
  }

  $('table').addEventListener('click', e => {
    if (e.target.closest('a[data-code]')) return;
    if (e.target.closest('.fd-wclear')) return pg.set({ w: '' });
    const w = e.target.closest('[data-w]');
    if (w) return pg.set({ w: w.dataset.w, view: 'list' });
    const tr = e.target.closest('tr[data-c]');
    if (tr) pg.set({ c: tr.dataset.c });
  });
  $('detail').addEventListener('click', e => { if (e.target.closest('#fd-close')) pg.set({ c: '' }); });

  pg.bind($('filters'));
  U.initTheme($('theme'));
  (async () => {
    try { data = await U.json('data/fund/index.json'); } catch (e) { $('msg').textContent = '펀더 데이터를 불러오지 못했습니다.'; return; }
    $('msg').hidden = true;
    renderFilters();
    renderTable();
    openDetail();
    // 1분마다(화면이 보일 때) 데이터·시세가 바뀌었으면 다시 그린다 (U.live, 2026-11-19)
    U.live(['data/fund/index.json'], async () => {
      data = await U.json('data/fund/index.json');
      U.forget('data/fund/', ['data/fund/index.json']);   // 종목별 상세도 다음에 열 때 새로
      renderFilters();
      renderTable();
    });
    $('foot').innerHTML = `<details><summary>출처·주의 ▾</summary>
      <p>금융감독원 DART 정기보고서 주석(비용의 성격별 분류)과 XBRL(손익). 분기 값은 3개월 값, 없으면 누적끼리 뺀 값. 연결이 있으면 연결, 없으면 별도.
        코스피200·코스닥150 구성 ${U.esc((data.ix_as_of || '').split(' ')[0])} 기준(6월·12월 정기변경 뒤 다시 맞춤). 리포트 문장은 네이버 증권 리서치 요약, 컨센서스는 네이버 종목분석(FnGuide) 분기 추정치. 투자 판단 참고용.</p></details>`;
  })();
})();
