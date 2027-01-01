// 종목 터미널 왼쪽: 관심종목(Stock.watchList 와 같은 저장소)과 신호(신고가·수급 탭이 이미 골라 둔 것)
const TWatch = (() => {
  const chg = ch => (ch == null ? '<span class="muted">–</span>' : `<span class="${U.cls(ch)}">${ch > 0 ? '+' : ''}${ch.toFixed(2)}%</span>`);
  const row = (c, n, right, on) => `<li><button type="button" class="t-pick-row${on ? ' on' : ''}" data-pick="${U.esc(c)}"${on ? ' aria-current="true"' : ''}>
    <span class="t-nm">${U.esc(n || c)}</span><span class="t-rt">${right}</span></button></li>`;

  async function watch(el, sel) {
    const ws = Stock.watchList();
    if (!ws.length) {
      el.innerHTML = '<p class="muted small t-empty">위쪽 ☆ 를 누르면 여기에 모입니다. 이 브라우저에만 저장됩니다.</p>';
      return;
    }
    const Q = sel.asof ? null : await U.quotes();
    if (!TState.live(sel)) return;
    el.innerHTML = `<ol class="t-list">${ws.map(w => {
      const q = Q?.m?.[w.c];
      return row(w.c, w.n, q?.[0] != null ? `<b>${U.price(q[0])}</b> ${chg(q[1])}` : `<small class="muted">${w.c}</small>`, w.c === sel.code);
    }).join('')}</ol>${sel.asof ? '<p class="muted small t-empty">지난 기준일에는 현재 시세를 섞지 않습니다.</p>' : ''}`;
  }

  const AX = { hist: '역사적 신고가', w52: '52주 신고가', d120: '120일 신고가', d60: '60일 신고가' };
  const SIG = { dual_buy: ['외국인·기관 동반 순매수', 'up'], dual_sell: ['외국인·기관 동반 순매도', 'down'], streak_buy: ['외국인 연속 순매수', 'up'],
    streak_sell: ['외국인 연속 순매도', 'down'], reversal: ['외국인 순매수 전환', 'up'] };

  async function signals(el, sel, names) {
    const [h, f] = await Promise.all([TData.high(sel.asof), TData.flow(sel.asof)]);
    if (!TState.live(sel)) return;
    const mine = [];
    const x = h.data?.today?.find(s => s.c === sel.code);
    if (x) mine.push([`${AX[x.ax] || '신고가'}${x.run > 1 ? ` ${x.run}일 연속` : ''}`, 'up']);
    for (const [k, [label, cls]] of Object.entries(SIG)) if (f.data?.sig?.[k]?.includes(sel.code)) mine.push([label, cls]);
    const top = (h.data?.today || []).filter(s => s.ax === 'hist' || s.ax === 'w52').sort((a, b) => b.mc - a.mc).slice(0, 8);
    const dual = (f.data?.sig?.dual_buy || []).slice(0, 6), by = new Map((f.data?.stocks || []).map(s => [s.c, s]));
    const day = d => (d.day ? U.dateLabel(d.day) : `${d.first ? `${U.dateLabel(d.first)}부터` : ''} 제공`);
    el.innerHTML = `<div class="t-sig">${sel.code ? (mine.length ? mine.map(([l, c]) => `<span class="dt-tag ${c}">${l}</span>`).join('') : '<span class="muted small">이 종목은 잡힌 신호가 없습니다.</span>') : ''}</div>
      <h4>52주 이상 신고가 <small class="muted">${day(h)}${h.data?.prov ? ' 장중 잠정' : ''} · 시총 순</small></h4>
      ${top.length ? `<ol class="t-list">${top.map(s => row(s.c, s.n, sel.asof ? `<small class="muted">${AX[s.ax].split(' ')[0]}</small>` : chg(s.ch), s.c === sel.code)).join('')}</ol>` : '<p class="muted small t-empty">해당 종목 없음</p>'}
      <h4>외국인·기관 동반 순매수 <small class="muted">${day(f)}</small></h4>
      ${dual.length ? `<ol class="t-list">${dual.map(c => row(c, by.get(c)?.n || names?.get(c)?.n, by.get(c) ? `<b class="up">${U.eok(by.get(c).f1 + by.get(c).o1, true)}</b>` : '', c === sel.code)).join('')}</ol>` : '<p class="muted small t-empty">해당 종목 없음</p>'}`;
  }

  // 같은 탭(watchchange)과 다른 탭(storage)에서 바뀌면 다시 그린다
  function bind(fn) {
    document.addEventListener('watchchange', fn);
    addEventListener('storage', e => { if (e.key === 'watch' || e.key === null) fn(); });
  }
  return { watch, signals, bind };
})();
