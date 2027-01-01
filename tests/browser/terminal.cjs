// 종목 터미널 브라우저 검사 (손으로 돌린다. 공개 자료가 public/data 에 있어야 한다)
//   python3 -m http.server 8799 -d public   →   BASE=http://127.0.0.1:8799 node tests/browser/terminal.cjs
// playwright 는 전역 설치를 쓴다: NODE_PATH=$(npm root -g)
const { chromium } = require('playwright');
const fs = require('fs'), path = require('path');
const BASE = process.env.BASE || 'http://127.0.0.1:8799', DATA = path.join(__dirname, '../../public/data');
const read = f => JSON.parse(fs.readFileSync(path.join(DATA, f), 'utf8'));
const want = g => !process.argv[2] || process.argv[2].includes(g);   // a~e 묶음만 따로 (나눠서 동시에 돌릴 때)
let bad = 0;
const ok = (name, v, info = '') => { if (!v) bad++; console.log(`${v ? '통과' : '실패'} ${name}${v && !process.env.V ? '' : ` ${info}`}`); };

(async () => {
  const b = await chromium.launch();
  async function open(url, { w = 1440, h = 900, init, route } = {}) {
    const ctx = await b.newContext({ viewport: { width: w, height: h }, timezoneId: 'Asia/Seoul' });
    ctx.setDefaultTimeout(10000);
    const p = await ctx.newPage();
    p.errs = [];
    p.on('pageerror', e => p.errs.push(e.message));
    await p.route(u => !u.href.startsWith(BASE), r => r.abort());
    if (route) await route(p);
    if (init) await p.addInitScript(init);
    await p.goto(BASE + url);
    return p;
  }
  const idle = (p, k = ['watch', 'signals', 'chart', 'fund', 'flow', 'events']) => p.waitForFunction(ks => ks.every(x => ['ok', 'error'].includes(document.querySelector(`[data-panel="${x}"]`)?.dataset.state)), k, { timeout: 20000 });
  const h1 = p => p.locator('#t-bar h1').textContent();
  const txt = (p, k) => p.locator(`[data-panel="${k}"] .t-body`).innerText();
  const names = new Map(read('names.json').map(r => [r[0], r[1]])), nm = c => names.get(c);
  const alpha = [...names.keys()].find(c => /[A-Z]/.test(c) && fs.existsSync(path.join(DATA, `stocks/${c}.json`)));

  let p;
  if (want('a')) {
  // 주소와 처음 상태
  p = await open('/terminal.html');
  await p.waitForSelector('.t-guide');
  ok('빈 관심목록이면 선택 안내', (await p.locator('.t-guide').textContent()).includes('골라'));
  await p.close();
  p = await open('/terminal.html', { init: () => localStorage.setItem('watch', JSON.stringify([{ c: '000660', n: 'SK하이닉스', mk: 'KOSPI' }])) });
  await idle(p); ok('관심목록 첫 종목으로 시작', await h1(p) === nm('000660')); await p.close();
  p = await open(`/terminal.html?code=${alpha}`); await idle(p);
  ok('영문 포함 코드', await h1(p) === nm(alpha) && p.url().includes(alpha), alpha); await p.close();
  p = await open('/terminal.html?code=999999'); await p.waitForSelector('.t-guide b');
  ok('없는 코드 안내', (await p.locator('.t-guide').textContent()).includes('없는 종목')); ok('없는 코드 오류 없음', !p.errs.length, p.errs); await p.close();
  p = await open('/terminal.html?code=005930#000660'); await idle(p);
  ok('해시가 있어도 상세 패널을 열지 않음', await p.locator('#stock').count() === 0 && await h1(p) === nm('005930')); await p.close();

  // 값 대조: 일봉, 이익과 컨센, 수급
  p = await open('/terminal.html?code=005930'); await idle(p);
  for (const c of ['005930', '000660', alpha]) {
    const same = await p.evaluate(async c => { const x = await TData.chart(c), y = TData.cutChart(x, null); return ['d', 'o', 'h', 'l', 'c', 'v'].every(k => JSON.stringify(x[k]) === JSON.stringify(y[k])) && x; }, c);
    ok(`일봉 원본과 같음 ${c}`, same && JSON.stringify(same) === JSON.stringify(read(`chart/${c}.json`)));
  }
  const gd = read('growth/dates.json')[0], fd = read('flow/dates.json')[0];
  const g = read(`growth/${gd}.json`).stocks.find(s => s.c === '005930'), f = read(`flow/${fd}.json`).stocks.find(s => s.c === '005930');
  const U = await p.evaluate(([op, f5]) => [U.eok(op), U.eok(f5, true)], [g.s.op.find(x => x[0] === g.fy0 + 1)[1], f.f5]);
  ok('내년 영업이익 = 이익과 컨센 탭', (await txt(p, 'fund')).includes(U[0]), U[0]);
  ok('외국인 5일 = 수급 탭', (await txt(p, 'flow')).includes(U[1]), U[1]);
  const tgt = read('stocks/005930.json').tgt;
  ok('평균 목표가 = 상세 패널', (await txt(p, 'fund')).includes(tgt.avg.toLocaleString('ko-KR')), tgt.avg);

  // 고르기, 뒤로·앞으로, 새로고침
  await p.keyboard.press('/'); await p.keyboard.type('하이닉스'); await p.waitForSelector('.gsearch li'); await p.keyboard.press('Enter'); await idle(p);
  ok('키보드 검색으로 전환', await h1(p) === nm('000660') && p.url().includes('code=000660'));
  await p.goBack(); await idle(p); ok('뒤로', await h1(p) === nm('005930'));
  await p.goForward(); await idle(p); ok('앞으로', await h1(p) === nm('000660'));
  await p.reload(); await idle(p); ok('새로고침', await h1(p) === nm('000660'));

  // 관심종목: 등록·해제·다른 탭·저장 막힘
  await p.click('#t-star'); ok('등록', await p.evaluate(() => Stock.watchList().length) === 1 && (await txt(p, 'watch')).includes(nm('000660')));
  const p2 = await p.context().newPage(); await p2.goto(`${BASE}/terminal.html?code=000660`); await p2.waitForSelector('#t-star.on'); await p2.click('#t-star');
  await p.waitForFunction(() => !document.querySelector('#t-star.on')); ok('다른 탭에서 해제 반영', true); await p2.close();
  await p.dblclick('#t-star'); ok('중복 클릭에도 한 줄 이하', await p.evaluate(() => Stock.watchList().length) <= 1);
  await p.evaluate(() => { Storage.prototype.setItem = () => { throw new Error('막힘'); }; }); await p.click('#t-star');
  ok('저장이 막히면 알림', (await p.locator('.ui-toasts').innerText()).includes('저장을 막아')); ok('오류 없음', !p.errs.length, p.errs); await p.close();
  }

  if (want('b')) {
  // 크게 보기, 접기, 초기화
  p = await open('/terminal.html?code=005930', { init: () => { if (!localStorage.getItem('watch')) localStorage.setItem('watch', '[{"c":"000660","n":"SK하이닉스","mk":"KOSPI"}]'); } }); await idle(p);
  await p.focus('[data-panel="chart"] [data-big]'); await p.keyboard.press('Enter'); ok('크게', await p.locator('[data-panel="chart"].big').count() === 1);
  await p.keyboard.press('Escape'); ok('Esc 로 닫고 초점 유지', await p.evaluate(() => !document.querySelector('.big') && document.activeElement.matches('[data-panel="chart"] [data-big]')));
  await p.click('[data-panel="flow"] [data-fold-panel]'); await p.reload(); await idle(p); ok('접은 상태 기억', await p.locator('[data-panel="flow"].folded').count() === 1);
  await p.click('#t-reset'); ok('초기화해도 관심종목 유지', await p.locator('.folded').count() === 0 && await p.evaluate(() => Stock.watchList().length) === 1);

  // 차트에서 날짜 골라 기준일 바꾸기
  const box = await p.locator('.t-plot .pl-hit').boundingBox();
  await p.mouse.move(box.x + box.width * 0.8, box.y + 80); ok('커서만으로는 기준일이 안 바뀜', !p.url().includes('asof'));
  await p.mouse.click(box.x + box.width * 0.8, box.y + 80); const day = await p.locator('.t-picked [data-asof]').getAttribute('data-asof');
  await p.click('.t-picked [data-asof]'); await idle(p); ok('고른 날짜로 전체 전환', p.url().includes(`asof=${day}`) && await p.locator('#t-asof').inputValue() === day, day);
  await p.close();

  // 지난 기준일: 현재 시세와 미래 문서가 섞이지 않음
  const A = '2026-12-05', ch = read('chart/005930.json'), i = ch.d.filter(x => x <= 20261205).length - 1;
  p = await open(`/terminal.html?code=005930&asof=${A}`, { route: pg => pg.route('**/data/quotes.json*', r => r.fulfill({ json: { _d: '2027-01-04', _t: '2027-01-04T10:00:00', '005930': [1234567, 9.99] } })) });
  await idle(p);
  const bar = () => p.locator('#t-bar .t-price').innerText();
  ok('지난날 종가', (await bar()).includes(ch.c[i].toLocaleString('ko-KR')), await bar());
  const before = await p.locator('#term').innerText(); await p.evaluate(() => U.refreshQuotes()); await p.waitForTimeout(300);
  ok('시세가 와도 지난날 화면은 그대로', before === await p.locator('#term').innerText() && !before.includes('1,234,567'));
  const evs = await p.evaluate(async a => TData.events(await TData.dart('005930'), (await TData.stock('005930')).reports, a).map(e => e.date), A);
  ok('미래 문서 0건', evs.length > 0 && evs.every(d => d <= A), evs.length);
  const gday = read('growth/dates.json').find(d => d <= A); ok('추정치도 그날 기록', (await txt(p, 'fund')).includes(`${+gday.slice(5, 7)}/${+gday.slice(8)}`), gday);
  await p.click('#t-latest'); await idle(p); ok('최신으로', !p.url().includes('asof') && (await bar()).includes('1,234,567'), await bar());
  ok('장중 가격은 봉이 아님', await p.evaluate(() => { const s = document.querySelector('.t-plot')._spec.panes[0].series; return s[0].c.at(-1) === null && s.at(-1).values.at(-1) === 1234567; })); await p.close();
  p = await open('/terminal.html?code=005930&asof=2026-10-20'); await idle(p);
  ok('기록 없는 과거는 비움', (await txt(p, 'flow')).includes('부터') && !(await txt(p, 'fund')).includes('연간 실적과 추정')); await p.close();
  }

  if (want('c')) {
  // 늦은 응답·빠른 전환 20번
  const codes = [...names.keys()].slice(0, 20);
  p = await open('/terminal.html?code=005930', { init: () => { window.__iv = 0; const s = setInterval; window.setInterval = (...a) => { window.__iv++; return s(...a); }; } }); await idle(p);
  const iv = await p.evaluate(() => window.__iv);
  let n = 0; await p.route('**/data/{stocks,chart,dart/s,fund}/*.json*', async r => { await new Promise(s => setTimeout(s, Math.max(50, 1500 - 70 * n++ % 1500))); await r.continue().catch(() => {}); });
  for (const c of codes) { await p.evaluate(c => TState.select({ code: c }), c); await p.waitForTimeout(25); }
  await p.waitForTimeout(3500); await idle(p);
  const last = codes.at(-1), lastC = read(`chart/${last}.json`).c.at(-1);
  ok('20번 전환 뒤 마지막 종목만', await h1(p) === nm(last) && await p.evaluate(() => document.querySelector('.t-plot')._spec.panes[0].series[0].c.at(-1)) === lastC, nm(last));
  ok('타이머가 늘지 않음', await p.evaluate(() => window.__iv) === iv, iv); ok('오류 없음', !p.errs.length, p.errs); await p.close();

  // 장애: 한 파일씩 망가뜨려도 그 패널만
  for (const [name, glob, broken, res] of [['일봉 500', '**/data/chart/*', 'chart', { status: 500 }], ['수급 JSON 손상', '**/data/flow/2*', 'flow', { body: '{"a":' }], ['공시 500', '**/data/dart/s/*', null, { status: 500 }], ['시세 끊김', '**/data/quotes.json*', null, { status: 503 }]]) {
    p = await open('/terminal.html?code=005930', { route: pg => pg.route(glob, r => r.fulfill(res)) }); await idle(p);
    const st = await p.evaluate(() => Object.fromEntries([...document.querySelectorAll('.t-panel')].map(x => [x.dataset.panel, x.dataset.state])));
    const other = Object.entries(st).filter(([k]) => k !== broken && !(broken === 'flow' && k === 'signals'));
    ok(`${name}: 나머지 패널 정상`, other.every(([, v]) => v === 'ok') && (!broken || st[broken] === 'error') && !p.errs.length, JSON.stringify(st));
    if (broken === 'chart') { await p.unroute(glob); await p.click('[data-panel="chart"] [data-retry]'); await idle(p); ok('다시 받기로 복구', await p.locator('.t-plot svg').count() === 1); }
    await p.close();
  }
  p = await open('/terminal.html?code=005930', { route: pg => pg.route('**/data/growth/2*', async r => { await new Promise(s => setTimeout(s, 7500)); await r.continue(); }) });
  await p.waitForSelector('[data-panel="fund"][data-state="late"]', { timeout: 9000 }); ok('늦으면 지연 표시, 차트는 먼저', await p.locator('.t-plot svg').count() === 1);
  await idle(p); ok('도착하면 표시', (await txt(p, 'fund')).includes('연간 실적')); await p.close();
  }

  if (want('d')) {
  // 홈 → 상세 패널 → 터미널 → 뒤로 (스크롤), 지난 기준일 넘기기
  p = await open('/index.html'); await p.waitForSelector('#grid a[data-code]'); await p.evaluate(() => scrollTo(0, 900)); await p.waitForTimeout(200);
  await p.evaluate(() => document.querySelector('[data-card="high"] a[data-code]').click()); await p.waitForSelector('#stock [data-term]'); await p.click('#stock [data-term]');
  await p.waitForSelector('#t-bar h1'); await p.goBack(); await p.waitForSelector('#grid a[data-code]'); await p.waitForTimeout(1500);
  ok('홈으로 돌아와 스크롤 복원', Math.abs(await p.evaluate(() => scrollY) - 900) < 30, await p.evaluate(() => scrollY)); ok('홈 오류 없음', !p.errs.length, p.errs); await p.close();
  const old = read('flow/dates.json')[5]; p = await open(`/flow.html?date=${old}&who=o`); await p.waitForSelector('main a[data-code]', { state: 'attached' }); await p.evaluate(() => document.querySelector('main a[data-code]').click());
  await p.waitForSelector('#stock [data-term]'); ok('화면의 기준일을 넘김', (await p.locator('#stock [data-term]').getAttribute('href')).endsWith(`asof=${old}`)); await p.click('#stock [data-term]'); await p.waitForSelector('#t-bar h1'); await p.goBack(); await p.waitForSelector('main a[data-code]', { state: 'attached' });
  ok('필터 유지', p.url().includes('who=o') && p.url().includes(old)); await p.close();

  // 기존 화면 회귀: 오류 없이 뜨고 종목 패널이 열린다
  for (const pg of ['index', 'growth', 'high', 'flow', 'dart', 'report', 'backtest', 'list', 'fund', 'thesis', 'turn', 'season', 'strategy', 'semi', 'event', 'daily', 'visit']) {
    p = await open(`/${pg}.html`); await p.waitForTimeout(1200); if (await p.evaluate(() => typeof Stock !== 'undefined' && !!Stock.open('005930', { n: '삼성전자' }))) await p.waitForSelector('#stock .st-plot svg');
    ok(`기존 화면 ${pg}`, !p.errs.length, p.errs); await p.close();
  }
  }

  if (want('e')) {
  // 폭별: 가로 넘침 없음, 휴대폰 탭과 서랍
  for (const [w, h] of [[1440, 900], [1024, 800], [800, 1000], [390, 844]]) {
    p = await open('/terminal.html?code=005930', { w, h }); await idle(p);
    for (const t of w < 1024 ? (w < 768 ? ['chart', 'fund', 'flow', 'events'] : ['fund', 'flow', 'events']) : [null]) {
      if (t) await p.click(`.t-tabs [data-t="${t}"]`);
      const o = await p.evaluate(() => [document.documentElement.scrollWidth - innerWidth, [...document.querySelectorAll('.t-panel')].filter(x => x.scrollWidth > x.clientWidth).map(x => x.dataset.panel), [...document.querySelectorAll('.t-mid .t-panel,.t-right .t-panel,.t-foot .t-panel')].filter(x => x.offsetParent).map(x => x.dataset.panel)]);
      ok(`${w}px ${t || ''} 넘침 없음`, o[0] <= 0 && !o[1].length && (w >= 768 || (o[2].length === 1 && o[2][0] === t)), JSON.stringify(o));
    }
    if (w === 390) {
      await p.evaluate(() => scrollTo(0, 600)); await p.waitForTimeout(100); ok('종목·가격·기준일 위에 고정', await p.evaluate(() => document.querySelector('#t-bar').getBoundingClientRect().top >= -1));
      await p.click('#t-drawer'); await p.waitForTimeout(300); await p.click('#t-left [data-panel="signals"] [data-pick]'); await idle(p); ok('서랍에서 고르면 닫힘', await p.locator('#term.open').count() === 0 && await h1(p) !== nm('005930'));
    }
    await p.close();
  }

  // 속도: 첫 화면 5번 중앙값, 캐시된 전환
  const ts = []; for (let k = 0; k < 5; k++) { const t = Date.now(); p = await open('/terminal.html?code=005930'); await idle(p); ts.push(Date.now() - t); if (k < 4) await p.close(); }
  await p.evaluate(() => TState.select({ code: '000660' })); await idle(p); const t0 = Date.now(); await p.evaluate(() => TState.select({ code: '005930' })); await p.waitForTimeout(0); await idle(p); const sw = Date.now() - t0;
  ts.sort((a, c) => a - c); ok('첫 화면 3초 안', ts[2] < 3000); ok('캐시 전환 0.5초 안', sw < 500); console.log(`첫 화면 중앙값 ${ts[2]}ms, 캐시 전환 ${sw}ms (로컬 서버)`);
  }

  await b.close();
  console.log(bad ? `실패 ${bad}건` : '모두 통과');
  process.exit(bad ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
