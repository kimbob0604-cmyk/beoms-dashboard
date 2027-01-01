// 종목 터미널의 자료 읽기. 이미 공개된 파일만 읽는다 (새로 만드는 자료 없음)
// - 같은 파일은 U.json 이 한 번만 받는다. 404 는 '자료 없음'(null), 그 밖의 실패는 오류로 던진다 → 패널마다 따로 처리
// - 기준일(asof)이 있으면 그날까지 공개된 것만 돌려준다. 현재 시세(quotes.json)는 쓰지 않는다
// 아래 계산 함수는 화면 없이 돌려 볼 수 있다 (tests/test_terminal.py)
const TData = (() => {
  const dash = n => { const s = String(n); return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}`; };   // 20261230 → 2026-12-30
  const int = d => +d.replace(/-/g, '');
  const shift = (d, days) => new Date(Date.parse(`${d}T00:00:00Z`) + days * 864e5).toISOString().slice(0, 10);

  async function get(url) {
    try { return await U.json(url); } catch (e) { if (e?.status === 404) return null; throw e; }
  }
  // 날짜별 폴더에서 기준일 이하의 가장 가까운 날. 없으면 { day: null, first: 가장 오래된 날 }
  function pickDay(dates, asof) {
    const day = asof ? dates.find(d => d <= asof) || null : dates[0] || null;   // dates 는 최신순
    return { day, first: dates[dates.length - 1] || null };
  }
  async function dated(folder, asof) {
    const p = pickDay(await get(`data/${folder}/dates.json`) || [], asof);
    return { ...p, data: p.day ? await get(`data/${folder}/${p.day}.json`) : null };
  }

  // ---------- 계산 ----------
  function cutChart(x, asof) {
    if (!x?.d?.length) return null;
    const lim = asof ? int(asof) : Infinity;
    let n = x.d.length;
    while (n && x.d[n - 1] > lim) n--;
    if (!n) return null;
    return { d: x.d.slice(0, n), o: x.o.slice(0, n), h: x.h.slice(0, n), l: x.l.slice(0, n), c: x.c.slice(0, n), v: x.v.slice(0, n) };
  }
  // 머리글 가격. 최신이면 quotes.json, 과거면 그날 종가만. capK = 주가 1원당 시총(억) = 지금 시총 ÷ 지금 주가
  function price(chart, quote, asof, capK) {
    const n = chart?.c.length || 0, day = n ? dash(chart.d[n - 1]) : null;
    const out = { p: n ? chart.c[n - 1] : null, ch: n > 1 && chart.c[n - 2] ? (chart.c[n - 1] / chart.c[n - 2] - 1) * 100 : null, day, t: null, live: false };
    if (!asof && quote?.p != null && (!day || quote.d >= day)) Object.assign(out, { p: quote.p, ch: quote.ch, day: quote.d, t: quote.t || null, live: !day || quote.d > day });
    out.mc = capK && out.p != null ? out.p * capK : null;
    return out;
  }
  // 증권사별 최신 목표가 평균 (build_naver 와 같은 식: 90일 안 리포트). reports 는 최신순
  function targets(reports, asof) {
    const rs = (reports || []).filter(r => !asof || (r.d <= asof && r.d >= shift(asof, -90)));
    const by = new Map();
    for (const r of rs) if (r.g && !by.has(r.b)) by.set(r.b, r.g);
    const g = [...by.values()];
    if (!g.length) return null;
    return { avg: Math.round(g.reduce((a, v) => a + v, 0) / g.length), hi: Math.max(...g), lo: Math.min(...g), n: g.length,
      up: rs.filter(r => r.g && r.pg && r.g > r.pg).length, dn: rs.filter(r => r.g && r.pg && r.g < r.pg).length };
  }
  // 전년 대비: 앞 값이 0 이하면 비율을 내지 않고 말로
  function yoy(prev, now) {
    if (prev == null || now == null) return { k: 'none' };
    if (prev <= 0) return { k: now > 0 ? 'turn' : now < prev ? 'wider' : 'narrow' };
    return now <= 0 ? { k: 'loss' } : { k: 'pct', v: now / prev - 1 };
  }
  // 이익 성장 탭의 한 종목 → 연도 열. 추정치 변화: 올해는 y0 의 b*, 내년은 y0, 내후년은 y1
  function estimates(s) {
    if (!s) return null;
    const fy0 = s.fy0, k0 = s.k?.y0 || {}, k1 = s.k?.y1 || {};
    const chg = (m, y) => (y === fy0 ? [k0[m]?.bw1, k0[m]?.bm1, k0[m]?.bm3] : y === fy0 + 1 ? [k0[m]?.w1, k0[m]?.m1, k0[m]?.m3]
      : y === fy0 + 2 ? [k1[m]?.w1, k1[m]?.m1, k1[m]?.m3] : [null, null, null]).map(v => v ?? null);
    const row = m => (s.s?.[m] || []).filter(x => x[0] >= fy0 - 1).map(([y, v, est]) => {
      const p = (s.s[m].find(x => x[0] === y - 1) || [])[1];
      return { y, v: v ?? null, est: !!est, yoy: yoy(p, v), chg: chg(m, y) };
    });
    return { fy0, op: row('op'), eps: row('eps'), rev: row('revenue') };
  }
  // 분기 실적: 그 분기 보고서가 기준일까지 접수된 것만 (접수번호 앞 8자리 = 접수일)
  function quarters(f, asof, n = 4) {
    if (!f?.q?.length) return [];
    const out = [];
    f.q.forEach((q, i) => {
      const no = f.rep?.[q], filed = no ? dash(no.slice(0, 8)) : null;
      if (asof && (!filed || filed > asof)) return;
      if (f.op?.[i] == null && f.rev?.[i] == null) return;
      out.push({ q: f.ql?.[i] || q, rev: f.rev?.[i] ?? null, op: f.op?.[i] ?? null, filed });
    });
    return out.slice(-n);
  }
  // 차트 날짜에 맞춘 누적 순매수 (억원). rows = stocks 파일의 flow: [날짜, 외국인, 기관, 개인, …] 최신순, 최근 20거래일
  function cumFlow(rows, days, asof) {
    const at = new Map(days.map((d, i) => [d, i]));
    const rs = (rows || []).filter(r => (!asof || r[0] <= asof) && at.has(int(r[0]))).reverse();
    if (rs.length < 2) return null;
    const mk = () => Array(days.length).fill(null), out = { from: rs[0][0], f: mk(), o: mk(), i: mk() };
    const sum = { f: 0, o: 0, i: 0 };
    for (const r of rs) {
      [['f', 1], ['o', 2], ['i', 3]].forEach(([k, c]) => { if (r[c] != null) { sum[k] += r[c]; out[k][at.get(int(r[0]))] = sum[k]; } });
    }
    return out;
  }
  // 바깥 링크는 정해 둔 출처만
  const HOSTS = ['dart.fss.or.kr', 'm.stock.naver.com', 'stock.pstatic.net', 'finance.naver.com', 't.me'];
  function allow(u) {
    try { const x = new URL(u); return x.protocol === 'https:' && HOSTS.includes(x.hostname) ? x.href : null; } catch (e) { return null; }
  }
  // 공시 + 리포트 → 시간순 한 줄. 같은 문서 번호는 한 번만, 기준일 뒤 문서는 뺀다
  function events(dart, reports, asof) {
    const seen = new Set(), out = [];
    const add = x => { if (!x.date || (asof && x.date > asof) || seen.has(x.id)) return; seen.add(x.id); out.push(x); };
    for (const x of dart || []) {
      const fx = !!x.fx || /^\[?(기재|첨부)?정정/.test(x.t || '');
      add({ id: `d${x.no}`, type: 'dart', date: x.date, fx, x, url: allow(`https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${encodeURIComponent(x.no)}`) });
    }
    for (const r of reports || []) {
      const pool = r.src === 'pool', id = encodeURIComponent(r.id);
      add({ id: `${pool ? 'p' : 'n'}${r.id}`, type: 'rep', date: r.d, x: r, pool,
        url: allow(pool ? `https://t.me/DOC_POOL/${id}` : `https://m.stock.naver.com/research/company/${id}`), pdf: allow(r.pdf) });
    }
    return out.sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
  }
  // 보이는 구간 [from, to): len 개를 보되 끝에서 back 개 뒤로
  function view(n, len, back) {
    const l = Math.max(10, Math.min(len, n)), b = Math.max(0, Math.min(back, n - l));
    return { from: Math.max(0, n - b - l), to: n - b, len: l, back: b };
  }

  // ---------- 읽기 ----------
  let names = null;
  async function loadNames() {
    if (!names) names = new Map((await U.json('data/names.json')).map(r => [r[0], { n: r[1], mk: r[2] }]));
    return names;
  }
  const stock = c => get(`data/stocks/${c}.json`);
  const chart = c => get(`data/chart/${c}.json`);
  const dart = c => get(`data/dart/s/${c}.json`);
  const fund = c => get(`data/fund/${c}.json`);
  async function capK(c) {                         // 종목 파일이 없는 종목은 live_base.json [시장, 시총, 주가, …]
    const s = await stock(c).catch(() => null);
    if (s?.mc && s?.p) return s.mc / s.p;
    const b = (await get('data/live_base.json').catch(() => null))?.s?.[c];
    return b?.[1] && b?.[2] ? b[1] / b[2] : null;
  }
  async function quote(c) {
    const Q = await U.quotes(), x = Q?.m?.[c];
    return x?.[0] != null ? { d: Q.d, t: Q.t, p: x[0], ch: x[1] } : null;
  }
  const growth = a => dated('growth', a), flow = a => dated('flow', a), high = a => dated('high', a);

  return { dash, int, pickDay, cutChart, price, targets, yoy, estimates, quarters, cumFlow, allow, events, view,
    loadNames, stock, chart, dart, fund, capK, quote, growth, flow, high };
})();
