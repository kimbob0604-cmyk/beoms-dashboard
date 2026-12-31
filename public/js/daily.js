// 데일리 탭: data/daily/<날짜>.json (daily_close.py → daily_page.py). 계획 docs/daily-close-plan.md
// - 순서: 결론(어제 점검·내일 볼 것) → 오늘 테마 → 외국인 포지션 → 장후 공시 → 정기변경 → 볼 곳(일정·섹터 바스켓·개별) → 장 흐름(지수·섹터 칩·업종) → 이어짐(업종 순매수) → 신고가 장부 → 일정 → 오늘 신고가 → 뉴스·IPO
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
  const J = k => (P.judge && P.judge[k]) || (k === 'themes' ? {} : []);

  // ── 작은 그림 ──
  function spark(vals, w = 92, h = 26) {
    const v = (vals || []).filter(x => x != null);
    if (v.length < 2) return '';
    const lo = Math.min(...v), hi = Math.max(...v), r = hi - lo || 1;
    const pts = v.map((x, i) => `${(i / (v.length - 1) * w).toFixed(1)},${(h - 2 - (x - lo) / r * (h - 4)).toFixed(1)}`).join(' ');
    return `<svg class="dl-spark" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}"><polyline points="${pts}" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>`;
  }

  function pathChart(idx) {
    const W = 520, H = 150, L = 34, R = 8, T = 10, B = 22;
    const ks = ['KOSPI', 'KOSDAQ'].filter(k => idx[k] && idx[k].path && idx[k].path.length);
    if (!ks.length) return '';
    const all = ks.flatMap(k => idx[k].path.map(p => p[1]));
    let lo = Math.min(0, ...all), hi = Math.max(0, ...all);
    const pad = (hi - lo) * 0.08 || 0.5; lo -= pad; hi += pad;
    const tmin = t => { const [h, m] = t.split(':').map(Number); return (h * 60 + m) - 540; };
    const x = t => L + Math.min(1, Math.max(0, tmin(t) / 390)) * (W - L - R);
    const y = v => T + (hi - v) / (hi - lo) * (H - T - B);
    const col = { KOSPI: 'var(--accent)', KOSDAQ: 'var(--inv-frgn)' };
    let s = `<svg class="dl-path" viewBox="0 0 ${W} ${H}">`;
    const step = (hi - lo) > 4 ? 1 : 0.5;
    for (let g = Math.ceil(lo / step) * step; g <= hi; g += step) {
      s += `<line x1="${L}" x2="${W - R}" y1="${y(g)}" y2="${y(g)}" class="${Math.abs(g) < 1e-9 ? 'zero' : 'grid'}"/><text x="${L - 4}" y="${y(g) + 3}" text-anchor="end">${g > 0 ? '+' : ''}${g.toFixed(step < 1 ? 1 : 0)}%</text>`;
    }
    for (const t of ['09:00', '11:00', '13:00', '15:30']) s += `<text x="${x(t)}" y="${H - 6}" text-anchor="${t === '15:30' ? 'end' : t === '09:00' ? 'start' : 'middle'}">${t}</text>`;
    for (const k of ks) {
      const pts = idx[k].path.map(p => `${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join(' ');
      s += `<polyline points="${pts}" fill="none" stroke="${col[k]}" stroke-width="1.8"/>`;
    }
    s += '</svg>';
    return `${s}<div class="dl-legend">${ks.map(k => `<span><i style="background:${col[k]}"></i>${k === 'KOSPI' ? '코스피' : '코스닥'}</span>`).join('')}</div>`;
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
  function head() {
    const conf = P.confirmed ? 'KRX 정규장 종가' : 'KRX 확정 전 — 종목별 수급의 정규장 종가로 맞춤(다음 날 아침 확정)';
    return `<div class="card dl-head">
      <div class="dl-date"><b>${U.dateLabel(P.date)} 장 마감</b><span class="muted small"> · ${conf} · 만든 시각 ${U.timeLabel(P.built)}</span></div>
      <ul class="dl-concl">${P.head.map(l => `<li>${U.num(l)}</li>`).join('')}</ul>
      ${P.head_auto ? '<p class="muted small">자동 문장(판단 줄은 저녁 정리 뒤 채워짐)</p>' : ''}
      ${J('recap').length ? `<h3>${near(P.prev, -1, '어제', '앞 거래일')} 판단 점검</h3><ul class="dl-recap">${J('recap').map(l => `<li>${U.num(l)}</li>`).join('')}</ul>` : ''}
      ${J('next').length ? `<h3>${near(P.next_day, 1, '내일', '다음 거래일')} 볼 것 <span class="muted small">다음 거래일 판단 점검이 이 줄로 맞춰 봄</span></h3><ol class="dl-next">${J('next').map(l => `<li>${U.num(l)}</li>`).join('')}</ol>` : ''}
    </div>`;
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
    return pa && pa.pts ? spark(pa.pts.map(p => p[1]), 120, 30) : '';
  }
  function themes() {
    const S = P.story || {}, jt = J('themes');
    if (!(S.themes || []).length) return '';
    const body = S.themes.map(t => {
      const tr = t.trigger, trc = new Set(tr ? tr.who.map(w => w.c) : []);
      const lead = t.lead.filter(z => !trc.has(z.c));
      const al = t.lead.filter(z => z.alert7).map(z => `${U.esc(z.n)} ${md(P.date.slice(0, 5) + z.alert7.t.slice(0, 5))} ${/예고/.test(z.alert7.title) ? '지정예고' : '지정'}`);
      return `<div class="dl-th"><div class="dl-th-h"><b>${U.esc(tname(t.name))}</b> <span class="${c(t.ret)}">${p1(t.ret)}</span>
          <span class="muted small">${t.n}종목 · ${t.up} 상승 · 대금 ${(t.tvx || 0).toFixed(1)}배${t.kind === 'fade' ? ' · 장중 올랐다 밀림' : ''}</span> ${spk(t.path)}</div>
        ${jt[t.name] ? `<p class="dl-judge">${U.num(jt[t.name])}</p>` : ''}
        <ul class="dl-th-l">
          ${t.path ? `<li><span class="muted">장중</span> ${pathTxt(t.path)}</li>` : ''}
          ${tr ? `<li><span class="muted">재료</span> ${U.esc(tr.t)} ${U.esc(tr.src || '')} <a href="${U.url(tr.url)}" target="_blank" rel="noopener">${U.esc(tr.title)}</a><br>
            <span class="muted">반응</span> ${tr.who.map(w => `${link(w)} <span class="${c(w.ch)}">${p1(w.ch)}</span>`).join(' · ')}</li>` : ''}
          ${lead.length ? `<li><span class="muted">크게 움직인 곳</span> ${lead.map(z => `${link(z)} <span class="${c(z.ch)}">${p1(z.ch)}</span>${t.kind === 'fade' && z.hi != null ? `<span class="muted small">(장중 ${p1(z.hi)})</span>` : ''}`).join(' · ')}</li>` : ''}
          ${t.alerts ? `<li><span class="muted">경보</span> 최근 7일 경고·예고 ${t.alerts}/${t.n}종목${al.length ? ` (${al.join(' · ')})` : ''}</li>` : ''}
        </ul></div>`;
    }).join('');
    return card('오늘 테마', '네이버 테마 중 대금 합 3,000억·시총 1,000억 이상 5종목 넘는 곳을 평균 등락 × 대금 배수로 고름 · 재료 = 크게 움직인 종목 여럿에 같이 걸린 기사', body);
  }
  function futpos() {
    const F = (P.story || {}).futpos;
    if (!F) return '';
    const jo = v => (Math.abs(v) >= 10000 ? `${v > 0 ? '+' : ''}${(v / 10000).toFixed(1)}조` : U.eok(v, true));
    const rows = F.rows.map(r => `<tr><td>${md(r.d)}</td><td class="num ${c(r.spot)}">${U.eok(r.spot, true)}</td><td class="num ${c(r.kq)}">${U.eok(r.kq, true)}</td>
      <td class="num ${c(r.fut)}">${r.fut == null ? '–' : `${r.fut > 0 ? '+' : ''}${r.fut.toLocaleString('ko-KR')}계약쯤`}</td><td class="num ${c(r.fut_eok)}">${r.fut_eok == null ? '–' : jo(r.fut_eok)}</td><td class="num ${c(r.prog)}">${U.eok(r.prog, true)}</td></tr>`).join('');
    const s5 = F.sum5;
    return card('외국인 포지션', '현물(코스피·코스닥) · K200 선물 외국인 순매수 금액, 계약 수는 종가로 나눈 근삿값 · 프로그램 — 같은 방향이면 방향 베팅, 반대면 헤지·차익',
      `${judge('futpos')}<p>오늘: ${U.esc(F.tilt)}<br>${U.esc(F.tilt5)}</p>
      <div class="tbl-wrap"><table class="tbl"><thead><tr><th>날짜</th><th class="num">코스피 현물</th><th class="num">코스닥 현물</th><th class="num">K200 선물</th><th class="num">선물 금액</th><th class="num">프로그램</th></tr></thead>
      <tbody>${rows}<tr class="muted"><td>5일</td><td class="num">${jo(s5.spot)}</td><td></td><td class="num">${s5.fut > 0 ? '+' : ''}${s5.fut.toLocaleString('ko-KR')}계약쯤</td><td class="num">${jo(s5.fut_eok)}</td><td></td></tr></tbody></table></div>`);
  }
  function after() {
    const A = (P.story || {}).after || [];
    if (!A.length) return '';
    return card('장후 공시', '시총 3,000억 이상 · 해지·임상·유상증자 같은 핵심어 · 시간외 = 정규장 종가 대비 18시 단일가',
      `${judge('after')}<ul class="dl-th-l">${A.map(z => `<li>${link(z)} 장중 <span class="${c(z.ch)}">${p1(z.ch)}</span>${z.ah != null ? ` · 시간외 <b class="${c(z.ah)}">${p1(z.ah)}</b>` : ''} <span class="muted small">${U.eok(z.mc)}</span><br>${U.esc(z.title)}
        ${z.theme && z.theme.path && Math.abs(z.ah || 0) >= 5 ? `<br><span class="muted">같은 테마</span> ${U.esc(tname(z.theme.name))} ${p1(z.theme.ret)}: ${pathTxt(z.theme.path)}` : ''}</li>`).join('')}</ul>`);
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
      judge('rebal') + idx);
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
      (groups || '<p class="muted">없음</p>') + judge('look'));
  }

  function flow() {
    const ix = k => {
      const x = P.index[k]; if (!x) return '';
      const tv = P.tv[k];
      return `<div class="dl-ix"><div class="dl-ix-n">${k === 'KOSPI' ? '코스피' : '코스닥'} <b>${x.close.toLocaleString('ko-KR', { maximumFractionDigits: 2 })}</b> <span class="${c(x.change_pct)}">${p2(x.change_pct)}</span></div>
        <div class="small muted">외국인 <span class="${c(x.frgn)}">${U.eok(x.frgn, true)}</span> · 기관 <span class="${c(x.org)}">${U.eok(x.org, true)}</span> · 개인 <span class="${c(x.ind)}">${U.eok(x.ind, true)}</span>
        · 오름 ${x.up} / 내림 ${x.down}${tv && tv.today && tv.avg20 ? ` · 거래대금 20일 평균의 ${(tv.today / tv.avg20).toFixed(2)}배` : ''}</div></div>`;
    };
    const chip = (r, kind) => `<span class="dl-chip ${kind}" title="${U.esc(`${r.g} · ${r.n}종목 중 ${r.up} 상승 · 대표 ${r.lead.n} ${p2(r.lead.ch)} · 5일 ${U.eok(r.sum5, true)}`)}">${U.esc(r.g)} <b>${kind === 'mv' ? p2(r.ret) : U.eok(r.amt, true)}</b></span>`;
    const why = P.judge && P.judge.why ? Object.entries(P.judge.why).map(([g, t]) => `<p class="dl-why"><b>${U.esc(g)}</b> ${U.num(t)}</p>`).join('') : '';
    const secs = P.sectors;
    const sl = s => `<tr><td>${U.esc(s.name)}</td><td class="num ${c(s.ret)}">${p2(s.ret)}</td><td class="num">${s.up}/${s.n}</td><td>${U.esc(s.lead.n)} <span class="${c(s.lead.ch)}">${p2(s.lead.ch)}</span></td></tr>`;
    const contrib = P.contrib;
    return card('장 흐름', '지수 분봉 · 외국인+기관 순매수(정규장 종가 × 수량) 업종 칩 · 업종 시총가중 등락',
      `<div class="dl-ixs">${ix('KOSPI')}${ix('KOSDAQ')}</div>${pathChart(P.index)}${judge('flow')}
      <div class="dl-chips"><div><span class="dl-lab">돈 들어온 곳</span>${P.sec.in.map(r => chip(r, 'in')).join('')}</div>
        <div><span class="dl-lab">돈 빠진 곳</span>${P.sec.out.map(r => chip(r, 'out')).join('')}</div>
        <div><span class="dl-lab">크게 움직인 곳</span>${P.sec.move.map(r => chip(r, 'mv')).join('')}</div></div>${why}
      <div class="dl-two"><div><h3>코스피 기여</h3><table class="tbl"><tbody>${contrib.slice(0, 5).concat(contrib.slice(-5)).map(r =>
        `<tr><td>${link(r)}</td><td class="num ${c(r.ch)}">${p2(r.ch)}</td><td class="num ${c(r.pt)}">${r.pt > 0 ? '+' : ''}${r.pt.toFixed(1)}pt</td></tr>`).join('')}</tbody></table></div>
        <div><h3>업종 상·하위</h3><table class="tbl"><tbody>${secs.map(sl).join('')}</tbody></table></div></div>`);
  }

  function persist() {
    const rows = P.sec.persist.map(r => ({ x: r.sum5, y: r.streak, r: 3 + Math.min(9, r.nh * 1.5), label: r.g,
      cls: r.streak > 0 ? 'pos' : 'neg', tip: `${r.g} · 오늘 ${U.eok(r.amt, true)} · 5일 ${U.eok(r.sum5, true)} · 20일 ${U.eok(r.sum20, true)} · ${Math.abs(r.streak)}일 연속 ${r.streak > 0 ? '유입' : '유출'} · 신고가 ${r.nh}` }));
    return card('이어지는 곳', '업종별 외국인+기관 순매수 — 가로 5일 합, 세로 같은 방향으로 이어진 거래일(아래는 유출), 점 크기 = 오늘 신고가 수',
      scatter(rows, { xl: '5일 순매수', yl: '연속 일수', xfmt: v => U.eok(v, true), yfmt: v => `${v}일` }) + judge('persist'));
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
      `<div class="tbl-wrap"><table class="tbl dl-led">${th}<tbody>${sorted.map(tr).join('')}</tbody></table></div>${ended}`);
  }

  function events() {
    const ev = P.events.map(e => {
      const sc = e.bear || e.base || e.bull ? `<div class="dl-sc3">${e.bull ? `<p><span class="up">좋으면</span> ${U.esc(e.bull)}</p>` : ''}${e.base ? `<p><span class="muted">기본</span> ${U.esc(e.base)}</p>` : ''}${e.bear ? `<p><span class="down">나쁘면</span> ${U.esc(e.bear)}</p>` : ''}</div>` : '';
      const ms = P.watch.filter(r => r.ev && r.ev.name === e.name && r.ev.d === e.d);   // 종목은 가장 가까운 일정 한 곳에만
      return `<details class="dl-ev"${e.dday <= 2 && (sc || ms.length) ? ' open' : ''}><summary><b>${md(e.d)}${e.t ? ` ${e.t}` : ''}</b> ${U.esc(e.name)} <span class="pill">D-${e.dday}</span>${ms.length ? ` <span class="muted small">장부 ${ms.length}</span>` : ''}</summary>
        ${sc}${ms.length ? `<div class="dl-items">${ms.map(r => `<span class="dl-it">${link(r)} ${stateTag(r)} <span class="${c(r.since)} small">${p1(r.since)}</span></span>`).join('')}</div>` : ''}${e.src ? `<p class="muted small">${U.esc(e.src)}</p>` : ''}</details>`;
    }).join('');
    return card('남은 일정', '위클리 일정 + 만기·정기변경 자동 · 업종 태그가 붙은 일정에 장부 종목을 이음 · 시각은 한국 시간', (ev || '<p class="muted">없음</p>') + judge('events'));
  }

  function mat(r) {
    const m = (r.mat || [])[0];
    const a = r.alert ? `<span class="tag warn">${U.esc(r.alert)}</span> ` : '';
    const w = r.why;                               // nh_reason.py 가 찾은 이유 한 줄과 확실한 정도
    if (w && w.line) return `${a}<span class="tag">${U.esc(w.grade)}</span> <span class="small">${U.esc(w.line)}</span> ${w.url ? `<a href="${U.url(w.url)}" target="_blank" rel="noopener" class="small">${U.esc(w.src || '근거')}</a>` : `<span class="muted small">${U.esc(w.src || '')}</span>`}`;
    if (!m) return `${a}<span class="muted small">재료 못 찾음</span>`;
    return `${a}<a href="${U.url(m.url)}" target="_blank" rel="noopener" class="small">${U.esc(m.title)}</a> <span class="muted small">${U.esc(m.src || m.kind || '')} ${U.esc(m.t || '')}</span>`;
  }

  function newhigh() {
    const rows = P.newhigh.rows || [];
    const tbl = (rs, ttl) => {
      const v = [...rs].sort((a, b) => (b.vx || 0) - (a.vx || 0));
      return `<h3>${ttl} <span class="muted small">${v.length}종목 · 거래량 2배 이상 ${v.filter(r => (r.vx || 0) >= 2).length}</span></h3>
        <div class="tbl-wrap"><table class="tbl"><thead><tr><th>종목</th><th></th><th class="num">등락</th><th class="num">시총</th><th class="num">거래량 배수</th><th class="num">외국인·기관</th><th>재료</th></tr></thead><tbody>${v.map(r =>
          `<tr class="${(r.vx || 0) >= 2 ? 'hot' : ''}"><td>${link(r)} <span class="tag">${AXL[r.ax]}</span>${r.new ? '' : ` <span class="muted small">${r.run}일째</span>`}<div class="muted small">${U.esc(r.w || '')}</div></td>
          <td class="${c(r.ch)}">${spark(r.spark)}</td><td class="num ${c(r.ch)}">${p2(r.ch)}</td><td class="num">${U.eok(r.mc)}</td>
          <td class="num">${r.vx ? `${r.vx.toFixed(1)}배` : '–'}</td><td class="num small"><span class="${c(r.f1)}">${U.eok(r.f1, true)}</span> · <span class="${c(r.o1)}">${U.eok(r.o1, true)}</span></td><td class="dl-mat">${mat(r)}</td></tr>`).join('')}</tbody></table></div>`;
    };
    return card('오늘 신고가', `시총 1,000억 이상 ${P.newhigh.n_universe || ''}종목 중 · 종가 기준 · 거래량 배수 = 직전 20일 평균 대비 · 작은 그림은 종가 60일`,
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
    $('daily').innerHTML = head() + themes() + futpos() + after() + rebal() + look() + flow() + persist() + ledger() + events() + newhigh() + news() + hist();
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
