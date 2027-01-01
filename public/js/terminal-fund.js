// 종목 터미널 오른쪽 위: 연간 실적·추정, 추정치 변화, 목표가, 분기 실적
// 추정치는 이익과 컨센 탭(data/growth), 목표가는 종목 패널과 같은 식, 분기는 펀더 탭(data/fund)의 값 그대로
const TFund = (() => {
  const YOY = { turn: ['흑자전환', 'up'], wider: ['적자확대', 'down'], narrow: ['적자축소', ''], loss: ['적자전환', 'down'], none: ['–', 'muted'] };
  const yoy = y => (y.k === 'pct' ? `<span class="${U.cls(y.v)}">${U.pct(y.v)}</span>` : `<span class="${YOY[y.k][1]}">${YOY[y.k][0]}</span>`);
  const chg = v => (v == null ? '<span class="muted">–</span>' : `<span class="${U.cls(v)}">${U.pct(v)}</span>`);
  const fy = x => `${String(x.y).slice(2)}${x.est ? 'E' : 'A'}`;

  function yearly(e, mc) {
    const cols = e.op.length >= e.eps.length ? e.op : e.eps, by = (xs, y) => xs.find(x => x.y === y);
    const line = (name, f) => `<tr><th scope="row">${name}</th>${cols.map(c => `<td>${f(c.y)}</td>`).join('')}</tr>`;
    return `<table class="t-tbl"><caption>연간 실적과 추정 <small>A 실제 · E 추정</small></caption>
      <thead><tr><th></th>${cols.map(c => `<th scope="col">${fy(c)}</th>`).join('')}</tr></thead><tbody>
      ${line('영업이익', y => U.eok(by(e.op, y)?.v))}
      ${line('전년비', y => (by(e.op, y) ? yoy(by(e.op, y).yoy) : '–'))}
      ${line('EPS', y => (by(e.eps, y)?.v == null ? '–' : `${U.price(Math.round(by(e.eps, y).v))}원`))}
      ${mc ? line('POR', y => { const v = by(e.op, y)?.v; return v == null ? '–' : v > 0 ? U.mult(mc / v) : '<span class="muted">적자</span>'; }) : ''}</tbody></table>`;
  }
  function revision(e) {
    const rows = [['영업이익', e.op], ['EPS', e.eps]].flatMap(([name, xs]) => xs.filter(x => x.est && x.y <= e.fy0 + 2).map(x =>
      `<tr><th scope="row">${name} ${fy(x)}</th>${x.chg.map(v => `<td>${chg(v)}</td>`).join('')}</tr>`));
    return rows.length ? `<table class="t-tbl"><caption>추정치 변화</caption><thead><tr><th></th><th scope="col">1주</th><th scope="col">1개월</th><th scope="col">3개월</th></tr></thead><tbody>${rows.join('')}</tbody></table>` : '';
  }
  function target(t, px, asof, first) {
    if (!t) return '<p class="muted small t-empty">90일 안에 목표가를 낸 리포트가 없습니다.</p>';
    const up = px?.p ? t.avg / px.p - 1 : null;
    return `<div class="t-kv"><span>평균 목표가 <small class="muted">${t.n}개 증권사</small></span><b>${U.won(t.avg)} ${up == null ? '' : `<span class="${U.cls(up)}">${U.pct(up)}</span>`}</b></div>
      <div class="t-kv"><span>범위</span><b>${U.price(t.lo)} ~ ${U.price(t.hi)}</b></div>
      <div class="t-kv"><span>90일 변경</span><b>상향 <span class="up">${t.up}</span> · 하향 <span class="down">${t.dn}</span></b></div>
      ${asof && first ? `<p class="muted small">${U.dateLabel(first)} 뒤 리포트만 남아 있어, 당시 90일 전체가 아닐 수 있습니다.</p>` : ''}`;
  }
  function quarterly(qs, basis) {
    if (!qs.length) return '';
    return `<table class="t-tbl"><caption>분기 실적 <small>${U.esc(basis || '')}</small></caption><thead><tr><th></th>${qs.map(q => `<th scope="col">${U.esc(q.q)}</th>`).join('')}</tr></thead><tbody>
      <tr><th scope="row">매출</th>${qs.map(q => `<td>${U.eok(q.rev)}</td>`).join('')}</tr>
      <tr><th scope="row">영업이익</th>${qs.map(q => `<td class="${q.op < 0 ? 'down' : ''}">${U.eok(q.op)}</td>`).join('')}</tr>
      <tr><th scope="row">이익률</th>${qs.map(q => `<td>${q.rev > 0 && q.op != null ? `${(q.op / q.rev * 100).toFixed(1)}%` : '–'}</td>`).join('')}</tr></tbody></table>`;
  }

  // s: { sel, growth: {day, first, data}, reports, fund, px }
  function html(s) {
    const a = s.sel.asof, rec = s.growth.data?.stocks?.find(x => x.c === s.sel.code), e = TData.estimates(rec);
    const why = !s.growth.day ? `추정치 기록은 ${s.growth.first ? `${U.dateLabel(s.growth.first)}부터` : ''} 있습니다. 그 전 값은 비워 둡니다.` : '컨센서스 추정치가 없는 종목입니다.';
    const first = s.reports?.length ? s.reports[s.reports.length - 1].d : null;
    return `${e ? `<p class="muted small">컨센서스 ${U.dateLabel(s.growth.data.cns_date || s.growth.day)} 기준</p>${yearly(e, s.px?.mc)}${revision(e)}` : `<p class="muted small t-empty">${why}</p>`}
      <h4>목표가</h4>${target(TData.targets(s.reports, a), s.px, a, first)}
      ${quarterly(TData.quarters(s.fund, a), s.fund?.basis)}
      <p class="muted small t-note">추정치 FnGuide(네이버 증권), 목표가 네이버 증권 리서치, 분기 DART. ${a ? '분기는 기준일까지 접수된 보고서만 보입니다.' : ''}</p>`;
  }
  return { html };
})();
