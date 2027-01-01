// 종목 터미널 아래: 공시와 리포트를 시간순으로. 시각이 없는 자료라 날짜만 적는다
const TEvents = (() => {
  const SHOW = 12;
  let kind = 'all', all = false, key = '';

  function line(e) {
    const x = e.x;
    if (e.type === 'dart') {
      const body = x.d && Object.keys(x.d).length ? DartFmt.body(x).split('\n')[0] : '';
      return `<li><span class="muted small">${U.md(e.date)}</span><span class="t-kind">공시</span><div>
        ${e.url ? `<a href="${U.esc(e.url)}" target="_blank" rel="noopener">${U.esc(x.t || DartFmt.KIND_LABEL[x.k] || x.k)} ↗</a>` : U.esc(x.t)}
        ${e.fx ? '<span class="dt-tag" title="정정된 공시입니다. 원문에서 바뀐 내용을 볼 수 있습니다">정정</span>' : ''}${x.ss ? `<span class="muted small">${U.esc(x.ss)}</span>` : ''}
        ${body ? `<p class="muted small">${U.esc(body)}</p>` : ''}</div></li>`;
    }
    const ch = x.g && x.pg && x.g !== x.pg ? x.g / x.pg - 1 : null;
    return `<li><span class="muted small">${U.md(e.date)}</span><span class="t-kind rep">리포트</span><div>
      ${e.url ? `<a href="${U.esc(e.url)}" target="_blank" rel="noopener">${U.esc(x.t)} ↗</a>` : U.esc(x.t)} <span class="muted small">${U.esc(x.b)}${e.pool ? ' · @DOC_POOL' : ''}</span>
      <p class="muted small">${[x.op && U.esc(x.op), x.g ? `목표가 ${U.won(x.g)}${ch == null ? '' : ` <span class="${U.cls(ch)}">${U.pct(ch)}</span>`}` : '목표가 없음', e.pdf && `<a href="${U.esc(e.pdf)}" target="_blank" rel="noopener">PDF ↗</a>`].filter(Boolean).join(' · ')}</p></div></li>`;
  }

  // s: { sel, dart, reports, err: 못 받은 쪽 이름 }
  function render(el, s) {
    const k = `${s.sel.code}|${s.sel.asof}`;
    if (k !== key) { all = false; key = k; }
    const es = TData.events(s.dart, s.reports, s.sel.asof), by = t => es.filter(e => e.type === t);
    const xs = kind === 'all' ? es : by(kind), view = all ? xs : xs.slice(0, SHOW);
    el.innerHTML = `<div class="t-tools"><div class="seg" role="group" aria-label="종류">${[['all', `전체 ${es.length}`], ['dart', `공시 ${by('dart').length}`], ['rep', `리포트 ${by('rep').length}`]]
      .map(([v, l]) => `<button type="button" data-kind="${v}" class="${v === kind ? 'on' : ''}">${l}</button>`).join('')}</div>
      <span class="muted small">최근 90일 안팎의 주요 공시와 리포트${s.sel.asof ? ` · ${U.dateLabel(s.sel.asof)}까지` : ''}</span></div>
      ${s.err ? `<p class="small t-err">${s.err} 자료를 받지 못했습니다.</p>` : ''}
      ${view.length ? `<ol class="t-ev">${view.map(line).join('')}</ol>` : `<p class="muted small t-empty">${s.sel.asof ? '이 기준일까지 남아 있는 문서가 없습니다.' : '최근 주요 공시와 리포트가 없습니다.'}</p>`}
      ${xs.length > SHOW ? `<button type="button" class="linkish" data-all>${all ? '접기' : `${xs.length - SHOW}건 더 보기`}</button>` : ''}`;
    el.onclick = e => {
      const b = e.target.closest('button');
      if (!b) return;
      if (b.dataset.kind) { kind = b.dataset.kind; all = false; } else if (b.dataset.all != null) all = !all; else return;
      const f = b.dataset.kind ? `[data-kind="${kind}"]` : '[data-all]';
      render(el, s);
      el.querySelector(f)?.focus();
    };
  }
  return { render };
})();
