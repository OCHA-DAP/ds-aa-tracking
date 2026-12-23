/* A zoomable map that is equal-area at the scales people look at, on a 2D canvas.
   Whole world in view: Equal Earth, its central meridian on the view centre, so dragging turns the
   globe. Zoomed in: Lambert azimuthal equal-area centred on the view (true shapes, north up). In
   between the two are blended by the share of the world in view (Jenny 2012).
   The projection and the dragging come from the ENSO season map (OCHA-DAP/ds-teleconnections,
   docs/enso-map). What is new
   here is filled polygons, cut at the back of the globe (traceRing).
   Tests: node --test site_src/test/ */
(function (root) {
"use strict";
const D2R = Math.PI / 180, R2D = 180 / Math.PI, PI = Math.PI;
const A1 = 1.340264, A2 = -0.081106, A3 = 0.000893, A4 = 0.003796, EM = Math.sqrt(3) / 2;
const eeY = t => { const t2 = t * t, t6 = t2 * t2 * t2; return t * (A1 + A2 * t2 + t6 * (A3 + A4 * t2)); };
const eeDY = t => { const t2 = t * t, t6 = t2 * t2 * t2; return A1 + 3 * A2 * t2 + t6 * (7 * A3 + 9 * A4 * t2); };
const eeK = t => Math.cos(t) / (EM * eeDY(t));
const YMAX = eeY(PI / 3), XMAX = PI * eeK(0), PX0 = 256 / (2 * XMAX);
const COS_CULL = Math.cos(170 * D2R), BLEND_FROM = 0.55, BLEND_TO = 0.15;
const wrapPi = a => a - 2 * PI * Math.floor((a + PI) / (2 * PI));
const wrap180 = d => d - 360 * Math.floor((d + 180) / 360);
const clampN = (v, a, b) => Math.max(a, Math.min(b, v));
function eeTheta(Y) {
  if (Y >= YMAX) return PI / 3;
  if (Y <= -YMAX) return -PI / 3;
  let t = Y / A1;
  for (let i = 0; i < 10; i++) { const dt = (eeY(t) - Y) / eeDY(t); t -= dt; if (Math.abs(dt) < 1e-12) break; }
  return t;
}

function Projection(maxZoom) {
  const view = {lon: 15, lat: 0, z: 1, W: 0, H: 0}, TMP = [0, 0];
  function derive() {
    view.S = Math.pow(2, view.z) * PX0;
    view.lam0 = view.lon * D2R;
    const p0 = view.lat * D2R;
    view.sP0 = Math.sin(p0); view.cP0 = Math.cos(p0);
    view.sL0 = Math.sin(view.lam0); view.cL0 = Math.cos(view.lam0);
    view.th0 = Math.asin(EM * view.sP0); view.yE0 = eeY(view.th0);
    const share = Math.max(view.W / view.S / (2 * XMAX), BLEND_FROM * view.H / view.S / (2 * YMAX));
    const u = clampN((share - BLEND_FROM) / (BLEND_TO - BLEND_FROM), 0, 1);
    view.t = u * u * (3 - 2 * u);
  }
  // hold: keep a point near the far side of the globe (a corner of a filled shape) instead of refusing it
  function projCore(dl, cdl, sdl, sP, cP, K, Y, out, hold) {
    let x = dl * K, y = Y - view.yE0;
    const t = view.t;
    if (t > 0) {
      let cosc = view.sP0 * sP + view.cP0 * cP * cdl;
      if (cosc < COS_CULL) { if (!hold) return false; cosc = COS_CULL; }
      const k = Math.sqrt(2 / (1 + cosc));
      x = (1 - t) * x + t * k * cP * sdl;
      y = (1 - t) * y + t * k * (view.cP0 * sP - view.sP0 * cP * cdl);
    }
    out[0] = x; out[1] = y;
    return true;
  }
  function projDL(dl, phi, out) {
    const sP = Math.sin(phi), cP = Math.cos(phi), th = Math.asin(EM * sP);
    return projCore(dl, Math.cos(dl), Math.sin(dl), sP, cP, eeK(th), eeY(th), out);
  }
  function projectLL(lat, lon) {
    return projDL(wrapPi(lon * D2R - view.lam0), clampN(lat, -90, 90) * D2R, TMP) ? [TMP[0], TMP[1]] : null;
  }
  function seedEE(x, y) {
    const Y = y + view.yE0, th = eeTheta(Y);
    return [clampN(x / eeK(th), -PI, PI), Math.asin(clampN(Math.sin(th) / EM, -1, 1))];
  }
  function seedLAEA(x, y) {
    const rho = Math.hypot(x, y);
    if (rho < 1e-12) return [0, view.lat * D2R, true];
    const c = 2 * Math.asin(Math.min(1, rho / 2)), sc = Math.sin(c), cc = Math.cos(c);
    return [Math.atan2(x * sc, rho * view.cP0 * cc - y * view.sP0 * sc),
            Math.asin(clampN(cc * view.sP0 + y * sc * view.cP0 / rho, -1, 1)), rho < 2];
  }
  function newton(x, y, dl, phi) {
    const f = [0, 0], g = [0, 0], h = 1e-7;
    for (let i = 0; i < 30; i++) {
      if (!projDL(dl, phi, f)) return null;
      const ex = f[0] - x, ey = f[1] - y;
      if (Math.abs(ex) + Math.abs(ey) < 1e-11) return [phi * R2D, wrap180(view.lon + dl * R2D)];
      if (!projDL(dl + h, phi, g)) return null;
      const a = (g[0] - f[0]) / h, c = (g[1] - f[1]) / h;
      if (!projDL(dl, phi + h, g)) return null;
      const b = (g[0] - f[0]) / h, d = (g[1] - f[1]) / h, det = a * d - b * c;
      if (Math.abs(det) < 1e-14) return null;
      let sx = (d * ex - b * ey) / det, sy = (a * ey - c * ex) / det;
      const m = Math.max(Math.abs(sx), Math.abs(sy));
      if (m > 0.3) { sx *= 0.3 / m; sy *= 0.3 / m; }
      dl -= sx; phi = clampN(phi - sy, -PI / 2, PI / 2);
      if (Math.abs(dl) > PI) return null;
    }
    return null;
  }
  function unproject(x, y) {
    const t = view.t;
    if (t === 0) {
      if (Math.abs(y + view.yE0) > YMAX) return null;
      const th = eeTheta(y + view.yE0), dl = x / eeK(th);
      return Math.abs(dl) <= PI ? [Math.asin(clampN(Math.sin(th) / EM, -1, 1)) * R2D, wrap180(view.lon + dl * R2D)] : null;
    }
    if (t === 1) { const [dl, phi, ok] = seedLAEA(x, y); return ok ? [phi * R2D, wrap180(view.lon + dl * R2D)] : null; }
    for (const seed of t < 0.5 ? [seedEE, seedLAEA] : [seedLAEA, seedEE]) {
      const [dl, phi] = seed(x, y), r = newton(x, y, dl, phi);
      if (r) return r;
    }
    return null;
  }
  const scrX = x => view.W / 2 + x * view.S, scrY = y => view.H / 2 - y * view.S;
  const toLL = (X, Y) => unproject((X - view.W / 2) / view.S, (view.H / 2 - Y) / view.S);
  const minZoom = () => Math.log2(Math.max(1e-6, Math.min((view.W - 16) / (2 * XMAX * PX0), (view.H - 16) / (2 * YMAX * PX0))));
  // the view centre's latitude is held so that no pole line opens inside the frame (see the source)
  function latBound() {
    const lim = YMAX - view.H / 2 / (Math.pow(2, view.z) * PX0);
    return lim <= 0 ? 0 : Math.min(85, Math.asin(clampN(Math.sin(eeTheta(lim)) / EM, -1, 1)) * R2D);
  }
  function clampView() {
    view.z = clampN(view.z, minZoom(), maxZoom);
    view.lon = wrap180(view.lon);
    const b = latBound();
    view.lat = clampN(view.lat, -b, b);
    derive();
  }
  function anchor(lat, lon, X, Y) {
    const err = () => { derive(); const p = projectLL(lat, lon);
      return p ? [(X - view.W / 2) / view.S - p[0], (view.H / 2 - Y) / view.S - p[1]] : null; };
    const size = e => Math.abs(view.lat) >= latBound() - 1e-9 ? Math.abs(e[0]) : Math.hypot(e[0], e[1]);
    let e = err();
    if (!e) return;
    for (let i = 0; i < 8; i++) {
      const n0 = size(e);
      if (n0 < 1e-10) break;
      const t = view.t;
      const sx = Math.max((1 - t) * eeK(view.th0) + t * view.cP0, 0.05);
      const sy = Math.max((1 - t) * eeDY(view.th0) * EM * view.cP0 / Math.cos(view.th0) + t, 0.05);
      const lat0 = view.lat, lon0 = view.lon;
      let ok = false;
      for (let k = 0, f = 1; k < 5; k++, f *= 0.5) {
        view.lon = lon0 - f * e[0] / sx * R2D; view.lat = lat0 - f * e[1] / sy * R2D;
        clampView();
        const e2 = err();
        if (e2 && size(e2) < n0) { e = e2; ok = true; break; }
      }
      if (!ok) { view.lat = lat0; view.lon = lon0; clampView(); break; }
    }
    derive();
  }
  function follow(ll, X, Y) {
    anchor(ll[0], ll[1], X, Y);
    const p = projectLL(ll[0], ll[1]);
    return p && Math.hypot(scrX(p[0]) - X, scrY(p[1]) - Y) < 0.5 ? ll : toLL(X, Y) || ll;
  }
  // the view on which a box fits the frame, padding left free at each side
  function fit(w, s, e, n, zMax, pad) {
    const keep = {...view}, pts = [];
    for (let k = 0; k <= 16; k++) {
      const la = s + (n - s) * k / 16, lo = w + (e - w) * k / 16;
      pts.push([la, w], [la, e], [s, lo], [n, lo]);
    }
    const fits = z => {
      view.z = z; view.lat = (s + n) / 2; view.lon = (w + e) / 2; clampView();
      const mx = (view.W / 2 - pad) / view.S, my = (view.H / 2 - pad) / view.S;
      return pts.every(([la, lo]) => { const p = projectLL(la, lo); return p && Math.abs(p[0]) <= mx && Math.abs(p[1]) <= my; });
    };
    let lo = minZoom(), hi = Math.max(lo, zMax);
    if (fits(hi)) lo = hi;
    else if (fits(lo)) for (let i = 0; i < 16; i++) { const m = (lo + hi) / 2; if (fits(m)) lo = m; else hi = m; }
    fits(lo);
    const out = {lat: view.lat, lon: view.lon, z: view.z};
    Object.assign(view, keep); derive();
    return out;
  }

  // ---- shapes. A ring is stored with the terms the projection needs, so a frame costs only products
  function ring(flat, q) {                       // whole-number steps -> {v, n, c, rad, box}
    const n = flat.length / 2, v = new Float64Array(n * 7);
    let x = 0, y = 0, cx = 0, cy = 0, cz = 0, w = 1e9, s = 1e9, e = -1e9, nn = -1e9;
    for (let i = 0; i < n; i++) {
      x += flat[2 * i]; y += flat[2 * i + 1];
      const lo = x / q, la = y / q, lam = lo * D2R, phi = la * D2R, sP = Math.sin(phi), cP = Math.cos(phi), th = Math.asin(EM * sP), o = i * 7;
      v[o] = lam; v[o + 1] = sP; v[o + 2] = cP; v[o + 3] = eeK(th); v[o + 4] = eeY(th); v[o + 5] = Math.sin(lam); v[o + 6] = Math.cos(lam);
      cx += cP * v[o + 6]; cy += cP * v[o + 5]; cz += sP;
      if (lo < w) w = lo; if (lo > e) e = lo; if (la < s) s = la; if (la > nn) nn = la;
    }
    const m = Math.hypot(cx, cy, cz) || 1; cx /= m; cy /= m; cz /= m;
    let dot = 1;
    for (let i = 0; i < n; i++) { const o = i * 7; dot = Math.min(dot, v[o + 2] * (v[o + 6] * cx + v[o + 5] * cy) + v[o + 1] * cz); }
    return {v, n, c: [cx, cy, cz], rad: Math.acos(clampN(dot, -1, 1)), box: [w, s, e, nn], mid: (w + e) / 2 * D2R};
  }
  function frameRadius() {                       // angular reach of the frame from its centre
    if (view.t <= 0) return PI;
    let r = 0;
    for (const [X, Y] of [[0, 0], [view.W, 0], [0, view.H], [view.W, view.H], [view.W / 2, 0], [view.W / 2, view.H], [0, view.H / 2], [view.W, view.H / 2]]) {
      const ll = toLL(X, Y);
      if (!ll) return view.t > 0.05 ? 2.1 : PI;
      const p = ll[0] * D2R, dl = ll[1] * D2R - view.lam0;
      r = Math.max(r, Math.acos(clampN(view.sP0 * Math.sin(p) + view.cP0 * Math.cos(p) * Math.cos(dl), -1, 1)));
    }
    return r + 0.02;
  }
  const inFrame = (r, R) => R >= PI || Math.acos(clampN(r.c[0] * view.cP0 * view.cL0 + r.c[1] * view.cP0 * view.sL0 + r.c[2] * view.sP0, -1, 1)) - r.rad <= R;
  // add a closed ring to the path. Longitudes run on from the ring's middle, so a shape that crosses
  // the back of the globe is drawn twice, each copy cut at the edge on its side
  const O = [0, 0];
  function traceRing(ctx, r) {
    const v = r.v, base = wrapPi(r.mid - view.lam0) - r.mid, half = (r.box[2] - r.box[0]) / 2 * D2R, at = base + r.mid;
    const W2 = view.W / 2, H2 = view.H / 2, S = view.S;
    let X0 = 0, Y0 = 0;
    for (const turn of at + half > PI ? [0, -2 * PI] : at - half < -PI ? [0, 2 * PI] : [0]) {
      for (let i = 0; i < r.n; i++) {
        const o = i * 7;
        let dl = v[o] + base + turn, cdl, sdl;
        if (dl > PI || dl < -PI) { dl = dl > 0 ? PI : -PI; cdl = -1; sdl = 0; }
        else { cdl = v[o + 6] * view.cL0 + v[o + 5] * view.sL0; sdl = v[o + 5] * view.cL0 - v[o + 6] * view.sL0; }
        projCore(dl, cdl, sdl, v[o + 1], v[o + 2], v[o + 3], v[o + 4], O, true);
        const X = W2 + O[0] * S, Y = H2 - O[1] * S;
        if (i) ctx.lineTo(X, Y); else { ctx.moveTo(X, Y); X0 = X; Y0 = Y; }
      }
      ctx.lineTo(X0, Y0);        // not closePath(): Chrome then measures the whole path again, for every shape
    }
  }
  // an open line; the pen lifts where it crosses the back of the globe
  function traceLine(ctx, r) {
    const v = r.v;
    let pen = false, pdl = 0;
    for (let i = 0; i < r.n; i++) {
      const o = i * 7, dl = wrapPi(v[o] - view.lam0);
      const cdl = v[o + 6] * view.cL0 + v[o + 5] * view.sL0, sdl = v[o + 5] * view.cL0 - v[o + 6] * view.sL0;
      if (!projCore(dl, cdl, sdl, v[o + 1], v[o + 2], v[o + 3], v[o + 4], O)) { pen = false; continue; }
      if (pen && Math.abs(dl - pdl) > PI) pen = false;
      if (pen) ctx.lineTo(scrX(O[0]), scrY(O[1])); else ctx.moveTo(scrX(O[0]), scrY(O[1]));
      pen = true; pdl = dl;
    }
  }
  function traceWorld(ctx) {                     // the world's edge
    let first = true;
    for (const [side, dir] of [[PI, 1], [-PI, -1]]) for (let k = -90; k <= 90; k += 1) {
      const phi = dir * k * D2R, sP = Math.sin(phi), cP = Math.cos(phi), th = Math.asin(EM * sP);
      projCore(side, -1, 0, sP, cP, eeK(th), eeY(th), O, true);
      if (first) ctx.moveTo(scrX(O[0]), scrY(O[1])); else ctx.lineTo(scrX(O[0]), scrY(O[1]));
      first = false;
    }
    ctx.closePath();
  }
  function holds(r, lat, lon) {                  // point in ring, in degrees
    const b = r.box;
    if (lat < b[1] || lat > b[3] || lon < b[0] || lon > b[2]) return false;
    const x = lon * D2R, y = Math.sin(lat * D2R), v = r.v;   // the sine keeps the order of latitudes
    let inside = false;
    for (let i = 0, j = r.n - 1; i < r.n; j = i++) {
      const yi = v[i * 7 + 1], yj = v[j * 7 + 1];
      if ((yi > y) !== (yj > y) && x < (v[j * 7] - v[i * 7]) * (y - yi) / (yj - yi) + v[i * 7]) inside = !inside;
    }
    return inside;
  }
  return {view, derive, projectLL, unproject, toLL, scrX, scrY, clampView, minZoom, latBound, anchor, follow, fit, ring,
          frameRadius, inFrame, traceRing, traceLine, traceWorld, holds, maxZoom};
}

/* Pointer, wheel, touch and keyboard on a canvas. on: draw(), hover(x, y, e), leave(), click(x, y, e), moved() */
function AdaptiveMap(canvas, on, maxZoom) {
  const P = Projection(maxZoom || 9), view = P.view;
  let queued = false, anim = null, aim = null, gliding = false, gesture = null, settle = null, over = null;
  const pointers = new Map();
  const xy = e => { const r = canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  const redraw = () => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; if (view.W) { P.derive(); on.draw(); } }); } };
  const stop = () => { if (anim) cancelAnimationFrame(anim); anim = aim = null; gliding = false; };
  const moved = () => { clearTimeout(settle); settle = setTimeout(on.moved, 160); };
  // the movement is over: the pointer may now be over another place
  const rest = () => { anim = aim = null; gliding = false; moved(); if (over && !gesture) on.hover(over[0], over[1]); };
  const slow = () => window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
  function resize() {
    const W = canvas.clientWidth, H = canvas.clientHeight, d = Math.min(window.devicePixelRatio || 1, 2);
    if (!W || !H) return;
    const first = !view.W;
    view.W = W; view.H = H; canvas.width = Math.round(W * d); canvas.height = Math.round(H * d); P.dpr = d;
    P.clampView();
    if (first && on.ready) on.ready();
    redraw();
  }
  // the wheel, the buttons and the keys say where the zoom is going (aim); the view gets there over a few
  // frames, and the place under the pointer stays under it
  function zoomBy(dz, x, y) {
    const X = x == null ? view.W / 2 : x, Y = y == null ? view.H / 2 : y;
    const z = clampN((aim ? aim.z : view.z) + dz, P.minZoom(), P.maxZoom);
    if (!aim) { if (z === view.z) return; stop(); on.leave(); }
    if (aim) { aim.z = z; if (aim.X !== X || aim.Y !== Y) Object.assign(aim, {X, Y, ll: P.toLL(X, Y)}); return; }
    aim = {z, X, Y, ll: P.toLL(X, Y)};
    let t0 = performance.now();
    const step = now => { aim.z = clampN(aim.z, P.minZoom(), P.maxZoom);     // the frame may have changed size
      const left = aim.z - view.z, k = slow() ? 1 : 1 - Math.exp(-Math.max(0, now - t0) / 70), done = Math.abs(left) * (1 - k) < 0.002; t0 = now;
      view.z = done ? aim.z : view.z + left * k; P.clampView();
      if (aim.ll) P.anchor(aim.ll[0], aim.ll[1], aim.X, aim.Y);
      redraw(); if (done) rest(); else anim = requestAnimationFrame(step); };
    anim = requestAnimationFrame(step);
  }
  // a drag let go while moving glides on and slows down
  function glide(ll, x, y, vx, vy) {
    stop(); gliding = true;
    let t0 = performance.now();
    const step = now => { const dt = clampN(now - t0, 0, 50), k = Math.exp(-dt / 180); t0 = now;
      x += vx * dt; y += vy * dt; vx *= k; vy *= k; ll = P.follow(ll, x, y);
      redraw(); if (Math.hypot(vx, vy) < 0.01) rest(); else anim = requestAnimationFrame(step); };
    anim = requestAnimationFrame(step);
  }
  // fly to a view: out first when it is far, so the journey is seen
  function fly(to, ms) {
    stop();
    const a = {...view}, dLon = wrap180(to.lon - a.lon), far = Math.min(1, Math.hypot(dLon, to.lat - a.lat) / 60);
    const dip = Math.max(0, Math.min(a.z, to.z) - P.minZoom()) * far * 0.8, t0 = performance.now(), T = slow() ? 1 : ms || 750;
    const step = now => { const u = clampN((now - t0) / T, 0, 1), k = u < 0.5 ? 2 * u * u : 1 - 2 * (1 - u) * (1 - u);
      view.lon = a.lon + dLon * k; view.lat = a.lat + (to.lat - a.lat) * k; view.z = a.z + (to.z - a.z) * k - dip * Math.sin(PI * u);
      P.clampView(); redraw(); if (u < 1) anim = requestAnimationFrame(step); else rest(); };
    anim = requestAnimationFrame(step);
  }
  const fitBox = (b, zMax, ms) => fly(P.fit(b[0], b[1], b[2], b[3], zMax, 36), ms);
  const drag = (x, y) => { gesture = {type: 'drag', x0: x, y0: y, ll: P.toLL(x, y), moved: false, at: []}; };
  const pinch = () => { const [a, b] = [...pointers.values()];
    gesture = {type: 'pinch', d0: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1, z0: view.z, ll: P.toLL((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), moved: true}; };
  canvas.addEventListener('pointerdown', e => {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    canvas.setPointerCapture(e.pointerId);
    const [x, y] = xy(e), caught = gliding; pointers.set(e.pointerId, [x, y]); stop();
    if (pointers.size === 1) { drag(x, y); gesture.caught = caught; } else if (pointers.size === 2) { on.leave(); pinch(); } else gesture = {type: 'none', moved: true};
  });
  canvas.addEventListener('pointermove', e => {
    const [x, y] = xy(e); over = e.pointerType === 'mouse' ? [x, y] : null;
    if (pointers.has(e.pointerId)) pointers.set(e.pointerId, [x, y]);
    if (gesture && gesture.type === 'drag' && pointers.size === 1) {
      if (!gesture.moved && Math.hypot(x - gesture.x0, y - gesture.y0) < 4) return;
      if (!gesture.moved) on.leave();
      gesture.moved = true; canvas.classList.add('dragging');
      if (gesture.ll) gesture.ll = P.follow(gesture.ll, x, y);
      gesture.at.push([e.timeStamp, x, y]); if (gesture.at.length > 8) gesture.at.shift();
      redraw(); return;
    }
    if (gesture && gesture.type === 'pinch' && pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      view.z = gesture.z0 + Math.log2(Math.hypot(a[0] - b[0], a[1] - b[1]) / gesture.d0); P.clampView();
      if (gesture.ll) gesture.ll = P.follow(gesture.ll, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2);
      redraw(); return;
    }
    if (!gesture && !anim && e.pointerType === 'mouse') on.hover(x, y, e);
  });
  const end = e => {
    if (!pointers.delete(e.pointerId)) return;
    const [x, y] = xy(e);
    if (gesture && gesture.type === 'drag' && !gesture.moved && !gesture.caught && e.type === 'pointerup') on.click(x, y, e);
    if (pointers.size === 2) pinch();
    else if (pointers.size === 1) { const [p] = [...pointers.values()]; drag(p[0], p[1]); gesture.moved = gesture.rest = true; }
    else if (!pointers.size) {
      const g = gesture, p = g && g.type === 'drag' && g.moved && !g.rest && g.ll && e.type === 'pointerup' && !slow() ? (g.at || []).filter(q => e.timeStamp - q[0] < 90) : [];
      gesture = null; canvas.classList.remove('dragging'); moved();
      if (p.length > 1) {        // the speed over the last moments of the drag, in pixels a millisecond
        const [a, b] = [p[0], p[p.length - 1]], dt = Math.max(8, e.timeStamp - a[0]), v = Math.hypot(b[1] - a[1], b[2] - a[2]) / dt, k = Math.min(1, 3 / (v || 1)) / dt;
        if (v > 0.12) glide(g.ll, b[1], b[2], (b[1] - a[1]) * k, (b[2] - a[2]) * k); }
    }
  };
  canvas.addEventListener('pointerup', end); canvas.addEventListener('pointercancel', end);
  canvas.addEventListener('pointerleave', e => { over = null; if (e.pointerType === 'mouse' && !gesture) on.leave(); });
  canvas.addEventListener('wheel', e => {
    e.preventDefault(); if (gesture) return;
    const [x, y] = xy(e), dy = e.deltaMode === 1 ? e.deltaY * 33 : e.deltaMode === 2 ? e.deltaY * 400 : e.deltaY;
    // a pinch on a trackpad comes as a wheel with ctrlKey, 100 for each e-fold: the map keeps to the fingers
    zoomBy(e.ctrlKey ? -clampN(dy, -40, 40) / (100 * Math.LN2) : -clampN(dy, -200, 200) / 250, x, y);
  }, {passive: false});
  canvas.addEventListener('keydown', e => {
    const step = 60, k = {ArrowLeft: [step, 0], ArrowRight: [-step, 0], ArrowUp: [0, step], ArrowDown: [0, -step]}[e.key];
    if (k) { const X = view.W / 2, Y = view.H / 2, ll = P.toLL(X, Y); if (ll) P.follow(ll, X + k[0], Y + k[1]); redraw(); moved(); }
    else if (e.key === '+' || e.key === '=') { if (!gesture) zoomBy(1); } else if (e.key === '-') { if (!gesture) zoomBy(-1); } else return;
    e.preventDefault();
  });
  new ResizeObserver(resize).observe(canvas);
  return Object.assign(P, {redraw, zoomBy, fly, fitBox, stop});
}
const api = {Projection, AdaptiveMap, wrap180};
if (typeof module !== 'undefined' && module.exports) module.exports = api; else Object.assign(root, api);
})(typeof window !== 'undefined' ? window : globalThis);
