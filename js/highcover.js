// 신고가 탭 맨 위: 커버 한 문장, 기준일 줄, 근거 네 칸, 확인 순서, 미장 화면
// 국장 숫자는 high.js 가 읽은 data/high/{날짜}.json 그대로다. 사유와 미장은 build_highlog.py 가 만든 파일(이 컴퓨터에만 있다)
// 커버는 결론이 아니라 확인 순서를 보여 준다. 설계는 docs/high-cover.md
const HighCover = (() => {
  const UNKNOWN = '원인 미확인';
  const LOCAL = ['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname);
  const AX = { hist: '역사적', w52: '52주', d120: '120일', d60: '60일', d50: '50일' };
  const US_IX = { 'NASDAQ 100': '나스닥100', NASDAQ100: '나스닥100', 'Russell 2000': '러셀2000' };
  const US_W = { 'Real Estate': '부동산', Healthcare: '헬스케어', Industrials: '산업재', 'Communication Services': '커뮤니케이션', 'Consumer Cyclical': '경기소비재',
    'Consumer Defensive': '필수소비재', Technology: '기술', Financial: '금융', Energy: '에너지', Utilities: '유틸리티', 'Basic Materials': '소재' };
  const pct = v => (v == null ? '값 없음' : `${v > 0 ? '+' : ''}${v.toFixed(2)}%`);
  const day = d => `${+d.slice(5, 7)}월 ${+d.slice(8, 10)}일`;
  const stamp = at => { const t = kst(new Date(at)); return `${t.d.slice(5).replace('-', '/')} ${t.hm}`; };

  function kst(t = new Date()) {
    const s = new Date(t.getTime() + 9 * 36e5).toISOString();
    return { d: s.slice(0, 10), hm: s.slice(11, 16) };
  }
  const shift = (d, n) => new Date(Date.parse(`${d}T00:00:00Z`) + n * 864e5).toISOString().slice(0, 10);
  const weekday = d => ![0, 6].includes(new Date(`${d}T00:00:00Z`).getUTCDay());

  // 지금쯤 있어야 할 자료보다 평일로 며칠 늦었나. 국장은 그날 16:30, 미장은 다음 날 07:40(한국 시각)부터 그날 자료를 기대한다
  function lag(d, market, now = new Date()) {
    const k = kst(now);
    let due = market === 'us' ? shift(k.d, k.hm >= '07:40' ? -1 : -2) : k.hm >= '16:30' ? k.d : shift(k.d, -1);
    let n = 0;
    for (; due > d; due = shift(due, -1)) if (weekday(due)) n++;
    return n;
  }
  // 하루 늦은 것은 휴장일 수 있어 알리기만 하고, 이틀부터는 숫자를 흐리게 한다
  function age(d, market, latest) {
    if (d !== latest) return { cls: 'past', text: `지난 날짜를 보고 있습니다. 가장 새 자료는 ${day(latest)}입니다.` };
    const n = lag(d, market);
    if (!n) return null;
    return n === 1 ? { cls: 'wait', text: '다음 거래일 자료를 기다리는 중입니다. 휴장이었다면 이 값이 최신입니다.' }
      : { cls: 'old', text: `평일 ${n}일 지난 값입니다. 연휴가 아니라면 갱신이 멈춘 것입니다.` };
  }

  // 사유 상태: 분류됨, 원인 미확인(찾았지만 없음), 조사 전(뮤즈 목록에 없음)
  // r = [분류, 주소, 한 줄, 등급, 출처]. 등급이 있으면 등급이 상태다: 확인(직접 재료), 연결(테마나 업종), 수급(숫자뿐)
  const GR = { 확인: 'known', 연결: 'linked', 수급: 'flow' };
  const state = r => (!r ? 'none' : GR[r[3]] || (r[0] === UNKNOWN ? 'unknown' : 'known'));
  const STATE = { known: '직접 재료 확인', linked: '테마나 업종으로 연결', flow: '수급만', unknown: UNKNOWN, none: '조사 전' };
  function whyHtml(r) {
    const s = state(r);
    if (r?.[2]) return `<span class="hc-why ${s}">${U.esc(r[0])}, ${U.esc(r[3])}</span> <span class="hc-txt">${U.esc(r[2])}${r[1] ? ` <a class="hc-src" href="${U.esc(r[1])}" target="_blank" rel="noopener noreferrer">${U.esc(r[4] || '근거')}</a>` : r[4] ? ` <small>${U.esc(r[4])}</small>` : ''}</span>`;
    if (s !== 'known') return `<span class="hc-why ${s}">${STATE[s]}</span>`;
    return `<span class="hc-why known">${U.esc(r[0])}</span>${r[1] ? ` <a class="hc-src" href="${U.esc(r[1])}" target="_blank" rel="noopener noreferrer">근거</a>` : ' <small class="muted">근거 링크 없음</small>'}`;
  }

  // 확인 순서: 사유가 분류되지 않은 종목만, 높은 축 → 업종이 함께 오른 것 → 거래대금(미장은 등락률) 순
  function order(list, why, sectors, size) {
    const rank = { hist: 0, w52: 1 };
    const key = s => rank[s.ax] ?? (sectors.has(s.w) ? 2 : 3);
    const label = s => (s.ax === 'hist' || s.ax === 'w52' ? `${AX[s.ax]} 신고가` : sectors.has(s.w) ? '같은 업종이 함께 오름' : `${AX[s.ax]} 신고가`);
    return list.filter(s => state(why(s)) !== 'known' || why(s)[2])          // 한 줄이 있는 종목은 이유를 읽도록 모두 싣는다
      .sort((a, b) => key(a) - key(b) || (size(b) ?? -1e9) - (size(a) ?? -1e9)).map(s => ({ s, label: label(s) }));
  }
  function sectorTop(list) {
    const by = new Map();
    for (const s of list) if (s.w) by.set(s.w, (by.get(s.w) || 0) + 1);
    return [...by].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'ko'));
  }
  const top1 = list => list.filter(s => s.ch != null).sort((a, b) => b.ch - a.ch)[0];

  const names = (list, link, n = 5) => (list.length ? `${list.slice(0, n).map(link).join(', ')}${list.length > n ? ` 외 ${list.length - n}` : ''}` : '없음');
  const cell = (big, title, body) => `<div class="hc-cell"><h3>${title}</h3><b>${big}</b><p>${body}</p></div>`;
  const metaRow = rows => `<dl class="hc-meta">${rows.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl>`;

  function bar(list, why) {
    const K = ['known', 'linked', 'flow', 'unknown', 'none'], n = Object.fromEntries(K.map(k => [k, 0]));
    for (const s of list) n[state(why(s))]++;
    const w = k => (n[k] / (list.length || 1) * 100).toFixed(1);
    return { n, html: `<div class="hc-bar" aria-hidden="true">${K.map(k => (n[k] ? `<i class="${k}" style="width:${w(k)}%"></i>` : '')).join('')}</div>
      <p class="hc-legend">${K.filter(k => n[k] || k === 'known').map(k => `<span class="${k}">${STATE[k]} <b>${n[k]}</b></span>`).join('')}</p>` };
  }

  function orderHtml(rows, link, why, note) {
    const li = ({ s, label }) => `<li><div><b>${link(s)}</b> <small>${label}${s.w ? `, ${U.esc(US_W[s.w] || s.w)}` : ''}</small></div>
      <span class="hc-ch ${U.cls(s.ch)}">${pct(s.ch)}</span>${why ? `<div class="hc-state">${whyHtml(why(s))}</div>` : ''}</li>`;
    return `<section class="hc-order card"><h2>${why ? '왜 올랐나, 종목별' : '살펴볼 순서'}</h2><p class="muted small">${note}</p>
      ${rows.length ? `<ol>${rows.slice(0, 8).map(li).join('')}</ol>${rows.length > 8 ? `<details><summary>나머지 ${rows.length - 8}종목</summary><ol start="9">${rows.slice(8).map(li).join('')}</ol></details>` : ''}`
        : '<p class="empty muted">모든 종목의 사유가 분류되었습니다</p>'}</section>`;
  }

  function cover({ market, seg, title, line, meta, warn }) {
    return `<section class="hc-cover${warn.some(w => w.cls === 'old') ? ' old' : ''}" data-market="${market}">
      ${seg}<h1>${title}</h1><p class="hc-line">${line}</p>${metaRow(meta)}
      ${warn.map(w => `<p class="hc-warn ${w.cls}">${w.text}</p>`).join('')}</section>`;
  }
  const failText = (st, what) => `${what}을 새로 받지 못했습니다(${U.esc(st.error)}). 직전 값을 보여 줍니다. 마지막 성공 ${st.last_ok ? stamp(st.last_ok) : '없음'}.`;

  // 커버 한 줄. 빈칸이 있으면 그 수를 먼저 말한다
  const said = n => (n.unknown + n.none ? `아직 이유가 없는 종목이 ${n.unknown + n.none}개 있습니다. ` : '')
    + `직접 재료가 확인된 종목은 ${n.known}, 테마나 업종으로 이어 본 종목은 ${n.linked}, 재료 없이 수급만 보인 종목은 ${n.flow}입니다.`;

  function kr({ data, hx, latest, status, reason, seg }) {
    const t = data.today;
    const link = s => Stock.link(s);
    const by = ax => t.filter(s => s.ax === ax);
    const why = reason ? s => reason.r[s.c] : null;
    const sectors = new Set(hx ? hx.today.filter(r => r.kind === 'sector').map(r => r.w) : []);
    const b = why && bar(t, why), up = top1(t), sec = sectorTop(t);
    const line = b ? said(b.n)
      : LOCAL ? '이날의 이유는 아직 찾지 않았습니다. 장 마감 뒤 저녁에 채워집니다.' : '오른 이유는 이 목록만으로 알 수 없습니다. 아래 순서로 살펴보세요.';
    const warn = [age(data.date, 'kr', latest)].filter(Boolean);
    if (LOCAL && !status) warn.push({ cls: 'fail', text: '사유와 미장 자료의 상태를 읽지 못했습니다.' });
    if (status?.kr && !status.kr.ok) warn.push({ cls: 'fail', text: failText(status.kr, '국장 사유') });
    const meta = [['기준일', `${data.date} ${data.prov ? '잠정 종가' : '확정 종가'}`], ['시세 수집', !data.prov ? '다음 거래일 아침 확정' : data.at ? stamp(data.at) : '기록 없음'],
      ['원천', data.prov ? '네이버 시세로 직접 계산' : 'KRX 종가로 직접 계산'], ['대상', `시총 ${data.min_mc.toLocaleString('ko-KR')}억 이상 ${data.universe.toLocaleString('ko-KR')}종목`],
      ['갱신 주기', '장중 1분, 저녁과 다음 날 아침']];
    if (LOCAL) meta.push(['사유 마지막 성공', status?.kr?.last_ok ? stamp(status.kr.last_ok) : '아직 없음']);
    const h = by('hist'), w = by('w52');
    return cover({ market: 'kr', seg, title: `${day(data.date)} 국장 신고가 <b>${t.length}</b>종목`, line, meta, warn })
      + `<section class="hc-facts">${cell(h.length, '역사적 신고가', names(h, link))}${cell(w.length, '52주 신고가', names(w, link))}
        ${sec.length ? cell(sec[0][1], '업종 상위', sec.slice(0, 3).map(([k, n]) => `${U.esc(k)} ${n}`).join(', ')) : cell(0, '업종 상위', '없음')}
        ${up ? cell(`<span class="${U.cls(up.ch)}">${pct(up.ch)}</span>`, '상승률 1순위', `${link(up)}, ${AX[up.ax]} 신고가${why ? ` ${whyHtml(why(up))}` : ''}`) : cell(0, '상승률 1순위', '없음')}</section>`
      + (b ? `<section class="hc-share">${b.html}</section>` : '')
      + orderHtml(order(t, why || (() => null), sectors, s => s.tv), link, why, '역사적과 52주를 먼저, 다음은 같은 업종이 함께 오른 종목, 나머지는 거래대금이 큰 순서입니다. 좋고 나쁨의 순위가 아닙니다.');
  }

  function us({ u, dates, status, seg }) {
    const t = u.items;
    const link = s => `<span title="${U.esc(s.n)}">${U.esc(s.n)} <small>${U.esc(s.c)}</small></span>`;
    const why = s => [s.cat, s.url, s.why, s.gr, s.src];
    const b = bar(t, why), up = top1(t), sec = sectorTop(t), w = t.filter(s => s.ax === 'w52'), d50 = t.filter(s => s.ax === 'd50');
    const warn = [age(u.date, 'us', dates[0])].filter(Boolean);
    if (status?.us && !status.us.ok) warn.push({ cls: 'fail', text: failText(status.us, '미장 신고가') });
    const sel = `<select id="us-date" aria-label="미장 기준일">${dates.map(d => `<option${d === u.date ? ' selected' : ''}>${d}</option>`).join('')}</select>`;
    const row = s => `<li><div><b>${link(s)}</b> <small>${U.esc(US_W[s.w] || s.w)}, ${U.esc(s.ix.map(x => US_IX[x] || x).join(', '))}${s.n20 > 1 ? `, 모은 ${u.days}거래일 중 ${s.n20}회` : ''}</small></div>
      <span class="hc-ch ${U.cls(s.ch)}">${pct(s.ch)}</span><div class="hc-state">${whyHtml(why(s))}</div></li>`;
    const col = (name, l) => `<section class="card hc-list"><h2>${name} <span class="muted small">${l.length}종목, 등락률 순</span></h2><ol>${[...l].sort((a, z) => (z.ch ?? -1e9) - (a.ch ?? -1e9)).map(row).join('')}</ol></section>`;
    return cover({ market: 'us', seg: seg + sel, title: `${day(u.date)} 미장 신고가 <b>${t.length}</b>종목`,
      line: said(b.n), warn,
      meta: [['기준일', `${u.date} 현지`], ['수집', `${stamp(u.at)} 한국 시각`], ['원천', `<span title="${U.esc(u.source)}">${/^finviz/i.test(u.source) ? 'Finviz 신고가 목록' : U.esc(u.source)}</span>`],
        ['대상', 'S&amp;P 500, 나스닥100, 러셀2000'], ['갱신 주기', '하루 한 번, 아침'], ['마지막 성공', status?.us?.last_ok ? stamp(status.us.last_ok) : '기록 없음']] })
      + `<section class="hc-facts">${cell(w.length, '52주 신고가', names(w, link, 3))}${cell(d50.length, '50일 신고가', '52주 신고가는 뺀 수입니다')}
        ${cell(sec[0]?.[1] ?? 0, '업종 상위', sec.slice(0, 3).map(([k, n]) => `${U.esc(US_W[k] || k)} ${n}`).join(', ') || '없음')}
        ${up ? cell(`<span class="${U.cls(up.ch)}">${pct(up.ch)}</span>`, '상승률 1순위', `${link(up)}, ${AX[up.ax]} 신고가 ${whyHtml(why(up))}`) : cell(0, '상승률 1순위', '값 없음')}</section>
      <section class="hc-share">${b.html}</section>`
      + orderHtml(order(t, why, new Set(), s => s.ch), link, why, '52주를 먼저, 그다음 50일, 같은 축에서는 많이 오른 순서입니다. 좋고 나쁨의 순위가 아닙니다.')
      + `<div class="hc-cols">${col('52주 신고가', w)}${col('50일 신고가', d50)}</div>
      <p class="note">국장과 기준이 달라 종목 수를 서로 비교할 수 없습니다. 미장은 50일과 52주만 있고 역사적 신고가는 없습니다. 종가 기준인지 장중 고가 기준인지는 원천에 적혀 있지 않습니다. ${u.since}부터 쌓았습니다.</p>`;
  }

  const get = async url => { try { return await U.json(url); } catch (e) { return null; } };
  let run = 0, usDate = '';

  async function render(el, { data, hx, latest, market }) {
    const mine = ++run;
    U.forget('data/high_');
    const status = LOCAL ? await get('data/high_status.json') : null;      // 공개 사이트에는 없는 파일이라 찾지 않는다
    const reason = status?.kr?.dates.includes(data.date) ? await get(`data/high_reason/${data.date}.json`) : null;
    const dates = status?.us?.dates;
    const has = !!dates?.length, on = market === 'us' && has ? 'us' : 'kr';
    const seg = has ? `<div class="seg" role="group" aria-label="시장">${[['kr', '국장'], ['us', '미장']].map(([k, l]) => `<button data-k="mkt" data-v="${k}" class="${on === k ? 'on' : ''}" aria-pressed="${on === k}">${l}</button>`).join('')}</div>` : '';
    const d = has && (dates.includes(usDate) ? usDate : dates[0]);
    const u = on === 'us' ? await get(`data/high_us/${d}.json`) : null;
    if (mine !== run) return;                 // 그 사이 다른 날짜나 시장을 골랐다
    document.body.dataset.mkt = on;
    el.innerHTML = on === 'kr' ? kr({ data, hx, latest, status, reason, seg })
      : u ? us({ u, dates, status, seg }) : `<section class="hc-cover">${seg}<p class="hc-warn fail">${d} 미장 자료를 읽지 못했습니다.</p></section>`;
    const sel = el.querySelector('#us-date');
    if (sel) sel.onchange = () => { usDate = sel.value === dates[0] ? '' : sel.value; render(el, { data, hx, latest, market }); };
  }
  return { render, lag, order, state };
})();
