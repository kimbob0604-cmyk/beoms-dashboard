// 종목 터미널 가운데: 일봉·거래량·누적 수급. 주가/시총 보기, 기간, 확대·이동, 날짜 고르기
// 커서는 미리보기만 바꾼다. 날짜를 누르고 '이 날짜 기준으로 보기'를 눌러야 전체 패널이 그날로 바뀐다
const TChart = (() => {
  const RANGES = [[21, '1개월'], [63, '3개월'], [126, '6개월'], [250, '1년']];
  const INV = [['f', '외국인', 'var(--inv-frgn)'], ['o', '기관', 'var(--inv-org)'], ['i', '개인', 'var(--inv-ind)']];
  let el = null, S = null, len = 126, back = 0, mode = 'p', picked = null, tall = false;
  const num = v => (v == null ? '–' : Math.round(v).toLocaleString('ko-KR'));
  const vol = v => (v == null ? '–' : v >= 1e8 ? `${(v / 1e8).toFixed(1)}억주` : v >= 1e4 ? `${Math.round(v / 1e4).toLocaleString('ko-KR')}만주` : `${Math.round(v)}주`);
  const fmt = v => (v == null ? '–' : mode === 'mc' && S.capK ? U.eok(v * S.capK) : num(v));
  const pct = ch => (ch == null ? '' : `<span class="${U.cls(ch)}">${ch > 0 ? '+' : ''}${ch.toFixed(2)}%</span>`);

  // s: { sel, chart(기준일까지 자른 것), px(머리글 가격), capK, flow(종목 파일의 수급 줄) }
  function render(node, s) {
    const same = S && S.sel.code === s.sel.code && S.sel.asof === s.sel.asof;
    el = node;
    S = s;
    if (!same) { back = 0; picked = null; }
    if (!S.chart) {
      el.innerHTML = `<p class="muted t-empty">${s.sel.asof ? '이 기준일까지의 일봉이 없습니다 (최근 260거래일만 제공, 신규 상장이면 상장 뒤부터)' : '일봉 자료가 없는 종목입니다'}</p>`;
      return;
    }
    if (mode === 'mc' && !S.capK) mode = 'p';
    el.innerHTML = `<div class="t-tools">
        <div class="seg" role="group" aria-label="값">${[['p', '주가'], ['mc', '시총']].map(([k, l]) => `<button type="button" data-mode="${k}"${k === 'mc' && !S.capK ? ' disabled title="시총 자료 없음"' : ''}>${l}</button>`).join('')}</div>
        <div class="seg" role="group" aria-label="기간">${RANGES.map(([k, l]) => `<button type="button" data-len="${k}">${l}</button>`).join('')}</div>
        <div class="seg" role="group" aria-label="확대와 이동">
          <button type="button" data-mv="in" aria-label="확대">＋</button><button type="button" data-mv="out" aria-label="축소">－</button>
          <button type="button" data-mv="prev" aria-label="이전 구간">◀</button><button type="button" data-mv="next" aria-label="다음 구간">▶</button>
          <button type="button" data-mv="last">최근일</button></div>
        <span class="muted small t-legend"></span></div>
      <div class="t-plot"></div>
      <div class="t-picked small" aria-live="polite" hidden></div>
      <p class="muted small t-note"></p>`;
    el.onclick = onClick;
    draw();
  }

  function draw() {
    if (!S?.chart) return;
    const C = S.chart, live = S.px?.live && !S.sel.asof;      // 장중 가격은 봉이 아니라 점으로만
    const d = live ? [...C.d, TData.int(S.px.day)] : C.d, n = d.length, nul = live ? [null] : [];
    const w = TData.view(n, len, back);
    back = w.back;
    const cut = a => a.slice(w.from, w.to), c = [...C.c, ...nul], o = [...C.o, ...nul], h = [...C.h, ...nul], l = [...C.l, ...nul], v = [...C.v, ...nul];
    const at = i => w.from + i, close = k => (k < C.c.length ? C.c[k] : S.px.p), chAt = k => (k > 0 && close(k - 1) ? (close(k) / close(k - 1) - 1) * 100 : null);
    const mas = [[5, 'var(--muted)'], [20, 'var(--ma20)'], [60, 'var(--ma60)']];
    const panes = [{ h: 3.4, fmt, series: [{ type: 'candle', o: cut(o), h: cut(h), l: cut(l), c: cut(c) },
      ...mas.map(([k, color]) => ({ type: 'line', values: cut([...Plot.ma(C.c, k), ...nul]), color, width: 1.1, nodot: true }))] },
    { h: 0.9, fmt: vol, series: [{ type: 'bar', values: cut(v), cls: i => (chAt(at(i)) >= 0 ? 'up' : 'dn') }] }];
    if (live && w.to === n) panes[0].series.push({ type: 'line', values: cut([...C.c.map(() => null), S.px.p]), color: 'var(--accent)', last: true });
    const cum = TData.cumFlow(S.flow, d, S.sel.asof);
    const shown = cum && INV.some(([k]) => cut(cum[k]).some(x => x != null));
    if (shown) panes.push({ h: 1.3, zero: true, label: `누적 순매수 (${U.md(cum.from)}부터)`, fmt: x => U.eok(x, true),
      series: INV.map(([k, , color]) => ({ type: 'line', values: cut(cum[k]), color, connect: true, width: 1.5, last: true })) });
    const plot = el.querySelector('.t-plot');
    Plot.chart(plot, {
      n: w.to - w.from, uid: 'term', panes, height: tall ? Math.max(360, innerHeight - 230) : innerWidth < 768 ? 360 : 470,
      xTicks: Plot.monthTicks(cut(d)),
      tip: i => {
        const k = at(i), prov = k >= C.c.length;
        return `<div class="tt-h">${U.dateLabel(TData.dash(d[k]))}</div><div class="tt-v">${fmt(close(k))} ${pct(prov ? S.px.ch : chAt(k))}</div>
          ${prov ? '<div class="muted">장중 시세 (봉 아님)</div>' : o[k] == null ? '<div class="muted">KRX 공개 전 종가</div>'
            : `<div class="tt-g"><span>시가</span><b>${fmt(o[k])}</b><span>고가</span><b>${fmt(h[k])}</b><span>저가</span><b>${fmt(l[k])}</b><span>거래량</span><b>${vol(v[k])}</b></div>`}
          ${shown ? INV.map(([key, name, col]) => (cum[key][k] == null ? '' : `<div><i style="--c:${col}"></i>${name}<b class="${U.cls(cum[key][k])}">${U.eok(cum[key][k], true)}</b></div>`)).join('') : ''}`;
      },
    });
    plot.onclick = e => {                                     // 누른 자리의 날짜를 후보로만 잡는다
      const L = plot._layout, r = plot.querySelector('svg')?.getBoundingClientRect();
      if (!L || !r) return;
      const i = Math.round((e.clientX - r.left - L.X(0)) / L.step);
      if (i < 0 || i >= w.to - w.from) return;
      picked = TData.dash(d[at(i)]);
      paintPicked();
    };
    el.querySelectorAll('[data-mode]').forEach(b => b.classList.toggle('on', b.dataset.mode === mode));
    el.querySelectorAll('[data-len]').forEach(b => b.classList.toggle('on', +b.dataset.len === len));
    el.querySelector('[data-mv="prev"]').disabled = w.from === 0;
    el.querySelectorAll('[data-mv="next"],[data-mv="last"]').forEach(b => { b.disabled = back === 0; });
    el.querySelector('.t-legend').innerHTML = `${mas.map(([k, col]) => `<i style="--c:${col}"></i>${k}일`).join(' ')}${shown ? ` ${INV.map(([, name, col]) => `<i style="--c:${col}"></i>${name}`).join(' ')}` : ''}`;
    el.querySelector('.t-note').textContent = [mode === 'mc' ? '시총은 지금 주식 수로 환산한 추정치라 증자·감자 전 구간은 당시 시총과 다릅니다.' : '주가는 분할·병합을 반영한 수정주가입니다.',
      live ? '파란 점은 장중 시세이고 봉에 넣지 않습니다.' : '', shown ? '' : '누적 순매수는 최근 20거래일만 제공합니다.'].filter(Boolean).join(' ');
    paintPicked();
  }

  function paintPicked() {
    const p = el.querySelector('.t-picked');
    p.hidden = !picked;
    if (picked) p.innerHTML = `<b>${U.dateLabel(picked)}</b> 선택 <button type="button" class="t-btn" data-asof="${picked}">이 날짜 기준으로 보기</button> <button type="button" class="linkish" data-unpick>취소</button>`;
  }

  function onClick(e) {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.mode) mode = b.dataset.mode;
    else if (b.dataset.len) { len = +b.dataset.len; back = 0; }
    else if (b.dataset.asof) { const d = b.dataset.asof; picked = null; paintPicked(); TState.select({ asof: d }); return; }
    else if (b.dataset.unpick != null) picked = null;
    else if (b.dataset.mv) {
      const mv = b.dataset.mv, n = S.chart.d.length;
      if (mv === 'in') len = Math.max(10, Math.round(Math.min(len, n) / 1.6));
      else if (mv === 'out') len = Math.min(n, Math.round(len * 1.6));
      else if (mv === 'last') back = 0;
      else back += (mv === 'prev' ? 1 : -1) * Math.max(1, Math.round(len / 2));
      back = Math.max(0, back);
    } else return;
    draw();
  }

  function reset() { len = 126; back = 0; mode = 'p'; picked = null; draw(); }
  return { render, reset, redraw: draw, setTall(v) { tall = v; draw(); } };
})();
