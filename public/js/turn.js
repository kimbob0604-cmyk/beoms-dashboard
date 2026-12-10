// 정점·빈 수급 탭: data/turn.json (build_turn.py · turn.py) — 계획 docs/memo-roadmap.md S5
// - 정점 주의(공시): 유상증자·CB·EB·BW·최대주주 지분 양도 계약 공시가 있고 종가가 52주 고점의 -10% 안인 종목만
// - 셀온 후보: 직전 60거래일 +50% 넘게 오른 뒤, 거래대금이 직전 20일 평균의 5배 이상이면서 종가가 고가보다 5% 넘게 아래인 날
// - 소외주: 시총 1,000억 이상 · 52주 고점 -40% 아래 · 60일 평균 거래대금이 1년 평균의 절반 아래. 돌아서는 조짐이 있는 종목을 위로
// 맨 위: 결론 세 줄(자료로 만든 문장) + 차트(표본 위치 원그래프·소외주 시총 원그래프·셀온 날짜별 막대·소외주 업종 막대·낙폭×거래대금 산점도) (2026-12-10)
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
    const p = P(), ds = data.disc_stat;
    $('summary-head').innerHTML = `<b>조건 설명</b> <span class="muted small">세 칸이 어떤 종목을 모으는지 · 문턱값</span>`;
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
    if (!data.watch.length) {
      const ds = data.disc_stat;
      return `<div class="sec-title"><h2>정점 주의 · 공시</h2><span class="muted small">0종목</span></div>
        <section class="card tn-none"><p>지금은 조건에 맞는 종목이 없습니다.${ds && ds.stocks ? ` 최근 ${P().DISC_DAYS}일 자금 조달·지분 양도 공시 ${ds.stocks}종목 모두 52주 고점 ${(-P().NEAR_HIGH * 100).toFixed(0)}% 밖이고, 가장 가까운 종목도 ${pc(ds.closest)}입니다.` : ''}</p>
          <div class="tn-unc"><b>수집 안 됨</b> ${data.uncollected.map(u => `<span class="tn-chip tn-no" title="${U.esc(u.why)}">${U.esc(u.name)}</span>`).join('')}</div></section>`;
    }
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
        <p class="note">표본 ${data.n.toLocaleString('ko-KR')}종목 중 조건에 맞는 ${data.counts.empty}종목입니다.${data.halted?.length ? ` 최근 20거래일 거래대금이 0인 거래정지 종목 ${data.halted.length}개(${data.halted.map(h => U.esc(h.n)).join(' · ')})는 뺐습니다.` : ''} 거래대금은 일봉 거래대금 열(억원)${data.tv_calc ? `이고, 빈 칸 ${data.tv_calc}건은 종가 × 거래량으로 채웠습니다` : '을 그대로 썼습니다(빈 칸 0건, 종가 × 거래량 계산 안 함)'}.
          싸 보이는 종목이 아니라 아무도 안 보는 종목을 모은 것이라, 조짐이 없는 종목은 더 식을 수 있습니다. 참고용이며 매수·매도 신호가 아닙니다.</p>
      </section>`;
  }

  // ---------- 결론 ----------
  const top = (obj, k = 3) => Object.entries(obj).sort((a, b) => b[1] - a[1]).slice(0, k);
  const countBy = (rows, f) => rows.reduce((o, r) => { const k = f(r); if (k) o[k] = (o[k] || 0) + 1; return o; }, {});
  const names = (rows, k = 3) => rows.slice(0, k).map(r => Stock.link(r)).join(' · ');
  const share = x => `${Math.round(x / data.n * 100)}%`;

  function verdict() {
    const c = data.counts, p = P(), ds = data.disc_stat;
    const er = data.empty_rows, so = data.sellon;
    const hot = c.watch + c.sellon, cold = c.empty;
    const head = cold >= hot * 3 ? '과열보다 소외가 훨씬 넓은 장' : hot > cold ? '소외보다 과열 신호가 많은 장' : '과열과 소외가 함께 있는 장';
    const days = data.days || [...new Set(so.map(r => r.d))].sort();
    const last5 = new Set(days.slice(-5));
    const lastDay = days[days.length - 1];
    const soLast = so.filter(r => r.d === lastDay);
    const soSec = top(countBy(so, r => r.w), 2).map(([w, n]) => `${U.esc(w)} ${n}`).join(' · ');
    const erSec = top(countBy(er, r => r.w), 3).map(([w, n]) => `${U.esc(w)} ${n}`).join(' · ');
    const turned = er.filter(r => r.signs.length).sort((a, b) => b.mc - a.mc);
    const peakLine = c.watch
      ? `<b>${c.watch}종목</b> — ${names(data.watch)}`
      : `<b>없음</b> — 최근 ${p.DISC_DAYS}일 자금 조달·지분 양도 공시 ${ds?.stocks ?? 0}종목 모두 고점 ${(-p.NEAR_HIGH * 100).toFixed(0)}% 밖${ds?.closest != null ? ` (가장 가까운 ${pc(ds.closest)})` : ''}`;
    const sellLine = c.sellon
      ? `<b>${c.sellon}건</b> (최근 ${p.SCAN_DAYS}거래일) · 최근 5일 ${so.filter(r => last5.has(r.d)).length}건 · ${md(lastDay)} ${soLast.length}건${soLast.length ? ` ${names(soLast)}` : ''}${soSec ? ` · 많은 업종 ${soSec}` : ''}`
      : '<b>없음</b>';
    $('verdict').innerHTML = `
      <div class="tn-v-head"><span class="muted small">${md(data.date)} 종가 · 보통주 ${data.n.toLocaleString('ko-KR')}종목(시총 ${U.eok(p.MIN_MCAP)} 이상)</span>
        <h2>${head}</h2>
        <p class="muted small">과열 쪽(정점 주의·셀온) ${hot}건 vs 소외 쪽 ${cold}종목(표본의 ${share(cold)})</p></div>
      <div class="tn-kpis">
        <div><span>정점 주의</span><b>${c.watch}</b><small>공시 × 고점 근처</small></div>
        <div><span>셀온 후보</span><b class="${c.sellon ? 'up' : ''}">${c.sellon}</b><small>급등 뒤 거래대금 폭발·윗꼬리</small></div>
        <div><span>소외주</span><b class="down">${cold}</b><small>표본의 ${share(cold)}</small></div>
        <div><span>조짐 있는 소외주</span><b>${c.empty_turn}</b><small>소외주의 ${cold ? Math.round(c.empty_turn / cold * 100) : 0}%</small></div>
      </div>
      <ul class="tn-v-list">
        <li><span class="tn-v-k">정점 주의</span><span>${peakLine}</span></li>
        <li><span class="tn-v-k">셀온 후보</span><span>${sellLine}</span></li>
        <li><span class="tn-v-k">소외주</span><span><b>${cold}종목</b>${erSec ? ` · ${erSec} 순` : ''} · 돌아서는 조짐 ${c.empty_turn}종목${turned.length ? `, 시총 큰 순 ${names(turned)}` : ''}</span></li>
      </ul>`;
  }

  // ---------- 차트 ----------
  const tipAttr = html => `data-tip="${U.esc(html)}"`;

  // 원그래프(도넛): parts [이름, 값, 색]. 조각 사이 2px 틈, 가운데 큰 숫자
  function donut(parts, center, sub) {
    const R = 54, W = 16, C = 2 * Math.PI * R, total = parts.reduce((a, p) => a + p[1], 0) || 1, GAP = 2;
    let off = 0;
    const arcs = parts.filter(p => p[1] > 0).map(([label, v, color]) => {
      const len = v / total * C;
      const seg = `<circle r="${R}" cx="70" cy="70" fill="none" stroke="${color}" stroke-width="${W}"
        stroke-dasharray="${Math.max(len - GAP, 0.5)} ${C}" stroke-dashoffset="${-off}" transform="rotate(-90 70 70)"
        ${tipAttr(`<b>${label}</b><br>${v.toLocaleString('ko-KR')}종목 · ${Math.round(v / total * 100)}%`)} class="tn-hit"/>`;
      off += len;
      return seg;
    }).join('');
    const legend = parts.map(([label, v, color]) => `<li><i style="background:${color}"></i><span>${label}</span>
      <b>${v.toLocaleString('ko-KR')}</b><small class="muted">${Math.round(v / total * 100)}%</small></li>`).join('');
    return `<div class="tn-donut"><svg viewBox="0 0 140 140" role="img">${arcs}
        <text x="70" y="68" text-anchor="middle" class="tn-d-big">${center}</text>
        <text x="70" y="86" text-anchor="middle" class="tn-d-sub">${sub}</text></svg>
      <ul class="tn-legend">${legend}</ul></div>`;
  }

  function vizPosition() {
    const c = data.counts;
    const hotStocks = new Set([...data.watch.map(r => r.c), ...data.sellon.map(r => r.c)]).size;
    const rest = Math.max(data.n - hotStocks - c.empty, 0);
    return `<article class="card tn-vc">
      <h3>표본 ${data.n.toLocaleString('ko-KR')}종목의 위치</h3>
      ${donut([['과열 쪽 (정점·셀온)', hotStocks, 'var(--up)'], ['소외주 · 조짐 있음', c.empty_turn, 'var(--inv-org)'],
        ['소외주 · 조짐 없음', c.empty - c.empty_turn, 'var(--down)'], ['나머지', rest, 'var(--tm-flat)']], share(c.empty), '소외주 비중')}
      <p class="note">종목 수 기준. 한 종목이 정점과 소외에 같이 들 수는 없습니다(고점 근처 vs 고점 −40% 아래).</p></article>`;
  }

  function vizCap() {
    const er = data.empty_rows;
    const b = [['1조 이상', r => r.mc >= 10000, 100], ['3천억~1조', r => r.mc >= 3000 && r.mc < 10000, 62], [`${U.eok(P().MIN_MCAP)}~3천억`, r => r.mc < 3000, 32]];
    const parts = b.map(([l, f, pct]) => [l, er.filter(f).length, `color-mix(in srgb, var(--down) ${pct}%, var(--card))`]);
    const big = er.filter(r => r.mc >= 10000).sort((a, b2) => b2.mc - a.mc);
    return `<article class="card tn-vc">
      <h3>소외주 ${er.length}종목의 시총 구간</h3>
      ${donut(parts, er.length.toLocaleString('ko-KR'), '소외주')}
      <p class="note">1조 이상 소외주 ${big.length}종목${big.length ? `: ${names(big, 4)}` : ''}</p></article>`;
  }

  function vizSellon() {
    const days = data.days || [...new Set(data.sellon.map(r => r.d))].sort();
    const by = {};
    for (const r of data.sellon) (by[r.d] ||= []).push(r);
    const max = Math.max(1, ...days.map(d => (by[d] || []).length));
    const W = 300, H = 120, B = 18, bw = W / days.length;
    const bars = days.map((d, i) => {
      const rs = by[d] || [], h = rs.length / max * (H - B - 14);
      const x = i * bw + 2, y = H - B - h;
      const tip = `<b>${md(d)} 셀온 후보 ${rs.length}건</b>${rs.length ? '<br>' + rs.map(r => `${U.esc(r.n)} +${Math.round(r.run * 100)}% 뒤 ${r.x.toFixed(1)}배`).join('<br>') : ''}`;
      return `<g class="tn-hit" ${tipAttr(tip)}><rect x="${i * bw}" y="0" width="${bw}" height="${H - B}" fill="transparent"/>
        ${rs.length ? `<rect x="${x}" y="${y}" width="${bw - 4}" height="${h}" rx="3" fill="var(--up)"/>
        <text x="${x + (bw - 4) / 2}" y="${y - 3}" text-anchor="middle" class="tn-ax">${rs.length}</text>` : ''}</g>`;
    }).join('');
    const ticks = days.map((d, i) => (i % 5 === 0 || i === days.length - 1)
      ? `<text x="${i * bw + bw / 2}" y="${H - 4}" text-anchor="middle" class="tn-ax">${md(d)}</text>` : '').join('');
    return `<article class="card tn-vc">
      <h3>셀온 후보 날짜별 건수 <span class="muted small">최근 ${days.length}거래일 · 종목당 가장 최근 날</span></h3>
      <svg viewBox="0 0 ${W} ${H}" class="tn-svg" role="img"><line x1="0" x2="${W}" y1="${H - B}" y2="${H - B}" class="tn-base"/>${bars}${ticks}</svg>
      <p class="note">막대에 올리면 그날 종목. 거래량이 터지는 이벤트 전에는 셀온이 잘 안 나옵니다.</p></article>`;
  }

  function vizSectors() {
    const er = data.empty_rows, g = {};
    for (const r of er) if (r.w) { const o = (g[r.w] ||= { n: 0, t: 0 }); o.n++; if (r.signs.length) o.t++; }
    const rows = Object.entries(g).sort((a, b) => b[1].n - a[1].n).slice(0, 10);
    const max = Math.max(1, ...rows.map(([, o]) => o.n));
    const body = rows.map(([w, o]) => `<button class="tn-hb tn-hit" data-w="${U.esc(w)}" ${tipAttr(`<b>${U.esc(w)}</b><br>소외주 ${o.n}종목 · 조짐 있음 ${o.t}<br>누르면 이 업종만`)}>
        <span class="tn-hb-l">${U.esc(w)}</span>
        <span class="tn-hb-bar"><i class="t" style="width:${o.t / max * 100}%"></i><i class="n" style="width:${(o.n - o.t) / max * 100}%"></i></span>
        <b>${o.n}</b></button>`).join('');
    return `<article class="card tn-vc">
      <h3>소외주가 많은 업종 <span class="muted small">상위 10 · 누르면 아래 표를 그 업종으로</span></h3>
      <div class="tn-hbs">${body}</div>
      <ul class="tn-legend inline"><li><i style="background:var(--inv-org)"></i><span>조짐 있음</span></li><li><i style="background:var(--down)"></i><span>조짐 없음</span></li></ul></article>`;
  }

  function vizScatter() {
    const er = data.empty_rows, p = P();
    const W = 720, H = 250, L = 36, Bm = 26, T = 8, R = 8;
    const xmin = -1, xmax = p.EMPTY_DD, ymax = p.EMPTY_TV;
    const X = v => L + (Math.min(Math.max(v, xmin), xmax) - xmin) / (xmax - xmin) * (W - L - R);
    const Y = v => T + (1 - Math.min(Math.max(v, 0), ymax) / ymax) * (H - T - Bm);
    const rad = mc => Math.max(3, Math.min(10, Math.sqrt(mc / 1000) * 1.6));
    const pts = er.slice().sort((a, b) => b.mc - a.mc).map(r => {
      const on = r.signs.length > 0;
      const tip = `<b>${U.esc(r.n)}</b> ${U.esc(r.w || '')}<br>시총 ${U.eok(r.mc)} · 고점 대비 ${pc(r.dd, 1)}<br>거래대금 60일 ÷ 1년 ${(r.r60 * 100).toFixed(0)}%${on ? `<br>조짐: ${r.signs.map(k => data.signs[k] || k).join(' · ')}` : ''}`;
      return `<circle cx="${X(r.dd).toFixed(1)}" cy="${Y(r.r60).toFixed(1)}" r="${rad(r.mc).toFixed(1)}" class="tn-dot${on ? ' on' : ''} tn-hit" data-c="${r.c}" ${tipAttr(tip)}/>`;
    }).join('');
    const xt = [-1, -0.8, -0.6, p.EMPTY_DD].map(v => `<text x="${X(v)}" y="${H - 8}" text-anchor="middle" class="tn-ax">${pc(v)}</text>
      <line x1="${X(v)}" x2="${X(v)}" y1="${T}" y2="${H - Bm}" class="tn-grid"/>`).join('');
    const yt = [0, 0.25, 0.5].filter(v => v <= ymax).map(v => `<text x="${L - 5}" y="${Y(v) + 3}" text-anchor="end" class="tn-ax">${(v * 100).toFixed(0)}%</text>
      <line x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}" class="tn-grid"/>`).join('');
    return `<article class="card tn-vc wide">
      <h3>소외주 낙폭 × 거래대금 <span class="muted small">점 크기 = 시총 · 왼쪽 아래일수록 깊이 빠지고 거래도 마름 · 누르면 종목</span></h3>
      <svg viewBox="0 0 ${W} ${H}" class="tn-svg" role="img">${xt}${yt}${pts}
        <text x="${W - R}" y="${H - Bm - 4}" text-anchor="end" class="tn-ax">52주 고점 대비 →</text>
        <text x="${L + 4}" y="${T + 10}" class="tn-ax">↑ 60일 ÷ 1년 거래대금</text></svg>
      <ul class="tn-legend inline"><li><i style="background:var(--inv-org)"></i><span>조짐 있음 ${data.counts.empty_turn}</span></li><li><i style="background:var(--down)"></i><span>조짐 없음 ${data.counts.empty - data.counts.empty_turn}</span></li></ul></article>`;
  }

  function viz() {
    $('viz').innerHTML = vizPosition() + vizCap() + vizSellon() + vizSectors() + vizScatter();
  }

  // 차트 공용 말풍선
  const tip = $('tip');
  document.addEventListener('mousemove', e => {
    const t = e.target.closest && e.target.closest('[data-tip]');
    if (!t || !$('viz').contains(t)) { tip.hidden = true; return; }
    tip.innerHTML = t.dataset.tip;
    tip.hidden = false;
    const x = Math.min(e.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
    const y = e.clientY + 16 + tip.offsetHeight > window.innerHeight ? e.clientY - tip.offsetHeight - 10 : e.clientY + 16;
    tip.style.left = `${x}px`;
    tip.style.top = `${y}px`;
  });
  $('viz').addEventListener('click', e => {
    const d = e.target.closest('[data-c]');
    if (d) { const r = data.empty_rows.find(x => x.c === d.dataset.c); if (r) Stock.open(r.c, r); return; }
    const w = e.target.closest('[data-w]');
    if (w) { pg.set({ q: w.dataset.w, more: '' }); $('empty').scrollIntoView({ behavior: 'smooth' }); }
  });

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
  try { $('summary-box').open = localStorage.getItem('tnRulesOpen') === '1'; } catch (e) {}
  $('summary-box').addEventListener('toggle', () => { try { localStorage.setItem('tnRulesOpen', $('summary-box').open ? '1' : ''); } catch (e) {} });

  (async () => {
    try {
      data = await U.json('data/turn.json');
    } catch (e) {
      $('msg').textContent = `자료를 불러오지 못했습니다. (${e.message})`;
      return;
    }
    $('msg').hidden = true;
    verdict();
    viz();
    summary();
    render();
    foot();
  })();
})();
