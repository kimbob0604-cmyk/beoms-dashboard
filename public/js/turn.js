// 정점·빈 수급 탭: data/turn.json (build_turn.py · turn.py) — 계획 docs/memo-roadmap.md S5
// - 정점 주의(공시): 유상증자·CB·EB·BW·최대주주 지분 양도 계약 공시가 있고 종가가 52주 고점의 -10% 안인 종목만
// - 셀온 후보: 직전 60거래일 +50% 넘게 오른 뒤, 거래대금이 직전 20일 평균의 5배 이상이면서 종가가 고가보다 5% 넘게 아래인 날
// - 소외주: 시총 1,000억 이상 · 52주 고점 -40% 아래 · 60일 평균 거래대금이 1년 평균의 절반 아래. 돌아서는 조짐이 있는 종목을 위로
// 점수를 합치지 않는다. 문턱값은 turn.json 의 params 를 그대로 화면 설명에 쓴다. 참고용이며 매도 신호가 아니다
(() => {
  const SORTS = {
    mc: ['시총 순', r => r.mc],
    dry: ['거래대금 마른 순', r => -r.r60],
    dd: ['낙폭 큰 순', r => -r.dd],
  };
  const DEFAULTS = { mk: 'all', sort: 'mc', turn: '', q: '', more: '' };
  const SHOW = 60;

  const $ = id => document.getElementById(id);
  const pg = U.page(DEFAULTS, () => render());
  const st = pg.state;
  let data = null;

  const md = d => `${+d.slice(5, 7)}/${+d.slice(8, 10)}`;
  const pc = (v, nd = 0) => (v == null ? '–' : `${v > 0 ? '+' : ''}${(v * 100).toFixed(nd)}%`);
  const P = () => data.params;

  function match(r) {
    const q = st.q.trim().toLowerCase();
    if (st.mk !== 'all' && r.mk !== st.mk) return false;
    return !q || r.n.toLowerCase().includes(q) || r.c.includes(q) || (r.w || '').toLowerCase().includes(q);
  }

  function nameCell(r) {
    return `<td class="name-cell">${Stock.link(r)}
      <small class="muted">${r.w ? `${U.esc(r.w)} · ` : ''}시총 ${U.eok(r.mc)}</small></td>`;
  }

  // POR = 시총 ÷ 내년 영업이익 추정 (계산식을 숫자로)
  function porCell(r) {
    if (r.op == null) return '<td><span class="muted">컨센서스 없음</span></td>';
    if (r.loss) return `<td><b>적자</b><small class="muted">내년 영업이익 추정 ${U.eok(r.op)}</small></td>`;
    return `<td>POR <b>${U.mult(r.por)}</b><small class="muted">시총 ${U.eok(r.mc)} ÷ 영업이익 ${U.eok(r.op)}</small></td>`;
  }

  function filters() {
    $('filters').innerHTML = `<div class="frow">
        ${pg.seg('mk', [['all', '전체'], ['KOSPI', '코스피'], ['KOSDAQ', '코스닥']])}
        ${pg.seg('sort', Object.entries(SORTS).map(([k, [l]]) => [k, l]))}
        ${pg.chk('turn', '돌아서는 조짐 있는 소외주만', '거래대금 회복 · 추정 상향 · 60일 신고가 중 하나라도 있는 종목')}
      </div>
      <div class="frow"><input type="search" data-q="q" placeholder="종목명·코드·업종 검색" value="${U.esc(st.q)}" autocomplete="off"></div>`;
  }

  function summary() {
    const c = data.counts, p = P(), ds = data.disc_stat;
    $('summary-head').innerHTML = `<b>${md(data.date)} 종가 기준</b> · 보통주 ${data.n.toLocaleString('ko-KR')}종목(시총 ${U.eok(p.MIN_MCAP)} 이상) 중
      정점 주의 <b>${c.watch}</b>종목 · 셀온 후보 <b>${c.sellon}</b>건 · 소외주 <b>${c.empty}</b>종목(조짐 있는 <b>${c.empty_turn}</b>)`;
    $('summary').innerHTML = `<ul class="tn-rules">
      <li><b>정점 주의</b> — 최근 ${p.DISC_DAYS}일 안에 유상증자·전환사채·교환사채·신주인수권부사채 결정 또는 최대주주 지분 양도 계약 공시가 나왔고,
        종가가 52주(${p.YEAR}거래일) 고점의 ${(-p.NEAR_HIGH * 100).toFixed(0)}% 안에 있는 종목. 자회사·종속회사·정정·철회 공시는 뺍니다.</li>
      <li><b>셀온 후보</b> — 그날 전까지 ${p.RUN_DAYS}거래일 +${(p.RUN_MIN * 100).toFixed(0)}% 넘게 오른 뒤, 거래대금이 직전 ${p.TV_BASE}일 평균의 ${p.TV_X}배 이상이면서
        종가가 그날 고가보다 ${(p.TAIL_MIN * 100).toFixed(0)}% 넘게 아래(윗꼬리)인 날. 최근 ${p.SCAN_DAYS}거래일 안에 난 날만 봅니다.
        메모: 거래량이 터지는 이벤트 전에는 셀온이 안 나온다.</li>
      <li><b>소외주</b> — 시총 ${U.eok(p.MIN_MCAP)} 이상, 52주 고점 대비 ${(p.EMPTY_DD * 100).toFixed(0)}% 아래, 최근 ${p.TV_SHORT}거래일 평균 거래대금이
        1년(${p.YEAR}거래일) 평균의 ${(p.EMPTY_TV * 100).toFixed(0)}% 아래. 조짐(최근 ${p.TURN_SHORT}일 거래대금이 ${p.TV_SHORT}일 평균의 ${p.TURN_X}배 이상 ·
        내년 영업이익 추정 1개월 +${(p.REV_MIN * 100).toFixed(0)}% 이상 · ${p.NEW_HIGH_DAYS}일 신고가)이 있는 종목을 위로 올립니다.</li>
      ${ds && ds.stocks ? `<li class="muted">공시 쪽 확인: 창 안에 해당 공시가 있던 종목 ${ds.stocks}개 중 52주 고점 ${(-p.NEAR_HIGH * 100).toFixed(0)}% 안은 ${ds.near}개
        (가장 고점에 가까운 종목은 ${pc(ds.closest)}). 자금 조달 공시는 주가가 많이 빠진 회사에서 나오는 경우가 많아 0건인 날이 흔합니다.</li>` : ''}
    </ul>`;
  }

  function discChip(z) {
    return `<span class="tn-chip tn-${z.k}" title="${U.esc(z.t)}">${U.esc(data.kinds[z.k] || z.k)} <i>${md(z.d)}</i></span>`;
  }

  function watchSection() {
    const rows = data.watch.filter(match);
    const body = rows.map(r => `<tr ${Stock.hintAttr(r)}>${nameCell(r)}
      <td class="tn-chips">${r.disc.map(discChip).join('')}</td>
      <td class="num"><b class="${U.cls(r.dd)}">${pc(r.dd, 1)}</b><small class="muted">52주 고점 대비</small></td>
      ${porCell(r)}</tr>`).join('');
    return `<div class="sec-title"><h2>정점 주의 · 공시</h2>
        <span class="muted small">${rows.length}종목 · 최근 ${P().DISC_DAYS}일 공시 × 52주 고점 ${(-P().NEAR_HIGH * 100).toFixed(0)}% 안</span></div>
      <section class="card"><div class="tbl-wrap"><table class="tbl" data-nosort>
        <thead><tr><th>종목</th><th>공시 (최근 순)</th><th>주가 위치</th><th>밸류</th></tr></thead>
        <tbody>${body || `<tr><td colspan="4" class="muted empty">지금은 조건에 맞는 종목이 없습니다</td></tr>`}</tbody></table></div>
        <div class="tn-unc"><b>수집 안 됨</b> ${data.uncollected.map(u => `<span class="tn-chip tn-no" title="${U.esc(u.why)}">${U.esc(u.name)}</span>`).join('')}
          <small class="muted">— 이 칸은 이미 받는 공시에서만 찾습니다. 위 항목은 받는 곳이 없거나 방향을 알 수 없어 비어 있습니다 (칩에 올려 보면 이유).</small></div>
      </section>`;
  }

  function sellonSection() {
    const rows = data.sellon.filter(match);
    const body = rows.map(r => `<tr ${Stock.hintAttr(r)}>${nameCell(r)}
      <td>${md(r.d)}${r.times > 1 ? `<small class="muted">${r.times}번째 날 중 마지막</small>` : ''}</td>
      <td class="num"><b class="up">${pc(r.run)}</b><small class="muted">전날까지 ${P().RUN_DAYS}거래일</small></td>
      <td class="num"><b>${r.x.toFixed(1)}배</b><small class="muted">거래대금 ${U.eok(r.tv)}</small></td>
      <td class="num"><b class="down">${pc(r.tail, 1)}</b><small class="muted">종가 vs 고가</small></td>
      <td class="num"><b class="${U.cls(r.dd)}">${pc(r.dd, 1)}</b><small class="muted">52주 고점 대비</small></td>
      ${porCell(r)}</tr>`).join('');
    return `<div class="sec-title"><h2>셀온 후보 · 거래대금 클라이맥스</h2>
        <span class="muted small">${rows.length}건 · 최근 ${P().SCAN_DAYS}거래일 · 종목당 가장 최근 날</span></div>
      <section class="card"><div class="tbl-wrap"><table class="tbl" data-nosort>
        <thead><tr><th>종목</th><th>그날</th><th>급등 뒤</th><th>거래대금 폭발</th><th>윗꼬리</th><th>주가 위치</th><th>밸류</th></tr></thead>
        <tbody>${body || `<tr><td colspan="7" class="muted empty">해당 종목 없음</td></tr>`}</tbody></table></div>
        <p class="note">거래대금 배수 = 그날 거래대금 ÷ 직전 ${P().TV_BASE}거래일 평균. 윗꼬리 = 종가 ÷ 그날 고가 − 1. 과거에 이 조건이 맞았던 뒤 주가를 센 통계는 아직 쌓지 않았습니다 — 후보를 보는 눈일 뿐 매도 신호가 아닙니다.</p>
      </section>`;
  }

  function signChip(k) {
    return `<span class="tn-chip tn-sign" title="${U.esc(data.signs[k] || k)}">${U.esc(data.signs[k] || k)}</span>`;
  }

  function emptySection() {
    const key = SORTS[st.sort][1];
    let rows = data.empty_rows.filter(match);
    if (st.turn) rows = rows.filter(r => r.signs.length);
    rows = rows.slice().sort((a, b) => (b.signs.length > 0) - (a.signs.length > 0) || key(b) - key(a) || b.mc - a.mc);
    const shown = st.more ? rows : rows.slice(0, SHOW);
    const body = shown.map(r => `<tr ${Stock.hintAttr(r)}>${nameCell(r)}
      <td class="num"><b class="down">${pc(r.dd, 1)}</b><small class="muted">52주 고점 대비</small></td>
      <td class="num"><b>${(r.r60 * 100).toFixed(0)}%</b><small class="muted">${P().TV_SHORT}일 ${r.t60.toFixed(1)}억 ÷ 1년 ${r.t1y.toFixed(1)}억</small></td>
      <td class="tn-chips">${r.signs.map(signChip).join('') || '<span class="muted">–</span>'}
        <small class="muted">${r.r20 != null ? `20일 ÷ 60일 거래대금 ${r.r20.toFixed(2)}배` : ''}${r.m1 != null ? ` · 추정 1개월 ${pc(r.m1, 1)}` : ''}</small></td>
      ${porCell(r)}</tr>`).join('');
    const more = rows.length > SHOW ? `<button class="linkish tn-more">${st.more ? '접기' : `나머지 ${rows.length - SHOW}종목 더 보기`}</button>` : '';
    return `<div class="sec-title"><h2>소외주 · 수급이 빈 곳</h2>
        <span class="muted small">${rows.length}종목 · 조짐 있는 종목 먼저, 안에서는 ${SORTS[st.sort][0]}</span></div>
      <section class="card"><div class="tbl-wrap"><table class="tbl" data-nosort>
        <thead><tr><th>종목</th><th>낙폭</th><th>거래대금 (60일 ÷ 1년)</th><th>돌아서는 조짐</th><th>밸류</th></tr></thead>
        <tbody>${body || `<tr><td colspan="5" class="muted empty">해당 종목 없음</td></tr>`}</tbody></table></div>
        ${more}
        <p class="note">표본 ${data.n.toLocaleString('ko-KR')}종목 중 조건에 맞는 ${data.counts.empty}종목입니다. 거래대금은 일봉 거래대금 열(억원)${data.tv_calc ? `이고, 빈 칸 ${data.tv_calc}건은 종가 × 거래량으로 채웠습니다` : '을 그대로 썼습니다(빈 칸 0건, 종가 × 거래량 계산 안 함)'}.
          싸 보이는 종목이 아니라 아무도 안 보는 종목을 모은 것이라, 조짐이 없는 종목은 더 식을 수 있습니다. 참고용이며 매수·매도 신호가 아닙니다.</p>
      </section>`;
  }

  function foot() {
    const s = data.src;
    $('foot').innerHTML = `<p><b>자료 기준일</b> · 시세 ${md(s.price)} · 공시 ${s.disc ? md(s.disc) : '–'} · 수급(업종) ${md(s.flow)} · 컨센서스 ${md(s.growth)}</p>
      <p>정점 주의는 점수를 합치지 않고 조건을 문장으로 건 것입니다. 가격은 권리락을 반영한 종가 기준이고, 52주 고점·60일 신고가도 종가로 봅니다.
        POR = 시총 ÷ 내년 영업이익 추정(FnGuide 컨센서스). 참고용이며 매도·매수 신호가 아닙니다.</p>`;
  }

  function render() {
    filters();
    $('peak').innerHTML = watchSection() + sellonSection();
    $('empty').innerHTML = emptySection();
  }

  pg.bind($('filters'));
  U.initTheme($('theme'));
  $('empty').addEventListener('click', e => { if (e.target.closest('.tn-more')) pg.set({ more: st.more ? '' : '1' }); });
  try { $('summary-box').open = (localStorage.getItem('tnSummaryOpen') ?? '1') === '1'; } catch (e) {}
  $('summary-box').addEventListener('toggle', () => { try { localStorage.setItem('tnSummaryOpen', $('summary-box').open ? '1' : ''); } catch (e) {} });

  (async () => {
    try {
      data = await U.json('data/turn.json');
    } catch (e) {
      $('msg').textContent = `자료를 불러오지 못했습니다. (${e.message})`;
      return;
    }
    $('msg').hidden = true;
    summary();
    render();
    foot();
  })();
})();
