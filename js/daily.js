// 데일리 탭: data/daily/<날짜>.json (daily_close.py → daily_page.py). 계획 docs/daily-close-plan.md
// - 글과 순서는 PDF·텔레그램과 같다: 맨 위 요약 → 장 흐름 → 돈의 방향 → 테마 → 신고가 이유. 요약과 차트 제목은 daily_report.board() 가 만든 P.board 를 그대로 쓴다
// - 보드에만 있는 것(긴 결론, 업종 자세히, 볼 곳, 신고가 장부, 일정, 뉴스)은 '더 볼 것' 아래에 접어 둔다
// - 가격은 KRX 정규장 종가. 그날 파일이라 실시간 시세를 덧입히지 않는다(util.js NO_OVERLAY)
// - 장부는 새로 쌓지 않고 신고가 탭 날짜별 파일(52주·역사적, 최근 20거래일)을 읽은 것. 티어는 공부 리스트
// - 상태 이름표는 관찰용(이어짐·쉬는 구간·밀림·끝)이며 매매 신호가 아니다
(() => {
  const $ = id => document.getElementById(id);
  const pg = U.page({ date: '' }, () => load(st.date));
  const st = pg.state;
  let P = null;

  const p1 = v => (v == null ? '–' : `${v > 0 ? '+' : ''}${v.toFixed(1)}%`);
  const p2 = v => (v == null ? '–' : `${v > 0 ? '+' : ''}${v.toFixed(2)}%`);
  const c = v => U.cls(v);
  const md = d => `${+d.slice(5, 7)}/${+d.slice(8, 10)}`;
  const link = r => Stock.link({ c: r.c, n: r.n });
  const STATE_CLS = { '이어짐': 'st-on', '쉬는 구간': 'st-rest', '밀림': 'st-slip', '끝': 'st-out' };
  const AXL = { hist: '역사적', w52: '52주', d120: '120일', d60: '60일' };
  const card = (title, sub, body, open = true, id = '') =>
    `<details class="card dl-card"${open ? ' open' : ''}${id ? ` id="${id}"` : ''}><summary><h2>${title}</h2>${sub ? `<span class="muted small">${sub}</span>` : ''}</summary><div class="dl-body">${body}</div></details>`;
  const judge = k => (P.judge && P.judge[k] ? `<p class="dl-judge">${U.num(P.judge[k])}</p>` : '');
  const dot = t => String(t == null ? '' : t).replace(/\s*→\s*/g, ', ').replace(/\s*[·ㆍ]\s*/g, ', ');   // PDF 와 같은 표기 (daily_report.dot)
  const T = t => U.num(dot(t));
  const B = () => P.board;
  // PDF·텔레그램과 같은 자릿수 (daily_close.eok): 1조 넘으면 소수 둘째 자리까지
  const eok = v => (v == null ? '–' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v) >= 10000 ? `${(Math.abs(v) / 10000).toFixed(2)}조` : `${Math.round(Math.abs(v)).toLocaleString('ko-KR')}억`}`);
  const J = k => (P.judge && P.judge[k]) || (k === 'themes' ? {} : []);

  // ── 작은 그림 ──
  function spark(vals, w = 92, h = 26) {
    const v = (vals || []).filter(x => x != null);
    if (v.length < 2) return '';
    const lo = Math.min(...v), hi = Math.max(...v), r = hi - lo || 1;
    const pts = v.map((x, i) => `${(i / (v.length - 1) * w).toFixed(1)},${(h - 2 - (x - lo) / r * (h - 4)).toFixed(1)}`).join(' ');
    return `<svg class="dl-spark" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}"><polyline points="${pts}" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>`;
  }

  // 캔들 막대들. bars = [[시, 고, 저, 종]], X(i) = 가운데 자리, bw = 몸통 폭
  function sticks(bars, X, Y, bw) {
    return bars.map((b, i) => {
      const [o, hi, lo, cl] = b, x = X(i), y0 = Y(Math.max(o, cl)), y1 = Y(Math.min(o, cl));
      return `<g class="${cl >= o ? 'cu' : 'cd'}"><path d="M${x.toFixed(1)} ${Y(hi).toFixed(1)}V${Y(lo).toFixed(1)}"/><rect x="${(x - bw / 2).toFixed(1)}" y="${y0.toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1, y1 - y0).toFixed(1)}"/></g>`;
    }).join('');
  }
  function candles(bars, w = 168, h = 46) {
    if (!bars || bars.length < 2) return '';
    const hi = Math.max(...bars.map(b => b[1])), lo = Math.min(...bars.map(b => b[2])), s = w / bars.length;
    return `<svg class="dl-cd" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="캔들 ${bars.length}개">${sticks(bars, i => (i + .5) * s, v => 2 + (hi - v) / (hi - lo || 1) * (h - 4), s * .66)}</svg>`;
  }

  function pathChart(idx) {
    const one = k => {
      const x = idx[k], cd = x && x.cd;
      if (!cd || !cd.length) return '';
      const W = 420, H = 190, L = 44, R = 6, T = 8, B = 20;
      const hi = Math.max(x.prev, ...cd.map(b => b[2])), lo = Math.min(x.prev, ...cd.map(b => b[3])), pad = (hi - lo) * .05 || 1;
      const slot = t => (+t.slice(0, 2) - 9) * 6 + t.slice(3) / 10, X = i => L + (i + .5) / 39 * (W - L - R);
      const Y = v => T + (hi + pad - v) / (hi - lo + 2 * pad) * (H - T - B);
      const raw = (hi - lo) / 4, m = 10 ** Math.floor(Math.log10(raw || 1)), st = [1, 2, 5, 10].map(z => z * m).find(z => z >= raw);
      let g = '';
      for (let v = Math.ceil(lo / st) * st; v <= hi; v += st) g += `<line class="grid" x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${L - 5}" y="${Y(v) + 3}" text-anchor="end">${v.toLocaleString('ko-KR', { maximumFractionDigits: 1 })}</text>`;
      for (let q = 9; q <= 15; q++) g += `<text x="${X((q - 9) * 6)}" y="${H - 5}" text-anchor="middle">${q}시</text>`;
      const end = cd[cd.length - 1][0];
      return `<figure class="dl-ixc"><svg class="dl-cd" viewBox="0 0 ${W} ${H}" role="img" aria-label="${k === 'KOSPI' ? '코스피' : '코스닥'} 10분 캔들">${g}<line class="prev" x1="${L}" x2="${W - R}" y1="${Y(x.prev)}" y2="${Y(x.prev)}"/>${sticks(cd.map(b => b.slice(1)), i => X(slot(cd[i][0])), Y, (W - L - R) / 39 * .66)}</svg>
        <figcaption class="muted small">${k === 'KOSPI' ? '코스피' : '코스닥'}${end < '15:20' ? `. 이날은 ${end}까지만 받음` : ''}</figcaption></figure>`;
    };
    return `<div class="dl-ixs">${one('KOSPI')}${one('KOSDAQ')}</div>`;
  }

  // 점그림: rows [{x, y, r, label, cls, tip}] — 한쪽에 몰리는 값이라 두 축 모두 부호 있는 제곱근 눈금. 이름표는 눈에 띄는 점(nl개)에만
  function scatter(rows, { xl, yl, xfmt = v => v, yfmt = v => v, W = 980, H = 380, note = '', nl = 14 }) {
    const L = 56, R = 120, T = 16, B = 34;
    if (!rows.length) return '<p class="muted">점이 없음</p>';
    const f = v => Math.sign(v) * Math.sqrt(Math.abs(v));
    const xs = rows.map(r => f(r.x)), ys = rows.map(r => f(r.y));
    const span = (a, b) => { const p = (b - a) * 0.06 || 1; return [a - p, b + p]; };
    const [x0, x1] = span(Math.min(0, ...xs), Math.max(0, ...xs));
    const [y0, y1] = span(Math.min(0, ...ys), Math.max(0, ...ys));
    const X = v => L + (f(v) - x0) / (x1 - x0) * (W - L - R), Y = v => T + (y1 - f(v)) / (y1 - y0) * (H - T - B);
    const inv = t => Math.sign(t) * t * t;
    const ticks = (a, b) => [a * 0.9, a * 0.45, 0, b * 0.45, b * 0.9].filter((t, i, z) => Math.abs(t) > 1e-9 || i === 2).map(inv);
    const nice = v => { const a = Math.abs(v); if (a < 1e-9) return 0; const m = 10 ** Math.floor(Math.log10(a)); return Math.sign(v) * Math.round(a / m) * m; };
    // 눈금: 1 미만 값은 0 말고 버리고, 화면에서 18px 안으로 붙은 눈금은 하나만
    const clean = (ts, P) => { const out = []; for (const t of [...new Set(ts.map(nice))].filter(t => t === 0 || Math.abs(t) >= 1)) if (out.every(o => Math.abs(P(o) - P(t)) >= 18)) out.push(t); return out; };
    let s = `<svg class="dl-sc" viewBox="0 0 ${W} ${H}">`;
    for (const t of clean(ticks(x0, x1), X)) s += `<line class="${t ? 'grid' : 'zero'}" x1="${X(t)}" x2="${X(t)}" y1="${T}" y2="${H - B}"/><text x="${X(t)}" y="${H - B + 14}" text-anchor="middle">${xfmt(t)}</text>`;
    for (const t of clean(ticks(y0, y1), Y)) s += `<line class="${t ? 'grid' : 'zero'}" x1="${L}" x2="${W - R}" y1="${Y(t)}" y2="${Y(t)}"/><text x="${L - 6}" y="${Y(t) + 3}" text-anchor="end">${yfmt(t)}</text>`;
    s += `<text x="${W - R}" y="${H - 4}" text-anchor="end">${xl} →</text><text x="${L}" y="${T - 4}">↑ ${yl}</text>`;
    const mx = Math.max(...xs.map(Math.abs)) || 1, my = Math.max(...ys.map(Math.abs)) || 1;
    const keyed = rows.map((r, i) => [Math.abs(xs[i]) / mx + Math.abs(ys[i]) / my + (r.must ? 9 : 0), i]).sort((a, b) => b[0] - a[0]);
    const lab = new Set(), placed = [];          // 이름표끼리 겹치면(세로 12px·가로 70px 안) 뒤 것은 점만
    for (const [, i] of keyed) {
      if (lab.size >= nl) break;
      const px = X(rows[i].x), py = Y(rows[i].y);
      if (placed.some(([a, b]) => Math.abs(a - px) < 70 && Math.abs(b - py) < 12)) continue;
      lab.add(i); placed.push([px, py]);
    }
    const order = rows.map((r, i) => i).sort((a, b) => lab.has(a) - lab.has(b));
    for (const i of order) {
      const r = rows[i], cx = X(r.x), cy = Y(r.y);
      s += `<g class="${r.cls || ''}${lab.has(i) ? ' lab' : ''}"><title>${U.esc(r.tip || r.label)}</title><circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${r.r || 4}"/>` +
        (lab.has(i) ? `<text x="${(cx + (r.r || 4) + 3).toFixed(1)}" y="${(cy + 3).toFixed(1)}">${U.esc(r.label)}</text>` : '') + '</g>';
    }
    return `${s}</svg><p class="muted small">축은 제곱근 눈금(0 근처를 넓힘) · 이름은 눈에 띄는 ${Math.min(nl, rows.length)}개만, 나머지는 점에 마우스를 올리면 보임${note ? ` · ${note}` : ''}</p>`;
  }

  // ── 칸 ──
  // 달력으로 바로 앞뒤 날이면 '어제'·'내일', 주말이나 휴장이 끼면 날짜로 (market_days.py 와 같은 규칙)
  const near = (day, gap, word, unknown) => !day ? unknown : Date.parse(day) - Date.parse(P.date) === gap * 864e5 ? word : `${md(day)}(${'일월화수목금토'[new Date(day + 'T00:00Z').getUTCDay()]})`;
  // 맨 위 한 줄: 휴장이라 안 바뀐 것인지, 나와야 하는데 늦는 것인지 (최신 날짜를 볼 때만)
  function fresh() {
    if (!P.next_day || P.date !== pg.latest) return '';
    const now = new Date(Date.now() + 9 * 36e5).toISOString(), today = now.slice(0, 10), w = near(P.next_day, NaN);
    if (today < P.next_day) return today > P.date ? `<p class="dl-fresh">마지막 거래일은 ${near(P.date, NaN)}. 다음 정리는 ${w} 저녁 9시쯤</p>` : '';
    if (today === P.next_day && now.slice(11, 16) < '21:30') return `<p class="dl-fresh">오늘 정리는 저녁 9시쯤 올라옴</p>`;
    return `<p class="dl-fresh late">${w} 정리가 아직 없음. 지금 보이는 것은 ${near(P.date, NaN)} 기준</p>`;
  }
  function head() {
    const b = B(), ks = P.index.KOSPI, kq = P.index.KOSDAQ, tv = (P.tv || {}).KOSPI || {};
    const conf = P.confirmed ? '한국거래소 확정 종가' : '한국거래소 확정 전. 종목별 수급의 정규장 종가로 맞춤';
    const cell = (k, v, s, cl = '') => `<div><i>${k}</i><b class="${cl}">${v}</b><i>${s}</i></div>`;
    const px = x => x.close.toLocaleString('ko-KR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return `<div class="card dl-head">${fresh()}
      <div class="dl-date"><b>${U.dateLabel(P.date)} 장 마감</b> <span class="muted small">${conf}, ${U.timeLabel(P.built)} 작성</span></div>
      <p class="dl-one">${U.num(b.one)}</p>
      <div class="dl-nums">${cell('코스피', px(ks), p2(ks.change_pct), c(ks.change_pct))}${cell('코스닥', px(kq), p2(kq.change_pct), c(kq.change_pct))}
        ${[['외국인', 'frgn'], ['기관', 'org'], ['개인', 'ind']].map(([n, k]) => cell(n, eok(ks[k]), '코스피 현물', c(ks[k]))).join('')}
        ${cell('거래대금', tv.today && tv.avg20 ? `${(tv.today / tv.avg20).toFixed(2)}배` : '없음', '코스피, 20일 평균 대비')}</div>
      <h3>오늘 무엇이 움직였나</h3><dl class="dl-why3">${b.why.map(x => `<div><dt>${U.num(x.h)}</dt><dd>${U.num(x.t)}</dd></div>`).join('')}</dl>
      ${b.next.length ? `<h3>${U.esc(b.next_label)} 확인할 것</h3><div class="dl-nx"><div class="dl-nx-h"><span>무엇을</span><span>이러면 이어짐</span><span>이러면 꺾임</span></div>
        ${b.next.map(x => `<div><b>${U.num(x.what)}</b><span data-k="이어짐">${U.num(x.up)}</span><span data-k="꺾임">${U.num(x.down)}</span></div>`).join('')}</div>` : ''}
      ${J('recap').length ? `<h3>${U.esc(b.prev_label)} 적어 둔 것, 오늘 결과</h3><ul class="dl-recap">${J('recap').map(l => `<li>${T(l)}</li>`).join('')}</ul>` : ''}
    </div>`;
  }
  // 예전부터 쓰던 긴 결론. 짧은 요약이 없던 날(12/29 전)은 펼쳐 둔다
  function long() {
    const nx = J('next');
    return card('긴 결론', P.head_auto ? '숫자로 만든 자동 문장' : '맨 위 요약보다 자세히 적은 판단',
      `<ul class="dl-concl">${P.head.map(l => `<li>${T(l)}</li>`).join('')}</ul>
      ${nx.length ? `<h3>${U.esc(B().next_label)} 볼 것</h3><ol class="dl-next">${nx.map(l => `<li>${T(l)}</li>`).join('')}</ol>` : ''}`, B().auto);
  }

  // ── PDF 와 같은 차트 칸 ──
  const fig = (title, body, note) => `<figure class="dl-fig"><h3>${U.num(title)}</h3>${body}<figcaption class="muted small">${note}</figcaption></figure>`;
  function invChart() {
    const v = B().investor, ks = P.index.KOSPI;
    const W = innerWidth < 760 ? 380 : 760, H = 220, L = 52, R = 96, Tp = 12, Bt = 22;       // 휴대폰에서는 글씨가 작아지지 않게 좁은 틀로 그린다
    const who = [['외국인', 'frgn'], ['기관', 'org'], ['개인', 'ind']], end = who.map(w => ks[w[1]] || 0);
    const all = [0, ...end, ...v.flatMap(z => z.slice(1))], hi = Math.max(...all), lo = Math.min(...all), pad = (hi - lo) * .06 || 1;
    const min = t => (+t.slice(0, 2) - 9) * 60 + +t.slice(3), X = m => L + m / 390 * (W - L - R), Y = z => Tp + (hi + pad - z) / (hi - lo + 2 * pad) * (H - Tp - Bt);
    const raw = (hi - lo) / 4 || 1, m = 10 ** Math.floor(Math.log10(raw)), st = [1, 2, 5, 10].map(z => z * m).find(z => z >= raw);
    let g = '';
    for (let z = Math.ceil(lo / st) * st; z <= hi; z += st) g += `<line class="${Math.abs(z) < 1e-6 ? 'prev' : 'grid'}" x1="${L}" x2="${W - R}" y1="${Y(z)}" y2="${Y(z)}"/><text x="${L - 6}" y="${Y(z) + 4}" text-anchor="end">${(Math.round(z) || 0).toLocaleString('ko-KR')}</text>`;
    for (let q = 9; q <= 15; q++) g += `<text x="${X((q - 9) * 60)}" y="${H - 5}" text-anchor="middle">${q}시</text>`;
    const ys = who.map((w, i) => [Y(end[i]), i]).sort((a, b) => a[0] - b[0]);      // 이름표가 겹치지 않게 벌린다
    ys.forEach((y, i) => { if (i && y[0] - ys[i - 1][0] < 15) y[0] = ys[i - 1][0] + 15; });
    const over = ys[2][0] - (H - Bt); if (over > 0) ys.forEach(y => { y[0] -= over; });
    const lab = Object.fromEntries(ys.map(([y, i]) => [i, y]));
    const ln = who.map(([n, k], i) => {
      const last = v[v.length - 1];
      return `<g class="iv-${k}">${v.length ? `<polyline points="${v.map(z => `${X(min(z[0])).toFixed(1)},${Y(z[i + 1]).toFixed(1)}`).join(' ')}"/><line class="gap" x1="${X(min(last[0]))}" y1="${Y(last[i + 1])}" x2="${X(390)}" y2="${Y(end[i])}"/>` : ''}
        <circle cx="${X(390)}" cy="${Y(end[i])}" r="3.5"/><text x="${X(390) + 8}" y="${lab[i] + 4}">${n} ${eok(end[i])}</text></g>`;
    }).join('');
    return `<svg class="dl-cd dl-iv" viewBox="0 0 ${W} ${H}" role="img" aria-label="코스피 투자자별 누적 순매수">${g}${ln}</svg>`;
  }
  // 0 을 가운데 두고 좌우로 뻗는 막대. rows [{n(HTML), v, t}]
  function bars(rows) {
    const mx = Math.max(...rows.map(r => Math.abs(r.v)), 1e-9);
    return `<div class="dl-bars">${rows.map(r => `<div><span>${r.n}</span><i class="${r.v > 0 ? 'pos' : 'neg'}"><u style="width:${(Math.abs(r.v) / mx * 50).toFixed(1)}%"></u></i><b class="${c(r.v)}">${r.t}</b></div>`).join('')}</div>`;
  }
  function money() {
    const t = B().titles, run = z => (Math.abs(z.streak || 0) >= 2 ? ` <span class="muted small">${Math.abs(z.streak)}일째</span>` : '');
    return card('돈의 방향', '', `<div class="dl-two">
      ${fig(t.sector, bars(B().sector.map(z => ({ n: U.esc(z.g) + run(z), v: z.amt, t: eok(z.amt) }))), '외국인과 기관 순매수 합계, 상위 5와 하위 5. 순매수 수량에 정규장 종가를 곱한 값. 며칠째는 같은 방향이 이어진 거래일 수')}
      ${fig(t.contrib, bars(B().contrib.map(z => ({ n: `${link(z)} <span class="${c(z.ch)} small">${p1(z.ch)}</span>`, v: z.pt, t: `${z.pt > 0 ? '+' : ''}${z.pt.toFixed(1)}pt` }))), '코스피 기여, 상위 5와 하위 5. 시가총액 비중과 등락률로 계산한 추정')}</div>`);
  }

  // ── 오늘 장 이야기 (daily_story.py → P.story) — 텔레그램 첫 통과 같은 순서 ──
  const tname = n => n.replace(/\(.*?\)/g, '').trim() || n;
  const hm = x => `${x.slice(0, 2)}:${x.slice(2)}`;
  function pathTxt(pa) {
    if (!pa) return '';
    const [ht, hv] = pa.hi, [lt, lv] = pa.lo;
    const seq = ht < lt ? `${hm(ht)} 고점 ${p1(hv)} → ${hm(lt)} 저점 ${p1(lv)}` : `${hm(lt)} 저점 ${p1(lv)} → ${hm(ht)} 고점 ${p1(hv)}`;
    return `시가 ${p1(pa.open)} → ${seq} → 마감 ${p1(pa.close)} <span class="muted small">(테마를 끈 5종목 평균: ${U.esc(pa.names.slice(0, 3).join('·'))} 등)</span>`;
  }
  function spk(pa) {
    return !pa ? '' : pa.cd ? candles(pa.cd.map(b => b.slice(1)), 130, 34) : pa.pts ? spark(pa.pts.map(p => p[1]), 120, 30) : '';
  }
  function themes() {
    const S = P.story || {}, jt = J('themes');
    if (!(S.themes || []).length) return '';
    const body = S.themes.map(t => {
      const tr = t.trigger, trc = new Set(tr ? tr.who.map(w => w.c) : []);
      const lead = t.lead.filter(z => !trc.has(z.c));
      const al = t.lead.filter(z => z.alert7).map(z => `${U.esc(z.n)} ${md(P.date.slice(0, 5) + z.alert7.t.slice(0, 5))} ${/예고/.test(z.alert7.title) ? '지정예고' : '지정'}`);
      return `<div class="dl-th"><div class="dl-th-h"><b>${U.esc(tname(t.name))}</b> <span class="${c(t.ret)}">${p1(t.ret)}</span>
          <span class="muted small">${t.n}종목 중 ${t.up} 상승, 대금 ${(t.tvx || 0).toFixed(1)}배${t.kind === 'fade' ? ', 장중 올랐다 밀림' : ''}</span> ${spk(t.path)}</div>
        ${jt[t.name] ? `<p class="dl-tx">${T(jt[t.name])}</p>` : ''}
        ${tr ? `<p class="dl-src small"><span class="muted">${U.esc(tr.t)} ${U.esc(tr.src || '')}</span> <a href="${U.url(tr.url)}" target="_blank" rel="noopener">${U.esc(dot(tr.title))}</a></p>` : ''}
        <details class="dl-more"><summary>장중 흐름과 종목 자세히</summary><ul class="dl-th-l">
          ${t.path ? `<li><span class="muted">장중</span> ${pathTxt(t.path)}</li>` : ''}
          ${tr ? `<li><span class="muted">기사에 같이 걸린 종목</span> ${tr.who.map(w => `${link(w)} <span class="${c(w.ch)}">${p1(w.ch)}</span>`).join(', ')}</li>` : ''}
          ${lead.length ? `<li><span class="muted">크게 움직인 곳</span> ${lead.map(z => `${link(z)} <span class="${c(z.ch)}">${p1(z.ch)}</span>${t.kind === 'fade' && z.hi != null ? `<span class="muted small">(장중 ${p1(z.hi)})</span>` : ''}`).join(' · ')}</li>` : ''}
          ${t.alerts ? `<li><span class="muted">경보</span> 최근 7일 경고·예고 ${t.alerts}/${t.n}종목${al.length ? ` (${al.join(' · ')})` : ''}</li>` : ''}
        </ul></details></div>`;
    }).join('');
    return card('오늘 테마', '네이버 테마 가운데 대금이 평소보다 많이 붙어 크게 움직인 곳. 작은 그림은 테마를 끈 5종목 평균의 15분 캔들', body + afterTxt());
  }
  function futpos() {
    const F = (P.story || {}).futpos;
    if (!F) return '';
    const jo = v => (Math.abs(v) >= 10000 ? `${v > 0 ? '+' : ''}${(v / 10000).toFixed(1)}조` : U.eok(v, true));
    const rows = F.rows.map(r => `<tr><td>${md(r.d)}</td><td class="num ${c(r.spot)}">${U.eok(r.spot, true)}</td><td class="num ${c(r.kq)}">${U.eok(r.kq, true)}</td>
      <td class="num ${c(r.fut)}">${r.fut == null ? '–' : `${r.fut > 0 ? '+' : ''}${r.fut.toLocaleString('ko-KR')}계약쯤`}</td><td class="num ${c(r.fut_eok)}">${r.fut_eok == null ? '–' : jo(r.fut_eok)}</td><td class="num ${c(r.prog)}">${U.eok(r.prog, true)}</td></tr>`).join('');
    const s5 = F.sum5;
    return `<div class="dl-fig"><h3>외국인 선물까지 보면</h3><p class="dl-tx">${T(J('futpos').length ? P.judge.futpos : `${F.tilt}. ${F.tilt5}`)}</p>
      <details class="dl-more"><summary>날짜별 현물, 선물, 프로그램 표</summary><p class="muted small">계약 수는 선물 금액을 종가로 나눈 근삿값. 현물과 선물이 같은 방향이면 방향을 본 것, 반대면 헤지나 차익으로 봄</p>
      <div class="tbl-wrap"><table class="tbl"><thead><tr><th>날짜</th><th class="num">코스피 현물</th><th class="num">코스닥 현물</th><th class="num">K200 선물</th><th class="num">선물 금액</th><th class="num">프로그램</th></tr></thead>
      <tbody>${rows}<tr class="muted"><td>5일</td><td class="num">${jo(s5.spot)}</td><td></td><td class="num">${s5.fut > 0 ? '+' : ''}${s5.fut.toLocaleString('ko-KR')}계약쯤</td><td class="num">${jo(s5.fut_eok)}</td><td></td></tr></tbody></table></div></details></div>`;
  }
  function afterTxt() {
    const A = (P.story || {}).after || [], t = P.judge && P.judge.after;
    if (!A.length && !t) return '';
    return `<div class="dl-fig"><h3>장 마감 뒤 공시</h3>${t ? `<p class="dl-tx">${T(t)}</p>` : ''}
      ${A.length ? `<details class="dl-more"${t ? '' : ' open'}><summary>공시 ${A.length}건</summary><ul class="dl-th-l">${A.map(z => `<li>${link(z)} 장중 <span class="${c(z.ch)}">${p1(z.ch)}</span>${z.ah != null ? `, 시간외 <b class="${c(z.ah)}">${p1(z.ah)}</b>` : ''} <span class="muted small">${U.eok(z.mc)}</span><br>${U.esc(z.title)}
        ${z.theme && z.theme.path && Math.abs(z.ah || 0) >= 5 ? `<br><span class="muted">같은 테마</span> ${U.esc(tname(z.theme.name))} ${p1(z.theme.ret)}: ${pathTxt(z.theme.path)}` : ''}</li>`).join('')}</ul></details>` : ''}</div>`;
  }
  function rebal() {
    const R = (P.story || {}).rebal;
    if (!R) return '';
    const idx = R.idx.map(I => {
      const more = Object.entries({ TR: I.aum_more.tr, 레버리지: I.aum_more.lev }).filter(([, v]) => v).map(([k, v]) => `${k} ${(v / 10000).toFixed(1)}조`).join('·');
      const tr = z => `<tr><td>${link(z)}</td><td class="num">${z.amt == null ? '–' : `${z.amt.toLocaleString('ko-KR')}억`}</td><td class="num">${z.pe == null ? '–' : `${z.pe.toFixed(1)}배`}</td></tr>`;
      return `<div><h3>${U.esc(I.name)} <span class="muted small">1배 ETF ${(I.aum / 10000).toFixed(1)}조 기준${more ? ` (${more} 별도)` : ''}</span></h3>
        <div class="dl-two"><div><p class="small">편입 ${I.new.length} · 유입 <b>${I.new_sum.toLocaleString('ko-KR')}억</b></p><table class="tbl"><tbody>${I.new.map(tr).join('')}</tbody></table></div>
        <div><p class="small">편출 ${I.out.length} · 유출 <b>${I.out_sum.toLocaleString('ko-KR')}억</b></p><table class="tbl"><tbody>${I.out.map(tr).join('')}</tbody></table></div></div></div>`;
    }).join('');
    return card(`${md(R.effective)} 지수 정기변경`, `${md(R.rebalance)} 종가에 패시브 매매 · 예상 유입 = 1배 ETF 순자산 × 편입 후 비중, 배 = 20일 평균 거래대금 대비${R.err != null ? ` · 신한 추정과 차이 최대 ${R.err.toFixed(0)}%` : ''} · 자세히는 수급 탭`,
      judge('rebal') + idx, false);
  }
  function hist() {
    const H = P.hist || [];
    if (!H.length) return '';
    return card('판단 기록', '앞 거래일들이 적어 둔 볼 것과 그다음 거래일 점검 — 날짜를 바꿔 보면 하루씩 쌓인 것을 볼 수 있음',
      H.map(h => `<div class="dl-grp"><div class="dl-grp-h">${md(h.d)}</div>${h.recap.length ? `<ul class="dl-recap">${h.recap.map(l => `<li>${U.num(l)}</li>`).join('')}</ul>` : ''}
        ${h.next.length ? `<ol class="dl-next">${h.next.map(l => `<li>${U.num(l)}</li>`).join('')}</ol>` : ''}</div>`).join(''), false);
  }

  function stateTag(r) {
    return `<span class="dl-st ${STATE_CLS[r.state] || ''}" title="${U.esc(P.rules.state[r.state] || '')}">${r.state}</span>`;
  }

  function look() {
    const by = Object.fromEntries(P.watch.map(r => [r.c, r]));
    const groups = P.look.map(g => {
      const its = g.items.map(cd => by[cd]).filter(Boolean);
      const ttl = g.kind === 'event' ? `${U.esc(g.title)} <span class="pill">${md(g.d)} · D-${g.dday}</span>`
        : g.kind === 'basket' ? `${U.esc(g.title)} <span class="muted small">바스켓 ${its.length}</span>` : '개별';
      return `<div class="dl-grp"><div class="dl-grp-h">${ttl}</div><div class="dl-items">${its.map(r =>
        `<span class="dl-it">${link(r)} ${stateTag(r)} <span class="${c(r.since)} small">${p1(r.since)}</span>${r.tier ? `<span class="tag">T${r.tier}</span>` : ''}</span>`).join('')}</div></div>`;
    }).join('');
    return card('볼 곳', `20일 신고가 장부 ${P.watch.length}종목을 일정 → 섹터 → 개별로 묶음 · 숫자는 첫 신고가일 대비 지금`,
      (groups || '<p class="muted">없음</p>') + judge('look'), false);
  }

  function flow() {
    const t = B().titles;
    return card('장 흐름', '', fig(t.index, pathChart(P.index), '10분 캔들, 1분마다 받은 지수로 만듦. 점선은 전일 종가') +
      fig(t.investor, invChart(), '누적 순매수(억원). 점은 마감 뒤 확정 집계. 장중 집계에 없는 마감 동시호가와 시간외가 더해져 선 끝과 다름') + futpos());
  }
  function sectors() {
    const chip = (r, kind) => `<span class="dl-chip ${kind}" title="${U.esc(`${r.g} · ${r.n}종목 중 ${r.up} 상승 · 대표 ${r.lead.n} ${p2(r.lead.ch)} · 5일 ${U.eok(r.sum5, true)}`)}">${U.esc(r.g)} <b>${kind === 'mv' ? p2(r.ret) : U.eok(r.amt, true)}</b></span>`;
    const why = P.judge && P.judge.why ? Object.entries(P.judge.why).map(([g, t]) => `<p class="dl-why"><b>${U.esc(g)}</b> ${U.num(t)}</p>`).join('') : '';
    const secs = P.sectors;
    const sl = s => `<tr><td>${U.esc(s.name)}</td><td class="num ${c(s.ret)}">${p2(s.ret)}</td><td class="num">${s.up}/${s.n}</td><td>${U.esc(s.lead.n)} <span class="${c(s.lead.ch)}">${p2(s.lead.ch)}</span></td></tr>`;
    return card('업종 자세히', '돈이 드나든 업종, 크게 움직인 업종, 시총가중 등락 상위와 하위', `${judge('flow')}
      <div class="dl-chips"><div><span class="dl-lab">돈 들어온 곳</span>${P.sec.in.map(r => chip(r, 'in')).join('')}</div>
        <div><span class="dl-lab">돈 빠진 곳</span>${P.sec.out.map(r => chip(r, 'out')).join('')}</div>
        <div><span class="dl-lab">크게 움직인 곳</span>${P.sec.move.map(r => chip(r, 'mv')).join('')}</div></div>${why}
      <h3>업종 상위와 하위</h3><div class="tbl-wrap"><table class="tbl"><tbody>${secs.map(sl).join('')}</tbody></table></div>`, false);
  }

  function persist() {
    const rows = P.sec.persist.map(r => ({ x: r.sum5, y: r.streak, r: 3 + Math.min(9, r.nh * 1.5), label: r.g,
      cls: r.streak > 0 ? 'pos' : 'neg', tip: `${r.g} · 오늘 ${U.eok(r.amt, true)} · 5일 ${U.eok(r.sum5, true)} · 20일 ${U.eok(r.sum20, true)} · ${Math.abs(r.streak)}일 연속 ${r.streak > 0 ? '유입' : '유출'} · 신고가 ${r.nh}` }));
    return card('이어지는 곳', '업종별 외국인+기관 순매수 — 가로 5일 합, 세로 같은 방향으로 이어진 거래일(아래는 유출), 점 크기 = 오늘 신고가 수',
      scatter(rows, { xl: '5일 순매수', yl: '연속 일수', xfmt: v => U.eok(v, true), yfmt: v => `${v}일` }) + judge('persist'), false);
  }

  function ledger() {
    const rows = P.watch.filter(r => r.ma60 != null).map(r => ({ x: r.f20, y: r.ma60, r: 4, label: r.n, cls: STATE_CLS[r.state],
      tip: `${r.n} · ${r.state} · 60일선 ${p1(r.ma60)} · 20일 외국인+기관 ${U.eok(r.f20, true)}` }));
    const tr = r => `<tr><td>${link(r)} <span class="tag">${AXL[r.ax]}</span></td><td>${stateTag(r)}</td><td class="small muted">${U.esc(r.w || '')}</td>
      <td class="num">${md(r.first)} ${U.eok(r.mc0)}</td><td class="num ${c(r.top)}">${p1(r.top)}</td><td class="num ${c(r.since)}">${p1(r.since)} <span class="muted small">${U.eok(r.mc)}</span></td>
      <td class="num ${c(r.dd)}">${p1(r.dd)}</td><td class="num">${md(r.last)} · ${r.cnt}회</td><td class="num ${c(r.f20)}">${U.eok(r.f20, true)}</td>
      <td>${r.tier ? `T${r.tier}` : ''}</td><td class="small">${r.ev ? `${md(r.ev.d)} ${U.esc(r.ev.name)}` : ''}</td></tr>`;
    const th = '<thead><tr><th>종목</th><th>상태</th><th>업종</th><th class="num">첫 신고가 · 시총</th><th class="num">그동안 최고</th><th class="num">지금</th><th class="num">최고 대비</th><th class="num">마지막 · 횟수</th><th class="num">20일 수급</th><th>티어</th><th>다음 일정</th></tr></thead>';
    const order = { '이어짐': 0, '쉬는 구간': 1, '밀림': 2 };
    const sorted = [...P.watch].sort((a, b) => order[a.state] - order[b.state] || b.mc - a.mc);
    const ended = P.ended.length ? `<h3>빠진 종목 <span class="muted small">최고 대비 ${P.rules.out}% 넘게 밀림 — 20거래일 창이 지나면 목록에서 사라짐</span></h3>
      <div class="tbl-wrap"><table class="tbl">${th}<tbody>${P.ended.map(tr).join('')}</tbody></table></div>` : '';
    return card('신고가 장부', `최근 ${P.rules.win}거래일 52주·역사적 신고가 · 시총은 첫 신고가일 종가 기준 · 상태: 이어짐 / 쉬는 구간(최고 대비 ${P.rules.rest}% 안) / 밀림 / 끝(${P.rules.out}% 넘게)`,
      scatter(rows, { xl: '20일 외국인+기관 순매수', yl: '60일선 대비', xfmt: v => U.eok(v, true), yfmt: v => `${v > 0 ? '+' : ''}${v}%`,
        note: '오른쪽일수록 수급이 많이 들어왔고, 위일수록 60일선보다 높이 있음' }) + judge('ledger') +
      `<div class="tbl-wrap"><table class="tbl dl-led">${th}<tbody>${sorted.map(tr).join('')}</tbody></table></div>${ended}`, false);
  }

  function events() {
    const ev = P.events.map(e => {
      const sc = e.bear || e.base || e.bull ? `<div class="dl-sc3">${e.bull ? `<p><span class="up">좋으면</span> ${U.esc(e.bull)}</p>` : ''}${e.base ? `<p><span class="muted">기본</span> ${U.esc(e.base)}</p>` : ''}${e.bear ? `<p><span class="down">나쁘면</span> ${U.esc(e.bear)}</p>` : ''}</div>` : '';
      const ms = P.watch.filter(r => r.ev && r.ev.name === e.name && r.ev.d === e.d);   // 종목은 가장 가까운 일정 한 곳에만
      return `<details class="dl-ev"${e.dday <= 2 && (sc || ms.length) ? ' open' : ''}><summary><b>${md(e.d)}${e.t ? ` ${e.t}` : ''}</b> ${U.esc(e.name)} <span class="pill">D-${e.dday}</span>${ms.length ? ` <span class="muted small">장부 ${ms.length}</span>` : ''}</summary>
        ${sc}${ms.length ? `<div class="dl-items">${ms.map(r => `<span class="dl-it">${link(r)} ${stateTag(r)} <span class="${c(r.since)} small">${p1(r.since)}</span></span>`).join('')}</div>` : ''}${e.src ? `<p class="muted small">${U.esc(e.src)}</p>` : ''}</details>`;
    }).join('');
    return card('남은 일정', '위클리 일정 + 만기·정기변경 자동 · 업종 태그가 붙은 일정에 장부 종목을 이음 · 시각은 한국 시간', (ev || '<p class="muted">없음</p>') + judge('events'), false);
  }

  function mat(r) {
    const m = (r.mat || [])[0];
    const a = r.alert ? `<span class="tag warn">${U.esc(r.alert)}</span> ` : '';
    const w = r.why;                               // nh_reason.py 가 찾은 이유 한 줄과 확실한 정도
    if (w && w.line) return `${a}<span class="tag">${U.esc(w.grade)}</span> <span class="small">${U.esc(w.line)}</span> ${w.url ? `<a href="${U.url(w.url)}" target="_blank" rel="noopener" class="small">${U.esc(w.src || '근거')}</a>` : `<span class="muted small">${U.esc(w.src || '')}</span>`}`;
    if (!m) return `${a}<span class="muted small">재료 못 찾음</span>`;
    return `${a}<a href="${U.url(m.url)}" target="_blank" rel="noopener" class="small">${U.esc(m.title)}</a> <span class="muted small">${U.esc(m.src || m.kind || '')} ${U.esc(m.t || '')}</span>`;
  }

  const GR = ['확인', '연결', '수급'];
  function reasons() {
    const by = Object.fromEntries(P.newhigh.rows.map(r => [r.c, r])), g = B().groups, tl = B().tally, mx = Math.max(...tl.map(([, v]) => GR.reduce((a, k) => a + v[k], 0)));
    const sum = k => tl.reduce((a, [, v]) => a + v[k], 0);
    const chart = `<div class="dl-bars dl-tally">${tl.map(([k, v]) => `<div><span>${U.esc(k)}</span><i>${GR.map((q, n) => `<u class="g${n}" style="width:${(v[q] / mx * 100).toFixed(1)}%"></u>`).join('')}</i><b>${GR.reduce((a, q) => a + v[q], 0)}</b></div>`).join('')}</div>
      <p class="dl-legend">${GR.map((q, n) => `<span><i class="g${n}"></i>${q} ${sum(q)}</span>`).join('')}</p>`;
    const row = r => `<div class="dl-nh"><div class="dl-nh-n">${link(r)} <span class="tag">${AXL[r.ax]}</span><div class="muted small">${U.esc(dot(r.w || ''))}${r.new ? '' : `, ${r.run}일째`}</div></div>
      <div class="dl-nh-c">${r.cd ? candles(r.cd, 132, 40) : ''}</div>
      <div class="dl-nh-v"><b class="${c(r.ch)}">${p2(r.ch)}</b><span class="muted small">${U.eok(r.mc)}${r.vx ? `, 거래 ${r.vx.toFixed(1)}배` : ''}</span></div>
      <div class="dl-nh-w">${r.alert ? `<span class="tag warn">${U.esc(r.alert)}</span> ` : ''}${U.num(dot(r.why.line))} ${r.why.url ? `<a href="${U.url(r.why.url)}" target="_blank" rel="noopener" class="small">${U.esc(r.why.src || '근거')}</a>` : ''} <span class="dl-g g${GR.indexOf(r.why.grade)}">${U.esc(r.why.grade)}</span></div></div>`;
    const memo = judge('nh') + judge('nh60');
    return card(`신고가 ${P.newhigh.rows.length}종목, 왜 올랐나`, '', fig(B().titles.reason, chart, '확인은 그 종목을 다룬 공시, 기사, 리포트가 있음. 연결은 테마, 업종, 최근 재료로 이어 봄. 수급은 재료를 못 찾아 숫자로만 설명') +
      `<h3>전 종목과 이유</h3>` + g.map(([k, cs], i) => `<details class="dl-rg"${i ? '' : ' open'}><summary><b>${U.esc(k)}</b> ${cs.length}종목 <span class="muted small">${cs.slice(0, 6).map(x => U.esc(by[x].n)).join(', ')}${cs.length > 6 ? ' 등' : ''}</span></summary>${cs.map(x => row(by[x])).join('')}</details>`).join('') +
      `<p class="muted small">시총 1,000억 이상, 종가 기준. 거래는 20일 평균 대비, 작은 그림은 최근 40거래일 캔들. 이유는 AI가 찾아 쓰고 주소와 숫자를 코드로 대조함</p>` +
      (memo ? `<details class="dl-more"><summary>52주와 60일 신고가로 나눠 본 메모</summary>${memo}</details>` : ''));
  }
  // 종목마다 이유를 찾기 전(12/29 전) 날짜는 그때 표 그대로
  function newhigh() {
    if (B().groups.length) return reasons();
    const rows = P.newhigh.rows || [];
    const tbl = (rs, ttl) => {
      const v = [...rs].sort((a, b) => (b.vx || 0) - (a.vx || 0));
      return `<h3>${ttl} <span class="muted small">${v.length}종목 · 거래량 2배 이상 ${v.filter(r => (r.vx || 0) >= 2).length}</span></h3>
        <div class="tbl-wrap"><table class="tbl"><thead><tr><th>종목</th><th></th><th class="num">등락</th><th class="num">시총</th><th class="num">거래량 배수</th><th class="num">외국인·기관</th><th>재료</th></tr></thead><tbody>${v.map(r =>
          `<tr class="${(r.vx || 0) >= 2 ? 'hot' : ''}"><td>${link(r)} <span class="tag">${AXL[r.ax]}</span>${r.new ? '' : ` <span class="muted small">${r.run}일째</span>`}<div class="muted small">${U.esc(r.w || '')}</div></td>
          <td class="${c(r.ch)}">${r.cd ? candles(r.cd) : spark(r.spark)}</td><td class="num ${c(r.ch)}">${p2(r.ch)}</td><td class="num">${U.eok(r.mc)}</td>
          <td class="num">${r.vx ? `${r.vx.toFixed(1)}배` : '–'}</td><td class="num small"><span class="${c(r.f1)}">${U.eok(r.f1, true)}</span> · <span class="${c(r.o1)}">${U.eok(r.o1, true)}</span></td><td class="dl-mat">${mat(r)}</td></tr>`).join('')}</tbody></table></div>`;
    };
    return card('오늘 신고가', `시총 1,000억 이상 ${P.newhigh.n_universe || ''}종목 중 · 종가 기준 · 거래량 배수 = 직전 20일 평균 대비 · 작은 그림은 최근 40거래일 캔들`,
      tbl(rows.filter(r => r.ax === 'hist' || r.ax === 'w52'), '52주·역사적') + judge('nh') +
      tbl(rows.filter(r => r.ax === 'd120' || r.ax === 'd60'), '60일(120일 포함)') + judge('nh60'));
  }

  function news() {
    const mv = P.movers.map(r => `<tr><td>${link(r)}<div class="muted small">${U.esc(r.w || '')}</div></td><td class="num ${c(r.ch)}">${p2(r.ch)}</td><td class="num">${U.eok(r.mc)}</td><td class="dl-mat">${mat(r)}</td></tr>`).join('');
    const hl = P.headlines.map(h => `<li><span class="muted small">${U.esc(h.t)} ${U.esc(h.src)}</span> <a href="${U.url(h.url)}" target="_blank" rel="noopener">${U.esc(h.title)}</a></li>`).join('');
    const ipo = P.ipo || {};
    const ip = (ipo.recent || []).map(r => `<tr><td>${link(r)}</td><td class="num">${r.td}거래일</td><td class="num ${c(r.ch)}">${p2(r.ch)}</td><td class="num ${c(r.ret)}">${U.pct(r.ret)}</td><td class="num">${U.eok(r.mc)}</td></tr>`).join('');
    const un = (ipo.unlock_today || []).concat(ipo.unlock_next || []).map(u => `<tr><td>${md(u.d)}</td><td>${link(u)}</td><td class="small">${U.esc(u.k.join(' · '))}</td>
      <td class="num">${U.eok(u.val)}</td><td class="num">${(u.pct * 100).toFixed(1)}%</td><td class="num">${u.days.toFixed(1)}배</td><td class="num ${c(u.ch)}">${p2(u.ch)}</td><td class="num ${c(u.ret)}">${U.pct(u.ret)}</td></tr>`).join('');
    const unT = un ? `<h3>보호예수 해제 <span class="muted small">오늘·다가오는 · 금액은 지금 주가 기준 · 배수 = 20일 평균 거래대금 대비</span></h3>
      <div class="tbl-wrap"><table class="tbl"><thead><tr><th>날짜</th><th>종목</th><th>구분</th><th class="num">금액</th><th class="num">상장주식</th><th class="num">거래대금 배수</th><th class="num">오늘</th><th class="num">공모가 대비</th></tr></thead><tbody>${un}</tbody></table></div>` : '';
    return card('뉴스 → 주가 반응', `±10% 넘게 움직인 종목과 시총 상위 큰 변동 · 재료는 네이버 종목 뉴스·KIND 공시(장후 공시는 따로)`,
      `<div class="tbl-wrap"><table class="tbl"><tbody>${mv}</tbody></table></div>${judge('news')}
      ${ip ? `<h3>최근 상장 <span class="muted small">공모가 대비 · <a href="https://kimbob0604-cmyk.github.io/beoms-ipo/" target="_blank" rel="noopener">Beom's IPO</a></span></h3><div class="tbl-wrap"><table class="tbl"><thead><tr><th>종목</th><th class="num">상장 뒤</th><th class="num">오늘</th><th class="num">공모가 대비</th><th class="num">시총</th></tr></thead><tbody>${ip}</tbody></table></div>` : ''}
      ${unT}
      <details class="dl-hl"><summary class="small">장중 시장 기사 ${P.headlines.length}건</summary><ul>${hl}</ul></details>`, false);
  }

  function render() {
    $('daily').innerHTML = head() + (B().auto ? long() : '') + flow() + money() + themes() + newhigh() +
      '<h2 class="dl-sep">더 볼 것</h2>' + (B().auto ? '' : long()) + sectors() + persist() + rebal() + look() + ledger() + events() + news() + hist();
    $('foot').innerHTML = `<p><b>읽는 법</b> · 판단 재료 정리이며 매수·매도 권유가 아닙니다. 상태 이름표(이어짐·쉬는 구간·밀림·끝)는 그동안 최고 대비 거리만 나눈 관찰용입니다.
      가격은 KRX 정규장 종가(넥스트레이드 제외), 수급 금액은 수량 × 정규장 종가 어림, 종목은 회사 시총 1,000억 이상 보통주.</p>
      <p>출처: ${U.esc(P.sources)}.</p>`;
  }

  async function load(d) {
    try {
      P = await U.json(`data/daily/${d}.json`);
    } catch (e) {
      $('msg').hidden = false;
      $('msg').textContent = `${d} 데일리를 불러오지 못했습니다. (${e.message})`;
      return;
    }
    $('msg').hidden = true;
    render();
  }

  U.initTheme($('theme'));
  (async () => {
    try {
      await U.dates('daily', pg, $('date'), load);
    } catch (e) {
      $('msg').textContent = '데일리 목록을 불러오지 못했습니다.';
      return;
    }
    load(st.date);
  })();
})();
