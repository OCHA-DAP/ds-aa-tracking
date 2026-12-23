// node --test site_src/test/adaptive_map.test.js
const {test} = require('node:test'), assert = require('node:assert'), {Projection} = require('../adaptive_map.js');
const frames = [[1100, 640], [390, 520]], centres = [[0, 0], [15, 20], [12, 179.5], [-18, -178], [45, 90]];
const each = f => frames.forEach(([W, H]) => centres.forEach(([lat, lon]) => { for (let z = 0; z <= 9; z += 0.5) {
  const P = Projection(9); Object.assign(P.view, {W, H, lat, lon, z}); P.clampView(); f(P); } }));
test('screen to place and back agree at every zoom', () => each(P => {
  for (let i = 1; i < 8; i++) for (let j = 1; j < 8; j++) {
    const X = P.view.W * i / 8, Y = P.view.H * j / 8, ll = P.toLL(X, Y); if (!ll) continue;
    const p = P.projectLL(ll[0], ll[1]);
    assert.ok(p && Math.hypot(P.scrX(p[0]) - X, P.scrY(p[1]) - Y) < 1e-4, `${P.view.z} ${X} ${Y}`); } }));
test('zoomed in, areas are equal wherever the map is centred', () => {
  const size = (lat, lon) => { const P = Projection(9); Object.assign(P.view, {W: 900, H: 600, lat, lon, z: 7}); P.clampView();
    const h = 0.05, k = Math.cos(lat * Math.PI / 180), q = [[-h, -h / k], [-h, h / k], [h, h / k], [h, -h / k]].map(([a, b]) => P.projectLL(lat + a, lon + b));
    return Math.abs(q.reduce((s, p, i) => { const n = q[(i + 1) % 4]; return s + p[0] * n[1] - n[0] * p[1]; }, 0)) / 2; };
  const a = size(0, 0); for (const c of [[15, 20], [35, 70], [-20, 178]]) assert.ok(Math.abs(size(...c) / a - 1) < 1e-3); });
test('a filled shape never sweeps across the map', () => {   // a 2-degree box, at every turn of the globe
  for (let lon = -180; lon < 180; lon += 7) for (const z of [1, 2, 2.6, 3.2, 4, 6]) {
    const P = Projection(9); Object.assign(P.view, {W: 1100, H: 640, lat: 10, lon, z}); P.clampView();
    const r = P.ring([1000, 1000, 200, 0, 0, 200, -200, 0, 0, -200], 100);
    if (!P.inFrame(r, P.frameRadius())) continue;
    let sub = [], bad = 0; const done = () => { if (!sub.length) return; const xs = sub.map(p => p[0]); if (Math.max(...xs) - Math.min(...xs) > 12 * P.view.S / 100 * 2) bad++; sub = []; };
    P.traceRing({moveTo: (x, y) => { done(); sub = [[x, y]]; }, lineTo: (x, y) => sub.push([x, y])}, r); done();
    assert.equal(bad, 0, `lon ${lon} z ${z}`); } });
test('a box fits the frame after zooming to it, across 180 degrees too', () => each(P => {
  for (const b of [[0, 11.7, 16, 23.5], [177, -20.7, 181.5, -16], [60.5, 29.4, 74.9, 38.5]]) {
    const v = P.fit(...b, 8, 36); Object.assign(P.view, v); P.clampView();
    for (const [la, lo] of [[b[1], b[0]], [b[3], b[2]], [b[1], b[2]], [b[3], b[0]]]) { const p = P.projectLL(la, lo);
      assert.ok(p && P.scrX(p[0]) >= 0 && P.scrX(p[0]) <= P.view.W && P.scrY(p[1]) >= 0 && P.scrY(p[1]) <= P.view.H); } } }));
test('a place under the pointer stays under it while dragging', () => {
  const P = Projection(9); Object.assign(P.view, {W: 1100, H: 640, lat: 10, lon: 170, z: 4}); P.clampView();
  let ll = P.toLL(500, 300); for (let k = 0; k < 40; k++) { ll = P.follow(ll, 500 - 9 * k, 300 + 2 * k);
    const p = P.projectLL(ll[0], ll[1]); assert.ok(Math.hypot(P.scrX(p[0]) - 500 + 9 * k, P.scrY(p[1]) - 300 - 2 * k) < 0.6); } });
test('a filled shape ends where it starts', () => { const P = Projection(9); Object.assign(P.view, {W: 900, H: 600, lat: 5, lon: 5, z: 5}); P.clampView();
  const pts = []; P.traceRing({moveTo: (x, y) => pts.push([x, y]), lineTo: (x, y) => pts.push([x, y])}, P.ring([0, 0, 100, 0, 0, 100, -100, 0], 10));
  assert.equal(pts.length, 5); assert.deepEqual(pts[0], pts[4]); });
test('once the drawing starts to change, the frame is wholly on the globe, so the sea fills it', () => {
  let n = 0; for (const [W, H] of [[1100, 640], [390, 460], [2300, 640], [500, 900]]) for (const lat of [0, 25, -50, 85, -85]) for (const lon of [0, 175]) for (let z = 0; z <= 9; z += 0.05) {
    const P = Projection(9); Object.assign(P.view, {W, H, lat, lon, z}); P.clampView(); if (!(P.view.t > 0)) continue; n++;
    for (let k = 0; k <= 8; k++) for (const [X, Y] of [[W * k / 8, 0], [W * k / 8, H], [0, H * k / 8], [W, H * k / 8]]) assert.ok(P.toLL(X, Y), `${W}x${H} lat ${lat} z ${P.view.z} t ${P.view.t} at ${X},${Y}`); }
  assert.ok(n > 1000); });
test('point in shape', () => { const P = Projection(9), r = P.ring([0, 0, 100, 0, 0, 100, -100, 0], 10);
  assert.ok(P.holds(r, 5, 5)); assert.ok(!P.holds(r, 5, 11)); });
