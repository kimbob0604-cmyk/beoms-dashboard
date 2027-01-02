// 공부 리스트 탭: data/list.json (build_list.py · listsig.py) — 여러 탭·사이트의 신호를 종목 코드로 모은 것. 계획 docs/tier-list-plan.md
// - 티어는 점수 합산이 아니라 문장 규칙이다: 1 = 숫자·업황 신호 + 가격·수급 신호, 2 = 숫자·업황 신호만, 3 = 가격·수급·접촉·이벤트만
// - 반영 정도 = 시총 3개월 변화(같은 시장 지수 대비) ÷ 내년 영업이익 추정 3개월 변화. 추정이 +3% 넘게 오른 종목만
// - 공개판은 암호 배포 사이트(컨슈머·IPO·PQC)에서 온 신호의 숫자·기준 달을 뺀다 (lock 표시)
// - 내 메모·티어 고정: 로컬 serve.py 의 저장 주소(api/list_notes · api/list_note, 127.0.0.1 만)가 있을 때만 입력 칸이 보인다.
//   공개 사이트(정적 호스팅)에는 이 주소가 없어서 입력 칸이 없고 메모도 없다. 사람이 고정한 티어가 자동 티어를 이기고 '고정' 으로 표시한다
// - 아래 한 칸: 사후 점검(list_review.py) — 티어에 들어온 뒤 20·60거래일 시총 변화(시장 대비). 표본이 적으면 '표본 부족'
(() => {
  const TIERS = {
    1: ['1티어 · 지금 공부', '숫자 또는 업황 신호가 있고, 가격·수급 신호도 있다'],
    2: ['2티어 · 다음 차례', '숫자 또는 업황 신호만 있다 — 주가는 아직 조용하다'],
    3: ['3티어 · 지켜보기', '가격·수급, 탐방, 이벤트 신호만 있다 — 숫자 근거를 아직 못 찾았다'],
  };
  const SORTS = {
    mc: ['시총 순', r => r.mc],
    last: ['최근 신호 순', r => (r.last ? +r.last.replace(/-/g, '') : null)],
    pr: ['덜 반영된 순', r => (r.pr == null ? null : -r.pr)],
    rev: ['추정 상향 순', r => r.r1],
    ng: ['신호 묶음 많은 순', r => r.ng * 100 + r.sig.length],
  };
  const SITE = { consumer: '범스 컨슈머', ipo: '범스 IPO', pqc: '범스 PQC' };
  const STATUS = ['공부 전', '공부 중', '보유', '제외'];
  const DEFAULTS = { tier: '12', size: 'all', sort: 'mc', market: 'all', grp: 'all', q: '', clean: '', moved: '', memo: '', ex: '' };

  const $ = id => document.getElementById(id);
  const pg = U.page(DEFAULTS, (patch, typing) => (typing ? renderBody() : render()));
  const st = pg.state;
  let data = null;
  let notes = null;      // 로컬에서만 {코드: 메모}. 공개 사이트는 null (입력 칸 없음)
  let rows = [];         // 메모를 얹은 종목 줄
  let editing = '';      // 메모 입력 칸이 열린 종목
  let flash = '';        // 저장 결과 한 줄
  const local = () => notes !== null;
  const todayIso = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };

  const md = d => `${+d.slice(5, 7)}/${+d.slice(8, 10)}`;

  function filtered() {
    const q = st.q.trim().toLowerCase();
    const key = SORTS[st.sort][1];
    return rows.filter(r => {
      if (r.tier === 0 ? !st.ex : !st.tier.includes(String(r.tier))) return false;
      if (st.memo && !r.note) return false;
      if (st.size === 'big' && !r.big) return false;
      if (st.size === 'small' && r.big) return false;
      if (st.market !== 'all' && r.mk !== st.market) return false;
      if (st.grp !== 'all' && !r.sig.some(s => s.g === st.grp)) return false;
      if (st.clean && r.warn.length) return false;
      if (st.moved && !r.chg) return false;
      if (q && !r.n.toLowerCase().includes(q) && !r.c.toLowerCase().includes(q) && !(r.w || '').toLowerCase().includes(q)) return false;
      return true;
    }).sort((a, b) => {
      const x = key(a), y = key(b);
      if (x == null) return y == null ? (b.mc || 0) - (a.mc || 0) : 1;
      if (y == null) return -1;
      return y - x || (b.mc || 0) - (a.mc || 0);
    });
  }

  function renderFilters() {
    $('view').innerHTML = '';
    const big = U.eok(data.big_mc);
    // 기본 = 티어·검색. 시총·시장·정렬·신호 묶음·체크 칸은 '필터 더 보기' 안 (U.more)
    const MORE = ['size', 'market', 'sort', 'grp', 'clean', 'moved', 'memo', 'ex'];
    const nMore = MORE.filter(k => st[k] !== DEFAULTS[k]).length;
    $('filters').innerHTML = `
      <div class="frow">
        ${pg.seg('tier', [['12', '1·2티어'], ['1', '1티어'], ['2', '2티어'], ['3', '3티어'], ['123', '전체']])}
        <input type="search" data-q="q" aria-label="종목명·코드·업종 검색" placeholder="종목명·코드·업종 검색" value="${U.esc(st.q)}" autocomplete="off">
        ${local() ? `<button class="lst-btn" data-import="1" title="이 브라우저에 담아 둔 관심종목(☆)을 공부 전 상태 메모로 한 번에 옮깁니다. 이미 메모가 있는 종목은 건드리지 않습니다">관심종목(☆) 리스트로 옮기기</button>
        ${flash ? `<span class="lst-flash">${U.esc(flash)}</span>` : ''}` : ''}
      </div>` + U.more(`
      <div class="frow">
        ${pg.seg('size', [['all', '시총 전체'], ['big', `대형 (${big} 이상)`, '리비전 폭과 반영 정도로 본다'], ['small', '중소형', '탐방·컨콜로 본다']])}
        ${pg.seg('market', [['all', '전체'], ['KOSPI', '코스피'], ['KOSDAQ', '코스닥']])}
      </div>
      <div class="frow">
        ${pg.seg('sort', Object.entries(SORTS).map(([k, [l]]) => [k, l]))}
        ${pg.seg('grp', [['all', '신호 전체'], ...Object.entries(data.groups).filter(([g]) => g !== 'warn').map(([g, l]) => [g, l])])}
      </div>
      <div class="frow">
        ${pg.chk('clean', '경고 없는 종목만', '하향 리비전·실적 하회·자금조달·최대주주 변경·편출·보호예수 해제가 없는 종목')}
        ${pg.chk('moved', '어제와 달라진 종목만', '새로 들어왔거나 티어가 바뀐 종목')}
        ${local() ? `${pg.chk('memo', '내 메모 있는 종목만', '메모를 적은 종목')}
        ${pg.chk('ex', '제외·메모만 있는 종목도 보기', '상태가 제외인 종목, 신호는 없는데 메모만 있는 종목')}` : ''}
      </div>`, nMore);
  }

  // ---------- 내 메모 (로컬 serve.py 에서만) ----------
  // 메모를 얹은 종목 줄: 자동 티어(auto)는 그대로 두고, 사람이 고정한 티어가 있으면 그것이 이긴다 (list_notes.py · listsig.apply_notes 와 같은 규칙)
  function place(r, auto, n) {
    r.auto = auto; r.note = n || null; r.pin = null; r.out = null; r.quiet = false;
    if (n && n.status === '제외') { r.tier = 0; r.out = 'ex'; }
    else if (n && [1, 2, 3].includes(n.tier)) { r.tier = n.tier; r.pin = n.tier; r.quiet = !r.sig.length; }
    else if (auto == null) { r.tier = 0; r.out = n ? 'memo' : null; }
    else r.tier = auto;
    return r;
  }

  function buildRows() {
    if (!local()) {                       // 공개판: 자동 티어 그대로, 메모 없음
      rows = data.stocks.map(r => ({ ...r, note: null, pin: null, out: null, quiet: false, auto: r.tier }));
      return;
    }
    const have = new Set();
    rows = [];
    for (const base of data.stocks) {
      have.add(base.c);
      const auto = 'auto' in base ? base.auto : base.tier;
      const n = notes[base.c];
      if (auto == null && !n) continue;   // 메모를 지운 종목 (다음 빌드 때 줄에서 빠진다)
      rows.push(place({ ...base }, auto, n));
    }
    const w = Object.fromEntries(Stock.watchList().map(x => [x.c, x]));
    for (const [c, n] of Object.entries(notes)) {       // 아직 리스트에 줄이 없는 종목 (☆에서 옮긴 것 등) — 다음 빌드 때 신호가 붙는다
      if (have.has(c)) continue;
      rows.push(place({ c, n: (w[c] || {}).n || c, mk: (w[c] || {}).mk, mc: null, sig: [], warn: [], last: null, ng: 0, big: false, stub: true }, null, n));
    }
  }

  const SUMMARY_COUNTS = () => { const c = {}; for (const r of rows) c[r.tier] = (c[r.tier] || 0) + 1; return c; };

  async function api(body) {
    try {
      const r = await fetch('api/list_note', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j.ok) throw new Error(j.err || `HTTP ${r.status}`);
      UI.toast(body.op === 'del' ? '메모를 지웠습니다' : '메모를 저장했습니다', { key: 'note' });
      return j;
    } catch (e) {
      UI.toast(`메모 저장에 실패했습니다 (${e.message})`, { kind: 'error', key: 'note' });
      throw e;
    }
  }

  async function reloadNotes() {
    const j = await (await fetch('api/list_notes', { cache: 'no-store' })).json();
    notes = j.stocks || {};
    buildRows();
  }

  const dueNow = n => n && n.due && n.due <= todayIso() && n.status !== '제외';

  function noteHtml(r) {
    const n = r.note;
    const btn = `<button class="lst-btn" data-edit="${r.c}">${n ? '메모 고치기' : '메모 쓰기'}</button>`;
    if (!n) return btn;
    const line = (lab, v) => (v ? `<div><span class="muted">${lab}</span> ${U.esc(v)}</div>` : '');
    const next = n.next || n.due
      ? `<div class="${dueNow(n) ? 'lst-due' : ''}"><span class="muted">다음</span> ${U.esc(n.next || '')}${n.due ? ` <b>${md(n.due)}</b>${dueNow(n) ? ' 도래' : ''}` : ''}</div>` : '';
    return `<div class="lst-note"><span class="lst-st st-${STATUS.indexOf(n.status)}">${U.esc(n.status || '공부 전')}</span>
      ${line('왜', n.why)}${line('물어볼 것', n.ask)}${line('볼 조건', n.cond)}${next}</div>${btn}`;
  }

  function editHtml(r) {
    const n = r.note || {};
    const f = (k, lab, ph) => `<label class="lst-f"><span>${lab}</span><textarea data-f="${k}" rows="2" maxlength="600" placeholder="${ph}">${U.esc(n[k] || '')}</textarea></label>`;
    return `<tr class="lst-edit"><td colspan="6"><div class="lst-form" data-code="${r.c}">
      <div class="lst-grid">
        ${f('why', '왜 보는지', '이 종목을 공부하려는 이유')}
        ${f('ask', '회사에 물어볼 것', '탐방·콜에서 확인할 질문')}
        ${f('cond', '지금 안 본다면, 어떤 조건이면 볼지', '예: 내년 영업이익 추정 1개월 +5% 이상')}
        <div class="lst-f"><span>다음 행동 · 날짜</span>
          <input type="text" data-f="next" maxlength="600" placeholder="다음 행동" value="${U.esc(n.next || '')}">
          <input type="date" data-f="due" value="${U.esc(n.due || '')}"></div>
      </div>
      <div class="lst-bar">
        <label>상태 <select data-f="status">${STATUS.map(x => `<option${(n.status || '공부 전') === x ? ' selected' : ''}>${x}</option>`).join('')}</select></label>
        <label>티어 고정 <select data-f="tier"><option value="">자동${r.auto ? ` (지금 ${r.auto}티어)` : ' (리스트 밖)'}</option>${[1, 2, 3].map(t => `<option value="${t}"${n.tier === t ? ' selected' : ''}>${t}티어로 고정</option>`).join('')}</select></label>
        <button class="lst-btn on" data-save="${r.c}">저장</button>
        ${n.next || n.due ? `<button class="lst-btn" data-done="${r.c}" title="다음 행동을 끝낸 것으로 기록하고 비웁니다">다음 행동 끝냄</button>` : ''}
        ${r.note ? `<button class="lst-btn" data-del="${r.c}">메모 지우기</button>` : ''}
        <button class="lst-btn" data-cancel="1">닫기</button>
        ${n.hist && n.hist.length ? `<span class="muted small">끝낸 행동 ${n.hist.length}건 · 마지막 ${md(n.hist[n.hist.length - 1].d)}</span>` : ''}
      </div>
      <p class="muted small">이 메모는 이 컴퓨터에만 저장되고(볼트가 있으면 ~/Beom's Vault 종목 노트 속성이 원본, 옵시디언에서 고쳐도 같음) 공개 사이트·공개 파일에는 올라가지 않습니다. 사람이 고정한 티어가 자동 티어를 이깁니다.</p>
    </div></td></tr>`;
  }

  async function onTiersClick(e) {
    const t = e.target.closest('button');
    if (!t || !local()) return;
    const form = t.closest('.lst-form');
    try {
      if (t.dataset.edit) { editing = t.dataset.edit; flash = ''; renderBody(); return; }
      if (t.dataset.cancel) { editing = ''; renderBody(); return; }
      if (t.dataset.save) {
        const get = k => form.querySelector(`[data-f="${k}"]`).value;
        const body = { op: 'put', c: t.dataset.save, why: get('why'), ask: get('ask'), cond: get('cond'), next: get('next'), due: get('due'), status: get('status'), tier: get('tier') };
        t.disabled = true;
        await api(body);
        flash = '저장했습니다';
      } else if (t.dataset.del) {
        if (!confirm('이 종목 메모를 지울까요?')) return;
        await api({ op: 'del', c: t.dataset.del });
        flash = '지웠습니다';
      } else if (t.dataset.done) {
        const memo = prompt('한 일을 한 줄로 (비워도 됩니다)', '');
        if (memo === null) return;
        await api({ op: 'done', c: t.dataset.done, memo });
        flash = '다음 행동을 끝냈습니다';
      } else return;
      editing = '';
      await reloadNotes();
      render();
    } catch (err) {
      flash = `저장 실패: ${err.message}`;
      if (t) t.disabled = false;
      renderFilters();
    }
  }

  async function importWatch() {
    const ws = Stock.watchList();
    if (!ws.length) { flash = '담아 둔 관심종목(☆)이 없습니다'; renderFilters(); return; }
    try {
      const j = await api({ op: 'bulk', items: ws.map(w => ({ c: w.c, status: '공부 전', why: '관심종목(☆)에서 옮김' })) });
      flash = `관심종목 ${ws.length}개 중 ${j.added.length}개를 옮겼습니다 (이미 메모가 있는 종목은 그대로)`;
      await reloadNotes();
      render();
    } catch (err) {
      flash = `옮기기 실패: ${err.message}`;
      renderFilters();
    }
  }

  function renderSummary() {
    const c = SUMMARY_COUNTS();
    const mv = rows.filter(r => r.chg === 'new' || r.chg === 'up').length;
    const pins = rows.filter(r => r.pin).length;
    $('summary-head').innerHTML = `<h2>${U.dateLabel(data.date)} 공부 리스트 <span class="muted small">${rows.filter(r => r.tier).length}종목 (1티어 ${c[1] || 0} · 2티어 ${c[2] || 0} · 3티어 ${c[3] || 0} · 새로·승급 ${mv}) · 최근 ${data.window}거래일(${md(data.cutoff)}~) 신호</span></h2>
      <span class="muted small">시총 ${data.min_mc.toLocaleString('ko-KR')}억 이상</span>`;
    const b = data.bench3 || {};
    $('summary').innerHTML = `
      <div class="nh-counts">${[1, 2, 3].map(t => `<a href="#tier-${t}" class="nh-count" data-tier="${t}"><small>${TIERS[t][0]}</small><b>${c[t] || 0}</b></a>`).join('')}
        <a class="nh-count" data-moved="1" title="직전 기록일보다 새로 들어왔거나 티어가 올라간 종목"><small>새로 들어옴·승급</small><b>${mv}</b></a></div>
      <ul class="lst-rules">
        <li><b>신호 묶음</b> 숫자 = 리비전 상향·실적 상회·목표가 상향·큰 수주, 업황 = 범스 PQC·컨슈머의 계열 신호</li>
        <li><b>반영 정도</b> 시총 ${data.mc3_days}거래일 변화(같은 시장 지수 대비) ÷ 내년 영업이익 추정 3개월 변화.
          추정이 ${U.pct(data.rev_min, 0)} 넘게 오른 종목만 계산합니다. 같은 기간 코스피 ${U.pct(b.KOSPI)} · 코스닥 ${U.pct(b.KOSDAQ)}</li>
      </ul>
      <p class="note">티어는 점수를 더한 것이 아니라 티어 제목 옆 문장 규칙의 자동 초안입니다. 기업설명회 공시만 있는 종목, 경고만 있는 종목은 넣지 않습니다.${
        local() ? ` 내가 티어를 고정한 종목(${pins}개)은 <span class="badge lst-pin">고정</span> 으로 표시하고 자동 티어보다 우선합니다.` : ''}</p>`;
  }

  function chip(s) {
    const n = s.n ? ` <b>×${s.n}</b>` : '';
    const lock = s.lock ? ` · 숫자는 ${SITE[s.lock] || s.lock}에서` : '';
    return `<span class="lst-chip g-${s.g}" title="${U.esc((data.groups[s.g] || s.g) + lock)}">${U.esc(s.t)}${n} <i>${md(s.d)}</i></span>`;
  }

  // 반영 정도: 추정 3개월 · 시총 3개월(시장 대비) → 한 줄 판단
  function pricedHtml(r) {
    if (r.r3 == null && r.mc3 == null) return '<span class="muted">–</span>';
    const rel = r.rel3 != null ? r.rel3 : r.mc3;
    const relLab = r.rel3 != null ? '시장 대비 시총' : '시총';
    // 판단이 있으면 계산식 한 줄(시장 대비 시총 ÷ 추정 = 배수) + 시총 자체 변화 한 줄, 없으면 추정·시총을 줄 나눠서
    if (r.pr != null) {
      const [txt, cls] = r.pr <= 0 ? ['미반영', 'lst-v0'] : r.pr < 1 ? ['덜 반영', 'lst-v1'] : ['반영 넘음', 'lst-v2'];
      return `<span class="lst-verdict ${cls}">${txt}</span>
        <span class="lst-l">${relLab} <b class="${U.cls(rel)}">${U.pct(rel)}</b> ÷ 추정 <b class="${U.cls(r.r3)}">${U.pct(r.r3)}</b> = <b>${r.pr.toFixed(2)}</b></span>${
        r.rel3 != null ? `<span class="lst-l muted">시총 자체 ${U.pct(r.mc3)}</span>` : ''}`;
    }
    return `<span class="lst-l">추정 <b class="${U.cls(r.r3)}">${U.pct(r.r3)}</b>${r.r3 != null && r.r3 <= data.rev_min ? ` <span class="muted">(${U.pct(data.rev_min, 0)} 이하 — 판단 안 함)</span>` : ''}</span>
      <span class="lst-l">시총 <b class="${U.cls(r.mc3)}">${U.pct(r.mc3)}</b>${r.rel3 != null ? ` <span class="muted">· 시장 대비 ${U.pct(r.rel3)}</span>` : ''}</span>`;
  }

  function growthHtml(r) {
    if (r.gk == null) return '<span class="muted">컨센서스 없음</span>';
    const g = r.gk === 'turnaround' ? '<b class="up">흑자전환</b>' : r.gk === 'loss' ? '<b>적자</b>' : `<b class="${U.cls(r.g)}">${U.pct(r.g)}</b>`;
    return `POR <b>${U.mult(r.por)}</b><small>${r.fy ? `${String(r.fy).slice(2)}E ` : ''}영업이익 ${g}</small>`;
  }

  function moveBadge(r) {
    if (r.chg === 'new') return '<span class="badge nh-new">새로</span>';
    if (r.chg === 'up') return `<span class="badge nh-new">${r.was}→${r.tier}티어</span>`;
    if (r.chg === 'down') return `<span class="badge">${r.was}→${r.tier}티어</span>`;
    return '';
  }

  function pinBadge(r) {
    if (r.pin) return `<span class="badge lst-pin" title="내가 고정한 티어 — 자동 티어는 ${r.auto ? `${r.auto}티어` : '리스트 밖'}">${r.pin === r.auto ? '고정' : `고정 (자동 ${r.auto ? `${r.auto}티어` : '밖'})`}</span>`;
    if (r.out === 'ex') return '<span class="badge lst-pin">제외</span>';
    return '';
  }

  function rowHtml(r) {
    const quiet = r.quiet ? `<small class="lst-quiet">최근 ${data.window}거래일 신호 없음 — 고정이라 티어는 그대로</small>` : '';
    return `<tr ${Stock.hintAttr(r)}>
      <td class="name-cell">${Stock.link(r)} ${pinBadge(r)} ${moveBadge(r)}
        <small class="muted">${r.w ? `${U.esc(r.w)} · ` : ''}시총 ${U.eok(r.mc)}${r.ch != null ? ` · <span class="${U.cls(r.ch)}">${r.ch > 0 ? '+' : ''}${r.ch.toFixed(2)}%</span>` : ''}</small>${quiet}</td>
      <td class="lst-sig">${r.sig.map(chip).join('') || '<span class="muted">–</span>'}</td>
      <td class="lst-pr">${pricedHtml(r)}</td>
      <td class="lst-gx">${growthHtml(r)}</td>
      <td class="lst-sig">${r.warn.map(chip).join('') || '<span class="muted">–</span>'}</td>
      ${local() ? `<td class="lst-memo">${noteHtml(r)}</td>` : ''}
    </tr>${local() && editing === r.c ? editHtml(r) : ''}`;
  }

  function renderBody() {
    renderSummary();
    const list = filtered();
    const shown = [1, 2, 3].filter(t => st.tier.includes(String(t)));
    if (st.ex && local()) shown.push(0);
    const cols = local() ? 6 : 5;
    const legend = `<p class="lst-legend"><span class="muted">신호 묶음</span> ${Object.entries(data.groups).map(([g, l]) => `<span class="lst-chip g-${g}">${l}</span>`).join('')}</p>`;
    $('tiers').innerHTML = legend + shown.map(t => {
      const items = list.filter(r => r.tier === t);
      const head = TIERS[t] || ['제외·메모만 있는 종목', '상태가 제외이거나, 신호는 없는데 메모만 있는 종목'];
      return `<div class="sec-title" id="tier-${t}"><h2>${head[0]}</h2><span class="muted small">${items.length}종목 · ${SORTS[st.sort][0]} · ${head[1]}</span></div>
        <section class="card"><div class="tbl-wrap"><table class="tbl lst-tbl${local() ? ' lst-local' : ''}" data-nosort>
          <thead><tr><th>종목</th><th>신호 (최근 순)</th><th>반영 정도 (3개월)</th><th>밸류</th><th>경고</th>${local() ? '<th>내 메모</th>' : ''}</tr></thead>
          <tbody>${items.map(rowHtml).join('') || `<tr><td colspan="${cols}" class="muted empty">해당 종목 없음</td></tr>`}</tbody>
        </table></div></section>`;
    }).join('');
    renderReview();
  }

  // 사후 점검: 티어에 들어온 뒤 20·60거래일 시총 변화(같은 시장 지수 대비). 기록이 적으면 '표본 부족'
  function renderReview() {
    const v = data.review;
    const el = $('review');
    if (!v) { el.innerHTML = ''; return; }
    const span = v.first ? ` (${md(v.first)}~${md(v.last)})` : '';
    if (Math.max(0, ...v.rows.map(x => x.n || 0)) < (v.min_n || 10)) {   // 어느 줄도 표본 문턱(min_n)을 못 넘으면 표 대신 한 줄
      el.innerHTML = `<p class="lst-rv-line"><b>사후 점검</b> 기록 ${v.log_days}일째${span} · 새로 들어온 ${v.entries}건 · 첫 표본은 들어온 뒤 ${Math.min(...v.horizons)}거래일부터 — 표본 쌓이는 중</p>`;
      return;
    }
    const body = v.rows.map(x => {
      const med = x.med == null ? '–' : `<b class="${U.cls(x.med)}">${U.pct(x.med)}</b>`;
      const hit = x.hit == null ? '–' : `${(x.hit * 100).toFixed(0)}%`;
      return `<tr><td>${x.tier}티어</td><td>${x.h}거래일 뒤</td><td class="num">${x.entered}</td><td class="num"><b>${x.n}</b></td><td class="num">${x.wait}</td>
        <td class="num">${med}</td><td class="num">${hit}</td><td>${x.ok ? '' : '<span class="badge">표본 부족</span>'}</td></tr>`;
    }).join('');
    el.innerHTML = `<div class="sec-title"><h2>사후 점검 (참고용)</h2>
        <span class="muted small">티어 기록 ${v.log_days}일${span} · 새로 들어온 ${v.entries}건 · n ${v.min_n}건 미만은 표본 부족</span></div>
      <section class="card lst-rv"><div class="tbl-wrap"><table class="tbl" data-nosort>
        <thead><tr><th>티어</th><th>시점</th><th>들어옴</th><th>잰 것 n</th><th>아직 안 지남</th><th>초과수익 중앙값</th><th>시장 이긴 비율</th><th></th></tr></thead>
        <tbody>${body}</tbody></table></div>
        <p class="note">티어에 새로 들어온 날(직전 기록일과 티어가 달라진 날)부터 20·60거래일 뒤 시총이 같은 시장 지수보다 얼마나 올랐는지입니다. 초과수익 = (1 + 시총 변화) ÷ (1 + 지수 변화) − 1.
          자동 티어(규칙)만 셉니다. 기록 첫날 종목은 언제 들어왔는지 몰라 뺍니다. 기록이 며칠 안 쌓여 표본이 적은 동안은 숫자에 뜻을 두지 않습니다 — 규칙을 고칠 근거를 보려는 것이고 매매 신호가 아닙니다.</p>
      </section>`;
  }

  function renderFoot() {
    const NAMES = { high: '신고가', flow: '수급', dart: '공시', earn: '실적 발표', home: '거래대금·목표가', growth: '컨센서스',
      visits: '탐방', rebal: '정기변경', turn: '정점·빈 수급', thesis: '논지 추적', pqc: '범스 PQC', consumer: '범스 컨슈머', ipo: '범스 IPO' };
    const src = Object.entries(data.src).map(([k, v]) => `${NAMES[k] || k} ${v.asof ? md(v.asof) : '–'}`).join(' · ');
    $('foot').innerHTML = `
      <p><b>자료 기준일</b> · ${src}</p>
      <p>신호는 각 탭이 이미 만든 값을 그대로 모은 것입니다. 신고가·수급·공시·실적은 최근 ${data.window}거래일 파일을 매번 다시 읽고,
        거래대금 급증·목표가·리비전·업황은 본 날부터 ${data.window}거래일 동안 남습니다. 편입일·보호예수 해제처럼 앞으로 올 일은 그날까지 남습니다.</p>
      <p>리비전: 내년 영업이익 추정치가 1개월 전보다 ±${(data.rev_min * 100).toFixed(0)}% 넘게 바뀐 종목(FnGuide 컨센서스). 큰 수주: 매출 대비 10% 이상. 자회사·정정 공시는 뺍니다.
        POR = 시총 ÷ 내년 영업이익 추정. 투자 권유가 아닙니다.</p>`;
  }

  function render() {
    renderFilters();
    renderBody();
    renderFoot();
  }

  pg.bind($('filters'));
  U.initTheme($('theme'));
  $('summary').addEventListener('click', e => {
    const a = e.target.closest('.nh-count');
    if (!a) return;
    if (a.dataset.moved) { e.preventDefault(); pg.set({ moved: st.moved ? '' : '1', tier: '123' }); }
    else if (!st.tier.includes(a.dataset.tier)) pg.set({ tier: a.dataset.tier });
  });
  $('tiers').addEventListener('click', onTiersClick);
  $('filters').addEventListener('click', e => { if (e.target.closest('[data-import]')) importWatch(); });
  // 요약 박스는 기본 접힘 (티어 수는 제목 줄에). 펼친 상태는 기억
  try { $('summary-box').open = localStorage.getItem('lsSumOpen') === '1'; } catch (e) {}
  $('summary-box').addEventListener('toggle', () => { try { localStorage.setItem('lsSumOpen', $('summary-box').open ? '1' : ''); } catch (e) {} });

  (async () => {
    try {
      data = await U.json('data/list.json');
    } catch (e) {
      $('msg').textContent = `리스트를 불러오지 못했습니다. (${e.message})`;
      return;
    }
    // 로컬 serve.py 에만 있는 저장 주소. 공개 사이트(정적 호스팅)에서는 없어서 입력 칸이 안 보인다
    try {
      const r = await fetch('api/list_notes', { cache: 'no-store' });
      if (r.ok && (r.headers.get('content-type') || '').includes('json')) {
        const j = await r.json();
        if (j && typeof j.stocks === 'object') notes = j.stocks;
      }
    } catch (e) { notes = null; }
    buildRows();
    $('msg').hidden = true;
    render();
  })();
})();
