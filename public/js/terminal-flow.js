// 종목 터미널 오른쪽 아래: 투자자별 순매수. 수급 탭과 같은 파일(data/flow/날짜.json)을 읽어 값이 같다
const TFlow = (() => {
  const MAIN = [['f', '외국인'], ['o', '기관'], ['i', '개인']];
  const SUB = [['sc', '금융투자'], ['pn', '연기금 등'], ['tr', '투신'], ['pe', '사모'], ['in', '보험'], ['bk', '은행'], ['ef', '기타금융'], ['cp', '기타법인']];
  const DAYS = [1, 5, 20, 60];
  const eok = v => (v == null ? '<span class="muted">–</span>' : Math.abs(v) < 0.5 ? '0억' : `<span class="${U.cls(v)}">${U.eok(v, true)}</span>`);   // 없는 값과 0 을 가른다

  // s: { sel, flow: {day, first, data}, px }
  function html(s) {
    const r = s.flow.data?.stocks?.find(x => x.c === s.sel.code);
    if (!r) return `<p class="muted small t-empty">${!s.flow.day ? `종목별 수급 기록은 ${s.flow.first ? `${U.dateLabel(s.flow.first)}부터` : ''} 있습니다.` : '수급 집계 대상이 아닌 종목입니다 (시총 1,000억 이상이거나 컨센서스·리포트가 있는 종목만).'}</p>`;
    const line = ([k, n], sub) => `<tr${sub ? ' class="t-subrow"' : ''}><th scope="row">${n}</th>${DAYS.map(d => `<td>${eok(r[k + d])}</td>`).join('')}</tr>`;
    const run = (v, n) => (Math.abs(v || 0) >= 2 ? `${n} ${Math.abs(v)}일 연속 ${v > 0 ? '순매수' : '순매도'}` : '');
    const runs = [run(r.fs, '외국인'), run(r.os, '기관')].filter(Boolean).join(' · ');
    const late = s.px?.day && s.flow.day < s.px.day ? ' · <b>가격보다 앞선 날짜</b>' : '';
    const det = SUB.filter(([k]) => r[`${k}1`] != null || r[`${k}5`] != null);
    return `<p class="muted small">${U.dateLabel(s.flow.day)}까지 · 마감 뒤 집계${late}</p>
      <table class="t-tbl"><caption class="t-sr">투자자별 순매수</caption><thead><tr><th></th>${DAYS.map(d => `<th scope="col">${d}일</th>`).join('')}</tr></thead>
      <tbody>${MAIN.map(x => line(x)).join('')}${det.map(x => line(x, true)).join('')}</tbody></table>
      ${r.fr != null ? `<div class="t-kv"><span>외국인 지분율</span><b>${r.fr.toFixed(2)}%${r.frd != null ? ` <small class="${U.cls(r.frd)}">${r.frd > 0 ? '+' : ''}${r.frd.toFixed(2)}%p</small>` : ''}</b></div>` : ''}
      ${runs ? `<p class="small">${runs}</p>` : ''}
      <p class="muted small t-note">KRX와 넥스트레이드 합산. 외국인·기관·개인은 수량 × 종가로 어림한 금액, 세부는 실제 체결 대금이라 합이 조금 다릅니다.${s.sel.asof ? '' : ` 장중 잠정치는 더하지 않습니다 (<a href="flow.html">수급 탭</a>).`}</p>`;
  }
  return { html };
})();
