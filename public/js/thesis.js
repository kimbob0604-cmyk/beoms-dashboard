// 논지 추적 탭: data/thesis.json (build_thesis.py · thesis.py) — 계획 docs/memo-roadmap.md S6
// - 종목마다 키차트 5개 이하. 설정(thesis_watch.json)이 있으면 그대로, 없으면 공부 리스트 1티어의 자동 초안(추정 추이·분기 영업이익 전년비·POR·PQC 계열)
// - 밴드: Bear ≤ Base ≤ Bull. 이탈은 지표마다 정한 쪽(down = Bear 아래 · up = Bull 위)으로 persist 번 연속 밖일 때
// - 가속·둔화: 분기 전년비가 직전 분기보다 2%p 넘게 커지면 가속, 작아지면 둔화. 리비전: 컨센 스냅샷이 0.1% 넘게 바뀐 날이 두 번 연속 같은 쪽
// - PER 대 성장률: PER(시총 ÷ 내년 순이익 추정) ÷ 향후 2년 순이익 성장률(연율, %). PER > 성장률 × 1.5 면 표시. 순이익 추정이 없으면 POR·영업이익
// - 공개판(thesis_pub.json → 배포 때 thesis.json)은 밴드·메모·논지 글이 없다 (data.pub)
(() => {
  const DEFAULTS = { src: 'all', flag: 'all', q: '' };
  const FLAGS = {
    all: ['전체', () => true],
    op_up: ['영업이익 가속', s => (s.accel.op || {}).st === '가속'],
    op_dn: ['영업이익 둔화', s => (s.accel.op || {}).st === '둔화'],
    rev_up: ['리비전 연속 상향', s => /상향$/.test(s.rev.st || '')],
    rev_dn: ['리비전 연속 하향', s => /하향$/.test(s.rev.st || '')],
    peg: ['PER·POR > 성장×1.5', s => s.peg && s.peg.flag],
    out: ['밴드 이탈', s => s.charts.some(c => c.check && ['down', 'up'].includes(c.check.state))],
  };
  const $ = id => document.getElementById(id);
  const pg = U.page(DEFAULTS, (patch, typing) => (typing ? renderStocks() : render()));
  const st = pg.state;
  let data = null;
  const pending = new Map();      // 화면에 들어오면 그릴 차트
  const md = d => (d && d.length >= 10 ? `${+d.slice(5, 7)}/${+d.slice(8, 10)}` : d || '');
  const yy = y => String(y).slice(2);

  const fmtOf = unit => (unit === 'eok' ? v => U.eok(v) : unit === 'pct' ? v => U.pct(v, 0) : v => `${(+v).toFixed(1)}배`);

  function filtered() {
    const q = st.q.trim().toLowerCase();
    return data.stocks.filter(s => {
      if (st.src !== 'all' && s.src !== st.src) return false;
      if (!FLAGS[st.flag][1](s)) return false;
      if (q && !s.n.toLowerCase().includes(q) && !s.c.includes(q) && !(s.w || '').toLowerCase().includes(q)) return false;
      return true;
    });
  }

  function renderFilters() {
    $('view').innerHTML = data.pub ? '<span class="badge">공개판</span>' : '';
    $('filters').innerHTML = `
      <div class="frow">
        ${pg.seg('src', [['all', '전체'], ['watch', '설정 종목', 'thesis_watch.json 에 적은 종목'], ['auto', '자동 초안', '공부 리스트 1티어 — 설정 없음']])}
        ${pg.seg('flag', Object.entries(FLAGS).filter(([k]) => k !== 'out' || (!data.pub && data.counts.band_set)).map(([k, [l]]) => [k, k === 'peg' ? `${pegLabel()} > 성장×${data.rules.peg_x}` : l]))}
      </div>
      <div class="frow"><input type="search" data-q="q" aria-label="종목명·코드·업종 검색" placeholder="종목명·코드·업종 검색" value="${U.esc(st.q)}" autocomplete="off"></div>`;
  }

  // 순이익 추정이 없어 POR(영업이익)로 판정한 종목이 있으면 라벨에 PER(POR n) 로 드러낸다
  const pegLabel = () => { const n = data.stocks.filter(s => s.peg && s.peg.basis === 'op').length; return n ? `PER(POR ${n})` : 'PER'; };
  const TONE = { good: 'th-good', bad: 'th-bad', check: 'th-check' };
  const SYM = { good: '▲', bad: '▼', check: '◆' };

  function renderSummary() {
    const c = data.counts, r = data.rules;
    const pegLab = pegLabel();
    $('summary-head').innerHTML = `<h2>${U.dateLabel(data.date)} 논지 추적 <span class="muted small">${c.stocks}종목 · 설정 ${c.watch} · 자동 초안 ${c.auto}</span></h2>
      <span class="muted small">참고용이며 매매 신호가 아닙니다</span>`;
    const al = data.alerts.slice(0, 40).map(a => {
      const s = data.stocks.find(x => x.c === a.c) || { c: a.c, n: a.c };
      return `<span class="th-alert ${TONE[a.tone] || ''}" ${Stock.hintAttr(s)}><b class="th-sym">${SYM[a.tone] || '·'}</b>${Stock.link(s)} ${U.esc(a.t)} <i>${md(a.d)}</i></span>`;
    }).join('');
    $('summary').innerHTML = `
      <div class="nh-counts">
        <a class="nh-count" data-flag="op_up"><small>영업이익 전년비 가속</small><b>${c.op_up}</b></a>
        <a class="nh-count" data-flag="op_dn"><small>둔화</small><b>${c.op_dn}</b></a>
        <a class="nh-count" data-flag="rev_up"><small>리비전 ${r.rev_streak}회 연속 상향</small><b>${c.rev_up2}</b></a>
        <a class="nh-count" data-flag="rev_dn"><small>연속 하향</small><b>${c.rev_dn2}</b></a>
        <a class="nh-count" data-flag="peg" title="순이익 추정이 있으면 PER, 없으면 POR(영업이익) 로 판정"><small>${pegLab} > 성장률×${r.peg_x}</small><b>${c.peg_flag}<span class="muted small"> / ${c.peg_n}</span></b></a>
        ${data.pub || !c.band_set ? '' : `<a class="nh-count" data-flag="out" title="밴드를 정한 차트 ${c.band_set}칸 중 이탈"><small>밴드 이탈 칸</small><b>${c.band_out}<span class="muted small"> / ${c.band_set}</span></b></a>`}
      </div>
      <details class="th-rules"><summary>판정 규칙 4가지</summary>
      <ul class="lst-rules">
        <li><b>가속·둔화</b> 분기 전년비가 직전 분기보다 ${(r.accel_pp * 100).toFixed(0)}%p 넘게 커지면 가속, 작아지면 둔화, 사이는 비슷. 두 분기 모두 감소면 '감소 폭 축소·확대'로 씁니다.
          전년 같은 분기가 0 이하이면 전년비를 비우고, 한 분기라도 +300% 를 넘으면 기저가 작아 가리지 않습니다. 판정 없음 ${c.op_na}종목</li>
        <li><b>리비전</b> 컨센 스냅샷(받은 날마다 한 벌)에서 기준 연도 영업이익 추정이 ${(r.rev_step * 100).toFixed(1)}% 넘게 바뀐 날을 한 번으로 셉니다. 마지막 ${r.rev_streak}번이 모두 위면 연속 상향.
          스냅샷 ${data.src.cons ? `${data.src.cons[2]}벌 (${md(data.src.cons[0])}~${md(data.src.cons[1])})` : '없음'} — 기간이 짧아 아직 횟수가 적습니다</li>
        <li><b>PER 과 성장률</b> PER n배면 이익 성장 n% 가 이어져야 맞다는 규칙. PER = 시총 ÷ 내년 순이익 추정, 성장률 = 올해 → 2년 뒤 순이익 추정의 연율. PER 이 성장률(%)의 ${r.peg_x}배를 넘으면 표시합니다. 순이익 추정이 없으면 POR·영업이익으로 대신합니다</li>
        <li><b>밴드</b> Bear ≤ Base ≤ Bull. 숫자 지표는 Bear 아래가 이탈(논지가 틀렸을 수 있다), 시총·POR 은 Bull 위가 이탈(목표 도달 — 더 좋은 게 있는지 볼 때). 관측 단위로 정한 횟수만큼 연속 밖이어야 이탈로 봅니다.
          자동 밴드('auto')는 최근 ${r.auto_years}년 관측의 25·50·75 분위를 기계적으로 뽑은 값이고 판단이 아닙니다${data.pub ? '. 공개판에는 밴드를 싣지 않습니다' : ` · 밴드를 정한 차트 ${c.band_set}칸, 나머지 차트엔 밴드 줄이 없습니다`}</li>
      </ul></details>
      ${al ? `<div class="th-alerts"><b class="small">최근 ${r.alert_days}일 변화 ${data.alerts.length}건</b> <span class="muted small">▲ 논지에 좋은 쪽 · ▼ 나쁜 쪽 · ◆ 목표 도달(밸류)</span><div>${al}</div></div>` : ''}`;
  }

  // 마지막 분기 전년비가 차트 아래 계산식(ch.text)에 같은 분기로 있으면 배지엔 직전 분기만 (같은 숫자 두 번 안 쓰기)
  function accelBadge(a, lab, ch) {
    if (!a) return `<span class="th-badge muted">${lab} 판정 없음</span>`;
    const cls = a.st === '가속' ? 'th-good' : a.st === '둔화' ? 'th-bad' : '';
    const inChart = ch && ch.text && ch.now_d === a.q;
    const nums = inChart ? `직전 ${a.pq} ${U.pct(a.prev, 0)}` : `${U.pct(a.prev, 0)}→${U.pct(a.last, 0)} (${a.q})`;
    return `<span class="th-badge ${cls}" title="${a.pq} ${U.pct(a.prev, 0)} → ${a.q} ${U.pct(a.last, 0)}">${lab} ${a.word || a.st} <small>${nums}</small></span>`;
  }

  function revBadge(r, opEst) {
    const span = r.from ? `스냅샷 ${r.snaps}벌 ${md(r.from)}~${md(r.to)}, 리비전 ${r.n}번` : '스냅샷 없음';
    const steps = r.steps && r.steps.length ? r.steps.map(x => U.pct(x, 1)).join(', ') : '';
    const cls = /상향$/.test(r.st || '') ? 'th-good' : /하향$/.test(r.st || '') ? 'th-bad' : '';
    // 1·3개월 변화는 영업이익 추정 차트 아래 글에 있으면 거기 한 번만
    const m = r.m1 != null && !(opEst && /1개월/.test(opEst.text || '')) ? ` · 1개월 ${U.pct(r.m1)} · 3개월 ${U.pct(r.m3)}` : '';
    return `<span class="th-badge ${cls}" title="${span}">${r.fy}E 영업이익 리비전 ${r.st || (r.n ? '연속 아님' : '없음')} <small>${steps ? `${steps} · ` : ''}${span}${m}</small></span>`;
  }

  function pegHtml(p) {
    if (!p) return '<span class="muted">컨센서스 없음 — PER 대 성장률 계산 안 함</span>';
    const M = p.basis === 'ni' ? 'PER' : 'POR', N = p.basis === 'ni' ? '순이익' : '영업이익';
    const f = p.fy0;
    const mult = p.mult != null ? `${M} = 시총 ${U.eok(p.mc)} ÷ ${yy(f + 1)}E ${N} ${U.eok(p.v1)} = <b>${p.mult.toFixed(1)}배</b>` : `${M} 없음`;
    const g = p.g != null ? `성장 = (${yy(f + 2)}E ${U.eok(p.v2)} ÷ ${yy(f)}E ${U.eok(p.v0)})^½ − 1 = <b>${U.pct(p.g)}</b>` : '';
    const ratio = p.ratio != null ? `${M} ${p.mult.toFixed(1)}배 ÷ 성장 ${(p.g * 100).toFixed(1)} = <b>${p.ratio.toFixed(1)}</b>` : '';
    const flag = p.flag ? `<span class="th-badge th-bad">${M} > 성장률×${data.rules.peg_x}</span>` : (p.ratio != null ? '<span class="th-badge th-good">성장률이 배수를 받친다</span>' : '');
    const why = p.why ? `<span class="muted">${U.esc(p.why)}</span>` : '';
    const fb = p.basis === 'op' ? '<span class="th-badge" title="순이익 추정이 없어 영업이익 기준으로 대신">POR 대신</span>' : '';
    return [fb, mult, g, ratio, flag, why].filter(Boolean).join(' · ');
  }

  function bandHtml(ch) {
    if (ch.err) return `<p class="th-err">설정 오류: ${U.esc(ch.err)}</p>`;
    if (!ch.band) return '';   // 밴드 없는 차트는 줄을 싣지 않음 (설정 칸 수는 요약 규칙에 한 번)
    if (ch.band.hidden) {
      const ck = ch.check;
      return `<p class="th-band-none">밴드 숫자는 잠긴 자료라 싣지 않습니다${ck ? ` · 지금 <b>${ck.zone}</b>${stateBadge(ch)}` : ''}</p>`;
    }
    const f = fmtOf(ch.unit), b = ch.band, ck = ch.check;
    const pos = ck ? Math.max(-0.15, Math.min(1.15, ck.pos)) : null;
    const left = p => `${((p + 0.15) / 1.3 * 100).toFixed(1)}%`;
    return `<div class="th-band">
      <div class="th-bar"><span class="th-tick" style="left:${left(0)}"></span><span class="th-tick base" style="left:${left(0.5)}"></span><span class="th-tick" style="left:${left(1)}"></span>
        ${pos != null ? `<span class="th-dot th-${ck.state}" style="left:${left(pos)}"></span>` : ''}</div>
      <div class="th-band-txt">Bear ${f(b.bear)} · Base ${f(b.base)} · Bull ${f(b.bull)}${ck ? ` · 지금 <b>${f(ck.now)}</b> → <b>${ck.zone}</b>${stateBadge(ch)}` : ''}</div>
      <div class="muted small">${U.esc(ch.band_note || '')} · 이탈 기준: ${ch.out === 'down' ? 'Bear 아래' : ch.out === 'up' ? 'Bull 위' : '양쪽'} ${ch.persist}${ch.obs} 연속</div>
    </div>`;
  }

  function stateBadge(ch) {
    const ck = ch.check;
    if (!ck) return '';
    if (ck.state === 'in') return ' <span class="th-badge">밴드 안</span>';
    if (ck.state === 'watch') return ` <span class="th-badge" title="${ck.counted ? '연속 횟수가 아직 모자람' : '이탈로 보지 않는 쪽'}">밖 ${ck.run}/${ch.persist}${ck.counted ? '' : ' (이탈 쪽 아님)'}</span>`;
    const val = ['por', 'mcap'].includes(ch.k);
    const cls = ck.state === 'down' ? 'th-bad' : val ? 'th-check' : 'th-good';
    return ` <span class="th-badge ${cls}">이탈 ${ck.since ? `${md(ck.since)}~` : ''} (${ck.run}${ch.obs})</span>`;
  }

  // POR 차트 글의 '추정 POR = …' 문장은 PER 대 성장률 줄(th-peg)이 같은 POR 계산식을 쓸 때 뺀다
  function chText(s, ch) {
    let t = ch.text || '';
    if (ch.k !== 'por') return t;
    if (s.peg && s.peg.basis === 'op' && s.peg.mult != null && ch.year === s.peg.fy0 + 1) t = t.split(' · ').filter(x => !/^추정 POR =/.test(x)).join(' · ');
    let n = 0;      // 한 문장 안 같은 시총 숫자는 첫 번째만
    return t.replace(/시총 [^÷]+? ÷/g, m => (n++ ? '시총 ÷' : m));
  }

  function chartBox(s, ch, i) {
    const id = `th-${s.c}-${i}`;
    const lock = ch.lock ? ' <span class="th-badge">잠긴 자료</span>' : '';
    const body = ch.nodata ? `<p class="th-nodata">자료 없음 — ${U.esc(ch.nodata)}</p>`
      : ch.x && ch.x.length ? `<div class="th-plot" id="${id}"></div>` : '';
    if (ch.x && ch.x.length && !ch.nodata) pending.set(id, ch);
    return `<div class="th-chart">
      <div class="th-ch-head"><b>${U.esc(ch.label)}</b>${lock}${ch.src_name && !ch.lock ? ` <span class="muted small">${ch.src_name}</span>` : ''}</div>
      ${body}
      ${chText(s, ch) ? `<p class="th-ch-text">${U.esc(chText(s, ch))}</p>` : ''}
      ${data.pub ? '' : bandHtml(ch)}
      ${ch.memo ? `<p class="th-memo">${U.esc(ch.memo)}</p>` : ''}
    </div>`;
  }

  function stockCard(s) {
    const kch = k => s.charts.find(ch => ch.k === k && !ch.nodata);
    const src = s.src === 'watch' ? '<span class="th-badge th-src">설정</span>' : '<span class="th-badge">자동 초안</span>';
    const status = s.status ? `<span class="th-badge th-check">${U.esc(s.status)}</span>` : '';
    const head = `<div class="th-head" ${Stock.hintAttr(s)}><h3>${Stock.link(s)}</h3>${src}${status}
      <span class="muted small">${s.w ? `${U.esc(s.w)} · ` : ''}시총 <b>${U.eok(s.mc)}</b>${s.mc_d ? ` (${md(s.mc_d)})` : ''}${s.tier ? ` · 공부 리스트 ${s.tier}티어` : ''}${s.last_q ? ` · 마지막 분기 ${s.last_q}` : ''}</span></div>`;
    const thesis = !data.pub && (s.thesis || s.wrong_if) ? `<div class="th-thesis">${s.thesis ? `<div><span class="muted">논지</span> ${U.esc(s.thesis)}</div>` : ''}${
      s.wrong_if ? `<div><span class="muted">틀렸다고 볼 조건</span> ${U.esc(s.wrong_if)}</div>` : ''}${s.base_year ? `<div><span class="muted">기준 연도</span> ${s.base_year}</div>` : ''}</div>` : '';
    return `<section class="card th-card" id="s-${s.c}">${head}${thesis}
      <div class="th-badges">${accelBadge(s.accel.op, '영업이익 전년비', kch('op_yoy'))}${accelBadge(s.accel.rev, '매출 전년비', kch('rev_yoy'))}${revBadge(s.rev, kch('op_est'))}</div>
      <p class="th-peg">${pegHtml(s.peg)}</p>
      ${s.warn ? `<p class="th-err">${U.esc(s.warn)}</p>` : ''}
      <div class="th-grid">${s.charts.map((ch, i) => chartBox(s, ch, i)).join('')}</div>
    </section>`;
  }

  // x 축 눈금: 날짜(YYYY-MM-DD)는 해·분기가 바뀌는 자리, 그 밖(분기 라벨·YYYY-MM)은 고르게 5개
  function xTicks(x) {
    const out = [];
    if (x[0] && x[0].length === 10) {
      let prev = '';
      x.forEach((d, i) => {
        const k = d.slice(0, 4) + Math.floor((+d.slice(5, 7) - 1) / 3);
        if (prev && k !== prev) out.push([i, d.slice(5, 7) === '01' || x.length < 80 ? `${d.slice(2, 4)}.${d.slice(5, 7)}` : `${+d.slice(5, 7)}월`]);
        prev = k;
      });
      return out;
    }
    const step = Math.max(1, Math.ceil(x.length / 5));
    x.forEach((d, i) => { if (i % step === 0) out.push([i, d.length === 7 ? `${d.slice(2, 4)}.${d.slice(5)}` : d]); });
    return out;
  }

  function draw(el, ch) {
    const f = fmtOf(ch.unit), n = ch.x.length;
    const series = [];
    if (ch.v && ch.v.some(v => v != null)) series.push({ type: 'line', values: ch.v, color: 'var(--accent)', width: 1.8, last: true });
    if (ch.v2 && ch.v2.some(v => v != null)) series.push({ type: 'line', values: ch.v2, color: 'var(--sub)', width: 1.2, dash: ch.k !== 'por', last: ch.k === 'por' });
    const b = !data.pub && ch.band && !ch.band.hidden ? ch.band : null;
    if (b) {
      for (const [k, c] of [['bear', 'var(--down)'], ['base', 'var(--muted)'], ['bull', 'var(--up)']]) {
        series.push({ type: 'line', values: Array(n).fill(b[k]), color: c, width: 1, dash: true, nodot: true });
      }
    }
    const lab1 = ch.v_label || ch.label, lab2 = ch.v2_label || '';
    Plot.chart(el, {
      n, height: 150,
      panes: [{ fmt: f, zero: ch.unit === 'pct', series }],
      xTicks: xTicks(ch.x),
      has: i => (ch.v && ch.v[i] != null) || (ch.v2 && ch.v2[i] != null),
      tip: i => `<div class="tt-h">${ch.x[i]}</div>
        ${ch.v && ch.v[i] != null ? `<div><i style="--c:var(--accent)"></i>${U.esc(lab1)}<b>${f(ch.v[i])}</b></div>` : ''}
        ${ch.v && ch.v[i] == null && ch.notes && ch.notes[i] ? `<div>${U.esc(ch.notes[i])}</div>` : ''}
        ${ch.v2 && ch.v2[i] != null ? `<div><i style="--c:var(--sub)"></i>${U.esc(lab2)}<b>${f(ch.v2[i])}</b></div>` : ''}
        ${b ? `<div class="muted">Bear ${f(b.bear)} · Base ${f(b.base)} · Bull ${f(b.bull)}</div>` : ''}`,
    });
  }

  let io = null;
  function drawVisible() {
    if (io) io.disconnect();
    io = new IntersectionObserver(es => {
      for (const e of es) {
        if (!e.isIntersecting) continue;
        const ch = pending.get(e.target.id);
        if (ch) { draw(e.target, ch); pending.delete(e.target.id); }
        io.unobserve(e.target);
      }
    }, { rootMargin: '300px' });
    for (const id of pending.keys()) { const el = $(id); if (el) io.observe(el); }
  }

  function renderStocks() {
    pending.clear();
    const list = filtered();
    $('stocks').innerHTML = `<div class="sec-title"><h2>${st.flag === 'all' ? '종목' : st.flag === 'peg' ? `${pegLabel()} > 성장×${data.rules.peg_x}` : FLAGS[st.flag][0]}</h2><span class="muted small">${list.length}종목 · 설정 종목 먼저, 그다음 시총 순</span></div>`
      + (list.map(stockCard).join('') || '<section class="card"><p class="muted empty">해당 종목 없음</p></section>');
    drawVisible();
  }

  function renderFoot() {
    const s = data.src;
    $('foot').innerHTML = `
      <p><b>자료 기준일</b> · 시총 ${md(s.mcap)} · 컨센 ${md(s.growth)} · 공부 리스트 ${md(s.list)} · 범스 PQC ${md(s.pqc)} · 범스 컨슈머 ${md(s.consumer)}</p>
      <p>키차트: 영업이익 추정은 FnGuide 컨센 스냅샷, 분기 전년비는 DART 분기·반기·사업보고서(4분기 = 연간 − 3분기 누적, 공시일부터 반영),
        POR = 시총 ÷ 영업이익(추정 기준은 내년 컨센, 실적 기준은 최근 4개 분기 합), PQC 계열은 3개월 합 전년비. 컨슈머 수출은 잠긴 자료라 방향만 씁니다.</p>
      <p>점수를 합쳐 순위를 매기지 않습니다. 밴드는 사람이 정한 판단이고 자동 밴드는 과거 분포를 기계적으로 자른 것입니다. 참고용이며 매매 신호가 아닙니다. 투자 권유가 아닙니다.</p>`;
  }

  function render() {
    renderFilters();
    renderSummary();
    renderStocks();
    renderFoot();
  }

  pg.bind($('filters'));
  U.initTheme($('theme'));
  $('summary').addEventListener('click', e => {
    const a = e.target.closest('.nh-count[data-flag]');
    if (a) { e.preventDefault(); pg.set({ flag: st.flag === a.dataset.flag ? 'all' : a.dataset.flag }); }
  });
  try { $('summary-box').open = (localStorage.getItem('thSummaryOpen') ?? '1') === '1'; } catch (e) {}
  $('summary-box').addEventListener('toggle', () => { try { localStorage.setItem('thSummaryOpen', $('summary-box').open ? '1' : ''); } catch (e) {} });

  (async () => {
    try {
      data = await U.json('data/thesis.json');
    } catch (e) {
      $('msg').textContent = `논지 추적 자료를 불러오지 못했습니다. (${e.message})`;
      return;
    }
    if (!FLAGS[st.flag]) st.flag = 'all';
    $('msg').hidden = true;
    render();
  })();
})();
