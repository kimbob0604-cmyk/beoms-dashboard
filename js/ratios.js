// 재무비율 (data/ratios.json — build_ratios.py). 종목 창의 카드와 이익·컨센 탭 '재무비율' 보기가 같이 쓴다. 정의: docs/ratios-plan.md
const Ratios = (() => {
  // good: 처음 누를 때 큰 값부터(true) / 작은 값부터(false)
  const COLS = [
    { k: 'roe', label: 'ROE', good: true, unit: 'pct', tip: '지배주주 순이익(최근 4분기) ÷ 평균 지배주주지분' },
    { k: 'op_margin', label: '영업이익률', good: true, unit: 'pct', tip: '최근 4분기 영업이익 ÷ 매출' },
    { k: 'debt_ratio', label: '부채비율', good: false, unit: 'pct', tip: '부채총계 ÷ 자본총계 (최근 분기 말)' },
    { k: 'current_ratio', label: '유동비율', good: true, unit: 'pct', tip: '유동자산 ÷ 유동부채 (최근 분기 말)' },
    { k: 'eps', label: 'EPS', good: true, unit: 'won', tip: '기본주당이익(지배주주 순이익 ÷ 가중평균 주식 수) 최근 4개 분기 합' },
    { k: 'ccc', label: 'CCC', good: false, unit: 'day', tip: 'DSO + DIO − DPO (일). 짧을수록 현금이 빨리 돈다' },
  ];
  const BAD = new Set(['error', 'loss']);
  const fmt = (c, v) => (v == null ? '–' : c.unit === 'pct' ? `${(v * 100).toFixed(1)}%` : c.unit === 'day' ? `${Math.round(v)}일` : U.won(v));
  // 1년 전 대비: 비율은 %p, 일수는 일, EPS 는 % (전이 0 이하면 금액만)
  const delta = (c, now, prev) => {
    if (now == null || prev == null) return '';
    const d = now - prev;
    const sign = d > 0 ? '+' : d < 0 ? '−' : '';
    if (c.unit === 'pct') return `${sign}${Math.abs(d * 100).toFixed(1)}%p`;
    if (c.unit === 'day') return `${sign}${Math.round(Math.abs(d))}일`;
    return prev > 0 ? `${sign}${Math.abs(d / prev * 100).toFixed(0)}%` : '';
  };
  const qLabel = q => `${q.slice(0, 4)}년 ${q.slice(5)}분기`;
  const flags = row => (row.flags || []).map(f =>
    `<span class="rt-flag${BAD.has(f.k) ? ' bad' : ''}" title="${U.esc(f.why)}">${U.esc(f.label)}</span>`).join('');

  let loaded = null;
  const load = () => (loaded = U.json('data/ratios.json').catch(() => { loaded = null; return null; }));

  // 종목 창의 카드. data: ratios.json 전체(아직이면 undefined, 못 받으면 null), code: 종목코드
  function card(data, code) {
    if (data === undefined) return '';
    const head = t => `<div class="st-sec-head"><h3>재무비율 <small class="muted">${t}</small></h3></div>`;
    if (data === null) return `<section class="st-sec st-ratios">${head('자료를 받지 못했습니다')}</section>`;
    const r = data.rows[code];
    if (!r) return `<section class="st-sec st-ratios">${head('계산 대상 아님')}<p class="muted small">이익·컨센 탭 종목만 DART 재무제표로 계산합니다.</p></section>`;
    const cells = COLS.map(c => {
      const v = r.m[c.k], p = r.prev[c.k], d = delta(c, v, p);
      const sub = v == null ? U.esc(r.nm[c.k] || '자료 없음') : p == null ? '1년 전 값 없음' : `1년 전 ${fmt(c, p)}${d ? ` (${d})` : ''}`;
      return `<div title="${U.esc(c.tip)}"><span>${c.label}${c.k === 'eps' ? ' <small class="muted">4분기 합</small>' : ''}</span><b>${fmt(c, v)}</b><small class="muted">${sub}</small></div>`;
    }).join('');
    const wide = r.wide?.length ? ` · ${r.wide.map(k => k.toUpperCase()).join('·')} 는 '기타 포함' 채권·채무로 계산` : '';
    return `<section class="st-sec st-ratios">${head(`${qLabel(r.q)} · ${r.fs === 'CFS' ? '연결' : '별도'}${r.ccy ? ` · ${U.esc(r.ccy)}` : ''}`)}
      ${r.flags.length ? `<p class="rt-flags">${flags(r)}</p>` : ''}
      <div class="st-kpis">${cells}</div>
      <p class="muted small">DART 정기보고서 · 손익은 최근 4분기 합, 잔액은 분기 말(평균은 1년 전과의 평균)${wide}</p>
    </section>`;
  }

  return { COLS, fmt, delta, flags, load, card, qLabel };
})();
