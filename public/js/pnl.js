// 내 수익률 (이 맥 전용): serve.py /api/pnl ← pnl.view (키움 잔고 × 장중 1분 시세)
// 공개 사이트에는 이 화면이 없다(publish_hold.txt). 장중에는 1분마다 다시 읽는다.
(() => {
  const $ = id => document.getElementById(id);
  const won = v => v == null ? '–' : Math.round(v).toLocaleString('ko-KR');
  const eok = v => {
    if (v == null) return '–';
    const a = Math.abs(v);
    if (a >= 1e8) return (v / 1e8).toFixed(a >= 1e10 ? 0 : 2).replace(/\.?0+$/, '') + '억';
    if (a >= 1e4) return Math.round(v / 1e4).toLocaleString('ko-KR') + '만';
    return won(v);
  };
  const pct = (v, d = 2) => v == null ? '–' : (v > 0 ? '+' : '') + v.toFixed(d) + '%';
  const sgn = v => v == null ? '' : v > 0 ? 'up' : v < 0 ? 'down' : '';
  const signWon = v => v == null ? '–' : (v > 0 ? '+' : '') + eok(v);
  const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  let busy = false, shown = false;                 // shown: 잔고를 한 번이라도 그렸는가

  function kpi(label, main, sub, cls = '') {
    return `<div class="card pnl-k"><div class="pnl-kl">${label}</div><div class="pnl-kv ${cls}">${main}</div><div class="pnl-ks">${sub}</div></div>`;
  }

  function chart(h) {
    if (h.length < 2) return '<p class="sub">기록이 이틀 넘게 쌓이면 누적 선이 그려집니다(평일 9시 뒤 이 화면을 열면 그날 값이 남습니다).</p>';
    const W = 860, H = 200, P = 34;
    const ser = [['cum', '내 계좌', 'var(--up)'], ['cum_kospi', '코스피', 'var(--muted)'], ['cum_kosdaq', '코스닥', 'var(--down)']];
    const vals = h.flatMap(r => ser.map(s => r[s[0]])).filter(v => v != null);
    let lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
    if (hi - lo < 1) { hi += 0.5; lo -= 0.5; }
    const x = i => P + i * (W - P - 8) / (h.length - 1);
    const y = v => 8 + (hi - v) * (H - 30) / (hi - lo);
    const lines = ser.map(([k, , c]) => {
      const pts = h.map((r, i) => r[k] == null ? null : `${x(i).toFixed(1)},${y(r[k]).toFixed(1)}`).filter(Boolean).join(' ');
      return `<polyline points="${pts}" fill="none" stroke="${c}" stroke-width="${k === 'cum' ? 2.4 : 1.4}"/>`;
    }).join('');
    const z = `<line x1="${P}" x2="${W - 8}" y1="${y(0)}" y2="${y(0)}" stroke="var(--line)"/>`;
    const lab = `<text x="2" y="${y(hi) + 4}" class="pnl-ax">${hi.toFixed(1)}%</text><text x="2" y="${y(lo) + 4}" class="pnl-ax">${lo.toFixed(1)}%</text>`
      + `<text x="${P}" y="${H - 4}" class="pnl-ax">${h[0].d}</text><text x="${W - 8}" y="${H - 4}" class="pnl-ax" text-anchor="end">${h[h.length - 1].d}</text>`;
    const leg = ser.map(([k, n, c]) => `<span><i style="background:${c}"></i>${n} ${pct(h[h.length - 1][k])}</span>`).join('');
    return `<div class="pnl-leg">${leg}</div><svg viewBox="0 0 ${W} ${H}" class="pnl-svg">${z}${lines}${lab}</svg>`;
  }

  function table(rows) {
    const head = '<thead><tr><th>종목</th><th>비중</th><th>오늘</th><th>기여</th><th>오늘 손익</th><th>평가</th><th>평단 대비</th><th>평가 손익</th><th>수량</th><th>평단</th><th>현재가</th></tr></thead>';
    const body = rows.map(r => `<tr class="${r.wrong ? 'pnl-wrong' : ''}">
      <td class="l"><a href="./?s=${esc(r.c)}" target="_blank">${esc(r.n)}</a> <span class="muted">${esc(r.c)}</span>${r.wrong ? ' <span class="pnl-tag">−10%</span>' : ''}${r.crd !== '00' ? ' <span class="pnl-tag">신용</span>' : ''}${r.traded ? ' <span class="pnl-tag soft">오늘 매매</span>' : ''}</td>
      <td>${r.w == null ? '–' : r.w.toFixed(1) + '%'}</td>
      <td class="${sgn(r.ch)}">${pct(r.ch)}</td>
      <td class="${sgn(r.contrib)}">${r.contrib == null ? '–' : (r.contrib > 0 ? '+' : '') + r.contrib.toFixed(2) + '%p'}</td>
      <td class="${sgn(r.day)}">${signWon(r.day)}</td>
      <td>${eok(r.eval)}</td>
      <td class="${sgn(r.avgr)}">${pct(r.avgr, 1)}</td>
      <td class="${sgn(r.pl)}">${signWon(r.pl)}</td>
      <td>${won(r.q)}</td><td>${won(r.avg)}</td>
      <td>${won(r.px)}${r.src === 'kiwoom' ? '<span class="muted" title="장중 시세가 없어 키움 현재가">*</span>' : ''}</td></tr>`).join('');
    return head + '<tbody>' + body + '</tbody>';
  }

  function render(v) {
    if (!v.ok) {
      $('msg').textContent = v.err || '불러오지 못했습니다';
      $('msg').hidden = false;
      return;
    }
    $('msg').hidden = !v.err;
    $('msg').textContent = v.err ? `키움 조회 실패 — 마지막으로 읽은 잔고로 보여 줍니다: ${v.err}` : '';
    const ex = v.ex_kospi;
    $('kpi').innerHTML = [
      kpi('오늘', pct(v.day_ret), `${signWon(v.day)} · 코스피 ${pct(v.kospi)} · 코스닥 ${pct(v.kosdaq)}`, sgn(v.day_ret)),
      kpi('코스피 대비', ex == null ? '–' : (ex > 0 ? '+' : '') + ex.toFixed(2) + '%p', '오늘 계좌 수익률 − 코스피 등락률', sgn(ex)),
      kpi('평가 손익', pct(v.plr), `${signWon(v.pl)} (매입 ${eok(v.buy)}, 수수료·세금 뺌)`, sgn(v.plr)),
      kpi('계좌 자산', eok(v.asset), `주식 ${eok(v.stock)} · 현금·기타 ${eok(v.cash)}${v.loan ? ` (신용 대출 ${eok(v.loan)} 뺀 값)` : ''}`),
      kpi('보유', `${v.n}종목`, v.wrong_n ? `평단 대비 −10% 이하 ${v.wrong_n}종목` : '평단 대비 −10% 이하 없음', v.wrong_n ? 'down' : ''),
    ].join('');
    const h = v.hist || [];
    $('hist-box').hidden = false;
    $('hist-sub').textContent = h.length ? `${h[0].d}부터 ${h.length}일 · 날마다 오늘 수익률을 이어 곱함(입출금 영향 없음)` : '';
    $('hist').innerHTML = chart(h);
    $('rows-box').hidden = false;
    $('rows-sub').textContent = '평가 큰 순 · 기여 = 오늘 손익 ÷ 어제 계좌 자산';
    $('rows').innerHTML = table(v.rows || []);
    $('foot').textContent = `잔고 ${(v.snap_at || '').replace('T', ' ')} 키움 · 시세 ${v.quote_at ? v.quote_at.replace('T', ' ') : '장중 시세 없음(키움 현재가)'}`
      + ' · 오늘 손익은 수량 × (지금가 − 전일종가)라 오늘 사고판 몫은 근사 · 현금·기타는 잔고를 읽은 때 값';
  }

  // ---------- 종목별 일봉 + 내 타점 ----------
  const fmtD = d => `${+d.slice(4, 6)}/${+d.slice(6, 8)}`;
  const charts = {};          // 코드 → 받은 값 (화면을 다시 그려도 다시 받지 않음, ↻ 누르면 비움)
  let chartsKey = '';

  function candleSvg(v) {
    const cs = v.candles || [];
    if (!cs.length) return '<p class="sub">일봉이 없습니다</p>';
    const W = 640, H = 260, L = 6, R = 70, T = 10, B = 22;
    const ps = cs.flatMap(c => [c[2], c[3]]).concat((v.marks || []).map(m => m.px)).concat(v.avg ? [v.avg] : []).filter(Boolean);
    let lo = Math.min(...ps), hi = Math.max(...ps);
    const pad = (hi - lo) * 0.06 || hi * 0.02;
    lo -= pad; hi += pad;
    const n = cs.length, bw = (W - L - R) / n;
    const x = i => L + (i + 0.5) * bw;
    const y = p => T + (hi - p) * (H - T - B) / (hi - lo);
    const idx = {};
    cs.forEach((c, i) => { idx[c[0]] = i; });
    const body = cs.map((c, i) => {
      const [, o, h, l, cl] = c, up = cl >= o, col = up ? 'var(--up)' : 'var(--down)';
      const yt = y(Math.max(o, cl)), hgt = Math.max(1, Math.abs(y(o) - y(cl)));
      return `<line x1="${x(i)}" x2="${x(i)}" y1="${y(h)}" y2="${y(l)}" stroke="${col}" opacity=".45"/>`
        + `<rect x="${x(i) - bw * 0.35}" y="${yt}" width="${Math.max(1, bw * 0.7)}" height="${hgt}" fill="${col}" opacity=".35"/>`;
    }).join('');
    const avg = v.avg ? `<line x1="${L}" x2="${W - R}" y1="${y(v.avg)}" y2="${y(v.avg)}" stroke="var(--text)" stroke-dasharray="4 3" opacity=".7"/>`
      + `<text x="${W - R + 4}" y="${y(v.avg) + 4}" class="pnl-ax">평단 ${won(v.avg)}</text>` : '';
    const last = cs[n - 1][4];
    const lastT = `<text x="${W - R + 4}" y="${y(last) + 4}" class="pnl-ax" font-weight="700">${won(last)}</text>`;
    const mk = (v.marks || []).map(m => {
      const i = idx[m.d];
      if (i == null || !m.px) return '';
      const cx = x(i), cy = y(m.px), s = 7;
      const tri = m.side === 'B'
        ? `${cx},${cy} ${cx - s},${cy + s * 1.6} ${cx + s},${cy + s * 1.6}`
        : `${cx},${cy} ${cx - s},${cy - s * 1.6} ${cx + s},${cy - s * 1.6}`;
      return `<polygon points="${tri}" class="pnl-mk ${m.side === 'B' ? 'b' : 's'}"><title>${fmtD(m.d)} ${m.side === 'B' ? '매수' : '매도'} ${won(m.q)}주 · ${won(m.px)}원</title></polygon>`;
    }).join('');
    const ticks = [0, Math.floor(n / 2), n - 1].map(i => `<text x="${x(i)}" y="${H - 6}" class="pnl-ax" text-anchor="middle">${fmtD(cs[i][0])}</text>`).join('');
    return `<svg viewBox="0 0 ${W} ${H}" class="pnl-svg">${body}${avg}${mk}${lastT}${ticks}</svg>`;
  }

  function chartCard(v) {
    const ms = v.marks || [], lm = ms[ms.length - 1];
    const lastPx = (v.candles || []).length ? v.candles[v.candles.length - 1][4] : null;
    const vsAvg = v.avg && lastPx ? (lastPx / v.avg - 1) * 100 : null;
    const nb = ms.filter(m => m.side === 'B').length, ns = ms.length - nb;
    const sub = [v.avg ? `평단 대비 <b class="${sgn(vsAvg)}">${pct(vsAvg, 1)}</b>` : '정리함',
      `매수 ${nb}일 · 매도 ${ns}일`, lm ? `마지막 ${fmtD(lm.d)} ${lm.side === 'B' ? '매수' : '매도'} ${won(lm.px)}` : ''].filter(Boolean).join(' · ');
    return `<div class="card pnl-cc"><div class="pnl-cc-h"><b>${esc(v.n)}</b> <span class="muted">${esc(v.c)}</span><span class="pnl-cc-s">${sub}</span></div>${candleSvg(v)}</div>`;
  }

  // 제한 시간이 있는 요청. 키움 조회가 여러 번(한 번에 최대 20초) 이어질 수 있어 넉넉히 90초를 준다.
  // 그 안에 본문까지 못 받으면 끊고 실패로 넘긴다 — 안 그러면 '불러오는 중'에서 멈춘 채 ↻ 도 듣지 않는다.
  const GIVE_UP_MS = 90000, SLOW_MS = 10000;
  async function getJson(url) {
    const c = new AbortController();
    const t = setTimeout(() => c.abort(), GIVE_UP_MS);
    try {
      const r = await fetch(url, { cache: 'no-store', signal: c.signal });
      if (r.status === 404) throw new Error('이 화면은 이 맥의 로컬 서버(127.0.0.1:8765)에서만 열립니다');
      if (!r.ok) throw new Error(`서버가 오류를 돌려줬습니다(${r.status}). 오른쪽 위 ↻ 로 다시 읽어 주세요`);
      return await r.json();
    } catch (e) {
      if (c.signal.aborted) throw new Error(`${GIVE_UP_MS / 1000}초 안에 응답이 없어 멈췄습니다. 오른쪽 위 ↻ 로 다시 읽어 주세요`);
      if (e instanceof TypeError) throw new Error('서버에 닿지 못했습니다. 로컬 서버가 켜져 있는지 확인하고 오른쪽 위 ↻ 로 다시 읽어 주세요');
      throw e;
    } finally { clearTimeout(t); }
  }

  async function getChart(c) {
    if (!charts[c]) charts[c] = await getJson('/api/pnl_chart?c=' + encodeURIComponent(c));
    return charts[c];
  }

  async function drawCharts(v) {
    const held = (v.rows || []).map(r => r.c);
    const key = held.join(',');
    $('charts-box').hidden = false;
    const cl = v.closed || [];
    $('closed').innerHTML = cl.length
      ? '<span class="muted">정리한 종목</span> ' + cl.map(x => `<button class="pnl-chip" data-c="${esc(x.c)}" title="마지막 매매 ${fmtD(x.d)}">${esc(x.n)}</button>`).join('')
      : (v.trades_err ? `<span class="muted">매매 내역을 못 읽었습니다: ${esc(v.trades_err)}</span>` : '');
    if (key === chartsKey) return;
    chartsKey = key;
    $('charts').innerHTML = held.map(c => `<div id="cc-${c}" class="card pnl-cc"><p class="sub">${esc(c)} 불러오는 중…</p></div>`).join('');
    for (const c of held) {                       // 키움 조회 한도 때문에 하나씩
      try {
        const cv = await getChart(c);
        $('cc-' + c).outerHTML = cv.ok ? chartCard(cv) : `<div class="card pnl-cc"><p class="sub">${esc(c)}: ${esc(cv.err)}</p></div>`;
      } catch (e) {
        $('cc-' + c).innerHTML = `<p class="sub">${esc(c)}: ${esc(e.message)}</p>`;
      }
    }
  }

  async function showClosed(c, btn) {
    document.querySelectorAll('.pnl-chip.on').forEach(b => b !== btn && b.classList.remove('on'));
    if (btn.classList.toggle('on') === false) { $('closed-chart').innerHTML = ''; return; }
    $('closed-chart').innerHTML = '<p class="sub">불러오는 중…</p>';
    try {
      const cv = await getChart(c);
      $('closed-chart').innerHTML = cv.ok ? chartCard(cv) : `<p class="sub">${esc(cv.err)}</p>`;
    } catch (e) {
      $('closed-chart').innerHTML = `<p class="sub">${esc(e.message)}</p>`;
    }
  }

  async function load(refresh) {
    if (busy) return;
    busy = true;
    // 처음 열 때와 ↻ 를 눌렀을 때만 기다린다는 글을 쓴다. 1분마다 도는 조용한 갱신은 화면 글을 건드리지 않는다
    const loud = refresh || !shown;
    if (loud) { $('msg').hidden = false; $('msg').textContent = refresh ? '키움 잔고를 다시 읽는 중…' : '불러오는 중…'; }
    const slow = loud && setTimeout(() => { $('msg').hidden = false; $('msg').textContent = '응답이 늦습니다. 키움 조회를 기다리는 중…'; }, SLOW_MS);
    try {
      const v = await getJson('/api/pnl' + (refresh ? '?refresh=1' : ''));
      clearTimeout(slow);
      render(v);
      shown = shown || !!v.ok;
      if (v.ok) drawCharts(v);
    } catch (e) {
      $('msg').hidden = false;
      $('msg').textContent = e.message;
    } finally {
      clearTimeout(slow);
      busy = false;
    }
  }

  U.initTheme($('theme'));
  $('refresh').addEventListener('click', () => { Object.keys(charts).forEach(k => delete charts[k]); chartsKey = ''; load(true); });
  $('closed').addEventListener('click', e => { const b = e.target.closest('.pnl-chip'); if (b) showClosed(b.dataset.c, b); });
  load(false);
  setInterval(() => { if (U.marketHours()) load(false); }, 60000);
})();
