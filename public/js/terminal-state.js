// 종목 터미널의 선택 상태: 종목코드와 기준일. 주소는 terminal.html?code=005930&asof=YYYY-MM-DD (asof 가 없으면 최신)
// - 처음 여는 순서: 주소 → 마지막에 본 종목 → 관심목록 첫 종목 → 선택 안내
// - 고를 때마다 seq 를 올린다. 늦게 온 응답은 TState.live(sel) 로 걸러 버린다
// - 종목 상세 패널(stock.js)은 해시(#코드)를 쓰므로 여기서는 쿼리만 쓴다
const TState = (() => {
  const LAST = 'term.last';
  const CODE = /^[0-9A-Z]{6}$/;
  let cur = { code: null, asof: null, seq: 0 }, subs = [];

  const normCode = c => { const s = String(c ?? '').trim().toUpperCase(); return CODE.test(s) ? s : null; };
  // 실제로 있는 날짜만 (2026-02-30 같은 값은 버린다)
  function normDate(d) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(d || '')) return null;
    const t = new Date(`${d}T00:00:00Z`);
    return !Number.isNaN(t.getTime()) && t.toISOString().slice(0, 10) === d ? d : null;
  }
  const today = () => new Date(Date.now() + 9 * 36e5).toISOString().slice(0, 10);   // 서울 날짜

  // 주소 → { code, asof, bad: 잘못된 값 설명 | null }. 오늘 이후 기준일은 최신으로 본다
  function parse(search, now = today()) {
    const q = new URLSearchParams(search);
    const rc = q.get('code'), rd = q.get('asof');
    const code = normCode(rc), day = normDate(rd);
    const bad = rc && !code ? `종목코드 '${rc.slice(0, 12)}' 는 쓸 수 없는 형식입니다` : rd && !day ? `기준일 '${rd.slice(0, 12)}' 는 없는 날짜라 최신으로 엽니다` : null;
    return { code, asof: day && day < now ? day : null, bad, badCode: !!(rc && !code) };
  }
  const urlOf = s => {
    const q = new URLSearchParams();
    if (s.code) q.set('code', s.code);
    if (s.asof) q.set('asof', s.asof);
    return `${location.pathname}${q.toString() ? `?${q}` : ''}`;
  };
  const emit = () => { const sel = { ...cur }; subs.forEach(f => f(sel)); };

  function apply(next, how) {
    cur = { code: next.code, asof: next.asof || null, seq: cur.seq + 1 };
    if (cur.code) { try { localStorage.setItem(LAST, cur.code); } catch (e) { /* 저장 안 되는 브라우저 */ } }
    if (how === 'push') history.pushState(null, '', urlOf(cur));
    else if (how === 'replace') history.replaceState(null, '', urlOf(cur));
    emit();
  }
  // 사용자가 고름: 바뀐 것이 없으면 아무 일도 하지 않는다 (두 번 눌러도 기록이 쌓이지 않게)
  function select(patch) {
    const next = { code: cur.code, asof: cur.asof, ...patch };
    next.code = normCode(next.code);
    next.asof = normDate(next.asof);
    if (next.asof && next.asof >= today()) next.asof = null;
    if (!next.code || (next.code === cur.code && next.asof === cur.asof)) return false;
    apply(next, 'push');
    return true;
  }
  function start(watch = []) {
    const p = parse(location.search);
    let last = null;
    try { last = normCode(localStorage.getItem(LAST)); } catch (e) { /* 없음 */ }
    const code = p.code || (p.badCode ? null : last || normCode(watch[0]?.c));
    addEventListener('popstate', () => { const b = parse(location.search); apply(b, null); });   // 뒤로 가기는 상태만 되살린다
    apply({ code, asof: p.asof }, p.badCode ? null : 'replace');
    return p;
  }

  return { start, select, parse, normCode, normDate, today, on: f => subs.push(f), get: () => ({ ...cur }), live: s => s.seq === cur.seq };
})();
