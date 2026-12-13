// ETF 탭: data/etf_track.json (build_etf_track.py) — 계획 docs/etf-tracker-plan.md
// - 카드: 설정 파일(etf_track_config.json)의 테마별 그룹, 그룹 안 2열 그리드(좁으면 1열). 현재가 = 종가, 기준일을 늘 함께 적는다
// - 액티브 변화: 신규편입, 비중확대, 비중축소, 편출. 변화량은 pp(퍼센트포인트). 1 CU 당 수량 변화는 보조
// - 일간 등락 색: 상승 빨강, 하락 파랑(한국식). 색만으로 구분하지 않게 부호와 화살표를 함께 쓴다
(() => {
  const DEFAULTS = { view: 'cards', sort: 'na', mgr: '', act: '', q: '', k: '5' };
  const SORTS = [['na', '순자산 큰 순'], ['pct', '등락률 순'], ['n', '이름 순']];
  const KINDS = [['new', '신규편입'], ['up', '비중확대'], ['down', '비중축소'], ['out', '편출']];
  const TOP_SHOW = 5;
  const MINUS = '−';

  const $ = id => document.getElementById(id);
  const pg = U.page(DEFAULTS, (patch, typing) => render(!typing));
  const st = pg.state;
  let D = null;

  // ---------- 숫자 꼴 ----------
  const won = v => (v == null ? '–' : `${Math.round(v).toLocaleString('ko-KR')}원`);
  const sgn = v => (v > 0 ? '+' : v < 0 ? MINUS : '');
  const dirCls = v => (v > 0 ? 'up' : v < 0 ? 'down' : 'flat');
  const arrow = v => (v > 0 ? '▲' : v < 0 ? '▼' : '–');
  const pctS = (v, nd = 2) => (v == null ? '–' : `${sgn(v)}${Math.abs(v).toFixed(nd)}%`);
  const wS = v => (v == null ? '<i class="et-none">없음</i>' : `${v.toFixed(2)}%`);
  // pp: 늘 부호를 붙이고 소수 둘째 자리. 반올림해 0 이면 부호 없이 0.00pp
  const ppS = v => (v == null ? '–' : `${sgn(v)}${Math.abs(v).toFixed(2)}pp`);
  const md = d => (d ? U.dateLabel(d) : '–');
  const eok = v => (v == null ? '–' : `${Math.round(v).toLocaleString('ko-KR')}억`);

  // ---------- 카드 ----------
  function sparkSvg(sp, name) {
    if (!sp || sp.v.length < 2) return '<div class="et-spark"><small>스파크라인 자료 없음</small></div>';
    const W = 240, H = 44, P = 3;
    const lo = Math.min(...sp.v), hi = Math.max(...sp.v), span = hi - lo || 1;
    const pts = sp.v.map((v, i) => `${(P + i * (W - 2 * P) / (sp.v.length - 1)).toFixed(1)},${(H - P - (v - lo) / span * (H - 2 * P)).toFixed(1)}`).join(' ');
    const d0 = sp.d[0], d1 = sp.d[sp.d.length - 1], v0 = sp.v[0], v1 = sp.v[sp.v.length - 1];
    const desc = `${name} 최근 ${sp.n}거래일 종가: ${d0} ${won(v0)}에서 ${d1} ${won(v1)}, ${pctS(sp.chg, 1)}`;
    return `<div class="et-spark">
      <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="${U.esc(desc)}"><title>${U.esc(desc)}</title>
        <polyline class="${dirCls(sp.chg)}" fill="none" stroke-width="1.6" vector-effect="non-scaling-stroke" stroke-linejoin="round" points="${pts}"/></svg>
      <small><span>최근 ${sp.n}거래일 (${md(d0)}~${md(d1)})</span><span class="${dirCls(sp.chg)}">${arrow(sp.chg)} ${pctS(sp.chg, 1)}</span></small></div>`;
  }

  function holdBlock(c, x) {
    if (!x.top.length) return `<div class="et-hold"><h3>상위 보유 종목</h3><p class="et-sum">운용사 PDF 없음 (KBJ 가 PDF 를 받지 않는 운용사이거나 아직 쌓이지 않음)</p></div>`;
    const max = x.top[0][2] || 1;
    const items = x.top.map((t, i) => `<li${i >= TOP_SHOW ? ' hidden data-extra' : ''}><span class="rk">${i + 1}</span>
      <span class="nm" title="${U.esc(t[1])} (${U.esc(t[0])})">${U.esc(t[1])}<i class="bar" style="width:${(t[2] / max * 100).toFixed(0)}%"></i></span>
      <span class="wt">${t[2].toFixed(2)}%</span></li>`).join('');
    const shown = Math.min(TOP_SHOW, x.top.length);
    return `<div class="et-hold" data-code="${c}"><h3>상위 보유 종목 <small>비중 순, PDF ${md(x.hold_asof)} 기준${x.stale ? ' <b class="et-old">(PDF 오래됨)</b>' : ''}</small></h3>
      <ol>${items}</ol>
      <p class="et-sum" data-sum>${sumText(x, shown)}</p>
      ${x.top.length > TOP_SHOW ? `<button type="button" class="et-more" data-more aria-expanded="false">더보기 (${x.top.length}개까지)</button>` : ''}</div>`;
  }

  // 보여 준 종목 비중 합이 전체가 아님을 적는다: 상위 n개 합계 / 나머지 종목 / 기타 자산
  function sumText(x, n) {
    const s = x.top.slice(0, n).reduce((a, t) => a + t[2], 0);
    const rest = x.tot != null ? Math.max(0, x.tot - s) : null;
    const restN = Math.max(0, x.n_hold - n);
    return `상위 ${n}개 합계 ${s.toFixed(1)}% (전체 비중 아님)${restN ? `, 나머지 ${restN}종목 ${rest == null ? '–' : rest.toFixed(1) + '%'}` : ''}${x.other ? `, 현금 등 기타 자산 ${x.other.toFixed(1)}%` : ''}`;
  }

  function counts(ch) {
    if (!ch || !ch.cmp) return '비교할 PDF 없음';
    return KINDS.map(([k, l]) => `${l.replace('비중', '')} ${ch[k].length}`).join(' / ');
  }

  function card(c) {
    const x = D.etfs[c];
    const ch = x.ch && x.ch[st.k];
    const day = x.pct == null
      ? '<span class="flat">일간 등락 자료 없음</span>'
      : `<span class="${dirCls(x.chg)}">${arrow(x.chg)} ${sgn(x.chg)}${Math.abs(x.chg).toLocaleString('ko-KR')}원 (${pctS(x.pct)})</span>`;
    return `<article class="card et-card" id="card-${c}">
      <header class="et-chead"><div><span class="et-name">${U.esc(x.n)}</span>${x.act ? '<span class="et-badge act" title="' + (x.act_src === 'kbj' ? 'KBJ 펀드 표의 액티브 표시' : '이름의 액티브 표기로 판별') + '">액티브</span>' : ''}${x.lv ? `<span class="et-badge">${x.lv}배</span>` : ''}</div>
        <div class="et-meta">${c} / ${U.esc(x.mgr || '운용사 모름')} / 순자산 ${eok(x.na)}</div></header>
      <div class="et-px"><b>${won(x.px)}</b>${day}<small>${md(x.pd)} 종가 기준</small></div>
      ${sparkSvg(x.sp, x.n)}
      ${holdBlock(c, x)}
      ${x.act ? `<div class="et-foot"><span class="et-cnt">${st.k}거래일 변화: ${counts(ch)}</span><a href="?view=chg&k=${st.k}#chg-${c}" data-go="${c}">변화 내역 →</a></div>` : ''}
    </article>`;
  }

  function cardsView() {
    const q = st.q.trim().toLowerCase();
    const ok = c => {
      const x = D.etfs[c];
      if (st.act && !x.act) return false;
      if (st.mgr && x.mgr !== st.mgr) return false;
      return !q || x.n.toLowerCase().includes(q) || c.toLowerCase().includes(q) || x.top.some(t => (t[1] || '').toLowerCase().includes(q));
    };
    const key = { na: (a, b) => (D.etfs[b].na ?? -1) - (D.etfs[a].na ?? -1),
                  pct: (a, b) => (D.etfs[b].pct ?? -1e9) - (D.etfs[a].pct ?? -1e9),
                  n: (a, b) => D.etfs[a].n.localeCompare(D.etfs[b].n, 'ko') }[st.sort] || (() => 0);
    const html = D.groups.map(g => {
      const cs = g.etfs.filter(ok).sort(key);
      if (!cs.length) return '';
      return `<section class="et-group" aria-label="${U.esc(g.name)}">
        <div class="et-ghead"><h2>${U.esc(g.name)}</h2><span>ETF ${cs.length}개${cs.length !== g.etfs.length ? ` (전체 ${g.etfs.length}개)` : ''}</span>
          <span>가격 기준일 ${md(D.asof)} 종가</span><span>PDF 기준일 ${md(g.hold_asof)}</span></div>
        <div class="et-grid">${cs.map(card).join('')}</div></section>`;
    }).join('');
    return html || '<p class="msg">조건에 맞는 ETF 가 없습니다.</p>';
  }

  // ---------- 액티브 변화 ----------
  function kindTable(kind, label, rows, th) {
    if (!rows.length) return `<div class="et-kind"><h3>${label} <span>0종목</span></h3><p class="et-empty">이 기간 ${label} 종목 없음</p></div>`;
    const qty = r => {
      if (kind === 'new') return '<small>신규</small>';
      if (kind === 'out') return '<small>전량</small>';
      if (r[5] == null) return '–';
      const pe = Math.abs(r[5]) < 0.5 && Math.abs(r[4]) >= th;
      return `${pctS(r[5], 1)}${pe ? '<small>가격효과</small>' : ''}`;
    };
    return `<div class="et-kind"><h3>${label} <span>${rows.length}종목, |변화| 큰 순</span></h3>
      <table><thead><tr><th>종목</th><th>현재 비중</th><th>이전 비중</th><th>변화(pp)</th><th title="1 CU 당 보유 수량의 변화율. 비중 변화가 매매 때문인지 주가 때문인지 보는 보조 지표">1CU 수량</th></tr></thead>
      <tbody>${rows.map(r => `<tr><td>${U.esc(r[1])}<small>${U.esc(r[0])}${r[6] ? `, 옛 이름 ${U.esc(r[6])}` : ''}</small></td>
        <td>${wS(r[3])}</td><td>${wS(r[2])}</td><td class="${dirCls(r[4])}">${ppS(r[4])}</td><td>${qty(r)}</td></tr>`).join('')}</tbody></table></div>`;
  }

  function chgView() {
    const th = D.params.threshold_pp;
    const cs = [...new Set(D.groups.flatMap(g => g.etfs))].filter(c => D.etfs[c].act)
      .filter(c => !st.q.trim() || D.etfs[c].n.toLowerCase().includes(st.q.trim().toLowerCase()) || c.includes(st.q.trim()));
    if (!cs.length) return '<p class="msg">설정 그룹에 액티브 ETF 가 없습니다.</p>';
    return cs.map(c => {
      const x = D.etfs[c], ch = x.ch && x.ch[st.k];
      const head = `<header><h2>${U.esc(x.n)} <span class="et-meta">${c} / ${U.esc(x.mgr || '운용사 모름')}</span></h2>
        <span class="et-dates">기준일 <b>${md(x.hold_asof)}</b> PDF / 비교일 <b>${md(ch && ch.cmp)}</b> PDF (${st.k}거래일 전 이하 가장 최근)${x.stale ? ' <b class="et-old">PDF 오래됨</b>' : ''}
        <a href="?view=cards#card-${c}" data-back="${c}">카드로 ↩</a></span></header>`;
      if (!ch || !ch.cmp) return `<section class="card et-chg" id="chg-${c}">${head}<p class="et-empty">비교할 이전 PDF 가 없습니다 (PDF 가 쌓인 기간이 ${st.k}거래일보다 짧거나 PDF 가 없음).</p></section>`;
      return `<section class="card et-chg" id="chg-${c}">${head}
        <div class="et-kinds">${KINDS.map(([k, l]) => kindTable(k, l, ch[k], th)).join('')}</div>
        <p class="et-note">변화(pp) = 기준일 비중 − 비교일 비중, 퍼센트포인트. 신규편입은 이전 비중이, 편출은 현재 비중이 없습니다.
          |변화| ${th.toFixed(2)}pp 미만 ${ch.flat}종목은 표에서 뺐습니다. 비중 변화에는 주가만 움직여 생긴 가격효과가 섞이므로 1CU 수량 변화를 함께 보세요.</p></section>`;
    }).join('');
  }

  // ---------- 그리기 ----------
  function filters() {
    const mgrs = [...new Set(Object.values(D.etfs).map(x => x.mgr).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'ko'));
    const view = pg.seg('view', [['cards', 'ETF 카드'], ['chg', '액티브 변화']]);
    const k = pg.seg('k', D.params.periods.map(p => [String(p), `${p}거래일`, `비교일 = 기준 PDF 에서 ${p}거래일 전`]));
    const search = `<input type="search" class="search" data-q="q" placeholder="ETF, 코드, 보유 종목" value="${U.esc(st.q)}" aria-label="검색">`;
    $('filters').innerHTML = st.view === 'cards'
      ? `<div class="frow">${view}${pg.seg('sort', SORTS)}<select data-sel="mgr" aria-label="운용사"><option value="">운용사 전체</option>${mgrs.map(m => `<option${m === st.mgr ? ' selected' : ''}>${U.esc(m)}</option>`).join('')}</select>
         ${pg.chk('act', '액티브만')}${search}</div><div class="frow"><span class="muted small">비교 기간</span>${k}</div>`
      : `<div class="frow">${view}<span class="muted small">비교 기간</span>${k}${search}</div>`;
  }

  function foot() {
    const miss = D.missing.length ? `<p class="et-missing">설정에는 있지만 KBJ 에 없는 코드: ${D.missing.join(', ')}</p>` : '';
    const del = D.delisted.length ? `<p class="et-missing">상장폐지로 뺀 ETF: ${D.delisted.map(d => `${U.esc(d[1])}(${d[0]}, ${d[2]})`).join(', ')}</p>` : '';
    $('foot').innerHTML = `${miss}${del}<p><b>자료 기준일</b> 가격 ${md(D.asof)} 종가 / 만든 시각 ${U.esc(D.built.replace('T', ' '))}</p>
      <p class="muted small">${D.notes.map(U.esc).join('. ')}. 액티브 여부는 KBJ 펀드 표를 먼저 쓰고, 없으면 이름의 '액티브' 표기로 판별합니다.
      Chart Book 의 Active ETFs Tracker 원본 양식은 확인하지 못해, 이 화면은 자체 명세(분류 4종, 현재, 이전 비중, pp 변화)를 기준으로 만들었습니다.</p>`;
  }

  function render(redrawFilters = true) {
    if (!D) return;
    if (redrawFilters) filters();
    $('body').innerHTML = st.view === 'chg' ? chgView() : cardsView();
  }

  function jump() {
    const id = location.hash.slice(1);
    if (id) document.getElementById(id)?.scrollIntoView({ block: 'start' });
  }

  document.addEventListener('click', e => {
    const more = e.target.closest('[data-more]');
    if (more) {
      const box = more.closest('.et-hold'), x = D.etfs[box.dataset.code];
      const open = more.getAttribute('aria-expanded') !== 'true';
      box.querySelectorAll('[data-extra]').forEach(li => { li.hidden = !open; });
      box.querySelector('[data-sum]').textContent = sumText(x, open ? x.top.length : Math.min(TOP_SHOW, x.top.length));
      more.setAttribute('aria-expanded', open);
      more.textContent = open ? '접기' : `더보기 (${x.top.length}개까지)`;
      return;
    }
    const go = e.target.closest('[data-go],[data-back]');
    if (go) {
      e.preventDefault();
      const toChg = !!go.dataset.go;
      history.replaceState(null, '', location.pathname + location.search + `#${toChg ? 'chg' : 'card'}-${go.dataset.go || go.dataset.back}`);
      pg.set({ view: toChg ? 'chg' : 'cards' });
      jump();
    }
  });

  (async () => {
    U.initTheme($('theme'));
    if (location.hash.startsWith('#chg-')) st.view = 'chg';
    try {
      D = await U.json('data/etf_track.json');
    } catch (e) {
      $('msg').textContent = `자료를 불러오지 못했습니다. (${e.message})`;
      return;
    }
    if (!D.params.periods.map(String).includes(st.k)) st.k = String(D.params.default_period);
    $('msg').hidden = true;
    pg.bind($('filters'));
    render();
    foot();
    jump();
  })();
})();
