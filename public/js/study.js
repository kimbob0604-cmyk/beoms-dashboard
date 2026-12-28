// Beom's Study: 리포트·책을 그림·표 단위 카드로 분해해 쌓는 공부 화면
// 데이터: data/study/index.json(트리·문서·색인) + data/study/docs/{doc}.json(카드)  ← build_study.py
// 주소(쿼리): ?n=노드경로[&c=문서:주제:카드]  ?e=색인키  ?d=문서id  ?q=검색어  (없으면 첫 화면)
// 해시(#종목코드)는 종목 상세 패널(stock.js)이 쓰므로 비워 둔다.
(() => {
  const $ = id => document.getElementById(id);
  const esc = U.esc;
  // Study 는 대시보드와 다른 사이트(beoms-study)로 배포된다. 그 사이트에서는 종목 패널·반도체·바이오 탭 링크를 대시보드 주소로 보낸다.
  const DASH = /\.github\.io$/.test(location.hostname) && !location.pathname.startsWith('/beoms-dashboard') ? 'https://kimbob0604-cmyk.github.io/beoms-dashboard/' : '';
  const ext = DASH ? ' target="_blank" rel="noopener"' : '';
  const dl = document.getElementById('dash-link');
  if (dl && DASH) { dl.href = DASH; dl.target = '_blank'; }
  // 숫자 강조: 단위가 붙은 숫자만 (PD-(L)1 의 1, CTLA-4 의 4 같은 이름 속 숫자는 그대로)
  const UNIT = '(?:%p|%|억 달러|십억 달러|백만 달러|억|조|달러|개월|년|배|명|쪽|개)';
  const NUM_RE = new RegExp(`(?<![\\w\\-–()./&#])([+\\-−]?\\d[\\d,]*(?:\\.\\d+)?)(\\s?${UNIT})`, 'g');
  const num = s => esc(s).replace(NUM_RE, (m, n, u) => `<b class="n">${n}${u}</b>`);
  let IX = null;
  const CALC = {};   // 계산 카드 정의 (카드 id → 카드)

  // 계산 카드: 입력값으로 결과를 다시 계산하고, 식에 실제 숫자를 넣어 보여 준다
  const calcNum = (x, d) => Number.isFinite(x) ? x.toLocaleString('ko-KR', { minimumFractionDigits: d, maximumFractionDigits: d }) : '—';
  function calcRun(box) {
    const c = CALC[box.id.slice(2)];
    if (!c) return;
    const v = {};
    box.querySelectorAll('input[data-k]').forEach(i => { v[i.dataset.k] = parseFloat(i.value); });
    c.out.forEach((o, i) => {
      const ks = Object.keys(v);
      let r;
      try { r = Function(...ks, `return (${o.f});`)(...ks.map(k => v[k])); } catch (err) { r = NaN; }
      const show = (o.show || '').replace(/\{(\w+)\}/g, (m, k) => k in v ? calcNum(v[k], Number.isInteger(v[k]) ? 0 : (Math.abs(v[k]) < 10 ? 2 : 1)) : m);
      if (o.k) v[o.k] = r;
      box.querySelector(`.cc-f[data-i="${i}"]`).textContent = show;
      box.querySelector(`.cc-v[data-i="${i}"]`).textContent = `${calcNum(r, o.d ?? 1)}${o.unit ? ' ' + o.unit : ''}`;
    });
  }
  document.addEventListener('input', e => { const b = e.target.closest && e.target.closest('.sd-calc'); if (b) calcRun(b); });
  const DOCS = {};
  const KIND_LABEL = { c: '개념', d: '약물', co: '기업', tr: '임상', ind: '적응증', n: '국가' };

  // 공개 사이트에서는 데이터·그림이 암호로 잠겨 있다(data/study/lock.json, study_crypt.py).
  // 암호를 한 번 넣으면 열쇠를 이 기기(localStorage)에 기억하고, 파일은 <경로>.enc 를 받아 브라우저 안에서 푼다.
  const ENC = { on: false, key: null, urls: {} };
  const b64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
  async function unseal(path) {
    const r = await fetch(`${path}.enc`);
    if (!r.ok) throw new Error(`${path} ${r.status}`);
    const b = new Uint8Array(await r.arrayBuffer());
    return crypto.subtle.decrypt({ name: 'AES-GCM', iv: b.slice(0, 12) }, ENC.key, b.slice(12));
  }
  const sjson = async path => ENC.on ? JSON.parse(new TextDecoder().decode(await unseal(path))) : U.json(path);
  async function keyOk(key, lock) {
    try { const c = b64(lock.check); await crypto.subtle.decrypt({ name: 'AES-GCM', iv: c.slice(0, 12) }, key, c.slice(12)); return true; } catch (e) { return false; }
  }
  async function unlock() {
    let lock;
    try { const r = await fetch('data/study/lock.json', { cache: 'no-cache' }); if (!r.ok) return; lock = await r.json(); } catch (e) { return; }
    ENC.on = true;
    const saved = localStorage.getItem('study_key');
    if (saved) {
      const k = await crypto.subtle.importKey('raw', b64(saved), 'AES-GCM', false, ['decrypt']);
      if (await keyOk(k, lock)) { ENC.key = k; return; }
      localStorage.removeItem('study_key');
    }
    $('body').innerHTML = `<section class="card col sd-lock"><h3>암호를 넣어 주세요</h3>
      <p class="muted small">Study는 책·리포트 원문 그림이 들어 있어 암호로 잠가 두었습니다. 한 번 풀면 이 기기에서는 다시 묻지 않습니다.</p>
      <form id="sd-unlock"><input type="password" id="sd-pw" autocomplete="current-password" placeholder="암호"><button type="submit">열기</button><span id="sd-pwmsg" class="small"></span></form></section>`;
    $('sd-pw').focus();
    await new Promise(done => {
      $('sd-unlock').addEventListener('submit', async e => {
        e.preventDefault();
        $('sd-pwmsg').textContent = '확인 중…';
        const base = await crypto.subtle.importKey('raw', new TextEncoder().encode($('sd-pw').value), 'PBKDF2', false, ['deriveKey']);
        const k = await crypto.subtle.deriveKey({ name: 'PBKDF2', hash: 'SHA-256', salt: b64(lock.salt), iterations: lock.iter }, base,
          { name: 'AES-GCM', length: 256 }, true, ['decrypt']);
        if (!(await keyOk(k, lock))) { $('sd-pwmsg').textContent = '암호가 맞지 않습니다'; return; }
        const raw = new Uint8Array(await crypto.subtle.exportKey('raw', k));
        localStorage.setItem('study_key', btoa(String.fromCharCode(...raw)));
        ENC.key = k;
        done();
      });
    });
  }
  // 잠긴 그림: 화면에 들어오는 <img src="data/study/…"> 를 가까워질 때 풀어 blob 주소로 바꾼다
  const IMG_IO = 'IntersectionObserver' in window ? new IntersectionObserver(es => es.forEach(e => {
    if (e.isIntersecting) { IMG_IO.unobserve(e.target); showImg(e.target); }
  }), { rootMargin: '800px 0px' }) : null;
  // 이름이 .png 여도 배포본 내용은 무손실 WebP 일 수 있어(study_crypt.py) 파일 앞머리로 형식을 정한다
  function imgType(buf) {
    const h = new Uint8Array(buf, 0, Math.min(12, buf.byteLength));
    if (h[0] === 0x52 && h[1] === 0x49 && h[8] === 0x57 && h[9] === 0x45) return 'image/webp';
    return h[0] === 0x89 ? 'image/png' : 'image/jpeg';
  }
  async function showImg(img) {
    const p = img.dataset.enc;
    try {
      ENC.urls[p] = ENC.urls[p] || unseal(p).then(buf => URL.createObjectURL(new Blob([buf], { type: imgType(buf) })));
      img.src = await ENC.urls[p];
    } catch (e) { img.alt = `그림을 풀지 못했습니다 (${img.alt})`; }
  }
  function lockImg(img) {
    const src = img.getAttribute('src');
    if (!src || !src.startsWith('data/study/')) return;
    img.dataset.enc = src;
    img.removeAttribute('src');
    if (IMG_IO) IMG_IO.observe(img); else showImg(img);
  }
  function watchImages() {
    new MutationObserver(ms => ms.forEach(m => {
      if (m.type === 'attributes') return lockImg(m.target);
      m.addedNodes.forEach(n => { if (n.nodeType !== 1) return; if (n.tagName === 'IMG') lockImg(n); n.querySelectorAll?.('img').forEach(lockImg); });
    })).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['src'] });
  }
  let DAILY;

  const getDoc = async id => DOCS[id] || (DOCS[id] = await sjson(`data/study/docs/${id}.json`));
  const route = () => Object.fromEntries(new URLSearchParams(location.search));
  const nodeHref = (path, card) => `?n=${encodeURIComponent(path)}${card ? `&c=${card}` : ''}`;

  // 트리 노드 찾기
  const nodeMap = {};
  const index = (ns, trail = []) => ns.forEach(n => { nodeMap[n.path] = { ...n, trail: [...trail, n] }; index(n.children, [...trail, n]); });

  // ---------- 왼쪽 트리 ----------
  function drawTree(cur = '') {
    const li = n => {
      const open = cur === n.path || cur.startsWith(n.path + '/');
      const empty = !n.count;
      const kids = n.children.length ? `<ul${open || n.path.split('/').length < 2 ? '' : ' hidden'}>${n.children.map(li).join('')}</ul>` : '';
      return `<li class="${open ? 'open' : ''}${cur === n.path ? ' on' : ''}${empty ? ' sd-empty' : ''}">
        <a href="${nodeHref(n.path)}">${esc(n.name)}${n.count ? `<small>${n.count}</small>` : ''}</a>${kids}</li>`;
    };
    $('tree').innerHTML = `<ul class="sd-tree">${IX.tree.map(li).join('')}</ul>`;
  }

  // ---------- 조각 ----------
  const chip = (k, add) => {
    const e = IX.entities[k];
    if (!e) return '';
    return `<a class="sd-chip k-${e.kind}${add ? ' add' : ''}" href="?e=${encodeURIComponent(k)}" title="${esc(KIND_LABEL[e.kind])}${e.en ? ' · ' + esc(e.en) : ''}">${esc(e.name)}</a>`;
  };
  // 반도체 탭 칸으로 가는 링크 (semi.html?cell=칸)
  const semiLinks = cells => cells?.length ? `<p class="sd-links sd-semi">반도체 탭: ${cells.map(x => `<a${ext} href="${DASH}semi.html?cell=${encodeURIComponent(x.id)}">${esc(x.name)}</a>`).join(' · ')}</p>` : '';
  const chips = (c) => {
    const a = (c.tags || []).map(k => chip(k)).join('');
    const b = (c.addTags || []).map(k => chip(k, true)).join('');
    return (a || b ? `<div class="sd-chips">${a}${b}</div>` : '') + semiLinks(c.semi_cells);
  };
  // 리포트 표지 발간일 → YY.MM.DD (월만 있으면 YY.MM). study/reports.json → build_study.py
  const ymd = s => s ? String(s).slice(2).replace(/-/g, '.') : '';
  const reportsOf = d => (IX && IX.docs[d.id] && IX.docs[d.id].reports) || [];
  const dateSpan = d => {
    const ds = reportsOf(d).map(r => r.date).filter(Boolean).sort();
    if (!ds.length) return ymd(d.source.date);
    return ds[0] === ds[ds.length - 1] ? ymd(ds[0]) : `${ymd(ds[0])}~${ymd(ds[ds.length - 1])}`;
  };
  // 증권사 배지: 이름 → 짧은 글자·대표색 근사. 로고 이미지가 아니라 글자 배지라서 새 증권사가 늘어도 이름만 추가하면 된다
  const BK = {
    '하나': ['하나', '#008485'], '미래에셋': ['미래', '#F58220'], 'NH': ['NH', '#1D6FB8'], '교보': ['교보', '#1B4F9C'], '키움': ['키움', '#E5005B'],
    'KB': ['KB', '#F2B700', '#2b2b2b'], '메리츠': ['메리', '#E8501B'], 'LS': ['LS', '#D31A2B'], 'iM': ['iM', '#00A99D'], 'DS': ['DS', '#1A4B8F'],
    '신한': ['신한', '#0046FF'], '삼성': ['삼성', '#1428A0'], '상상인': ['상상', '#D81E2C'], '현대차': ['현차', '#002C5F'], 'IBK': ['IBK', '#0072BC'],
    '유진': ['유진', '#00964A'], '한투': ['한투', '#D6006D'], 'BNK': ['BNK', '#D4002A'], '유안타': ['유안', '#6B3A12'], '대신': ['대신', '#00539F'],
    '흥국': ['흥국', '#C8102E'], '다올': ['다올', '#0098C8'], 'DB': ['DB', '#00A055'],
  };
  const BK_ALIAS = { '한국투자': '한투', '한국투자증권': '한투', '현대차증권': '현대차', '하나증권': '하나', '유안타증권': '유안타', '다올투자증권': '다올', '대신증권': '대신' };
  const bkKey = n => { const t = String(n || '').trim(); return BK_ALIAS[t] || (BK[t] ? t : null) || (BK[t.replace(/(투자)?증권$/, '')] ? t.replace(/(투자)?증권$/, '') : null); };
  const bkBadge = n => { const k = bkKey(n); if (!k) return ''; const [t, bg, fg] = BK[k]; return `<span class="bk-logo" style="--bk:${bg};${fg ? `--bkf:${fg}` : ''}" title="${esc(k)}">${t}</span>`; };
  const BK_RE = new RegExp(`(?<![A-Za-z가-힣])(${[...Object.keys(BK), ...Object.keys(BK_ALIAS)].sort((a, b) => b.length - a.length).join('|')})(?![A-Za-z]|[가-힣](?<!증권|투자|금융))`, 'g');
  const bkRow = text => { const ks = [...new Set([...String(text || '').matchAll(BK_RE)].map(m => m[1]))]; return ks.length ? `<span class="bk-row">${ks.slice(0, 7).map(bkBadge).join('')}${ks.length > 7 ? `<small class="muted">+${ks.length - 7}</small>` : ''}</span>` : ''; };
  const srcLine = d => d.source.kind === 'multi' ? `${bkRow(d.source.houses)}리포트 ${d.source.n}건 종합 (${esc(d.source.houses || '')}) · ${esc(dateSpan(d))}` : d.source.kind === 'book' ? `${esc(d.source.author)} 지음 · 책` : `${bkBadge(d.source.broker)}${esc(d.source.broker)} ${esc(d.source.author || '')} · ${esc(dateSpan(d))}`;
  const reportList = d => {
    const rs = reportsOf(d);
    if (!rs.length) return '';
    return `<section class="card col"><h3>리포트 ${rs.length}건 <small class="muted">표지 발간일 순</small></h3><ul class="sd-reps">${rs.map(r =>
      `<li><b class="sd-date">${esc(ymd(r.date))}</b> <span>${bkBadge(r.house)}${FLOW_IX[d.sector] ? `<a href="?r=${encodeURIComponent(r.key)}">${esc(r.house)}</a>` : esc(r.house)}${r.analyst ? ' ' + esc(r.analyst) : ''}</span> <span class="muted">${esc(r.title)}</span></li>`).join('')}</ul></section>`;
  };
  const figLabel = f => `${f.part || f.date ? '[' + esc([f.part, ymd(f.date)].filter(Boolean).join(' · ')) + '] ' : ''}${f.no === '' ? '' : /^[^\d]/.test(f.no) ? `&lt;${esc(f.no)}&gt; ` : `&lt;${f.kind === 'fig' ? '그림' : '표'}${/-/.test(f.no) ? ' ' : ''}${f.no}&gt; `}${esc(f.title)}`;

  function tableHtml(rows) {
    if (!rows || !rows.length) return '';
    // 첫 줄을 머리로, 빈 머리칸은 앞 칸 이름을 잇는다
    const [head, ...body] = rows;
    return `<div class="sd-tblwrap"><table class="sd-tbl"><thead><tr>${head.map(h => `<th>${esc(h)}</th>`).join('')}</tr></thead>
      <tbody>${body.map(r => `<tr>${r.map(c => `<td>${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
  }

  // 원문 밖 내용 표시: 책이면 '책 외', 리포트면 '리포트 외'
  const outside = doc => doc?.source?.kind === 'book' ? '책 외' : '리포트 외';

  function cardHtml(doc, ti, ci, c) {
    const id = `${doc.id}:${ti}:${ci}`;
    const add = c.add ? `<p class="sd-add"><span>${outside(doc)}</span>${num(c.add)}</p>` : '';
    const page = c.p != null ? `<span class="sd-p">${c.src ? esc(c.src) + ' ' : (c.fig && c.fig.part ? esc(c.fig.part) + ' ' : '')}p.${c.p}</span>` : (c.src ? `<span class="sd-p">${esc(c.src)}</span>` : '');
    if (c.t === 'sec') {
      return `<div class="sd-card sd-sec" id="c-${id}"><h3>${esc(c.h)} ${page}</h3>
        <ul>${c.body.map(b => `<li>${num(b)}</li>`).join('')}</ul>${add}${chips(c)}</div>`;
    }
    if (c.t === 'calc') {   // 가정을 바꾸면 다시 계산되는 계산 카드
      CALC[id] = c;
      return `<div class="sd-card sd-calc" id="c-${id}"><h3>${esc(c.h)} <span class="sd-badge">계산 · 가정 조절</span></h3>
        ${c.body ? `<p class="sd-diatxt">${num(c.body)}</p>` : ''}
        <div class="cc-in">${c.inputs.map(x => `<label><span>${esc(x.label)}</span><input type="number" data-k="${esc(x.k)}" value="${x.v}" step="${x.step || 'any'}"><small>${esc(x.unit || '')}</small>${x.note ? `<em>${esc(x.note)}</em>` : ''}</label>`).join('')}</div>
        <table class="cc-out"><tbody>${c.out.map((o, i) => `<tr class="${o.hi ? 'hi' : ''}"><th>${esc(o.label)}</th><td class="cc-f" data-i="${i}"></td><td class="cc-v" data-i="${i}"></td></tr>`).join('')}</tbody></table>
        ${add}${chips(c)}</div>`;
    }
    if (c.t === 'dia') {   // 직접 그린 설명 그림 (study/diagrams/*.svg)
      return `<div class="sd-card sd-dia" id="c-${id}"><h3>${esc(c.h)} <span class="sd-badge">설명 그림 · 직접 그림</span></h3>
        <div class="dg">${c.svg || ''}</div>
        ${c.body ? `<p class="sd-diatxt">${num(c.body)}</p>` : ''}${add}${chips(c)}</div>`;
    }
    if (c.t === 'chart') {   // 원본 그림 없이 재구성만 있는 카드 (여러 그림을 모은 계산 등)
      return `<div class="sd-card sd-fig sd-kchart" id="c-${id}">
        <div class="sd-vis">${SChart.html(c.chart)}</div>
        <div class="sd-txt"><h3>${esc(c.h)} <span class="sd-badge">재구성</span></h3>
          ${c.body ? `<p>${num(c.body)}</p>` : ''}${add}${chips(c)}</div></div>`;
    }
    if (c.t === 'seq') return seqHtml(doc, id, c, add);
    if (c.tech && c.fig?.hd) return techHtml(doc, id, c, add, page);
    if (c.t === 'ext' && c.m) return techHtml(doc, id, c, add, page);
    const f = c.fig;
    const rows = f.rows ? `<details class="sd-data"><summary>원문 표 데이터 (원문에서 읽은 값, 셀 병합은 풀림)</summary>${tableHtml(f.rows)}</details>` : '';
    const img = `<div class="sd-img"><img src="${esc(f.img)}" alt="${esc(f.title)}" loading="lazy" width="${f.w}" height="${f.h}" data-cap="${esc(f.title)}"></div>`;
    // 재구성 차트가 있으면 기본으로 보여 주고, 원본은 탭으로
    const vis = c.chart ? `<div class="sd-vis">
        <div class="sd-tabs" role="tablist"><button type="button" class="on" data-v="chart">재구성</button><button type="button" data-v="orig">원본 ${f.kind === 'fig' ? '그림' : '표'}</button></div>
        <div class="sd-pane" data-p="chart">${SChart.html(c.chart)}</div>
        <div class="sd-pane" data-p="orig" hidden>${img}</div></div>` : img;
    return `<div class="sd-card sd-fig sd-k${f.kind}${c.chart ? ' has-chart' : ''}" id="c-${id}">
      ${vis}
      <div class="sd-txt">
        <h3>${figLabel(f)} ${page}</h3>
        ${f.source ? `<p class="sd-src">${esc(f.source)}</p>` : ''}
        ${c.what ? `<p><b class="sd-lab">무엇</b>${num(c.what)}</p>` : ''}
        ${c.how ? `<p><b class="sd-lab">읽는 법</b>${num(c.how)}</p>` : ''}
        ${c.nums?.length ? `<div class="sd-nums"><b class="sd-lab">핵심 숫자</b><ul>${c.nums.map(n => `<li>${num(n)}</li>`).join('')}</ul></div>` : ''}
        ${c.so ? `<p class="sd-so"><b class="sd-lab">그래서</b>${num(c.so)}</p>` : ''}
        ${add}${chips(c)}
      </div>
      ${rows}
    </div>`;
  }

  // 실제 기전 그림 해설: 정리본 이미지 위 번호 + 번호별 설명 + 작동 순서 + 심화(리포트 외 보충)
  // 공개 이미지 출처 줄: 저작자 · 라이선스 · 원문 링크 (HTML 이 섞인 메타데이터는 글자만)
  const plain = s => String(s || '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
  const credit = m => `출처: <a href="${/^https?:/i.test(m.page) ? esc(m.page) : '#'}" target="_blank" rel="noopener">${esc(m.source)}</a>${m.author ? ' · ' + esc(plain(m.author)) : ''} · ${m.license_url ? `<a href="${/^https?:/i.test(m.license_url) ? esc(m.license_url) : '#'}" target="_blank" rel="noopener">${esc(m.license)}</a>` : esc(m.license)}${m.mods ? ' · ' + esc(m.mods) : ''}`;

  function techHtml(doc, id, c, add, page) {
    const ext = c.t === 'ext';
    const f = ext ? { hd: c.m.img, hd_w: c.m.w, hd_h: c.m.h, title: c.h } : c.fig, x = c.tech;
    const dots = x.spots.map(s => `<button type="button" class="tx-dot" style="left:${s.x}%;top:${s.y}%" data-n="${s.n}" aria-label="${s.n}. ${esc(s.ko)}">${s.n}</button>`).join('');
    // 번호 위치(%)는 이미지 기준 → 이미지만 감싼 상자에 올린다. 세로로 긴 그림은 높이 560px 안으로
    const maxw = Math.round(560 * f.hd_w / f.hd_h);
    const img = `<div class="tx-img"><div class="tx-in" style="max-width:min(100%, ${maxw}px)"><img src="${esc(f.hd)}" alt="${esc(f.title)}" width="${f.hd_w}" height="${f.hd_h}" data-cap="${esc(f.title)}" loading="lazy">${dots}</div></div>`;
    const orig = f.raw   // 책 사진: 정리 전 사진을 보여 줘야 비교가 된다
      ? `<div class="sd-img"><img src="${esc(f.raw)}" alt="${esc(f.title)}" loading="lazy" width="${f.raw_w}" height="${f.raw_h}" data-cap="${esc(f.title)}"></div>`
      : `<div class="sd-img"><img src="${esc(f.img)}" alt="${esc(f.title)}" loading="lazy" width="${f.w}" height="${f.h}" data-cap="${esc(f.title)}"></div>`;
    const tabs = [['tech', ext ? '해설 사진' : '해설 그림'], ...(c.chart ? [['chart', '재구성']] : []), ...(ext ? [] : [['orig', doc?.source?.kind === 'book' ? '원본 (책 지면)' : '원본 (리포트 지면)']])];
    const panes = { tech: img, chart: c.chart ? SChart.html(c.chart) : '', orig };
    const vis = `<div class="sd-vis"><div class="sd-tabs"${tabs.length < 2 ? ' hidden' : ''}>${tabs.map(([k, l], i) => `<button type="button" class="${i ? '' : 'on'}" data-v="${k}">${l}</button>`).join('')}</div>
      ${tabs.map(([k], i) => `<div class="sd-pane" data-p="${k}"${i ? ' hidden' : ''}>${panes[k]}</div>`).join('')}</div>`;
    const list = `<ol class="tx-spots">${x.spots.map(s => `<li data-n="${s.n}"><span class="tx-n">${s.n}</span><div><b>${esc(s.ko)}</b> <small class="muted">${esc(s.en)}</small><p>${num(s.text)}</p></div></li>`).join('')}</ol>`;
    const steps = x.steps?.length ? `<div class="tx-steps"><h4>작동 순서</h4><ol>${x.steps.map(s => `<li><b>${esc(s.h)}</b><p>${num(s.body)}</p></li>`).join('')}</ol></div>` : '';
    const deep = x.deep?.length ? `<div class="tx-deep"><h4>더 깊이 <span class="sd-addtag">보충 설명 · ${outside(doc)}</span></h4>${x.deep.map(s => `<details open><summary>${esc(s.h)}</summary><p>${num(s.body)}</p></details>`).join('')}</div>` : '';
    return `<div class="sd-card sd-tech" id="c-${id}">
      <h3>${ext ? esc(c.h) : figLabel(f)} ${page} <span class="sd-badge">${ext ? `공개 이미지 · ${outside(doc)}` : '기술 해설'}</span></h3>
      <p class="tx-title">${esc(x.title)}</p>
      ${ext ? `<p class="sd-src">${credit(c.m)}</p>`
        : f.scan ? '<p class="sd-src">해설 그림은 책 사진에서 잘라 종이색을 흰색으로 맞추고 선명하게 한 것</p>' : f.source ? `<p class="sd-src">${esc(f.source)} · 해설 그림은 원본 이미지를 꺼내 여백을 자르고 2배로 키운 것</p>` : ''}
      <div class="tx-top">${vis}${list}</div>
      ${steps}${deep}
      ${c.body ? `<p class="sd-diatxt">${num(c.body)}</p>` : ''}
      <div class="tx-notes">
        ${c.what ? `<p><b class="sd-lab">무엇</b>${num(c.what)}</p>` : ''}
        ${c.how ? `<p><b class="sd-lab">읽는 법</b>${num(c.how)}</p>` : ''}
        ${c.nums?.length ? `<div class="sd-nums"><b class="sd-lab">핵심 숫자</b><ul>${c.nums.map(n => `<li>${num(n)}</li>`).join('')}</ul></div>` : ''}
        ${c.so ? `<p class="sd-so"><b class="sd-lab">그래서</b>${num(c.so)}</p>` : ''}
        ${add}${chips(c)}
      </div>
    </div>`;
  }

  // 단계 넘기기: 그림 여러 장을 ◀ ▶ 로 넘기며 단계마다 바뀐 점을 읽는다 (예: 도핑, 포토 8단계, 공정 17컷)
  function seqHtml(doc, id, c, add) {
    const n = c.steps.length;
    const panes = c.steps.map((st, i) => {
      const f = st.fig, src = f.hd || f.img, w = f.hd ? f.hd_w : f.w, h = f.hd ? f.hd_h : f.h;
      const maxw = Math.round(440 * w / h);
      const dots = (st.spots || []).map(sp => `<span class="tx-dot sq-dot" style="left:${sp.x}%;top:${sp.y}%" title="${esc(sp.ko || '')}">${sp.n}</span>`).join('');
      const spots = st.spots?.length ? `<ol class="sq-spots">${st.spots.map(sp => `<li><span class="tx-n">${sp.n}</span><b>${esc(sp.ko)}</b> ${num(sp.text || '')}</li>`).join('')}</ol>` : '';
      return `<div class="sq-pane" data-i="${i}"${i ? ' hidden' : ''}>
        <div class="tx-img"><div class="tx-in" style="max-width:min(100%, ${maxw}px)"><img src="${esc(src)}" alt="${esc(f.title)}" width="${w}" height="${h}" data-cap="${esc(f.title)}"${i ? '' : ' loading="lazy"'}>${dots}</div></div>
        <div class="sq-txt"><p class="sq-h"><span class="sq-no">${i + 1}</span>${esc(st.h)}</p>${st.body ? `<p>${num(st.body)}</p>` : ''}${spots}
          <p class="sd-src">${figLabel(f)} · p.${f.page}</p></div></div>`;
    }).join('');
    const pips = c.steps.map((st, i) => `<button type="button" class="sq-pip${i ? '' : ' on'}" data-i="${i}" title="${esc(st.h)}">${i + 1}</button>`).join('');
    return `<div class="sd-card sd-seq" id="c-${id}" data-i="0" data-n="${n}">
      <h3>${esc(c.h)} <span class="sd-badge">단계 넘기기 · ${n}단계</span></h3>
      ${c.body ? `<p class="sd-diatxt">${num(c.body)}</p>` : ''}
      <div class="sq-nav"><button type="button" class="sq-prev" aria-label="이전 단계" disabled>◀</button><div class="sq-pips">${pips}</div><button type="button" class="sq-next" aria-label="다음 단계">▶</button></div>
      ${panes}
      ${c.so ? `<p class="sd-so"><b class="sd-lab">그래서</b>${num(c.so)}</p>` : ''}
      ${add}${chips(c)}
    </div>`;
  }

  function topicHtml(doc, ti, an) {
    const t = doc.topics[ti];
    if (an) {   // 애널리스트 필터: 그 사람 카드만 (요약·용어는 여러 하우스를 합친 것이라 뺀다)
      const keep = t.cards.map((c, ci) => [c, ci]).filter(([c]) => (c.an || []).includes(an));
      if (!keep.length) return '';
      return `<article class="sd-topic" id="t-${doc.id}-${ti}"><header class="sd-thead"><h2>${esc(t.title)}</h2>
        <p class="muted small"><a href="?d=${encodeURIComponent(doc.id)}">${esc(doc.title)}</a> · ${esc(an)} 카드 ${keep.length}/${t.cards.length}개</p></header>
        <div class="sd-cards">${keep.map(([c, ci]) => cardHtml(doc, ti, ci, c)).join('')}</div></article>`;
    }
    const s = t.summary || {};
    // 이 주제에 나온 개념 → 용어 상자
    const concepts = [...new Set(t.cards.flatMap(c => c.tags || []).filter(k => k.startsWith('c:')))];
    const terms = concepts.length ? `<details class="sd-terms"><summary>이 주제의 용어 ${concepts.length}개</summary><dl>${concepts.map(k => {
      const e = IX.entities[k];
      return `<dt><a href="?e=${encodeURIComponent(k)}">${esc(e.name)}</a>${e.en ? ` <small class="muted">${esc(e.en)}</small>` : ''}</dt><dd>${num(e.desc)}</dd>`;
    }).join('')}</dl></details>` : '';
    const nf = t.cards.filter(c => c.t !== 'sec').length;
    return `<article class="sd-topic" id="t-${doc.id}-${ti}">
      <header class="sd-thead">
        <h2>${esc(t.title)}</h2>
        <p class="muted small"><a href="?d=${encodeURIComponent(doc.id)}">${esc(doc.title)}</a> · ${srcLine(doc)}${t.pages ? ` · p.${t.pages[0]}~${t.pages[1]}` : ''} · 카드 ${t.cards.length}개(그림·표 ${nf})</p>
      </header>
      ${s.points ? `<div class="sd-sum card"><h3>요약</h3><ul>${s.points.map(p => `<li>${num(p)}</li>`).join('')}</ul>
        ${s.why ? `<p><b class="sd-lab">왜 중요한가</b>${num(s.why)}</p>` : ''}
        ${s.invest ? `<p><b class="sd-lab">투자 관점</b>${num(s.invest)}</p>` : ''}</div>` : ''}
      ${terms}
      <div class="sd-cards">${t.cards.map((c, ci) => cardHtml(doc, ti, ci, c)).join('')}</div>
    </article>`;
  }

  // ---------- 화면들 ----------
  function crumbs(path) {
    const n = nodeMap[path];
    return `<nav class="sd-crumb"><a href="?">Study</a>${n.trail.map(x => ` › <a href="${nodeHref(x.path)}">${esc(x.name)}</a>`).join('')}</nav>`;
  }

  const homeTabs = on => `<nav class="fl-tabs"><a class="${on === 'sector' ? 'on' : ''}" href="?">섹터별</a><a class="${on === 'daily' ? 'on' : ''}" href="?v=daily">날짜별</a></nav>`;
  // 받은 날짜별 (data/study/daily.json ← build_study_daily.py)
  async function showDaily() {
    DAILY = DAILY || await sjson('data/study/daily.json');
    const item = x => {
      const link = x.report ? `<a href="?r=${encodeURIComponent(x.report)}">리포트 정리 →</a>` : x.doc ? `<a href="?d=${encodeURIComponent(x.doc)}">섹터 문서 →</a>` : '';
      return `<div class="dy-r"><div>${x.sector ? `<a class="sd-chip" href="?n=${encodeURIComponent(x.sector)}">${esc(x.sector_name)}</a>` : `<span class="sd-chip">${esc(x.sector_name)}</span>`}</div>
        <div><p>${bkBadge(x.house)}<b>${esc(x.house)}</b> ${esc(x.analyst)} 「${esc(x.title)}」${x.state === 'wait' ? ' <small class="muted">정리 전</small>' : x.state === 'skip' ? ' <small class="muted">정리 제외</small>' : ''}</p>
        ${x.brief ? `<p>${num(x.brief)}</p>` : ''}<p class="small muted">${esc(x.call)}${x.call && link ? ' · ' : ''}${link}</p></div></div>`;
    };
    const day = d => `<section class="card col"><h3>${+d.date.slice(5, 7)}/${+d.date.slice(8)} (${'일월화수목금토'[new Date(d.date).getUTCDay()]}) <small class="muted">${d.items.length}건</small></h3>${d.items.map(item).join('')}</section>`;
    $('body').innerHTML = `<div class="page-head"><h1>Beom's Study</h1><p>텔레그램에서 받은 날짜 순서입니다. 최신 날짜가 위에 있습니다.</p></div>
      ${homeTabs('daily')}${DAILY.days.map(day).join('')}`;
    window.scrollTo(0, 0);
  }

  async function showHome() {
    const docs = Object.values(IX.docs);
    const sectors = IX.tree.map(s => `<a class="sd-sector card" href="${nodeHref(s.path)}">
        <h3>${esc(s.name)}</h3><p class="big">${s.count}<small> 주제</small>${FLOW_IX[s.id] ? ` · ${FLOW_IX[s.id].n}<small> 리포트 흐름</small>` : ''}</p>
        <p class="muted small">${s.count ? s.children.map(c => esc(c.name)).join(' · ') : esc(s.desc || '자료가 들어오면 채웁니다')}</p></a>`).join('');
    const kinds = Object.entries(KIND_LABEL).map(([k, l]) => {
      const n = Object.values(IX.entities).filter(e => e.kind === k).length;
      return `<span class="sd-chip k-${k}">${l} ${n}</span>`;
    }).join('');
    $('body').innerHTML = `<div class="page-head"><h1>Beom's Study</h1><p>리포트·책을 그림·표 한 장씩 카드로 풀어 쌓습니다. 왼쪽은 주제 기준 분류이고, 칩(개념·약물·기업·임상·적응증)을 누르면 모든 문서에서 그 항목이 나온 카드가 모입니다.</p></div>
      ${homeTabs('sector')}<div class="sd-sectors">${sectors}</div>
      <section class="card col sd-docs"><h3>문서</h3>${docs.map(d => `<a class="sd-doc" href="?d=${encodeURIComponent(d.id)}">
        <b>${esc(d.title)}</b><span class="muted small">${srcLine(d)} · ${d.source.pages}쪽</span>
        <span class="sd-prog"><i style="width:${(100 * d.nfig_done / Math.max(d.nfig_total, 1)).toFixed(1)}%"></i></span>
        <span class="small">그림·표 ${d.nfig_done}/${d.nfig_total} 카드화 · 카드 ${d.ncards}개${d.source.kind === 'multi' ? '' : ` · 작성 p.${d.done[0]}~${d.done[1]}`}</span></a>`).join('')}</section>
      <section class="card col"><h3>색인</h3><div class="sd-chips">${kinds}</div>
        <p class="muted small">색인 목록은 왼쪽 검색창에 아무 글자나 넣으면 나옵니다.</p></section>`;
  }

  // 애널리스트 필터 칩 (2026-11-26 사용자: 섹터 안에서 애널리스트별로). 숫자 = 이 가지 안 그 사람 카드 수
  function anChips(n, an) {
    const list = Object.entries(n.an || {});
    if (list.length < 2 && !an) return '';
    const href = a => `?n=${encodeURIComponent(n.path)}${a ? `&a=${encodeURIComponent(a)}` : ''}`;
    return `<div class="sd-anf"><span class="muted small">애널리스트</span>
      <a class="sd-chip${an ? '' : ' on'}" href="${href('')}">전체</a>
      ${list.map(([a, c]) => `<a class="sd-chip${a === an ? ' on' : ''}" href="${href(a)}">${esc(a)} <small>${c}</small></a>`).join('')}</div>`;
  }
  const subTopics = n => [...n.topics, ...n.children.flatMap(subTopics)];

  async function showNode(path, card, an) {
    const n = nodeMap[path];
    if (!n) return showHome();
    let html = crumbs(path) + `<div class="page-head"><h1>${esc(n.name)}</h1>${n.desc ? `<p>${esc(n.desc)}</p>` : ''}</div>` + anChips(n, an);
    if (an) {
      const ts = subTopics(n).filter(t => (t.an || {})[an]);
      const docs = await Promise.all([...new Set(ts.map(t => t.doc))].map(getDoc));
      const by = Object.fromEntries(docs.map(d => [d.id, d]));
      html += `<p class="muted small sd-from">${esc(an)} — 이 가지 안 주제 ${ts.length}개, 카드 ${ts.reduce((s, t) => s + t.an[an], 0)}장. 그림·표는 리포트에서 바로, 글 카드는 출처에 적힌 하우스로 붙였다(같은 하우스 리포트가 여럿이면 '여러 리포트').</p>`;
      html += ts.map(t => topicHtml(by[t.doc], t.ti, an)).join('') || '<p class="msg">이 가지에는 이 애널리스트 카드가 없습니다.</p>';
      $('body').innerHTML = html;
      window.scrollTo(0, 0);
      return;
    }
    if (n.children.length) {
      html += `<div class="sd-kids">${n.children.map(k => `<a class="sd-kid card${k.count ? '' : ' sd-empty'}" href="${nodeHref(k.path)}">
        <b>${esc(k.name)}</b><small class="muted">${k.count ? `주제 ${k.count}` : '아직 없음'}</small></a>`).join('')}</div>`;
    }
    if (n.topics.length) {
      const docs = await Promise.all([...new Set(n.topics.map(t => t.doc))].map(getDoc));
      const by = Object.fromEntries(docs.map(d => [d.id, d]));
      html += `<p class="muted small sd-from">이 주제를 다룬 문서: ${[...new Set(n.topics.map(t => t.doc))].map(id => `<a href="?d=${encodeURIComponent(id)}">${esc(by[id].title)}</a> (${srcLine(by[id])})`).join(', ')}</p>`;
      html += n.topics.map(t => topicHtml(by[t.doc], t.ti)).join('');
    } else if (!n.children.length || !n.count) {
      html += `<p class="msg">아직 이 주제의 자료가 없습니다.</p>`;
    }
    $('body').innerHTML = html;
    if (card) {
      const el = document.getElementById(`c-${card}`);
      if (el) { el.classList.add('hit'); el.scrollIntoView({ block: 'center' }); return; }
    }
    window.scrollTo(0, 0);
  }

  function companyLinks(e) {
    const out = [];
    if (e.code) out.push(DASH || typeof Stock === 'undefined' ? `<a${ext} href="${DASH}#${e.code}">${esc(e.name)} 종목 상세 (대시보드)</a>` : Stock.link({ c: e.code, n: `${e.name} 종목 상세` }));
    // 옛 바이오 탭은 2026-11-30 Beom's Bio(이 컴퓨터 전용 8780) '감시 종목'으로 옮김 — 배포본에서는 열 수 없어 빼고 보여 준다
    if (e.bio && !DASH) out.push(`<a target="_blank" rel="noopener" href="http://127.0.0.1:8780/watch.html?m=${e.bio.m}&c=${encodeURIComponent(e.bio.c)}">범스 바이오 감시 종목</a>`);
    if (e.ticker) out.push(`<span class="muted">${esc(e.ticker)}</span>`);
    (e.semi_cells || []).forEach(x => out.push(`<a${ext} href="${DASH}semi.html?cell=${encodeURIComponent(x.id)}">반도체 탭 · ${esc(x.name)}</a>`));
    if (e.listed === false) out.push('<span class="muted">비상장</span>');
    return out.length ? `<p class="sd-links">${out.join(' · ')}</p>` : '';
  }

  async function showEntity(key) {
    const e = IX.entities[key];
    if (!e) return showHome();
    // 이 항목을 만든 회사, 이 회사가 만든 약
    const made = e.kind === 'co' ? Object.entries(IX.entities).filter(([, x]) => (x.co || []).includes(key)).map(([k]) => k) : [];
    const rel = [...(e.co || []), ...(e.tags || []), ...made];
    // 함께 나온 항목: 같은 카드에 붙은 칩을 센다
    const cnt = {};
    for (const r of e.refs) {
      const c = (await getDoc(r.doc)).topics[r.ti].cards[r.ci];
      for (const k of [...(c.tags || []), ...(c.addTags || [])]) if (k !== key) cnt[k] = (cnt[k] || 0) + 1;
    }
    const co = Object.entries(cnt).sort((a, b) => b[1] - a[1]).slice(0, 18);
    // 출처 카드: 문서·주제별로 묶기
    const groups = {};
    e.refs.forEach(r => { (groups[`${r.doc}|${r.ti}`] = groups[`${r.doc}|${r.ti}`] || []).push(r); });
    const refs = Object.values(groups).map(rs => `<div class="sd-refg"><h4><a href="${nodeHref(rs[0].node)}">${esc(rs[0].topic)}</a> <small class="muted">${esc(IX.docs[rs[0].doc].title)}</small></h4>
      <ul>${rs.map(r => `<li><a href="${nodeHref(r.node, `${r.doc}:${r.ti}:${r.ci}`)}">${esc(r.h || '본문')}</a>${r.p != null ? ` <span class="sd-p">p.${r.p}</span>` : ''}${r.add ? ' <span class="sd-addtag">원문 외</span>' : ''}</li>`).join('')}</ul></div>`).join('');
    $('body').innerHTML = `<nav class="sd-crumb"><a href="?">Study</a> › 색인 › ${esc(KIND_LABEL[e.kind])}</nav>
      <div class="page-head"><h1><span class="sd-chip k-${e.kind}">${esc(KIND_LABEL[e.kind])}</span> ${esc(e.name)}</h1>
        ${e.en ? `<p>${esc(e.en)}${e.mod ? ' · ' + esc(e.mod) : ''}</p>` : ''}</div>
      <section class="card col sd-ent">
        <p class="sd-desc">${num(e.desc || '')}</p>
        ${e.add ? '<p class="sd-add"><span>원문 외</span>이 항목은 원문(리포트·책)에 나오지 않고 연결을 위해 덧붙였습니다.</p>' : ''}
        ${companyLinks(e)}
        ${rel.length ? `<div class="sd-chips"><b class="sd-lab">연결</b>${rel.map(k => chip(k)).join('')}</div>` : ''}
        ${co.length ? `<div class="sd-chips"><b class="sd-lab">함께 나온</b>${co.map(([k, n]) => chip(k).replace('</a>', `<small>${n}</small></a>`)).join('')}</div>` : ''}
      </section>
      <section class="card col"><h3>나온 카드 ${e.refs.length}개</h3>${refs || '<p class="muted">아직 카드가 없습니다.</p>'}</section>`;
    window.scrollTo(0, 0);
  }

  async function showDoc(id) {
    const m = IX.docs[id];
    if (!m) return showHome();
    const o = m.overview || {};
    $('body').innerHTML = `<nav class="sd-crumb"><a href="?">Study</a> › 문서</nav>
      <div class="page-head"><h1>${esc(m.title)}</h1><p>${srcLine(m)}${m.source.series ? ' · ' + esc(m.source.series) : ''} · ${m.source.pages}쪽</p></div>
      <section class="card col sd-sum">
        <h3>한눈에</h3><ul>${(o.points || []).map(p => `<li>${num(p)}</li>`).join('')}</ul>
        ${o.how_to_read ? `<p><b class="sd-lab">읽는 법</b>${num(o.how_to_read)}</p>` : ''}
        <p class="small muted">진행: 그림·표 ${m.nfig_done}/${m.nfig_total} 카드화 · ${m.source.kind === 'multi' ? `리포트 ${m.source.n}건` : m.done[1] >= m.done[0] ? `작성 범위 p.${m.done[0]}~${m.done[1]}` : '아직 작성 전'}</p>
      </section>
      ${reportList(m)}
      <section class="card col"><h3>목차 (작성된 주제)</h3><ol class="sd-toc">${m.topics.map(t => `<li><a href="${nodeHref(t.node)}">${esc(t.title)}</a>
        <small class="muted">${t.pages ? `p.${t.pages[0]}~${t.pages[1]} · ` : ''}${esc(nodeMap[t.node].trail.map(x => x.name).join(' › '))}</small></li>`).join('')}</ol></section>`;
    window.scrollTo(0, 0);
  }

  async function showSearch(q) {
    const s = q.trim().toLowerCase();
    if (!s) return showHome();
    const ents = Object.entries(IX.entities).filter(([k, e]) => [e.name, e.en, e.desc, k].some(v => (v || '').toLowerCase().includes(s)));
    const docs = await Promise.all(Object.keys(IX.docs).map(getDoc));
    const hits = [];
    docs.forEach(d => d.topics.forEach((t, ti) => t.cards.forEach((c, ci) => {
      const txt = [c.h, c.what, c.how, c.so, c.add, ...(Array.isArray(c.body) ? c.body : [c.body]), ...(c.nums || []), c.fig?.title, c.chart?.note].filter(Boolean).join(' ');
      const at = txt.toLowerCase().indexOf(s);
      if (at >= 0) hits.push({ d, t, ti, ci, c, snip: txt.slice(Math.max(0, at - 40), at + 80) });
    })));
    const mark = t => esc(t).replace(new RegExp(s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi'), m => `<mark>${m}</mark>`);
    $('body').innerHTML = `<div class="page-head"><h1>검색: ${esc(q)}</h1><p>색인 ${ents.length}개 · 카드 ${hits.length}개</p></div>
      ${ents.length ? `<section class="card col"><h3>색인</h3><div class="sd-chips">${ents.map(([k]) => chip(k)).join('')}</div></section>` : ''}
      <section class="card col"><h3>카드</h3>${hits.slice(0, 200).map(h => `<p class="sd-hit"><a href="${nodeHref(h.t.node, `${h.d.id}:${h.ti}:${h.ci}`)}">${esc(h.c.h || h.c.fig?.title || '')}</a>
        <small class="muted">${esc(h.t.title)}</small><br><span class="small">…${mark(h.snip)}…</span></p>`).join('') || '<p class="muted">없음</p>'}</section>`;
    window.scrollTo(0, 0);
  }

  // ---------- 흐름: 섹터 × 날짜 (data/study/flow/<섹터>.json ← build_study_flow.py, docs/study-timeline-plan.md) ----------
  let FLOW_IX = {};
  const FLOWS = {};
  const getFlow = async sec => FLOWS[sec] || (FLOWS[sec] = await sjson(`data/study/flow/${sec}.json`));
  const STANCE = { 낙관: 'up', 중립: 'mid', 신중: 'down' };
  const stanceChip = s => s ? `<span class="fl-st fl-${STANCE[s] || 'mid'}">${esc(s)}</span>` : '';
  const callLine = r => {
    if (r.call) return Object.entries({ sam: '삼성', sk: 'SK' }).filter(([k]) => r.call[k]).map(([k, n]) =>
      `${n} <b>${esc(r.call[k].tp)}만</b>${r.call[k].chg && r.call[k].chg !== '—' ? ` <small class="muted">${esc(r.call[k].chg)}</small>` : ''}`).join(' · ');
    if (r.picks) return r.picks.map(p => `${esc(p.name)} <small class="muted">${esc(p.tp)}</small>`).join(' · ');
    return '';
  };
  // 이 노드 아래 문서가 모두 책이면 '교재'
  const subDocs = n => [...(n.topics || []).map(t => t.doc), ...n.children.flatMap(subDocs)];
  const isBook = n => { const ds = subDocs(n); return ds.length > 0 && ds.every(d => IX.docs[d]?.source?.kind === 'book'); };

  function flowCharts(F) {
    return `<div class="fl-charts">${F.metrics.filter(m => m.points.length >= 3).map(m => `<div class="card fl-chart">
      <h4>${esc(m.label)} <small class="muted">발간일 순 · ${esc(m.unit)}</small></h4>
      ${SChart.html({ type: 'bar', x: m.points.map(p => `${ymd(p.date).slice(3)} ${p.house}`), series: [{ name: m.label, values: m.points.map(p => p.v) }], unit: m.unit, src: 'table', dec: Number.isInteger(m.points[0].v) ? 0 : 1 })}
    </div>`).join('')}</div>`;
  }
  function flowHtml(sec, F) {
    const R = F.reports;
    const st = FLOW_IX[sec]?.stance || {};
    return `<p class="muted small">리포트 ${F.order.length}건 · 표지 발간일 ${ymd(FLOW_IX[sec]?.from)}~${ymd(FLOW_IX[sec]?.to)} · 낙관 ${st.낙관 || 0} · 중립 ${st.중립 || 0} · 신중 ${st.신중 || 0} — 최근 주가 위. 리포트를 누르면 결론·숫자·그림을 한 번에 봅니다.</p>
      ${flowCharts(F)}
      ${F.weeks.map(w => `<section class="card col fl-week"><h3>${esc(w.label)} <small class="muted">${esc(w.span)}</small></h3>
        ${w.reports.map(k => { const r = R[k]; return `<a class="fl-rep" href="?r=${encodeURIComponent(k)}">
          <span class="fl-d">${esc(ymd(r.date))}</span>
          <span class="fl-h"><b>${esc(r.house)}</b> <small class="muted">${esc(r.analyst || '')}</small><br><span class="fl-kind">${esc(r.kind || '')}</span>${stanceChip(r.stance)}</span>
          <span class="fl-b">${num(r.headline || r.title)}<br><small>${callLine(r)}</small></span></a>`; }).join('')}</section>`).join('')}`;
  }
  async function showSector(n, v) {
    const F = await getFlow(n.path);
    const book = n.children.filter(isBook), topic = n.children.filter(k => !isBook(k));
    const tab = (id, label, cnt) => `<a class="${v === id ? 'on' : ''}" href="?n=${encodeURIComponent(n.path)}&v=${id}">${label}${cnt != null ? ` <small>${cnt}</small>` : ''}</a>`;
    const kids = ks => `<div class="sd-kids">${ks.map(k => `<a class="sd-kid card${k.count ? '' : ' sd-empty'}" href="${nodeHref(k.path)}">
      <b>${esc(k.name)}</b><small class="muted">${k.count ? `주제 ${k.count}` : '아직 없음'}</small></a>`).join('')}</div>`;
    let body;
    if (v === 'topic') body = `<p class="muted small">주제별로 여러 리포트를 합친 정리입니다(겹치는 내용은 한 번만, n/m 동의). 기준일은 각 문서 쪽에 있습니다.</p>${kids(topic)}`;
    else if (v === 'book') body = `<p class="muted small">날짜와 상관없는 교재·책입니다.</p>${kids(book)}`;
    else body = flowHtml(n.path, F);
    $('body').innerHTML = crumbs(n.path) + `<div class="page-head"><h1>${esc(n.name)}</h1>${n.desc ? `<p>${esc(n.desc)}</p>` : ''}</div>
      <nav class="fl-tabs">${tab('flow', '흐름', F.order.length)}${tab('topic', '주제', topic.length)}${book.length ? tab('book', '교재', book.length) : ''}</nav>${v === 'topic' ? anChips(n, '') : ''}${body}`;
    window.scrollTo(0, 0);
  }

  async function showReport(key) {
    let sec = null, F = null;
    for (const s of Object.keys(FLOW_IX)) { const f = await getFlow(s); if (f.reports[key]) { sec = s; F = f; break; } }
    if (!F) return showHome();
    const r = F.reports[key];
    const docs = Object.fromEntries(await Promise.all(F.docs.map(async id => [id, await getDoc(id)])));
    // 흐름 숫자: 이 리포트 값 vs 앞서 나온 리포트들
    const nums = F.metrics.map(m => {
      const me = m.points.find(p => p.key === key);
      if (!me) return '';
      const before = m.points.filter(p => p.date < r.date && p.key !== key);
      const all = m.points.map(p => p.v);
      const avg = before.length ? before.reduce((a, p) => a + p.v, 0) / before.length : null;
      const u = esc(m.unit);
      return `<li>${esc(m.label)}: <b>${me.v.toLocaleString('ko-KR')}${u}</b>${avg != null ? ` · 앞선 ${before.length}건 평균 ${avg.toFixed(Number.isInteger(me.v) ? 0 : 1)}${u} (${me.v >= avg ? '위' : '아래'})` : ' · 이 지표의 첫 리포트'} · 전체 ${Math.min(...all)}~${Math.max(...all)}${u}</li>`;
    }).filter(Boolean).join('');
    const prev = r.prev && F.reports[r.prev];
    const lines = r.lines.length ? `<section class="card col"><h3>종합 문서에서 이 리포트가 한 말 <small class="muted">${r.lines.length}줄</small></h3><ul class="fl-lines">${r.lines.map(l =>
      `<li>${num(l.t)} <a class="small" href="${nodeHref(l.node, `${l.doc}:${l.ti}:${l.ci}`)}">${esc(l.topic.split(' — ')[0])} · ${esc(l.h)} →</a></li>`).join('')}</ul></section>` : '';
    const figs = r.figs.length ? `<h2 class="fl-sub">이 리포트의 그림·표 ${r.figs.length}개</h2><div class="sd-cards">${r.figs.map(f =>
      cardHtml(docs[f.doc], f.ti, f.ci, docs[f.doc].topics[f.ti].cards[f.ci]).replace('<div class="sd-txt">', `<div class="sd-txt"><p class="small"><a href="${nodeHref(f.node, `${f.doc}:${f.ti}:${f.ci}`)}">주제에서 보기: ${esc(f.topic.split(' — ')[0])} →</a></p>`)).join('')}</div>` : '';
    const cited = [...new Map(r.cards.map(c => [`${c.doc}:${c.ti}:${c.ci}`, c])).values()];
    $('body').innerHTML = `<nav class="sd-crumb"><a href="?">Study</a> › <a href="?n=${encodeURIComponent(sec)}">${esc(nodeMap[sec]?.name || sec)}</a> › <a href="?n=${encodeURIComponent(sec)}&v=flow">흐름</a> › 리포트</nav>
      <div class="page-head"><h1>${esc(r.house)} <small class="muted">${esc(r.analyst || '')}</small></h1>
        <p>${esc(r.title)}</p><p class="small">표지 발간일 <b>${esc(ymd(r.cover_date || r.date))}</b>${r.date_note ? ` <span class="muted">(${esc(r.date_note)})</span>` : ''} · <span class="fl-kind">${esc(r.kind || '')}</span>${stanceChip(r.stance)}</p></div>
      <section class="card col sd-sum"><h3>한 줄 결론</h3><p>${num(r.headline || '')}</p>
        ${r.claims?.length ? `<h4>핵심 주장</h4><ul>${r.claims.map(c => `<li>${num(c)}</li>`).join('')}</ul>` : ''}
        ${callLine(r) ? `<p><b class="sd-lab">목표주가·종목</b>${callLine(r)}</p>` : ''}
        ${r.view28 ? `<p><b class="sd-lab">2028 시각</b>${num(r.view28)}</p>` : ''}
        ${nums ? `<h4>흐름 숫자 — 앞선 리포트와 비교</h4><ul>${nums}</ul>` : ''}
        ${prev ? `<p class="small"><b class="sd-lab">직전 같은 성격</b><a href="?r=${encodeURIComponent(r.prev)}">${esc(ymd(prev.date))} ${esc(prev.house)}</a> — ${num(prev.headline || prev.title)}</p>` : ''}
      </section>
      ${lines}${figs}
      ${cited.length ? `<details class="card col fl-cited"><summary>이 리포트가 출처로 적힌 종합 카드 ${cited.length}개</summary><ul>${cited.map(c =>
        `<li><a href="${nodeHref(c.node, `${c.doc}:${c.ti}:${c.ci}`)}">${esc(c.h || '그림')}</a> <small class="muted">${esc(c.topic.split(' — ')[0])}</small></li>`).join('')}</ul></details>` : ''}`;
    window.scrollTo(0, 0);
  }

  async function go() {
    const r = route();
    drawTree(r.n || '');
    try {
      if (r.r) await showReport(r.r);
      else if (r.n && r.a) await showNode(r.n, r.c, r.a);
      else if (r.n && FLOW_IX[r.n] && nodeMap[r.n]) await showSector(nodeMap[r.n], r.v || 'flow');
      else if (r.n) await showNode(r.n, r.c);
      else if (r.e) await showEntity(r.e);
      else if (r.d) await showDoc(r.d);
      else if (r.q) await showSearch(r.q);
      else if (r.v === 'daily') await showDaily();
      else await showHome();
    } catch (err) {
      $('body').innerHTML = `<p class="msg">불러오지 못했습니다. (${esc(err.message)})</p>`;
    }
    document.querySelectorAll('.sd-calc').forEach(calcRun);
  }

  // 재구성 / 원본 탭
  document.addEventListener('click', e => {
    const b = e.target.closest('.sd-tabs button');
    if (!b) return;
    const box = b.closest('.sd-vis');
    box.querySelectorAll('.sd-tabs button').forEach(x => x.classList.toggle('on', x === b));
    box.querySelectorAll('.sd-pane').forEach(x => { x.hidden = x.dataset.p !== b.dataset.v; });
  });

  // 단계 넘기기: ◀ ▶ · 단계 번호 · 좌우 화살표 키(카드에 마우스가 있을 때)
  const seqGo = (card, i) => {
    const n = +card.dataset.n;
    i = Math.max(0, Math.min(n - 1, i));
    card.dataset.i = i;
    card.querySelectorAll('.sq-pane').forEach(p => { p.hidden = +p.dataset.i !== i; });
    card.querySelectorAll('.sq-pip').forEach(p => p.classList.toggle('on', +p.dataset.i === i));
    card.querySelector('.sq-prev').disabled = i === 0;
    card.querySelector('.sq-next').disabled = i === n - 1;
  };
  document.addEventListener('click', e => {
    const b = e.target.closest('.sq-prev, .sq-next, .sq-pip');
    if (!b) return;
    const card = b.closest('.sd-seq');
    seqGo(card, b.classList.contains('sq-pip') ? +b.dataset.i : +card.dataset.i + (b.classList.contains('sq-next') ? 1 : -1));
  });
  let seqHover = null;
  document.addEventListener('mouseover', e => { seqHover = e.target.closest && e.target.closest('.sd-seq'); });
  document.addEventListener('keydown', e => {
    if (!seqHover || !document.contains(seqHover) || !['ArrowLeft', 'ArrowRight'].includes(e.key) || e.target.closest('input, textarea')) return;
    e.preventDefault();
    seqGo(seqHover, +seqHover.dataset.i + (e.key === 'ArrowRight' ? 1 : -1));
  });

  // 해설 그림: 번호 ↔ 설명 서로 강조 (마우스를 올리거나 누르면)
  const txMark = (el, on) => {
    const card = el.closest('.sd-tech');
    if (!card) return;
    const n = el.dataset.n;
    card.querySelectorAll('.tx-dot, .tx-spots li').forEach(x => x.classList.toggle('hl', on && x.dataset.n === n));
  };
  document.addEventListener('mouseover', e => { const el = e.target.closest('.tx-dot, .tx-spots li'); if (el) txMark(el, true); });
  document.addEventListener('mouseout', e => { const el = e.target.closest('.tx-dot, .tx-spots li'); if (el) txMark(el, false); });
  document.addEventListener('click', e => {
    const dot = e.target.closest('.tx-dot');
    if (!dot) return;
    const li = dot.closest('.sd-tech').querySelector(`.tx-spots li[data-n="${dot.dataset.n}"]`);
    if (li) { li.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); txMark(dot, true); }
  });

  // 그림 크게 보기
  document.addEventListener('click', e => {
    const img = e.target.closest('.sd-img img, .tx-img img');
    if (img) {
      const lb = $('lb');
      lb.querySelector('img').src = img.src;
      lb.querySelector('p').textContent = img.dataset.cap;
      lb.hidden = false;
      return;
    }
    if (e.target.closest('#lb')) $('lb').hidden = true;
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') $('lb').hidden = true; });

  let qt;
  $('q').addEventListener('input', e => {
    clearTimeout(qt);
    qt = setTimeout(() => {
      const v = e.target.value.trim();
      history.replaceState(null, '', v ? `?q=${encodeURIComponent(v)}` : location.pathname);
      go();
    }, 250);
  });
  // 화면 안 링크(?로 시작)는 새로 불러오지 않고 주소만 바꿔 다시 그린다
  document.addEventListener('click', e => {
    const a = e.target.closest('a[href^="?"]');
    if (!a || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
    e.preventDefault();
    history.pushState(null, '', a.getAttribute('href') === '?' ? location.pathname : a.getAttribute('href'));
    go();
  });
  window.addEventListener('popstate', () => { if (!/^#[0-9A-Z]{6}$/.test(location.hash)) go(); });

  U.initTheme($('theme'));
  (async () => {
    try {
      await unlock();
      if (ENC.on) watchImages();
      IX = await sjson('data/study/index.json');
    } catch (e) {
      $('msg').textContent = `공부 데이터를 불러오지 못했습니다. python3 build_study.py 를 먼저 실행하세요. (${e.message})`;
      return;
    }
    index(IX.tree);
    try { FLOW_IX = await sjson('data/study/flow/index.json'); } catch (e) { FLOW_IX = {}; }   // 흐름이 있는 섹터
    $('asof').textContent = `${U.timeLabel(IX.generated_at)} 빌드`;
    const q = route().q;
    if (q) $('q').value = q;
    go();
  })();
})();
