// 수급 탭 '장중 잠정' 칸: data/flowi.json (flow_intraday.py ← KIS 외인기관 추정가집계, 2026-11-30)
// - 증권사가 입력하는 시점(09:30 외국인만 · 10:00 · 11:20 · 13:20 · 14:30)마다 누적 순매수. 금액 = 수량 × 현재가(억)
// - 시점·주체·방향·정렬을 고르면 표가 바뀐다. '흐름' 막대는 시점별 누적, '직전 대비'는 바로 앞 시점에서 늘어난 몫
// - 기관 세부(연기금, 투신 등)와 기타법인(기관 밖, r.corp)은 가집계 금액 상위 종목에만 있다. 저녁에 확정치가 들어오면 '확정' 열이 생긴다
// - 확정치가 들어왔거나 지난 거래일 자료면 칸을 한 줄(details 닫힘)로 접는다. 장중에는 그대로 펼친다
// 고른 값은 이 브라우저에만 저장한다 (수급 탭 날짜·필터와 따로 — 장중 칸은 늘 가장 최근 거래일)
(() => {
  const box = document.getElementById('flowi'), title = document.getElementById('flowi-title');
  if (!box) return;
  const KEY = 'flowiState', TOP = 20, MIN = 3;
  const WHO = { o: '기관', f: '외국인' };
  let D = null, st = { slot: 0, who: 'o', dir: 'buy', sort: 'pct', more: false };
  let foldOpen = false;   // 접힌 날 사용자가 펼쳤는지 (다시 그려도 유지, 저장은 안 함)
  try { st = { ...st, ...JSON.parse(localStorage.getItem(KEY) || '{}') }; } catch (e) {}
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(st)); } catch (e) {} };

  const seg = (key, opts) => `<div class="seg">${opts.map(([v, l]) =>
    `<button type="button" data-k="${key}" data-v="${v}" class="${String(st[key]) === String(v) ? 'on' : ''}">${l}</button>`).join('')}</div>`;
  const at = (r, w, gi) => (r[w] ? r[w][gi] : null);

  function prev(r, w, gi) {
    for (let g = gi - 1; g >= 0; g--) {
      const v = at(r, w, g);
      if (v != null && (w === 'f' || D.slots[g][0] >= 2)) return v;
    }
    return null;
  }

  function spark(r, w, gi) {
    const vals = D.slots.map((_, g) => (g <= gi ? at(r, w, g) : null));
    const m = Math.max(1, ...vals.filter(v => v != null).map(Math.abs));
    return `<span class="fi-spark" title="${D.slots.map(([, t], g) => `${t} ${vals[g] == null ? '–' : U.eok(vals[g], true).replace(/<[^>]+>/g, '')}`).join('\n')}">${
      vals.map(v => `<i class="${v == null ? 'na' : v >= 0 ? 'up' : 'down'}" style="height:${v == null ? 2 : Math.max(2, Math.round(Math.abs(v) / m * 18))}px"></i>`).join('')}</span>`;
  }

  const streak = (n, buy) => (buy && n >= 2 ? `${n}일째 매수` : !buy && n <= -2 ? `${-n}일째 매도`
    : buy && n <= -2 ? `${-n}일 매도 뒤 전환` : !buy && n >= 2 ? `${n}일 매수 뒤 전환` : '');

  function render() {
    if (!D || !D.slots.length) { title.innerHTML = ''; box.hidden = true; return; }
    box.hidden = false;
    const gi = Math.min(st.slot >= 0 && st.slot < D.slots.length ? st.slot : D.slots.length - 1, D.slots.length - 1);
    const [gb, t] = D.slots[gi], w = st.who, buy = st.dir === 'buy';
    if (w === 'o' && gb < 2) st.who = 'f';
    const rows = Object.entries(D.rows).map(([code, r]) => ({ ...r, code, v: at(r, st.who, gi) }))   // r.c = 등락률, code = 종목코드
      .filter(r => r.v != null && Math.abs(r.v) >= MIN && (r.v > 0) === buy)
      .sort((a, b) => (st.sort === 'pct' ? b.v / b.mc - a.v / a.mc : b.v - a.v) * (buy ? 1 : -1));
    const shown = rows.slice(0, st.more ? 60 : TOP);
    const today = D.date === new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);
    const fold = D.final || !today;   // 장 마감 뒤 확정치가 들어왔거나 지난 거래일 → 한 줄로
    const sub = `${D.date.slice(5).replace('-', '/')}${today ? '' : ' (지난 거래일)'} · KIS 외인·기관 추정가집계 · 금액 = 누적 순매수 수량 × 현재가${D.final ? ' · 확정치 들어옴' : ''}`;
    title.innerHTML = fold ? '' : `<h2>장중 수급 잠정</h2><span class="muted small">${sub}</span>`;
    title.hidden = fold;
    const W = WHO[st.who];
    const inner = `<div class="frow fm-ctl">
        ${seg('slot', D.slots.map(([g, tt], i) => [i, g === 1 ? `${tt} (외국인만)` : tt]))}
        ${seg('who', Object.entries(WHO).filter(([k]) => k === 'f' || gb >= 2))}
        ${seg('dir', [['buy', '순매수'], ['sell', '순매도']])}
        ${seg('sort', [['pct', '시총 대비 순'], ['amt', '금액 순']])}
      </div>
      <div class="tbl-wrap"><table class="tbl fi" data-nosort><thead><tr><th>#</th><th>종목</th><th class="num">${W} ${t}</th><th class="num">÷ 시총</th>
        <th class="num">등락</th><th class="num" title="바로 앞 입력 시점에서 늘어난 몫">직전 대비</th><th>흐름</th>
        ${st.who === 'o' ? '<th title="기타법인은 기관 합계에 안 들어갑니다">기관 세부 | 기타법인</th>' : ''}<th>연속</th>${D.final ? '<th class="num">확정</th>' : ''}</tr></thead>
      <tbody>${shown.map((r, i) => {
        const p = prev(r, st.who, gi), d = p == null ? null : r.v - p;
        const part = ([k, v]) => `${k} <b class="${U.cls(v)}">${v > 0 ? '+' : ''}${Math.round(v)}</b>`;
        const sub = st.who !== 'o' ? '' : [
          Object.entries(r.sub || {}).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1])).slice(0, 3).map(part).join(', '),
          r.corp == null ? '' : part(['기타법인', r.corp])].filter(Boolean).join(' | ');
        const fin = r.fin ? r.fin[st.who] : null;
        return `<tr><td class="muted">${i + 1}</td><td class="name-cell">${Stock.link({ c: r.code, n: r.n })} <span class="muted small">${r.m === 'KOSDAQ' ? '코스닥' : '코스피'} ${U.eok(r.mc)}</span></td>
          <td class="num"><b class="${U.cls(r.v)}">${U.eok(r.v, true)}</b></td><td class="num"><b>${(r.v / r.mc * 100).toFixed(2)}%</b></td>
          <td class="num"><span class="${U.cls(r.c)}">${r.c > 0 ? '+' : ''}${(+r.c).toFixed(1)}%</span></td>
          <td class="num">${d == null || Math.abs(d) < 0.5 ? '–' : `<span class="${U.cls(d)}">${U.eok(d, true)}</span>`}</td><td>${spark(r, st.who, gi)}</td>
          ${st.who === 'o' ? `<td class="small">${sub || '<span class="muted">–</span>'}</td>` : ''}
          <td class="small">${streak(st.who === 'o' ? r.so : r.sf, buy) || (r.nl ? (r.nl === 1 ? '상장 첫날' : `상장 ${r.nl}일째`) : '') || '<span class="muted">–</span>'}</td>
          ${D.final ? `<td class="num">${fin == null ? '–' : `<span class="${U.cls(fin)}">${U.eok(fin, true)}</span>`}</td>` : ''}</tr>`;
      }).join('') || `<tr><td colspan="10" class="muted empty">해당 없음</td></tr>`}</tbody></table></div>
      ${rows.length > TOP ? `<button type="button" class="more" data-k="more" data-v="${st.more ? '' : '1'}">${st.more ? '접기' : `더 보기 (${Math.min(rows.length, 60)}개)`}</button>` : ''}
      <p class="muted small fm-note">잠정치는 증권사가 장중에 입력한 추정이라 확정치와 다르고, 수량은 1,000주 단위로 반올림돼 나옵니다. ${MIN}억 미만은 뺐습니다. 연속은 어제까지 확정 수급 기준.</p>`;
    box.innerHTML = fold
      ? `<details class="fi-fold"${foldOpen ? ' open' : ''}><summary><b>장중 수급 잠정</b><span class="muted">${sub} · 마지막 ${D.slots[D.slots.length - 1][1]}${D.final ? ' — 확정치는 아래 순위' : ''}</span></summary>${inner}</details>`
      : inner;
  }

  box.addEventListener('toggle', e => { if (e.target.classList?.contains('fi-fold')) foldOpen = e.target.open; }, true);

  box.addEventListener('click', e => {
    const b = e.target.closest('button[data-k]');
    if (!b) return;
    const k = b.dataset.k, v = b.dataset.v;
    st[k] = k === 'slot' ? +v : k === 'more' ? !!v : v;
    if (k !== 'more') st.more = false;
    save();
    render();
  });

  (async () => {
    try { D = await U.json('data/flowi.json'); } catch (e) { D = null; }
    if (D) st.slot = D.slots.length - 1;   // 열 때는 늘 최신 시점부터
    render();
  })();
})();
