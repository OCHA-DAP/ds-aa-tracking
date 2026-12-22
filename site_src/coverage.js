(function(){
'use strict';
const $ = id => document.getElementById(id), C = COV, NOW = C.now;
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num = v => v == null ? 'not available' : Math.round(v).toLocaleString('en-US');
const ppl = v => v == null ? '—' : v >= 9.95e6 ? (v / 1e6).toFixed(0) + 'M' : v >= 1e6 ? (v / 1e6).toFixed(1) + 'M' : v >= 1e3 ? Math.round(v / 1e3) + 'k' : String(Math.round(v));
const usd = v => v >= 1e7 ? '$' + Math.round(v / 1e6) + 'M' : v >= 1e6 ? '$' + (v / 1e6).toFixed(1).replace('.0', '') + 'M' : v >= 1e3 ? '$' + Math.round(v / 1e3) + 'k' : '$' + Math.round(v);
const pct = (a, b) => b ? Math.round(100 * a / b) + '%' : '—';
const cname = i => (C.ctry[i] || {}).n || i, plural = (n, w) => n + ' ' + w + (n === 1 ? '' : 's');
const STAT = {active: 'Active', updating: 'Being updated', development: 'In development', retired: 'Ended since'};
const FUND = {cerf: 'CERF', cbpf: 'Country funds', rhpf: 'Regional funds'};
const SEV = {1: ['Minimal', '#fdeee3'], 2: ['Stress', '#fbcfae'], 3: ['Severe', '#f39a63'], 4: ['Extreme', '#d2542a'], 5: ['Catastrophic', '#7f1d0f']};
const STEP = [1, 10e3, 50e3, 100e3, 250e3], STEPL = ['under 10,000', '10,000 to 50,000', '50,000 to 100,000', '100,000 to 250,000', 'over 250,000'];
const RAMP = {p: ['#ece4f3', '#cfb8df', '#ab86c5', '#8254a3', '#542a75'], t: ['#e0f0e2', '#b3d9b9', '#7dba88', '#458f56', '#1d5f30']};
const NIL = '#e4e7e9', LAND = '#f4f3f0', SEA = '#dfe8ed', AA = '#0077B8', AAD = '#005392';
// yes or no: [people there, people there and a framework]; FW: a framework area without them
const YES = {p: ['#cfb8df', '#542a75'], t: ['#b3d9b9', '#1d5f30']}, FW = '#3f93c9';
const FILLS = {s: 'Severity', p: 'People in need', t: 'People targeted'};
const S = {y: Math.max(...Object.keys(C.areas).map(Number).filter(y => C.years.includes(y)), C.years[0]) || NOW, fill: 's', money: 'pre', funds: {cerf: 1, cbpf: 1, rhpf: 1}, aa: 1, bin: 0, st: {active: 1, updating: 1, development: 0},
           hz: Object.fromEntries(Object.keys(C.hz).map(h => [h, 1])), only: {p: 0, t: 0, a: 0}, on: {aa: 1, hn: 1}, iso: null, by: 'country'};

// ---------- what counts under the switches
const allFunds = () => Object.values(S.funds).every(Boolean);
const sumFunds = o => Object.entries(o || {}).reduce((a, [k, v]) => a + (k === 'all' ? (allFunds() ? v : 0) : S.funds[k] ? v : 0), 0);
const rel = r => r.acts.reduce((a, x) => a + (x[2] === 'all' ? (allFunds() ? x[3] : 0) : S.funds[x[2]] ? x[3] : 0), 0);
// a framework of the year: its status and hazard ticked, and money from a ticked fund (all ticked: any)
function shown(){
  const out = []; if (!S.on.aa) return out;
  for (const f of C.fw) { const r = f.y[S.y]; if (!r || !S.hz[f.hz]) continue;
    if (r.st === 'retired' ? !S.st.active : !S.st[r.st]) continue;
    if (!allFunds() && !sumFunds(r.pre) && !rel(r)) continue;
    out.push({f, r, iso: f.iso, sc: r.sc == null ? null : C.scope[r.sc], sid: r.sc}); }
  return out; }
const moneyLabel = () => S.money === 'rel' ? 'Disbursed in ' + S.y : S.y >= NOW ? 'Pre-arranged, in place today' : 'Pre-arranged in ' + S.y;
const money = x => S.money === 'pre' ? sumFunds(x.r.pre) : S.money === 'rel' ? rel(x.r) : 0;
const areas = iso => S.on.hn ? (C.areas[S.y] || {})[iso] : undefined;
const hasPlan = i => !!(plan(i) || areas(i));
const plan = iso => S.on.hn ? (C.plans[S.y] || {})[iso] : undefined;
const planAreas = () => S.on.hn ? Object.keys(C.areas[S.y] || {}) : [];     // countries with figures by area
const aaMap = () => !!(S.on.aa && S.aa);                                     // the framework areas are drawn
const covOf = x => x.sc && !x.sc.apx ? x.sc.nat ? 'all' : (C.ov[`${S.y}|${x.iso}|${x.sid}`] || {}).a : null;
// how much of each plan area the shown frameworks of a country cover: Map(position in the record -> share)
function covered(iso, fs){
  const a = areas(iso), m = new Map(); if (!a) return m;
  fs.filter(x => x.iso === iso).forEach(x => { const c = covOf(x);
    if (c === 'all') a.i.forEach((_, j) => m.set(j, 1)); else (c || []).forEach(([j, v]) => m.set(j, Math.max(m.get(j) || 0, v))); });
  return m; }
const people = r => { let t = 0, d = 0, nt = 0, nd = 0; r.acts.forEach(a => { if (a[4] != null) { t += a[4]; nt++; } if (a[5] != null) { d += a[5]; nd++; } }); return {t: nt ? t : null, d: nd ? d : null}; };
let FS = [], CV = {};
function recount(){ FS = shown(); CV = {}; planAreas().forEach(i => { CV[i] = covered(i, FS); }); }

// ---------- geometry
let W = null; const FINE = {}, SHAPE = {};   // SHAPE[iso][layer] = Map(position -> {nm, up, coarse, fine})
let base = [], lines = {};
const map = AdaptiveMap($('cv-c'), {draw, hover, leave: () => tip(null), click, moved: () => { load(); hash(); }, ready: start}, 9.5);
function shape(iso, l, k){ const a = (SHAPE[iso] = SHAPE[iso] || {}), b = (a[l] = a[l] || new Map()); if (!b.has(k)) b.set(k, {k, l, iso}); return b.get(k); }
fetch('cov-world.json').then(r => { if (!r.ok) throw 0; return r.json(); }).then(j => { W = j;
  base = j.land.map(([c, n, rs]) => ({c, n, r: rs.map(x => map.ring(x, j.q))}));
  for (const t in j.lines) lines[t] = j.lines[t].map(x => map.ring(x, j.q));
  for (const iso in j.a) for (const l in j.a[iso]) for (const [k, rs] of j.a[iso][l]) shape(iso, l, k).coarse = rs.map(x => map.ring(x, j.q));
  load(); map.redraw(); }).catch(() => note('The map could not be loaded. The tables below hold the same figures.'));
function fetchFine(iso){ if (FINE[iso] || !W || !W.a[iso]) return; FINE[iso] = 1;
  fetch(`cov-${iso}.json`).then(r => { if (!r.ok) throw 0; return r.json(); }).then(j => { for (const l in j.l) for (const [k, nm, up, rs] of j.l[l])
    Object.assign(shape(iso, l, k), {nm, up, fine: rs.map(x => map.ring(x, j.q))}); FINE[iso] = 2; map.redraw(); }).catch(() => { delete FINE[iso]; }); }
function load(){ if (!W || map.view.z < 3.6) { if (S.iso) fetchFine(S.iso); return; }
  const R = map.frameRadius(); base.forEach(b => { if (W.a[b.c] && b.r.some(r => map.inFrame(r, R))) fetchFine(b.c); }); }
const rings = s => (map.view.z >= 3.6 && s.fine) || s.coarse || [];

// ---------- drawing
const ctx = $('cv-c').getContext('2d');
function hatch(col, gap, w){ const d = map.dpr || 1, c = document.createElement('canvas'), n = Math.round(gap * d); c.width = c.height = n;
  const x = c.getContext('2d'); x.strokeStyle = col; x.lineWidth = w * d; x.beginPath(); for (const o of [-n, 0, n]) { x.moveTo(o - 1, n + 1); x.lineTo(o + n + 1, -1); } x.stroke();
  const p = ctx.createPattern(c, 'repeat'); p.setTransform(new DOMMatrix().scale(1 / d)); return p; }
let HATCH = null, HD = 0;
const val = (a, k, j) => a[k] ? a[k][j] : null;
function colour(a, j){
  const v = val(a, S.fill, j);
  if (S.fill === 's') return v ? SEV[v][1] : null;
  if (v == null) return null; if (!v) return NIL; if (yesno()) return YES[S.fill][0];
  let k = 0; while (k < 4 && v >= STEP[k + 1]) k++;
  return RAMP[S.fill][k]; }
const yesno = () => !!(S.on.hn && S.bin && 'pt'.includes(S.fill));
function passes(a, j, iso){ return !(S.only.p && !(val(a, 'p', j) > 0)) && !(S.only.t && !(val(a, 't', j) > 0)) && !(S.only.a && S.on.aa && !(CV[iso] && CV[iso].get(j) >= .1)); }
let bubbles = [], HOT = null;
function draw(){
  const v = map.view, d = map.dpr, R = map.frameRadius();
  ctx.setTransform(d, 0, 0, d, 0, 0); ctx.clearRect(0, 0, v.W, v.H);
  const near = v.z >= 3.6; if (HD !== d + '' + near) { HATCH = hatch('rgba(0,83,146,.75)', near ? 7 : 4, near ? 1.3 : .8); HD = d + '' + near; }
  ctx.lineJoin = 'round';
  // the world's edge is in view only at the widest zooms; past them the sea fills the frame
  ctx.fillStyle = SEA; if (v.t > 0) ctx.fillRect(0, 0, v.W, v.H); else { ctx.beginPath(); map.traceWorld(ctx); ctx.fill(); }
  const path = rs => { let n = 0; rs.forEach(r => { if (map.inFrame(r, R)) { map.traceRing(ctx, r); n++; } }); return n; };
  ctx.beginPath(); base.forEach(b => path(b.r)); ctx.fillStyle = LAND; ctx.fill('evenodd'); ctx.strokeStyle = LAND; ctx.lineWidth = .6; ctx.stroke();
  // the plans' areas, one path per colour; a stroke of the same colour closes the seams between them
  const by = new Map(), edges = [];
  for (const iso of planAreas()) { const a = areas(iso), L = (SHAPE[iso] || {})[a.L]; if (!L) continue;
    a.i.forEach((k, j) => { const s = L.get(k); if (!s || !passes(a, j, iso)) return; const c = colour(a, j);
      if (c) { if (!by.has(c)) by.set(c, []); by.get(c).push(s); } edges.push(s); }); }
  by.forEach((ss, c) => { ctx.beginPath(); ss.forEach(s => path(rings(s))); ctx.fillStyle = c; ctx.fill('evenodd'); ctx.strokeStyle = c; ctx.lineWidth = .7; ctx.stroke(); });
  const seams = () => { if (v.z >= 3.6) { ctx.beginPath(); edges.forEach(s => path(rings(s))); ctx.strokeStyle = 'rgba(255,255,255,.75)'; ctx.lineWidth = v.z > 5 ? .8 : .4; ctx.stroke(); } };
  const yn = yesno() && aaMap(); if (!yn) seams();
  // where the frameworks work: hatched, with an outline; as yes or no, in plain colours
  if (aaMap()) { const on = [], dash = [], nat = new Set(), un = new Set();
    FS.forEach(x => { if (!x.sc || x.sc.apx) { un.add(x.iso); return; } if (x.sc.nat) nat.add(x.iso);
      x.sc.u.forEach(([l, k]) => { const s = ((SHAPE[x.iso] || {})[l] || new Map()).get(k); if (s) (x.r.st === 'development' ? dash : on).push(s); }); });
    const land = i => (base.find(b => b.c === i) || {r: []}).r;
    if (on.length || nat.size || dash.length) { ctx.beginPath(); [...on, ...dash].forEach(s => path(rings(s))); nat.forEach(i => path(land(i)));
      if (yesno()) { ctx.save();   // for a whole country, the plan areas past its drawn coast count too
        nat.forEach(i => { const q = areas(i), L = q && (SHAPE[i] || {})[q.L]; if (L) q.i.forEach(k => { const s = L.get(k); if (s) path(rings(s)); }); }); ctx.clip(); ctx.fillStyle = FW; ctx.fillRect(0, 0, v.W, v.H);
        const [c, both] = YES[S.fill]; ctx.beginPath(); (by.get(c) || []).forEach(s => path(rings(s))); ctx.fillStyle = both; ctx.fill('evenodd'); ctx.strokeStyle = both; ctx.lineWidth = .7; ctx.stroke(); ctx.restore(); }
      else { if (!S.on.hn) { ctx.fillStyle = 'rgba(100,189,234,.45)'; ctx.fill(); } ctx.fillStyle = HATCH; ctx.fill(); } }
    if (yn) seams();
    ctx.strokeStyle = AAD; ctx.lineWidth = v.z > 4 ? 1.7 : 1;
    ctx.beginPath(); on.forEach(s => path(rings(s))); nat.forEach(i => path(land(i))); ctx.stroke();
    ctx.setLineDash([5, 3]); ctx.beginPath(); dash.forEach(s => path(rings(s))); ctx.stroke();
    ctx.setLineDash([2, 3]); ctx.beginPath(); un.forEach(i => { if (!nat.has(i)) path(land(i)); }); ctx.stroke(); ctx.setLineDash([]); }
  // the UN's boundary lines, in its own styles
  for (const [t, dsh, w] of [['1', [], .8], ['2', [], .8], ['3', [5, 3], .9], ['4', [1.5, 2.5], 1.1]]) {
    ctx.beginPath(); (lines[t] || []).forEach(r => { if (map.inFrame(r, R)) map.traceLine(ctx, r); }); ctx.setLineDash(dsh); ctx.strokeStyle = '#7c868b'; ctx.lineWidth = w; ctx.stroke(); }
  ctx.setLineDash([]);
  if (v.t === 0) { ctx.beginPath(); map.traceWorld(ctx); ctx.strokeStyle = '#b9c2c6'; ctx.lineWidth = 1; ctx.stroke(); }
  if (HOT) { ctx.beginPath(); path(rings(HOT)); ctx.strokeStyle = '#111'; ctx.lineWidth = 2; ctx.stroke(); }
  drawMoney(v); }
function drawMoney(v){
  bubbles = [];
  const sum = {}; FS.forEach(x => { const m = money(x); if (m) sum[x.iso] = (sum[x.iso] || 0) + m; });
  const put = [], big = v.z > 4.6, k = v.W < 600 ? .7 : 1;
  if (S.money !== 'off') Object.entries(sum).sort((a, b) => b[1] - a[1]).forEach(([iso, m]) => { const c = (C.ctry[iso] || {}).c; if (!c) return;
    const p = map.projectLL(c[1], c[0]); if (!p) return; const X = map.scrX(p[0]), Y = map.scrY(p[1]), r = big ? 0 : Math.max(5, Math.sqrt(m / 1e6) * 3.6 * k);
    if (X < -60 || Y < -60 || X > v.W + 60 || Y > v.H + 60) return; put.push({iso, X, Y, r, m}); });
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  const col = S.money === 'pre' ? '#002E6E' : '#27833A', boxes = put.filter(b => b.r).map(b => [b.X - b.r, b.Y - b.r, b.X + b.r, b.Y + b.r, b.iso]);
  put.forEach(b => { const t = usd(b.m); ctx.font = '500 12px Roboto, Arial, sans-serif'; const w = ctx.measureText(t).width;
    if (b.r) { ctx.beginPath(); ctx.arc(b.X, b.Y, b.r, 0, 7); ctx.globalAlpha = .84; ctx.fillStyle = col; ctx.fill(); ctx.globalAlpha = 1; ctx.strokeStyle = '#fff'; ctx.lineWidth = 1.5; ctx.stroke(); }
    if (b.r * 2 > w + 3) { ctx.fillStyle = '#fff'; ctx.fillText(t, b.X, b.Y + .5); }
    else { const y = b.r ? b.Y + b.r + 8 : b.Y, q = [b.X - w / 2 - 3, y - 8, b.X + w / 2 + 3, y + 8, b.iso];
      if (!boxes.some(o => o[4] !== b.iso && q[0] < o[2] && q[2] > o[0] && q[1] < o[3] && q[3] > o[1])) { boxes.push(q);
        if (big) { ctx.fillStyle = col; ctx.beginPath(); ctx.roundRect(q[0] - 3, q[1] - 2, w + 12, 20, 4); ctx.fill(); ctx.fillStyle = '#fff'; }
        else { ctx.strokeStyle = 'rgba(255,255,255,.95)'; ctx.lineWidth = 3; ctx.strokeText(t, b.X, y); ctx.fillStyle = col; }
        ctx.fillText(t, b.X, y); } }
    bubbles.push([b.X, b.Y, Math.max(b.r, big ? 14 : 9), b.iso, b.m]); });
  // country names, for the countries with a framework or a plan, where there is room
  ctx.font = '500 12px "Roboto Condensed", Arial, sans-serif';
  if (v.z > 2.7) new Set([...FS.map(x => x.iso), ...planAreas()]).forEach(iso => { const c = (C.ctry[iso] || {}).c; if (!c) return; const p = map.projectLL(c[1], c[0]); if (!p) return;
    const X = map.scrX(p[0]), b = put.find(o => o.iso === iso), Y = map.scrY(p[1]) - (b ? Math.max(b.r, 11) + 9 : 0), n = cname(iso), w = ctx.measureText(n).width, q = [X - w / 2 - 2, Y - 7, X + w / 2 + 2, Y + 7, iso];
    if (boxes.some(o => o[4] !== iso && q[0] < o[2] && q[2] > o[0] && q[1] < o[3] && q[3] > o[1])) return; boxes.push(q);
    ctx.strokeStyle = 'rgba(255,255,255,.95)'; ctx.lineWidth = 3; ctx.strokeText(n, X, Y); ctx.fillStyle = '#262626'; ctx.fillText(n, X, Y); }); }

// ---------- hover and click
const within = (s, ll) => s.r ? odd(s.r, ll) : odd(rings(s), ll);
function odd(rs, ll){ let n = 0; for (const r of rs) if (map.holds(r, ll[0], ll[1])) n++; return n % 2 === 1; }
function at(x, y){
  const ll = map.toLL(x, y); if (!ll || !W) return null;
  const b = base.find(q => within(q, ll)); let iso = b && b.c, hit = null, j = -1;
  const near = iso ? [iso, ...Object.keys(SHAPE).filter(i => i !== iso)] : Object.keys(SHAPE);
  for (const i of near) { const a = areas(i), L = a && (SHAPE[i] || {})[a.L]; if (!L) continue;
    const m = a.i.findIndex(k => { const s = L.get(k); return s && within(s, ll); });
    if (m >= 0) { iso = i; j = m; hit = L.get(a.i[m]); break; } }
  // the framework areas under the point, whether or not the plan has an area there
  const fw = FS.filter(f => f.iso === iso && f.sc && !f.sc.apx && (f.sc.nat || f.sc.u.some(([l, k]) => { const s = ((SHAPE[iso] || {})[l] || new Map()).get(k); return s && within(s, ll); })));
  if (!hit && fw.length) for (const f of fw) { const u = f.sc.u.find(([l, k]) => { const s = ((SHAPE[iso] || {})[l] || new Map()).get(k); return s && within(s, ll); }); if (u) { hit = SHAPE[iso][u[0]].get(u[1]); break; } }
  return iso ? {iso, j, hit, fw} : null; }
const kv = rows => `<dl class='cv-kv'>${rows.filter(Boolean).map(([a, b]) => `<dt>${a}</dt><dd>${b}</dd>`).join('')}</dl>`;
function fwRows(x){ const p = people(x.r), past = S.y <= NOW;
  return kv([['People covered', num(x.r.cov)], Object.keys(x.r.pre).length ? ['Pre-arranged', usd(sumFunds(x.r.pre))] : null,
    past ? ['Disbursed in ' + S.y, rel(x.r) ? usd(rel(x.r)) : x.r.acts.length ? '—' : 'none'] : null,
    x.r.acts.length ? ['Targeted by activations', num(p.t)] : null, x.r.acts.length ? ['Reached', p.d == null ? 'not reported yet' : num(p.d)] : null]); }
const fwHead = x => `<b>${esc(x.f.hl)}</b> <span class='cv-badge'>${STAT[x.r.st]}</span>`;
function areaRows(iso, j){ const a = areas(iso), v = k => val(a, k, j);
  return kv([['People in need', num(v('p'))], ['People targeted', num(v('t'))], a.q ? ['Prioritised', num(v('q'))] : null, a.r ? ['Reached', num(v('r'))] : null,
    ['Severity', v('s') ? `${v('s')}, ${SEV[v('s')][0]}` : 'not available']]); }
let last = null;
function tip(h, x, y){
  const t = $('cv-tip'), hot = h && h.hit || null; if (hot !== HOT) { HOT = hot; map.redraw(); }
  $('cv-c').classList.toggle('hit', !!(h && h.click)); if (!h || !h.html) { t.hidden = true; last = null; return; }
  if (last !== h.key) { t.innerHTML = h.html; last = h.key; } t.hidden = false;
  const W_ = map.view.W, H_ = map.view.H, w = t.offsetWidth, H = t.offsetHeight;
  t.style.left = Math.max(4, x + 16 + w > W_ ? x - w - 14 : x + 16) + 'px'; t.style.top = Math.max(4, Math.min(H_ - H - 4, y + 12)) + 'px'; }
function describe(x, y){
  const b = [...bubbles].reverse().find(q => Math.hypot(q[0] - x, q[1] - y) <= q[2]);
  if (b) { const fs = FS.filter(f => f.iso === b[3] && money(f)); return {click: 1, iso: b[3], key: 'b' + b[3] + S.y + S.money, html: `<h4>${esc(cname(b[3]))}</h4><div class='u'>${moneyLabel()}</div>` + kv(fs.map(f => [esc(f.f.hl), usd(money(f))]).concat(fs.length > 1 ? [['Total', usd(b[4])]] : []))}; }
  const h = at(x, y); if (!h) return null;
  const a = areas(h.iso), known = hasPlan(h.iso) || FS.some(f => f.iso === h.iso); if (!known) return null;
  const s = h.hit; let html = `<h4>${esc(s && s.nm || cname(h.iso))}</h4><div class='u'>${esc([s && s.nm && s.up && s.up !== s.nm ? s.up : '', s && s.nm ? cname(h.iso) : '', S.y].filter(Boolean).join(', '))}${a && a.pre && h.j >= 0 ? ' · preliminary' : ''}</div>`;
  html += h.j >= 0 ? areaRows(h.iso, h.j) : !S.on.hn ? (h.fw.length || FS.some(f => f.iso === h.iso && (!f.sc || f.sc.apx)) ? '' : '<div>No framework area here.</div>') : `<div>${!hasPlan(h.iso) ? 'No needs and response plan in ' + S.y + '.' : a ? 'The plan has no figures for this area.' : 'This page has no figures by area here for ' + S.y + '.'}</div>`;
  h.fw.forEach(f => { const c = covOf(f), sh = h.j >= 0 && Array.isArray(c) ? (c.find(q => q[0] === h.j) || [0, 0])[1] : 1;
    html += `<div class='f'>${fwHead(f)}<div class='u'>${f.sc.nat ? 'whole country' : sh < 1 ? `covers about ${Math.round(sh * 100)}% of this area's land` : 'covers this area'} · figures for the whole framework</div>${fwRows(f)}</div>`; });
  FS.filter(f => f.iso === h.iso && (!f.sc || f.sc.apx)).forEach(f => { html += `<div class='f'>${fwHead(f)}<div class='u'>its areas are not recorded in the tracker</div>${fwRows(f)}</div>`; });
  return {...h, click: S.iso !== h.iso, key: h.iso + h.j + (s ? s.l + '/' + s.k + (s.nm ? 1 : 0) : '') + S.y + h.fw.length, html}; }
function hover(x, y){ tip(describe(x, y), x, y); }
// a click goes to the country; inside it, on a touch screen, a tap shows the area
function click(x, y, e){ const h = describe(x, y); if (!h) { tip(null); return; }
  if (S.iso !== h.iso) { tip(null); go(h.iso); } else if (e.pointerType !== 'mouse') tip(h, x, y); }
function go(iso, ms){ S.iso = iso; side(); hash(); const b = iso && (C.ctry[iso] || {}).bb; if (iso) fetchFine(iso);
  if (b) map.fitBox(b, 8, ms); else map.fly({lon: 15, lat: 0, z: map.minZoom()}, ms); }

// ---------- the panel
function lines_(iso){ const a = areas(iso), p = plan(iso), out = []; if (!a) return out;
  const tot = [...(a.p || []), ...a.un.map(u => u[1])].reduce((s, v) => s + (v || 0), 0);
  if (p && p[0] && a.p && Math.abs(tot / p[0] - 1) > .05) out.push(`The areas add up to ${ppl(tot)} people in need; the plan states ${ppl(p[0])}.`);
  if (a.un.length) out.push(`${plural(a.un.length, 'plan area')} could not be placed on the map: ${a.un.map(u => esc(u[0]) + (u[1] ? ` (${ppl(u[1])})` : '')).join(', ')}.`);
  if (a.pre) out.push('The area figures are preliminary.');
  return out; }
function side(){
  const el = $('cv-side');
  if (!S.on.aa && !S.on.hn) { el.innerHTML = `<h2>${S.iso ? esc(cname(S.iso)) : S.y}</h2><p>Frameworks and plans are both switched off.</p>`; return; }
  if (!S.iso && !S.on.aa) { const is = [...new Set([...Object.keys(C.plans[S.y] || {}), ...planAreas()])].sort((a, b) => cname(a).localeCompare(cname(b)));
    el.innerHTML = `<h2>${S.y}</h2><div class='m'>People in need. Choose a country to go to it.</div><ul class='cv-list'>` + is.map(i => `<li><button type='button' data-iso='${i}'>${esc(cname(i))}<span>${ppl((plan(i) || [])[0])}</span></button></li>`).join('') + '</ul>'; return; }
  if (!S.iso) { const by = {}; FS.forEach(x => { (by[x.iso] = by[x.iso] || []).push(x); });
    el.innerHTML = `<h2>${S.y}</h2><div class='m'>${plural(FS.length, 'framework')} in ${Object.keys(by).length} countries. Choose one to go to it.</div><ul class='cv-list'>` +
      Object.keys(by).sort((a, b) => cname(a).localeCompare(cname(b))).map(i => `<li><button type='button' data-iso='${i}'>${esc(cname(i))}<span>${esc(by[i].map(x => x.f.hl).join(', '))}</span></button></li>`).join('') + '</ul>'; return; }
  const p = plan(S.iso), a = areas(S.iso), fs = FS.filter(x => x.iso === S.iso), cv = CV[S.iso];
  let h = `<button type='button' class='cv-back' data-iso=''>← All countries</button><h2>${esc(cname(S.iso))}</h2><div class='m'>${S.y}</div>`;
  if (S.on.hn) h += '<h3>Needs and response plan</h3>';
  if (!S.on.hn) ; else if (p) { const q = coverOf(S.iso, 'p', p[0]); h += kv([['People in need', num(p[0])], ['People targeted', num(p[1])], p[2] ? ['Reached', num(p[2])] : null, fs.length ? ['In need in framework areas', !q || (q.x && !q.f && !q.q) ? 'not known' : ppl(q.f) + (q.q ? `, and ${ppl(q.q)} in areas partly covered` : '') + (q.x ? ', rest not known' : '')] : null]);
    if (!a) h += `<p class='m'>No figures by area for ${S.y}.</p>`; lines_(S.iso).forEach(t => { h += `<p class='m'>${t}</p>`; }); }
  else h += a ? `<p>The plan's national figures are not in our records, only figures by area. It is left out of the charts.</p>` : `<p>No humanitarian needs and response plan in ${S.y}.</p>`;
  if (S.on.aa) h += `<h3>Frameworks</h3>` + (fs.length ? fs.map(x => { const o = S.on.hn && (C.ov[`${S.y}|${x.iso}|${x.sid}`] || {}).u, s = x.sc;
    const where = !s || s.apx ? 'Its areas are not recorded in the tracker.' : wide(x) ? wideName(x) + (s.nat && s.u.length ? `, with ${plural(s.u.length, 'priority area')}` : '') + planIn(x) + '.' : plural(s.u.length, 'area') + (o ? standing(x) : '') + '.';
    return `<div class='fw'>${fwHead(x)}<div class='m'>Version ${esc(x.r.v || '—')}${x.r.vu ? ', valid until ' + esc(x.r.vu) : ''}</div><div>${where}</div>${s && s.miss.length && !s.nat ? `<div class='m'>Not found on the map: ${esc(s.miss.join(', '))}</div>` : ''}${fwRows(x)}${x.f.page ? `<a href='${esc(x.f.page)}'>Framework page</a>` : ''}</div>`; }).join('') : `<p>None shown for ${S.y}.</p>`);
  el.innerHTML = h; el.scrollTop = 0; }
const unitName = (x, k) => { const [l, i] = x.sc.u[k], s = ((SHAPE[x.iso] || {})[l] || new Map()).get(i); return (NAMES[x.iso + l + i] || (s && s.nm) || '?'); };
const NAMES = Object.fromEntries(C.names || []);
// a framework for the whole country, or a zone: how many of the plan's areas in it have people in need
function planIn(x){ const a = areas(x.iso), c = covOf(x); if (!a || !a.p || !c) return ''; const js = c === 'all' ? a.i.map((_, j) => j) : c.map(q => q[0]);
  const k = js.filter(j => a.p[j] > 0).length, nl = (C.ov[`${S.y}|${x.iso}|${x.sid}`] || {}).nl || 0;
  return js.length ? `: ${k} areas with people in need` + (js.length - k ? `, ${js.length - k} with nobody in need` : '') + (nl ? `, ${nl} the plan does not list` : '') : ''; }
const wide = x => x.sc.nat || (x.sc.u[0] || [''])[0][0] === 'z';
const wideName = x => x.sc.nat ? 'Whole country' : unitName(x, 0).replace(/^t/, 'T');
function count(x){ if (!S.on.hn || (x.sc && wide(x))) return null; const o = (C.ov[`${S.y}|${x.iso}|${x.sid}`] || {}).u; if (!o) return null; const c = {2: [], 1: [], 0: [], '-1': []}; o.forEach((v, k) => c[v].push(k)); return c; }
function standing(x){ const c = count(x), out = c[0].map(k => unitName(x, k)), no = c[-1].map(k => unitName(x, k)); return (c[2].length ? `, ${c[2].length} with people in need` : '') + (c[1].length ? `, ${c[1].length} inside a larger plan area with people in need` : '') + (out.length ? `, ${out.length} with nobody in need (${esc(out.join(', '))})` : '') + (no.length ? `, ${no.length} the plan does not list (${esc(no.join(', '))})` : ''); }

// ---------- figures under the map
// people in need (or targeted) in areas the frameworks cover, wholly or in part, from the plan's areas
function share(iso, k){ const a = areas(iso), m = CV[iso]; k = k || 'p'; if (!a || !a[k]) return null;
  let full = 0, part = 0, tot = a.un.reduce((s, u) => s + (u[k === 'p' ? 1 : 2] || 0), 0);
  a[k].forEach((v, j) => { tot += v || 0; const c = m.get(j) || 0; if (c >= .9) full += v || 0; else if (c >= .1) part += v || 0; }); return {full, part, tot}; }
// the part of a plan's national figure n that the shown frameworks cover: {f: wholly, q: partly, x: not
// known}. The shares come from the areas; a framework for the whole country covers all of it
function coverOf(i, k, n){ const fs = FS.filter(x => x.iso === i); n = n || 0;
  if (!fs.length) return {f: 0, q: 0, x: 0};
  if (fs.some(x => x.sc && x.sc.nat && !x.sc.apx)) return {f: n, q: 0, x: 0};
  const z = share(i, k); if (!z || !z.tot) return null;
  const f = Math.min(1, z.full / z.tot) * n, q = Math.min(1, z.part / z.tot) * n; return {f, q, x: fs.some(x => !x.sc || x.sc.apx) ? n - f - q : 0}; }
function stats(){
  $('cv-sec-hn').hidden = !S.on.hn; $('cv-sec-aa').hidden = !S.on.aa; if (S.on.hn) planStats(); if (S.on.aa) fwStats(); }
function planStats(){
  const aa = S.on.aa;
  const isos = Object.keys(C.plans[S.y] || {}).filter(i => (plan(i) || [])[0]), rows = isos.map(i => { const p = plan(i);
    return {i, n: cname(i), g: C.ctry[i].r, p: p[0], t: p[1] || 0, ps: coverOf(i, 'p', p[0]), ts: coverOf(i, 't', p[1])}; });
  const add = (n, rs) => { const o = {n, p: 0, t: 0, k: rs.length, ps: {f: 0, q: 0, x: 0}, ts: {f: 0, q: 0, x: 0}}; rs.forEach(r => { o.p += r.p; o.t += r.t; for (const [a, b] of [['ps', 'p'], ['ts', 't']]) if (r[a]) { o[a].f += r[a].f; o[a].q += r[a].q; o[a].x += r[a].x || 0; } else o[a].x += r[b]; }); return o; };
  const all = add('All plans', rows), reg = {}; rows.forEach(r => (reg[r.g] = reg[r.g] || []).push(r));
  const list = S.by === 'country' ? rows : S.by === 'region' ? Object.entries(reg).map(([g, r]) => add(g, r)) : [all];
  list.sort((a, b) => b.p - a.p);
  $('cv-h1').textContent = `People in the ${S.y} needs and response plans`;
  $('cv-p1').textContent = rows.length ? `Humanitarian needs and response plans only (${plural(rows.length, 'plan')}). Flash appeals and regional plans are not included.${aa ? ' The figures follow the frameworks ticked above.' : ''}` : `No plan figures for ${S.y}.`;
  const natl = rows.filter(r => r.ps && FS.some(x => x.iso === r.i && x.sc && x.sc.nat && !x.sc.apx)).reduce((s, r) => s + r.ps.f, 0), inAA = all.ps.f, k = rows.filter(r => FS.some(x => x.iso === r.i)).length;
  $('cv-tiles').innerHTML = !rows.length ? '' : [[ppl(all.p), 'people in need'], [ppl(all.t), 'people targeted by the plans'], !aa ? [String(rows.length), 'plans'] : [ppl(inAA) + ` (${pct(inAA, all.p)})`, 'in need in areas a framework covers' + (all.ps.q ? `, and ${ppl(all.ps.q)} in areas partly covered` : '') + (all.ps.x > 0 ? `, and not known for ${ppl(all.ps.x)}` : '') + (natl ? `. ${ppl(natl)} of the covered are in countries where a framework covers the whole country` : '')], aa && [`${k} of ${rows.length}`, 'plans in a country with a framework']].filter(Boolean).map(tile).join('');
  const mx = Math.max(1, ...list.map(r => r.p)), wd = v => `calc((100% - 64px) * ${(v / mx).toFixed(4)})`;
  const bar = (tot, s, col, lab) => { const seg = !aa ? [[tot, col[0], '']] : [[s ? s.f : 0, col[0], 'in areas a framework covers'], [s ? s.q : 0, col[1], 'in areas partly covered'], [s ? s.x || 0 : tot, col[3], 'overlap not known']], rest = tot - seg.reduce((a, q) => a + q[0], 0); if (aa) seg.splice(2, 0, [rest, col[2], 'elsewhere']);
    return `<div class='cv-row' data-t='${esc(`<b>${esc(lab)}</b>` + kv([['Total', num(tot)], ...seg.filter(q => q[2] && q[0] > 0.5).map(q => [q[2], ppl(q[0])])]))}'>${seg.filter(q => q[0] / mx > .0005).map(q => `<span class='x' style='width:${wd(q[0])};background:${q[1]}'></span>`).join('')}<em>${ppl(tot)}</em></div>`; };
  const P = ['#7a4fa0', '#b79bcb', '#e1d8e8', 'repeating-linear-gradient(135deg,#e1d8e8 0 3px,#fff 3px 6px)'], T = ['#2f7a45', '#86bf90', '#d3e6d6', 'repeating-linear-gradient(135deg,#cfe3d2 0 3px,#fff 3px 6px)'];
  $('cv-key').innerHTML = !rows.length ? '' : (!aa ? [[P[0], 'In need'], [T[0], 'Targeted']] : [[P[0], 'In need, in areas a framework covers'], [P[1], 'partly covered'], [P[2], 'elsewhere'], [T[0], 'Targeted, in areas a framework covers'], [T[1], 'partly covered'], [T[2], 'elsewhere'], [P[3], 'overlap not known']]).map(q => `<span><i style='background:${q[0]}'></i>${q[1]}</span>`).join('');
  $('cv-chart').innerHTML = `<div class='cv-ch'>` + list.map(r => `<div class='n'>${r.i ? `<button type='button' data-iso='${r.i}'>${esc(r.n)}</button>` : esc(r.n)}</div><div class='b'>${bar(r.p, r.ps, P, r.n + ', people in need')}${r.t ? bar(r.t, r.ts, T, r.n + ', people targeted') : ''}</div>`).join('') + '</div>';
  }
// the frameworks, beside the plans when those are on
function fwStats(){
  const hn = S.on.hn, inP = FS.filter(x => plan(x.iso)), noP = FS.filter(x => !plan(x.iso)), sumc = l => l.reduce((s, x) => s + (x.r.cov || 0), 0), cs = FS.map(count);
  let out = 0, inn = 0, big = 0; cs.forEach(c => { if (c) { inn += c[2].length; big += c[1].length; out += c[0].length + c[-1].length; } });
  $('cv-h2').textContent = hn ? `Frameworks inside and outside the ${S.y} plans` : `Frameworks in ${S.y}`;
  $('cv-p2').textContent = (hn ? 'A framework can be in a country with no plan, or in areas of a country where the plan counts nobody in need. ' : '') + 'People covered is what a framework plans for if it activates; people covered by two frameworks count twice.';
  $('cv-tiles2').innerHTML = (!hn ? [[String(FS.length), 'frameworks in ' + (n => n === 1 ? '1 country' : n + ' countries')(new Set(FS.map(x => x.iso)).size)], [ppl(sumc(FS)), 'people covered']] : [[`${inP.length} of ${FS.length}`, `frameworks in a country with a plan, covering ${ppl(sumc(inP))} people`], [String(noP.length), `frameworks in a country without one, covering ${ppl(sumc(noP))} people`], [inn + out + big ? String(out) : '—', inn + out + big ? `of ${inn + out + big} framework areas compared have nobody in need, or are not listed, in the plan` : `no framework areas to compare in ${S.y}`]]).map(tile).join('');
  $('cv-tab').innerHTML = `<table><thead><tr><th>Country</th><th>Framework</th><th>Status</th><th class='r'>Pre-arranged</th><th class='r'>Disbursed in ${S.y}</th><th class='r'>People covered</th><th class='r'>Targeted by activations</th><th class='r'>Reached</th>${hn ? '<th>Where it stands in the plan</th>' : ''}</tr></thead><tbody>` +
    [...FS].sort((a, b) => !!plan(b.iso) - !!plan(a.iso) || cname(a.iso).localeCompare(cname(b.iso))).map(x => { const c = count(x), p = people(x.r), a = areas(x.iso);
      const w = !hn ? '' : !plan(x.iso) ? 'No plan in this country' : !x.sc || x.sc.apx ? 'Framework areas not recorded' : wide(x) ? wideName(x) + planIn(x) : !a ? 'Plan has no area figures' : c ? plural(x.sc.u.length, 'area') + standing(x) : '—', d = v => v ? usd(v) : '—';
      return `<tr><td>${esc(cname(x.iso))}</td><td>${esc(x.f.hl)}</td><td>${STAT[x.r.st]}</td><td class='r'>${d(sumFunds(x.r.pre))}</td><td class='r'>${d(rel(x.r))}</td><td class='r'>${x.r.cov == null ? '—' : num(x.r.cov)}</td><td class='r'>${p.t == null ? '—' : num(p.t)}</td><td class='r'>${p.d == null ? '—' : num(p.d)}</td>${hn ? `<td>${w}</td>` : ''}</tr>`; }).join('') + '</tbody></table>'; }
$('cv-chart').addEventListener('pointermove', e => { const r = e.target.closest('.cv-row'), t = $('cv-bt'); t.hidden = !r; if (!r) return; t.innerHTML = r.dataset.t;
  t.style.left = Math.min(e.clientX + 14, innerWidth - 290) + 'px'; t.style.top = Math.min(e.clientY + 14, innerHeight - t.offsetHeight - 8) + 'px'; });
$('cv-chart').addEventListener('pointerleave', () => { $('cv-bt').hidden = true; });
const tile = ([v, l]) => `<div class='cv-tile'><div class='v'>${v}</div><div class='l'>${l}</div></div>`;

// ---------- controls
function seg(id, items, get, set, na){ const el = $(id); el.innerHTML = items.map(([k, t]) => `<button type='button' data-k='${k}'>${t}</button>`).join('');
  const sync = () => el.querySelectorAll('button').forEach(b => { const on = b.dataset.k === String(get()); b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); b.classList.toggle('na', !!(na && na(b.dataset.k))); });
  el.addEventListener('click', e => { const b = e.target.closest('button'); if (b) { set(b.dataset.k); update(); } }); SYNC.push(sync); }
function ticks(id, items, obj){ $(id).innerHTML = items.map(([k, t]) => `<label class='cv-ck'><input type='checkbox' data-k='${k}' ${obj[k] ? 'checked' : ''}>${esc(t)}</label>`).join('');
  $(id).addEventListener('change', e => { obj[e.target.dataset.k] = e.target.checked ? 1 : 0; update(); });
  SYNC.push(() => $(id).querySelectorAll('input').forEach(i => { i.checked = !!obj[i.dataset.k]; })); }
const SYNC = [], hasFill = k => Object.values(C.areas[S.y] || {}).some(a => a[k]);
function note(t){ const n = $('cv-note'); n.hidden = !t; n.textContent = t || ''; }
function legend(){
  const r = (c, t) => `<div class='r'><span class='s' style='background:${c}'></span>${t}</div>`; let h = '';
  if (S.on.hn && S.fill === 's' && hasFill('s')) h += '<b>Severity of needs, all sectors</b>' + [1, 2, 3, 4, 5].map(k => r(SEV[k][1], `${k}, ${SEV[k][0]}`)).join('');
  const w = S.fill === 't' ? 'Targeted' : 'In need', nob = S.fill === 't' ? 'Nobody targeted' : 'Nobody in need';
  const aa = aaMap(); if (yesno() && (aa || hasFill(S.fill))) h += `<b>${FILLS[S.fill]}, yes or no</b>` + (hasFill(S.fill) ? (aa ? r(YES[S.fill][1], w + ', in a framework area') : '') + r(YES[S.fill][0], w + (aa ? ', no framework there' : '')) + (aa ? r(FW, `Framework area, ${nob.toLowerCase()} or no plan figures`) : '') + r(NIL, nob + (aa ? ', no framework there' : '')) : aa ? r(FW, 'Framework area') : '');
  else if (S.on.hn && !yesno() && 'pt'.includes(S.fill) && hasFill(S.fill)) h += `<b>${FILLS[S.fill]}, by area</b>` + r(NIL, 'nobody') + STEPL.map((t, k) => r(RAMP[S.fill][k], t)).join('');
  if (aa) h += `<div class='${h ? 'g' : ''}'>` + (yesno() ? r(`#fff;border:1.5px solid ${AAD}`, 'edge of a framework area') : r(`repeating-linear-gradient(135deg,${AAD} 0 1.5px,#fff 1.5px 5px);border:1.5px solid ${AAD}`, 'Framework area')) + r(`#fff;border:1.5px dashed ${AAD}`, 'in development') + r(`#fff;border:1.5px dotted ${AAD}`, 'areas not recorded') + '</div>';
  if (S.on.aa && S.money !== 'off') h += `<div class='${h ? 'g' : ''}'>` + r(`${S.money === 'pre' ? '#002E6E' : '#27833A'};border-radius:50%;width:12px`, moneyLabel()) + '</div>';
  $('cv-leg').innerHTML = h; $('cv-leg').hidden = !h; }
function update(){
  recount(); SYNC.forEach(f => f()); legend(); side(); stats(); tip(null);
  const m = [];
  if (!S.on.aa && !S.on.hn) m.push('Frameworks and plans are both switched off.');
  if (!S.on.hn) ;
  else if (!C.areas[S.y]) m.push(`This page has no figures by area before ${Math.min(...Object.keys(C.areas).concat(NOW + 2))}. ${S.on.aa ? 'The map shows the frameworks only.' : ''}`.replace(/before \d+/, z => S.y < NOW ? z : 'for ' + S.y));
  else if (!hasFill(S.fill)) m.push({s: `Severity by area is not available for ${S.y}.`, t: `The ${S.y} plans' targets by area are not available yet. The national targets are in the chart below.`, p: `People in need by area is not available for ${S.y}.`}[S.fill]);
  else if (S.only.t && !hasFill('t')) m.push(`The ${S.y} plans' targets by area are not available, so no area can be shown as targeted.`);
  if (S.on.aa && S.money === 'rel' && S.y > NOW) m.push(`Nothing has been disbursed for ${S.y} yet.`);
  const src = [...new Set(planAreas().map(i => areas(i).note).filter(Boolean))].join(' ').replaceAll('{year}', S.y);
  $('cv-src').hidden = !src; $('cv-src').textContent = src;
  note(m.join(' ')); hash(); map.redraw(); }
function hash(){ history.replaceState(null, '', '#' + [S.y, S.fill + (S.bin && S.fill !== 's' ? 'b' : ''), S.money, S.on.aa ? '' : 'noaa', S.on.hn ? '' : 'nohnrp', S.iso].filter(Boolean).join('/')); }
function start(){ map.view.z = map.minZoom(); map.clampView(); if (S.iso) { const i = S.iso; go(i, 1); } }
// the address: the year, then what is shown, in any order ('n', no colours, is from before the switches)
for (const w of location.hash.slice(1).split('/')) {
  if (C.years.includes(+w)) S.y = +w; else if (/^[pt]b$/.test(w)) { S.fill = w[0]; S.bin = 1; } else if (FILLS[w]) S.fill = w;
  else if (['pre', 'rel', 'off'].includes(w)) S.money = w; else if (w === 'noaa') S.on.aa = 0; else if (w === 'nohnrp' || w === 'n') S.on.hn = 0; else if (C.ctry[w]) S.iso = w; }
// the two switches: everything about the frameworks, and everything about the plans
for (const k of ['aa', 'hn']) { const i = $('cv-on-' + k), b = $('cv-box-' + k); i.onchange = () => { S.on[k] = i.checked ? 1 : 0; update(); };
  SYNC.push(() => { i.checked = !!S.on[k]; b.classList.toggle('off', !S.on[k]); b.querySelector('fieldset.in').disabled = !S.on[k]; b.querySelector('.cv-sw em').textContent = S.on[k] ? 'On' : 'Off'; }); }
seg('cv-year', C.years.map(y => [y, y]), () => S.y, k => { S.y = +k; });
seg('cv-fill', Object.entries(FILLS), () => S.fill, k => { S.fill = k; }, k => !hasFill(k));
seg('cv-bin', [['0', 'Numbers'], ['1', 'Yes or no']], () => 'pt'.includes(S.fill) ? S.bin : '', k => { S.bin = +k; if (!'pt'.includes(S.fill)) S.fill = 'p'; });
seg('cv-money', [['pre', 'Pre-arranged'], ['rel', 'Disbursed'], ['off', 'None']], () => S.money, k => { S.money = k; });
seg('cv-by', [['country', 'By country'], ['region', 'By region'], ['all', 'All plans together']], () => S.by, k => { S.by = k; });
ticks('cv-fund', Object.entries(FUND), S.funds);
ticks('cv-aa', [['aa', 'Show']], S);
ticks('cv-st', [['active', 'Active'], ['updating', 'Being updated'], ['development', 'In development']], S.st);
ticks('cv-hz', Object.entries(C.hz).map(([k, v]) => [k, v[0]]), S.hz);
ticks('cv-only', [['p', 'with people in need'], ['t', 'targeted'], ['a', 'in a framework area']], S.only);
SYNC.push(() => { const i = $('cv-only').querySelector('[data-k=a]'); i.disabled = !S.on.aa; i.parentNode.classList.toggle('no', !S.on.aa && !!S.on.hn); });   // needs both
$('cv').addEventListener('click', e => { const b = e.target.closest('[data-iso]'); if (!b) return; go(b.dataset.iso || null); if (!$('cv-side').contains(b)) $('cv-map').scrollIntoView({block: 'nearest', behavior: 'smooth'}); });
$('cv-in').onclick = () => map.zoomBy(1); $('cv-out').onclick = () => map.zoomBy(-1); $('cv-world').onclick = () => go(null);
document.addEventListener('keydown', e => { if (e.key === 'Escape') tip(null); });
$('cv-how').innerHTML = `<p>Frameworks, money and people come from the AA tracker, under the same year rules as the Map. Frameworks in development are left out until their box is ticked. A past year shows what was in place that year, and disbursed money counts in the year of the activation it paid for (the tracker does not hold the day each payment was made). From ${NOW} on, the frameworks are shown as they stand today.${C.made ? ` Plan figures read on ${C.made}.` : ''}</p>
<p>Area figures come from each year's needs and response plans, for the countries that published them. Where a year has no targets by area, the national ones are in the charts.</p>
<p>Frameworks and plans often use different areas, so the two are compared by land area. Shown as yes or no, the map marks where the two overlap. A plan area counts as covered when frameworks take up at least 90% of it, and as partly covered from 10%. In the charts, the covered share of a country's areas is applied to the plan's national figure.</p>
<p>A framework's people covered, targeted and reached are recorded for the framework as a whole. The tracker does not hold them by area.</p>
<p>The map keeps areas in proportion: the whole world is drawn in the Equal Earth projection, and the drawing changes gradually to one centred on the view as you zoom in.</p>`;
if (/[?&]debug\b/.test(location.search)) window.CVD = {S, C, map, SHAPE, update, go, at, shown, share, CV: () => CV};
update();
})();
