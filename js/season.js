// 계절성 판: data/season.json (build_season.py · season.py). 계획 docs/memo-roadmap.md S1
// - 맨 위: 이번 달·다음 달에 볼 것 (브라우저 날짜 기준 달 → 시장 달력·업종 표·가설·연간 달력에서 그 달 것만 모은다)
// - 1 시장 달력: 코스피·코스닥 월 수익률 (월말 종가 ÷ 전달 월말 종가 − 1)
// - 2 업종 × 달: 업종 평균 초과수익(같은 시장 지수 대비)을 해마다 구해 중앙값·적중률·n
// - 3 메모 가설 H1~H6: 식·표본·결과 숫자와 "숫자로는 맞음/약함/반대" (문턱은 season.py 상수, JSON cfg)
// - 4 연간 달력: season_calendar.json
// 점수 합산 없음. 과거 통계는 참고용 — 매매 신호가 아니다.
(() => {
  const DEFAULTS = { idx: 'KOSPI', sv: 'med', q: '' };
  const V = {
    '맞음': ['숫자로는 맞음', 'ok'], '약함': ['숫자로는 약함', 'weak'], '반대': ['숫자로는 반대', 'no'],
    '표본 부족': ['표본 부족', 'na'], '자료 없음': ['자료 없음', 'na'],
  };
  const MON = m => `${m}월`;
  const $ = id => document.getElementById(id);
  const pg = U.page(DEFAULTS, (patch, typing) => (typing ? renderSectors() : render()));
  const st = pg.state;
  let data = null, H = {};

  const pct = (v, nd = 1) => U.pct(v, nd);
  const pp = (v, unit = '%p') => (v == null ? '–' : `${v > 0 ? '+' : ''}${(v * 100).toFixed(1)}${unit}`);
  const rate = v => (v == null ? '–' : `${Math.round(v * 100)}%`);
  const b = (v, f = pct) => `<b class="${U.cls(v)}">${f(v)}</b>`;
  const heat = (v, max = 6) => `background:color-mix(in srgb, ${Plot.heat(v == null ? null : v * 100, max)} 55%, var(--card))`;
  const kstMonth = () => new Date(Date.now() + (new Date().getTimezoneOffset() + 540) * 60000).getMonth() + 1;   // 한국 시각 기준 달

  // ---------- 가설 설명 (식은 cfg 의 문턱으로 채운다) ----------
  function meta() {
    const c = data.cfg, e = c.eff;
    const th = (eff, unit) => `효과 ≥ ${(eff * 100).toFixed(0)}${unit} 이고 적중률 ≥ ${rate(c.hit_min)} → 맞음 · 효과 ≤ −${(eff * 100).toFixed(0)}${unit} 이고 적중률 ≤ ${rate(1 - c.hit_min)} → 반대 · 그 밖 → 약함 · n < ${c.n_min} → 표본 부족`;
    return {
      H1: { memo: '5월(1분기 발표) 실적주는 좋고, 8월(2분기 발표)은 나쁘다', m: [5, 8],
        f: `상회 = 실적 발표 덱의 동반·영업이익·매출 서프(예상 대비 매출 +5%·영업이익 +10% 넘게). 반응일 D+20 초과수익 = (반응일 20거래일 뒤 종가 ÷ 반응일 전 거래일 종가 − 1) − 같은 시장 지수 같은 기간. 효과 = 해마다 [5월 반응 상회 종목 중앙값 − 8월 중앙값]의 중앙값, 적중률 = 5월이 더 좋았던 해 비율`,
        th: th(e.evt, '%p') },
      H2: { memo: '7·8·9월 장이 약하다', m: [7, 8, 9],
        f: '지수 월 수익률. 효과 = 해마다 [7~9월 외 달 평균 − 7~9월 평균]의 중앙값, 적중률 = 7~9월이 더 나빴던 해 비율', th: th(e.month, '%p/월') },
      H3: { memo: '상반기 주도주는 9~11월에 팔린다 / 이미 많이 빠진 주식이 가을에 잘 된다', m: [6, 9, 10, 11],
        f: `해마다 6월 말 시총 ${U.eok(c.h3_min_mc)} 이상 종목을 1~6월 수익률로 줄 세워 상위·하위 ${rate(c.h3_q)} → 9~11월 수익률 − 같은 시장 지수 9~11월 수익률의 중앙값. 6월 말까지 아는 값으로만 나눈다(7~8월은 건너뛴다). 효과(주도주) = −상위 그룹 값, 효과(빠진 주식) = 하위 그룹 값`,
        th: th(e.win, '%p') },
      H4: { memo: '9~1월은 테마주, 2~7월은 실적주', m: [9, 2],
        f: `월 스프레드 = 소형(코스닥, 전달 말 시총 ${U.eok(c.h4_kq_min_mc)} 이상 동일가중) − 대형(코스피 전달 말 시총 상위 ${c.h4_top} 동일가중). 시즌 = 9월~다음 해 1월 vs 다음 해 2~7월. 효과 = 시즌마다 [9~1월 월평균 − 2~7월 월평균]의 중앙값. 테마주를 소형주로 대신 본 근사다`,
        th: th(e.month, '%p/월') },
      H5: { memo: '가을부터 바이오·로봇 (1월 JP모건 헬스케어·CES 앞)', m: [9, 10, 11, 12, 1],
        f: `바구니 월 초과수익 = 전달 말 시총 ${U.eok(c.min_mc)} 이상 종목의 (월 수익률 − 같은 시장 지수) 단순 평균. 효과 = 시즌마다 9월~다음 해 1월 다섯 달 합의 중앙값. 바이오 = WICS ${c.bio.join('·')}, 로봇 = 이름으로 고른 ${data.n.robots}종목(WICS 에 로봇 업종이 없다). 그달 자격 종목 ${c.min_members}개 미만이면 그 시즌은 뺀다`,
        th: th(e.win, '%p') },
      H6: { memo: '9~11월에 상장한 대형 IPO', m: [9, 10, 11],
        f: `범스 IPO 상장 통계(공모금액 ${U.eok(c.ipo_big)} 이상). 60거래일 초과수익 = 공모가 대비 60거래일 뒤 수익률 − 같은 시장 지수. 효과 = 해마다 [9~11월 상장 중앙값 − 다른 달 상장 중앙값]의 중앙값`,
        th: th(e.ipo, '%p') },
    };
  }

  function vchip(v) {
    const [t, k] = V[v] || [v, 'na'];
    return `<span class="sn-v sn-v-${k}">${t}</span>`;
  }

  function testLine(t) {
    return `<div class="sn-test">${vchip(t.v)}<span>${U.esc(t.label)}</span>
      <span class="sn-num">효과 <b class="${U.cls(t.e)}">${pp(t.e, t.unit)}</b> <small>(문턱 ±${(t.eff * 100).toFixed(0)}${t.unit})</small>
      · 적중 <b>${rate(t.h)}</b> <small>(문턱 ${rate(data.cfg.hit_min)})</small> · n <b>${t.n}</b></span></div>`;
  }

  // ---------- 맨 위: 이번 달·다음 달 ----------
  function monthBox(m, label) {
    const mk = ['KOSPI', 'KOSDAQ'].map(code => {
      const x = data.market[code].months[m - 1];
      const now = x.now != null ? ` · 올해 ${b(x.now)}${x.now_part ? ' <small class="muted">진행 중</small>' : ''}` : '';
      return `<li><b>${data.idx_name[code]}</b> 중앙값 ${b(x.med)} · 오른 해 ${rate(x.up)} <small class="muted">(n ${x.n})</small>${now}</li>`;
    }).join('');
    const rows = data.sectors.map(r => ({ w: r.w, c: r.cells[m - 1] })).filter(r => r.c.n >= data.cfg.n_min && r.c.med != null)
      .sort((a, z) => z.c.med - a.c.med);
    const sec = list => list.map(r => `<span class="sn-tag">${U.esc(r.w)} ${b(r.c.med)} <small>오른 해 ${rate(r.c.up)}·n ${r.c.n}</small></span>`).join('');
    const cal = data.calendar.filter(x => x.m === m)
      .map(x => `<li><span class="sn-k sn-k-${U.esc(x.k)}">${U.esc(x.k)}</span> <b>${U.esc(x.t)}</b> <small class="muted">${U.esc(x.d || '')}</small></li>`).join('');
    const hy = data.hyp.filter(h => H[h.id].m.includes(m))
      .map(h => `<li><a href="#hyp-${h.id}"><b>${h.id}</b> ${U.esc(H[h.id].memo)}</a> ${h.na ? vchip('자료 없음') : h.tests.map(t => vchip(t.v)).join(' ')}</li>`).join('');
    return `<div class="sn-mbox">
      <h3>${MON(m)} <small class="muted">${label}</small></h3>
      <ul class="sn-li">${mk}</ul>
      <div class="sn-sub">업종 강했던 달 <small class="muted">(초과수익 중앙값 위 3)</small></div><div class="sn-tags">${sec(rows.slice(0, 3)) || '<span class="muted">–</span>'}</div>
      <div class="sn-sub">약했던 달 <small class="muted">(아래 3)</small></div><div class="sn-tags">${sec(rows.slice(-3).reverse()) || '<span class="muted">–</span>'}</div>
      ${cal ? `<div class="sn-sub">일정</div><ul class="sn-li">${cal}</ul>` : ''}
      ${hy ? `<div class="sn-sub">메모 가설</div><ul class="sn-li">${hy}</ul>` : ''}
    </div>`;
  }

  function renderNow() {
    const m = kstMonth(), n = m % 12 + 1;
    $('now').innerHTML = `<div class="sn-now-head"><h2>이번 달·다음 달에 볼 것</h2>
      <span class="muted small">지수 ${data.start}년~ · 업종 n = 해 수 · 참고용 (매매 신호가 아닙니다)</span></div>
      <div class="sn-mboxes">${monthBox(m, '이번 달')}${monthBox(n, '다음 달')}</div>`;
  }

  // ---------- 1. 시장 달력 ----------
  function renderMarket() {
    const code = st.idx, mk = data.market[code], ms = mk.months;
    $('market-sub').textContent = `${data.start}년~${data.idx_full.slice(0, 4)}년 ${+data.idx_full.slice(5)}월 · 월말 종가 기준 · ${data.idx_date} 까지`;
    $('filters').innerHTML = `<div class="frow">${pg.seg('idx', [['KOSPI', '코스피'], ['KOSDAQ', '코스닥']])}</div>`;
    // 막대 = 달별 중앙값 (아래 표에는 중앙값 줄을 두지 않는다 — 같은 값), 점선 = 올해
    Plot.chart($('market-chart'), {
      n: 12, height: 190, uid: 'snm',
      panes: [{ h: 1, zero: true, label: `막대 = 중앙값 · 점선 = ${data.year}년`, fmt: v => `${v.toFixed(1)}%`, series: [
        { type: 'bar', values: ms.map(x => (x.med == null ? null : x.med * 100)), cls: i => (ms[i].med >= 0 ? 'up' : 'dn') },
        { type: 'line', values: ms.map(x => (x.now == null ? null : x.now * 100)), color: 'var(--accent)', width: 1.4, dash: true }] }],
      xTicks: ms.map((x, i) => [i, MON(x.m)]),
      tip: i => `<div class="tt-h">${MON(ms[i].m)} · ${data.idx_name[code]}</div><div class="tt-g">
        <span>중앙값</span><b>${pct(ms[i].med)}</b><span>평균</span><b>${pct(ms[i].avg)}</b>
        <span>오른 해</span><b>${rate(ms[i].up)} (n ${ms[i].n})</b><span>${data.year}년</span><b>${pct(ms[i].now)}${ms[i].now_part ? ' 진행 중' : ''}</b></div>`,
    });
    $('market-tbl').innerHTML = `<thead><tr><th></th>${ms.map(x => `<th>${MON(x.m)}</th>`).join('')}</tr></thead><tbody>
      <tr><th>평균</th>${ms.map(x => `<td>${pct(x.avg)}</td>`).join('')}</tr>
      <tr><th>오른 해 비율</th>${ms.map(x => `<td>${rate(x.up)}</td>`).join('')}</tr>
      <tr><th>n (해)</th>${ms.map(x => `<td class="muted">${x.n}</td>`).join('')}</tr>
      <tr class="sn-now-row"><th>${data.year}년</th>${ms.map(x => `<td>${x.now == null ? '<span class="muted">–</span>' : b(x.now)}${x.now_part ? '<small class="muted"> 진행 중</small>' : ''}</td>`).join('')}</tr>
    </tbody>`;
    const ys = Object.keys(mk.grid).sort().reverse();
    $('market-grid').innerHTML = `<table class="tbl sn-grid" data-nosort><thead><tr><th>해</th>${ms.map(x => `<th>${MON(x.m)}</th>`).join('')}<th>연간</th></tr></thead><tbody>
      ${ys.map(y => `<tr><th>${y}</th>${mk.grid[y].map(v => `<td style="${heat(v, 10)}">${v == null ? '' : pct(v)}</td>`).join('')}<td>${b(mk.year[y])}</td></tr>`).join('')}
    </tbody></table>`;
  }

  // ---------- 2. 업종 × 달 ----------
  function renderSectorFilters() {
    $('sector-filters').innerHTML = `<div class="frow">
      ${pg.seg('sv', [['med', '초과수익 중앙값'], ['up', '적중률 (지수를 이긴 해 비율)']])}
      <input type="search" data-q="q" aria-label="업종 검색" placeholder="업종 검색" value="${U.esc(st.q)}" autocomplete="off"></div>`;
  }

  function renderSectors() {
    const c = data.cfg, q = st.q.trim();
    const rows = data.sectors.filter(r => !q || r.w.includes(q));
    const cell = x => {
      if (!x.n) return '<td class="sn-empty">–</td>';
      const tip = `중앙값 ${pct(x.med)} · 평균 ${pct(x.avg)} · 이긴 해 ${rate(x.up)} · n ${x.n}해`;
      const thin = x.n < c.n_min ? ' sn-thin' : '';
      const star = thin ? `<sup class="sn-star" aria-label="표본 부족">*</sup>` : '';
      if (st.sv === 'up') return `<td class="${thin}" style="${heat(x.up - 0.5, 25)}" title="${tip}"><b>${rate(x.up)}</b>${star}</td>`;
      return `<td class="${thin}" style="${heat(x.med, 4)}" title="${tip}"><b class="${U.cls(x.med)}">${pct(x.med)}</b>${star}</td>`;
    };
    $('sector-sub').textContent = `${rows.length}업종 · ${data.start}년~${data.stock_full.slice(0, 4)}년 ${+data.stock_full.slice(5)}월 · 업종 구성 ${data.flow_day} 기준 · * = n < ${c.n_min}해`;
    $('sector-tbl').innerHTML = `<table class="tbl sn-stbl"><thead><tr><th>업종</th><th>종목</th>${Array.from({ length: 12 }, (_, i) => `<th>${MON(i + 1)}</th>`).join('')}</tr></thead>
      <tbody>${rows.map(r => `<tr><td class="sn-w">${U.esc(r.w)}${r.from ? ` <small class="muted">${r.from}~</small>` : ''}</td><td><b>${r.k}</b></td>${r.cells.map(cell).join('')}</tr>`).join('')
        || '<tr><td colspan="14" class="muted empty">해당 업종 없음</td></tr>'}</tbody></table>`;
    $('sector-note').innerHTML = `칸 = 해마다 그달 업종 평균 초과수익(업종 종목의 월 수익률 − 같은 시장 지수, 단순 평균)을 구한 뒤 그 해들의 ${st.sv === 'up' ? '0보다 큰 해 비율' : '중앙값'}. 마우스를 올리면 중앙값·평균·이긴 해 비율·n.
      종목 = 그달 전달 말 시총 ${U.eok(c.min_mc)} 이상(그달 첫날에 알 수 있는 값), 그달 ${c.min_members}종목 이상인 해만 넣는다.
      <b>*</b> = 표본 부족(n < ${c.n_min}해, 흐리게). 업종 구성은 지금 기준 (<a href="#foot">생존 편향</a>).`;
  }

  // ---------- 3. 가설 ----------
  const yrTbl = (head, rows) => `<div class="tbl-wrap"><table class="tbl sn-ytbl" data-nosort><thead><tr>${head.map(h => `<th>${h}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`;

  function detailH1(h) {
    const rows = h.years.map(y => `<tr><td>${y.y}</td><td>${b(y.may)} <small class="muted">${y.nm}건</small></td><td>${b(y.aug)} <small class="muted">${y.na}건</small></td><td>${y.d == null ? '–' : b(y.d, pp)}</td></tr>`);
    return `<div class="sn-chart" id="h1-chart"></div>
      <p class="note">막대 = 반응일 달별 상회 종목 D+20 초과수익 중앙값, 점선 = D+5. 전체 상회 ${h.n_ev.toLocaleString('ko-KR')}건 (${h.from}~${h.to}) · 5월 ${h.may ? `${h.may.n}건 ${pct(h.may.med)}` : '–'} · 8월 ${h.aug ? `${h.aug.n}건 ${pct(h.aug.med)}` : '–'}</p>
      ${yrTbl(['해', '5월 상회 D+20 중앙값', '8월 상회 D+20 중앙값', '5월 − 8월'], rows)}`;
  }

  function drawH1(h) {
    const ms = h.months;
    Plot.chart($('h1-chart'), {
      n: 12, height: 160, uid: 'snh1',
      panes: [{ h: 1, zero: true, fmt: v => `${v.toFixed(1)}%`, series: [
        { type: 'bar', values: ms.map(x => (x.x20 ? x.x20.med * 100 : null)), cls: i => ((ms[i].x20?.med || 0) >= 0 ? 'up' : 'dn') },
        { type: 'line', values: ms.map(x => (x.x5 ? x.x5.med * 100 : null)), color: 'var(--accent)', width: 1.3, dash: true }] }],
      xTicks: ms.map((x, i) => [i, MON(x.m)]),
      tip: i => `<div class="tt-h">${MON(ms[i].m)} 반응 · 상회 종목</div><div class="tt-g">
        <span>D+20 중앙값</span><b>${pct(ms[i].x20?.med)}</b><span>D+20 지수 이긴 비율</span><b>${rate(ms[i].x20?.up)}</b>
        <span>D+5 중앙값</span><b>${pct(ms[i].x5?.med)}</b><span>n</span><b>${ms[i].x20?.n || 0}건</b></div>`,
    });
  }

  function detailH2(h) {
    const rows = Object.keys(h.years).sort().reverse().map(y => {
      const r = h.years[y], k = r.KOSPI || {}, q = r.KOSDAQ || {};
      return `<tr><td>${y}</td><td>${b(k.q3)}</td><td>${b(k.oth)}</td><td>${b(k.d, pp)}</td><td>${b(q.q3)}</td><td>${b(q.oth)}</td><td>${b(q.d, pp)}</td></tr>`;
    });
    return `<p class="note">달별 모습은 <a href="#sec-market">1. 시장 달력</a></p>
      <details class="sn-more"><summary>해마다 7~9월 vs 다른 달 월평균 (${rows.length}해)</summary>
      ${yrTbl(['해', '코스피 7~9월', '코스피 다른 달', '차이', '코스닥 7~9월', '코스닥 다른 달', '차이'], rows)}</details>`;
  }

  function detailH3(h) {
    const rows = h.years.slice().reverse().map(y => `<tr><td>${y.y}</td><td>${y.n} <small class="muted">각 ${y.k}</small></td>
      <td>${b(y.top_h1)}</td><td>${b(y.bot_h1)}</td><td>${b(y.top)}</td><td>${b(y.bot)}</td><td>${b(y.all)}</td></tr>`);
    return `<p class="note">상반기 = 전해 12월 말 → 6월 말. 9~11월 = 8월 말 → 11월 말 (중간에 상장폐지되면 있는 달까지). 표의 값은 그룹 중앙값.</p>
      ${yrTbl(['해', '대상', '상위 상반기', '하위 상반기', '상위 9~11월 초과', '하위 9~11월 초과', '전체 9~11월 초과'], rows)}`;
  }

  function detailH4(h) {
    const rows = h.seasons.slice().reverse().map(s => `<tr><td>${s.y}</td><td>${b(s.a)}</td><td>${b(s.b)}</td><td>${b(s.d, pp)}</td></tr>`);
    return `<div class="sn-chart" id="h4-chart"></div>
      <p class="note">막대 = 달별 소형 − 대형 스프레드 중앙값 (${h.n_months}달). 9~1월 칸이 위로 서면 메모 방향.</p>
      ${yrTbl(['시즌', '9~1월 월평균 스프레드', '2~7월 월평균 스프레드', '차이'], rows)}`;
  }

  function drawH4(h) {
    const ms = h.by_month;
    Plot.chart($('h4-chart'), {
      n: 12, height: 150, uid: 'snh4',
      panes: [{ h: 1, zero: true, fmt: v => `${v.toFixed(1)}%`, series: [
        { type: 'bar', values: ms.map(x => (x.med == null ? null : x.med * 100)), cls: i => ((ms[i].med || 0) >= 0 ? 'up' : 'dn') }] }],
      xTicks: ms.map((x, i) => [i, MON(x.m)]),
      tip: i => `<div class="tt-h">${MON(ms[i].m)} · 소형 − 대형</div><div class="tt-g"><span>중앙값</span><b>${pct(ms[i].med)}</b>
        <span>평균</span><b>${pct(ms[i].avg)}</b><span>소형이 이긴 해</span><b>${rate(ms[i].up)} (n ${ms[i].n})</b></div>`,
    });
  }

  function detailH5(h) {
    const names = Object.keys(h.baskets);
    const ys = [...new Set(names.flatMap(k => h.baskets[k].seasons.map(s => s.y)))].sort().reverse();
    const rows = ys.map(y => `<tr><td>${y}</td>${names.map(k => {
      const s = h.baskets[k].seasons.find(x => x.y === y);
      return s ? `<td>${b(s.x)} <small class="muted">${s.k}종목~</small></td>` : '<td class="muted">–</td>';
    }).join('')}</tr>`);
    const io = names.map(k => {
      const x = h.baskets[k];
      return `${k}: 9~1월 월 초과수익 중앙값 ${b(x.in?.med)} (n ${x.in?.n || 0}달) · 다른 달 ${b(x.out?.med)} (n ${x.out?.n || 0}달)`;
    }).join('<br>');
    return `<p class="note">${io}</p>
      ${yrTbl(['시즌 (9월~다음 해 1월)', ...names.map(k => `${k} 초과수익 합`)], rows)}
      <p class="note">로봇 바구니: ${data.robots.map(r => U.esc(r[1])).join(' · ')} — 지금 이름으로 고른 목록(최근 로봇으로 사업을 바꾼 회사 포함). '~종목' = 그 시즌 가장 적었던 달의 자격 종목 수.</p>`;
  }

  function detailH6(h) {
    if (h.na) return `<p class="sn-na">자료 없음 — 범스 IPO 상장 통계(stats.json)를 찾지 못했습니다.</p>`;
    const ms = h.months.map(x => `<tr><td>${MON(x.m)}${[9, 10, 11].includes(x.m) ? ' <small class="muted">가을</small>' : ''}</td><td>${x.n}</td><td>${b(x.x20?.med)}</td><td>${b(x.x60?.med)}</td></tr>`);
    const ys = h.years.map(y => `<tr><td>${y.y}</td><td>${y.na}건 ${b(y.a)}</td><td>${y.nb}건 ${b(y.b)}</td><td>${y.d == null ? '–' : b(y.d, pp)}</td></tr>`);
    return `<p class="note">대형 IPO ${h.n}건 중 9~11월 상장 ${h.n_aut}건 (${rate(h.n_aut / Math.max(h.n, 1))}, 석 달이 열두 달의 25%). 60거래일 초과수익 중앙값: 9~11월 ${b(h.aut?.med)} · 다른 달 ${b(h.oth?.med)}. 상장 ${h.from}~${h.to}.</p>
      <div class="sn-two">${yrTbl(['상장 달', '건수', '20거래일 초과 중앙값', '60거래일 초과 중앙값'], ms)}
      ${yrTbl(['해', '9~11월 상장', '다른 달 상장', '차이'], ys)}</div>`;
  }

  const DETAIL = { H1: detailH1, H2: detailH2, H3: detailH3, H4: detailH4, H5: detailH5, H6: detailH6 };
  const DRAW = { H1: drawH1, H4: drawH4 };

  function sample(h) {
    const c = data.cfg;
    switch (h.id) {
      case 'H1': return h.na ? '실적 발표 덱 자료 없음' : `상회 발표 ${h.n_ev.toLocaleString('ko-KR')}건, ${h.from}~${h.to} · n = 5월·8월이 둘 다 있는 해`;
      case 'H2': return `코스피·코스닥 ${data.start}년~ · n = 7~9월이 끝난 해`;
      case 'H3': return `해마다 6월 말 시총 ${U.eok(c.h3_min_mc)} 이상 ${h.years.length ? `${Math.min(...h.years.map(y => y.n))}~${Math.max(...h.years.map(y => y.n))}종목` : ''} · ${h.years.length ? `${h.years[0].y}~${h.years[h.years.length - 1].y}` : ''} · 상장폐지 종목 포함`;
      case 'H4': return `${h.n_months}달 · 시즌 ${h.seasons.length}개${h.seasons.length ? ` (${h.seasons[0].y}~${h.seasons[h.seasons.length - 1].y})` : ''} · 상장폐지 종목 포함`;
      case 'H5': return `바이오 ${data.n.bio}종목 · 로봇 ${data.n.robots}종목 (지금 구성)`;
      case 'H6': return h.na ? '범스 IPO 자료 없음' : `범스 IPO 일반 상장 ${h.from}~${h.to}, 공모금액 ${U.eok(c.ipo_big)} 이상 ${h.n}건 (기준 ${String(h.asof || '').slice(0, 10)})`;
      default: return '';
    }
  }

  function renderHyps() {
    const tot = data.hyp.flatMap(h => h.tests.map(t => (h.na ? '자료 없음' : t.v)));
    const cnt = v => tot.filter(x => x === v).length;
    $('hyp-sub').textContent = `맞음 ${cnt('맞음')} · 약함 ${cnt('약함')} · 반대 ${cnt('반대')} · 표본 부족·자료 없음 ${cnt('표본 부족') + cnt('자료 없음')} (검정 ${tot.length}줄, 합산 점수 아님)`;
    $('hyps').innerHTML = data.hyp.map(h => {
      const m = H[h.id];
      return `<article class="card sn-hyp" id="hyp-${h.id}">
        <header><span class="sn-id">${h.id}</span><h3>${U.esc(m.memo)}</h3></header>
        <div class="sn-tests">${h.na ? `<div class="sn-test">${vchip('자료 없음')}<span>${U.esc(h.na)}</span></div>` : h.tests.map(testLine).join('')}</div>
        ${h.na && h.id !== 'H6' ? '' : DETAIL[h.id](h)}
        <details class="sn-more sn-def-box"><summary>식·표본·판정 기준</summary>
          <dl class="sn-def"><dt>식</dt><dd>${U.esc(m.f)}</dd><dt>표본</dt><dd>${U.esc(sample(h))}</dd><dt>판정</dt><dd>${U.esc(m.th)}</dd></dl></details>
      </article>`;
    }).join('');
    for (const h of data.hyp) if (DRAW[h.id] && !h.na) DRAW[h.id](h);
  }

  // ---------- 4. 연간 달력 ----------
  function renderCal() {
    const now = kstMonth();
    $('cal').innerHTML = Array.from({ length: 12 }, (_, i) => i + 1).map(m => {
      const xs = data.calendar.filter(x => x.m === m);
      return `<div class="card sn-cm${m === now ? ' on' : ''}">
        <h3>${MON(m)}${m === now ? ' <small>이번 달</small>' : ''}</h3>
        <ul>${xs.map(x => `<li><span class="sn-k sn-k-${U.esc(x.k)}">${U.esc(x.k)}</span> <b>${U.esc(x.t)}</b>${x.h ? ` <a class="sn-h" href="#hyp-${x.h}">${x.h}</a>` : ''}
          <small class="muted">${U.esc(x.d || '')}</small>${x.note ? `<small class="sn-cnote">${U.esc(x.note)}</small>` : ''}</li>`).join('')}</ul>
      </div>`;
    }).join('');
  }

  function renderFoot() {
    const c = data.cfg, n = data.n;
    $('foot').innerHTML = `
      <p><b>자료 기준일</b> · 종목 가격 ${data.date} (통계는 ${data.stock_full} 까지 완결된 달) · 지수 ${data.idx_date} · 업종 구성 ${data.flow_day} · 만든 시각 ${U.timeLabel(data.built)}</p>
      <p>종목 월 수익률 = 그달 일 등락률(권리락·분할 반영)을 곱한 값. 초과수익 = 종목 월 수익률 − 같은 시장(지금 소속) 지수 월 수익률, 평균 전에 ±${(c.clip * 100).toFixed(0)}% 로 자른다.
        하루 ±${c.chg_max}% 넘는 날이 있는 종목-달(재상장·정리매매·자료 오류, ${n.dropped_months.toLocaleString('ko-KR')}개)과 상장 첫 달은 뺀다. 종목-달 ${n.stock_months.toLocaleString('ko-KR')}개, ${n.codes.toLocaleString('ko-KR')}종목.</p>
      <p><b>생존 편향</b>: 시장·H2·H3·H4 는 상장폐지 종목도 들어간다. 업종 표·H5(바이오·로봇)는 지금 상장 종목·지금 업종 구성(WICS, 수급 탭 ${n.sector_codes.toLocaleString('ko-KR')}종목)만이라 상장폐지·업종 변경 종목이 빠지고 과거가 실제보다 좋게 보일 수 있다. 특히 H5 로봇 바구니는 지금 이름으로 고른 목록이라 편향이 크다. 시장 구분도 지금 기준(코스닥 → 코스피 이전 종목은 코스피로 센다).</p>
      <p>판정은 점수를 더한 것이 아니라 가설마다 문턱 두 개(크기·일관성)를 넘었는지의 문장입니다. 과거 통계는 참고용이며 투자 권유가 아닙니다.</p>`;
  }

  function render() {
    renderNow();
    renderMarket();
    renderSectorFilters();
    renderSectors();
    renderHyps();
    renderCal();
    renderFoot();
  }

  pg.bind($('filters'));
  pg.bind($('sector-filters'));
  U.initTheme($('theme'));

  (async () => {
    try {
      data = await U.json('data/season.json');
    } catch (e) {
      $('msg').textContent = `계절성 판을 불러오지 못했습니다. (${e.message})`;
      return;
    }
    H = meta();
    $('msg').hidden = true;
    render();
  })();
})();
