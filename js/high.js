// 신고가 탭: data/high/{거래일}.json (build_newhigh.py) — 가격 이력으로 직접 계산한 역사적·52주·120일·60일 신고가
// - 종가 기준, 시총 1,000억 이상 보통주. 종목은 가장 높은 축 하나에만 들어간다 (역사적 > 52주 > 120일 > 60일)
// - 장중·장 마감 직후에는 그때 시세를 종가로 본 잠정 판정(prov)이다. 다음 날 아침 KRX 확정 종가로 다시 계산된다
// - 수급(외국인·기관 순매수)은 그날 값이 올라와 있으면 당일, 아니면 최근 5일 합
(() => {
  const CAPS = { L: [10000, Infinity], M: [3000, 10000], S: [0, 3000] };   // 억, 다른 탭과 같은 구간
  const MARKETS = { KOSPI: '코스피', KOSDAQ: '코스닥' };
  const AXES = [
    ['hist', '역사적 신고가', '🏔', '보유 이력 전체(2010년 이후 또는 상장 이후)의 최고 종가를 넘었다'],
    ['w52', '52주 신고가', '📈', '최근 52주(달력 364일) 최고 종가를 넘었다'],
    ['d120', '120일 신고가', '📊', '직전 120거래일 최고 종가를 넘었다'],
    ['d60', '60일 신고가', '📌', '직전 60거래일 최고 종가를 넘었다'],
  ];
  const SORTS = {
    mc: ['시총 순', s => s.mc],
    ch: ['등락률 순', s => s.ch],
    tv: ['거래대금 순', s => s.tv],
    n20: ['신고가 횟수 순', s => (s.n20 || 0) * 1000 + (s.run || 0)],
    g: ['이익 성장률 순', s => (s.gx ? (s.gx.k === 'turnaround' ? 99 : s.gx.g) : null)],
    flow: ['외국인+기관 순', s => { const [f, o] = fo(s); return f == null && o == null ? null : (f || 0) + (o || 0); }],
  };
  const DEFAULTS = { mkt: 'kr', date: '', sort: 'mc', market: 'all', cap: 'all', q: '', growth: '', fresh: '', hold: '' };

  const $ = id => document.getElementById(id);
  const pg = U.page(DEFAULTS, (patch, typing) => (typing ? renderBody() : render()));
  const st = pg.state;
  let data = null;
  let hx = null;      // data/highx/{날짜}.json (build_highx.py) — 없으면 새 칸만 숨긴다

  // 그날 수급이 있으면 당일, 없으면 5일 합
  const today1 = () => data.flow_date === data.date;
  const fo = s => (today1() && s.f1 != null ? [s.f1, s.o1] : [s.f5, s.o5]);

  function filtered(list) {
    const q = st.q.trim().toLowerCase();
    const cap = CAPS[st.cap];
    const key = SORTS[st.sort][1];
    return list.filter(s => {
      if (st.market !== 'all' && s.mk !== st.market) return false;
      if (cap && (s.mc < cap[0] || s.mc >= cap[1])) return false;
      if (st.growth && !(s.gx && (s.gx.k === 'turnaround' || s.gx.g > 0))) return false;
      if (st.fresh && !s.new) return false;
      if (st.hold && !(hx && hx.stocks[s.c] && hx.stocks[s.c].tag === 'hold')) return false;
      if (q && !s.n.toLowerCase().includes(q) && !s.c.includes(q)) return false;
      return true;
    }).sort((a, b) => {
      const x = key(a), y = key(b);
      if (x == null) return y == null ? 0 : 1;
      if (y == null) return -1;
      return y - x;
    });
  }

  // U.more 안 보조 필터 중 기본값이 아닌 개수 (cap 은 옛 주소의 X 같은 없는 값도 기본으로 본다)
  const nMore = () => (st.market !== 'all') + !!CAPS[st.cap] + !!st.growth + !!st.fresh + !!(hx && st.hold);

  function renderFilters() {
    $('view').innerHTML = '';
    $('filters').innerHTML = `
      <div class="frow">
        ${pg.seg('sort', Object.entries(SORTS).map(([k, [l]]) => [k, l]))}
        <input type="search" data-q="q" aria-label="종목명·코드 검색" placeholder="종목명·코드 검색" value="${U.esc(st.q)}" autocomplete="off">
      </div>` + U.more(`
      <div class="frow">
        ${pg.seg('market', [['all', '전체'], ['KOSPI', '코스피'], ['KOSDAQ', '코스닥']])}
        ${pg.seg('cap', [['all', '시총 전체'], ['L', '1조 이상'], ['M', '3천억~1조'], ['S', '3천억 미만']])}
      </div>
      <div class="frow">
        ${pg.chk('growth', '이익 성장만', '내년 영업이익 증가 또는 흑자전환 추정 종목')}
        ${pg.chk('fresh', '오늘 새로 낸 종목만', '전 거래일에는 신고가가 아니었던 종목 (= 신규 배지)')}
        ${hx ? pg.chk('hold', '버티며 오름만', '시장 하락일에 지수보다 덜 빠지고 상승일엔 따라 오르는 종목') : ''}
      </div>`, nMore());
  }

  function renderSummary() {
    const t = data.today;
    const n = ax => t.filter(s => s.ax === ax).length;
    const intraday = data.prov && data.at && data.at.slice(0, 10) === data.date;
    $('summary-head').innerHTML = `<h2>${U.dateLabel(data.date)} 신고가 <span class="muted small">${t.length}종목${data.prov ? ` · 잠정${intraday ? ` (${data.at.slice(11, 16)} 시세)` : ''}` : ''}</span></h2>
      <span class="muted small">시총 ${data.min_mc.toLocaleString('ko-KR')}억 이상 ${data.universe.toLocaleString('ko-KR')}종목 대상 · 종가 기준</span>`;
    $('summary').innerHTML = `
      <div class="nh-counts">${AXES.map(([ax, label, icon, tip]) => `<a href="#col-${ax}" class="nh-count" title="${tip}"><small>${icon} ${label}</small><b>${n(ax)}</b></a>`).join('')}</div>
      <div class="nh-chart" id="nh-chart"></div>
      <p class="note">막대 = 52주 이상(역사적+52주), 선 = 60일 이상 전체 종목 수</p>`;
    drawCounts();
  }

  function drawCounts() {
    const cs = data.counts.filter(c => c.slice(1).some(v => v > 0) || true);
    const d = cs.map(c => +c[0].replace(/-/g, ''));
    const top = cs.map(c => c[1] + c[2]), all = cs.map(c => c[1] + c[2] + c[3] + c[4]);
    Plot.chart($('nh-chart'), {
      n: cs.length, height: 150, uid: 'nhc',
      panes: [{ h: 1, fmt: v => `${Math.round(v)}`, series: [
        { type: 'bar', values: top, cls: () => 'up' },
        { type: 'line', values: all, color: 'var(--muted)', width: 1.3 }] }],
      xTicks: Plot.monthTicks(d),
      tip: i => `<div class="tt-h">${Plot.dateStr(d[i])}</div>
        <div class="tt-g"><span>역사적</span><b>${cs[i][1]}</b><span>52주</span><b>${cs[i][2]}</b><span>120일</span><b>${cs[i][3]}</b><span>60일</span><b>${cs[i][4]}</b></div>`,
    });
  }

  const pct = v => (v == null ? '–' : `${v > 0 ? '+' : ''}${v.toFixed(2)}%`);

  function flowHtml(s) {
    const [f, o] = fo(s);
    if (f == null && o == null) return '<span class="muted">수급 없음</span>';
    const lbl = today1() && s.f1 != null ? '' : '5일 ';
    return `외국인 ${lbl}<b class="${U.cls(f)}">${U.eok(f, true)}</b> · 기관 ${lbl}<b class="${U.cls(o)}">${U.eok(o, true)}</b>`;
  }

  function rowHtml(s, rank, recent) {
    const gx = s.gx;
    return `<article class="row" ${Stock.hintAttr(s)}>
      ${Stock.rankLogo(rank, s)}
      <div class="r-main">
        <div class="r-top">
          <div class="r-name">${Stock.link(s)}${s.w ? `<span class="tag">${U.esc(s.w)}</span>` : ''}
            ${!recent && s.new ? '<span class="badge nh-new">신규</span>' : ''}${s.run >= 2 ? `<span class="badge">${s.run}일 연속</span>` : ''}${recent ? '' : hxBadges(s)}${typeof Calls !== 'undefined' ? Calls.badge(s.c) : ''}</div>
          <div class="r-growth">${recent
            ? `<small>신고가 뒤</small><b class="${U.cls(s.since)}">${U.pct(s.since)}</b>`
            : `<small>시총 ${U.eok(s.mc)}${gx && gx.por != null ? ` · POR ${U.mult(gx.por)}` : ''}</small><b class="${U.cls(s.ch)}">${pct(s.ch)}</b>`}</div>
        </div>
        <div class="r-line">${recent
          ? `마지막 ${AXES.find(a => a[0] === s.ax)[1]} ${U.dateLabel(s.last)} · 시총 ${U.eok(s.mc / (1 + s.since))} → 지금 ${U.eok(s.mc)} · 오늘 <span class="${U.cls(s.ch)}">${pct(s.ch)}</span>`
          : `${flowHtml(s)}${s.tv ? ` · 거래대금 ${U.eok(s.tv)}` : ''}`}</div>
        <div class="r-sub">
          ${gx ? `<span>내년 영업이익 <b class="${gx.k === 'turnaround' ? 'up' : U.cls(gx.g)}">${gx.k === 'turnaround' ? '흑자전환' : gx.k === 'loss' ? '적자' : U.pct(gx.g)}</b></span>
            ${recent ? `<span>POR <b>${U.mult(gx.por)}</b></span>` : ''}<span>추정치 1개월 <b class="${U.cls(gx.r1)}">${U.pct(gx.r1)}</b></span>` : '<span>컨센서스 없음</span>'}
          ${s.n20 > 1 ? `<span>최근 ${data.days}거래일 중 <b>${s.n20}회</b></span>` : ''}
          ${recent ? `<span>${flowHtml(s)}</span>` : ''}
        </div>
      </div>
    </article>`;
  }

  // ---- 신고가 보강 (highx.py): 섹터 동반 · 업종 상대강도 · 하락일 버팀 ----
  const secToday = () => new Map(hx ? hx.today.map(r => [r.w, r]) : []);

  function hxBadges(s) {
    if (!hx) return '';
    const sec = s.w && (s.ax === 'hist' || s.ax === 'w52') ? secToday().get(s.w) : null;
    const h = hx.stocks[s.c];
    const out = [];
    if (sec && sec.kind === 'sector') out.push(`<span class="badge hx-sec" title="같은 업종 신고가 ${sec.n}/${sec.tot}종목">섹터 동반${sec.first ? ' 첫날' : ''}</span>`);
    if (h && h.tag === 'hold') out.push(`<span class="badge hx-hold" title="${hxTitle(h)}">버티며 오름</span>`);
    if (h && h.tag === 'counter') out.push(`<span class="badge hx-counter" title="${hxTitle(h)}">시장과 반대로 오름</span>`);
    return out.join('');
  }

  const pp = v => (v == null ? '–' : `${v > 0 ? '+' : ''}${v.toFixed(2)}%p`);

  // 배지 title: 하락일·상승일 초과수익과 상관 (행에는 배지만, 숫자는 여기)
  function hxTitle(h) {
    const cap = v => (v == null ? '' : ` (지수의 ${Math.round(v * 100)}%)`);
    return `최근 ${hx.params.hold_days}거래일 · 하락일 ${h.nd}일 평균 초과 ${pp(h.dn)}${cap(h.dc)} · 상승일 ${h.nu}일 ${pp(h.up)}${cap(h.uc)} · 지수와 상관 ${h.cor == null ? '–' : h.cor.toFixed(2)}`;
  }

  function spark(v, up) {
    const lo = Math.min(...v), hi = Math.max(...v), w = 90, h = 24, r = hi - lo || 1;
    const pts = v.map((x, i) => `${(i / (v.length - 1) * w).toFixed(1)},${(h - 2 - (x - lo) / r * (h - 4)).toFixed(1)}`).join(' ');
    return `<svg class="hx-spark" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="var(${up ? '--up' : '--down'})" stroke-width="1.4"/></svg>`;
  }

  // 섹터 동반(52주 이상)보다 넓게: 오늘 60일 이상 신고가 종목의 업종 분포 상위 8 — 52주 섹터 동반 업종은 표시
  function wideSec(sec) {
    const by = {};
    for (const s of data.today || []) if (s.w) (by[s.w] = by[s.w] || []).push(s);
    const rows = Object.entries(by).sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0], 'ko')).slice(0, 8);
    if (!rows.length) return '';
    const max = rows[0][1].length, on = new Set(sec.map(r => r.w));
    return `<div class="hx-wide"><span class="muted small">60일 이상 신고가 ${data.today.length}종목의 업종 분포 상위 ${rows.length}</span>
      ${rows.map(([w, a]) => `<div class="hx-wrow" title="${U.esc(w)} ${a.length}종목: ${U.esc(a.map(x => x.n).join(', '))}">
        <b>${U.esc(w)}</b><i><s style="width:${(a.length / max * 100).toFixed(0)}%"></s></i><em>${a.length}</em>${on.has(w) ? '<span class="badge hx-sec">섹터 동반</span>' : ''}</div>`).join('')}</div>`;
  }

  function renderHx() {
    $('hx').hidden = !hx;
    if (!hx) return;
    const P = hx.params, pc = v => `${Math.round(v * 100)}%`;
    const sec = hx.today.filter(r => r.kind === 'sector'), single = hx.today.filter(r => r.kind !== 'sector');
    const secRow = r => `<div class="hx-row">
        <b class="hx-w">${U.esc(r.w)}</b>
        <span class="hx-n">${r.n}<small>/${r.tot}종목 · ${pc(r.share)}</small></span>
        <span class="${U.cls(r.chg)} hx-chg">${r.chg == null ? '–' : pct(r.chg)}</span>
        ${r.first ? '<span class="badge hx-sec">첫날</span>' : ''}
        <span class="hx-names">${r.cs.slice(0, 6).map(c => { const s = data.today.find(x => x.c === c); return s ? Stock.link(s) : c; }).join(' · ')}${r.cs.length > 6 ? ` 외 ${r.cs.length - 6}` : ''}</span>
      </div>`;
    $('hx-sec-head').innerHTML = `<h2>섹터 동반 <span class="muted small">52주 이상 신고가 ${hx.top}종목 중 섹터 아웃퍼폼 ${sec.length}개 업종</span></h2>
      <span class="muted small">업종 시총 가중 등락률 · 업종은 WICS 소분류</span>`;
    const cells = hx.hist.map(h => {
      const n = h.sectors.length;
      return `<div class="hx-hday${n ? ' on' : ''}" title="${U.dateLabel(h.d)} · 52주 이상 ${h.top}종목${h.sectors.map(r => `\n${U.esc(r.w)} ${r.n}/${r.tot}${r.first ? ' 첫날' : ''}`).join('')}"><i style="height:${Math.min(28, 4 + n * 8)}px"></i><small>${h.d.slice(8)}</small></div>`;
    }).join('');
    $('hx-sec').innerHTML = `
      ${sec.map(secRow).join('') || '<p class="muted empty">섹터 아웃퍼폼 업종 없음</p>'}
      ${single.length ? `<details class="hx-single"><summary class="muted small">단일 종목 업종 ${single.length}개</summary>${single.map(secRow).join('')}</details>` : ''}
      ${wideSec(sec)}
      <div class="hx-hist"><span class="muted small">최근 ${hx.hist.length}거래일 섹터 동반 업종 수 (마우스를 올리면 업종)</span><div class="hx-hbars">${cells}</div></div>`;

    const rs = hx.rs, k0 = P.rs_windows[0], k1 = P.rs_windows[1];
    const top = rs.slice(0, 12);
    $('hx-rs-head').innerHTML = `<h2>업종 상대강도 <span class="muted small">업종 지수 ÷ 코스피 · ${k0}·${k1}거래일</span></h2>
      <span class="muted small">상위 ${top.length}/${rs.length}개 업종</span>`;
    $('hx-rs').innerHTML = `<table class="hx-tbl"><thead><tr><th>업종</th><th>${k0}일 상대수익률</th><th>${k1}일 상대수익률</th><th>비율선 ${P.spark_days}일</th><th></th></tr></thead><tbody>
      ${top.map(r => `<tr><td>${U.esc(r.w)}</td><td class="${U.cls(r.r20)}"><b>${r.r20 == null ? '–' : pct(r.r20)}</b> <small class="muted">${r.rk20 || ''}위</small></td>
        <td class="${U.cls(r.r60)}"><b>${r.r60 == null ? '–' : pct(r.r60)}</b> <small class="muted">${r.rk60 || ''}위</small></td>
        <td>${spark(r.spark, (r.r20 || 0) >= 0)}</td><td>${r.sector ? '<span class="badge hx-sec">섹터 동반</span>' : ''}</td></tr>`).join('')}
      </tbody></table>`;
  }

  function renderBody() {
    renderSummary();
    const list = filtered(data.today);
    for (const [ax, label, icon, tip] of AXES) {
      const items = list.filter(s => s.ax === ax);
      $(`col-${ax}`).innerHTML = `<div class="col-head"><h3 title="${tip}">${icon} ${label} <span class="muted">${items.length}종목 · ${SORTS[st.sort][0]}</span></h3></div>
        ${items.map((s, i) => rowHtml(s, i + 1, false)).join('') || '<p class="muted empty">해당 종목 없음</p>'}`;
    }
    const recent = filtered(data.recent).sort((a, b) => (b.last > a.last ? 1 : b.last < a.last ? -1 : b.mc - a.mc));
    $('recent-title').innerHTML = `<h2>최근 ${data.days}거래일 안에 52주 이상 신고가</h2><span class="muted small">오늘은 52주 신고가가 아닌 종목 ${recent.length}개 · 오른쪽 숫자는 마지막 신고가일 종가 대비 지금</span>`;
    $('recent-title').hidden = $('recent-cols').hidden = !data.recent.length;
    $('rc').innerHTML = recent.map((s, i) => rowHtml(s, i + 1, true)).join('') || '<p class="muted empty">해당 종목 없음</p>';
  }

  function renderFoot() {
    $('foot').innerHTML = `
      <p><b>판정 규칙</b> · 종가 기준, 당일 종가가 창의 최고 종가보다 높아야 신고가입니다(같으면 아님). 역사적 = 보유 이력 전체(${data.hist_from} 이후 또는 상장 이후, 상장 60거래일 미만은 제외),
        52주 = 달력 364일, 120일·60일 = 시장 거래일. 권리락·분할은 KRX 등락률로 이어 붙인 수정주가로 비교합니다. 종목은 가장 높은 축 하나에만 넣습니다.</p>
      <p>대상: 보통주, 회사 시총(우선주 포함) ${data.min_mc.toLocaleString('ko-KR')}억 이상. 가격: KRX 종가 — 다음 날 아침 KRX 공개 전까지는 네이버 시세(장중 10분마다, 저녁에는 정규장 종가)로 잠정 계산합니다.</p>
      ${hx ? `<p><b>섹터 동반</b> · 같은 업종(WICS 소분류) 52주 이상 신고가 ${hx.params.sector_min_n}종목 이상, 또는 업종 종목의 ${Math.round(hx.params.sector_min_share * 100)}% 이상(단 ${hx.params.sector_min_pair}종목 이상). 그 밖은 단일 종목. 첫날 = 직전 ${hx.params.first_lookback}거래일에는 섹터 동반이 아니었던 업종.
        <b>업종 상대강도</b> · 국내 섹터 ETF 일봉이 DB 에 없어, 업종 소속 종목(${hx.params.min_rs_n}종목 이상 업종)의 일간 수익률을 기준일 시총으로 가중해 이은 지수 ÷ 코스피 비율선의 ${hx.params.rs_windows[0]}일·${hx.params.rs_windows[1]}일 전 대비 변화율. 소형주가 많은 업종은 한두 종목이 지수를 끌 수 있습니다.</p>
      <p><b>버티며 오름</b> · 하락일 = 같은 시장 지수 일간 ${hx.params.down_day * 100}% 이하, 상승일 = +${hx.params.up_day * 100}% 이상(최근 ${hx.params.hold_days}거래일). 초과수익 = 종목 − 지수 등락률.
        하락일에는 지수 하락폭의 ${Math.round((hx.params.down_cap ?? 0.5) * 100)}% 이하로만 빠지고, 상승일에는 지수 상승폭의 ${Math.round((hx.params.up_cap ?? 0.5) * 100)}% 이상 따라 오르고, 지수와의 일간 상관 > ${hx.params.corr_min}. 배지에 마우스를 올리면 값이 보입니다. '지수의 N%' = 그런 날 종목 평균 등락률 ÷ 지수 평균 등락률(음수면 반대로 움직임). 시장과 반대로 오름 = 상관 < 0(하락일·상승일 ${hx.params.min_down_days}일 미만이면 판정 안 함). 메모의 원칙은 반대로 오르는 종목이 아니라 버티며 오르는 종목에 집중하는 것입니다. 과거 값이며 매매 신호가 아닌 참고용입니다.</p>` : ''}
      <p>이익 성장: FnGuide 컨센서스(네이버 종목분석). 수급: 네이버 증권 투자자별 매매동향${data.flow_date ? ` (${U.dateLabel(data.flow_date)}까지)` : ''}, 금액은 수량 × 종가 어림. 투자 판단의 참고용이며 정확성을 보장하지 않습니다.</p>`;
  }

  const cover = () => HighCover.render($('cover'), { data, hx, latest: pg.latest, market: st.mkt });

  function render() {
    cover();
    renderFilters();
    renderHx();
    renderBody();
    renderFoot();
  }

  function showError(msg) {
    $('msg').hidden = false;
    $('msg').textContent = msg;
  }

  async function load(d) {
    try {
      data = await U.json(`data/high/${d}.json`);
    } catch (e) {
      return showError(`${d} 데이터를 불러오지 못했습니다. (${e.message})`);
    }
    $('msg').hidden = true;
    try { hx = await U.json(`data/highx/${d}.json`); } catch (e) { hx = null; }
    render();
  }

  pg.bind($('filters'));
  pg.bind($('cover'));
  U.initTheme($('theme'));
  try { $('summary-box').open = (localStorage.getItem('hiSummaryOpen') ?? '1') === '1'; } catch (e) {}
  $('summary-box').addEventListener('toggle', () => { try { localStorage.setItem('hiSummaryOpen', $('summary-box').open ? '1' : ''); } catch (e) {} });

  (async () => {
    try {
      await U.dates('high', pg, $('date'), load);
    } catch (e) {
      return showError('데이터 목록을 불러오지 못했습니다.');
    }
    load(st.date);
  })();
})();
