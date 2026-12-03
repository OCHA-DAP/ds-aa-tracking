/* Minimal dependency-free Sankey + horizontal-bar renderer (inline SVG strings).
   Shared by the landing map sidebar and the dashboard pages; no CDN, no build step.

   sankeySVG({columns, links, width, height, fmt, color, nodePad, labelW, labelL, labelMax, nodeColor, heads})
     columns: [[{id, label}], ...]  left -> right; a node's value is max(inflow, outflow)
     heads:   ['Donors', 'Funds', ...] optional, one per column of `columns`: a small heading
              above each column, on one row (a column with nothing in it has none); a '\n' in a
              heading breaks it over two lines, the last on the row of the others
     links:   [{s, t, v}]           s/t are node ids in adjacent (or later) columns
     fmt(v)   value formatter for tooltips; color(node, colIndex) -> fill
   Returns an <svg> string; each band and node carries a <title> tooltip.

   hbarsSVG(rows, {width, fmt, color, max})
     rows: [{label, v}] sorted by caller; bars scaled to max (default: largest v). */
(function(g){
  const esc = s => String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');   // attributes are single-quoted (D267: "Côte d'Ivoire")
  const PAL = ['#0074B7','#F58220','#72BF44','#CF9220','#F3859B','#338C46','#A05FB4','#009EDB','#A71F36','#737373'];
  const NEUTRAL = '#999999';
  // agencies keep one colour on every chart
  const AGENCY = {WFP:'#CF9220', FAO:'#338C46', UNICEF:'#009EDB', WHO:'#A05FB4', UNFPA:'#F3859B', UNHCR:'#0074B7',
    IOM:'#006747', UNDP:'#A71F36', 'UN WOMEN':'#BD8CBF', OCHA:'#737373', UNOPS:'#AEA29A', UNAIDS:'#ED1847', UNHABITAT:'#4D4D4D', PAHO:'#72BF44'};
  const CBPF_SHADES = ['#F58220','#C15025','#F9A870','#90371C','#CF9220','#ED1847','#FFC800','#A71F36','#B16D03','#F3859B','#70200C','#FEDCBD'];
  const RHPF_SHADES = ['#72BF44','#338C46','#CEE3A0','#006747','#004D35','#003425'];
  const hash = str => { let h = 0; for (const ch of String(str)) h = (h * 31 + ch.charCodeAt(0)) >>> 0; return h; };
  function sankeyColor(id, label){
    const [pre, ...rest] = String(id).split(':'), key = rest.join(':');
    if (pre === 'f') {
      if (key === 'cerf') return '#0074B7';
      if (key.startsWith('rhpf')) return RHPF_SHADES[hash(key) % RHPF_SHADES.length];
      return CBPF_SHADES[hash(key) % CBPF_SHADES.length];
    }
    if (pre === 'a') {
      const u = String(label || key).toUpperCase().replace(/\s+/g, ' ').trim();
      if (AGENCY[u]) return AGENCY[u];
      if (/GRANTEE|PARTNER|NOT RECORDED/.test(u)) return NEUTRAL;
      return PAL[hash(u) % PAL.length];
    }
    return null;   // donors, sectors, partner types: neutral
  }
  function sankeySVG(o){
    // each heading stays with its column: a column with nothing in it is dropped, heading and all
    const src = o.columns.map((c, i) => ({c, h: o.heads ? o.heads[i] : null})).filter(x => x.c && x.c.length);
    const cols = src.map(x => x.c), heads = o.heads ? src.map(x => x.h == null ? [] : String(x.h).split('\n')) : null;
    const top = heads ? 18 + 13 * (Math.max(1, ...heads.map(h => h.length)) - 1) : 0;
    const links = (o.links||[]).filter(l => l.v > 0);
    const W = o.width || 360, fmt = o.fmt || (v => v), pad = o.nodePad == null ? 6 : o.nodePad;
    const nodeW = 9, labelW = o.labelW == null ? Math.min(120, W * 0.3) : o.labelW;
    const labelL = o.labelL == null ? labelW : o.labelL;   // the room left of the first column, when its names are short
    const col = {}, byId = {};
    cols.forEach((c, i) => c.forEach(n => { col[n.id] = i; byId[n.id] = n; n.in = 0; n.out = 0; }));
    const L = links.filter(l => byId[l.s] && byId[l.t] && col[l.t] > col[l.s]);
    L.forEach(l => { byId[l.s].out += l.v; byId[l.t].in += l.v; });
    cols.forEach(c => c.forEach(n => n.v = Math.max(n.in, n.out)));
    cols.forEach(c => c.sort((a, b) => b.v - a.v));
    const kept = cols.map(c => c.filter(n => n.v > 0));
    const maxN = Math.max(...kept.map(c => c.length), 1);
    const H = o.height || Math.max(120, maxN * 22 + 20);
    const tot = Math.max(...kept.map(c => c.reduce((s, n) => s + n.v, 0)), 1e-9);
    const minH = o.minNode == null ? 11 : o.minNode;   // small nodes still get room for their label
    const k = Math.max(1e-9, (H - 10 - pad * (maxN - 1) - minH * maxN) / tot);
    const nc = kept.length, x0 = labelL, x1 = W - labelW - nodeW;
    const xs = kept.map((_, i) => nc === 1 ? x0 : x0 + (x1 - x0) * i / (nc - 1));
    kept.forEach((c, i) => {
      const used = c.reduce((s, n) => s + Math.max(minH, n.v * k), 0) + pad * (c.length - 1);
      let y = top + 5 + Math.max(0, (H - 10 - used) / 2);
      c.forEach(n => { n.x = xs[i]; n.y = y; n.h = Math.max(minH, n.v * k); const off = (n.h - n.v * k) / 2; n.sy = y + off; n.ty = y + off; y += n.h + pad; });
    });
    // every node: its fund / agency colour, else neutral. A link takes its source's colour,
    // or its target's when the source is neutral (donor -> fund bands in the fund's colour)
    kept.forEach(c => c.forEach(n => { n.fill = n.color || (o.nodeColor && o.nodeColor(n)) || sankeyColor(n.id, n.label); }));
    L.sort((a, b) => (byId[a.s].y - byId[b.s].y) || (byId[a.t].y - byId[b.t].y));
    let out = `<svg class='sk' viewBox='0 0 ${W} ${H + top}' width='100%' role='img' aria-label='${esc(o.label || 'flow diagram')}' style='display:block;font:11px Roboto,Arial,sans-serif'>`;
    // the headings: one row, just above the top of the tallest column (the columns are centred, so
    // the others start lower), each set as its column's names are (the first column's to the left
    // of its boxes, the others' to the right); never dimmed by a focus
    const hy = heads ? Math.min(...kept.filter(c => c.length).map(c => c[0].y)) - 8 : 0;
    if (heads) kept.forEach((c, i) => { if (c.length) heads[i].forEach((line, j) => { if (line) out += `<text class='sk-h' x='${i === 0 ? xs[i] + nodeW + 2 : xs[i] - 2}' y='${hy - 13 * (heads[i].length - 1 - j)}' text-anchor='${i === 0 ? 'end' : 'start'}' fill='#4D4D4D' font-weight='600'>${esc(line)}</text>`; }); });
    L.forEach(l => {
      const s = byId[l.s], t = byId[l.t], h = l.v * k; if (s.h === undefined || t.h === undefined) return;
      const xa = s.x + nodeW, xb = t.x, ya = s.sy + h / 2, yb = t.ty + h / 2; s.sy += h; t.ty += h;
      const mx = (xa + xb) / 2, c = l.color || s.fill || t.fill || NEUTRAL;
      out += `<path class='sk-l' data-s='${esc(l.s)}' data-t='${esc(l.t)}' data-tip='${esc(s.label)} → ${esc(t.label)}: ${esc(fmt(l.v))}' d='M${xa},${ya}C${mx},${ya} ${mx},${yb} ${xb},${yb}' fill='none' stroke='${c}' stroke-opacity='.35' stroke-width='${Math.max(1, h)}'></path>`;
    });
    // a node's share of its column: what it gave, for the first column (a donor's share of what
    // the donors shown gave); what it received, for the others (an agency's share of what the
    // agencies received). The hover says the amount and the share
    const amt = (n, i) => i === 0 ? n.out : n.in;
    const ctot = kept.map((c, i) => c.reduce((s, n) => s + amt(n, i), 0));
    kept.forEach((c, i) => c.forEach(n => {
      const fill = n.fill || '#737373';
      const pc = ctot[i] > 0 && c.length > 1 ? 100 * amt(n, i) / ctot[i] : null;
      const share = pc == null ? '' : pc < 0.5 ? ' · <1%' : ` · ${Math.round(pc)}%`;
      const tip = `${n.label}: ${fmt(n.v)}${share}` + (n.in && n.out && Math.abs(n.in - n.out) > 1 ? ` (in ${fmt(n.in)}, out ${fmt(n.out)})` : '') + ' · click to focus';
      out += `<rect class='sk-n' data-id='${esc(n.id)}' data-tip='${esc(tip)}' x='${n.x - 2}' y='${n.y}' width='${nodeW + 4}' height='${n.h}' rx='2' fill='${fill}' stroke='#FFFFFF' stroke-width='2'></rect>`;
      const lx = i === nc - 1 ? n.x + nodeW + 4 : (i === 0 ? n.x - 4 : n.x + nodeW + 4);
      const anchor = i === 0 ? 'end' : 'start';
      if (n.h >= 7 || c.length <= 8) out += `<text class='sk-t' data-id='${esc(n.id)}' x='${lx}' y='${n.y + n.h / 2 + 3.5}' text-anchor='${anchor}' fill='#4D4D4D' stroke='#FFFFFF' stroke-width='3' stroke-linejoin='round' paint-order='stroke'>${esc(String(n.label).length > (o.labelMax || 22) ? String(n.label).slice(0, (o.labelMax || 22) - 1) + '…' : String(n.label))}</text>`;
    }));
    return out + `</svg>`;
  }
  function hbarsSVG(rows, o = {}){
    const W = o.width || 360, fmt = o.fmt || (v => v), lw = o.labelW || 118, vw = 52, rh = 18;
    const max = o.max || Math.max(...rows.map(r => r.v), 1e-9), H = rows.length * rh + 2;
    let out = `<svg viewBox='0 0 ${W} ${H}' width='100%' role='img' aria-label='${esc(o.label || 'bar chart')}' style='display:block;font:11px Roboto,Arial,sans-serif'>`;
    rows.forEach((r, i) => {
      const y = i * rh + 1, bw = Math.max(1, (W - lw - vw - 8) * r.v / max), c = r.color || (o.colorBy ? sankeyColor(o.colorBy + ':' + r.label, r.label) : null) || o.color || '#0074B7';
      const lab = String(r.label).length > 20 ? String(r.label).slice(0, 19) + '…' : String(r.label);
      out += `<text x='${lw - 6}' y='${y + 12}' text-anchor='end' fill='#4D4D4D'>${esc(lab)}<title>${esc(r.label)}</title></text>`
        + `<rect x='${lw}' y='${y + 3}' width='${bw}' height='${rh - 7}' rx='3' fill='${c}'><title>${esc(r.label)}: ${esc(fmt(r.v))}</title></rect>`
        + `<text x='${lw + bw + 5}' y='${y + 12}' fill='#4D4D4D'>${esc(fmt(r.v))}</text>`;
    });
    return out + `</svg>`;
  }
  // hover a band: that flow; hover a node: everything upstream and downstream of it;
  // click a node: keep that focus (click again, or on empty space, to clear).
  // A page that knows the money through a box sets svg.skTrace(id) -> Map('source\u0001target' ->
  // the share of that band that is the box's money; .tips, words for a band's hover text): the bands of the map are lit in place of
  // everything up and down stream, each with a band over it at the width of that money; and the
  // page hears a box clicked into or out of focus ('skpin' on the svg: {id, at, top}), to draw
  // the chart again for it. sankeyFocus(svg, id) puts a box in focus as a click does.
  const svgOf = el => el && el.closest && el.closest('svg.sk');
  function clear(svg){ svg.classList.remove('sk-f'); svg.querySelectorAll('.on').forEach(e => e.classList.remove('on', 'part'));
    svg.querySelectorAll('.sk-o').forEach(e => e.remove());
    svg.querySelectorAll('[data-tip0]').forEach(e => { e.dataset.tip = e.dataset.tip0; delete e.dataset.tip0; }); }
  function focusNode(svg, id){
    clear(svg); const links = [...svg.querySelectorAll('.sk-l')];
    const on = new Set([id]);
    if (typeof svg.skTrace === 'function') {
      const tr = svg.skTrace(id);
      links.forEach(l => { const sh = tr.get(l.dataset.s + '\u0001' + l.dataset.t); if (!(sh > 0)) return;
        l.classList.add('on'); on.add(l.dataset.s); on.add(l.dataset.t);
        // (the map may carry .tips: for a band, words on the part of it that is the box's money)
        const more = tr.tips && tr.tips.get(l.dataset.s + '\u0001' + l.dataset.t);
        if (more) { l.dataset.tip0 = l.dataset.tip; l.dataset.tip = l.dataset.tip + ' · ' + more; }
        if (sh < 0.995) { l.classList.add('part'); const o = l.cloneNode(false);
          o.setAttribute('class', 'sk-o'); o.removeAttribute('data-tip'); o.removeAttribute('data-tip0');
          o.setAttribute('stroke-width', Math.max(1, +l.getAttribute('stroke-width') * sh)); o.setAttribute('stroke-opacity', '.7'); l.after(o); } });
    } else {
      const walk = dir => { const q = [id], seen = new Set([id]);
        while (q.length) { const x = q.shift();
          links.forEach(l => { const a = dir > 0 ? l.dataset.s : l.dataset.t, b = dir > 0 ? l.dataset.t : l.dataset.s;
            if (a === x) { l.classList.add('on'); on.add(b); if (!seen.has(b)) { seen.add(b); q.push(b); } } }); } };
      walk(1); walk(-1);
    }
    svg.querySelectorAll('.sk-n,.sk-t').forEach(e => { if (on.has(e.dataset.id)) e.classList.add('on'); });
    svg.classList.add('sk-f');
  }
  function focusLink(svg, l){
    clear(svg); l.classList.add('on');
    svg.querySelectorAll('.sk-n,.sk-t').forEach(e => { if (e.dataset.id === l.dataset.s || e.dataset.id === l.dataset.t) e.classList.add('on'); });
    svg.classList.add('sk-f');
  }
  function install(){
    if (typeof document === 'undefined' || g.__skInstalled) return; g.__skInstalled = true;
    const st = document.createElement('style');
    st.textContent = `.sk .sk-l{transition:stroke-opacity .12s;cursor:pointer}.sk .sk-n{cursor:pointer}.sk text{pointer-events:none;transition:opacity .12s}
      .sk.sk-f .sk-l{stroke-opacity:.07}.sk.sk-f .sk-l.on{stroke-opacity:.65}.sk.sk-f .sk-l.on.part{stroke-opacity:.2}.sk .sk-o{pointer-events:none}
      .sk.sk-f .sk-n:not(.on){opacity:.3}.sk.sk-f .sk-t:not(.on){opacity:.35}
      .sk-tip{position:fixed;z-index:9999;pointer-events:none;background:#262626;color:#FFFFFF;font:12px Roboto,Arial,sans-serif;padding:5px 8px;border-radius:5px;max-width:320px;box-shadow:0 4px 14px rgba(0,0,0,.25)}`;
    document.head.appendChild(st);
    const tip = document.createElement('div'); tip.className = 'sk-tip'; tip.hidden = true; document.body.appendChild(tip);
    document.addEventListener('mouseover', ev => {
      const t = ev.target, svg = svgOf(t); if (!svg) return;
      if (t.dataset && t.dataset.tip) { tip.textContent = t.dataset.tip; tip.hidden = false; }
      if (svg.dataset.pin) return;
      if (t.classList.contains('sk-n')) focusNode(svg, t.dataset.id);
      else if (t.classList.contains('sk-l')) focusLink(svg, t);
    });
    document.addEventListener('mousemove', ev => { if (!tip.hidden) { tip.style.left = Math.min(ev.clientX + 12, innerWidth - 330) + 'px'; tip.style.top = (ev.clientY + 14) + 'px'; } });
    document.addEventListener('mouseout', ev => {
      const t = ev.target, svg = svgOf(t); if (!svg) return;
      tip.hidden = true;
      if (!svg.dataset.pin && !svgOf(ev.relatedTarget)) clear(svg);
      else if (!svg.dataset.pin && ev.relatedTarget === svg) clear(svg);
    });
    document.addEventListener('click', ev => {
      const t = ev.target, svg = svgOf(t); if (!svg) return;
      const was = svg.dataset.pin || '', box = t.classList.contains('sk-n');
      if (box) {
        if (svg.dataset.pin === t.dataset.id) { delete svg.dataset.pin; clear(svg); }
        else { svg.dataset.pin = t.dataset.id; focusNode(svg, t.dataset.id); }
      } else if (!t.classList.contains('sk-l')) { delete svg.dataset.pin; clear(svg); }
      else return;
      const now = svg.dataset.pin || '';
      if (typeof svg.skTrace === 'function' && now !== was)
        svg.dispatchEvent(new CustomEvent('skpin', {bubbles:true, detail:{id:now, at:box ? t.dataset.id : '', top:box ? t.getBoundingClientRect().top : null}}));
    });
  }
  g.sankeyFocus = (svg, id) => { svg.dataset.pin = id; focusNode(svg, id); };
  if (typeof document !== 'undefined') { if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', install); else install(); }
  g.sankeySVG = sankeySVG; g.hbarsSVG = hbarsSVG; g.SANKEY_PAL = PAL; g.sankeyColor = sankeyColor;
})(typeof window !== 'undefined' ? window : globalThis);
