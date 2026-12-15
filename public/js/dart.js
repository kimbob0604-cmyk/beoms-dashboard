// 공시 탭: data/dart/{접수일}.json — DART 주요 공시를 종류별로, 잠정실적은 컨센서스 대비
(() => {
  const CAPS = { L: [10000, Infinity], M: [3000, 10000], S: [0, 3000] };
  const GROUPS = {
    all: ['전체', null],
    earn: ['실적', ['earn', 'earn_m']],
    contract: ['수주·계약', ['contract', 'contract_x']],
    ret: ['주주환원', ['cancel', 'buyback', 'trust', 'dividend']],
    fund: ['자금조달', ['cb', 'bw', 'eb', 'rights', 'bonus']],
    gov: ['지배구조·투자', ['holder', 'invest']],
    biz: ['주요경영사항', ['biz']],
    ir: ['IR·일정', ['ir', 'preview']],
  };
  const DEFAULTS = { date: '', g: 'all', market: 'all', cap: 'all', q: '', sort: 'time', hit: '' };
  const $ = id => document.getElementById(id);
  const pg = U.page(DEFAULTS, (patch, typing) => (typing ? renderBody() : render()));
  const st = pg.state;
  let data = null;

  const F = DartFmt;
  const chg = ch => (ch == null ? '' : `<span class="${U.cls(ch)}">${ch > 0 ? '+' : ''}${ch.toFixed(2)}%</span>`);

  function filtered() {
    const q = st.q.trim().toLowerCase();
    const cap = CAPS[st.cap];
    const kinds = GROUPS[st.g][1];
    const xs = data.items.filter(x => {
      if (kinds && !kinds.includes(x.k)) return false;
      if (st.market !== 'all' && x.mk !== st.market) return false;
      if (cap && (x.mc == null || x.mc < cap[0] || x.mc >= cap[1])) return false;
      if (st.hit && !(x.s?.tag || (x.k === 'contract' && x.d?.pct >= 10))) return false;
      if (q && !x.n.toLowerCase().includes(q) && !x.c.includes(q)) return false;
      return true;
    });
    return st.sort === 'mc' ? xs.sort((a, b) => (b.mc || 0) - (a.mc || 0)) : xs;
  }

  function renderFilters() {
    // 종류 버튼에 그날 건수를 붙인다 (0건인 종류는 고른 때만 보임) — 섹션 바로가기 칩을 대신함
    const cnt = k => (k === 'all' ? data.items.length : data.items.filter(x => GROUPS[k][1].includes(x.k)).length);
    const groups = Object.entries(GROUPS).map(([k, [l]]) => [k, l, cnt(k)]).filter(([k, , n]) => n || k === st.g || k === 'all')
      .map(([k, l, n]) => [k, `${l} <small class="dt-gn">${n}</small>`]);
    const nMore = ['market', 'cap', 'sort', 'hit'].filter(k => st[k] !== DEFAULTS[k]).length;
    $('filters').innerHTML = `
      <div class="frow">
        ${pg.seg('g', groups)}
        <input type="search" data-q="q" aria-label="종목명·코드 검색" placeholder="종목명·코드 검색" value="${U.esc(st.q)}" autocomplete="off">
        <button class="btn-copy" id="copy" title="아래 목록을 종류별 글로 복사 (텔레그램·메모용)">글로 복사</button>
      </div>
      ${U.more(`<div class="frow">
        ${pg.seg('market', [['all', '전체'], ['KOSPI', '코스피'], ['KOSDAQ', '코스닥']])}
        ${pg.seg('cap', [['all', '시총 전체'], ['L', '1조 이상'], ['M', '3천억~1조'], ['S', '3천억 미만']])}
      </div>
      <div class="frow">
        ${pg.seg('sort', [['time', '공시 순'], ['mc', '시총 순']])}
        ${pg.chk('hit', '서프·쇼크·대형 수주만', '잠정실적 서프라이즈·쇼크, 매출액 대비 10% 이상 공급계약')}
      </div>`, nMore)}`;
  }

  // ---------- 요약 ----------
  // 건수·갱신 시각 + 실적발표 예정. 잠정실적·서프·쇼크 건수는 잠정실적 표 제목에 한 번만
  function renderSummary(xs) {
    const sched = data.schedule.filter(e => e.earn);
    const byDay = {};
    for (const e of sched) (byDay[e.date] = byDay[e.date] || []).push(e);
    $('summary').innerHTML = `
      <div class="dt-sum-head">
        <div><h2>${F.md(data.date)} 주요 공시 <span class="muted small">${data.items.length}건${xs.length !== data.items.length ? ` · 보이는 것 ${xs.length}건` : ''}</span></h2>
          <p class="muted small">${U.timeLabel(data.built)} 갱신 · 장중 10분마다</p></div>
      </div>
      ${Object.keys(byDay).length ? `<div class="dt-sched">${Object.entries(byDay).slice(0, 3).map(([d, es]) => `
        <div><h3 title="결산실적 공시 예고·실적 IR 공시로 확인된 회사만 (예고 없이 발표하는 회사는 빠짐)">${F.md(d)} 실적발표 예정 <span class="muted small">${es.length}종목</span></h3>
          <p>${es.map(e => `<span ${Stock.hintAttr(e)}>${Stock.link(e)}${e.ir?.time ? `<small class="muted"> ${e.ir.time}</small>` : ''}</span>`).join('')}</p></div>`).join('')}</div>` : ''}`;
  }

  // ---------- 섹션 ----------
  const PLAIN = F.PLAIN;
  function kv(text) {
    return text.split('\n').map((line, i) => (i ? `<p class="dt-more">${U.num(line)}</p>`
      : `<p class="dt-kv">${line.split(' / ').map(p => {
        const m = p.match(/^([^:]{1,12}) : (.*)$/);
        // 금액·비율·가격만 숫자 강조 (주소의 번지·날짜·상대방 이름 속 숫자는 그대로)
        return m ? `<span><em>${U.esc(m[1])}</em>${PLAIN.test(m[1]) ? U.esc(m[2]) : U.num(m[2])}</span>` : `<span>${U.num(p)}</span>`;
      }).join('')}</p>`)).join('');
  }

  function tagHtml(x) {
    return F.tags(x).map(t => `<span class="dt-tag ${t === '서프' ? 'up' : t === '쇼크' ? 'down' : ''}">${t}</span>`).join('');
  }

  function itemHtml(x) {
    return `<article class="dt-item" ${Stock.hintAttr(x)}>
      <header>
        <div class="dt-name">${Stock.link(x)}<small class="muted">${x.mc != null ? F.eok(x.mc) : ''}${x.w ? ` · ${U.esc(x.w)}` : ''}</small>${tagHtml(x)}</div>
        <div class="dt-right small">${chg(x.ch)}<a class="muted" href="${F.dartUrl(x.no)}" target="_blank" rel="noopener" title="DART 원문">원문 ↗</a></div>
      </header>
      ${x.d && Object.keys(x.d).length ? kv(F.body(x)) : `<p class="muted small">${U.esc(x.t)} (원문 양식을 읽지 못함)</p>`}
    </article>`;
  }

  // 잠정실적: 표로. 칸 첫 줄 = 추정 대비(굵게), 아래 = 실적 · 추정 · YoY
  const won = v => Math.round(v).toLocaleString('ko-KR');
  function earnCell(r, c, d, key) {
    if (!r || r.v == null) return '<td class="num muted" data-v="">–</td>';
    const flip = c != null && d != null && Math.sign(r.v) !== Math.sign(c);
    const head = d == null ? '<span class="muted dt-vs">추정 없음</span>'
      : `<b class="dt-vs ${U.cls(d)}">${flip ? (r.v > 0 ? '흑전' : '적전') : F.pct(d, Math.abs(d) < 0.01 ? 1 : 0)}</b>`;
    return `<td class="num" data-v="${d ?? ''}">${head}
      <small>실적 <span class="${r.v < 0 ? 'down' : ''}">${won(r.v)}</span></small>
      ${c != null ? `<small class="muted">추정 ${won(c)}</small>` : ''}
      ${r.yoy != null && key !== 'np' ? `<small class="muted">YoY ${r.yoy > 0 ? '+' : ''}${r.yoy.toFixed(0)}%</small>` : ''}</td>`;
  }

  function earnTable(xs) {
    return `<p class="muted small dt-crit">억원 · 칸 첫 줄 = 추정 대비 · <b class="up">서프</b> 영업이익 +10% 이상·흑자전환 · <b class="down">쇼크</b> −10% 이하·적자전환 · 추정 = FnGuide 분기 컨센서스(공시일 직전)</p>
      <div class="tbl-wrap"><table class="tbl dt-earn">
      <thead><tr><th>회사</th><th class="num">매출</th><th class="num">영업이익</th><th class="num">순이익</th><th></th></tr></thead>
      <tbody>${xs.map(x => {
        const r = x.d.rows || {}, s = x.s?.mismatch ? null : x.s;
        const np = s?.np_basis === '지배' ? r.cnp : (r.np || r.cnp);
        return `<tr ${Stock.hintAttr(x)}>
          <td class="name-cell">${Stock.link(x)} ${tagHtml(x)}<small class="muted">${x.mc != null ? F.eok(x.mc) : ''} · ${x.d.period || ''} ${x.d.basis || ''}${x.s?.mismatch ? ' · 별도라 추정과 비교 안 함' : ''}</small></td>
          ${earnCell(r.sales, s?.cns.sales, s?.d.sales, 'sales')}${earnCell(r.op, s?.cns.op, s?.d.op, 'op')}${earnCell(np, s?.cns.np, s?.d.np, 'np')}
          <td class="small"><a class="muted" href="${F.dartUrl(x.no)}" target="_blank" rel="noopener">원문 ↗</a></td></tr>`;
      }).join('')}</tbody></table></div>`;
  }

  function renderSections(xs) {
    const sec = ([key, title, kinds]) => {
      const items = xs.filter(x => kinds.includes(x.k));
      if (!items.length) return '';
      const wide = key === 'earn';
      let n = `${items.length}건`;
      if (wide) {
        const sp = items.filter(x => x.s?.tag === '서프').length, sk = items.filter(x => x.s?.tag === '쇼크').length;
        n += ` · <span class="up">서프 ${sp}</span> · <span class="down">쇼크 ${sk}</span>`;
      }
      return `<section class="card dt-sec${wide ? ' wide' : ''}" id="sec-${key}">
        <div class="col-head"><h3>${title} <span class="muted">${n}</span></h3></div>
        ${wide ? earnTable(items) : `<div class="dt-items">${items.map(itemHtml).join('')}</div>`}
      </section>`;
    };
    // 잠정실적 표를 맨 위 전체 폭으로, 나머지는 두 단으로 쌓는다
    const earn = sec(F.SECTIONS.find(s => s[0] === 'earn'));
    const rest = F.SECTIONS.filter(s => s[0] !== 'earn').map(sec).join('');
    $('sections').innerHTML = earn || rest ? `${earn}<div class="dt-cols">${rest}</div>` : '<p class="msg">조건에 맞는 공시가 없습니다.</p>';
  }

  function renderBody() {
    const xs = filtered();
    renderSummary(xs);
    if (typeof EarnDeck !== 'undefined') EarnDeck.show(data.date, st);
    renderSections(xs);
  }

  function renderFoot() {
    $('foot').innerHTML = `<p>DART Open API (유가증권·코스닥) · 회사 옆 금액 = 시가총액, 등락률 = 그날 종가 · 장전·장후는 장중 수집이 처음 본 시각 기준 · 참고용, 원문 확인 필요</p>`;
  }

  function render() {
    renderFilters();
    renderBody();
    renderFoot();
  }

  $('filters').addEventListener('click', async e => {
    if (!e.target.closest('#copy')) return;
    const xs = filtered().filter(x => x.d && Object.keys(x.d).length);
    const text = F.digest(data.date, xs, data.schedule);
    const b = e.target.closest('#copy');
    try {
      await navigator.clipboard.writeText(text);
      b.textContent = '복사됨 ✓';
      UI.toast(`공시 ${xs.length}건을 복사했습니다`, { key: 'copy' });
    } catch (err) {
      b.textContent = '복사 실패';
      UI.toast('복사하지 못했습니다 — 브라우저의 클립보드 권한을 확인하세요', { kind: 'error', key: 'copy' });
    }
    setTimeout(() => { b.textContent = '글로 복사'; }, 1600);
  });

  async function load(d) {
    try {
      data = await U.json(`data/dart/${d}.json`);
    } catch (e) {
      $('msg').hidden = false;
      $('msg').textContent = `${d} 공시를 불러오지 못했습니다. (${e.message})`;
      return;
    }
    $('msg').hidden = true;
    render();
  }

  // 보고 있는 날짜에 새 공시가 들어오면(1분마다) 조용히 다시 그린다
  async function refreshSame() {
    if (!data || !U.busyHours()) return;
    try {
      const d = await U.fresh(`data/dart/${data.date}.json`);   // 바뀌었을 때만 (캐시도 같이 바뀜)
      if (d && d.date === data.date) {
        data = d;
        if (document.activeElement?.dataset?.q == null) renderFilters();   // 종류별 건수 (검색 중이면 그대로)
        renderBody();
      }
    } catch (e) { /* 다음 때 */ }
  }
  setInterval(refreshSame, 60000);

  pg.bind($('filters'));
  U.initTheme($('theme'));
  (async () => {
    try {
      await U.dates('dart', pg, $('date'), load);
    } catch (e) {
      $('msg').textContent = '공시 목록을 불러오지 못했습니다.';
      return;
    }
    load(st.date);
  })();
})();
