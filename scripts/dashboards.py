"""Interactive dashboards + per-framework pages for the review site.

Built to answer the CERF "AA Datasets" key-data-points list (Oct 2025 deck, updated
Aug 2026). Charts are Chart.js
(inlined local asset, no CDN) over row-level JSON embedded in each page, so every
chart is client-side filterable (hazard / region / fund / year). Chart styling
follows the team dataviz method: fixed categorical order (validated palette), one
axis, thin rounded marks, recessive grids, tooltips everywhere.

Canonical values: where sources disagree, dashboards use one canonical row per fact
(source-priority pick, latest CERF sheet first) — the disagreements themselves stay
on the reconciliation pages.
"""

import json
import re

import site_i18n as i18n  # noqa: E402  (EN / FR / ES, the team mechanism: scripts/site_i18n.py)
from site_i18n import ATTR, ATTRC, OPT, T, TB, TBC, TBF, TC, TD, TF  # noqa: E402

import pandas as pd

# validated reference palette (light mode), fixed assignment order
PAL = ["#0074B7", "#F58220", "#72BF44", "#CF9220", "#F3859B", "#338C46"]
FUND_COLORS = {"cerf": "#0074B7", "cbpf": "#F58220", "regional_fund": "#72BF44"}
# a fund type in words (chart legends): the type is a code, never shown
FUND_TYPE_LABEL = {"cerf": "CERF", "cbpf": "Country funds", "regional_fund": "Regional funds"}
# one colour per kind of organisation on every page (review, 2026-11-10: "make sure entity color
# coding is consistent throughout the dashboard: UN is UN blue, RCRC is red cross red"): the
# money-flow chart's recipients, the Financing chart of UN spend and sub-grants, the Activities
# partner charts. UN blue and Red Cross red are given; the other three were picked so that all
# five pass the palette checks as a set (every pair: colour-vision-deficiency dE >= 10.8, normal
# vision >= 18.4, on white); the two greys are the neutral categories (other, not recorded).
# Keys: the recipient categories of _recipient_cat
ORG_COLOR = {"un": "#009EDB", "ingo": "#763F98", "nngo": "#CF9220", "gov": "#338C46", "rc": "#ED1847",
             "oth": "#4D4D4D", "nr": "#C5DFEF",
             # pre-arranged money whose split among agencies is not decided yet (owner, 2026-11-17)
             "tbd": "#BFBFBF"}
HAZARDS = ["drought", "flood", "storm", "cholera"]  # fixed order; rest -> Other

# ---------------------------------------------------------------- codes as words
# No code is shown on the public site (owner, 2026-10-27: no table or column names, no raw
# status / hazard / event codes): each vocabulary has its words here. code_words() gives the
# words of a code, or None for a code with none — left out of the page (never shown as it is)
# and named in the build log so words get added. build_site's identifier guard stops a build
# whose public pages show one anyway.
EVENT_TYPE_LABEL = {"framework_aa": "framework activation", "adhoc_aa": "non-framework allocation",
                    "early_action": "early-action allocation"}
# the external reports a framework counts toward (aa.report_channel_inclusion.channel)
REPORT_CHANNEL_LABEL = {
    "anticipation_hub": "Anticipation Hub", "cerf_annual_report": "CERF annual report",
    "ocha_annual_report": "OCHA annual report", "ocha_sf_kpi": "OCHA SF KPI",
    "sg_natural_disasters": "SG report on natural disasters", "sg_report": "SG report",
    "uk_baseline": "UK baseline", "uk_joint_humanitarian_bc": "UK joint humanitarian business case",
    "uk_cerf_bc": "UK CERF business case", "cpc": "CPC"}
# where a version record came from (aa.framework_version.source); 'aa-team-<date>' = the team's
# own records of that day
VERSION_SOURCE_LABEL = {"entered": "data entry", "ocha-web": "OCHA AA web page",
                        "pa-monorepo": "team analysis repository", "aa-team": "AA team records"}
# a partner's role in a framework document, when it is a code (the documents' own words are
# shown as written)
PARTNER_ROLE_LABEL = {"implementing": "implementing", "technical": "technical",
                      "coordination": "coordination", "funding": "funding",
                      "government_counterpart": "government counterpart", "sub_grantee": "sub-grantee"}
# a hazard as a word inside a sentence or a name ('Niger — drought')
HAZARD_WORD = {"drought": "drought", "flood": "flood", "storm": "storm", "cholera": "cholera",
               "plague": "plague", "locusts": "locusts", "food_insecurity": "food insecurity",
               "other": "other hazard",
               "general": "no specific hazard"}   # technical support not tied to one hazard (D202)
_UNLABELLED = set()


def code_words(vocab, code, what="code"):
    """The words of a code from one of the vocabularies above; None (and a build-log line,
    once) for a code with none."""
    if code is None or (not isinstance(code, str) and pd.isna(code)):
        return None
    if code in vocab:
        return vocab[code]
    if (what, code) not in _UNLABELLED:
        _UNLABELLED.add((what, code))
        print(f"  ! {what} without words (left out of the page): {code}")
    return None


# a regional fund's acronym in the registry's names -> the region in its label
_FUND_REGION = {"AP-RHPF": "AP", "RHPF-AP": "AP", "ESAHF": "ESA", "RHPF-LAC": "LAC", "RHPF-WCA": "WCA"}


def fund_label(fc):
    """A fund as the pages name it ('CERF', 'CBPF AFG', 'RHPF ESA UGA'; the map's form), never its
    code; a financier recorded in words (an agency's co-financing) is shown as written. A
    regional fund's window filed under a cbpf- code is named as the regional fund it is (owner,
    2026-11-03: "VUT has financing from the regional fund too"; 'cbpf-vut', the AP-RhPF's
    Vanuatu window, read "CBPF VUT"; D191): 'RHPF AP VUT', the region from the registry's name."""
    if not isinstance(fc, str) or not fc:
        return ""
    if fc == "cerf":
        return "CERF"
    if fc == "cbpf-unspecified":
        return "CBPF"
    if fc in REGIONAL_FUNDS and fc.startswith("cbpf-"):
        acr = re.search(r"\(([^)]+)\)\s*$", REGIONAL_FUND_NAMES.get(fc) or "")
        reg = _FUND_REGION.get(acr.group(1).upper()) if acr else None
        return " ".join(x for x in ("RHPF", reg, fc[5:].upper()) if x)
    if re.fullmatch(r"(cbpf|rhpf)(-[a-z]+)+", fc):
        return fc.upper().replace("-", " ")
    return fc


def regional_fund_labels():
    """{code: label} of the regional fund windows filed under cbpf- codes, for the pages' scripts
    (fundName in the map's script names a fund as fund_label does)."""
    return {fc: fund_label(fc) for fc in sorted(REGIONAL_FUNDS) if fc.startswith("cbpf-")}


def hazard_word(h):
    """A hazard as a word ('food insecurity'); an unlabelled one is 'other hazard', never its code."""
    return code_words(HAZARD_WORD, h, "hazard") or "other hazard"

def current_source(s):
    """A source label as the database names it after D168 (julia-* -> aa-workbook-*, yakubu-*
    -> cerf-workbook-*, kb-frontmatter -> aa-team). A snapshot taken before the one-off
    scripts/drop_leftovers.py run still carries the old labels; drop this with the KB renames."""
    if not isinstance(s, str):
        return s
    if s == "kb-frontmatter":
        return "aa-team"
    return re.sub(r"^yakubu-", "cerf-workbook-", re.sub(r"^julia-", "aa-workbook-", s))


# the latest CERF sheet first: CERF's October 2026 co-financing tab replaces its June figures (D187)
SOURCE_PRIORITY = [
    "cerf-workbook-cofinancing-oct2026",
    "cerf-workbook-prearranged-jun2026", "cerf-workbook-cofinancing-jun2026",
    "aa-workbook-planning-2026", "aa-workbook-reporting-2025", "cerf-workbook-insurance-2026",
    "aa-workbook-gho-2026", "cerf-workbook-new-extended-2025",
]


# Early-action (EA) allocations are kept in the database but never shown or counted on the
# site (decision 2026-09-30, a colleague's review: EA "opens a Pandora's box"). One place:
# every activation query filters on this. Remove the value to bring EA back.
EXCLUDED_EVENT_TYPES = ("early_action",)
_EXCL_SQL = ", ".join(f"'{t}'" for t in EXCLUDED_EVENT_TYPES)
# The CERF AA allocations the site counts: the ones the activation record draws on (framework
# and ad hoc; early action excluded), as the Financing page counts them — not the mirror's
# title keyword (aa_keyword), which also flags early-action allocations and misses ad hoc AA
# with a plain title (2026-10-02 meeting: released by agency and by sector did not match the
# curated figures). An activation whose CERF allocation code is not recorded yet cannot be
# split; the Delivery page lists those.
_CERF_AA_CODES_SQL = ("SELECT DISTINCT allocation_code FROM aa.activation_funding "
                      "WHERE fund_code = 'cerf' AND allocation_code IS NOT NULL "
                      "AND event_type NOT IN (" + _EXCL_SQL + ")")
# ... of which the framework activations' (ad hoc allocations left out): the Plan page's set, and
# the map's by default (2026-10-14: the headline figures are framework-based)
CERF_FW_CODES_SQL = _CERF_AA_CODES_SQL + " AND event_type <> 'adhoc_aa'"


def no_placeholder(urls):
    """Learning documents' links without the source list's placeholder (an Adobe viewer's start
    page that never led to a document, import_learning.PLACEHOLDER): no link at all, on every
    page and in every open file (D261; the Learning page said so already, the Map did not)."""
    from import_learning import PLACEHOLDER
    return [None if isinstance(u, str) and any(p in u for p in PLACEHOLDER) else u for u in urls]


# A post on X/Twitter is not a learning document (two crossed over from the compendium; they
# belong on the media page): every query of aa.learning_document the site renders adds this,
# the Learning page's and the map's per-country lists alike (2026-10-23)
NOT_SOCIAL_SQL = r"coalesce(url, '') !~* '^https?://([a-z]+\.)?(x|twitter)\.com/|^https?://t\.co/'"


def canonical(df, keys):
    """One row per key-combo by source priority (dashboard view; conflicts live on
    the admin page)."""
    df = df.copy()
    df["_p"] = df["source"].map(current_source).map(
        {s: i for i, s in enumerate(SOURCE_PRIORITY)}).fillna(99)
    return (df.sort_values("_p").drop_duplicates(subset=keys, keep="first")
            .drop(columns="_p"))


INSURANCE_PAGE = "dash-insurance.html"     # the insurance portfolio: a sub-tab of Financing (D264)

DASH_CSS = """
td.na { background:#F2F2F2; }
.grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr)); gap:16px; }   /* min(): never wider than a phone */
/* three small charts in a row (Financing: by year, by hazard, by region; D268) */
.grid.grid3 { grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr)); }
.untg { display:flex; flex-wrap:wrap; gap:6px 16px; align-items:center; font-size:14px; margin:0 0 10px; }
.untg label { display:inline-flex; gap:7px; align-items:center; cursor:pointer; }
.untg input { flex:none; width:16px; height:16px; margin:0; accent-color:#0074B7; cursor:pointer; }
/* a phone: the money flow keeps a readable size and scrolls sideways in its box; the activations table too */
@media (max-width:760px){ #flow { overflow-x:auto; } #flow svg.sk { min-width:1000px; } }
table.data.acts { min-width:560px; } table.data.acts td:first-child { white-space:nowrap; }
.panel { background:#FFFFFF; border:1px solid #E6E6E6; border-radius:6px; padding:14px 16px; min-width:0; overflow:hidden; }
.panel h3 { margin:2px 0 10px; font-size:14.5px; }
.panel .note { color:#737373; font-size:11.5px; margin-top:6px; }
/* tiles in even rows, as on the Map (owner, 2026-10-28): as many equal columns as fit */
.tiles { display:grid; grid-template-columns:repeat(auto-fit, minmax(210px, 1fr)); gap:14px; margin:12px 0; }
.tile { background:#FFFFFF; border:1px solid #E6E6E6; border-radius:6px; padding:12px 18px; min-width:0; }
@media (max-width:759px) { .tiles { grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px; } .tile { padding:10px 12px; } }
.tile .v { font-size:22px; font-weight:700; }
.tile .l { font-size:12px; color:#737373; }
.tile .l ul.tb { margin:4px 0 0; padding:0 0 0 15px; } .tile .l ul.tb li { margin:0; }   /* a tile's breakdown, as on the Map */
.fbar { display:flex; gap:10px; flex-wrap:wrap; align-items:center; background:#FFFFFF;
        border:1px solid #E6E6E6; border-radius:6px; padding:10px 14px; margin:12px 0;
        position:sticky; top:0; z-index:5; }
.fbar label { font-size:12px; color:#4D4D4D; }
/* the Financing filter bar stands out (2026-10-16 review: people skip over it) */
.fbar.hi { background:#E3EDF6; border:2px solid #0074B7; box-shadow:0 2px 6px rgba(31,105,179,.15); }
.fbar.hi .fbar-t { font-weight:700; font-size:13px; color:#005392; margin-right:4px; }
.fbar.hi label { font-size:13px; color:#262626; }
.fbar select { padding:4px 8px; border:1px solid #BFBFBF; border-radius:4px; font-size:12.5px; }
/* the framework picker (Financing): a list that drops from the filter bar (the bar is sticky,
   so the list anchors to it and stays in view) */
.fwpick > summary { cursor:pointer; list-style:none; font-size:12.5px; padding:4px 9px; border:1px solid #BFBFBF;
                    border-radius:4px; white-space:nowrap; }
.fwpick > summary::-webkit-details-marker { display:none; }
.fwpick.on > summary { border-color:var(--accent); background:#E3EDF6; color:#004987; font-weight:600; }
.fwpanel { position:absolute; left:10px; top:calc(100% + 4px); width:min(620px, calc(100vw - 40px));
           max-height:60vh; display:flex; flex-direction:column; background:#FFFFFF;
           border:1px solid #C5DFEF; border-radius:8px; box-shadow:0 8px 24px rgba(0,0,0,.18); z-index:20; }
.fwhead { display:flex; gap:8px; align-items:center; padding:10px 12px; border-bottom:1px solid #E6E6E6; }
.fwhead input { flex:1; min-width:0; padding:5px 8px; border:1px solid #BFBFBF; border-radius:4px; font-size:12.5px; }
.fbar .freset { margin-left:auto; padding:4px 10px; border:1px solid #0074B7; border-radius:4px; background:#FFFFFF;
                 color:#005392; font-size:12.5px; font-weight:600; cursor:pointer; white-space:nowrap; }
.fbar .freset:hover { background:#0074B7; color:#FFFFFF; }
.fwhead button, .fwnote button { padding:4px 9px; border:1px solid #BFBFBF; border-radius:4px; background:#F2F2F2;
                                 font-size:12px; cursor:pointer; white-space:nowrap; }
.fwlist { overflow-y:auto; padding:4px 12px 8px; }
.fwlist label { display:flex; gap:8px; align-items:baseline; padding:2px 0; font-size:12.5px; color:#262626; cursor:pointer; }
.fwlist label.grp { font-weight:600; margin-top:8px; padding-bottom:3px; border-bottom:1px solid #F2F2F2; }
.fwlist label.off { opacity:.45; }
.fwlist .nm { flex:1; min-width:0; } .fwlist .st { color:#737373; font-size:11.5px; white-space:nowrap; }
.fwlist .amt { min-width:92px; text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }
.fwlist .cap { text-align:right; font-size:11px; color:#737373; padding-top:5px; }
.fwsum { padding:9px 12px; border-top:1px solid #E6E6E6; font-size:12.5px; background:#FFFFFF; border-radius:0 0 8px 8px; }
.fwnote { font-size:12.5px; color:#004987; background:#E3EDF6; border:1px solid #C5DFEF; border-radius:6px;
          padding:7px 12px; margin:0 0 8px; }
canvas { max-height:300px; }
.cal { border-collapse:collapse; font-size:11px; }
.cal td, .cal th { border:1px solid #F2F2F2; padding:2px 5px; text-align:center; }
.cal td.on, table.data tr:hover td.on { background:#72BF44; color:#262626; }   /* the row hover must not wipe the months */
.covered { color:#006747; font-weight:600; } .partial { color:#815017; font-weight:600; }
.missing { color:#A71F36; font-weight:600; }
.doctag { display:inline-block; padding:0 7px; border-radius:9px; font-size:10.5px; font-weight:600;
          background:#E3EDF6; color:#004987; margin-left:4px; white-space:nowrap; }
.warn-tag { display:inline-block; padding:0 7px; border-radius:9px; font-size:10.5px; font-weight:600;
            background:#F7DFDF; color:#A71F36; margin-left:6px; }
ul.doclist { list-style:none; padding:0; margin:6px 0; }
ul.doclist li { padding:5px 0; border-bottom:1px solid #F2F2F2; font-size:13px; overflow-wrap:anywhere; }   /* long code references */
ul.doclist li:last-child { border-bottom:0; }
ul.doclist .ks { display:block; color:#4D4D4D; font-size:11.5px; margin-top:2px; }
ul.doclist .who { color:#737373; font-size:12px; }
.headline { background:#E3EDF6; padding:8px 12px 8px 26px; margin:6px 0 10px;
            border-radius:8px; }
.headline li { font-size:13px; margin:3px 0; }
.headline li .src { color:#737373; font-size:11.5px; }
.dot { display:inline-block; width:12px; height:12px; border-radius:50%; vertical-align:middle; margin:0 2px; }
.dot.real { background:#ED1847; box-shadow:0 0 0 2px #FFFFFF, 0 0 0 3.5px #ED1847; margin:0 4px; }
.dot.old { background:#FFFFFF; border:2px solid #ED1847; width:10px; height:10px; }
table.data.hist { width:auto; table-layout:auto; }   /* compact: year | wt1 | wt2, not spread over the panel */
table.hist td, table.hist th { text-align:center; padding:3px 10px; white-space:nowrap; min-width:44px; }
table.hist thead th { white-space:normal; max-width:140px; }   /* long window names wrap, never widen the grid */
table.hist td.yr, table.hist th:first-child { text-align:left; }
table.hist tbody tr:nth-child(even) { background:#FFFFFF; }
table.hist td.use, table.data tr:hover td.use { background:#FAF0BB; }
.usetag { display:inline-block; padding:0 6px; border-radius:8px; font-size:10px; font-weight:600;
          background:#FAF0BB; color:#815017; margin-left:4px; vertical-align:1px; }
.sw.use, p.legend .sw.use { display:inline-block; width:14px; height:12px; background:#FAF0BB; border:1px solid #E6E6E6;
          vertical-align:middle; margin:0 2px; }
.sw.na, p.legend .sw.na { display:inline-block; width:14px; height:12px; background:#F2F2F2; border:1px solid #C5DFEF;
          vertical-align:middle; margin:0 2px; }
p.legend { font-size:12px; color:#4D4D4D; margin:6px 0 0; }
table.acts { width:100%; table-layout:fixed; }
table.acts td { white-space:normal; overflow-wrap:anywhere; vertical-align:top; font-size:12.5px; }
.vchg { background:#FFFFFF; border:1px solid #E6E6E6; border-radius:6px; padding:8px 14px; margin:8px 0; }
.vchg h4 { margin:2px 0 4px; font-size:13px; } .vchg ul { margin:4px 0; padding-left:20px; }
.vchg li { font-size:13px; margin:2px 0; } .vnote { font-size:12px; color:#4D4D4D; margin:4px 0; }
.empty { color:#737373; font-size:13px; font-style:italic; padding:8px 0; }
.blk { margin-top:30px; } .blk > h2 { margin-top:0; padding-bottom:6px; border-bottom:2px solid #E3EDF6; }
.blk h3.sub { font-size:14px; margin:18px 0 6px; color:#262626; }
.partners { display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:10px; }
.partners .pg { background:#FFFFFF; border:1px solid #E6E6E6; border-radius:6px; padding:10px 14px; }
.partners .pg h4 { margin:0 0 6px; font-size:12px; text-transform:uppercase; letter-spacing:.04em; color:#737373; }
.partners .pg li { font-size:12.5px; margin:2px 0; }
"""

DASH_JS = """
const PAL = %s, FUND_COLORS = %s, FUND_TYPE_LABEL = %s;
// a fund's type from the registry (window.REGIONAL_FUNDS, written by the page from aa.fund):
// the Asia-Pacific and ESA regional funds' country windows carry cbpf-* codes
function fundType(fc){ return fc==='cerf' ? 'cerf'
  : ((fc||'').startsWith('rhpf') || (window.REGIONAL_FUNDS||[]).includes(fc)) ? 'regional_fund' : 'cbpf'; }
// a fund as the pages name it ('CERF', 'CBPF AFG'; fund_label in dashboards.py), never its code
function fundName(x){ return x === 'cerf' ? 'CERF' : x === 'cbpf-unspecified' ? 'CBPF'
  : /^(cbpf|rhpf)(-[a-z]+)+$/.test(x || '') ? x.toUpperCase().replace(/-/g, ' ') : x; }
Chart.defaults.font.family = "Roboto, Arial, sans-serif";
// a chart drawn before the site's own Roboto has loaded is drawn again once it has (a canvas does
// not redraw by itself when a font arrives)
if(document.fonts && document.fonts.ready) document.fonts.ready.then(() => Object.values(Chart.instances || {}).forEach(c => c.update('none')));
Chart.defaults.color = '#4D4D4D';
Chart.defaults.borderColor = '#F2F2F2';
Chart.defaults.plugins.legend.labels.boxWidth = 12;
if(matchMedia('(prefers-reduced-motion: reduce)').matches) Chart.defaults.animation = false;   // charts draw at once for readers who asked for less motion
// a series switched off by a click on its legend entry is shown faded, not struck through (owner,
// 2026-11-17): an empty swatch with a grey outline and a grey name (an empty box, so it is not
// taken for the light grey of "not recorded"); a second click brings it back
(function(){ const gen = Chart.defaults.plugins.legend.labels.generateLabels;
  Chart.defaults.plugins.legend.labels.generateLabels = chart => gen(chart).map(it => !it.hidden ? it
    : {...it, hidden:false, fontColor:'#999999', fillStyle:'#FFFFFF', strokeStyle:'#BFBFBF', lineWidth:1}); })();
function money(v){ if(v==null) return '';
  return v>=1e9 ? '$'+(v/1e9).toFixed(1)+'B' : v>=1e6 ? '$'+(v/1e6).toFixed(1)+'M'
       : v>=1e3 ? '$'+(v/1e3).toFixed(0)+'k' : '$'+Math.round(v); }
// stack totals: the sum of the visible datasets drawn above each bar (opts.totals);
// a small inline plugin, no external dependency
const stackTotals = { id:'stackTotals', afterDatasetsDraw(chart, args, o){
  if(!o || !o.fmt) return;
  const {ctx, scales:{x, y}} = chart, horiz = o.horiz, n = chart.data.labels.length;
  ctx.save(); ctx.font = '600 10.5px ' + Chart.defaults.font.family; ctx.fillStyle = '#4D4D4D';
  // one total per stack (a label can carry two bars side by side: dataset.stack), drawn over the
  // bar itself; a dataset marked noTotal (a line over the bars) is not part of any sum
  for(let i=0;i<n;i++){ const stacks = {};
    chart.data.datasets.forEach((d,di)=>{ if(!chart.isDatasetVisible(di) || d.noTotal) return;
      const g = stacks[d.stack ?? ''] ??= {tot:0, el:null}, el = chart.getDatasetMeta(di).data[i];
      g.tot += (+d.data[i]||0); if(el) g.el = el; });
    Object.values(stacks).forEach(({tot, el})=>{ if(!tot) return;
      if(horiz){ ctx.textAlign='left'; ctx.textBaseline='middle';
        ctx.fillText(o.fmt(tot), x.getPixelForValue(tot)+4, el ? el.y : y.getPixelForValue(i)); }
      else { ctx.textAlign='center'; ctx.textBaseline='bottom';
        ctx.fillText(o.fmt(tot), el ? el.x : x.getPixelForValue(i), y.getPixelForValue(tot)-3); } }); }
  ctx.restore(); } };
// a chart whose selection holds no money (a hazard in a region with nothing recorded) says so,
// instead of drawing empty axes with $0 / $1 ticks
const emptyNote = { id:'emptyNote', afterDraw(chart){
  const {ctx, chartArea:a} = chart; if(!a) return;
  ctx.save(); ctx.font = '13px ' + Chart.defaults.font.family; ctx.fillStyle = '#737373';
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.fillText(tr8('No data in this selection'), (a.left+a.right)/2, (a.top+a.bottom)/2); ctx.restore(); } };
function mkChart(id, type, labels, datasets, opts={}){
  // what a chart shows is translated here (tr8: the page's language, site_i18n), the keys
  // the page filters on are not; pages redraw on the 'aalang' event
  labels = labels.map(x=>typeof x==='string' ? tr8(x) : x);
  datasets.forEach((d,i)=>{ if(typeof d.label==='string') d.label = tr8(d.label); d.backgroundColor ??= PAL[i%%PAL.length];
    const t = d.type || type;   // a dataset can be a line over the bars
    d.borderColor ??= (t==='line'? d.backgroundColor : '#FFFFFF');
    if(t==='bar'){ d.borderWidth=1; d.borderRadius=3; d.maxBarThickness=34; }
    if(t==='line'){ d.borderWidth ??= 2; d.pointRadius ??= 2; d.pointHoverRadius ??= 5; d.tension ??= 0.15; }});
  const el = document.getElementById(id);
  if(el._chart) el._chart.destroy();
  const horiz = opts.extra && opts.extra.indexAxis === 'y';
  const empty = !datasets.some(d=>(d.data||[]).some(v=>v!=null && (typeof v==='object' ? (v.y||v.x) : v)));
  const fmt = v=>opts.count?v:money(v);
  const valAxis = {stacked:!!opts.stacked, ticks:{callback:fmt}, grid:{color:'#F2F2F2'},
    ...(opts.totals ? {grace:'10%%'} : {})};
  const catAxis = {stacked:!!opts.stacked, grid:{display:false}, ticks:{autoSkip:!opts.allLabels}};
  const cb = {label:c=>{const v=horiz?c.parsed.x:(c.parsed.y??c.parsed);
    return ` ${c.dataset.label??''}: ${opts.count && c.dataset.noTotal ? Math.round(v*10)/10 : fmt(v)}`;}};
  if(opts.totals && datasets.length>1) cb.footer = items=>tr8('total: {0}', fmt(items.filter(c=>!c.dataset.noTotal).reduce((s,c)=>s+((horiz?c.parsed.x:c.parsed.y)||0),0)));
  el._chart = new Chart(el, { type, data:{labels, datasets},
    plugins: [...(opts.totals ? [stackTotals] : []), ...(empty ? [emptyNote] : [])],
    options:{
    // a horizontal chart's tooltip follows the row under the pointer (the value axis is x)
    responsive:true, maintainAspectRatio:false, interaction:{mode:'index',intersect:false,axis:horiz?'y':'x'},
    scales: opts.noscale ? {} : empty ? {x:{display:false}, y:{display:false}} : (horiz ? {x:valAxis, y:catAxis} : {x:catAxis, y:valAxis}),
    plugins:{ legend:{display:datasets.length>1 && !empty},
      tooltip:{callbacks:cb},
      ...(opts.totals ? {stackTotals:{fmt, horiz}} : {}),
      ...(opts.plugins||{}) },
    ...(opts.extra||{}) }});
  return el._chart; }
function groupSum(rows, keyFn, valFn){ const m={};
  rows.forEach(r=>{ const k=keyFn(r); m[k]=(m[k]||0)+(valFn(r)||0); }); return m; }
function uniqSorted(rows, f){ return [...new Set(rows.map(f).filter(x=>x!=null))].sort(); }
function cumulate(arr){ let s=0; return arr.map(v=>s+=(v||0)); }
""" % (json.dumps(PAL), json.dumps(FUND_COLORS), json.dumps(FUND_TYPE_LABEL))


def clean_org_name(s):
    """An organisation's name as CERF's sub-grant reports give it, fit to print: HTML entities
    decoded, however many times the name was escaped ("D&#233;veloppement", "&amp;amp;")."""
    import html as _html
    if not isinstance(s, str):
        return s
    t = s.strip()
    for _ in range(3):
        u = _html.unescape(t)
        if u == t:
            break
        t = u
    return t


def clean_org_names(df, col="partner_name"):
    """Decode the names, and drop a numbering suffix where the same name also appears without
    it ("World Vision 1" next to "World Vision"). A number that is part of the name stays:
    DRC's numbered education offices ("Ituri 1", "Ituri 3") are different partners."""
    import re as _re
    names = df[col].map(clean_org_name)
    stems = set(names.dropna())
    def unnumber(n):
        if isinstance(n, str):
            stem = _re.sub(r"\s+\d$", "", n)
            if stem != n and stem in stems:
                return stem
        return n
    df[col] = names.map(unnumber)
    return df


def _org_words(name):
    """An organisation's name as words to compare: entities decoded, accents and case ignored,
    punctuation dropped, and a trailing acronym that spells the name's initials or repeats one
    of its words dropped ("… Relief-OCHR", "… Foundation (SKS)")."""
    import html as _html
    import re as _re
    import unicodedata as _ud
    t = _html.unescape(str(name)).strip()
    if (m := _re.match(r"^(.*\w)(?:\s*[-–(]\s*|\s+)([A-Z]{2,8})\)?$", t)) and any(c.islower() for c in m.group(1)):
        words = _re.findall(r"[A-Za-z]+", m.group(1))
        if m.group(2) in ("".join(w[0] for w in words if w[0].isupper()), "".join(w[0].upper() for w in words)) \
                or m.group(2) in words:
            t = m.group(1)
    t = "".join(c for c in _ud.normalize("NFKD", t) if not _ud.combining(c))
    return [w for w in _re.split(r"[^0-9a-z]+", t.casefold()) if w]


def _org_key(name):
    """One key per organisation however its name is written (_org_words, spaces ignored too:
    'Goalprime' / 'Goal Prime')."""
    return "".join(_org_words(name))


def _one_typo(a, b):
    """Two names as _org_words that differ in one word only, by one letter: added or dropped
    in a word of four letters or more ('Commitee' / 'Committee', 'Syria' / 'Syrian'), changed
    in a word of six or more ('Kendro' / 'Kendra'), never a digit, in names of three words or
    more — so 'NW' / 'SW', 'Ituri 1' / 'Ituri 3', 'Child Fund' / 'Chile Fund', 'Hope …' /
    'Home …' or the acronyms 'HELP' / 'HELPO' stay apart."""
    if len(a) != len(b) or a == b or len(a) < 3:
        return False
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    if len(diff) != 1:
        return False
    x, y = diff[0]
    if min(len(x), len(y)) < 4 or abs(len(x) - len(y)) > 1 or any(c.isdigit() for c in x + y):
        return False
    if len(x) == len(y) and len(x) < 6:      # a changed letter: long words only
        return False
    i = 0
    while i < min(len(x), len(y)) and x[i] == y[i]:
        i += 1
    return x[i + 1:] == y[i + 1:] or x[i + 1:] == y[i:] or x[i:] == y[i + 1:]


# the spelling to show where _spelling_rank's rules choose a wrong one: a correct word that
# few other names use (Italian 'Internazionale' next to French 'Internationale'). Each must be
# one of the organisation's own spellings in the sources; it wins over its other spellings.
ORG_SPELLING = {
    "Associazione Volontari per il Servizio Internazionale",
    "Plan International, Inc.",
    "Mandhere Relief and Development Organization",
}


def _spelling_rank(name, usd, common):
    """Which of an organisation's spellings to show: one listed in ORG_SPELLING; then the one
    with fewest words that hardly any other organisation's name uses (a typo or a cut-off word
    is one nobody else writes: 'Developmen', 'Ministtère', 'Saomalia' — even if the other
    spelling is in capitals), and of those, fewest that no other name uses at all
    ('Strenthening'); then not all in capitals, starting with a capital, with its accents
    ('Vétérinaires' over 'Veterinaires'), a plain apostrophe; then the most money. (Weighing
    how common each word is, rather than only the rare ones, picks the commoner variant of a
    word — 'Organization', French over Italian — not the right one: tried, 2026-11-02.)"""
    ws = [w for w in _org_words(name) if not w.isdigit()]
    rare = sum(1 for w in ws if common.get(w, 0) < 3)
    alone = sum(1 for w in ws if common.get(w, 0) <= 1)
    listed = " ".join(name.split()) in ORG_SPELLING
    return (listed, -rare, -alone, any(c.islower() for c in name), name[:1].isupper(),
            sum(1 for c in name if ord(c) > 127 and c.isalpha()), "`" not in name, usd, name)


def _canonical_org_names(d):
    """Every recipient organisation under one spelling, on every page (owner, 2026-11-02, the
    money-flow chart: "make sure the spelling is consistent"). The CERF sub-grant reports and the
    pooled funds write the same partner several ways: 'Trocaire' / 'Trócaire', 'International
    Rescue Commitee' / '… Committee', '… Relief' / '… Relief-OCHR', 'WORLD VISION' / 'World
    Vision'. Names with the same _org_key, or one letter apart in one word (_one_typo), are one
    organisation, shown under one of its own spellings (_spelling_rank), stray spaces removed.
    Names are not re-cased: a name in capitals stays so. The source tables are not changed."""
    import re as _re
    srcs = [(k, col, usd) for k, col, usd in (("subgrant", "partner_name", "subgrant_usd"),
                                              ("subgrant_aa", "partner_name", "subgrant_usd"),
                                              ("cbpf_org_name", "org_name", "usd"),
                                              ("cbpf_alloc_org", "org_name", "usd"),
                                              ("cbpf_proj", "org_name", "budget"))
            if isinstance(d.get(k), pd.DataFrame) and col in d[k] and len(d[k])]
    if not srcs:
        return
    money = {}
    for k, col, usd in srcs:
        for n, v in d[k].groupby(d[k][col].astype(str))[usd].sum().items():
            if n and n.lower() not in ("nan", "none"):
                money[n] = money.get(n, 0.0) + float(v or 0)
    words = {n: _org_words(n) for n in money}
    key = {n: "".join(w) for n, w in words.items()}
    common = {}                       # word -> in how many organisations' names (keys) it is
    for w in {w for n in money for w in set(words[n])}:
        common[w] = 0
    for kw in {key[n]: words[n] for n in money}.values():
        for w in set(kw):
            common[w] += 1
    # one letter apart in one word: union the keys (a few thousand names, compared within the
    # same number of words)
    kwords = {}
    for n in sorted(money):
        kwords.setdefault(key[n], words[n])
    root = {x: x for x in kwords}

    def find(x):
        while root[x] != x:
            root[x] = root[root[x]]
            x = root[x]
        return x
    by_n = {}
    for x, w in kwords.items():
        by_n.setdefault((len(w), len(x)), []).append(x)
    for x, w in kwords.items():
        for L in (len(x), len(x) + 1):
            for y in by_n.get((len(w), L), []):
                if (y > x or L != len(x)) and _one_typo(w, kwords[y]):
                    root[find(y)] = find(x)
    groups = {}
    for n in money:
        groups.setdefault(find(key[n]), []).append(n)
    spell = {}
    for names in groups.values():
        best = max(names, key=lambda n: _spelling_rank(n, money[n], common))
        best = _re.sub(r"\s+", " ", best.replace("\xa0", " ")).strip()
        for n in names:
            spell[n] = best
    for k, col, _usd in srcs:
        d[k][col] = d[k][col].map(lambda n: spell.get(str(n), n) if isinstance(n, str) else n)
    changed = sorted((n, b) for n, b in spell.items() if n != b)
    d["org_spelling"] = changed          # (as written, as shown): for a check by hand
    print(f"  organisation names: {len(changed)} spelling(s) shown as another "
          f"({len(money)} names, {len(set(spell.values()))} organisations)")


def haz(h):
    return h if h in HAZARDS else "other"


def _backfill_years(pre, e, first_year=2020):
    """Framework-years with no dated pre-arranged row get the version that was valid AT ANY TIME
    DURING THE YEAR (the latest of them; 2026-10-05 rule: a version whose validity ended during
    a year still counts for that year) and its envelope from aa.v_version_funding — so the
    annual series covers 2020→ from the framework record itself (source='version-inferred').
    Sheet / entered rows for a framework-year always win; the official year-end reports,
    once loaded, will replace the inferred rows year by year."""
    import datetime as dt

    # endorsed versions from their start; a version also counts while it was IN DEVELOPMENT,
    # from development_since (recorded since 2026-10-05; earlier development dates are lost)
    has_dev = "development_since" in set(pd.read_sql(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'aa' "
        "AND table_name = 'framework_version'", e)["column_name"])
    dev = "development_since" if has_dev else "NULL::date"
    ver = pd.read_sql(
        f"""SELECT country_iso3, hazard, version, kb_framework, kb_status,
                   least(valid_from, {dev}) AS valid_from, valid_until, prearranged_usd_doc,
                   valid_from AS endorsed_from
            FROM aa.framework_version
            WHERE (kb_status = 'endorsed' AND valid_from IS NOT NULL)
               OR (kb_status IN ('development', 'pre-development') AND {dev} IS NOT NULL)""", e)
    env = pd.read_sql(
        """SELECT country_iso3, hazard, version, fund_code, total_usd
           FROM aa.v_version_funding WHERE kind = 'prearranged' AND fund_code IS NOT NULL""", e)
    # the imported page metadata (funding_by_source / prearranged_funding_usd) for versions
    # that never got envelope rows — older versions, mostly
    pages = pd.read_sql(
        """SELECT kb_framework, version, frontmatter -> 'funding_by_source' AS by_source,
                  (frontmatter ->> 'prearranged_funding_usd')::numeric AS pre_doc,
                  frontmatter -> 'extra' -> 'shared_pool' ->> 'with' AS shared_with
           FROM aa.version_page""", e)
    page_by = {(r.kb_framework, str(r.version)): (r.by_source, r.pre_doc)
               for r in pages.itertuples()}
    # a version whose envelope sits inside ANOTHER framework's pool (Bangladesh cyclones 2023
    # with floods, Niger floods 2024 under the drought cap) is counted there, once
    shared = {(r.kb_framework, str(r.version)) for r in pages.itertuples() if isinstance(r.shared_with, str)}
    fw_slug = dict(zip(zip(ver["country_iso3"], ver["hazard"]), ver["kb_framework"]))
    # a retired framework is inferred only up to the last year a status report still had it
    # live (no retirement date is recorded)
    ret = pd.read_sql(
        """SELECT r.country_iso3, r.hazard,
                  max(extract(year FROM s.as_of))::int AS last_live
           FROM aa.country_hazard r
           LEFT JOIN aa.framework_status s ON s.country_iso3 = r.country_iso3
                AND s.hazard = r.hazard AND s.status NOT IN ('dormant', 'retired', 'expired')
           WHERE r.retired GROUP BY 1, 2""", e)
    last_live = {(r.country_iso3, r.hazard): r.last_live for r in ret.itertuples()}
    fund_of = {"cerf": "cerf", "cbpf": "cbpf-unspecified", "rhpf": "rhpf"}
    # frontmatter names pooled funds by acronym (AHF, NHF, YHF; FHRAOC = the West & Central
    # Africa regional fund): resolve to the country's fund in aa.fund
    reg = pd.read_sql("SELECT fund_code, fund_type, country_iso3 FROM aa.fund", e)
    cbpf_by_c = {r.country_iso3: r.fund_code for r in reg.itertuples() if r.fund_type == "cbpf" and r.country_iso3}
    rhpf_by_c = {r.country_iso3: r.fund_code for r in reg.itertuples() if r.fund_type == "regional_fund" and r.country_iso3}

    def resolve(key, c):
        k = str(key).strip().lower()
        if k in fund_of:
            return fund_of[k]
        if k in ("fhraoc", "rhpf-wca", "rhpf") or k.startswith(("rhpf", "fhr")):
            return rhpf_by_c.get(c, "rhpf")
        if k.endswith("hf") or "cbpf" in k:
            return cbpf_by_c.get(c, "cbpf-unspecified")
        return k
    # the framework-years that have a dated PRE-ARRANGED row. A dated co-financing row alone is not
    # one: Burkina Faso floods' 2025 co-financing (entered 2026-11-03, D188) kept the version's own
    # $1M regional-fund envelope out of 2025 until 2026-11-17 (D234)
    dated = pre[pre["kind"] == "prearranged"]
    have = set(zip(dated["country_iso3"], dated["hazard"], dated["year"].astype(int)))
    # D134 holds for a past year too (owner, 2026-11-17: "If it's being released, it's being
    # released, and it shouldn't show up again unless I confirm or unless someone confirms that it
    # has been reallocated"): a Country or Regional Fund envelope counts up to the year a framework
    # activation released it, and not in the years after. A version that started after the release
    # holds a new envelope (Nigeria floods 2026); a figure entered for a year is the confirmation
    # and wins, as every dated row does. CERF's envelope stays until the framework is retired (D163)
    # Which envelope a release spent: its activation's own version, or any version already
    # endorsed when the release went out (a release dated by its month or year alone is taken at
    # the start of that month or year, so a version endorsed later in the month is a new one; a
    # version's time in development does not count: its envelope is new when it is endorsed).
    # As D134 today, a release spends the version's whole pooled envelope, whatever the fund
    rel = pd.read_sql(
        """SELECT DISTINCT f.country_iso3, f.hazard, f.event_date, a.version
           FROM """ + funding_sql(e) + """ f
           JOIN aa.activation a ON a.country_iso3 = f.country_iso3 AND a.hazard = f.hazard
            AND a.event_date = f.event_date AND a.event_type = f.event_type
            AND a.window_name IS NOT DISTINCT FROM f.window_name
            AND coalesce(a.event_label, '') = coalesce(f.event_label, '')
           WHERE f.event_type = 'framework_aa' AND f.amount_usd > 0
             AND left(f.fund_code, 4) IN ('cbpf', 'rhpf')""", e)
    released = {}
    for r_ in rel.itertuples():
        d_ = str(r_.event_date)
        start = (pd.Timestamp(d_) if len(d_) >= 10 else pd.Period(d_, freq="M" if len(d_) == 7 else "Y").start_time)
        released.setdefault((r_.country_iso3, r_.hazard), []).append(
            (int(d_[:4]), start, str(r_.version) if pd.notna(r_.version) else None))
    today = dt.date.today()
    rows = []
    # a PAST year whose latest version allows N > 1 activations (activation_factors) counts that
    # version's CERF envelope (× N in funding_series) when the year's reported CERF rows all sit on
    # earlier versions (owner, 2026-11-16: the total pre-arranged is the
    # per-activation budget times the activations allowed; D231). CERF's June 2026 sheet filed
    # Cuba's, Haiti's, the Philippines' and DRC cholera's 2026 money against the versions then in
    # force, which allowed one activation (DRC's: its all-activations total); without this the
    # 2026 bar would fall by the extra activations once 2026 closed. Only those: every other
    # past year keeps its reported rows, and a reported row on the latest version still wins.
    is_pre = pre["kind"] == "prearranged"
    stale_idx = []
    fac = activation_factors(e)
    for (c, h), vs in ver.groupby(["country_iso3", "hazard"]):
        vs = vs.assign(valid_from=pd.to_datetime(vs["valid_from"]),
                       valid_until=pd.to_datetime(vs["valid_until"]),
                       endorsed_from=pd.to_datetime(vs["endorsed_from"]))
        cap = last_live.get((c, h), None)
        if (c, h) not in last_live:
            last_year = today.year
        else:   # retired: to the last year a status report had it live, or its validity ran
            ends = [int(x) for x in (cap, vs["valid_until"].max().year if vs["valid_until"].notna().any() else None)
                    if x is not None and not pd.isna(x)]
            last_year = max(ends) if ends else int(vs["valid_from"].min().year)
        vf_of = dict(zip(vs["version"].astype(str), vs["valid_from"]))
        for y in range(first_year, int(last_year) + 1):
            at = pd.Timestamp(min(dt.date(y, 12, 31), today))
            # valid at any time in the year; the current year: still valid today
            since = at if y == today.year else pd.Timestamp(dt.date(y, 1, 1))
            inforce = vs[(vs["valid_from"] <= at)
                         & (vs["valid_until"].isna() | (vs["valid_until"] >= since))]
            if inforce.empty:
                continue
            # the year's latest version: the same pick as a year with no row (start date, then label)
            v = inforce.sort_values(["valid_from", "version"]).iloc[-1]
            drop, keep_funds = [], set()
            if (c, h, y) in have:
                # a past year with reported rows: they stand, unless the latest version allows N > 1
                # activations and the year's reported CERF rows all sit on earlier versions — then
                # the CERF part comes from the latest version (× N in funding_series). Rows of other
                # funds stay; the latest version adds only the funds the year has no row for.
                if y >= today.year or fac.get((c, h, str(v["version"])), 1) <= 1:
                    continue
                yr = pre[is_pre & (pre["country_iso3"] == c) & (pre["hazard"] == h)
                         & (pre["year"].astype(int) == y)]
                mine = yr[yr["fund_code"] == "cerf"]
                vers = {str(x) for x in mine["version"]}
                if not len(mine) or not all(x in vf_of and pd.notna(vf_of[x]) and vf_of[x] < v["valid_from"]
                                            for x in vers):
                    continue
                drop = list(mine.index)
                keep_funds = set(yr.loc[~yr.index.isin(drop), "fund_code"].astype(str))
            if (fw_slug.get((c, h)), str(v["version"])) in shared:
                continue
            e_v = env[(env["country_iso3"] == c) & (env["hazard"] == h)
                      & (env["version"] == v["version"])]
            by_source, pre_doc = page_by.get((fw_slug.get((c, h)), str(v["version"])), (None, None))
            amounts = []
            if len(e_v):
                # an 'all' total only where no per-fund split exists (as prearranged_now)
                if (e_v["fund_code"] != "all").any():
                    e_v = e_v[e_v["fund_code"] != "all"]
                amounts = [(x.fund_code, float(x.total_usd)) for x in e_v.itertuples()]
            elif isinstance(by_source, dict) and by_source:
                amounts = [(resolve(k, c), float(a))
                           for k, a in by_source.items() if a is not None]
            elif pd.notna(v["prearranged_usd_doc"]):
                amounts = [("cerf", float(v["prearranged_usd_doc"]))]
            elif pre_doc is not None and pd.notna(pre_doc):
                amounts = [("cerf", float(pre_doc))]
            if drop:
                # replace only when the latest version has a CERF figure to put in their place
                if not any(fc == "cerf" for fc, _ in amounts):
                    continue
                stale_idx.extend(drop)
                amounts = [(fc, usd) for fc, usd in amounts if fc not in keep_funds]
            spent = any(ry < y and (rv == str(v["version"])
                                    or (pd.notna(v["endorsed_from"]) and start >= v["endorsed_from"]))
                        for ry, start, rv in released.get((c, h), ()))
            for fc, usd in amounts:
                if not usd > 0:     # a fund the version records at nothing (Burkina Faso floods: CERF $0)
                    continue        # holds no money: not a row, or the framework would count as that fund's
                if spent and str(fc).startswith(("cbpf", "rhpf")):
                    continue        # released in an earlier year: released money since (D134)
                rows.append({"country_iso3": c, "hazard": h, "year": y, "kind": "prearranged",
                             "fund_code": fc, "financier": None, "amount_usd": usd,
                             "source": "version-inferred", "version": str(v["version"])})
    if stale_idx:
        st = pre.loc[stale_idx]
        print(f"  pre-arranged by year: {len(st)} reported row(s) on a version replaced within the year give way "
              f"to the year's latest version: " + ", ".join(sorted({f'{a} {b} {int(y)}' for a, b, y in
                                                                     zip(st['country_iso3'], st['hazard'], st['year'])})))
        pre = pre.drop(index=stale_idx)
    # a dated figure of $0 says there was no such money that year: it stops the year being filled
    # in (above) and is not itself a row, or the framework would be listed under that fund
    pre = pre[~((pre["kind"] == "prearranged") & ~(pre["amount_usd"].astype(float) > 0))]
    if not rows:
        return pre
    return pd.concat([pre, pd.DataFrame(rows)[pre.columns]], ignore_index=True)


def old_versions(ver):
    """{(country, hazard, version)} of the versions OUTSIDE their pair's current line — the
    rule of aa.v_framework_lifecycle (schema.py), kept here in step with it so the pages need
    nothing a snapshot taken before the view changed may lack. The current line: the latest
    version (valid_from DESC NULLS LAST, version DESC, as the view's `latest`) and every
    version reached back through `supersedes`. A version outside it belongs to an earlier
    framework that a distinct new one replaced (Somalia drought: the 2019 / 2020-06-23
    food-security framework vs the 2026 one, which supersedes nothing — 2026-10-27 ruling:
    the 2020 activation is the old framework's, not the one in development): its activations
    and money are a RETIRED framework's, never the current framework's. A supersedes naming
    no version of the pair breaks the chain (Mozambique storm 2026-01-09 -> '2025-05-23'):
    the line can't be traced, so nothing on that pair is old."""
    old = set()
    if ver is None or not len(ver) or "supersedes" not in ver:
        return old
    v = ver.assign(version=ver["version"].astype(str),
                   vf=pd.to_datetime(ver["valid_from"].astype(str), errors="coerce"))
    for (c, h), g in v.groupby(["country_iso3", "hazard"]):
        sup = {r.version: (str(r.supersedes) if pd.notna(r.supersedes) else None) for r in g.itertuples()}
        latest = max(g.itertuples(), key=lambda r: (pd.notna(r.vf), r.vf if pd.notna(r.vf) else pd.Timestamp.min,
                                                    r.version)).version
        line, x = set(), latest
        while x is not None and x not in line:
            line.add(x)
            x = sup.get(x)
        if not line <= set(sup):          # a dangling supersedes: the whole pair is one line
            continue
        old |= {(c, h, s) for s in sup if s not in line}
    return old


def activation_factors(e):
    """{(country, hazard, version): n} of the versions whose document allows n > 1 activations
    before the version must be endorsed again (aa.framework_version.activations_per_year — per
    version despite its name; 2026-10-28: some tropical-cyclone frameworks allow two; DRC cholera
    allows four within its two-year validity, D231). Their pre-arranged envelope is REPORTED multiplied by n (prearranged_now,
    funding_series), with a note: the budget per activation is the envelope as recorded. Empty
    when the database has no such column yet (a snapshot taken before the migration): then
    nothing changes."""
    has = not pd.read_sql(
        """SELECT 1 FROM information_schema.columns WHERE table_schema = 'aa'
             AND table_name = 'framework_version' AND column_name = 'activations_per_year'""", e).empty
    if not has:
        return {}
    f = pd.read_sql("""SELECT country_iso3, hazard, version, activations_per_year AS n
                       FROM aa.framework_version WHERE activations_per_year > 1""", e)
    return {(r.country_iso3, r.hazard, str(r.version)): int(r.n) for r in f.itertuples()}


def prearranged_now(e):
    """THE definition of pre-arranged money now, from the framework records (2026-09-29):
    for every live framework (active, being updated, in development — in-development ones
    count once the ERC approved the pre-arrangement), the envelope of its MOST RECENT
    VERSION THAT HAS ONE (a framework being updated keeps its last envelope), per fund, from
    aa.v_version_funding; an 'all' total only where no per-fund split exists. Every page
    that shows pre-arranged money now uses this: the Funding tile, the map tiles, and the
    current year of the annual series (so the donor page and the flow chart agree).
    Live frameworks with no envelope in any version are NOT filled from the sheets: they
    are listed as gaps (see envelope_gaps). Only versions of the framework's current line
    count (old_versions): a new framework never inherits the envelope of the one it replaced.
    A Country or Regional Fund envelope that an activation of the version drew on is left out
    (pooled_spent): released, no longer committed — unlike CERF's, which stays committed after
    an activation until the framework is retired: the framework is revised and re-approved for
    the next season (owner, 2026-10-30; D163).
    A version that allows N activations (activation_factors) counts its envelope N times
    (owner, 2026-11-16: the total pre-arranged is the per-activation budget times the activations
    allowed; D231): total_usd is the envelope × activations_per_year (a column of the result, 1 for
    every other version) — every page reading this gets the multiplied figure and must not
    multiply again; activations_per_year > 1 is what marks the figure (the asterisk note)."""
    env = pd.read_sql(
        """WITH env AS (
               SELECT vf.country_iso3, vf.hazard, vf.version, vf.fund_code, vf.total_usd,
                      fv.valid_from
               FROM aa.v_version_funding vf
               JOIN aa.framework_version fv USING (country_iso3, hazard, version)
               WHERE vf.kind = 'prearranged' AND vf.total_usd > 0),
           env2 AS (
               SELECT * FROM env x
               WHERE NOT (x.fund_code = 'all' AND EXISTS (
                   SELECT 1 FROM env y WHERE y.country_iso3 = x.country_iso3
                     AND y.hazard = x.hazard AND y.version = x.version AND y.fund_code <> 'all')))
           SELECT x.country_iso3, x.hazard, x.version, x.fund_code, x.total_usd, x.valid_from,
                  l.lifecycle, l.latest_version
           FROM env2 x
           JOIN aa.v_framework_lifecycle l USING (country_iso3, hazard)
           WHERE l.lifecycle IN ('active', 'updating', 'development')""", e)
    old = old_versions(pd.read_sql(
        "SELECT country_iso3, hazard, version, valid_from, supersedes FROM aa.framework_version", e))
    env = env.loc[[(c, h, str(v)) not in old
               for c, h, v in zip(env["country_iso3"], env["hazard"], env["version"])]]
    # per framework, the most recent version with an envelope (valid_from DESC NULLS LAST,
    # version DESC — the lifecycle view's order)
    pick = (env.assign(vf=pd.to_datetime(env["valid_from"].astype(str), errors="coerce"))
            .sort_values(["country_iso3", "hazard", "vf", "version"],
                         ascending=[True, True, False, False], na_position="last")
            .drop_duplicates(["country_iso3", "hazard"])[["country_iso3", "hazard", "version"]])
    now = (env.merge(pick, on=["country_iso3", "hazard", "version"])
           .drop(columns="valid_from").sort_values(["country_iso3", "hazard", "fund_code"])
           .reset_index(drop=True))
    reg = pd.read_sql("SELECT fund_code, fund_type, country_iso3 FROM aa.fund WHERE country_iso3 IS NOT NULL", e)
    out = envelope_by_fund(now, reg)
    # N activations allowed: the CERF envelope counted N times (activation_factors). The documents
    # state CERF's envelope per activation; a Country or Regional Fund envelope is one allocation
    # (Haiti 2026: the LAC regional fund's $1M next to CERF's $4M per activation; owner, 2026-10-28)
    fac = activation_factors(e)
    out["activations_per_year"] = [fac.get((c, h, str(v)), 1) if f == "cerf" else 1
                                   for c, h, v, f in zip(out["country_iso3"], out["hazard"], out["version"],
                                                         out["fund_code"])]
    out["total_usd"] = out["total_usd"].astype(float) * out["activations_per_year"]
    # a Country or Regional Fund envelope an activation has drawn on is released, no longer
    # committed (pooled_spent); CERF's stays until the framework is retired (D163)
    spent = pooled_spent(e)
    pooled = out["fund_code"].astype(str).str.startswith(("cbpf", "rhpf"))
    out = out[~(pooled & pd.Series([(c, h, str(v)) in spent for c, h, v in
                                    zip(out["country_iso3"], out["hazard"], out["version"])], index=out.index))]
    return out.reset_index(drop=True)


def envelope_by_fund(rows, reg):
    """A version's pre-arranged envelope by fund, by the one rule (prearranged_now; the framework
    pages' version envelope and the map's per-version envelope use it too, 2026-10-28): an 'all'
    total only where the version has no per-fund row; an envelope recorded as "CBPF, fund not
    named" belongs to the country's own pooled fund, or its regional fund where it has no country
    fund (Burkina Faso -> RhPF-WCA); a version with both an unnamed-CBPF row and its fund's own row
    states the same money twice (Nigeria 2026: a sheet's "CBPF" $1M and the NHF's $1M): the larger,
    not the sum. Only positive amounts count, and a row with no fund is not a per-fund row (as the
    SQL of prearranged_now). Two rows of one fund (two financiers) also give the larger: no version
    has them today. rows: v_version_funding rows (country_iso3, hazard, version, fund_code,
    total_usd, any other columns kept as keys); reg: aa.fund rows (fund_code, fund_type, country_iso3)."""
    rows = rows[pd.to_numeric(rows["total_usd"], errors="coerce") > 0]
    if not len(rows):
        return rows.copy()
    keys = ["country_iso3", "hazard", "version"]
    comp = set(map(tuple, rows.loc[rows["fund_code"].notna() & (rows["fund_code"] != "all"), keys].astype(str).values))
    dup = pd.Series([tuple(k) in comp for k in rows[keys].astype(str).values], index=rows.index, dtype=bool)
    rows = rows[~((rows["fund_code"] == "all") & dup)].copy()
    reg = reg[reg["country_iso3"].notna()]
    own = {r.country_iso3: r.fund_code for r in reg.itertuples() if r.fund_type == "cbpf"}
    regional = {r.country_iso3: r.fund_code for r in reg.itertuples() if r.fund_type == "regional_fund"}
    un = rows["fund_code"] == "cbpf-unspecified"
    rows.loc[un, "fund_code"] = [own.get(c) or regional.get(c) or "cbpf-unspecified"
                                 for c in rows.loc[un, "country_iso3"]]
    return (rows.groupby([c for c in rows.columns if c != "total_usd"], as_index=False, dropna=False)
            ["total_usd"].max())


PRE_ADHOC_COLS = ["country_iso3", "hazard", "arranged_date", "event_label", "fund_code", "allocation_code",
                  "amount_usd", "people_targeted", "ended_date", "comments", "country_name", "region"]


def read_adhoc_prearranged(e):
    """Pre-arranged money outside a framework, not yet released (D223; aa.adhoc_prearranged): what
    a fund has set aside for anticipatory action on a country and hazard with no framework behind
    it. Never an activation and never released money: the pages add it to pre-arranged money while
    their non-framework layer is on (adhoc_pre_in_year says for which years). Empty on a database
    without the table yet (a snapshot taken before the schema run)."""
    if pd.read_sql("SELECT to_regclass('aa.adhoc_prearranged') AS r", e)["r"].iloc[0] is None:
        return pd.DataFrame(columns=PRE_ADHOC_COLS)
    # a record still open whose money shows as released too: its allocation is named by an
    # activation's funding row, or a non-framework allocation of the same pair and label is dated
    # on or after it. The hand-over is an entry (the record gets its ended_date): say so, loudly
    for x in pd.read_sql(
            """SELECT p.country_iso3, p.hazard, p.arranged_date, p.event_label FROM aa.adhoc_prearranged p
               WHERE p.ended_date IS NULL AND (
                   EXISTS (SELECT 1 FROM aa.activation_funding f WHERE f.allocation_code = p.allocation_code)
                   OR EXISTS (SELECT 1 FROM aa.adhoc_activation a
                              WHERE a.country_iso3 = p.country_iso3 AND a.hazard = p.hazard
                                AND a.event_label = p.event_label AND a.event_type = 'adhoc_aa'
                                AND a.event_date >= p.arranged_date))""", e).itertuples():
        print(f"::warning::{x.country_iso3} {x.hazard} {x.arranged_date} {x.event_label}: pre-arranged outside a "
              f"framework with no end date, and released too: it counts as both until the record gets its ended_date")
    return pd.read_sql(
        """SELECT p.country_iso3, p.hazard, p.arranged_date, p.event_label, p.fund_code,
                  p.allocation_code, p.amount_usd, p.people_targeted, p.ended_date, p.comments,
                  r.country_name, r.region
           FROM aa.adhoc_prearranged p
           LEFT JOIN aa.country_hazard r ON r.country_iso3 = p.country_iso3 AND r.hazard = p.hazard
           ORDER BY p.country_iso3, p.hazard, p.arranged_date, p.event_label, p.fund_code""", e)


def adhoc_pre_in_year(arranged, ended, year, today=None):
    """Whether pre-arranged money outside a framework counts for `year`: a stock, as a framework's
    envelope is (_backfill_years) — in place at any time during a past year (from the year it was
    arranged to the year it ended), and for the current year still in place today (not ended).
    arranged / ended: partial ISO dates (ended empty = still pre-arranged). adhocPreIn() in the
    map's script is the same rule."""
    import datetime as dt
    today = today or dt.date.today()
    y0 = int(str(arranged)[:4])
    end = str(ended) if isinstance(ended, str) and ended.strip() else None
    if year < y0 or year > today.year:
        return False
    if end is None:
        return True
    if year < today.year:
        return year <= int(end[:4])
    return end > today.isoformat()   # a partial date ('2026-11') sorts before any day of its month


def adhoc_pre_rows(d, years=None):
    """d["pre_adhoc"] as rows of the annual pre-arranged series (funding_series' `pre` columns, plus
    allocation_code), one per record and year it counts for (adhoc_pre_in_year), source
    'non-framework'. Kept OUT of funding_series: every reader of that series takes its rows for a
    framework's money. A page with a non-framework layer adds these itself, on that layer."""
    import datetime as dt
    today = dt.date.today()
    pa = d.get("pre_adhoc")
    cols = ["country_iso3", "hazard", "year", "kind", "fund_code", "financier", "amount_usd", "source",
            "version", "allocation_code"]
    rows = []
    for r in (pa.itertuples() if pa is not None else ()):
        for y in (years or range(int(str(r.arranged_date)[:4]), today.year + 1)):
            if adhoc_pre_in_year(r.arranged_date, r.ended_date, y, today):
                rows.append({"country_iso3": r.country_iso3, "hazard": r.hazard, "year": int(y),
                             "kind": "prearranged", "fund_code": r.fund_code, "financier": None,
                             "amount_usd": float(r.amount_usd), "source": "non-framework", "version": None,
                             "allocation_code": r.allocation_code if isinstance(r.allocation_code, str) else None})
    return pd.DataFrame(rows, columns=cols)


def funding_sql(e):
    """aa.activation_funding as every page reads released money (2026-10-30): amount_usd NET of
    the money the activation refunded (aa.activation_refund, owner: "the money goes out, but the
    activation gets paused or stopped, so the money is refunded back to CERF"), refund_usd beside
    it, and provisional = an amount entered before OneGMS recorded the allocation
    (scripts/resolve_provisional.py). A refund names its allocation, or (NULL) the activation's
    allocation from that fund. A FROM-clause source with the table's own columns; on a database
    without the refund table yet (before the schema run), no refunds."""
    has = pd.read_sql("SELECT to_regclass('aa.activation_refund') AS r", e)["r"].iloc[0] is not None
    if not has:
        return ("(SELECT f.*, NULL::numeric AS refund_usd, (f.match_method = 'provisional') AS provisional "
                "FROM aa.activation_funding f)")
    k = ("country_iso3", "hazard", "event_date", "event_label", "event_type", "fund_code")
    return ("(SELECT f.country_iso3, f.hazard, f.event_date, f.window_name, f.event_label, f.event_type,"
            " f.fund_code, f.allocation_code, f.amount_usd - coalesce(r.usd, 0) AS amount_usd,"
            " r.usd AS refund_usd, f.people_targeted, f.reported_to_ahub, f.match_method, f.source,"
            " f.updated_at, (f.match_method = 'provisional') AS provisional"
            " FROM aa.activation_funding f LEFT JOIN LATERAL ("
            "  SELECT sum(x.amount_usd) AS usd FROM aa.activation_refund x WHERE "
            + " AND ".join(f"x.{c} = f.{c}" for c in k)
            + " AND x.window_name IS NOT DISTINCT FROM f.window_name"
              " AND (x.allocation_code IS NULL OR x.allocation_code = f.allocation_code)) r ON true)")


def refund_problems(e):
    """Refund rows that match no funding row, or (no allocation named) more than one: the build
    warns, since a refund would then be lost or counted twice."""
    if pd.read_sql("SELECT to_regclass('aa.activation_refund') AS r", e)["r"].iloc[0] is None:
        return []
    r = pd.read_sql(
        """SELECT x.country_iso3, x.hazard, x.event_date, x.window_name, x.event_label, x.event_type,
                  x.fund_code, x.allocation_code, count(f.fund_code) AS n
           FROM aa.activation_refund x LEFT JOIN aa.activation_funding f
             ON f.country_iso3 = x.country_iso3 AND f.hazard = x.hazard AND f.event_date = x.event_date
            AND f.event_label = x.event_label AND f.event_type = x.event_type AND f.fund_code = x.fund_code
            AND f.window_name IS NOT DISTINCT FROM x.window_name
            AND (x.allocation_code IS NULL OR x.allocation_code = f.allocation_code)
           GROUP BY 1, 2, 3, 4, 5, 6, 7, 8 HAVING count(f.fund_code) <> 1""", e)
    return [f"{x.country_iso3}/{x.hazard}/{x.event_date}/{x.window_name or ''}/{x.fund_code}"
            f"{'/' + x.allocation_code if isinstance(x.allocation_code, str) else ''}: "
            f"{'no funding row' if not x.n else f'{x.n} funding rows'}" for x in r.itertuples()]


def pooled_spent(e):
    """(country, hazard, version) whose Country or Regional Fund envelope an activation of that
    version has drawn on (owner, 2026-10-28): a framework being updated after an activation keeps its
    CERF envelope committed, but a pooled fund's allocation is released money from then on, not
    committed — Burkina Faso floods' regional-fund $1M after the September 2025 activation."""
    r = pd.read_sql(
        """SELECT DISTINCT f.country_iso3, f.hazard, a.version
           FROM """ + funding_sql(e) + """ f   -- net of refunds: money sent back is not spent
           JOIN aa.activation a ON a.country_iso3 = f.country_iso3 AND a.hazard = f.hazard
            AND a.event_date = f.event_date AND a.event_type = f.event_type
            AND a.window_name IS NOT DISTINCT FROM f.window_name
            AND coalesce(a.event_label, '') = coalesce(f.event_label, '')
           WHERE f.event_type = 'framework_aa' AND f.amount_usd > 0 AND a.version IS NOT NULL
             AND left(f.fund_code, 4) IN ('cbpf', 'rhpf')""", e)   # no '%': the driver reads it as a parameter
    return {(c, h, str(v)) for c, h, v in r.itertuples(index=False)}


def envelope_gaps(d):
    """Live frameworks with no pre-arranged envelope in any version (listed, never filled)."""
    cur = d["current"]
    live = cur[cur["lifecycle"].isin(["active", "updating", "development"])]
    have = set(zip(d["vfund"]["country_iso3"], d["vfund"]["hazard"]))
    released = {(c, h) for c, h, _ in d.get("pool_spent") or set()}
    return [(r.country_name or r.country_iso3, r.hazard, r.lifecycle) for r in live.itertuples()
            if (r.country_iso3, r.hazard) not in have and (r.country_iso3, r.hazard) not in released]


def envelope_released(d):
    """Live frameworks whose pre-arranged money now is nothing because their only envelope, a
    Country or Regional Fund one, was released by an activation (pooled_spent)."""
    cur = d["current"]
    live = cur[cur["lifecycle"].isin(["active", "updating", "development"])]
    have = set(zip(d["vfund"]["country_iso3"], d["vfund"]["hazard"]))
    released = {(c, h) for c, h, _ in d.get("pool_spent") or set()}
    return [(r.country_name or r.country_iso3, r.hazard, r.lifecycle) for r in live.itertuples()
            if (r.country_iso3, r.hazard) in released and (r.country_iso3, r.hazard) not in have]


def _fetch(e):
    """All row-level frames the dashboards embed."""
    d = {}
    d["current"] = pd.read_sql(
        """SELECT c.*, r.region FROM aa.v_trk_framework_current c
           LEFT JOIN aa.country_hazard r USING (country_iso3, hazard)""", e)
    d["current"] = d["current"].loc[:, ~d["current"].columns.duplicated()]
    pre = pd.read_sql(
        """SELECT country_iso3, hazard, year, kind, fund_code, financier,
                  amount_usd, source, version FROM aa.prearranged_funding
           WHERE amount_usd IS NOT NULL AND year IS NOT NULL""", e)   # annual series: dated rows only
    pre = canonical(pre, ["country_iso3", "hazard", "year", "kind", "fund_code",
                          "financier"])
    # drop 'all' totals when component rows exist for the same framework-year
    comp = set(map(tuple, pre.loc[pre["fund_code"].isin(["cerf", "cbpf-unspecified"]),
                                  ["country_iso3", "hazard", "year"]].values))
    pre = pre[~((pre["fund_code"] == "all")
                & pre.apply(lambda r: (r["country_iso3"], r["hazard"], r["year"])
                            in comp, axis=1))]
    d["prearranged"] = _backfill_years(pre, e)
    d["activation"] = pd.read_sql(
        """SELECT a.country_iso3, a.hazard, a.event_type, a.event_date,
                  a.window_name, a.version, a.people_targeted, a.kb_event_date,
                  f.fund_code, f.allocation_code, f.amount_usd, f.refund_usd, f.provisional,
                  r.region
           FROM """ + funding_sql(e) + """ f   -- released money net of refunds
           -- null-safe: non-framework rows have no window, and a plain USING join silently
           -- dropped them (until 2026-09-30 only framework activations came through)
           JOIN aa.activation a
             ON a.country_iso3 = f.country_iso3 AND a.hazard = f.hazard
            AND a.event_date = f.event_date AND a.event_type = f.event_type
            AND a.window_name IS NOT DISTINCT FROM f.window_name
            AND coalesce(a.event_label, '') = coalesce(f.event_label, '')
           LEFT JOIN aa.country_hazard r
             ON r.country_iso3 = a.country_iso3 AND r.hazard = a.hazard
           WHERE a.event_type NOT IN (""" + _EXCL_SQL + ")", e)
    for p in refund_problems(e):   # a refund that matches no funding row (lost) or two (counted twice)
        print(f"::warning::refund {p}: a refund must match exactly one funding row of its activation")
    d["versions"] = pd.read_sql(
        """SELECT country_iso3, hazard, version, kb_status, valid_from, source,
                  doc_url, analysis_ref, prearranged_usd_doc, supersedes
           FROM aa.framework_version ORDER BY country_iso3, hazard, valid_from""", e)
    # versions of an earlier framework a distinct new one replaced: their activations and
    # money are a retired framework's (old_versions; _layer_of)
    d["old"] = old_versions(d["versions"])
    d["alloc"] = pd.read_sql(
        """SELECT v.fund_type, v.fund_name, v.allocation_code,
                  COALESCE(v.country_iso3, fu.country_iso3) AS country_iso3,
                  v.year, v.amount_usd, v.is_aa, left(v.title, 140) AS title
           FROM aa.v_allocation v
           LEFT JOIN aa.fund fu
             ON fu.pf_id = (CASE WHEN v.fund_type <> 'cerf'
                                  AND split_part(v.allocation_code, '-', 2) ~ '^[0-9]+$'
                            THEN split_part(v.allocation_code, '-', 2)::int END)
           WHERE v.year >= 2006""", e)
    d["subgrant"] = clean_org_names(pd.read_sql(
        """SELECT year, country_iso3, emergency_type, partner_type, localization,
                  partner_name, subgrant_usd, is_aa
           FROM aa.cerf_subgrant WHERE subgrant_usd IS NOT NULL""", e))
    d["cbpf_proj"] = pd.read_sql(
        """SELECT p.allocation_year AS year, p.org_type, p.org_name, p.budget,
                  a.aa_keyword, f.country_code_iso2
           FROM aa.cbpf_project p
           LEFT JOIN aa.cbpf_allocation a
             ON a.pooled_fund_id = p.pooled_fund_id
            AND a.allocation_type_id = p.allocation_type_id
           LEFT JOIN aa.cbpf_fund f ON f.pf_id = p.pooled_fund_id
           WHERE p.budget IS NOT NULL""", e)
    # the sectors of the CERF AA allocations' projects: the Financing page's released money by
    # sector, per allocation (D268). A project still under review has received nothing (as in the
    # money flows): it takes no share
    d["sector"] = pd.read_sql(
        """SELECT p.application_code, c.year, c.country_iso3, s.cerf_sector_name AS sector,
                  s.sector_amount
           FROM aa.cerf_project_sector s
           JOIN aa.cerf_project p USING (project_code)
           JOIN aa.cerf_allocation c ON c.application_code = p.application_code
           WHERE c.application_code IN (""" + _CERF_AA_CODES_SQL + """)
             AND s.sector_amount > 0
             AND lower(coalesce(p.project_status, '')) <> 'under review'""", e)
    d["agency"] = pd.read_sql(
        """SELECT c.year, c.country_iso3, p.agency_short_name AS agency,
                  p.amount_approved, p.application_code, p.project_code,
                  p.year AS project_year, p.project_status
           FROM aa.cerf_project p
           JOIN aa.cerf_allocation c ON c.application_code = p.application_code
           WHERE c.application_code IN (""" + _CERF_AA_CODES_SQL + ")", e)
    d["cva"] = pd.read_sql(
        """SELECT year, country_iso3, agency, emergency_type, cva_usd,
                  people_receiving_cash FROM aa.cerf_cva_history
           WHERE cva_usd IS NOT NULL""", e)
    d["reached"] = pd.read_sql(
        """SELECT p.application_code, c.year, c.country_iso3, p.grp, p.value
           FROM aa.cerf_application_people p
           JOIN aa.cerf_allocation c ON c.application_code = p.application_code
           WHERE p.phase = 'reached' AND p.disaggregation = 'sex_age'
             AND c.application_code IN (""" + _CERF_AA_CODES_SQL + ")", e)
    d["covered"] = pd.read_sql(
        """SELECT DISTINCT ON (country_iso3, hazard) country_iso3, hazard,
                  people_covered
           FROM aa.people_covered WHERE people_covered IS NOT NULL
           ORDER BY country_iso3, hazard, as_of DESC""", e)
    d["gho"] = pd.read_sql(
        """SELECT DISTINCT ON (country_iso3, year) country_iso3, year, in_gho
           FROM aa.plan_inclusion WHERE in_gho IS NOT NULL
           ORDER BY country_iso3, year, source""", e)
    # monitoring months IN ANY YEAR: the current version's own record (version_page
    # monitoring_period.months); the tracking sheets' calendar only where the version has
    # none. (2026-10-01: the sheet is a current-year planner — Niger drought showed only
    # August, the one month left in 2026.)
    d["calendar"] = pd.read_sql(
        """WITH cur AS (
               SELECT l.country_iso3, l.hazard, fv.kb_framework, l.latest_version AS version
               FROM aa.v_framework_lifecycle l
               JOIN aa.framework_version fv ON fv.country_iso3 = l.country_iso3
                AND fv.hazard = l.hazard AND fv.version = l.latest_version),
           ver AS (
               SELECT c.country_iso3, c.hazard, (m.value)::int AS month
               FROM cur c JOIN aa.version_page p ON p.kb_framework = c.kb_framework AND p.version = c.version
               CROSS JOIN LATERAL jsonb_array_elements_text(
                   CASE WHEN jsonb_typeof(p.frontmatter -> 'monitoring_period' -> 'months') = 'array'
                        THEN p.frontmatter -> 'monitoring_period' -> 'months' ELSE '[]'::jsonb END) m
               WHERE m.value ~ '^[0-9]+$'),
           sheet AS (
               SELECT DISTINCT country_iso3, hazard, month FROM aa.framework_calendar
               WHERE phase = 'trigger_window')
           SELECT DISTINCT country_iso3, hazard, month FROM ver WHERE month BETWEEN 1 AND 12
           UNION
           SELECT s.country_iso3, s.hazard, s.month FROM sheet s
           WHERE NOT EXISTS (SELECT 1 FROM ver v WHERE v.country_iso3 = s.country_iso3 AND v.hazard = s.hazard)
           ORDER BY 1, 2, 3""", e)
    d["timeliness"] = pd.read_sql(
        """SELECT application_code, country_iso3, year,
                  erc_endorsement_date, first_project_approved_date,
                  (first_project_approved_date - erc_endorsement_date) AS days
           FROM aa.cerf_allocation
           WHERE aa_keyword AND erc_endorsement_date IS NOT NULL
             AND first_project_approved_date IS NOT NULL""", e)
    d["focal"] = pd.read_sql(
        "SELECT country_iso3, hazard, role, person FROM aa.framework_focal_point", e)
    d["report"] = pd.read_sql(
        """SELECT country_iso3, hazard, report_year, channel, counted
           FROM aa.report_channel_inclusion WHERE counted""", e)
    # AA-tagged CBPF / regional-fund allocations from the OneGMS mirror (tagged by a title
    # keyword heuristic, not by hand). The CBPF modality allocates up front: an allocation
    # behind a framework is PRE-ARRANGED money until an activation draws on it (= a row in
    # activation_funding, entered by hand). Which activations use it (framework / ad hoc or
    # early action) and what was approved decide whether it counts (funding_series).
    # ... or pre-arranged outside a framework (aa.adhoc_prearranged, D223: Kenya's El Niño flood
    # allocation of 2026 must not count as pre-arranged money of Kenya's drought framework)
    has_pa = pd.read_sql("SELECT to_regclass('aa.adhoc_prearranged') AS r", e)["r"].iloc[0] is not None
    af_src = ("(SELECT allocation_code, event_type FROM aa.activation_funding UNION ALL "
              "SELECT allocation_code, 'adhoc_prearranged' FROM aa.adhoc_prearranged "
              "WHERE allocation_code IS NOT NULL) x" if has_pa else "aa.activation_funding")
    d["pre_adhoc"] = read_adhoc_prearranged(e)
    d["cbpf_aa"] = pd.read_sql(
        """SELECT v.allocation_code, v.fund_type, v.fund_name, v.year, v.amount_usd,
                  fu.country_iso3, fu.fund_code, (af.allocation_code IS NOT NULL) AS linked,
                  coalesce(af.by_framework, false) AS by_framework,
                  coalesce(af.by_other, false) AS by_other, ca.approved_budget,
                  left(v.title, 120) AS title
           FROM aa.v_allocation v
           LEFT JOIN aa.fund fu
             ON fu.pf_id = (CASE WHEN split_part(v.allocation_code, '-', 2) ~ '^[0-9]+$'
                            THEN split_part(v.allocation_code, '-', 2)::int END)
           LEFT JOIN (SELECT allocation_code,
                             bool_or(event_type = 'framework_aa') AS by_framework,
                             bool_or(event_type <> 'framework_aa') AS by_other
                      FROM """ + af_src + """ GROUP BY 1) af
             ON af.allocation_code = v.allocation_code
           LEFT JOIN aa.cbpf_allocation ca
             ON 'cbpf-' || ca.pooled_fund_id || '-' || ca.allocation_type_id = v.allocation_code
           WHERE v.is_aa AND v.fund_type <> 'cerf'""", e)
    d["vfund"] = prearranged_now(e)
    d["pool_spent"] = pooled_spent(e)   # pooled envelopes released by an activation (prearranged_now leaves them out)
    # versions that allow N activations before re-endorsement: their envelope is reported N times
    # (prearranged_now above, funding_series and the Financing page's split by agency / sector)
    d["act_factors"] = activation_factors(e)
    d["windows"] = pd.read_sql(
        """SELECT w.country_iso3, r.country_name, w.hazard, w.version, w.window_name,
                  w.basis, w.all_in, w.allocation_usd,
                  p.return_period, p.activation_prob, p.n_activations, p.analysis_years,
                  p.analysis_start, p.analysis_end, to_jsonb(w) -> 'analysis_gap_years' AS analysis_gap_years, s.triggered, s.triggered_on, l.lifecycle,
                  (l.latest_version = w.version) AS is_latest
           FROM aa.window w
           JOIN aa.country_hazard r ON r.country_iso3 = w.country_iso3 AND r.hazard = w.hazard
           LEFT JOIN aa.v_window_performance p
             ON p.country_iso3 = w.country_iso3 AND p.hazard = w.hazard
            AND p.version = w.version AND p.window_name = w.window_name
           LEFT JOIN aa.window_status s
             ON s.country_iso3 = w.country_iso3 AND s.hazard = w.hazard
            AND s.version = w.version AND s.window_name = w.window_name
           LEFT JOIN aa.v_framework_lifecycle l
             ON l.country_iso3 = w.country_iso3 AND l.hazard = w.hazard""", e)
    d["plan_rows"] = pd.read_sql(
        """SELECT f.country_iso3, r.country_name, f.hazard, f.version, f.window_name, f.agency,
                  f.sector, f.amount_usd, f.fund_code, l.lifecycle
           FROM aa.v_window_funding_split f
           JOIN aa.v_framework_lifecycle l
             ON l.country_iso3 = f.country_iso3 AND l.hazard = f.hazard
            AND l.latest_version = f.version
           JOIN aa.country_hazard r ON r.country_iso3 = f.country_iso3 AND r.hazard = f.hazard
           WHERE f.amount_usd IS NOT NULL AND (f.agency IS NOT NULL OR f.sector IS NOT NULL)
             AND f.kind = 'prearranged'
             AND l.lifecycle IN ('active', 'updating', 'development')""", e)
    # the co-financing lines of the live frameworks' latest versions: the undated rows a
    # framework document states, naming who co-finances (with an agency or not, so not in
    # aa.prearranged_funding alone) — the Financing page splits each framework's co-financing
    # now in their proportions
    d["cof_lines"] = pd.read_sql(
        """SELECT f.country_iso3, f.hazard, f.version, f.financier, f.agency, f.amount_usd,
                  f.source, f.updated_at
           FROM aa.window_funding f
           JOIN aa.v_framework_lifecycle l
             ON l.country_iso3 = f.country_iso3 AND l.hazard = f.hazard
            AND l.latest_version = f.version
           WHERE f.kind = 'cofinancing' AND f.year IS NULL AND f.amount_usd IS NOT NULL
             AND l.lifecycle IN ('active', 'updating', 'development')""", e)
    d["act_all"] = pd.read_sql(
        """SELECT a.*, r.country_name FROM aa.activation a
           LEFT JOIN aa.country_hazard r ON r.country_iso3 = a.country_iso3 AND r.hazard = a.hazard
           WHERE a.event_type NOT IN (""" + _EXCL_SQL + """)
           ORDER BY a.event_date DESC""", e)
    d["act_url"] = pd.read_sql(
        """SELECT country_iso3, hazard, event_date, window_name, url
           FROM aa.window_activation WHERE url IS NOT NULL""", e)
    # donor contributions to the funds (OneGMS mirrors, ds-cerf-supplement) and donor
    # earmarks to the OCHA AA project (hand-entered) — the donor-shares page. Tolerant of
    # a snapshot taken before the mirror existed: the page then says so.
    try:
        d["contrib"] = pd.read_sql(
            """SELECT v.fund_type, v.fund_name, v.donor, v.donor_type, v.year,
                      v.paid_usd, v.pledged_usd,
                      CASE WHEN v.fund_type = 'cerf' THEN 'cerf' ELSE fu.fund_code END
                          AS fund_code
               FROM aa.v_contribution v
               LEFT JOIN aa.fund fu ON fu.pf_id = v.pooled_fund_id
               WHERE v.year >= 2020""", e)
        d["build"] = pd.read_sql(
            "SELECT donor, year, amount_usd, purpose, source FROM aa.build_contribution", e)
    except Exception as exc:  # missing view/table in an older snapshot
        print(f"  donor shares: contribution tables unavailable ({exc.__class__.__name__})")
        d["contrib"] = pd.DataFrame(columns=["fund_type", "fund_name", "donor", "donor_type",
                                             "year", "paid_usd", "pledged_usd", "fund_code"])
        d["build"] = pd.DataFrame(columns=["donor", "year", "amount_usd", "purpose", "source"])
    # CERF AA sub-grants with the receiving agency (the partner view on the Funding page
    # and the "funded sub-grantees" block of the framework pages)
    # dated by the allocation's year, as the agency totals are (the sub-grant sheet's own year
    # runs a year early for some: CERF-HTI-24-RR-1399, a 2025 allocation, was dated 2024)
    # The AA sub-grants are those of the AA allocations the site counts (_CERF_AA_CODES_SQL), as
    # the Activities page reads them — not the sheet's is_aa flag, which misses four of them
    # (NER 2022, NPL 2021, MDG 2023, TLS 2024: $4.0M; 2026-10-28)
    d["subgrant_aa"] = clean_org_names(pd.read_sql(
        """SELECT g.project_code, g.application_code, g.agency, coalesce(c.year, g.year) AS year,
                  g.country_iso3, g.partner_name, g.partner_acronym, g.partner_type, g.localization,
                  g.subgrant_usd
           FROM aa.cerf_subgrant g
           LEFT JOIN aa.cerf_allocation c ON c.application_code = g.application_code
           WHERE g.application_code IN (""" + _CERF_AA_CODES_SQL + """)
             AND g.subgrant_usd IS NOT NULL""", e))
    # the agency × sector split of EVERY version (the framework pages show the current
    # version's split next to its envelope; plan_rows above keeps only the live ones)
    d["split_all"] = pd.read_sql(
        """SELECT country_iso3, hazard, version, window_name, agency, sector, fund_code,
                  amount_usd
           FROM aa.v_window_funding_split
           WHERE kind = 'prearranged' AND amount_usd IS NOT NULL
             AND (agency IS NOT NULL OR sector IS NOT NULL)""", e)
    d["env_all"] = pd.read_sql(
        """SELECT country_iso3, hazard, version, fund_code, total_usd
           FROM aa.v_version_funding WHERE kind = 'prearranged' AND fund_code IS NOT NULL""", e)
    # learning documents and framework partners: filled by a parallel import, possibly
    # empty (or absent in an older snapshot) — every consumer degrades to "none yet".
    # Internal documents are NEVER rendered: filtered out here, at the source. Neither are
    # posts on X/Twitter (NOT_SOCIAL_SQL).
    try:
        # the publication month (2026-10-23) is NULL until ensure_schema has added the column
        # on dev and a snapshot carries it: the page shows the year alone meanwhile
        has_month = not pd.read_sql(
            """SELECT 1 FROM information_schema.columns WHERE table_schema = 'aa'
                 AND table_name = 'learning_document' AND column_name = 'month'""", e).empty
        month = "month" if has_month else "NULL::smallint AS month"
        d["learning"] = pd.read_sql(
            f"""SELECT id, title, url, publisher, year, {month}, doc_type, scope, country_iso3,
                      hazard, premises, key_stat, summary, section, source
               FROM aa.learning_document WHERE NOT internal AND {NOT_SOCIAL_SQL}
               ORDER BY year DESC NULLS LAST, {"month DESC NULLS LAST, " if has_month else ""}title""", e)
        d["learning"]["url"] = no_placeholder(d["learning"]["url"])
        d["n_internal_docs"] = int(pd.read_sql(
            "SELECT count(*) AS n FROM aa.learning_document WHERE internal", e)["n"].iloc[0])
    except Exception as exc:
        print(f"  learning: aa.learning_document unavailable ({exc.__class__.__name__})")
        d["learning"] = pd.DataFrame(columns=["id", "title", "url", "publisher", "year", "month",
                                              "doc_type", "scope", "country_iso3", "hazard",
                                              "premises", "key_stat", "summary", "section",
                                              "source"])
        d["n_internal_docs"] = 0
    try:
        d["partners"] = pd.read_sql(
            """SELECT country_iso3, hazard, version, name, acronym, org_type, roles,
                      agency_parent, amount_usd, evidence, source
               FROM aa.framework_partner ORDER BY org_type, name""", e)
    except Exception as exc:
        print(f"  partners: aa.framework_partner unavailable ({exc.__class__.__name__})")
        d["partners"] = pd.DataFrame(columns=["country_iso3", "hazard", "version", "name",
                                              "acronym", "org_type", "roles", "agency_parent",
                                              "amount_usd", "evidence", "source"])
    # ---- framework pages: version metadata (for the version diff), the backtest, the
    # activation links; funding page: the flow Sankey. Each tolerant of an older snapshot.
    def _opt(key, sql, cols):
        try:
            d[key] = pd.read_sql(sql, e)
        except Exception as exc:
            print(f"  {key}: unavailable ({exc.__class__.__name__})")
            d[key] = pd.DataFrame(columns=cols)
    _opt("vpage", """SELECT kb_framework, version::text AS version, frontmatter, triggers
                     FROM aa.version_page""", ["kb_framework", "version", "frontmatter", "triggers"])
    _opt("fv_meta", """SELECT country_iso3, hazard, version::text AS version, kb_framework,
                              valid_from, valid_until, note, analysis_ref, doc_url, doc_title
                       FROM aa.framework_version ORDER BY country_iso3, hazard, valid_from""",
         ["country_iso3", "hazard", "version", "kb_framework", "valid_from", "valid_until", "note",
          "analysis_ref", "doc_url", "doc_title"])
    try:   # with the dated columns when the DB has them (event_date, event_time, …)
        d["sim"] = read_simulated(e)
    except Exception as exc:
        print(f"  sim: unavailable ({exc.__class__.__name__})")
        d["sim"] = pd.DataFrame(columns=["country_iso3", "hazard", "version", "window_name",
                                         "event_year", "event_label", *SIM_DATED])
    try:   # every event a backtest tested, met or not (D189); empty before the schema pass
        d["bt_events"] = read_backtest_events(e)
    except Exception as exc:
        print(f"  bt_events: unavailable ({exc.__class__.__name__})")
        d["bt_events"] = pd.DataFrame(columns=BT_EVENT_COLS)
    _opt("wact", """SELECT country_iso3, hazard, event_date::text AS event_date, window_name,
                           full_activation FROM aa.window_activation""",
         ["country_iso3", "hazard", "event_date", "window_name", "full_activation"])
    _opt("cerf_year", "SELECT application_code, year FROM aa.cerf_allocation",
         ["application_code", "year"])
    _opt("cbpf_org", """SELECT p.allocation_year AS year, fu.fund_code, p.org_type,
                               sum(p.budget) AS usd
                        FROM aa.cbpf_project p
                        JOIN aa.cbpf_allocation a ON a.pooled_fund_id = p.pooled_fund_id
                         AND a.allocation_type_id = p.allocation_type_id
                        LEFT JOIN aa.fund fu ON fu.pf_id = p.pooled_fund_id
                        WHERE a.aa_keyword AND p.budget IS NOT NULL GROUP BY 1, 2, 3""",
         ["year", "fund_code", "org_type", "usd"])
    d["fund_names"] = pd.read_sql("SELECT fund_code, fund_type, name, country_iso3 FROM aa.fund", e)
    REGIONAL_FUNDS.clear()
    REGIONAL_FUNDS.update(d["fund_names"].loc[d["fund_names"]["fund_type"] == "regional_fund", "fund_code"])
    REGIONAL_FUND_NAMES.clear()
    REGIONAL_FUND_NAMES.update({r.fund_code: (r.name if isinstance(r.name, str) else "") for r in d["fund_names"].itertuples()
                                if r.fund_type == "regional_fund"})
    # Financing money flows: CBPF AA project budgets by grantee organisation (named grantees;
    # cbpf_org above keeps the type-only split for an older snapshot)
    _opt("cbpf_org_name", """SELECT p.allocation_year AS year, fu.fund_code,
                                    coalesce(p.org_name, 'organisation not recorded') AS org_name, p.org_type,
                                    sum(p.budget) AS usd
                             FROM aa.cbpf_project p
                             JOIN aa.cbpf_allocation a ON a.pooled_fund_id = p.pooled_fund_id
                              AND a.allocation_type_id = p.allocation_type_id
                             LEFT JOIN aa.fund fu ON fu.pf_id = p.pooled_fund_id
                             WHERE a.aa_keyword AND p.budget IS NOT NULL
                             GROUP BY 1, 2, 3, 4""",
         ["year", "fund_code", "org_name", "org_type", "usd"])
    # ... and, released, the grantees of the allocation each activation drew on (D192), whatever
    # its title says: only the listed projects where it paid for other things too
    # (aa.activation_funding_project; an older snapshot without the table: all its projects)
    has_afp = pd.read_sql("SELECT to_regclass('aa.activation_funding_project') AS r", e)["r"].iloc[0] is not None
    listed = """
                                AND (p.chf_project_code IN (SELECT x.project_code FROM aa.activation_funding_project x
                                                            WHERE x.allocation_code = f.allocation_code)
                                     OR NOT EXISTS (SELECT 1 FROM aa.activation_funding_project x
                                                    WHERE x.allocation_code = f.allocation_code))"""
    _opt("cbpf_alloc_org", """SELECT f.allocation_code,
                                     coalesce(p.org_name, 'organisation not recorded') AS org_name, p.org_type,
                                     sum(p.budget) AS usd
                              FROM (SELECT DISTINCT allocation_code FROM aa.activation_funding
                                    WHERE fund_code <> 'cerf' AND allocation_code ~ '^cbpf-[0-9]+-[0-9]+$'"""
         + ("""
                                    UNION SELECT allocation_code FROM aa.adhoc_prearranged
                                    WHERE fund_code <> 'cerf' AND allocation_code ~ '^cbpf-[0-9]+-[0-9]+$'"""
            if has_pa else "") + """) f
                              JOIN aa.cbpf_project p
                                ON 'cbpf-' || p.pooled_fund_id || '-' || p.allocation_type_id = f.allocation_code
                              WHERE p.budget IS NOT NULL""" + (listed if has_afp else "") + """
                              GROUP BY 1, 2, 3""",
         ["allocation_code", "org_name", "org_type", "usd"])
    # ... and the clusters of the same projects (the Financing page's released money by sector,
    # D268): a project's budget by cluster, else its budget times the cluster's percentage
    _opt("cbpf_alloc_cluster", """SELECT f.allocation_code, c.cluster AS sector,
                                         sum(coalesce(c.budget_by_cluster,
                                                      p.budget * c.cluster_percentage / 100.0)) AS usd
                              FROM (SELECT DISTINCT allocation_code FROM aa.activation_funding
                                    WHERE fund_code <> 'cerf' AND allocation_code ~ '^cbpf-[0-9]+-[0-9]+$') f
                              JOIN aa.cbpf_project p
                                ON 'cbpf-' || p.pooled_fund_id || '-' || p.allocation_type_id = f.allocation_code
                              JOIN aa.cbpf_project_cluster c ON c.chf_project_code = p.chf_project_code
                              WHERE p.budget IS NOT NULL""" + (listed if has_afp else "") + """
                              GROUP BY 1, 2""",
         ["allocation_code", "sector", "usd"])
    if has_afp:   # a listed project that is not one of its allocation's would drop out unseen
        for r in pd.read_sql("""SELECT x.allocation_code, x.project_code FROM aa.activation_funding_project x
                                WHERE NOT EXISTS (SELECT 1 FROM aa.cbpf_project p
                                                  WHERE p.chf_project_code = x.project_code
                                                    AND 'cbpf-' || p.pooled_fund_id || '-' || p.allocation_type_id
                                                        = x.allocation_code)""", e).itertuples():
            print(f"::warning::money flows: listed project {r.project_code} is not a project of "
                  f"allocation {r.allocation_code} in the mirror")
    _resolve_pooled_fund(d)
    _canonical_org_names(d)
    _merge_labels(d)
    return d


# the same agency under two names (PAHO is WHO's regional office for the Americas)
AGENCY_ALIAS = {"WHO": "WHO (incl. PAHO)", "PAHO": "WHO (incl. PAHO)", "WHO/PAHO": "WHO (incl. PAHO)",
                "OPS": "WHO (incl. PAHO)", "OPS/OMS": "WHO (incl. PAHO)", "OMS": "WHO (incl. PAHO)"}
# co-financers under one name (the Financing page's chart by co-financer): the agencies as above,
# and the Red Cross emergency fund by its owner's name
COF_ALIAS = {**AGENCY_ALIAS, "PAHO/WHO": "WHO (incl. PAHO)", "DREF": "IFRC DREF"}
# a co-financing line that names a group, not an organisation: a total in words
# ('partners will contribute up to USD 3.7 million'), never one co-financer's share
COF_GROUP = {"partners", "other partners"}


def _cof_base(financier):
    """A financier without its trailing parenthetical (the kind of money or the channel:
    'FAO (preparedness co-financing)', 'DFAT (via Nepal Multi-Partner Trust Fund)')."""
    fin = financier.strip() if isinstance(financier, str) else ""
    return re.sub(r"\s*\([^()]*\)\s*$", "", fin).strip()


def cof_who(financier, agency):
    """The co-financer a co-financing line names, one name per organisation (2026-10-28 owner
    comment): the financier without its parenthetical; an agency's own money ('Agency
    co-financing (GFFO)', 'WFP HQ Trust Fund…') under the agency. None for a line that names
    no one, or only a group (COF_GROUP)."""
    base, ag = _cof_base(financier), agency.strip() if isinstance(agency, str) else ""
    if ag and (not base or base.lower().startswith("agency co-financ")
               or re.match(re.escape(ag) + r"\b", base)):
        base = ag
    return None if not base or base.lower() in COF_GROUP else COF_ALIAS.get(base, base)


def _merge_labels(d):
    """One name per agency and per sector in the money charts (2026-10-16 LAC review: PAHO
    and WHO, food security and food assistance, were shown apart). Sectors go to the Plan
    page's IASC buckets where a label maps to exactly one; a combined label ('WASH &
    Nutrition') keeps its own name, since its money can't be split."""
    from page_plan import OTHER_SECTOR, _buckets
    def sector(x):
        if x is None or (isinstance(x, float) and pd.isna(x)):
            return x
        b = _buckets(x)
        return b[0] if len(b) == 1 and b[0] != OTHER_SECTOR else x
    for k in ("agency", "plan_rows", "split_all"):
        if k in d and "agency" in d[k]:
            d[k]["agency"] = d[k]["agency"].map(lambda x: AGENCY_ALIAS.get(x, x) if isinstance(x, str) else x)
    for k in ("sector", "plan_rows", "split_all", "cbpf_alloc_cluster"):
        if k in d and "sector" in d[k]:
            d[k]["sector"] = d[k]["sector"].map(sector)


def _resolve_pooled_fund(d):
    """'cbpf-unspecified' (a sheet row that named no pooled fund) -> the country's own pooled
    fund, where the registry knows exactly one for that country (a CBPF, or a regional fund's
    country window). 2026-10-02 meeting: the 2023 non-framework allocations of Somalia, South Sudan
    and Yemen sat in one 'CBPF (fund not recorded)' node with no donors, so Yemen looked
    missing. A country with no registered fund, or several, keeps 'cbpf-unspecified'."""
    reg = d["fund_names"]
    pf = reg[(reg["fund_type"] != "cerf") & reg["country_iso3"].notna()]
    one = {c: g.iloc[0] for c, g in pf.groupby("country_iso3")["fund_code"] if len(g) == 1}
    for k in ("prearranged", "activation"):
        df = d[k]
        m = (df["fund_code"] == "cbpf-unspecified") & df["country_iso3"].isin(one)
        df.loc[m, "fund_code"] = df.loc[m, "country_iso3"].map(one)
    # a resolved row can now meet a row that named the fund: one per key, by source priority
    d["prearranged"] = canonical(d["prearranged"], ["country_iso3", "hazard", "year", "kind",
                                                    "fund_code", "financier"])


def _dash_page(page, name, title, intro, panels_html, data_json, js_body):
    # the card under the page's box: left out when a page has nothing to add to the box
    body = f"""
{f"<div class='card'>{intro}</div>" if intro else ""}
{panels_html}
<script src="chart.umd.js"></script>
<script>window.D = {data_json}; window.REGIONAL_FUNDS = {json.dumps(sorted(REGIONAL_FUNDS))};</script>
<script>{DASH_JS}\n{js_body}</script>
<style>{DASH_CSS}</style>"""
    page(name, title, body)


def _records(df, cols=None):
    df = df if cols is None else df[cols]
    return json.dumps(json.loads(df.to_json(orient="records")), default=str)


def funding_series(d, released="framework"):
    """The annual series the Funding page charts — and the donor-shares page attributes.
    pre: pre-arranged rows per framework-year (sheets/KB/entries, canonical) plus
    AA-tagged CBPF/RhPF allocations from the OneGMS mirror (specific fund_code where
    aa.fund knows the pooled fund). act: allocation drawn per activation × fund."""
    pre = d["prearranged"].copy()
    pre["hz"] = pre["hazard"].map(haz)
    cur = d["current"]
    reg_map = dict(zip(zip(d["current"]["country_iso3"], d["current"]["hazard"]),
                       d["current"]["region"]))
    pre["region"] = [reg_map.get((c, h)) or "?" for c, h in
                     zip(pre["country_iso3"], pre["hazard"])]
    act = d["activation"].copy()
    # released money: framework activations by default (what every total showed until
    # 2026-09-30 and what matches the digest); released="all" adds ad hoc AA allocations,
    # for pages with an ad hoc toggle. Early action never comes through (EXCLUDED_EVENT_TYPES).
    if released == "framework":
        act = act[act["event_type"] == "framework_aa"]
    act["hz"] = act["hazard"].map(haz)
    gho = d["gho"]
    gho_set = set(map(tuple, gho.loc[gho["in_gho"], ["country_iso3", "year"]].values))
    pre["in_gho"] = [
        (c, y) in gho_set for c, y in zip(pre["country_iso3"], pre["year"])]
    act["year"] = act["event_date"].str[:4].astype(int)
    act["in_gho"] = [
        (c, y) in gho_set for c, y in zip(act["country_iso3"], act["year"])]

    # CBPF / regional-fund pre-arranged money comes from the OneGMS mirror (AA-tagged
    # allocations, allocated up front); sheet-era CBPF rows are kept only for country-years
    # the mirror does not cover, so the same money is never counted twice.
    # 2026-10-02: only where a framework stood behind the allocation — one drawn by a
    # framework activation, or one drawn by no activation, approved, in a country with a
    # framework version in force that year. One drawn by an ad hoc or early-action
    # allocation is released money (or none), never a stock; one with no framework behind
    # it (Sudan's) is not pre-arranged; one never approved did not happen.
    import datetime as _dt
    cb = d["cbpf_aa"].copy()
    fvm = d["fv_meta"]
    vf_y = pd.to_datetime(fvm["valid_from"].astype(str), errors="coerce").dt.year
    vu_y = (pd.to_datetime(fvm["valid_until"].astype(str), errors="coerce").dt.year
            if "valid_until" in fvm.columns else pd.Series(float("nan"), index=fvm.index))
    in_force = {(c, int(y)) for c, a, b in zip(fvm["country_iso3"], vf_y, vu_y) if pd.notna(a)
                for y in range(int(a), (int(b) if pd.notna(b) else _dt.date.today().year) + 1)}
    by_fw = cb["by_framework"].fillna(False).astype(bool) if "by_framework" in cb else cb["linked"].astype(bool)
    by_other = cb["by_other"].fillna(False).astype(bool) if "by_other" in cb else pd.Series(False, index=cb.index)
    approved = (pd.to_numeric(cb["approved_budget"], errors="coerce").fillna(1) > 0
                if "approved_budget" in cb else pd.Series(True, index=cb.index))
    standing = pd.Series([(c, int(y)) in in_force for c, y in zip(cb["country_iso3"], cb["year"])],
                         index=cb.index)
    cb = cb[by_fw | (~by_other & approved & standing)]
    live = cur[cur["lifecycle"].isin(["active", "updating", "development"])]
    hz_by_c = live.groupby("country_iso3")["hazard"].agg(
        lambda x: x.iloc[0] if x.nunique() == 1 else "multi")
    cb["hazard"] = cb["country_iso3"].map(hz_by_c).fillna("?")
    cb["hz"] = cb["hazard"].map(haz)
    cb["region"] = cb["country_iso3"].map(
        dict(zip(cur["country_iso3"], cur["region"]))).fillna("?")
    cb["kind"] = "prearranged"
    cb["fund_code"] = cb["fund_code"].fillna(
        cb["fund_type"].map({"regional_fund": "rhpf"}).fillna("cbpf"))
    cb["financier"] = cb["fund_name"]
    cb["source"] = "onegms-mirror"
    cb["version"] = None            # a country-level allocation: no framework version
    cb["in_gho"] = [(c, y) in gho_set for c, y in zip(cb["country_iso3"], cb["year"])]
    mirror_cy = set(zip(cb["country_iso3"], cb["year"]))
    pre = pre[~(pre["fund_code"].str.startswith(("cbpf", "rhpf"))
                & pd.Series([(c, y) in mirror_cy for c, y in
                             zip(pre["country_iso3"], pre["year"])], index=pre.index))]
    pre = pd.concat([pre, cb[pre.columns]], ignore_index=True)
    # a version that allows N activations before it must be endorsed again (activation_factors):
    # its pre-arranged rows count N times, as prearranged_now does for the current year (whose
    # rows, already multiplied, replace this year's below — never multiplied twice): the CERF rows
    # only, as there. Co-financing is left as recorded.
    # A reported row can already be the total for all N (CERF's sheets list DRC cholera's
    # all-activations total, but the storm frameworks per activation; D231), so the product is
    # guarded: a row at most the version's per-activation CERF envelope (v_version_funding) is one
    # activation's and counts N times; a larger row is already (part of) the all-activations total
    # and is taken as reported, at most N times that envelope. No envelope recorded (or one of 0):
    # multiplied as before. None of today's past-year rows is of the second kind (2026-11-16).
    fac = d.get("act_factors") or {}
    if fac:
        n = pd.Series([fac.get((c, h, str(v)), 1) if k == "prearranged" and f == "cerf" else 1
                       for c, h, v, k, f in zip(pre["country_iso3"], pre["hazard"], pre["version"], pre["kind"],
                                                pre["fund_code"])],
                      index=pre.index, dtype=float)
        ea = d.get("env_all")
        per_act = ({} if ea is None or not len(ea) else
                   {(r.country_iso3, r.hazard, str(r.version)): float(r.total_usd)
                    for r in ea[ea["fund_code"] == "cerf"].itertuples()
                    if pd.notna(r.total_usd) and float(r.total_usd) > 0})
        env1 = pd.Series([per_act.get((c, h, str(v)), float("inf")) for c, h, v in
                          zip(pre["country_iso3"], pre["hazard"], pre["version"])], index=pre.index, dtype=float)
        amt = pre["amount_usd"].astype(float)
        one = amt <= env1 * 1.01                     # one activation's figure (NaN: False, left as is)
        pre["amount_usd"] = amt.where(n == 1, amt.where(~one, amt * n).clip(upper=env1 * n))
    # the current year is pre-arranged money NOW (prearranged_now: the framework records), not
    # the sheets or the mirror — one figure on every page. Past years keep the reported series
    # until the official year-end reports are loaded.
    import datetime as _dt
    yr = _dt.date.today().year
    now = d["vfund"].rename(columns={"total_usd": "amount_usd"}).copy()
    now = now.assign(year=yr, kind="prearranged", financier=None, source="framework-record",
                     hz=now["hazard"].map(haz),
                     region=[reg_map.get((c, h)) or "?" for c, h in zip(now["country_iso3"], now["hazard"])],
                     in_gho=[(c, yr) in gho_set for c in now["country_iso3"]])
    pre = pd.concat([pre[~((pre["kind"] == "prearranged") & (pre["year"] == yr))], now[pre.columns]],
                    ignore_index=True)
    return pre, act


def cofinancing_now(d, cof, cy):
    """Each framework's co-financing NOW, by co-financer (2026-10-28 owner comment: the sheets'
    yearly totals name no one; the framework documents do) — the Financing page's charts and the
    map's current year count it. cof: the dated co-financing rows (funding_series, kind
    'cofinancing'). A framework's figure is its current-year total (the sheet totals are
    authoritative for amounts), split in the proportions of the lines its latest version states
    (d["cof_lines"]) when the lines make the total within 5% (the document's own figures), or
    exceed a total reported for the same version (scaled down to it); lines short of the total
    keep their stated figures and leave the rest 'not recorded'; an earlier version's smaller total
    gives way to the lines; the lines themselves where no yearly total is recorded; the total under its own financier ("not
    recorded" when it names none) where no line does. A line naming only a group ('partners',
    COF_GROUP) is a total in words, not a line. One source per version (the most recently
    entered), so a document read twice is not counted twice — but a later entry of other lines
    for the same version under a new source would hide the earlier set: enter a version's lines
    together, under one source. A dated row that also carries an agency is in neither the
    totals (aa.prearranged_funding) nor the lines (undated): none is recorded today.
    Co-financing is part of what a framework has pre-arranged: a live framework whose LATEST
    version's pre-arranged money was all released by an activation (a Country or Regional Fund
    envelope, D134) and that holds no pre-arranged money now has no co-financing now either. Its
    co-financing stays recorded on its version (D188: Burkina Faso floods). A pooled envelope spent
    under an earlier version does not count (Nigeria floods, Afghanistan drought: their new versions
    have envelopes of their own), nor does a retired framework, whose co-financing the Financing page
    keeps (D150). Rows: country_iso3, hazard, version, who, detail (the line as recorded), amount_usd."""
    released = set()
    if "vfund" in d and "current" in d and d.get("pool_spent"):
        cur = d["current"]
        live_latest = {(c, h, str(v)) for c, h, v, lc in zip(cur["country_iso3"], cur["hazard"],
                                                           cur["latest_version"], cur["lifecycle"])
                       if lc in ("active", "updating", "development")}
        released = ({(c, h) for c, h, v in d["pool_spent"] if (c, h, str(v)) in live_latest}
                    - set(zip(d["vfund"]["country_iso3"], d["vfund"]["hazard"])))
    ln = d["cof_lines"].copy()
    ln = ln[[not (_cof_base(f).lower() in COF_GROUP and not isinstance(a, str))
             for f, a in zip(ln["financier"], ln["agency"])]]
    if len(ln):
        last = ln.sort_values("updated_at").groupby(["country_iso3", "hazard"])["source"].last()
        ln = ln[[last.get((c, h)) == s for c, h, s in zip(ln["country_iso3"], ln["hazard"], ln["source"])]]
    tot = cof[(cof["kind"] == "cofinancing") & (cof["year"] == cy) & cof["amount_usd"].notna()]
    out = []
    for c, h in sorted(set(zip(tot["country_iso3"], tot["hazard"])) | set(zip(ln["country_iso3"], ln["hazard"]))):
        if (c, h) in released:
            continue
        t = tot[(tot["country_iso3"] == c) & (tot["hazard"] == h)]
        lk = ln[(ln["country_iso3"] == c) & (ln["hazard"] == h)]
        if len(lk) and lk["amount_usd"].sum() > 0:
            lsum, tsum = float(lk["amount_usd"].sum()), float(t["amount_usd"].sum()) if len(t) else None
            # the total split in the lines' proportions only when both belong to the same version (or
            # nearly agree): another version's lines would put figures on organisations that no
            # document states (review of PR #58: Cuba's 2025 total over the 2026 lines gave WFP $2.3M,
            # the document $218k). Otherwise the lines count as stated and whatever the total holds
            # beyond them stays unattributed ('not recorded'); a later document stating more than an
            # older version's total counts its lines.
            # proportional only where the lines nearly make the total, or (same version) exceed it and
            # the total binds; lines short of the total keep their stated figures and the shortfall
            # stays 'not recorded' (Niger floods: FAO's $100k stated, WFP's amount still to confirm)
            same_v = tsum is not None and set(t["version"].astype(str)) == set(lk["version"].astype(str))
            same = tsum is not None and (abs(lsum - tsum) <= 0.05 * tsum or (same_v and lsum > tsum))
            f = tsum / lsum if same else 1.0
            rest = round(tsum - lsum, 2) if tsum is not None and not same and tsum > lsum else 0.0
            parts = [(r.version, r.financier, r.agency, round(float(r.amount_usd * f), 2)) for r in lk.itertuples()]
            # cents: the parts add up to the framework's figure exactly
            fig = round(tsum if same else lsum, 2)
            v, fin, ag, usd = parts[-1]
            parts[-1] = (v, fin, ag, round(usd + fig - sum(x[3] for x in parts), 2))
            if rest:
                parts.append((t["version"].iloc[-1], None, None, rest))
        else:
            parts = [(r.version, r.financier, None, float(r.amount_usd)) for r in t.itertuples()]
        for v, fin, ag, usd in parts:
            fin = fin if isinstance(fin, str) else ""
            ag = ag if isinstance(ag, str) else ""
            out.append({"country_iso3": c, "hazard": h, "version": v,
                        "who": cof_who(fin, ag) or "not recorded", "amount_usd": usd,
                        "detail": " — ".join(x for x in (fin, ag if ag not in fin else "") if x)})
    return pd.DataFrame(out, columns=["country_iso3", "hazard", "version", "who", "detail", "amount_usd"])

# Recipient categories of the money-flow Sankey: the colour of every recipient node, at every
# level (agencies / grantees, and the final column). Keys are carried in the node ids; the
# labels, plurals and colours live in FLOW_JS (CAT_*). Plural only for the fallback nodes.
RECIPIENT_PLURAL = {"un": "UN agencies", "ingo": "international NGOs", "nngo": "national / local NGOs",
                    "gov": "government partners", "rc": "Red Cross / Red Crescent", "oth": "other partners",
                    "nr": "type not recorded"}


def _recipient_cat(t):
    """A CERF sub-grant partner type (INGO, NNGO, GOV, RedC, TBD) or a CBPF org type
    (International NGO, National NGO, UN Agency, Red Cross/Red Crescent Organization, Others)
    -> a recipient category key: un, ingo, nngo, gov, rc, oth, nr (not recorded)."""
    u = " ".join(str(t or "").split()).upper()
    if not u or u in ("NAN", "NONE", "TBD"):
        return "nr"
    if u == "INGO" or "INTERNATIONAL" in u:
        return "ingo"
    if u in ("NNGO", "LNGO") or "NATIONAL" in u or "LOCAL" in u:
        return "nngo"
    if u.startswith("GOV"):
        return "gov"
    if u.startswith("REDC") or "RED CROSS" in u or "RED CRESCENT" in u:
        return "rc"
    if u in ("UN", "UN AGENCY", "UN AGENCIES"):
        return "un"
    return "oth"


def _agency_node(name):
    """A CERF / framework-split agency -> its node key 'cat|name': UN (CERF funds UN agencies
    only; the framework splits name UN agencies), not recorded for a placeholder."""
    import re as _re
    n = str(name)
    return ("nr|" if _re.search(r"to be determined|not recorded", n, _re.IGNORECASE) else "un|") + n


# a UN agency as the Country and Regional Funds write it ('World Food Programme', 'Programme
# Alimentaire Mondial', 'The UN Refguee Agency') -> the short name CERF's projects use, so one
# agency is one box in the money-flow chart (D192). Read on the name folded to lower case.
UN_SHORT = [
    (r"\bworld food programme\b|\bprogramme alimentaire mondial\b|^wfp$", "WFP"),
    (r"\bunited nations children'?s fund\b|^unicef$", "UNICEF"),
    (r"\borgani[sz]ation (?:internationale )?(?:for|pour les) migrations?\b|^iom$", "IOM"),
    (r"\bworld health organi[sz]ation\b|\bpan american health organi[sz]ation\b|^who$|^paho$", "WHO"),
    (r"\bhigh commissionn?er for refugees\b|\bun ref[a-z]{3,4} agency\b|^unhcr$", "UNHCR"),
    (r"\bfood and agriculture organi[sz]ation\b|^fao$", "FAO"),
    (r"\bunited nations population fund\b|^unfpa$", "UNFPA"),
    (r"\boffice for project services\b|^unops$", "UNOPS"),
    (r"\bunited nations development programme\b|^undp$", "UNDP"),
    (r"^un women$", "UN Women"),
    (r"\brelief and works agency\b|^unrwa$", "UNRWA"),
    (r"\bhuman settlements programme\b|^un-?habitat$", "UN Habitat"),
    (r"\bmine action service\b|^unmas$", "UNMAS"),
    (r"\bdepartment of safety and security\b|^undss$", "UNDSS"),
    (r"\beducational, scientific and cultural organi[sz]ation\b|^unesco$", "UNESCO"),
    (r"\binternational labou?r organi[sz]ation\b|^ilo$", "ILO"),
    (r"\bhigh commissioner for human rights\b|^ohchr$", "OHCHR"),
]


def _un_short(name):
    """A UN agency's name as a Country or Regional Fund writes it -> CERF's short name for it
    (AGENCY_ALIAS applied: WHO and PAHO are one box), None when it names no agency above."""
    import re as _re
    n = " ".join(str(name).replace("’", "'").casefold().split())
    for pat, short in UN_SHORT:
        if _re.search(pat, n):
            return AGENCY_ALIAS.get(short, short)
    return None


def _is_un(name):
    """A framework budget's agency is a UN agency (UN_SHORT; WHO and PAHO under their merged name)."""
    return _un_short(name) is not None or name in set(AGENCY_ALIAS.values())


def _layer_of(d):
    """(country, hazard[, version]) -> the map layer its money belongs to: 'r' a retired
    framework, 'c' any other (current frameworks, and the odd AA-tagged CBPF allocation in a
    country whose only framework is still in the pipeline, e.g. Sudan). A row that carries its
    version (activations, pre-arranged rows) is 'r' when that version is outside the pair's current
    line (old_versions: Somalia drought 2019 / 2020-06-23), whatever the pair's status. CBPF
    mirror rows are country-level (hazard 'multi' or '?'): 'r' only when the country has
    retired frameworks and no live one. Non-framework allocations are their own layer ('a'), set by
    the caller from event_type."""
    cur = d["current"]
    pair = dict(zip(zip(cur["country_iso3"], cur["hazard"]), cur["lifecycle"]))
    ret_c = set(cur.loc[cur["lifecycle"] == "retired", "country_iso3"])
    live_c = set(cur.loc[cur["lifecycle"].isin(["active", "updating", "development"]), "country_iso3"])
    old = d.get("old") or set()

    def layer(c, h, version=None):
        if version is not None and (c, h, str(version)) in old:
            return "r"      # an earlier framework, replaced by a distinct new one
        lc = pair.get((c, h))
        if lc is not None:
            return "r" if lc == "retired" else "c"
        return "r" if (c in ret_c and c not in live_c) else "c"
    return layer


# fund codes the registry (aa.fund) types as a regional fund: filled by _fetch. Some regional
# fund windows carry cbpf-* codes (Vanuatu, Fiji, Bangladesh under the AP-RhPF; Kenya, Uganda
# under the ESAHF), so the type comes from the registry, the rhpf- prefix only as a fallback
REGIONAL_FUNDS = set()
REGIONAL_FUND_NAMES = {}   # their registry names ('Vanuatu (AP-Rhpf)'), for fund_label


def _ft(fc):
    """'cerf', 'regional_fund' or 'cbpf' for a fund code."""
    return ("cerf" if fc == "cerf" else
            "regional_fund" if (fc in REGIONAL_FUNDS or str(fc).startswith("rhpf")) else "cbpf")


def _fu(fc):
    """Fund type letter carried by the flow rows: c CERF, r regional fund, p country CBPF."""
    return {"cerf": "c", "regional_fund": "r"}.get(_ft(fc), "p")


def country_en(c, cname):
    """A country's English name: the site's own (aa.country_hazard, cname), else pycountry's
    common name — never the ISO3 code where a name exists."""
    if isinstance(cname.get(c), str):
        return cname[c]
    try:
        import pycountry
        x = pycountry.countries.get(alpha_3=c)
        return getattr(x, "common_name", None) or x.name
    except Exception:
        return c


def _by_key(s, n):
    """A Series on a MultiIndex -> {its first n levels (a tuple): the Series of the other levels}."""
    if not len(s):
        return {}
    lv = list(range(n))
    return {k: g.droplevel(lv) for k, g in s.groupby(level=lv)}


def _money_flows(d, pre, act):
    """Link rows {m, y, lv, s, t, v, g, fu} for the two 'Where the money flows' Sankeys
    (the Financing page, and the donor-flows view of the donor-shares page).

    The two are kept apart on purpose (never summed): pre-arranged money is a STOCK — the
    envelopes in place at a date — while released money is a FLOW, per year. Released money
    is drawn from the pre-arranged envelopes, so adding the two double-counts it.

    m 'p' pre-arranged, as at the end of year y (the current year: today). One row per
      framework × fund (the Financing page's canonical series); fund -> agency from the agency
      split of the version in force that year (v_window_funding_split, scaled to the
      envelope); CBPF / RhPF allocations by grantee organisation. No final column: who a UN
      agency sub-grants to is only known once money is released. Years are never added up.
    m 'r' released in year y: activation funding; CERF -> agency from the funded projects of
      the allocation the release drew on (scaled to the released total); agency -> the named
      partners of those projects' sub-grants, and the rest -> a final node with the agency's own name (what it
      implements itself); CBPF / RhPF -> grantee organisation: the projects of the allocation
      the activation drew on (only those aa.activation_funding_project lists, when it does;
      D192), else the fund's AA-keyword project budgets that year; each running on to the same
      organisation in the final column (grantees implement directly). Every band reaches the
      last column. Years add up.
    lv: 'd' donor -> fund (donor share of the fund's paid income that year × the amount),
        'f' fund -> agency / grantee, 'a' agency / grantee -> final recipient.
    c (the 'f' and 'a' rows): the country the money went to — the framework's country (pre-arranged),
      the activation's (released); '' where no single country is recorded (a regional fund's
      allocation with no country): FLOW_JS's optional countries column (2026-10-28) splits each
      'f' link at it, fund -> country -> agency. CERF's released money reaches the agencies by the
      funded projects of the allocation the release drew on, and their sub-grants (D237); the
      country's AA projects of the year, then the region's, only where no allocation or none of
      its projects is on record.
    Recipient node ids carry their category (_recipient_cat): 'a:<cat>|<agency>' and
    'p:<cat>|<agency>' (always named), 'a:<cat>~<organisation>' and 'p:<cat>~<organisation>'
    (a partner / grantee: FLOW_JS names the top ones of the view and groups the rest per
    category). One spelling and one category per organisation across CERF and the CBPFs; a UN
    agency a pooled fund pays is CERF's node of the agency ('a:un|WFP', _un_short).
    g: the map layer of the money, for the page toggles — 'c' current frameworks, 'r' retired
       frameworks, 'a' non-framework allocations (released only; pass act from
       funding_series(d, released="all") to have them). fu: fund type, 'c' CERF, 'p' CBPF,
       'r' regional fund. Every split is linear in the amount, so the per-layer rows add up
       to the same totals as one pass over all the money. Rows with the same keys are summed.
    h (the 'f' and 'a' rows): the hazard of the framework the money is pre-arranged under or whose
      activation released it ('' none recorded). With c it names the framework: FLOW_JS's
      optional frameworks column (2026-11-16) splits each 'f' link at it, after the country.
      The non-framework layer's rows (g 'a') carry it too, but belong to no framework: one box.
    names: fund code -> fund name, 'c:<ISO3>' -> the country's English name, and
      'w:<ISO3>|<hazard>' -> the hazard as a word, for a framework's name (country + hazard)."""
    import datetime as _dt
    import re as _re
    today = _dt.date.today()
    C = d["contrib"].copy()
    C = C[C["paid_usd"].fillna(0) > 0]
    C["fund_code"] = C["fund_code"].fillna("cbpf:" + C["fund_name"].astype(str))
    C = C.groupby(["fund_code", "year", "donor"], as_index=False)["paid_usd"].sum()
    # the region of each country, so the Financing page's region filter reaches the chart
    # (2026-10-16 LAC review: the flows stayed global): every row carries 'rg', and CERF's
    # agency and sub-grant splits are taken within the region, so the regions add up to the world
    cur_ = d["current"]
    rg_of = dict(zip(cur_["country_iso3"], cur_["region"].fillna("?")))
    AG = d["agency"].assign(rg=d["agency"]["country_iso3"].map(rg_of).fillna("?"))
    # a project still under review has received nothing (a "(TBD)" placeholder beside the funded
    # projects of a 2026 allocation): it takes no share of what was released
    if "project_status" in AG:
        AG = AG[AG["project_status"].fillna("").str.casefold() != "under review"]
    ag = AG.groupby(["year", "rg", "agency"])["amount_approved"].sum()
    # recipient organisations: CERF AA sub-grant partners and CBPF AA grantees, one node per
    # organisation (case / spacing folded), named as most of its money spells it and in the
    # category most of its money carries
    sg = d["subgrant_aa"].copy()
    # the agency under the name its projects carry (WHO's sub-grants were looked up under "WHO"
    # beside projects relabelled "WHO (incl. PAHO)" and found nothing, until 2026-11-17)
    sg["agency"] = sg["agency"].map(lambda a: AGENCY_ALIAS.get(a, a) if isinstance(a, str) else a)
    sg["cat"] = sg["partner_type"].map(_recipient_cat)
    con = d.get("cbpf_org_name")
    named = con is not None and len(con) > 0
    if named:
        co = con.copy()
        co["cat"] = co["org_type"].map(_recipient_cat)
    else:   # older snapshot: grantee types only, one node per category
        co = d["cbpf_org"].copy()
        co["cat"] = co["org_type"].map(_recipient_cat)
        co["org_name"] = co["cat"].map(lambda c: "Country and Regional Fund grantees — " + RECIPIENT_PLURAL[c])
    # the grantees of the allocation each pooled-fund release drew on (D192); not in an older
    # snapshot's type-only fallback (one node per category there)
    ca = d.get("cbpf_alloc_org")
    ca = (ca.copy() if named and ca is not None and len(ca)
          else pd.DataFrame(columns=["allocation_code", "org_name", "org_type", "usd"]))
    ca["cat"] = ca["org_type"].map(_recipient_cat)
    import html as _html
    import re as _re
    placeholder = _re.compile(r"\b(tbd|to be determined|partner to be determined|not recorded)\b", _re.I)

    def fold(s):   # one key per organisation: entities decoded, case, spaces and punctuation ignored
        return _re.sub(r"[^0-9a-z]+", "", _html.unescape(str(s)).casefold())
    sg["partner_name"] = sg["partner_name"].astype(str).map(_html.unescape)
    co["org_name"] = co["org_name"].astype(str).map(_html.unescape)
    ca["org_name"] = ca["org_name"].astype(str).map(_html.unescape)
    # a national society typed only 'Others' (the CBPF org type of the Nigerian and Vanuatu Red
    # Cross Societies) is still Red Cross / Red Crescent
    rc_name = r"red cross|red crescent|croix[- ]rouge|cruz roja|croissant[- ]rouge"
    for f_, ncol in ((sg, "partner_name"), (co, "org_name"), (ca, "org_name")):
        f_.loc[f_["cat"].isin(["oth", "nr"]) & f_[ncol].astype(str).str.contains(rc_name, case=False), "cat"] = "rc"
    reg = pd.concat([sg[["partner_name", "cat", "subgrant_usd"]].set_axis(["name", "cat", "usd"], axis=1),
                     co[["org_name", "cat", "usd"]].set_axis(["name", "cat", "usd"], axis=1),
                     ca[["org_name", "cat", "usd"]].set_axis(["name", "cat", "usd"], axis=1)])
    reg["k"] = reg["name"].map(fold)
    spell = reg.groupby(["k", "name"])["usd"].sum().reset_index().sort_values("usd").groupby("k")["name"].last()
    kcat = reg.groupby(["k", "cat"])["usd"].sum().reset_index().sort_values("usd").groupby("k")["cat"].last()
    sep = "~" if named else "|"     # fallback category nodes are not organisations: never grouped
    org_node = {k: f"{kcat[k]}{sep}{spell[k]}" for k in spell.index}
    # placeholder names ("TBD", "Partner to be determined") are not organisations: one node,
    # category not recorded, '|' so the browser never ranks or groups it as a named partner
    for k in spell.index:
        if placeholder.search(str(spell[k])) or kcat[k] == "nr":
            org_node[k] = "nr|partner not recorded"
        elif named and kcat[k] == "un" and _un_short(spell[k]):
            org_node[k] = "un|" + _un_short(spell[k])     # CERF's box of the agency
    sg["node"] = sg["partner_name"].map(fold).map(org_node)
    co["node"] = co["org_name"].map(fold).map(org_node)
    sg["rg"] = sg["country_iso3"].map(rg_of).fillna("?")
    sgm = sg.groupby(["year", "rg", "agency", "node"])["subgrant_usd"].sum()
    co = co.groupby(["fund_code", "year", "node"])["usd"].sum()
    ca["node"] = ca["org_name"].map(fold).map(org_node)
    ca_by = {ac: g.groupby("node")["usd"].sum() for ac, g in ca.groupby("allocation_code")}
    # a framework budget's line -> its node. CERF's lines name UN agencies (CERF's box of the
    # agency); a Country or Regional Fund's budget also names NGOs and Red Cross societies (Nigeria
    # floods: HARAF, LESGO, NRCS; Vanuatu storm: VANGO, VRCS): those take the organisation's own box
    # where the recipients' registry above has it, else the kind its framework's partner list gives
    # (any framework's, where its own has none), else 'other'. They were all drawn as UN agencies
    # until 2026-11-13, which the Activities page's partner counts by kind made visible
    kind_of = {"government": "gov", "gov": "gov", "un": "un", "ingo": "ingo", "nngo": "nngo",
               "rcrc": "rc", "red cross": "rc"}
    pk = {}
    for p_ in d["partners"].itertuples():
        cat_ = kind_of.get(str(p_.org_type).strip().lower(), "oth")
        for nm in (p_.acronym, p_.name):
            if isinstance(nm, str) and len(fold(nm)) >= 2:
                pk.setdefault((p_.country_iso3, fold(nm)), cat_)
                pk.setdefault((None, fold(nm)), cat_)

    def budget_node(agency, c):
        n = str(agency)
        if placeholder.search(n) or _is_un(n):
            return _agency_node(n)
        k = fold(n)
        if k in org_node:
            return org_node[k]
        # ... or a partner of that country whose name begins with it ('WanSmolBag': 'Wan Smolbag (incl. …)')
        near = next((cat_ for (c_, k_), cat_ in pk.items()
                     if c_ == c and min(len(k), len(k_)) >= 5 and (k_.startswith(k) or k.startswith(k_))), None)
        return f"{pk.get((c, k)) or near or pk.get((None, k)) or 'oth'}{sep}{n}"
    split = d["split_all"].copy()
    split["version"] = split["version"].astype(str)
    fvm = d["fv_meta"].copy()
    fvm["vf"] = pd.to_datetime(fvm["valid_from"], errors="coerce")
    layer = _layer_of(d)
    rows = []

    def add(m, y, lv, s_, t, v, g, fc, rg, c=None, h=None):
        # every fund link says its country and its framework's hazard ('' = none), and so does
        # what its agency or grantee passes on: with the agencies column unticked, a framework's
        # money joins its own partners, not every partner of the agency (2026-11-16)
        if lv in ("f", "a") and h is None:
            raise ValueError("a fund -> agency / grantee -> final row needs its hazard")
        if v and v > 0.5:
            r = {"m": m, "y": int(y), "lv": lv, "s": s_, "t": t, "v": float(v), "g": g, "fu": _fu(fc), "rg": rg}
            if lv in ("f", "a"):  # the country column's key ('' = no single country), and the
                r["c"] = c if isinstance(c, str) else ""    # frameworks column's, with the hazard
                # ('multi' / '?': a country-level pooled-fund allocation of a country with several
                # live frameworks, or none — funding_series' markers, no framework's hazard)
                r["h"] = h if isinstance(h, str) and h not in ("multi", "?") else ""
            rows.append(r)

    def donors(m, y, fc, amount, g, rg):
        cy = C[(C["fund_code"] == fc) & (C["year"] == y)]
        inc = cy["paid_usd"].sum()
        if inc > 0:
            for r in cy.itertuples():
                add(m, y, "d", "d:" + r.donor, "f:" + fc, r.paid_usd / inc * amount, g, fc, rg)
        else:
            add(m, y, "d", "d:Not recorded", "f:" + fc, amount, g, fc, rg)

    def grantees(m, y, fc, amount, g, rg, c, h, ac="", none="nr|Country and Regional Fund grantees not recorded"):
        # released money: a CBPF / RhPF grantee implements directly (no sub-grant level), so
        # its band runs on, same amount, to the same organisation in the final column — every
        # band then reaches the last column and each grantee node stays balanced (in = out).
        # The grantees: the projects of the allocation the release drew on (ac, D192), else the
        # fund's AA-keyword projects that year
        def on(node, v, final):
            add(m, y, "f", "f:" + fc, "a:" + node, v, g, fc, rg, c, h)
            if m == "r":
                add(m, y, "a", "a:" + node, "p:" + final, v, g, fc, rg, c, h)
        o = ca_by.get(ac) if ac else None
        if o is None or float(o.sum()) <= 0:
            o = (co[(co.index.get_level_values(0) == fc) & (co.index.get_level_values(1) == y)].droplevel([0, 1])
                 if len(co) else co)
        osum = float(o.sum()) if len(o) else 0.0
        if osum <= 0:
            on(none, amount, "nr|grantee not recorded")
            return
        for node, v in o.items():
            cat = _re.split(r"[|~]", node)[0]
            final = node if named else f"{cat}|{RECIPIENT_PLURAL[cat]}"
            on(node, v / osum * amount, final)

    warned = set()
    # a Country or Regional Fund envelope that a framework activation drew on (D134): in the year of
    # that release, the envelope's grantees are those of the allocation it became (Burkina Faso
    # floods 2025: the regional fund's $1M, pre-arranged in August and released in September). By
    # framework, fund and year, not by version: the year's figure can carry another version's label
    # (Ethiopia drought 2026); the first release of the year where there are two
    spent_ac, cerf_rel = {}, {}
    for r in act[(act["event_type"] == "framework_aa")
                 & (act["amount_usd"].fillna(0) > 0)].sort_values("event_date").itertuples():
        if isinstance(r.allocation_code, str) and r.allocation_code:
            k_ = (r.country_iso3, r.hazard, r.fund_code, int(str(r.event_date)[:4]))
            spent_ac.setdefault(k_, r.allocation_code)
            if r.fund_code == "cerf" and r.allocation_code not in cerf_rel.setdefault(k_[:2] + k_[3:], []):
                cerf_rel[k_[:2] + k_[3:]].append(r.allocation_code)
    # CERF's projects by allocation: each project goes to one agency (owner, 2026-11-17: "The sort of
    # atomic unit that goes to an agency should be a project. … That should be the level that it's
    # split by"; D237), and the sub-grants those projects report
    proj_a = {ac: g_ for ac, g_ in AG.groupby("application_code")} if "project_code" in AG else {}

    def own_projects(ac, y=None, amount=None):
        """The funded projects of a CERF allocation, or None. With a year and an amount: a release
        of that year. Where the allocation's projects of that year make the amount (within 2%),
        they are the release's — one allocation released in two years (Ethiopia drought: the
        December 2020 release is its 2020 projects, the February 2021 one its 2021 projects)."""
        P_ = proj_a.get(ac)
        if P_ is None or float(P_["amount_approved"].sum()) <= 0:
            return None
        if y is not None and amount and P_["project_year"].nunique() > 1:
            py = P_[P_["project_year"] == y]
            if len(py) and abs(float(py["amount_approved"].sum()) - amount) <= 0.02 * amount:
                return py
        return P_
    # the status of each framework at the end of each year, as the Map's year bar gives it (today's
    # for the current year): landing.framework_status_by_year, set by build_all
    st_y = {(x["k"], int(y_)): st for x in (d.get("fwy") or []) for y_, st in x["y"].items()}
    life_now = dict(zip(zip(cur_["country_iso3"], cur_["hazard"]), cur_["lifecycle"]))

    def undecided(c, h, y):
        """An envelope with no split by agency: is the split still to be decided (owner, 2026-11-17:
        "they basically haven't decided what the envelope distribution is going to be but they do
        know the total amount")? Yes where the framework was in development at the end of that year
        (today, for the current year): one rule for a year while it runs and once it has closed.
        Only in development (owner, 2026-11-17: "this only applies to amounts in framework versions
        that are in development"): a framework being updated holds an endorsed version's envelope,
        whose split exists and is simply not on record."""
        st = st_y.get((f"{c}|{h}", y)) or (life_now.get((c, h)) if y == today.year else None)
        return st == "development"
    TBD = "tbd|Envelope distribution TBD"
    # ---------------- pre-arranged, as at the end of each year (never summed over years)
    if "allocation_code" not in pre:
        pre = pre.assign(allocation_code=None)
    P = pre[(pre["kind"] == "prearranged") & (pre["fund_code"] != "all") & (pre["year"] <= today.year)]
    # money pre-arranged outside a framework (source 'non-framework', D223) is the non-framework
    # layer's, whatever the pair's status
    P = P.assign(g=["a" if s_ == "non-framework" else layer(c, h, v)
                    for s_, c, h, v in zip(P["source"], P["country_iso3"], P["hazard"], P["version"])],
                 rg=P["country_iso3"].map(rg_of).fillna("?"))
    for y, py in P.groupby("year"):
        y = int(y)
        at = pd.Timestamp(min(_dt.date(y, 12, 31), today))
        for (fc, g, rg), amount in py.groupby(["fund_code", "g", "rg"])["amount_usd"].sum().items():
            donors("p", y, fc, amount, g, rg)
        for r in py.itertuples():
            fc, amount, g, rg, c = r.fund_code, float(r.amount_usd), r.g, r.rg, r.country_iso3
            h = r.hazard if isinstance(r.hazard, str) else ""
            if amount <= 0:
                continue
            if r.source == "non-framework":
                # outside a framework: the grantees of the allocation it names, once the fund's
                # records have its projects; never the fund's other AA projects of the year
                ac = getattr(r, "allocation_code", None)
                o = ca_by.get(ac) if isinstance(ac, str) else None
                # an allocation that paid for more than the record (Kenya's priority area: the
                # anticipatory top-ups and an early-response package) has projects well over the
                # amount: its grantees are known only once the record's own projects are listed
                # (aa.activation_funding_project), as for a release (D192)
                mixed = o is not None and float(o.sum()) > 1.1 * float(
                    py.loc[(py["source"] == "non-framework") & (py["allocation_code"] == ac), "amount_usd"].sum())
                if mixed and (ac, y) not in warned:
                    warned.add((ac, y))
                    print(f"::warning::money flows: allocation {ac} has ${float(o.sum()):,.0f} of projects for "
                          f"${amount:,.0f} pre-arranged outside a framework: list the record's projects "
                          f"(aa.activation_funding_project) to show its grantees")
                if fc != "cerf" and o is not None and float(o.sum()) > 0 and not mixed:
                    grantees("p", y, fc, amount, g, rg, c, h, ac)
                else:
                    add("p", y, "f", "f:" + fc, "a:nr|" + ("agencies not recorded" if fc == "cerf" else
                                                            "Country and Regional Fund grantees not recorded"),
                        amount, g, fc, rg, c, h)
                continue
            if fc != "cerf" and r.source == "onegms-mirror":
                grantees("p", y, fc, amount, g, rg, c, h)
                continue
            # the agency split of the version in force at that date (latest one with a split)
            vs = fvm[(fvm["country_iso3"] == r.country_iso3) & (fvm["hazard"] == r.hazard)
                     & (fvm["vf"].isna() | (fvm["vf"] <= at))].sort_values("vf")
            sp = None
            for v in reversed(list(vs["version"].astype(str))):
                cand = split[(split["country_iso3"] == r.country_iso3) & (split["hazard"] == r.hazard)
                             & (split["version"] == v) & split["agency"].notna()]
                if len(cand):
                    if fc == "cerf":
                        own = cand[cand["fund_code"].isin(["cerf"]) | cand["fund_code"].isna()]
                    else:   # a pooled fund's money never borrows CERF's agency split
                        own = cand[cand["fund_code"].isin([fc, "cbpf-unspecified", "cbpf", "rhpf"])]
                    sp = own if len(own) else None
                    break
            if (sp is None or sp["amount_usd"].sum() <= 0) and fc != "cerf":
                # pooled funds: grantee types, as allocated — the grantees of the allocation the
                # envelope became, in the year a framework activation released it
                grantees("p", y, fc, amount, g, rg, c, h, spent_ac.get((c, r.hazard, fc, y), ""),
                         **({"none": TBD} if undecided(c, r.hazard, y) else {}))
                continue
            if sp is None or sp["amount_usd"].sum() <= 0:
                # no split by agency in the budget. The part of the envelope that allocations
                # released that year cover goes to the agencies of their projects (Nigeria floods
                # 2025: the whole $5M); the rest is to be determined (a framework in development) or
                # being updated) or not on record. An allocation worth the envelope to within 2%
                # covers it all
                left = amount
                for ac_ in cerf_rel.get((c, r.hazard, y), ()):
                    own = own_projects(ac_)
                    tot = float(own["amount_approved"].sum()) if own is not None else 0.0
                    part = left if tot >= 0.98 * left else tot
                    if part <= 0.5:
                        continue
                    for agency, v in own.groupby("agency")["amount_approved"].sum().items():
                        add("p", y, "f", "f:cerf", "a:" + _agency_node(agency), v / tot * part, g, fc, rg, c, h)
                    left -= part
                if left > 0.5:
                    add("p", y, "f", "f:" + fc, "a:" + (TBD if undecided(c, r.hazard, y) else "nr|agencies not recorded"),
                        left, g, fc, rg, c, h)
                continue
            shares = sp.groupby("agency")["amount_usd"].sum()
            for agency, v in shares.items():
                add("p", y, "f", "f:" + fc, "a:" + budget_node(agency, c), v / shares.sum() * amount, g, fc, rg, c, h)

    # ---------------- released, in the year it went out (years add up); one pass per layer
    R = act[act["amount_usd"].fillna(0) > 0]
    R = R.assign(g=["a" if et == "adhoc_aa" else layer(c, h, v)     # v: an old version -> retired
                    for et, c, h, v in zip(R["event_type"], R["country_iso3"], R["hazard"], R["version"])],
                 rg=R["country_iso3"].map(rg_of).fillna("?"), c=R["country_iso3"].fillna(""),
                 # the framework's hazard, for the frameworks column ('' = none: a groupby
                 # drops the rows of a missing key)
                 h=[x if isinstance(x, str) and x not in ("multi", "?") else "" for x in R["hazard"]],
                 # the allocation the release drew on: a pooled fund's for its grantees, CERF's
                 # for its projects' agencies and their sub-grants ('' = none recorded)
                 ac=[a if isinstance(a, str) else ""
                     for a in R.get("allocation_code", pd.Series(None, index=R.index))])
    # an allocation that paid for more than the release (its projects well over the amount) is a
    # mixed one: list the release's own projects (aa.activation_funding_project), or its
    # grantees take a share of every project's money
    for ac_, rel in R[R["ac"] != ""].groupby("ac")["amount_usd"].sum().items():
        got = float(ca_by[ac_].sum()) if ac_ in ca_by else 0.0
        if got > 1.1 * float(rel):
            print(f"::warning::money flows: allocation {ac_} has ${got:,.0f} of projects for "
                  f"${float(rel):,.0f} released: list the release's projects if it paid for other things too")
    for (fc, y, g, rg), amount in R.groupby(["fund_code", "year", "g", "rg"])["amount_usd"].sum().items():
        donors("r", int(y), fc, amount, g, rg)
    # CERF -> agency -> partner: the projects of the allocation the release drew on, each project
    # an agency's, and the sub-grants those projects report (D237). An allocation with no project
    # on record yet: the AA projects approved that year in the country and the agencies' sub-grants
    # there; the region's (its countries together) where the country has none that year
    fell_back, by_year, over = [], [], []     # CERF releases not split by their own projects, and
    # those whose projects are worth more than what was released (a refund, shared pro rata): logged
    ag_c = _by_key(AG.groupby(["year", "country_iso3", "agency"])["amount_approved"].sum(), 2)
    ag_r = _by_key(ag, 2)
    sg_c = _by_key(sg.groupby(["year", "country_iso3", "agency", "node"])["subgrant_usd"].sum(), 3)
    sg_r = _by_key(sgm, 3)
    for (fc, y, g, rg, c, h, ac), amount in R.groupby(["fund_code", "year", "g", "rg", "c", "h", "ac"])["amount_usd"].sum().items():
        y = int(y)
        if fc != "cerf":
            grantees("r", y, fc, amount, g, rg, c, h, ac)
            continue
        own, a_, borrowed = own_projects(ac, y, float(amount)), None, False
        if own is not None:
            a_ = own.groupby("agency")["amount_approved"].sum()
            mine = sg[sg["project_code"].isin(set(own["project_code"]))]
            key, subs = (ac,), {(ac, ag_): g_.groupby("node")["subgrant_usd"].sum() for ag_, g_ in mine.groupby("agency")}
            if float(a_.sum()) > 1.1 * float(amount):
                over.append((y, c, h, ac, float(a_.sum()), float(amount)))
        if a_ is None or float(a_.sum()) <= 0:
            key, a_, subs = (y, c), ag_c.get((y, c)), sg_c
            if a_ is not None and float(a_.sum()) > 0:
                by_year.append((y, c, h, g, float(amount)))
        if a_ is None or float(a_.sum()) <= 0:
            # no AA project of the country that year: the region's agency split, and the share
            # its agencies pass on. To whom is then not recorded: the region's partners are other
            # countries' (until 2026-11-16 they were drawn as this country's money to them — Somali
            # partners under Ethiopia's 2020 release)
            key, a_, subs, borrowed = (y, rg), ag_r.get((y, rg)), sg_r, True
            if a_ is not None and float(a_.sum()) > 0:
                fell_back.append((y, c, h, g, float(amount)))
        asum = float(a_.sum()) if a_ is not None else 0.0
        if asum <= 0:
            add("r", y, "f", "f:cerf", "a:nr|agencies not recorded", amount, g, fc, rg, c, h)
            add("r", y, "a", "a:nr|agencies not recorded", "p:nr|recipient not recorded", amount, g, fc, rg, c, h)
            continue
        k = amount / asum
        for agency, v in a_.items():
            node = _agency_node(agency)
            add("r", y, "f", "f:cerf", "a:" + node, v * k, g, fc, rg, c, h)
            s_ = subs.get(key + (agency,))
            tot_s = float(s_.sum()) if s_ is not None else 0.0
            parts = min(tot_s, float(v)) * k
            kept = 0.0      # partner rows too small to keep stay with the agency: in = out
            for pnode, sv in (s_.items() if tot_s else ()):
                pv = round(sv / tot_s * parts, 2)
                if pv > 0.5:
                    add("r", y, "a", "a:" + node, "p:" + ("nr|partner not recorded" if borrowed else pnode),
                        pv, g, fc, rg, c, h)
                    kept += pv
            # what the agency implements itself: a final node with its own name
            add("r", y, "a", "a:" + node, "p:" + node, v * k - kept, g, fc, rg, c, h)

    if over:
        print("  money flows: CERF releases worth less than their allocation's projects (after a refund, or a "
              "release in parts; shared among the projects in proportion): "
              + "; ".join(f"{y} {c} {hazard_word(h) if h else ''} {ac}: ${rel:,.0f} of ${got:,.0f}"
                          for y, c, h, ac, got, rel in sorted(over)))
    if by_year:
        print("  money flows: CERF releases with no allocation recorded, or none of its projects on record (the "
              "country's AA projects of the year): "
              + "; ".join(f"{y} {c} {hazard_word(h) if h else ''} ({'non-framework' if g == 'a' else 'framework'}) ${v:,.0f}"
                          for y, c, h, g, v in sorted(by_year)))
    if fell_back:
        print("  money flows: CERF releases with no AA project of the country that year (the region's "
              "agency split; partners not recorded): "
              + "; ".join(f"{y} {c} {hazard_word(h) if h else ''} ({'non-framework' if g == 'a' else 'framework'}) ${v:,.0f}"
                          for y, c, h, g, v in sorted(fell_back)))
    # one row per link and keys (the per-country split writes the same link many times)
    agg = {}
    for r in rows:
        k_ = (r["m"], r["y"], r["lv"], r["s"], r["t"], r["g"], r["fu"], r["rg"], r.get("c"), r.get("h"))
        agg[k_] = agg.get(k_, 0.0) + r["v"]
    rows = []
    for (m, y, lv, s_, t, g, fu, rg, c, h), v in agg.items():
        r = {"m": m, "y": y, "lv": lv, "s": s_, "t": t, "v": round(v, 2), "g": g, "fu": fu, "rg": rg}
        if c is not None:
            r["c"], r["h"] = c, h
        rows.append(r)

    # ---------------- fund labels from the registry, one RhPF spelling
    names = {"cerf": "CERF", "cbpf-unspecified": "CBPF (fund not recorded)", "cbpf": "CBPF (not in registry)",
             "rhpf": "Regional fund (not in registry)"}
    cb = d["cbpf_aa"]
    names.update({fc: (fn if "hpf" in fn.lower() else f"{fn} CBPF")
                  for fc, fn in zip(cb["fund_code"], cb["fund_name"]) if isinstance(fc, str) and isinstance(fn, str)})
    reg = d.get("fund_names")
    for fc in {r["s"][2:] for r in rows if r["s"].startswith("f:")} | {r["t"][2:] for r in rows if r["t"].startswith("f:")}:
        if fc in names:
            continue
        hit = reg[reg["fund_code"] == fc] if reg is not None else None
        if hit is not None and len(hit):
            nm = str(hit["name"].iloc[0])
            names[fc] = nm if hit["fund_type"].iloc[0] != "cbpf" or "hpf" in nm.lower() else f"{nm} CBPF"
        elif str(fc).startswith("rhpf-"):
            names[fc] = "Regional fund " + str(fc)[5:].upper()
        else:
            names[fc] = str(fc).upper()
    names = {k: _re.sub(r"rhpf", "RhPF", v, flags=_re.I) for k, v in names.items()}
    # the countries column's labels (FLOW_JS translates them with tr8, as every country name)
    cname = dict(zip(cur_["country_iso3"], cur_["country_name"])) if "country_name" in cur_ else {}
    names.update({"c:" + c: country_en(c, cname) for c in {r["c"] for r in rows if r.get("c")}})
    # the frameworks column's labels: the country's name and the hazard as a word
    names.update({f"w:{c}|{h}": hazard_word(h) for c, h in
                  {(r["c"], r["h"]) for r in rows if r.get("c") and r.get("h") and r["g"] != "a"}})
    years = {m: sorted({r["y"] for r in rows if r["m"] == m}) for m in ("p", "r")}
    # both views open on the last complete year (2026-10-20 call: 2025, not 2026, whose
    # donor shares raise the question of why the US is so represented)
    def _last_done(ys):
        done = [y for y in ys if y <= today.year - 1]
        return done[-1] if done else (ys[-1] if ys else None)
    default = {"p": _last_done(years["p"]), "r": _last_done(years["r"])}
    return rows, years, default, names


# ------------------------------------------------- where the money flows (shared Sankey)
FLOW_FOCUS_NAMED = 12     # with a box in focus: more boxes named per column on its money's way (D266)
FLOW_TOP_ORGS = 15   # partner / grantee organisations named in a view; the rest grouped per category
FLOW_TOP_COUNTRIES = 15   # the countries column: the countries receiving the most in a view; the rest grouped
FLOW_TOP_FRAMEWORKS = 30  # the frameworks column: enough to name every current framework; the rest grouped
FLOW_NOTE = " ".join(TB(x) for x in (
    "The two views are never added together. The chart follows the layers and the fund switch "
    "of the filter bar.",
    "<b>A box in focus</b> (hover it, or click it to keep it): the chart lights the bands that carry "
    "the money passing through that box, each at the width of that money, and the faint band "
    "behind is the whole band. A donor's part of a band is its share of the fund's income. "
    f"While a box is kept in focus, up to {FLOW_FOCUS_NAMED} more boxes of each column are named on "
    "its money's way, in place of <i>Other</i>: the ones that carry the most of it.",
    "<b>Pre-arranged</b>: the envelopes in place in the chosen year (a framework counts for a year "
    "if it was valid at any time in it; the current year: today), one per framework and fund — the "
    "Financing page's annual series. Never summed over years: a two-year envelope would count twice. "
    "Fund → agency uses the agency split of the version in force at that date, scaled to the "
    "envelope; Country and Regional Fund allocations go to their grantee organisations (AA-keyword "
    "project budgets). Where the budget gives no split by agency, the envelope is one box, "
    "<i>Envelope distribution TBD</i> (to be determined), while the framework is in development; "
    "in a year in which an activation released the envelope, the part released goes to the "
    "agencies of the projects it paid. "
    "There is no <i>sub-grantees / implementing organisations</i> column: who an agency sub-grants to is only known once "
    "money is released.",
    "<b>Released</b>: money that went out on activations in the chosen year (all years add up). "
    "CERF → agency uses the projects of the allocation the activation drew on, each project going to "
    "one agency, scaled to the released total after refunds; agency → partner uses the sub-grants "
    "those projects report (where no allocation is recorded for the release, the AA projects "
    "approved that year in the country stand in; where the country has none, the region's, and the "
    "partners are then <i>Not recorded</i>), and the rest goes to a box with the agency's own "
    "name in the <i>sub-grantees / implementing organisations</i> column — what it implements itself. Country and Regional Funds go to the grantee organisations "
    "of the allocation the activation drew on (only its anticipatory action projects, where the "
    "allocation also paid for other things), or, where no allocation is recorded, to the grantees "
    "of the fund's projects marked AA that year; a grantee implements directly, so its band runs on, same "
    "amount, to the same organisation in that column.",
    f"<b>Framework countries</b> (tick <i>framework countries</i>): a column between the funds and the agencies — the "
    "country of the framework (pre-arranged) or of the activation (released). With the non-framework "
    "allocations layer ticked, the countries of those allocations are in the column too. "
    f"The {FLOW_TOP_COUNTRIES} "
    "countries receiving the most in the view are named, the rest grouped as <i>Other</i>; "
    "a regional fund allocation that names no single country is <i>multi-country / regional</i>. "
    "The grantees of a regional fund carry no country: a country's band from a regional fund reaches "
    "that fund's grantees of the year in all its countries. "
    "Country boxes are grey: a band leaving one takes the colour of the box it reaches.",
    "<b>Frameworks</b> (tick <i>frameworks</i>): a column before the agencies, after the framework "
    "countries where they are ticked — the framework the money is pre-arranged under, or whose "
    "activation released it, named by its country and hazard. Money that belongs to no framework is "
    f"one box, <i>Non-framework allocations</i>. The {FLOW_TOP_FRAMEWORKS} frameworks receiving the "
    "most in the view are named, the rest grouped as <i>Other</i>. An allocation of a country or "
    "regional fund that names no single framework is <i>No single framework</i>. A framework is one "
    "box, whatever its version. CERF's released money reaches the agencies by the projects of the "
    "framework's own allocation.",
    f"<b>Recipients</b>: the {FLOW_TOP_ORGS} partner and grantee organisations receiving the most in "
    "the view are named, the rest grouped in one <i>Other</i> box per column; money whose recipient is "
    "not recorded (no data yet, or a partner still to be determined) is one <i>Not recorded</i> box. Every "
    "recipient node carries its category colour — UN agency, international NGO, national / local "
    "NGO, government, Red Cross / Red Crescent, other, envelope distribution TBD, not recorded — from the sub-grant partner "
    "type or the organisation type recorded by the Country and Regional Funds; a band takes the "
    "colour of the node it leaves.",
    "<b>Columns</b>: every column has a tick box, in the order of the chart; untick one and the "
    "bands join the columns either side of it. A donor's band past the funds is an attribution, "
    "not a recorded payment: its share of each fund's income that year, applied to where that "
    "fund's money went. With <i>agencies and grantees</i> unticked, a country's or a framework's band "
    "reaches the organisations the agencies and grantees passed that country's money to that year.",
    "<b>Recipient types</b>: the far-right column groups every band by the category of the "
    "organisation it reaches — UN agencies, international NGOs, national / local NGOs, Red Cross / "
    "Red Crescent, government, other (untick <i>recipient types</i> to hide it). "
    "With <i>sub-grantees / implementing organisations</i> ticked, the organisation is the one that "
    "implements; unticked, it is the agency or grantee the fund paid.",
    "<b>Donors → fund</b>: each donor's paid contributions to the fund that year ÷ the fund's total "
    "paid income that year, × the amount — attributed pro rata, since contributions fund the whole "
    "pool. Top 12 donors, the rest grouped as <i>Other</i>; a fund with no donor data for the year, "
    "<i>Not recorded</i>."))


def _flow_panel(donors_on, donor_toggle=True, extra="", opens="r"):
    """The 'Where the money flows' panel: pre-arranged / released switch, year, and a tick box for
    every column in the chart's order, left to right (FLOW_JS mounts it). Used by the Financing page (donors off) and the donor-shares page
    (donors on, no toggle: the donor-flows view). extra: HTML appended to the method note.
    opens: the view ticked when the page opens, 'p' pre-arranged (the Financing page, D266) or
    'r' released."""
    chk = " checked" if donors_on else ""
    dctl = (f"<label><input type='checkbox' id='flD'{chk}> {T('donors')}</label>" if donor_toggle
            else f"<input type='checkbox' id='flD'{chk} hidden>")
    return f"""<div class='panel'>
 <div style='display:flex;gap:16px;flex-wrap:wrap;align-items:center;font-size:12.5px;margin-bottom:8px'>
  <span role='radiogroup' {ATTR('aria-label', 'which money')} style='display:inline-flex;border:1px solid #C5DFEF;border-radius:6px;overflow:hidden'>
   <label style='padding:3px 10px;cursor:pointer'><input type='radio' name='flM' value='p'{" checked" if opens == "p" else ""}> {T('pre-arranged')}</label>
   <label style='padding:3px 10px;cursor:pointer;border-left:1px solid #C5DFEF'><input type='radio' name='flM' value='r'{" checked" if opens != "p" else ""}> {T('released')}</label></span>
  <label><span style='display:inline-grid'><span id='flYlp' style='grid-area:1/1'>{T('In place in')}</span><span id='flYl' style='grid-area:1/1'>{T('Released in')}</span></span> <select id='flY'></select></label>
  <span role='group' {ATTR('aria-label', 'columns of the chart, from left to right')} style='display:contents'>
  {dctl}
  <label><input type='checkbox' id='flF' checked> {T('funds')}</label>
  <label {ATTR('title', 'a column of the countries between the funds and the agencies: the ones receiving the most named, the rest grouped')}><input type='checkbox' id='flC'> {T('framework countries')}</label>
  <label {ATTR('title', 'a column of the frameworks before the agencies: each named by its country and hazard')}><input type='checkbox' id='flW'> {T('frameworks')}</label>
  <label><input type='checkbox' id='flA' checked> {T('agencies and grantees')}</label>
  <label id='flPw'><input type='checkbox' id='flP' checked> {T('sub-grantees / implementing organisations')}</label>
  <label {ATTR('title', 'a last column that groups the recipients by type (UN agencies, NGOs, Red Cross / Red Crescent, government, other)')}><input type='checkbox' id='flK' checked> {T('recipient types')}</label>
  </span>
  <span style='flex-basis:100%;height:0' aria-hidden='true'></span>
  <label>{T('Find')} <input type='search' id='flS' list='flSL' {ATTR('placeholder', 'a donor, country or organisation')} {ATTR('aria-label', 'Find a donor, country or organisation in the flows')} style='width:230px;max-width:100%;font-size:12.5px;padding:3px 6px'></label><datalist id='flSL'></datalist>
  <span id='flTot' class='muted'></span>
 </div>
 <div id='flR' role='status' aria-live='polite' hidden style='font-size:13px;line-height:1.45;background:#F2F2F2;border-radius:8px;padding:7px 10px;margin:0 0 8px'></div>
 <div id='flow'></div><div id='flLeg' class='note' style='display:flex;flex-wrap:wrap;gap:4px 14px;align-items:center'></div><script src="sankey.js"></script>
 <details class='note'><summary style='cursor:pointer'>{T('How the flows are counted')}</summary>{FLOW_NOTE}{extra}</details>
</div>"""


FLOW_JS = """
// ---- where the money flows: donors -> funds -> countries -> frameworks -> agencies / grantees -> sub-grantees / implementing organisations -> recipient types, each column with its tick box.
// Shared by the Financing page and the donor-flows view of the donor-shares page; rows from
// _money_flows. Recipient node ids carry their category: 'a:un|WFP' (an agency: always named),
// 'p:ingo~ActionAid' (an organisation: the top ones of the view named, the rest grouped).
const FLOW_TOP_ORGS = """ + str(FLOW_TOP_ORGS) + """, FLOW_TOP_COUNTRIES = """ + str(FLOW_TOP_COUNTRIES) + """, FLOW_TOP_FRAMEWORKS = """ + str(FLOW_TOP_FRAMEWORKS) + """;
const CAT_ORDER = ['un','ingo','nngo','gov','rc','oth','tbd','nr'];
// (labels in English: tr8() translates them where they are shown, so a language switch redraws them)
const CAT_LABEL = {un:'UN agency', ingo:'international NGO', nngo:'national / local NGO', gov:'government',
  rc:'Red Cross / Red Crescent', oth:'other', tbd:'envelope distribution TBD', nr:'not recorded'};
// the two catch-alls, one box each per column and spelled the same everywhere (owner, 2026-11-02:
// "consolidate the 'not recorded' entities … and same for other … just group them all … make sure
// the spelling is consistent"): who received the money is not recorded (a placeholder, 'to be
// determined', no grantee or donor data) -> NR; the organisations, donors and countries too small
// to be named in the view -> OTHER
const FLOW_NR = 'Not recorded', FLOW_OTHER = 'Other';
// with a box in focus: how many more boxes of each column are named on its money's way (D266)
const FLOW_FOCUS_NAMED = """ + str(FLOW_FOCUS_NAMED) + """;
// one colour per category on every level, apart from the fund colours (CERF blue, CBPF orange,
// RhPF green): the site's one set for the kinds of organisation (ORG_COLOR in dashboards.py: UN
// blue and Red Cross red as asked, the five hues checked as a set). UN blue sits near CERF's blue:
// the two never share a column, and every box is named
const CAT_COLOR = """ + json.dumps(ORG_COLOR) + """;
// the recipient-type column: one node per category, the far-right column
const CAT_GROUP = {un:'UN agencies', ingo:'International NGOs', nngo:'National / local NGOs', gov:'Government',
  rc:'Red Cross / Red Crescent', oth:FLOW_OTHER, tbd:'Envelope distribution TBD', nr:FLOW_NR};
function flowNode(id){ const m = /^([apk]):([a-z]+)([|~])(.*)$/.exec(id);
  return m ? {p:m[1], cat:m[2], org:m[3]==='~', name:m[4]} : null; }
// pick (2026-10-28): a donor ('d:…'), country ('c:…') or organisation name the search box chose,
// kept out of the 'other' boxes so it has a box of its own to focus
// focus (D266): the id of the box in focus (clicked, or the pick's): the boxes on its money's
// way are named too, and trace() gives the bands that carry its money
// show (owner, 2026-11-16: "make tick boxes for all the types"): the columns to draw, any of
// d donors, f funds, c framework countries, w frameworks, a agencies and grantees, p sub-grantees /
// implementing organisations (released money only), k recipient types — always in that order.
// The rows are three tables that meet at the fund and at the agency: donor -> fund ('d'), fund ->
// agency / grantee with its country and framework ('f'), agency / grantee -> final ('a', with the
// same country and framework). Two columns next to each other in one table are drawn from its rows
// as they are. Across an unticked column the tables are joined: a donor's share of a fund's money
// (its fund, year, layer and region) applied to where that money went; what an agency passes on,
// for its own country and framework. Every column carries the whole total.
function buildFlow(rows, mode, year, show, names, topN, keep, topOrgs, pick, focus){
  const R = rows.filter(r=>r.m===mode && (year==='all' || r.y===+year) && keep(r));
  const RD = R.filter(r=>r.lv==='d'), RF = R.filter(r=>r.lv==='f'), RA = R.filter(r=>r.lv==='a');
  const total = RF.reduce((s,r)=>s+r.v, 0);
  const desc = t => Object.keys(t).sort((a,b)=>t[b]-t[a]);
  // ---- which boxes are named, from the rows (never from the columns ticked)
  // top donors; the rest grouped
  const dt = {}; RD.forEach(r=>dt[r.s]=(dt[r.s]||0)+r.v);
  const top = new Set(desc(dt).filter(k=>k!=='d:'+FLOW_NR).slice(0,topN||12));
  top.add('d:'+FLOW_NR);
  if(pick && pick.startsWith('d:')) top.add(pick);
  const dId = x => top.has(x) ? x : 'd:'+FLOW_OTHER;
  // countries (2026-10-28): the country a fund row carries (c; '' none recorded: 'c:*',
  // multi-country / regional); the ones receiving the most in this view named, the rest one
  // 'Other' box (never a box for a single country)
  const ct = {}; RF.forEach(r=>{ if(r.c) ct['c:'+r.c] = (ct['c:'+r.c]||0) + r.v; });
  const cAll = desc(ct), topC = new Set(cAll.length > FLOW_TOP_COUNTRIES + 1 ? cAll.slice(0, FLOW_TOP_COUNTRIES) : cAll);
  if(pick && pick.startsWith('c:')) topC.add(pick);
  const cId = r => !r.c ? 'c:*' : topC.has('c:'+r.c) ? 'c:'+r.c : 'c:+';
  // frameworks (owner, 2026-11-16: "add frameworks … to the right of framework countries"): the
  // framework the row's country and hazard name ('w:ISO3|hazard'); the non-framework layer's money
  // one box ('w:-'), a row with no country or no one hazard 'w:?' (no single framework); the
  // frameworks receiving the most named, the rest one 'Other' box (never a box for a single one)
  const wRaw = r => r.g==='a' ? 'w:-' : r.c && r.h ? 'w:'+r.c+'|'+r.h : 'w:?';
  const wOwn = x => x!=='w:-' && x!=='w:?';
  const wt = {}; RF.forEach(r=>{ const x = wRaw(r); if(wOwn(x)) wt[x] = (wt[x]||0) + r.v; });
  const wAll = desc(wt), topW = new Set(wAll.length > FLOW_TOP_FRAMEWORKS + 1 ? wAll.slice(0, FLOW_TOP_FRAMEWORKS) : wAll);
  const wId = r => { const x = wRaw(r); return wOwn(x) && !topW.has(x) ? 'w:+' : x; };
  // organisations: the top ones of THIS view named, by what they receive (sub-grants and CBPF
  // grants; a grantee's own pass-through to the final column not counted twice); the rest are
  // grouped, in the agency / grantee column and the final one: every placeholder one 'Not
  // recorded' box, every organisation not named one 'Other' box (drawn in the 'other' category's
  // grey; the recipient-type column keeps each one's own category)
  const recv = {};
  R.forEach(r=>{ if(r.lv==='d') return; const t = flowNode(r.t), s = flowNode(r.s);
    if(!t || !t.org || t.cat==='nr' || (s && s.org && s.name===t.name)) return;
    recv[t.name] = (recv[t.name]||0) + r.v; });
  const named = new Set(desc(recv).slice(0, topOrgs||FLOW_TOP_ORGS));
  if(pick && pick.startsWith('o:')) named.add(pick.slice(2));
  // the box in focus keeps a box of its own, as the pick does (it may be one the view groups)
  if(focus){ if(focus.startsWith('d:') && focus!=='d:'+FLOW_OTHER) top.add(focus);
    if(focus.startsWith('c:') && focus!=='c:+' && focus!=='c:*') topC.add(focus);
    if(focus.startsWith('w:') && wOwn(focus) && focus!=='w:+') topW.add(focus);
    const n = flowNode(focus); if(n && n.org && n.p!=='k') named.add(n.name); }
  const oId = x => { const n = flowNode(x); if(!n || n.p==='k') return x;
    return n.cat==='nr' && !n.org ? `${n.p}:nr|${FLOW_NR}` : n.org && !named.has(n.name) ? `${n.p}:oth|${FLOW_OTHER}` : x; };
  // recipient types (2026-10-02 meeting): the far-right column (2026-10-19: the final bucket,
  // not a stage before the named organisations) — the category of the organisation the money
  // reaches: the final one where that column is ticked, else the agency or grantee
  const kOf = x => { const n = flowNode(x); return n ? `k:${n.cat}|${CAT_GROUP[n.cat]}` : 'k:nr|'+CAT_GROUP.nr; };
  // ---- the joins
  // what an agency or grantee passes on, for its country and framework: [final box, share]
  const aKey = (r, node) => r.y+'|'+r.g+'|'+r.fu+'|'+r.rg+'|'+(r.c||'')+'|'+(r.h||'')+'|'+node;
  const outs = {};
  if(show.p) RA.forEach(r=>{ const o = outs[aKey(r, r.s)] || (outs[aKey(r, r.s)] = {sum:0, to:{}});
    o.sum += r.v; o.to[r.t] = (o.to[r.t]||0) + r.v; });
  const passed = r => { const o = outs[aKey(r, r.t)];
    return o && o.sum > 0 ? Object.entries(o.to).map(([t, v])=>[t, r.v*v/o.sum]) : [['p:'+r.t.slice(2), r.v]]; };
  // the donors of each fund's money (fund, year, layer, region)
  const fKey = (r, f) => r.y+'|'+f+'|'+r.g+'|'+r.rg;
  let dons = null;
  const donsOf = () => { if(!dons){ dons = {};
    RD.forEach(r=>{ const o = dons[fKey(r, r.t)] || (dons[fKey(r, r.t)] = {sum:0, by:{}}); o.sum += r.v; o.by[r.s] = (o.by[r.s]||0) + r.v; }); }
    return dons; };
  const S = ['d','f','c','w','a','p','k'].filter(c=>show[c]);
  // the bands: of the chart (T null), or of the money through one box (T: for every row, the
  // share of it that passes through the box; D266). Same joins for both, so a box's bands are
  // always part of the chart's
  const run = T => {
    // a fund row at a column: its box there (and the money, split where the column is the final one)
    const at = (r, c, i, whole) => { const v = T && !whole ? r.v*T.wF[i] : r.v;
      return c==='f' ? [[r.s, v]] : c==='c' ? [[cId(r), v]] : c==='w' ? [[wId(r), v]] : c==='a' ? [[oId(r.t), v]] : c==='k' ? [[kOf(r.t), v]]
        : T && T.okS && !whole ? passed(r).filter(([t])=>T.okS(t)).map(([t, x])=>[oId(t), x])
        : passed(r).map(([t, x])=>[oId(t), T && !whole ? x*T.wF[i] : x]); };
    const G = new Map();
    const link = (s, t, v) => { if(!(v > 0)) return; const k = s+'\\u0001'+t, l = G.get(k); if(l) l.v += v; else G.set(k, {s, t, v}); };
    for(let i = 0; i + 1 < S.length; i++){ const X = S[i], Y = S[i+1];
      if(X==='d' && Y==='f') RD.forEach((r, j)=>link(dId(r.s), r.t, T ? r.v*T.wD[j] : r.v));
      else if(X==='a' && Y==='p') RA.forEach((r, j)=>link(oId(r.s), oId(r.t), T ? r.v*T.wA[j] : r.v));
      else if(X==='p') RA.forEach((r, j)=>link(oId(r.t), kOf(r.t), T ? r.v*T.wA[j] : r.v));
      else if(X==='d'){
        // the donors of each fund's money, and where that money went (a donor in focus: its
        // share of the whole of it)
        const dn = donsOf(), went = {}, oneD = !!T && T.col==='d';
        RF.forEach((r, j)=>{ const o = went[fKey(r, r.s)] || (went[fKey(r, r.s)] = {}); at(r, Y, j, oneD).forEach(([id, v])=>{ o[id] = (o[id]||0) + v; }); });
        Object.entries(went).forEach(([k, to])=>{ const o = dn[k]; let by = o && o.sum > 0 ? Object.entries(o.by).map(([d, v])=>[d, v/o.sum]) : [['d:'+FLOW_NR, 1]];
          if(oneD) by = by.filter(([d])=>dId(d)===T.focus);
          Object.entries(to).forEach(([id, v])=>by.forEach(([d, sh])=>link(dId(d), id, v*sh))); }); }
      else RF.forEach((r, j)=>at(r, X, j).forEach(([x])=>at(r, Y, j).forEach(([y, v])=>link(x, y, v))));
    }
    return G;
  };
  // for one box of the chart, the share of every row that passes through it: a fund row by its
  // box in the column (a donor: its share of the fund's money; the final column or the recipient
  // types with it: the part the agency passes on to the box); an agency's row to the final
  // column and a donor's row by the fund rows they belong to
  const weights = id => {
    const col = id.slice(0, id.indexOf(':'));
    if(!show[col]) return null;
    const viaP = show.p && (col==='p' || col==='k');
    const okS = !viaP ? null : col==='p' ? (t => oId(t)===id) : (t => kOf(t)===id);
    const dShare = r => { const o = donsOf()[fKey(r, r.s)];
      if(!o || !(o.sum > 0)) return id==='d:'+FLOW_NR ? 1 : 0;
      let s = 0; for(const d in o.by) if(dId(d)===id) s += o.by[d]; return s/o.sum; };
    const wF = RF.map(r => col==='f' ? +(r.s===id) : col==='c' ? +(cId(r)===id) : col==='w' ? +(wId(r)===id) : col==='a' ? +(oId(r.t)===id)
      : col==='d' ? dShare(r) : !viaP ? +(kOf(r.t)===id)
      : r.v > 0 ? Math.min(1, passed(r).reduce((s, [t, x])=>s + (okS(t) ? x : 0), 0)/r.v) : 0);
    const onA = {}, allA = {}, onD = {}, allD = {}, add = (o, k, v) => { o[k] = (o[k]||0) + v; };
    RF.forEach((r, j)=>{ const a = aKey(r, r.t), f = fKey(r, r.s); add(allA, a, r.v); add(onA, a, r.v*wF[j]); add(allD, f, r.v); add(onD, f, r.v*wF[j]); });
    const part = (on, all, k) => all[k] > 0 ? Math.min(1, on[k]/all[k]) : 0;
    const wA = !show.p ? [] : RA.map(r => col==='p' ? +(oId(r.t)===id) : col==='k' ? +(kOf(r.t)===id) : col==='a' ? +(oId(r.s)===id) : part(onA, allA, aKey(r, r.s)));
    const wD = !show.d ? [] : RD.map(r => col==='d' ? +(dId(r.s)===id) : part(onD, allD, fKey(r, r.t)));
    return {col, focus:id, okS, wF, wA, wD};
  };
  // with a box in focus, the boxes on its money's way that the view would group as 'Other' are
  // named: in each column, the ones that carry the most of it (D266; a colleague, 2026-12-03:
  // "can we make sure the flow resolves 'other' to the actual flow?"). The column of the box
  // itself keeps its grouping (an organisation named for one of the two organisation columns
  // is named in the other too, where it has money there), and the organisations stay grouped
  // when the box is an 'Other' of theirs. An 'Other' box may then hold a single country
  if(focus){ const T0 = weights(focus);
    if(T0){ const col = T0.col, dv = {}, cv = {}, wv = {}, ov = {}, add = (o, k, v) => { o[k] = (o[k]||0) + v; };
      const most = (t, has) => desc(t).filter(k=>!has(k)).slice(0, FLOW_FOCUS_NAMED);
      const org = (x, v) => { const n = flowNode(x); if(n && n.org && n.cat!=='nr') add(ov, n.name, v); };
      if(show.d && col!=='d') RD.forEach((r, j)=>{ if(T0.wD[j] > 0) add(dv, r.s, r.v*T0.wD[j]); });
      RF.forEach((r, j)=>{ const v = r.v*T0.wF[j]; if(!(v > 0)) return;
        if(r.c && col!=='c') add(cv, 'c:'+r.c, v);
        const x = wRaw(r); if(wOwn(x) && col!=='w') add(wv, x, v);
        org(r.t, v); });
      // (as the view's own ranking: what an organisation receives, a grantee's own pass-through
      // to the final column not counted twice)
      if(show.p) RA.forEach((r, j)=>{ const v = r.v*T0.wA[j], s = flowNode(r.s), n = flowNode(r.t);
        if(v > 0 && !(s && n && s.org && s.name===n.name)) org(r.t, v); });
      most(dv, k=>top.has(k)).forEach(k=>top.add(k));
      most(cv, k=>topC.has(k)).forEach(k=>topC.add(k));
      most(wv, k=>topW.has(k)).forEach(k=>topW.add(k));
      const grouped = focus.slice(1)===':oth|'+FLOW_OTHER || focus.slice(1)===':nr|'+FLOW_NR;
      if(!((col==='a' || col==='p') && grouped)) most(ov, k=>named.has(k)).forEach(k=>named.add(k)); } }
  const G = run(null);
  const L = [...G.values()];
  const lab = id => { const [p, ...rest] = id.split(':'); const n = rest.join(':');
    if(p==='f') return tr8(names[n]||n);
    if(p==='c') return n==='*' ? tr8('multi-country / regional') : n==='+' ? tr8(FLOW_OTHER) : tr8(names[id]||n);
    // a framework: its country and its hazard, as the Frameworks list names it
    if(p==='w') return n==='-' ? tr8('Non-framework allocations') : n==='+' ? tr8(FLOW_OTHER) : n==='?' ? tr8('No single framework')
      : tr8(names['c:'+n.split('|')[0]] || n.split('|')[0]) + ' ' + tr8(names[id] || '');
    const r = flowNode(id); return tr8(r ? r.name : n); };
  // a heading over each column (owner, 2026-11-16: "little labels above the groups for donors,
  // funds, etc"), in the words of the tick box that shows the column
  // ("sub-grantees / implementing organizations": the column also holds what an agency implements
  // itself and the pooled funds' grantees; the heading breaks at the slash)
  const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
  const HEAD = {d:tr8('donors'), f:tr8('funds'), c:tr8('framework countries'), w:tr8('frameworks'), a:tr8('agencies and grantees'),
    p:tr8('sub-grantees / implementing organisations').replace(' / ', ' /\\n'), k:tr8('recipient types')};
  const col = pre => { const ids = new Set(); L.forEach(l=>{ [l.s,l.t].forEach(x=>{ if(x.startsWith(pre)) ids.add(x); }); });
    return [...ids].map(id=>({id, label:lab(id)})); };
  const cols = S.map(c=>col(c+':')), heads = S.map(c=>cap(HEAD[c]));
  const seen = new Set(); cols.forEach(c=>c.forEach(n=>{ const r = flowNode(n.id); if(r) seen.add(r.cat); }));
  // trace(id): the bands that carry the money through one box, each with that money
  return {columns:cols, heads, links:L, total, cats:CAT_ORDER.filter(c=>seen.has(c)), few:S.length < 2,
          trace: id => { const T = weights(id); return T ? run(T) : new Map(); }};
}
// wire the panel _flow_panel() wrote; cfg.keep(row) filters the rows (the page's toggles);
// cfg.yLab(year) labels a year (Financing: the current year as '2026*', indicative), cfg.cy the
// current year (the build's; else the viewer's clock). Returns the redraw function, for the page
// to call when its own filters change.
// cfg.noYear: a year the chart never shows, in any view, 'all years' included — the Financing
// page's current year, until the donors' contributions for it are final (owner, 2026-10-30; the
// page says nothing about it). Since D245 the Financing page's data holds no row of that year
// either: the admin page money-flows-this-year.html has them
function mountFlow(cfg){
  if(!window.sankeySVG) return ()=>{};
  const noY = cfg.noYear == null ? null : +cfg.noYear, keep0 = cfg.keep || (()=>true);
  const keep = noY == null ? keep0 : (r => +r.y !== noY && keep0(r));
  const yLab = cfg.yLab || (y=>String(y)), cy = cfg.cy || new Date().getFullYear();
  const modeOf = () => document.querySelector("input[name='flM']:checked").value;
  // the search box (owner, 2026-10-28): every donor, country, agency and organisation of the view,
  // so a small one grouped under 'other' can be picked, named and focused like a large one.
  // pick: 'd:…' a donor, 'c:…' a country, 'o:NAME' an organisation or an agency, by its name.
  // (2026-11-16, a colleague: "it doesn't really resolve well": the box now answers what is typed
  // — one name, several to choose from, or none — and a line under the controls says in words
  // what the chart shows as a thin band)
  // pickFn writes the pick's label in the page's language (kept for a view where the pick has no
  // money); ask: text the box could not resolve to one name, answered in the line
  let pick = '', pickLabel = '', pickFn = null, ask = '', choices = new Map(), labelOf = new Map(), found = null;
  // the box in focus (D266): foc, the one the reader clicked; else the pick's first box, until
  // the reader clicks it away (pickFoc)
  let foc = '', pickFoc = false;
  const flS = document.getElementById('flS'), flR = document.getElementById('flR');
  const viewRows = mode => D.flow.filter(r=>r.m===mode && (flY.value==='all' || r.y===+flY.value) && keep(r));
  function fillChoices(mode){
    choices = new Map(); labelOf = new Map();
    const add = (id, f) => { choices.set(f(), id); labelOf.set(id, f); };
    viewRows(mode).forEach(r=>{
      // each name says what it is: a donor and a country can share one ('Zimbabwe')
      if(r.lv==='d' && r.s!=='d:'+FLOW_NR) add(r.s, ()=>`${tr8(r.s.slice(2))} (${tr8('donor')})`);
      if(r.lv==='f' && r.c) add('c:'+r.c, ()=>`${tr8(D.fundNames['c:'+r.c] || r.c)} (${tr8('country')})`);
      // an organisation (named in the view or grouped under 'other') or an agency (always named)
      [r.s, r.t].forEach(x=>{ const n = flowNode(x); if(!n || n.p==='k' || n.cat==='nr' || n.cat==='tbd' || n.name===FLOW_OTHER || n.name===FLOW_NR) return;
        add('o:'+n.name, ()=>`${n.org ? n.name : tr8(n.name)} (${tr8(CAT_LABEL[n.cat])})`); });
    });
    document.getElementById('flSL').innerHTML = [...choices.keys()].sort((a,b)=>a.localeCompare(b)).map(k=>`<option value="${k.replace(/&/g,'&amp;').replace(/"/g,'&quot;')}">`).join('');
  }
  // is this box (a node id of the chart or of a row) the pick's?
  function isPick(id){
    if(!pick) return false;
    if(pick.startsWith('o:')){ const r = flowNode(id); return !!r && r.p!=='k' && r.name===pick.slice(2); }
    return id===pick; }
  // the pick in words, from the rows the chart is drawn from: how much, of how much, from whom
  function pickText(mode){
    // the rows the chart draws: with the final column off, what an agency passes on is not shown
    const showP = mode==='r' && flP.checked, R = viewRows(mode).filter(r=>r.lv!=='a' || showP);
    const total = R.filter(r=>r.lv==='f').reduce((a,r)=>a+r.v, 0);
    const name = id => { if(id.startsWith('f:')) return tr8(D.fundNames[id.slice(2)] || id.slice(2));
      const n = flowNode(id); return n ? (n.cat==='nr' ? tr8(FLOW_NR) : tr8(n.name)) : id; };
    const pct = v => !total ? '' : v/total < 0.001 ? '<0.1%' : (100*v/total).toFixed(v/total < 0.1 ? 1 : 0) + '%';
    // 'CERF $3.2M, Afghanistan CBPF $256k': the largest four (five if there are just five), the rest counted
    const parts = (rows, amounts) => { const g = {}; rows.forEach(([k, v])=>{ g[k] = (g[k]||0) + v; });
      const e = Object.entries(g).sort((a,b)=>b[1]-a[1]), top = e.length > 5 ? e.slice(0, 4) : e, rest = e.slice(top.length);
      if(e.length===1 && !amounts) return e[0][0];   // one source: its amount is the figure already given
      return top.map(([k, v])=>k+' '+money(v)).concat(rest.length ? [tr8('{0} others {1}', rest.length, money(rest.reduce((a,x)=>a+x[1], 0)))] : []).join(', '); };
    let got = [], out = [], s;
    if(pick.startsWith('d:')){ got = R.filter(r=>r.lv==='d' && r.s===pick); if(!got.length) return null;
      const v = got.reduce((a,r)=>a+r.v, 0);
      return tr8('{0}: {1} of the money shown is attributed to its contributions ({2}), through {3}.', pickLabel, money(v), pct(v), parts(got.map(r=>[name(r.t), r.v]))); }
    if(pick.startsWith('c:')){ got = R.filter(r=>r.lv==='f' && 'c:'+r.c===pick); if(!got.length) return null;
      const v = got.reduce((a,r)=>a+r.v, 0);
      s = mode==='p' ? tr8('{0}: {1} pre-arranged, {2} of the money shown, from {3}.', pickLabel, money(v), pct(v), parts(got.map(r=>[name(r.s), r.v])))
                     : tr8('{0}: {1} released, {2} of the money shown, from {3}.', pickLabel, money(v), pct(v), parts(got.map(r=>[name(r.s), r.v])));
      return s + ' ' + tr8('To: {0}.', parts(got.map(r=>[name(r.t), r.v]))); }
    // an organisation or an agency: what reaches it (its own pass-through to the final column
    // not counted twice), and what it passes on to others
    got = R.filter(r=>isPick(r.t) && !isPick(r.s)); out = R.filter(r=>isPick(r.s) && !isPick(r.t));
    if(!got.length && !out.length) return null;
    const v = got.reduce((a,r)=>a+r.v, 0), src = parts(got.map(r=>[name(r.s), r.v]));
    s = mode==='p' ? tr8('{0} has {1} pre-arranged, {2} of the money shown, from {3}.', pickLabel, money(v), pct(v), src)
                   : tr8('{0} received {1}, {2} of the money shown, from {3}.', pickLabel, money(v), pct(v), src);
    // the countries, where every row says one (a sub-grant's row does not)
    if(got.length && got.every(r=>r.c)) s += ' ' + tr8('Where: {0}.', parts(got.map(r=>[tr8(D.fundNames['c:'+r.c] || r.c), r.v])));
    if(out.length) s += ' ' + tr8('Passed on to partners: {0}.', parts(out.map(r=>[name(r.t), r.v]), true));
    return s; }
  // the line under the controls: the pick in words, or what the box could not resolve
  function showLine(text, options, more){
    flR.textContent = ''; flR.hidden = !text; if(!text) return;
    flR.appendChild(document.createElement('span')).textContent = text + ' ';
    (options || []).forEach(k=>{ const b = flR.appendChild(document.createElement('button'));
      b.type = 'button'; b.textContent = k; b.style.cssText = 'margin:2px 6px 2px 0;font-size:12.5px;padding:2px 8px;border:1px solid #C5DFEF;border-radius:12px;background:#FFFFFF;cursor:pointer;max-width:100%;text-align:left';
      // the box keeps the focus on a press: leaving it would send 'change' and redraw this line
      // under the pointer, and the click would be lost
      b.addEventListener('mousedown', ev=>ev.preventDefault());
      b.addEventListener('click', ()=>{ const id = choices.get(k); if(id) setPick(id, k, true); }); });
    if(more) flR.appendChild(document.createElement('span')).textContent = more + ' ';
    if(pick){ const b = flR.appendChild(document.createElement('button'));
      b.type = 'button'; b.textContent = tr8('clear'); b.style.cssText = 'font-size:12px;padding:1px 8px;border:1px solid #C5DFEF;border-radius:4px;background:#FFFFFF;cursor:pointer';
      b.addEventListener('click', ()=>{ flS.value = ''; setPick('', '', false); }); } }
  function setPick(id, label, byUser){
    pick = id || ''; pickFn = pick ? labelOf.get(pick) : null; pickLabel = pick ? label : ''; ask = ''; if(pick) foc = ''; pickFoc = !!pick; drawFlow();
    // bring the box into view (the chart is tall, a small organisation sits at its foot): only
    // when the reader asked for it, never on a redraw the page's filters started
    if(byUser && found){ const b = found.getBoundingClientRect(), bar = document.querySelector('.fbar');
      const top = (bar && getComputedStyle(bar).position==='sticky' ? bar.getBoundingClientRect().height : 0) + 12;
      if(b.top < top || b.bottom > innerHeight - 30){
        // the controls and this line just under the page's filter bar, if the box then shows too;
        // else the box in the middle of the window
        const dy = flS.closest('.panel').getBoundingClientRect().top - top;
        if(b.bottom - dy <= innerHeight - 30 && b.top - dy >= top) scrollBy({top:dy, behavior:'smooth'});
        else found.scrollIntoView({block:'center', behavior:'smooth'}); } } }
  // what is typed -> a pick: the exact name; else the one name that contains it; else a
  // choice of the names that do, or a line saying none does. Names are matched without the
  // kind in brackets ('donor' finds no donor), unless the whole label is typed
  const bare = k => k.replace(/ \\([^()]*\\)$/, '');
  function matches(v){ const q = v.toLowerCase(), all = [...choices.keys()];
    const same = all.filter(k=>k.toLowerCase()===q || bare(k).toLowerCase()===q);
    return (same.length ? same : all.filter(k=>bare(k).toLowerCase().includes(q))).sort((a,b)=>a.localeCompare(b)); }
  function showAsk(hits){
    if(!hits.length){ showLine(tr8('Nothing with “{0}” in its name has money in this view. The list under the box gives every donor, country and organisation that does.', ask)); return; }
    const n = hits.length > 11 ? 10 : hits.length;        // never 'and 1 more'
    showLine(tr8('{0} names contain “{1}”. Choose one:', hits.length, ask), hits.slice(0, n),
             hits.length > n ? tr8('and {0} more: type more of the name.', hits.length - n) : ''); }
  function resolve(byUser = true){          // false: the page's own call (redrawOnBack), which never scrolls
    const v = flS.value.trim();
    if(!v){ if(pick || ask) setPick('', '', false); return; }
    if(pick && v===pickLabel) return;       // the pick's own name, also where it has no money in this view
    if(choices.has(v)){ if(choices.get(v)!==pick) setPick(choices.get(v), v, byUser); return; }
    if(!pick && v===ask) return;            // answered already: its buttons stay where they are
    const hits = matches(v);
    if(hits.length===1){ setPick(choices.get(hits[0]), hits[0], byUser); return; }
    pick = ''; pickFn = null; pickLabel = ''; ask = v; drawFlow(); }
  function drawFlow(){
    const mode = modeOf();
    fillChoices(mode);
    // the pick is kept by its id, so a language switch (labels re-translated) or a year with
    // other names, or one with nothing in this view (another year, a layer unticked), keeps it:
    // the box shows its label again, and the line says there is nothing here
    found = null;
    // text the box could not resolve: asked again of this view (another year, another language),
    // so the line never offers names that are not in it; one name left is picked
    if(ask && flS.value.trim()!==ask) ask = '';
    let hits = null;
    if(!pick && ask){ hits = matches(ask);
      if(hits.length===1){ pick = choices.get(hits[0]); ask = ''; foc = ''; pickFoc = true; } }
    const hit = !!pick && labelOf.has(pick);
    if(pick){ if(hit) pickFn = labelOf.get(pick);
      if(pickFn) pickLabel = pickFn(); flS.value = pickLabel; }
    // (only while the pick has money here: a column is not held ticked for a pick with none)
    if(hit && pick.startsWith('c:') && !flC.checked) flC.checked = true;     // a country needs the country column
    if(hit && pick.startsWith('d:') && !flD.checked) flD.checked = true;     // a donor, the donor column
    // an agency or a grantee (a fund pays it), the agencies column; an organisation that only
    // receives through an agency has its box in the final column (below)
    if(hit && pick.startsWith('o:') && !flA.checked && viewRows(mode).some(r=>r.lv==='f' && isPick(r.t))) flA.checked = true;
    // the columns ticked (the final one exists for released money only)
    const build = f => buildFlow(D.flow, mode, flY.value, {d:flD.checked, f:flF.checked, c:flC.checked, w:flW.checked, a:flA.checked,
      p:mode==='r' && flP.checked, k:flK.checked}, D.fundNames, 12, keep, cfg.topOrgs, pick, f || '');
    let F = build();
    const boxed = () => F.columns.some(c=>c.some(n=>isPick(n.id)));
    if(hit && mode==='r' && !flP.checked && !boxed()){ flP.checked = true; F = build(); }
    // the box in focus: the one clicked, else the pick's first box (left to right). The chart is
    // drawn again for it: the boxes on its money's way named. A box that is not in this view
    // any more (another year, a column unticked, a filter) is no focus
    const has = id => F.columns.some(c=>c.some(n=>n.id===id));
    let fid = foc;
    if(!fid && hit && pickFoc){ const c = F.columns.find(c=>c.some(n=>isPick(n.id))); if(c) fid = c.find(n=>isPick(n.id)).id; }
    if(fid){ F = build(fid); if(!has(fid)){ if(fid===foc) foc = ''; fid = ''; F = build(); } }
    if(pick) showLine((hit && pickText(mode)) || tr8('{0} has no money in this view.', pickLabel));
    else if(ask) showAsk(hits);
    else showLine('');
    const el = document.getElementById('flow'), leg = document.getElementById('flLeg');
    // one column, or none, is no flow (a switch to pre-arranged, which has no final column, can leave one)
    if(F.few && F.total > 0){ el.innerHTML = "<p class='empty'>" + tr8('Tick at least two columns to draw the flows.') + "</p>"; flTot.textContent=''; if(leg) leg.innerHTML=''; return; }
    if(!F.links.length){ el.innerHTML = "<p class='empty'>" + tr8('no AA money in this selection for this year') + "</p>"; flTot.textContent=''; if(leg) leg.innerHTML=''; return; }
    const n = Math.max(...F.columns.map(c=>c.length));
    // five columns (donors … recipient types) leave ~170px between them at 1100: wider, shorter labels;
    // six (with the countries or the frameworks) wider again, seven (with both) once more
    const nc = F.columns.length, wide = nc >= 5;
    el.innerHTML = sankeySVG({columns:F.columns, heads:F.heads, links:F.links, width:nc >= 7 ? 1500 : nc >= 6 ? 1400 : wide ? 1300 : 1100, height:Math.max(260, n*24),
      fmt:money, labelW:200, labelMax:nc >= 6 ? 22 : wide ? 26 : 34, label:tr8(cfg.label || 'AA money through funds and agencies'),
      nodeColor: nd => { const r = flowNode(nd.id); return r ? CAT_COLOR[r.cat] : null; }});
    if(flD.checked && !flF.checked) el.insertAdjacentHTML('beforeend', "<div class='note'><b>" + tr8('A donor’s band here is an attribution, not a recorded payment: its share of each fund’s income that year, applied to where that fund’s money went.') + "</b></div>");
    el.insertAdjacentHTML('beforeend', "<div class='note'>" + tr8('Hover a box to see the money that passes through it, or a band to see that band. Click a box to keep it in focus: the boxes on its money’s way are then named in place of <i>Other</i>; click it again to clear. Funds in their own colour (CERF blue, pooled funds orange, regional funds green); every agency, grantee and recipient in the colour of its category; a band takes the colour of the box it leaves.') + "</div>");
    if(leg) leg.innerHTML = !F.cats.length ? '' : '<b>' + tr8('Recipients') + '</b>' + F.cats.map(c=>`<span style='display:inline-flex;align-items:center;gap:5px'><span style='width:11px;height:11px;border-radius:2px;background:${CAT_COLOR[c]};display:inline-block${c==='nr' || c==='tbd' ? ';box-shadow:inset 0 0 0 1px #BFBFBF' : ''}'></span>${tr8(CAT_LABEL[c])}</span>`).join('');
    // the pick's boxes: ringed and their names in bold; the first one focused, as a click would
    if(hit){ const nds = [...el.querySelectorAll('.sk-n')].filter(n=>isPick(n.dataset.id));
      nds.forEach(n=>{ n.setAttribute('stroke', '#262626'); });
      el.querySelectorAll('.sk-t').forEach(t=>{ if(isPick(t.dataset.id)) t.setAttribute('font-weight', '700'); });
      if(nds.length) found = nds[0]; }
    // the money through a box, for the chart's script (sankey.js): each band that carries some of
    // it, with the share of the band that is its money. The chart lights those, on a hover and
    // for the box in focus, in place of every band up and down stream of the box
    const svg = el.querySelector('svg.sk');
    if(svg){ const full = new Map(F.links.map(l=>[l.s+'\\u0001'+l.t, l.v])), memo = new Map();
      const nameOf = id => { for(const c of F.columns){ const n = c.find(n=>n.id===id); if(n) return n.label; } return ''; };
      svg.skTrace = id => { if(!memo.has(id)){ const m = new Map(); m.tips = new Map();
          F.trace(id).forEach((l, k)=>{ const v = full.get(k); if(!(v > 0 && l.v > 0)) return;
            m.set(k, Math.min(1, l.v/v));
            // (its hover text: the band's amount, then the part of it that is the box's money)
            if(l.v < 0.995*v) m.tips.set(k, tr8('{0} of it passes through {1}', money(l.v), nameOf(id))); }); memo.set(id, m); }
        return memo.get(id); };
      if(fid && window.sankeyFocus) sankeyFocus(svg, fid); }
    flTot.textContent = mode==='p' ? (+flY.value===cy ? tr8('Pre-arranged, in place in {0}: {1} (today)', yLab(flY.value), money(F.total)) : tr8('Pre-arranged, in place in {0}: {1}', yLab(flY.value), money(F.total)))
                                    : flY.value==='all' ? (noY != null ? tr8('Released in all years to {0}: {1}', noY - 1, money(F.total)) : tr8('Released in all years: {0}', money(F.total)))
                                    : tr8('Released in {0}: {1}', yLab(flY.value), money(F.total));
  }
  // the year list depends on the view: pre-arranged is one year's stock (no 'all years')
  function fillYears(){
    const mode = modeOf(), keepY = flY.value;
    const opts = m => { flY.innerHTML = '';
      const ys = D.flowYears[m].filter(y => +y !== noY);
      ys.slice().reverse().forEach(y=>flY.add(new Option(yLab(y), y)));
      if(m==='r') flY.add(new Option(noY != null ? tr8('all years, to {0}', noY - 1) : tr8('all years'), 'all'));
      return ys; };
    // the list keeps the width of the wider of the two views' lists, and the two labels share one
    // place: nothing after them moves when the view changes (D267)
    flY.style.minWidth = ''; opts(mode==='p' ? 'r' : 'p'); const wOther = flY.offsetWidth;
    const ys = opts(mode);
    // the default year, unless it is the one left out: then the latest shown
    const def = +D.flowDefault[mode] === noY ? Math.max(...ys) : D.flowDefault[mode];
    flY.value = [...flY.options].some(o=>o.value===keepY) && keepY!=='' ? keepY : String(def);
    document.getElementById('flYlp').style.visibility = mode==='p' ? '' : 'hidden';
    document.getElementById('flYl').style.visibility = mode==='p' ? 'hidden' : '';
    flY.style.minWidth = Math.max(wOther, flY.offsetWidth) + 'px';
    // the sub-grantee column has no rows for pre-arranged money: its box stays in place, switched
    // off, so that nothing moves between the two views (D267)
    const pw = document.getElementById('flPw'), pOn = mode==='r';
    pw.querySelector('input').disabled = !pOn; pw.style.color = pOn ? '' : '#737373';
    pw.title = pOn ? '' : tr8('Sub-grants are recorded for released money only.');
  }
  document.querySelectorAll("input[name='flM']").forEach(el=>el.addEventListener('change', ()=>{ fillYears(); drawFlow(); }));
  fillYears();
  [flY, flD, flF, flC, flW, flA, flP, flK].forEach(el=>el.addEventListener('change', drawFlow));
  // a name chosen from the list arrives as 'input' (in some browsers 'change' waits until the
  // box is left): an exact name, or the box emptied, acts at once; anything else on Enter or on
  // leaving the box, so a redraw never rewrites what is being typed
  flS.addEventListener('input', ()=>{ const v = flS.value.trim(); if(!v || choices.has(v)) resolve(); });
  flS.addEventListener('keydown', ev=>{ if(ev.key==='Enter'){ ev.preventDefault(); resolve(); } });
  flS.addEventListener('change', ev=>resolve(ev.isTrusted));
  document.addEventListener('aalang', ()=>{ fillYears(); drawFlow(); });
  // a box clicked into focus, or out of it (sankey.js says so): the chart is drawn again, the
  // boxes on its money's way named, and the box clicked kept where it was in the window
  document.getElementById('flow').addEventListener('skpin', ev=>{ const d = ev.detail || {};
    foc = d.id || ''; pickFoc = false; drawFlow();
    const n = d.at && [...document.querySelectorAll('#flow .sk-n')].find(n=>n.dataset.id===d.at);
    if(n && d.top != null) scrollBy(0, n.getBoundingClientRect().top - d.top); });
  drawFlow();
  return drawFlow;
}
// Back: the browser puts the controls back as the reader left them, but only after the page's first
// draw, so the figures showed the opening view under the reader's ticks (D272). Called at the end of
// a page's script: draws again once the controls are back, and answers what its search boxes hold
// (boxes: those besides the chart's own). 'All years' is not kept: the opening list has no such line
function redrawOnBack(draw, ...boxes){
  const state = () => [...document.querySelectorAll('select, input')].map(el=>/checkbox|radio/.test(el.type) ? el.checked : el.value).join('|');
  const drawn = state(), fire = (el, type) => el.dispatchEvent(new Event(type));
  window.addEventListener('pageshow', ()=>{ if(state()===drawn) return;
    fire(document.querySelector("input[name='flM']:checked"), 'change');   // the chart's list of years
    draw();
    fire(document.getElementById('flS'), 'change'); boxes.forEach(el=>fire(el, 'input')); }, {once:true});
}
"""


# ---------------------------------------------------------------- financing
# the Financing page's method note, one translatable paragraph each (site_i18n TB)
FUND_NOTE_0 = "<b>Layers</b>, as on the map: <b>current frameworks</b> (active, being updated, in development) and <b>retired</b> frameworks. <b>Money stays counted</b>: what a framework since retired pre-arranged in the years it was in place, and what it released, counts while either framework layer is ticked, whatever its status today, so the past years are complete on the page's opening view (the released tile says how much comes from retired frameworks). The retired layer adds the retired frameworks to the framework count; on its own it shows their money only. An AA-tagged country or regional fund allocation in a country with no retired framework counts as current. <b>Non-framework allocations</b> add the AA money allocated without a framework: money released, and money a fund has pre-arranged but not yet released. The <b>fund</b> switch applies to every figure but co-financing; framework counts, people covered and versions then keep the frameworks with money recorded on that fund. There is no technical-support layer here: technical support carries no money. The tiles and the charts follow the layers, the fund, the framework selection and the hazard and region filters (the GHO filter: the annual series, every chart of released money and co-financing); the money-flow chart and the sections further down say what they follow."
# a replaced framework (dashboards.old_versions) is on the retired layer: said under the layers note
FUND_NOTE_REPLACED = "A framework that a distinct new one replaced, rather than revised, counts as <b>retired</b>, its activations and money with it, even though the new one has the same country and hazard (Somalia drought: the 2019–2021 food security framework, replaced by the 2026 one)."
FUND_NOTE_1 = '<b>Frameworks</b> (in the filter bar) lists every current and retired framework with its pre-arranged money now: tick the ones to count — a sub-region, a few countries, any subset — and the tiles and the charts count only those, within the other filters. Money that belongs to no framework (a non-framework allocation, a country-level allocation of a country or regional fund) follows its country: it counts while at least one line of that country is ticked, and the countries whose only AA money is of that kind have a line of their own at the end of the list. A subset changes which frameworks are counted, not how: its pre-arranged money is still a stock, in place today or in a given year, never added over years. The selection is kept in the page address, so a subset can be bookmarked or shared. The money-flow chart does not follow it.'
FUND_NOTE_PRE_A = '<b>Pre-arranged now</b> comes from the framework records: for every active, being-updated or in-development framework, the envelope of its most recent version that has one. The same figure is the current year in the annual chart and on the map.'
FUND_NOTE_PRE_B = "CERF money stays pre-arranged until a framework is <b>retired</b>: a framework being updated after an activation keeps its most recent version's CERF envelope. Country and Regional Fund money does not: an envelope or AA-tagged allocation counts as pre-arranged until an activation draws on it, and from then on it is released money, no longer committed. Pre-arranged money is a stock (in place on a date) and released money a flow (per year): the two are never added together."
FUND_NOTE_3 = '<b>People covered now</b> is the latest figure recorded for each current framework — the people its pre-arranged plan covers, not the people reached once it activated (those come from the final reports, on the Activities page). Retired frameworks cover no one now and are left out, as on the map. A framework still in development usually has no figure until its projects are planned; an early estimate can be recorded until then.'
# N activations allowed per version (aa.framework_version.activations_per_year; activation_factors): the
# owner's footnote (2026-10-28) under the tiles, and the sentence the charts' notes add. Both are
# written on every build and shown by the page's script only when a framework is counted so.
TWO_ACT_NOTE = "* can activate more than once before it must be endorsed again: its CERF envelope is counted once for each activation it allows, and the CERF budget per activation is that figure divided by the number of activations."
TWO_ACT_HOW = ("Frameworks marked * can activate more than once before they must be endorsed again: their CERF "
               "envelope is counted here once for each activation they allow, and the CERF budget per activation "
               "is that figure divided by the number of activations. Country and Regional Fund envelopes count once.")
FUND_NOTE_4 = "<b>Donors</b> (the <i>donors</i> tick on the money-flow chart): each donor's share of a fund's income that year, applied to the fund's AA money that year — donors give to the pooled funds as a whole, not to anticipatory action. Donors report their AA funding annually under the <a href='https://interagencystandingcommittee.org/grand-bargain' target='_blank' rel='noopener'>Grand Bargain</a>."

# the two co-financing charts' notes (2026-10-28 owner comment: split the chart by agency into a
# time series and a chart per co-financer)
COF_YEAR_HOW = ("Pre-arranged co-financing only: money from outside CERF and the Country and Regional Funds "
                "recorded against a framework; how much of it was disbursed is not recorded. A stock, as at "
                "the end of each year — the years are never added up. A past year counts the co-financing "
                "totals reported for that year. The current year is today: each framework's total for the "
                "year or, where none is reported, the co-financing its latest framework document states — the "
                "figure the chart by co-financer splits, so the two charts agree. Follows the framework layers "
                "and the hazard, region and GHO filters. Does not apply: the fund switch (the money is outside "
                "the pooled funds), the non-framework layer (non-framework allocations carry no co-financing) "
                "and cumulative (a stock).")
COF_WHO_HOW = ("Today's pre-arranged co-financing — the current year of the chart by year — by who co-finances "
               "it. The yearly totals mostly name no co-financer; the framework documents do. So each "
               "framework's co-financing is shown by the lines its latest framework document states: where "
               "those lines make up the year's total, the bars show the document's own figures; where they fall "
               "short of it, the lines count as the document states them and the rest of the total is <i>not "
               "recorded</i>; where the document states lines but no total is reported for the year, the lines "
               "themselves count. A framework whose co-financing names no one is in the <i>not recorded</i> "
               "bar, shown last. One bar per organisation: the kind of money (an agency's own funds, a trust "
               "fund, preparedness or implementation co-financing) and each framework's share are in the "
               "tooltip. A line naming several organisations together stays one bar, as recorded. Follows the "
               "same filters as the chart by year.")
# the UN agencies and partners section with the Country and Regional Funds added (D268; a colleague's
# review, 2026-12-09: "any chance we could include CBPF/Regional data in this (to toggle on/off)")
UN_POOL_HOW = ("The money of the Country and Regional Funds in the tiles and both charts is the money those funds "
               "released: the Country and Regional Fund bars of <i>AA released by year, by fund</i>. "
               "The funds grant their money to the implementing organisations directly, so each release is split "
               "by the organisations its allocation's projects were granted to, as in the money-flow chart. A grant "
               "to a UN agency counts as direct UN spend; a grant to any other organisation is money passed to "
               "partners. What a grantee passes on to its own partners is not counted here. Each organisation has "
               "one type, as in the money-flow chart: the type the records give it (UN agency, international NGO, "
               "national NGO, government or other), and Red Cross / Red Crescent for a society of that name. In the chart of "
               "shares, grants to national NGOs, government bodies and Red Cross / Red Crescent societies count as "
               "local and national actors, except grants to the International Federation and the ICRC, which count "
               "as international, as do grants to international NGOs; grants to organisations of another type "
               "count with the partners not yet typed. A release whose grantees are not on record is <i>split not "
               "known</i>.")


def build_funding(page, d):
    """The Financing page (dash-funding.html: the file name predates the rename, links keep it).
    Every tile and chart follows the map's layer toggles (current frameworks, retired, non-framework
    allocations) and a fund switch; the defaults show everything released (current + retired
    + non-framework, both funds; since 2026-10-02 — before, framework activations only)."""
    import datetime as _dt
    import html as _html
    # the current year, as of the build: its figures move daily until it closes, so wherever the
    # page labels it (the annual charts, the year selectors, the released tile's years) it reads
    # '2026*', with one footnote under the tiles (2026-10-09 meeting: "asterisk on 2026, marked
    # indicative and updated daily")
    cy = _dt.date.today().year
    pre, act = funding_series(d, released="all")   # non-framework rows ride along, toggled client-side
    cur = d["current"]
    # a release whose country and hazard have no region record (a non-framework allocation for a
    # hazard with no framework: South Sudan food insecurity 2023, Madagascar locusts 2024) takes its
    # country's region, as in the money-flow chart, so the region filter counts it in both (D268)
    c_region = dict(zip(cur.loc[cur["region"].notna(), "country_iso3"], cur.loc[cur["region"].notna(), "region"]))
    act["region"] = act["region"].where(act["region"].notna(), act["country_iso3"].map(c_region))
    layer = _layer_of(d)
    region_of = dict(zip(zip(cur["country_iso3"], cur["hazard"]), cur["region"]))
    pre["g"] = [layer(c, h, v) for c, h, v in zip(pre["country_iso3"], pre["hazard"], pre["version"])]
    # an activation of an earlier framework's version (Somalia drought 2020, 2021) is a retired
    # framework's, whatever the pair's status today (old_versions)
    act["g"] = ["a" if et == "adhoc_aa" else layer(c, h, v)
                for et, c, h, v in zip(act["event_type"], act["country_iso3"], act["hazard"], act["version"])]

    def pair_key(df):
        """k: 'ISO3|hazard', the framework a row belongs to — what the framework picker ticks."""
        return df["country_iso3"].astype(str) + "|" + df["hazard"].astype(str)
    pre["k"], act["k"] = pair_key(pre), pair_key(act)
    # money pre-arranged outside a framework and not yet released (D223): rows of the
    # non-framework layer ('a'), in the annual series and in pre-arranged now, so they count only
    # while that box is ticked. Added here and not in funding_series, whose rows every other
    # reader takes for a framework's money
    pa = adhoc_pre_rows(d)
    pre["allocation_code"] = None
    if len(pa):
        gho_ = set(map(tuple, d["gho"].loc[d["gho"]["in_gho"], ["country_iso3", "year"]].values))
        pa = pa.assign(hz=pa["hazard"].map(haz),
                       region=[region_of.get((c, h)) or "?" for c, h in zip(pa["country_iso3"], pa["hazard"])],
                       in_gho=[(c, y) in gho_ for c, y in zip(pa["country_iso3"], pa["year"])], g="a")
        pa["k"] = pair_key(pa)
        pre = pd.concat([pre, pa[pre.columns]], ignore_index=True)
    pa_now = pa[pa["year"] == cy] if len(pa) else pa

    # pre-arranged NOW under the convention: every non-retired framework keeps its latest
    # version's envelope ('all' totals dropped where the fund split exists)
    vf = d["vfund"].copy()
    has_comp = set(map(tuple, vf.loc[vf["fund_code"] != "all",
                                     ["country_iso3", "hazard", "version"]].values))
    vf = vf[~((vf["fund_code"] == "all")
              & vf.apply(lambda r: (r["country_iso3"], r["hazard"], r["version"]) in has_comp,
                         axis=1))]
    vf["ft"] = vf["fund_code"].map(_ft)
    vf = vf.merge(cur[["country_iso3", "hazard", "region"]], on=["country_iso3", "hazard"],
                  how="left")
    vf["hz"] = vf["hazard"].map(haz)
    vf["g"] = [layer(c, h, v) for c, h, v in zip(vf["country_iso3"], vf["hazard"], vf["version"])]
    vf["k"] = pair_key(vf)
    # x: activations allowed, counted (prearranged_now has multiplied total_usd already)
    vf["x"] = vf["activations_per_year"].fillna(1).astype(int) if "activations_per_year" in vf else 1
    now_cerf = vf.loc[vf["ft"] == "cerf", "total_usd"].sum()
    now_cbpf = vf.loc[vf["ft"] != "cerf", "total_usd"].sum()
    gaps, released = envelope_gaps(d), envelope_released(d)
    # kept visible, one compact line under the tiles: what pre-arranged now leaves out — no envelope
    # recorded, or a Country or Regional Fund envelope released by an activation (pooled_spent)
    def _fw_list(xs):
        return ", ".join(f"{T(str(n))} {T(str(h))} ({T(LIFE_LABEL.get(str(lc), str(lc)))})" for n, h, lc in xs)
    gaps_html = ("" if not (gaps or released) else
                 "<p class='note' style='margin:-4px 0 6px;font-size:12px;color:#4D4D4D'>"
                 + ((TBF("Not in pre-arranged now — <b>{n} current frameworks with no envelope recorded</b>:", n=len(gaps))
                     if len(gaps) > 1 else TB("Not in pre-arranged now — <b>1 current framework with no envelope recorded</b>:"))
                    + " " + _fw_list(gaps) + "." if gaps else "")
                 + ((" " if gaps else "")
                    + TB("<b>Released, no longer committed</b> — the Country or Regional Fund envelope an activation drew on:")
                    + " " + _fw_list(released) + "." if released else "")
                 + "</p>")
    stale = vf[vf["version"].astype(str) != vf["latest_version"].astype(str)][["country_iso3", "hazard", "version"]].drop_duplicates()
    stale_html = ("" if not len(stale) else
                  " " + (TF("{n} frameworks count the envelope of an earlier version because the latest one has none yet:", n=len(stale))
                         if len(stale) > 1 else T("1 framework counts the envelope of an earlier version because the latest one has none yet:"))
                  + " " + ", ".join(f"{r.country_iso3} {T(str(r.hazard))} ({_html.escape(str(r.version))})" for r in stale.itertuples()) + ".")

    # which funds each framework has money on (any year, pre-arranged or released on a
    # framework activation): the fund switch keeps the frameworks with money on that fund
    # in the counts, people covered and versions. The money of an earlier framework that a
    # distinct new one replaced (old_versions) is that framework's, not the pair's current one's
    # (Somalia drought 2026 does not count "with CERF money" for the 2020 and 2021 activations)
    old = d.get("old") or set()
    pair_funds, old_funds = {}, {}
    cols = ["country_iso3", "hazard", "fund_code", "version"]
    money_rows = [pre.loc[(pre["kind"] == "prearranged") & (pre["fund_code"] != "all") & (pre["g"] != "a"), cols],
                  act.loc[act["g"] != "a", cols],
                  vf.loc[vf["fund_code"] != "all", cols]]
    for r in pd.concat(money_rows).itertuples():
        to = old_funds if (r.country_iso3, r.hazard, str(r.version)) in old else pair_funds
        to.setdefault((r.country_iso3, r.hazard), set()).add("c" if r.fund_code == "cerf" else "p")

    def frame_rows(df):
        df = df.copy()
        df["hz"] = df["hazard"].map(haz)
        df["region"] = [region_of.get((c, h)) or "?" for c, h in zip(df["country_iso3"], df["hazard"])]
        vs = df["version"] if "version" in df else [None] * len(df)   # versions: an old one is retired
        df["g"] = [layer(c, h, v) for c, h, v in zip(df["country_iso3"], df["hazard"], vs)]
        # a version of a replaced framework carries that framework's funds, not the new one's
        df["funds"] = ["".join(sorted((old_funds if (c, h, str(v)) in old else pair_funds).get((c, h), ())))
                       for c, h, v in zip(df["country_iso3"], df["hazard"], vs)]
        df["k"] = pair_key(df)
        return df

    fw = frame_rows(cur[["country_iso3", "hazard", "lifecycle", "technical_support"]])
    fw["technical_support"] = fw["technical_support"].fillna(False).astype(bool)
    # an earlier framework that a distinct new one replaced (old_versions: Somalia drought's
    # 2019 / 2020-06-23 food security framework, replaced by the 2026 one) is a retired framework
    # of its own, as on the map (landing: a pair hosting one is on the retired layer too): one
    # more retired row, on the pair's line in the picker, with the funds of its own money. A pair
    # that is itself retired already counts once, as on the map.
    old_pairs = {(c, h) for c, h, _ in old}
    replaced = fw[[(c, h) in old_pairs and lc != "retired"
              for c, h, lc in zip(fw["country_iso3"], fw["hazard"], fw["lifecycle"])]]
    if len(replaced):
        fw = pd.concat([fw, replaced.assign(
            lifecycle="retired", g="r", technical_support=False,
            funds=["".join(sorted(old_funds.get((c, h), ())))
                   for c, h in zip(replaced["country_iso3"], replaced["hazard"])])], ignore_index=True)
    # people covered is a NOW figure, like pre-arranged now: the current frameworks' latest
    # figures only (a retired framework covers no one) — the map's figure (2026-10-02 meeting:
    # Financing showed 10.5M with the retired ones, the map 5.4M). k: the pair, so the tile can
    # say how many current frameworks have no figure yet (in development, mostly)
    live_lc = ("active", "updating", "development")
    cov = d["covered"].merge(cur[["country_iso3", "hazard", "lifecycle"]], on=["country_iso3", "hazard"])
    cov = frame_rows(cov[cov["lifecycle"].isin(live_lc)])
    ver = frame_rows(d["versions"])
    ver["year"] = pd.to_datetime(ver["valid_from"]).dt.year

    n_active = int((cur["lifecycle"] == "active").sum())
    n_upd = int((cur["lifecycle"] == "updating").sum())
    n_dev = int((cur["lifecycle"] == "development").sum())
    n_ret = int((fw["lifecycle"] == "retired").sum())   # with the replaced frameworks, as the map
    n_tech = int(fw["technical_support"].sum())
    fw_act = act[act["g"] != "a"]
    total_rel = fw_act["amount_usd"].sum()

    def ylab(y):
        """A year as the page labels it: the current year marked indicative ('2026*')."""
        return f"{int(y)}*" if int(y) == cy else str(int(y))
    rel_years = f"{ylab(fw_act['year'].min())}–{ylab(fw_act['year'].max())}" if len(fw_act) else ""
    covered = cov["people_covered"].sum()
    n_live = int(fw["lifecycle"].isin(live_lc).sum())
    n_cov = int(cov["k"].nunique())

    # agency × sector split of the live frameworks' latest versions (one source per version)
    pr = d["plan_rows"].merge(cur[["country_iso3", "hazard", "region"]],
                              on=["country_iso3", "hazard"], how="left")
    pr["hz"] = pr["hazard"].map(haz)
    pr["ft"] = pr["fund_code"].map(_ft)
    pr["g"] = [layer(c, h) for c, h in zip(pr["country_iso3"], pr["hazard"])]
    pr["k"] = pair_key(pr)
    # a version that allows N activations: its CERF budget lines count N times, as its
    # CERF envelope (prearranged_now)
    fac = d.get("act_factors") or {}
    if fac and len(pr):
        # the lines must be ONE activation's budget, as the envelope is: lines that add up to more
        # than the per-activation envelope are the all-activations total (DRC cholera's US$2M +
        # US$2M before D231) and would count N times over — said in the build log
        ea = d.get("env_all")
        env1 = ({} if ea is None or not len(ea) else
                {(r.country_iso3, r.hazard, str(r.version)): float(r.total_usd)
                 for r in ea[ea["fund_code"] == "cerf"].itertuples() if pd.notna(r.total_usd)})
        cl = pr[(pr["fund_code"] == "cerf") & pr["agency"].notna()]
        for (c_, h_, v_), g in cl.groupby(["country_iso3", "hazard", "version"]):
            n_, e1 = fac.get((c_, h_, str(v_)), 1), env1.get((c_, h_, str(v_)))
            if n_ > 1 and e1 and g["amount_usd"].astype(float).sum() > e1 * 1.01:
                print(f"  ! {c_} {h_} {v_}: CERF agency lines ${g['amount_usd'].astype(float).sum():,.0f} exceed the "
                      f"per-activation envelope ${e1:,.0f} — they look like the total for all {n_} activations "
                      f"and would be counted {n_} times: record them per activation (D231)")
        pr["amount_usd"] = pr["amount_usd"].astype(float) * [
            fac.get((c, h, str(v)), 1) if f == "cerf" else 1
            for c, h, v, f in zip(pr["country_iso3"], pr["hazard"], pr["version"], pr["fund_code"])]

    # UN agencies vs partners (owner, 2026-10-28: the chart's 2026 $43.7M did not match the map's
    # CERF $38M): CERF's RELEASED money — the CERF rows of 'AA released by year, by fund' (c2), by
    # the activation's year, every filter of the page — split per allocation by the share its
    # agencies sub-granted of its project budgets (at most all of it), by partner-type group and by
    # localisation; the rest is direct UN spend. Project budgets can exceed the money released
    # (COD-26-RR-1554: $1.5M of projects on $1.0M), so the share carries over, never the budget, and
    # a sub-grant counts in the year its allocation's money does. An allocation with no project
    # records (or a row with no allocation code) has no split: 'split not known' (drawUN).
    sg = d["subgrant_aa"].copy()
    PT_GROUP = {"INGO": "INGO", "NNGO": "NNGO / local", "GOV": "government",
                "RedC": "Red Cross / Red Crescent", "REDC": "Red Cross / Red Crescent"}
    sg["grp"] = sg["partner_type"].map(PT_GROUP).fillna("other")
    # the local / national part: sub-grants typed Local; international NGOs and partners not yet
    # typed (TBD, blank) make up the rest
    sg["lk"] = sg["localization"].fillna("").str.lower().map({"local": "local", "ingo": "intl"}).fillna("untyped")
    proj = d["agency"].groupby("application_code")["amount_approved"].sum()
    # one id per organisation, its name folded (case, spaces, punctuation), so a partner CERF's
    # sub-grants and a Country or Regional Fund's grants both name counts once (D268)
    pid = {}

    def pid_of(name):
        raw = _html.unescape(str(name)).casefold()
        return pid.setdefault(re.sub(r"[^0-9a-z]+", "", raw) or raw.strip(), len(pid))
    un_split = {}     # allocation code -> {g: share by group, l: share by localisation, p: partner ids}
    for ac in act.loc[act["fund_code"] == "cerf", "allocation_code"].dropna().unique():
        b = float(proj.get(ac, 0) or 0)
        if b <= 0:
            continue
        x = sg[sg["application_code"] == ac]
        k = 1 / max(b, float(x["subgrant_usd"].sum()))
        un_split[ac] = {"g": {g: v * k for g, v in x.groupby("grp")["subgrant_usd"].sum().items() if v > 0},
                        "l": {g: v * k for g, v in x.groupby("lk")["subgrant_usd"].sum().items() if v > 0},
                        "p": sorted({pid_of(n) for n in x["partner_name"].dropna().astype(str)})}
    flow_rows, flow_years, flow_default, fund_names = _money_flows(d, pre, act)
    d["_flows"] = flow_rows   # the Activities page's partner series are these rows, by year (page_plan)
    d["_flow_names"] = fund_names     # ... and the partner profile's, with the countries' names (page_partner)

    # released money by agency (D268; a colleague's review, 2026-12-09: "Repeat the same graphs from
    # above, but for released"): the money-flow chart's own links from a fund to an agency or grantee,
    # for the money released (m 'r', lv 'f'), so the chart by agency and the money-flow chart give one
    # figure. Every year, the current one too: these links name no donor (D167 and D245 keep the
    # donors' shares of the current year off the page, and the flow rows with them). Each row carries
    # what the activation rows carry for the page's filters (framework key, hazard, region, GHO,
    # layer, fund); cat: the kind of organisation (the UN agencies and partners section's split of
    # the Country and Regional Funds' money), p: a partner's id (not a UN agency, not 'not recorded')
    gho_set = set(map(tuple, d["gho"].loc[d["gho"]["in_gho"], ["country_iso3", "year"]].values))
    # the region and framework key exactly as the activation rows have them (the flow rows say
    # '' for a hazard 'multi' or '?'), so every filter splits the two the same way
    def clean_h(h):
        return h if isinstance(h, str) and h not in ("multi", "?") else ""
    act_rg = {(c, clean_h(h)): (rg if isinstance(rg, str) else None)
              for c, h, rg in zip(act["country_iso3"], act["hazard"], act["region"])}
    act_k = {(c, clean_h(h)): k for c, h, k in zip(act["country_iso3"], act["hazard"], act["k"])}
    # a grantee 'name' that is a type of organisation (the Sudan fund's records: "International NGO",
    # "National NGO") names no one: one bar per type, 'names not given', and no partner in the count
    type_label = {"internationalngo", "nationalngo", "ngo", "unagency", "others", "other",
                  "redcrossredcrescentorganization", "redcrossredcrescent"}
    rel_ag = []
    for r in flow_rows:
        if r["m"] != "r" or r["lv"] != "f":
            continue
        c_, h_ = r.get("c") or "", r.get("h") or ""
        cat, name = re.split(r"[|~]", r["t"][2:], maxsplit=1)
        fc = r["s"][2:]
        row = {"k": act_k.get((c_, h_), f"{c_}|{h_}"), "hz": haz(h_), "region": act_rg.get((c_, h_)),
               "year": r["y"], "g": r["g"], "fc": fc, "ft": _ft(fc), "in_gho": (c_, r["y"]) in gho_set,
               "cat": cat, "name": "not recorded" if cat == "nr" else name, "v": r["v"]}
        if re.sub(r"[^0-9a-z]+", "", name.casefold()) in type_label:
            row["name"] = None           # the script names the bar by the type
        elif cat not in ("un", "nr"):
            row["p"] = pid_of(name)
        rel_ag.append(row)
    # released money by sector (D268): each allocation's money in the proportions of its projects'
    # sectors (CERF) or clusters (Country and Regional Funds), named as the pre-arranged chart's
    # sectors (_merge_labels). A release with no allocation recorded, or none of whose projects has a
    # sector on record, is 'not recorded' (drawn so by the script): the country's other projects
    # that year are often for another hazard (Mozambique 2026: a drought release would have taken
    # the sectors of a storm allocation), so no other allocation's sectors stand in
    sec_split = {}
    for df_, code_col, col in ((d.get("sector"), "application_code", "sector_amount"),
                               (d.get("cbpf_alloc_cluster"), "allocation_code", "usd")):
        if df_ is None or not len(df_) or code_col not in df_:
            continue
        x = df_[pd.to_numeric(df_[col], errors="coerce").fillna(0) > 0]
        for code, g_ in x.groupby(code_col):
            s_ = g_.groupby("sector")[col].sum().astype(float)
            if s_.sum() > 0:
                sec_split[code] = {k_: round(v_ / s_.sum(), 9) for k_, v_ in s_.items() if v_ > 0}

    # co-financing PRE-ARRANGED, by year: the yearly totals (window_funding kind='cofinancing'
    # with a year and no agency / sector line, i.e. aa.prearranged_funding — an agency breakdown
    # of a total would count it twice), a stock per year end. Disbursed co-financing is not
    # known. The non_aa_mobilised amount is not co-financing: kept out, labelled on its own.
    cof = pre[pre["kind"] == "cofinancing"].copy()
    # ... and NOW, by co-financer: each framework's figure now (cofinancing_now), which both
    # charts count — the by-year chart as its current year, so the two agree
    gho_cy = set(d["gho"].loc[d["gho"]["in_gho"] & (d["gho"]["year"] == cy), "country_iso3"])
    cof_now = cofinancing_now(d, cof, cy)
    cof_now["k"] = pair_key(cof_now)
    cof_now["hz"] = cof_now["hazard"].map(haz)
    cof_now["region"] = [region_of.get((c, h)) or "?" for c, h in zip(cof_now["country_iso3"], cof_now["hazard"])]
    cof_now["g"] = [layer(c, h, v) for c, h, v in zip(cof_now["country_iso3"], cof_now["hazard"], cof_now["version"])]
    cof_now["in_gho"] = cof_now["country_iso3"].isin(gho_cy)
    d["_cof_now"] = cof_now           # the partner profile's co-financing, by co-financer (page_partner)
    cname = dict(zip(cur["country_iso3"], cur["country_name"]))
    nonaa = pre[pre["kind"] == "non_aa_mobilised"]
    nonaa_html = ("" if not len(nonaa) else
                  TB("Not in this chart — <b>emergency funds mobilised on the forecast, outside the "
                     "anticipatory action framework</b>:") + " " + "; ".join(
                      f"{T(str(cname.get(r.country_iso3) or r.country_iso3))} "
                      f"{T(str(r.hazard))} {int(r.year)}, ${r.amount_usd / 1e6:,.1f}M"
                      for r in nonaa.itertuples()) + ".")

    # the framework picker (2026-10-06, a colleague could not total the pre-arranged money of a
    # sub-regional set of frameworks): every framework with a status on this page — current
    # and retired; a pipeline pair is not a framework yet and carries no figure here — and,
    # after them, the countries whose AA money belongs to no listed framework (ad hoc
    # allocations), so that every row of money on the page can be ticked in or out
    def country_name(c):
        return country_en(c, cname)
    listed = cur[cur["lifecycle"].isin(live_lc + ("retired",))]
    # g2: the retired layer too, for a pair hosting a replaced framework (its line ticks both)
    fw_list = [{"k": f"{r.country_iso3}|{r.hazard}", "name": country_name(r.country_iso3),
                "hazard": hazard_word(r.hazard), "hz": haz(r.hazard),
                "region": r.region if isinstance(r.region, str) else "?", "lc": r.lifecycle,
                "g": layer(r.country_iso3, r.hazard),
                "g2": "r" if (r.country_iso3, r.hazard) in old_pairs and r.lifecycle != "retired" else None}
               for r in listed.itertuples()]
    fw_list.sort(key=lambda f: (f["region"], f["name"], f["hazard"]))
    money_c = (set(pre["country_iso3"]) | set(act["country_iso3"])) - set(listed["country_iso3"])
    fw_list += [{"k": f"{c}|*", "name": country_name(c), "hazard": None, "hz": None,
                 "region": None, "lc": None, "g": None, "g2": None} for c in sorted(money_c, key=country_name)]

    # the two-activation sentence: on the page always (so its translations are checked on every
    # build), shown by the script when a framework is counted twice (.twoOnly)
    two_how = f"<span class='twoOnly' style='display:none'> {TB(TWO_ACT_HOW)}</span>"

    def how(body, title="How this is counted", two=False):
        """A per-chart method note, collapsed under the chart (both in every language)."""
        return (f"<details class='note'><summary style='cursor:pointer'>{T(title)}</summary>{TB(body)}"
                f"{two_how if two else ''}</details>")

    # the insurance portfolio (D198): the annex's cover per framework and, beside it, the CERF
    # money released on the framework's activations in the period, each activation a loss
    # statement. A page of its own, a sub-tab of Financing (D264; it was the last section of this
    # page): a fixed list of frameworks, which no filter applies to.
    import insurance
    ins = insurance.monitor(d["activation"])
    ins_rel, ins_n = sum(r["released"] for r in ins), sum(r["n"] for r in ins)
    ins_cover = sum(r["cover"] for r in ins)
    n_ins_c = len({r["iso3"] for r in ins})
    n_uni = sum(r["unicef"] for r in ins)
    n_uni_c = len({r["iso3"] for r in ins if r["unicef"]})

    def ins_row(r):
        share = r["released"] / r["cover"] if r["cover"] else 0
        bar = (f"<span class='ins-m' aria-hidden='true'><span style='width:{min(share, 1) * 100:.1f}%'></span></span>")
        uni = (f"<span {ATTR('title', 'also in UNICEF policy')}>✓</span>" if r["unicef"] else "–")
        return (f"<tr><td>{T(country_name(r['iso3']))}</td>"
                f"<td>{T(insurance.HAZARD_WORD.get(r['hazard']) or hazard_word(r['hazard']))}{'*' if r['twice'] else ''}</td>"
                f"<td class='n'>{r['cover'] / 1e6:,.1f}</td><td class='c'>{uni}</td>"
                f"<td class='n'>{r['n']}</td><td class='n'>${r['released'] / 1e6:,.1f}M</td>"
                f"<td class='n'>{share * 100:.0f}% {bar}</td></tr>")
    since = insurance.START_TEXT
    ins_html = f"""
<style>
.ins th.n, .ins td.n {{ text-align:right; white-space:nowrap; }} .ins th.c, .ins td.c {{ text-align:center; }}
.ins tfoot td {{ font-weight:600; background:#FFFFFF; }} .ins tfoot tr + tr td {{ font-weight:400; }}
.ins-m {{ display:inline-block; width:56px; height:6px; background:#E3EDF6; border-radius:3px; vertical-align:middle; margin-left:4px; }}
.ins-m span {{ display:block; height:100%; background:#0077B8; border-radius:3px; }}
</style>
<div class='card'>{TB("The anticipatory action frameworks covered by the insurance, " + insurance.PERIOD_TEXT + ", and the CERF money released on their activations since the period began. The <b>loss statement</b> is CERF's notification that a framework is triggered: each activation counted here is one.")}</div>
<div class='tiles'>
 <div class='tile'><div class='v'>${ins_cover / 1e6:,.1f}M</div><div class='l'>{TF("cover limit per season — OCHA policy: {c} countries, {n} frameworks", c=n_ins_c, n=len(ins))}</div></div>
 <div class='tile'><div class='v'>{ins_n}</div><div class='l'>{T("loss statements since " + since + " — activations of a covered framework")}</div></div>
 <div class='tile'><div class='v'>${ins_rel / 1e6:,.1f}M</div><div class='l'>{T("CERF released on those activations since " + since)}</div></div>
 <div class='tile'><div class='v'>{n_uni}</div><div class='l'>{TF("frameworks also in UNICEF policy, in {c} countries", c=n_uni_c)}</div></div>
</div>
{"" if ins_n else f"<p class='note' style='margin:-4px 0 6px;font-size:12px;color:#4D4D4D'>{T('No covered framework has been activated since ' + since + '.')}</p>"}
<div class='panel ins'><h3>{T("Anticipatory action frameworks covered by the insurance")}</h3>
<div class='xscroll'><table class='data'><thead><tr><th>{T("Country")}</th><th>{T("Hazard")}</th>
<th class='n'>{T("Cover limit (US$ million, per season)")}</th><th class='c'>{T("UNICEF")}</th>
<th class='n'>{T("Activations since " + since)}</th><th class='n'>{T("CERF released since " + since)}</th>
<th class='n'>{T("Released, share of the cover limit")}</th></tr></thead>
<tbody>{"".join(ins_row(r) for r in ins)}</tbody>
<tfoot><tr><td colspan='2'>{TF("OCHA policy: {c} countries, {n} frameworks", c=n_ins_c, n=len(ins))}</td>
<td class='n'>{ins_cover / 1e6:,.1f}</td><td></td><td class='n'>{ins_n}</td><td class='n'>${ins_rel / 1e6:,.1f}M</td><td></td></tr>
<tr><td colspan='7'>{TF("UNICEF policy: {c} countries, {n} frameworks", c=n_uni_c, n=n_uni)}</td></tr></tfoot></table></div>
<p class='note' style='font-size:12px;color:#4D4D4D'>{T("* Framework can activate up to twice per season. The cover limit shown is the maximum across both activations.")}</p>
{how("Released: the CERF money of each covered framework's activations dated from " + insurance.PERIOD_TEXT + ", net of any refund, as on the Financing page; an amount entered before CERF's records show the allocation is included. An activation known only to the month counts when that month is in the period. Only CERF money is counted, not the Country and Regional Funds'. The cover limit applies to each season, while the released column adds up the whole period, which can span more than one season of a framework. The frameworks and cover limits are those of the insurance annex, copied on " + insurance.UPDATED + ".")}
</div>"""

    fund_sel = (f"<label>{T('Fund')} <select id='fFund'>{OPT('', 'CERF and Country and Regional Funds')}"
                f"{OPT('cerf', 'CERF')}{OPT('pooled', 'Country and Regional Funds')}</select></label>")
    panels = f"""
<div class='fbar hi'>
 <span class='fbar-t'>{T("Filter every figure on this page:")}</span>
 <span style='display:inline-flex;gap:10px;align-items:center;padding-right:10px;border-right:1px solid #64BDEA'>
  <label {ATTR("title", "frameworks active, being updated or in development: their money in every year")}><input type='checkbox' id='fCur' checked> {T("Current frameworks")}</label>
  <label {ATTR("title", "frameworks since retired: adds them to the framework count; their money (pre-arranged in the years they were live, and released) counts with current frameworks too")}><input type='checkbox' id='fRet'> {T("Retired")}</label>
  <label {ATTR("title", "AA money allocated without a framework: released, or pre-arranged and not yet released")}><input type='checkbox' id='fAdh'> {T("Non-framework allocations")}</label></span>
 <details class='fwpick' id='fwPick'><summary id='fwLab' {ATTR("title", "the full list of frameworks: tick the ones to count")}>{T("Frameworks: all ▾")}</summary>
  <div class='fwpanel'>
   <div class='fwhead'><input type='search' id='fwQ' {ATTR("placeholder", "find a country, hazard, region or status…")} {ATTR("aria-label", "find frameworks in the list")}>
    <button type='button' id='fwAll'>{T("tick all")}</button><button type='button' id='fwNone'>{T("untick all")}</button></div>
   <div class='fwlist' id='fwRows'></div>
   <div class='fwsum' id='fwSum'></div>
  </div></details>
 {fund_sel}
 <label>{T("Hazard")} <select id='fHaz'>{OPT("", "all")}</select></label>
 <label>{T("Region")} <select id='fReg'>{OPT("", "all")}</select></label>
 <label>{T("GHO")} <select id='fGho'>{OPT("", "all")}{OPT("1", "GHO contexts only")}</select></label>
 <label {ATTR("title", "released money only: pre-arranged money is a stock, in place on a date, so it never accumulates")}><input type='checkbox' id='fCum'> {T("cumulative (released)")}</label>
 <button type='button' id='fReset' class='freset' {ATTR("title", "put every filter in this bar back to how the page opens: current frameworks only, both funds, every hazard, region and framework")}>{T("Reset all filters")}</button>
</div>
<div class='tiles'>
 <div class='tile'><div class='v' id='tFw'>{n_active + n_upd + n_dev}</div><div class='l' id='tFwl'>{TF("frameworks — {a} active · {u} being updated · {d} in development", a=n_active, u=n_upd, d=n_dev)}</div></div>
 <div class='tile'><div class='v' id='tPre'>${(now_cerf + now_cbpf)/1e6:,.0f}M</div><div class='l' id='tPrel'>{TF("pre-arranged now — CERF {c} · Country and Regional Funds {p}", c=f"${now_cerf/1e6:,.0f}M", p=f"${now_cbpf/1e6:,.0f}M")}</div></div>
 <div class='tile'><div class='v' id='tRel'>${total_rel/1e6:,.0f}M</div><div class='l' id='tRell'>{TF("AA released {years} — framework activations, CERF and Country and Regional Funds", years=rel_years)}</div></div>
 <div class='tile'><div class='v' id='tCov'>{covered/1e6:,.1f}M</div><div class='l' id='tCovl'>{TF("people covered now — current frameworks, latest figure each ({n} of {m} have one) · not people reached", n=n_cov, m=n_live)}</div></div>
</div>
<p class='fwnote' id='fwNote' style='display:none'></p>
<p class='note' style='margin:-4px 0 6px;font-size:12px;color:#4D4D4D'>{TF("* {y} is indicative: the figures update daily until the year closes.", y=cy)}</p>
<p class='note' id='twoNote' style='display:none;margin:-4px 0 6px;font-size:12px;color:#4D4D4D'>{TB(TWO_ACT_NOTE)}</p>
{gaps_html}
<details class='note' style='margin:0 0 14px;font-size:12px;color:#4D4D4D'><summary style='cursor:pointer;font-size:12.5px'>{T("How these figures are counted")}</summary>
<p>{TB(FUND_NOTE_0)} {TB(FUND_NOTE_REPLACED)}</p>
<p>{TB(FUND_NOTE_1)}</p>
<p>{TB(FUND_NOTE_PRE_A)}{stale_html}{two_how} {TB(FUND_NOTE_PRE_B)}</p>
<p>{TB(FUND_NOTE_3)}</p>
<p>{TB(FUND_NOTE_4)}</p>
<p>{TB("The terms used on this page are defined on the <a href='definitions.html'>Definitions</a> page.")}</p>
</details>
<h2>{T("Where the money flows")}</h2>
<p class='fwnote' id='fwFlowNote' style='display:none'>{T("This chart shows every framework of the layers above: it does not follow the framework selection (nor the hazard and region filters).")}</p>
{_flow_panel(donors_on=True, extra=two_how, opens="p")}
<h2>{T("Pre-arranged financing")}</h2>
<p class='meta'>{T("The money in place ahead of activations: a stock, never added over years and never added to the money released.")}</p>
<div class='grid grid3'>
 <div class='panel'><h3>{T("Pre-arranged funding in place each year, by fund")}</h3><canvas id='c1' height='250'></canvas>
   {how("A stock: what was committed in each year (a framework counts for a year if it was valid at any time in it), so the bars are not added up (the cumulative switch applies to released money only). CERF: the framework envelopes per year (sheets, framework pages, entries; 'all'-totals excluded where the fund split exists); the current year is pre-arranged now. Country and Regional Funds: AA-tagged allocations in the OneGMS mirror, in the year allocated. Co-financing is shown separately. A framework since retired counts in the years it was in place, whatever its status today. With the non-framework layer on: also the money a fund has pre-arranged outside a framework and not yet released, from the year it was arranged.", two=True)}</div>
 <div class='panel'><h3>{T("Pre-arranged now, by hazard")}</h3><canvas id='c3' height='250'></canvas>
   {how("Latest envelope of every framework that is active, being updated or in development.", two=True)}</div>
 <div class='panel'><h3>{T("Pre-arranged now, by region")}</h3><canvas id='c4' height='250'></canvas>
   {how("The same envelopes as by hazard, by the framework's region.", two=True)}</div>
</div>
<div class='grid' style='margin-top:16px'>
 <div class='panel'><h3>{T("Pre-arranged by agency")}</h3><canvas id='c7' height='380'></canvas>
   {how("Envelope shares per implementing agency: the agency lines of the budget of each current framework's latest version, as its framework document states them (top 18). Money with no agency split recorded (most Country and Regional Fund envelopes) is not in this chart. Follows the current-frameworks layer (retired frameworks have no pre-arranged money now), the fund switch and the hazard and region filters; the GHO filter does not apply.", two=True)}</div>
 <div class='panel'><h3>{T("Pre-arranged by sector")}</h3><canvas id='c8' height='380'></canvas>
   {how("Sector lines of the same budgets; a line with an agency but no sector is not shown here. Money with no sector split recorded (most Country and Regional Fund envelopes) is not in this chart. Follows the same toggles as by agency.", two=True)}</div>
</div>
<h2>{T("Released financing")}</h2>
<p class='meta'>{T("The money activations drew: a flow, so the years add up. The charts by hazard, region, agency and sector add up every year shown in the chart by year.")}</p>
<div class='grid grid3'>
 <div class='panel'><h3>{T("AA released by year, by fund")}</h3><canvas id='c2' height='250'></canvas>
   {how("Allocations drawn by a framework activation, all pooled funds — plus the non-framework AA allocations when that layer is on. A country or regional fund allocation moves here only once an activation is recorded against it.")}</div>
 <div class='panel'><h3>{T("AA released by hazard, all years")}</h3><canvas id='c11' height='250'></canvas>
   {how("The money of the chart by year, all its years added together, by the hazard of the framework that activated (or of the non-framework allocation). Follows every filter of the page; the cumulative switch does not change it.")}</div>
 <div class='panel'><h3>{T("AA released by region, all years")}</h3><canvas id='c12' height='250'></canvas>
   {how("The same money as by hazard, by the region of the framework's country.")}</div>
</div>
<div class='grid' style='margin-top:16px'>
 <div class='panel'><h3>{T("AA released by agency, all years")}</h3><canvas id='c13' height='380'></canvas>
   {how("The same money by the agency or organisation it went to, as the money-flow chart shows it. CERF: the funded projects of the allocation each release drew on, each project an agency's; where none of an allocation's projects is on record, the agencies of the country's AA projects that year, else of the region's. Country and Regional Funds: the organisations the projects of the allocation were granted to, else the fund's AA projects that year. A UN agency is one bar whichever fund paid it. <i>not recorded</i>: no project on record. At most 18 bars: the organisations that received the most, then the others added together in one bar, then <i>not recorded</i>, so the bars add up to the same total as the chart by year. Follows every filter of the page.")}</div>
 <div class='panel'><h3>{T("AA released by sector, all years")}</h3><canvas id='c14' height='380'></canvas>
   {how("The same money by sector: each allocation's money in the proportions of its projects' sectors (CERF) or clusters (Country and Regional Funds), under the sector names of the chart of pre-arranged money by sector. <i>not recorded</i>: a release with no allocation recorded, or none of whose projects has a sector or cluster on record. At most 18 bars, as in the chart by agency. Follows every filter of the page.")}</div>
</div>
<h2>{T("Co-financing")}</h2>
<p class='meta'>{T("Money from outside CERF and the Country and Regional Funds — agencies' own funds, donors, governments — pre-arranged for the frameworks. Not in the charts above, which follow the OCHA-managed funds.")}</p>
<div class='grid'>
 <div class='panel'><h3>{T("Co-financing pre-arranged, by year")}</h3><canvas id='cofYear' height='260'></canvas><p class='empty' id='cofYearX' style='display:none'></p>
   {f"<div class='note'>{nonaa_html}</div>" if nonaa_html else ""}
   {how(COF_YEAR_HOW)}</div>
 <div class='panel'><h3>{T("Co-financing pre-arranged now, by co-financer")}</h3><div id='cofWhoBox' style='position:relative;height:300px'><canvas id='cofWho' style='max-height:none'></canvas></div><p class='empty' id='cofWhoX' style='display:none'></p>
   {how(COF_WHO_HOW)}</div>
</div>
<h2>{T("UN agencies and partners")}</h2>
<p class='meta'>{T("Part of the AA money released is spent by UN agencies directly, in large part on procurement, and part is passed to implementing partners. The agencies CERF funds sub-grant it; the Country and Regional Funds grant it to the implementing organisations directly.")}</p>
<div class='untg' id='unBar' role='group' {ATTR("aria-label", "Funds counted in this section")}><span>{T("Funds counted in this section:")}</span>
 <label><input type='checkbox' id='unC' checked> CERF</label>
 <label><input type='checkbox' id='unP' checked> {T("Country and Regional Funds")}</label></div>
<p class='empty' id='unNone' style='display:none'>{T("Tick at least one fund to see who the money went to.")}</p>
<div id='unBox'>
<div class='tiles'>
 <div class='tile'><div class='v' id='uS'>–</div><div class='l' id='uSl'></div></div>
 <div class='tile'><div class='v' id='uL'>–</div><div class='l'>{T("localisation share — of all the money passed to partners (partners not yet typed included), the part to local / national actors (NNGO, government, Red Cross / Red Crescent)")}</div></div>
 <div class='tile'><div class='v' id='uT'>–</div><div class='l' id='uTl'></div></div>
</div>
<div class='grid'>
 <div class='panel'><h3 id='c9t'></h3><canvas id='c9' height='280'></canvas>
   <div id='unCerfHow'>{how("The CERF money in each bar is the money CERF released that year: the same figure as the CERF bar of <i>AA released by year, by fund</i> and the map's CERF figure for the same layers and year. It follows the same filters. Each CERF allocation's money is split by the share its agencies passed on to partners: the sub-grants CERF's records report for the allocation, divided by the allocation's project budgets (at most all of it). Project budgets can be larger than the money released, so only the share carries over. A sub-grant counts in the year the allocation's money is counted, whatever year its record carries. The rest is direct UN spend, which includes sub-grants not reported yet, so recent years show more direct spend. <i>Split not known</i>: money whose CERF allocation is not recorded, or has no project budgets; it is left out of the share sub-granted. Partner groups from the sub-grant partner type; 'other' includes partners not yet typed. 2023 looks low because the only framework activations that year were DRC cholera ($1.5M): the CERF early-action allocations reported to the Anticipation Hub for 2023 are not counted as anticipatory action here, following the definition the Grand Bargain adopted at the end of 2024.", title="How CERF's money is counted")}</div>
   <div id='unPoolHow'>{how(UN_POOL_HOW, title="How the Country and Regional Funds are counted")}</div></div>
 <div class='panel'><h3 id='c10t'></h3><canvas id='c10' height='280'></canvas>
   {how("Each bar is the part of one year's AA money released that went to partners, the partner part of the chart on the left (100%): to local and national actors (national / local NGOs, government, national Red Cross / Red Crescent societies), to international NGOs, and to partners not yet typed in the reports. The label is the local and national share; the recent years fill in as partners are typed. Follows the same filters as the chart on the left.")}</div>
</div>
</div>"""
    page(INSURANCE_PAGE, "Insurance portfolio", f"{ins_html}<style>{DASH_CSS}</style>")

    # pre-arranged now outside a framework: on the non-framework layer, after the framework figures
    # above were taken (the tiles as the page opens, the envelope notes)
    if len(pa_now):
        vf = pd.concat([vf, pa_now.assign(total_usd=pa_now["amount_usd"], ft=pa_now["fund_code"].map(_ft), x=1)
                        [["k", "country_iso3", "hz", "region", "ft", "total_usd", "g", "x"]]], ignore_index=True)
    data = {
        "pre": json.loads(_records(pre, ["k", "country_iso3", "hz", "region", "year",
                                         "kind", "fund_code", "amount_usd",
                                         "in_gho", "g"])),
        "act": json.loads(_records(act, ["k", "country_iso3", "hz", "region", "year",
                                         "fund_code", "amount_usd", "event_type",
                                         "in_gho", "g", "allocation_code"])),
        "ver": json.loads(_records(ver.rename(columns={"kb_status": "status"}),
                                    ["k", "year", "status", "hz", "region", "g", "funds"])),
        "now": json.loads(_records(vf, ["k", "country_iso3", "hz", "region", "ft", "total_usd", "g", "x"])),
        "fw": json.loads(_records(fw, ["k", "hz", "region", "lifecycle", "technical_support", "g", "funds"])),
        "cov": json.loads(_records(cov, ["k", "hz", "region", "people_covered", "g", "funds"])),
        "split": json.loads(_records(pr, ["k", "hz", "region", "agency", "sector", "ft",
                                          "amount_usd", "g"])),
        "relAg": rel_ag, "secSplit": sec_split,
        "cof": json.loads(_records(cof, ["k", "hz", "region", "year", "in_gho", "g", "amount_usd"])),
        "cofNow": json.loads(_records(cof_now, ["k", "hz", "region", "g", "in_gho", "who", "amount_usd", "detail"])),
        "fwList": fw_list,
        "unSplit": un_split,
        # the money flows without the current year (D167): not drawn, and not in the page either
        # (D245: its figures are sensitive; the admin page has them)
        "flow": [r for r in flow_rows if int(r["y"]) != cy],
        "flowYears": {m: [y for y in ys if int(y) != cy] for m, ys in flow_years.items()},
        "flowDefault": flow_default,
        "fundNames": fund_names, "cy": cy,
    }
    js = FLOW_JS + """
// two fund groups on this page's charts: CERF, and the Country and Regional Funds together, as
// the fund switch, the tiles and the notes name them (2026-10-28 owner comment: the agency chart
// said 'Country funds' and 'Regional funds'). The money-flow chart keeps each fund apart.
const FG = [['cerf','CERF',FUND_COLORS.cerf], ['pooled','Country and Regional Funds',FUND_COLORS.cbpf]];
const fgOf = ft => ft==='cerf' ? 'cerf' : 'pooled';
// the current year as of the build: its figures update daily until it closes, so it is labelled
// '2026*' (indicative; the footnote under the tiles) on every chart axis, selector and tile
const CY = D.cy, yLab = y => +y===CY ? y+'*' : String(y);
// whole millions, with one decimal under $100M so a regional total isn't rounded away
// (LAC released $22.5M, shown as $23M before 2026-10-16)
const M0 = v => { const m = v/1e6, r = Math.abs(m) < 100 ? Math.round(m*10)/10 : Math.round(m);
  return '$'+r.toLocaleString('en-US', {maximumFractionDigits: 1})+'M'; };
// the toggles: layers as on the map (g: c current framework, r retired, a ad hoc) and the fund
function sel(){ return {hz:fHaz.value, rg:fReg.value, gho:fGho.value, cum:fCum.checked,
  cur:fCur.checked, ret:fRet.checked, adh:fAdh.checked, fund:fFund.value,
  fws:fwSel, fwC:fwSel && new Set([...fwSel].map(cOf))}; }
const layerOK = (g, s) => g==='a' ? s.adh : g==='r' ? s.ret : s.cur;
// Money stays counted (owner, 2026-10-30: "the retired frameworks disbursed funding should STILL
// show up in the total disbursed to date"; "if the money was prearranged, it was prearranged,
// regardless of whether the framework has since been retired"): a retired framework's money —
// released, and pre-arranged in the years it was in place — counts while either framework layer
// is ticked (the map's flowActs(); the map's past years already count a framework by its status
// then). The framework counts and the figures of today (pre-arranged now, people covered, the
// agency split) keep layerOK: a retired framework has none of those now.
const relOK = (g, s) => g==='a' ? s.adh : g==='r' ? (s.ret || s.cur) : s.cur;
// ---- the framework picker: any subset of frameworks, for every tile and chart that follows the
// hazard and region filters. D.fwList: the frameworks (lc: lifecycle), then the countries whose AA
// money belongs to no framework (lc null, k 'ISO3|*'). fwSel: null = every line ticked (no
// filter), else the ticked keys; kept in the page address (#fw=ISO3.hazard,…) so a subset can be
// bookmarked.
const FWL = D.fwList, FWBY = Object.fromEntries(FWL.map(f=>[f.k, f]));
const FWK = new Set(FWL.filter(f=>f.lc).map(f=>f.k)), N_FW = FWK.size;
const cOf = k => k.slice(0, k.indexOf('|'));
let fwSel = null;
// frameworks whose pre-arranged money counts N activations (x: activations_per_year):
// marked * wherever their figure is (the picker, the tile; the note under the tiles)
const TWO = new Set(D.now.filter(r=>r.x>1).map(r=>r.k));
const twoName = k => { const f = FWBY[k]; return f ? tr8(f.name) + (f.hazard ? ' ' + tr8(f.hazard) : '') : k; };
if(TWO.size) document.querySelectorAll('.twoOnly').forEach(el=>{ el.style.display = ''; });
// framework money follows its framework's tick; money that belongs to no listed framework (an ad
// hoc allocation, a country-level pooled fund allocation, a pipeline pair) follows its country:
// kept while any line of that country is ticked
const fwOK = (r, s) => !s.fws || (r.g!=='a' && FWK.has(r.k) ? s.fws.has(r.k) : s.fwC.has(cOf(r.k)));
const escH = t => String(t).replace(/[&<>"']/g, c=>'&#'+c.charCodeAt(0)+';');
const M2 = v => '$'+(v/1e6).toFixed(2)+'M';
const LCL0 = {active:'active', updating:'being updated', development:'in development', retired:'retired'};
const LCL = new Proxy(LCL0, {get:(o, k)=>o[k] && tr8(o[k])});   // the statuses, in the page's language
const fwLines = () => [...fwRows.querySelectorAll('label.fw')];
const fwOn = l => l.querySelector('input').checked, fwShown = l => l.style.display!=='none';
function fwBuild(){
  const groups = [...new Set(FWL.filter(f=>f.lc).map(f=>f.region))].map(g=>[g, FWL.filter(f=>f.lc && f.region===g)]);
  const rest = FWL.filter(f=>!f.lc);
  if(rest.length) groups.push(['Non-framework allocations in countries with no framework in place', rest]);
  // the search reads the English and the shown language alike (data-t)
  const words = f => [f.name, tr8(f.name), f.hazard||'non-framework', tr8(f.hazard||'non-framework'), f.region||'', tr8(f.region||''),
                      LCL0[f.lc]||'no framework', LCL[f.lc]||tr8('no framework')].join(' ').toLowerCase();
  fwRows.innerHTML = `<div class='cap'>${tr8('pre-arranged now (in place today)')}</div>` + groups.map(([g, rows], i)=>
    `<label class='grp' data-g='${i}'><input type='checkbox' checked><span class='nm'>${escH(tr8(g))}</span><span class='amt'></span></label>`
    + rows.map(f=>`<label class='fw' data-g='${i}' data-k="${escH(f.k)}" data-t="${escH(words(f))}">`
      + `<input type='checkbox' checked><span class='nm'>${escH(tr8(f.name))}${f.hazard ? ' — '+escH(tr8(f.hazard)) : ''}</span>`
      + `<span class='st'>${f.lc ? LCL[f.lc] : tr8('non-framework allocations only')}</span><span class='amt'></span></label>`).join('')).join('');
}
function fwToDom(){ fwLines().forEach(l=>{ l.querySelector('input').checked = !fwSel || fwSel.has(l.dataset.k); }); }
function fwCommit(){ const on = fwLines().filter(fwOn).map(l=>l.dataset.k);
  fwSel = on.length===FWL.length ? null : new Set(on);
  history.replaceState(null, '', fwSel ? '#fw=' + on.map(k=>encodeURIComponent(k.replace('|','.'))).join(',') : location.pathname + location.search);
  draw(); }
function fwFromHash(){ const m = /[#&]fw=([^&]*)/.exec(location.hash); if(!m) return null;
  const on = new Set();
  m[1].split(',').forEach(x=>{ let k = ''; try { k = decodeURIComponent(x).replace('.','|'); } catch(e){}
    if(Object.hasOwn(FWBY, k)) on.add(k); });
  return on.size===FWL.length ? null : on; }
// the list follows the page: each line's pre-arranged money now (the fund switch applies), lines
// the layers or the hazard / region filter leave out dimmed, and the total — the tile's figure
function fwPaint(s, N){
  // a framework's line is its framework's money: money pre-arranged outside a framework on the same
  // country and hazard (the non-framework layer's rows) is no part of it
  const amt = groupSum(D.now.filter(r=>ftOK(r.ft, s) && r.g!=='a'), r=>r.k, r=>r.total_usd);
  const inView = f => f.lc ? (!s.hz||f.hz===s.hz) && (!s.rg||f.region===s.rg) && ((f.g==='r' ? relOK : layerOK)(f.g, s) || (!!f.g2 && relOK(f.g2, s))) : !s.rg && s.adh;
  const ticked = f => !s.fws || s.fws.has(f.k), gsum = {};
  fwLines().forEach(l=>{ const f = FWBY[l.dataset.k], a = amt[f.k], v = inView(f);
    l.classList.toggle('off', !v); l.title = v ? '' : tr8('left out by the layers or the hazard / region filter');
    l.querySelector('.amt').textContent = !f.lc ? '' : f.lc==='retired' ? '–' : a ? M2(a) + (TWO.has(f.k) ? '*' : '') : tr8('no envelope');
    if(v && s.cur && ticked(f) && a) gsum[l.dataset.g] = (gsum[l.dataset.g]||0) + a; });
  fwRows.querySelectorAll('label.grp').forEach(gl=>{ const rows = fwLines().filter(l=>l.dataset.g===gl.dataset.g);
    const n = rows.filter(fwOn).length, b = gl.querySelector('input');
    b.checked = n===rows.length; b.indeterminate = n>0 && n<rows.length;
    gl.querySelector('.amt').textContent = gsum[gl.dataset.g] ? M2(gsum[gl.dataset.g]) : ''; });
  const fws = FWL.filter(f=>f.lc), rest = FWL.filter(f=>!f.lc), nOn = fws.filter(ticked).length, xOn = rest.filter(ticked).length;
  const count = tr8('{0} of {1} frameworks ticked', nOn, N_FW) + (xOn<rest.length ? ' · ' + tr8('{0} of {1} countries with non-framework allocations only', xOn, rest.length) : '');
  // the frameworks' money, as the lines above add up; what is pre-arranged outside a framework
  // (the non-framework layer on) is named after it, as on the tile
  const NF = N.filter(r=>r.g!=='a'), na = sumOf(N.filter(r=>r.g==='a'), r=>r.total_usd);
  const tot = sumOf(NF, r=>r.total_usd), nc = sumOf(NF.filter(r=>r.ft==='cerf'), r=>r.total_usd);
  const naTxt = na ? ' · ' + tr8('{0} pre-arranged outside a framework, not yet released', M2(na)) : '';
  fwSum.innerHTML = `<b>${count}</b> · ` + (!s.cur ? tr8('pre-arranged now: tick <i>Current frameworks</i> in the bar') + naTxt
    : tr8('pre-arranged now <b>{0}</b>', M2(tot)) + (s.fund==='cerf' ? tr8(', CERF only') : s.fund==='pooled' ? tr8(', Country and Regional Funds only')
        : tr8(' (CERF {0} · Country and Regional Funds {1})', M2(nc), M2(tot-nc))) + (s.hz||s.rg ? tr8(', within the hazard / region filter') : '') + naTxt);
  fwLab.textContent = s.fws ? tr8('Frameworks: {0} of {1} ▾', nOn, N_FW) : tr8('Frameworks: all ▾');
  fwPick.classList.toggle('on', !!s.fws);
  fwNote.style.display = fwFlowNote.style.display = s.fws ? '' : 'none';
  if(s.fws){ const nm = f => tr8(f.name) + (f.hazard ? ' '+tr8(f.hazard) : ' ' + tr8('(non-framework)'));
    const inn = FWL.filter(ticked).map(nm), out = FWL.filter(f=>!ticked(f)).map(nm);
    const list = a => escH(a.slice(0,14).join(', ')) + (a.length>14 ? ' ' + tr8('and {0} more', a.length-14) : '');
    fwNote.innerHTML = `<b>${count}</b> — ` + (!inn.length ? tr8('nothing is counted')
      : out.length < inn.length ? tr8('everything but {0}', list(out)) : list(inn))
      + '. ' + tr8('The tiles and the charts count only these.') + ` <button type='button'>${tr8('show all frameworks')}</button>`; }
}
const ftOK = (ft, s) => !s.fund || (s.fund==='cerf') === (ft==='cerf');
const fundOK = (fc, s) => ftOK(fundType(fc), s);
const pairFundOK = (funds, s) => !s.fund || (funds||'').includes(s.fund==='cerf' ? 'c' : 'p');
const sumOf = (rows, f) => rows.reduce((t,r)=>t+(f(r)||0), 0);
function stackedBy(id, rows, keyFn, valFn, opts){
  const keys = opts && opts.keys ? opts.keys : uniqSorted(rows, keyFn);
  return mkChart(id,'bar',keys,FG.map(([g,lab,col])=>({label:lab, backgroundColor:col,
    data:keys.map(k=>groupSum(rows.filter(r=>fgOf(r.ft)===g&&keyFn(r)===k),()=>0,valFn)[0]||0)})).filter(d=>d.data.some(v=>v)),
    {stacked:true, totals:true, ...(opts||{})});
}
// the money charts of the pre-arranged and released sections (D268), all horizontal bar charts
// (mkChart's extra), with room on the right for the total at a bar's end. tidy: the value axis's
// figures never slant (fewer of them instead), and a name longer than the chart's width allows is
// shortened (the tooltip gives it whole). The first draw's animation is stopped before the
// update, or the bars would end where the first layout put them
const HZ = {indexAxis:'y', layout:{padding:{right:44}}};
function tidy(ch){
  if(!ch || !ch.options.scales || !ch.options.scales.y || !ch.options.scales.x) return ch;
  ch.options.scales.x.ticks.maxRotation = 0;
  ch.options.scales.y.ticks.callback = function(v){ const l = this.getLabelForValue(v);
    const n = Math.max(10, Math.floor((this.chart.width - 44)/14));   // the names take at most half the width
    return typeof l==='string' && l.length>n ? l.slice(0, n-1)+'…' : l; };
  ch.stop(); ch.update(); return ch; }
const regOf = r => !r.region || r.region==='?' ? 'not recorded' : r.region;
// a grantee recorded by its type only (name null): one bar per type
const UNNAMED = {ingo:()=>tr8('international NGOs, names not given'), nngo:()=>tr8('national NGOs, names not given'),
  un:()=>tr8('UN agencies, names not given'), rc:()=>tr8('Red Cross / Red Crescent, names not given'),
  oth:()=>tr8('other organisations, names not given')};
const orgOf = r => r.name ?? (UNNAMED[r.cat] || UNNAMED.oth)();
// released by agency and by sector (D268): the keys with the most money, then the rest in one bar
// ('other …', with how many it holds) and 'not recorded' last, at most n bars, so the bars add
// up to the chart by year
function topRest(rows, keyFn, valFn, n, other){
  const NR = 'not recorded', g = groupSum(rows, keyFn, valFn);
  const named = Object.keys(g).filter(k=>k!==NR && g[k]).sort((a,b)=>g[b]-g[a]);
  const room = n - (g[NR]>0 ? 1 : 0);
  const top = new Set(named.length > room ? named.slice(0, room-1) : named);
  const oth = other(named.length - top.size);
  return {keys:[...top].concat(top.size < named.length ? [oth] : [], g[NR]>0 ? [NR] : []),
          keyOf:r=>{ const k = keyFn(r); return k===NR || top.has(k) ? k : oth; }};
}
function topKeys(rows, keyFn, valFn, n){ const g = groupSum(rows.filter(r=>keyFn(r)!=null), keyFn, valFn);
  return Object.keys(g).sort((a,b)=>g[b]-g[a]).slice(0,n); }
function tiles(s, geo, A, N){
  if(s.fws && !s.fws.size){
    [[tFw,tFwl,'frameworks'],[tPre,tPrel,'pre-arranged now'],[tRel,tRell,'AA released'],[tCov,tCovl,'people covered now']].forEach(([v,l,w])=>{
      v.textContent = '–'; l.textContent = tr8('{0}: nothing ticked — tick at least one line in Frameworks', tr8(w)); });
    twoNote.style.display = 'none';
    return; }
  const selTxt = s.fws ? tr8(' · ticked frameworks only') : '';
  const fundTxt = s.fund==='cerf' ? tr8(' with CERF money') : s.fund==='pooled' ? tr8(' with Country and Regional Fund money') : '';
  const F = D.fw.filter(r=>geo(r) && layerOK(r.g,s) && pairFundOK(r.funds,s));
  // the fat number is every current framework, the line below breaks it down (2026-10-16
  // review); technical-support-only pairs are not counted here (the map still shows them)
  const n = lc => F.filter(r=>r.lifecycle===lc).length;
  if(s.cur){ tFw.textContent = n('active') + n('updating') + n('development');
    tFwl.textContent = tr8('frameworks{0} — {1} active · {2} being updated · {3} in development', fundTxt, n('active'), n('updating'), n('development'))
      + (s.ret ? tr8(' · {0} retired', n('retired')) : '') + selTxt; }
  else if(s.ret){ tFw.textContent = n('retired'); tFwl.textContent = tr8('retired frameworks{0}', fundTxt) + selTxt; }
  else { tFw.textContent = '–'; tFwl.textContent = tr8('frameworks: no framework layer selected'); }
  const nc = sumOf(N.filter(r=>r.ft==='cerf'), r=>r.total_usd), np = sumOf(N.filter(r=>r.ft!=='cerf'), r=>r.total_usd);
  // pre-arranged outside a framework, not yet released (the non-framework layer's rows of D.now)
  const na = sumOf(N.filter(r=>r.g==='a'), r=>r.total_usd);
  if(!s.cur && !na){ tPre.textContent = '–'; tPrel.textContent = s.adh ? tr8('pre-arranged now: none outside a framework in this selection — select current frameworks (retired frameworks have none)')
    : tr8('pre-arranged now: select current frameworks (retired frameworks have none)'); }
  else { tPre.textContent = M0(nc+np);
    // each framework counted more than once, with how many times (DRC cholera ×4, the storm frameworks ×2)
    const xOf = {}; N.filter(r=>r.x>1 && r.total_usd>0).forEach(r=>{ xOf[r.k] = r.x; });
    const two = Object.keys(xOf);
    tPrel.textContent = tr8('pre-arranged now — {0}', s.fund==='cerf' ? 'CERF' : s.fund==='pooled' ? tr8('Country and Regional Funds') : tr8('CERF {0} · Country and Regional Funds {1}', M0(nc), M0(np)))
      + (two.length ? tr8(' · counts the CERF envelope once for each activation allowed: {0}', two.map(k=>twoName(k)+'* (×'+xOf[k]+')').join(', ')) : '')
      + (na ? (s.cur ? tr8(' · {0} of it outside a framework, not yet released', M2(na)) : tr8(' · outside a framework, not yet released')) : '') + selTxt; }
  twoNote.style.display = s.cur && N.some(r=>r.x>1 && r.total_usd>0) ? '' : 'none';
  const ys = uniqSorted(A, r=>r.year);
  const what = [(s.cur||s.ret) ? tr8('framework activations') : null, s.adh ? tr8('non-framework allocations') : null].filter(Boolean).join(' + ');
  tRel.textContent = M0(sumOf(A, r=>r.amount_usd));
  tRell.textContent = tr8('AA released {0} — {1}, ', ys.length ? yLab(ys[0])+(ys.length>1 ? '–'+yLab(ys[ys.length-1]) : '') : tr8('(none in this selection)'), what || tr8('no layer selected'))
    + (s.fund==='cerf' ? 'CERF' : s.fund==='pooled' ? tr8('Country and Regional Funds') : tr8('CERF and Country and Regional Funds')) + (s.gho ? tr8(', GHO contexts') : '')
    + (s.fws ? (s.adh ? tr8(' · ticked frameworks, and the non-framework allocations of their countries') : selTxt) : '')
    + (() => { const r = s.ret ? 0 : sumOf(A.filter(x=>x.g==='r'), x=>x.amount_usd);
               return r >= 5e4 ? tr8(' · includes {0} released by frameworks since retired', M0(r)) : ''; })();
  // people covered: a now figure, current frameworks only (as pre-arranged now and the map)
  if(!s.cur){ tCov.textContent = '–'; tCovl.textContent = tr8('people covered now: select current frameworks (a retired framework covers no one now)'); }
  else { const C = D.cov.filter(r=>geo(r) && pairFundOK(r.funds,s));
    const live = F.filter(r=>['active','updating','development'].includes(r.lifecycle)).length;
    tCov.textContent = (sumOf(C, r=>r.people_covered)/1e6).toFixed(1)+'M';
    tCovl.textContent = tr8('people covered now — current frameworks{0}, latest figure each ({1} of {2} have one) · not people reached', fundTxt, new Set(C.map(r=>r.k)).size, live) + selTxt; }
}
function draw(){
  const s = sel(), gho = s.gho;
  const geo = r => (!s.hz||r.hz===s.hz) && (!s.rg||r.region===s.rg) && fwOK(r, s);
  const P = D.pre.filter(r=>r.kind==='prearranged' && r.fund_code!=='all' && geo(r) && (!gho||r.in_gho)
      && relOK(r.g,s) && fundOK(r.fund_code,s));
  const A = D.act.filter(r=>geo(r) && (!gho||r.in_gho) && relOK(r.g,s) && fundOK(r.fund_code,s));
  const years = uniqSorted(P.concat(A), r=>r.year);
  for(const [id, rows] of [['c1',P],['c2',A]]){
    const ds = FG.map(([g,lab,col])=>{
      let vals = years.map(y=>sumOf(rows.filter(r=>fgOf(fundType(r.fund_code))===g&&r.year===y), r=>r.amount_usd));
      if(s.cum && id==='c2') vals = cumulate(vals);   // pre-arranged is a stock: never cumulated
      return {label:lab, data:vals, backgroundColor:col};}).filter(d=>d.data.some(v=>v));
    tidy(mkChart(id,'bar',years.map(yLab),ds,{stacked:true, totals:true, extra:HZ}));
  }
  // every money chart of the two sections is a horizontal bar chart (D268: "probably all should
  // use the same type vertical or horizontal"); a region the record does not name is 'not recorded'
  const N = D.now.filter(r=>geo(r) && layerOK(r.g,s) && ftOK(r.ft,s));
  tidy(stackedBy('c3', N, r=>r.hz, r=>r.total_usd, {extra:HZ})); tidy(stackedBy('c4', N, regOf, r=>r.total_usd, {extra:HZ}));
  // released, every year of c2 added together: by hazard and region (A), by agency (D.relAg, the
  // money-flow chart's fund -> agency links), by sector (D.secSplit, each allocation's shares)
  const AF = A.map(r=>({...r, ft:fundType(r.fund_code)}));
  tidy(stackedBy('c11', AF, r=>r.hz, r=>r.amount_usd, {extra:HZ})); tidy(stackedBy('c12', AF, regOf, r=>r.amount_usd, {extra:HZ}));
  const RA = D.relAg.filter(r=>geo(r) && (!gho||r.in_gho) && relOK(r.g,s) && fundOK(r.fc,s));
  const T13 = topRest(RA, orgOf, r=>r.v, 18, n=>tr8('other organisations ({0})', n));
  tidy(stackedBy('c13', RA, T13.keyOf, r=>r.v, {keys:T13.keys, allLabels:true, extra:HZ}));
  const RS = AF.flatMap(r=>{ const v = r.amount_usd||0, x = D.secSplit[r.allocation_code];
    return x ? Object.entries(x).map(([sec, sh])=>({sector:sec, ft:r.ft, v:v*sh})) : [{sector:'not recorded', ft:r.ft, v}]; });
  const T14 = topRest(RS, r=>r.sector, r=>r.v, 18, n=>tr8('other sectors ({0})', n));
  tidy(stackedBy('c14', RS, T14.keyOf, r=>r.v, {keys:T14.keys, allLabels:true, extra:HZ}));
  // co-financing PRE-ARRANGED: money from outside the pooled funds, so the fund switch cannot
  // split it; ad hoc allocations carry none. By year, a stock at each year end (never added up),
  // the current year being D.cofNow: each framework's figure now, which the second chart splits
  // by co-financer — the two agree on the current year by construction.
  {
    const keep = r => geo(r) && (!gho||r.in_gho) && relOK(r.g,s);   // co-financing pre-arranged: a retired framework's too
    const Y = D.cof.filter(r=>+r.year!==CY && keep(r)), W = D.cofNow.filter(keep);
    const why = s.fund ? tr8('Co-financing is money from outside CERF and the Country and Regional Funds: the fund switch does not apply to it — select both funds to see it.')
      : !(s.cur||s.ret) ? tr8('Co-financing belongs to frameworks: select current or retired frameworks (non-framework allocations carry none).')
      : !(Y.length||W.length) ? tr8('No pre-arranged co-financing recorded in this selection.') : '';
    cofYear.style.display = cofWhoBox.style.display = why ? 'none' : '';
    [cofYearX, cofWhoX].forEach(el=>{ el.style.display = why ? '' : 'none'; el.textContent = why; });
    if(!why){
      const yrs = [...new Set(Y.map(r=>+r.year).concat(W.length ? [CY] : []))].sort((a,b)=>a-b);
      mkChart('cofYear','bar',yrs.map(yLab),[{label:'Co-financing', backgroundColor:PAL[3],
        data:yrs.map(y=>sumOf(y===CY ? W : Y.filter(r=>+r.year===y), r=>r.amount_usd))}], {stacked:true, totals:true});
      // now, by co-financer: one bar per organisation, sorted by amount, 'not recorded' last; the
      // box grows with the bars so each name stays readable
      const g = groupSum(W, r=>r.who, r=>r.amount_usd);
      const keys = Object.keys(g).filter(k=>k!=='not recorded').sort((a,b)=>g[b]-g[a]);
      if(g['not recorded']) keys.push('not recorded');
      cofWhoBox.style.height = Math.max(120, 40 + 17*keys.length) + 'px';
      if(!keys.length){ cofWhoBox.style.display = 'none'; cofWhoX.style.display = '';
        cofWhoX.textContent = tr8('No pre-arranged co-financing in place today in this selection.'); }
      else {
        const ch = mkChart('cofWho','bar',keys,[{label:tr8('in place today ({0})', yLab(CY)), data:keys.map(k=>g[k]),
          backgroundColor:keys.map(k=>k==='not recorded' ? '#BFBFBF' : PAL[3])}],
          {allLabels:true, totals:true, extra:{indexAxis:'y'}});
        // the frameworks behind a bar, and what each line says (the kind of money, the channel)
        ch.options.plugins.tooltip.callbacks.afterBody = items=>{ const w = keys[items[0].dataIndex];
          const R = W.filter(r=>r.who===w), by = groupSum(R, r=>r.k, r=>r.amount_usd);
          const fws = Object.keys(by).sort((a,b)=>by[b]-by[a]);
          return fws.slice(0,10).map(k=>{ const det = [...new Set(R.filter(r=>r.k===k).map(r=>r.detail))].filter(x=>x && x!==w);
            return `${twoName(k)}: ${money(by[k])}` + (det.length ? ` (${det.join('; ')})` : ''); })
            .concat(fws.length>10 ? [tr8('and {0} more', fws.length-10)] : []); };
        ch.options.scales.y.ticks.callback = function(v){ const l = this.getLabelForValue(v);
          return l.length>32 ? l.slice(0,31)+'…' : l; };
        ch.update(); }
    }
  }
  const S = D.split.filter(r=>geo(r) && layerOK(r.g,s) && ftOK(r.ft,s));
  const SA = S.filter(r=>r.agency), SS = S.filter(r=>r.sector);
  tidy(stackedBy('c7', SA, r=>r.agency, r=>r.amount_usd, {keys:topKeys(SA,r=>r.agency,r=>r.amount_usd,18), allLabels:true, extra:HZ}));
  tidy(stackedBy('c8', SS, r=>r.sector, r=>r.amount_usd, {keys:topKeys(SS,r=>r.sector,r=>r.amount_usd,18), allLabels:true, extra:HZ}));
  tiles(s, geo, A, N);
  fwPaint(s, N);
  // UN agencies and partners: the CERF part of c2 (A), split by the sub-grant reports, and the Country
  // and Regional Fund part, split by their grantees (RA); which funds: the section's tick boxes, all on
  // when the page opens (D272)
  const on = unFunds(s);
  unBar.style.display = s.fund ? 'none' : '';
  unCerfHow.style.display = on.has('cerf') ? '' : 'none'; unPoolHow.style.display = on.has('pooled') ? '' : 'none';
  unBox.style.display = on.size ? '' : 'none'; unNone.style.display = on.size ? 'none' : '';
  if(on.size) drawUN(s, A, RA, on);
  if(window._flowDraw) _flowDraw();
}
// the funds the section counts: the boxes ticked; the page's fund filter, when set, leaves one fund,
// so the section follows it and shows no boxes
const unFunds = s => new Set(s.fund ? [s.fund] : [unC.checked && 'cerf', unP.checked && 'pooled'].filter(Boolean));
// UN vs partners: the CERF rows of
// c2 (A: every filter applied, by the activation's year), each allocation's money split by the
// share its agencies sub-granted of its project budgets (D.unSplit: g by partner group, l by
// localisation, p the partners); no split recorded: 'split not known'. So c9 = c2's CERF bars.
const UG = ['direct UN spend','INGO','NNGO / local','Red Cross / Red Crescent','government','other','split not known'];
// a Country or Regional Fund grantee's kind (D.relAg cat) -> the chart's group and its localisation
// (D268): the funds grant to the implementing organisations directly
const POOL_G = {un:'direct UN spend', ingo:'INGO', nngo:'NNGO / local', rc:'Red Cross / Red Crescent',
                gov:'government', oth:'other', nr:'split not known'};
const POOL_L = {ingo:'intl', nngo:'local', rc:'local', gov:'local', oth:'untyped'};
const RC_INTL = /international|internacional|f[ée]d[ée]ration|federaci[óo]n|\\bicrc\\b|\\bifrc\\b|\\bcicr\\b/i;   // the Federation, the ICRC
function drawUN(s, A, RA, on){
  const withC = on.has('cerf'), withP = on.has('pooled');
  const C = withC ? A.filter(r=>r.fund_code==='cerf') : [];
  const P = withP ? RA.filter(r=>r.ft!=='cerf') : [];
  const uy = uniqSorted(C.concat(P), r=>r.year);
  const by = {}, lby = {}, pids = new Set();
  let known = 0, sub = 0;
  C.forEach(r=>{ const v = r.amount_usd||0, x = D.unSplit[r.allocation_code], o = by[r.year] ??= {};
    const add = (g, u) => { o[g] = (o[g]||0) + u; };
    if(!x){ add('split not known', v); return; }
    const l = lby[r.year] ??= {year:r.year, local:0, intl:0, untyped:0};
    let s_ = 0;
    Object.entries(x.g).forEach(([g, sh])=>{ add(g, v*sh); s_ += v*sh; });
    add('direct UN spend', v - s_); known += v; sub += s_;
    Object.entries(x.l).forEach(([k, sh])=>{ l[k] += v*sh; });
    if(v > 0) x.p.forEach(i=>pids.add(i)); });
  P.forEach(r=>{ const v = r.v||0, o = by[r.year] ??= {}, g = POOL_G[r.cat] || 'other';
    o[g] = (o[g]||0) + v;
    if(r.cat==='nr') return;
    known += v;
    if(r.cat==='un') return;
    sub += v;
    const l = lby[r.year] ??= {year:r.year, local:0, intl:0, untyped:0};
    l[r.cat==='rc' && RC_INTL.test(r.name || '') ? 'intl' : (POOL_L[r.cat] || 'untyped')] += v;
    if(v > 0 && r.p!=null) pids.add(r.p); });
  const which = withC && withP ? tr8('all funds') : withC ? 'CERF' : tr8('Country and Regional Funds');
  c9t.textContent = tr8('AA allocations by year, {0} — direct UN spend vs passed to partners', which);
  c10t.textContent = tr8('Share of AA money passed to partners that went to local and national actors, by year — {0}', which);
  const UGC = {'direct UN spend':CAT_COLOR.un, 'INGO':CAT_COLOR.ingo, 'NNGO / local':CAT_COLOR.nngo,
    'Red Cross / Red Crescent':CAT_COLOR.rc, 'government':CAT_COLOR.gov, 'other':CAT_COLOR.oth, 'split not known':CAT_COLOR.nr};
  const ds = UG.map(g=>({label:g, backgroundColor:UGC[g],
    data:uy.map(y=>(by[y]||{})[g]||0)})).filter(d=>d.data.some(v=>v));
  if(s.cum) ds.forEach(d=>{ d.data = cumulate(d.data); });   // as c2
  mkChart('c9','bar',uy.map(yLab),ds,{stacked:true, totals:true});
  // local and national share of the money passed to partners, per year (100% bars, local share labelled)
  const L = Object.values(lby).filter(r=>r.local+r.intl+r.untyped > 0.5).sort((a,b)=>a.year-b.year), yl = L.map(r=>r.year);
  const lt = sumOf(L, r=>r.local), st = sumOf(L, r=>r.local+r.intl+r.untyped);
  uS.textContent = known ? Math.round(100*sub/known)+'%' : '–';
  uSl.textContent = (!withP ? tr8('of the CERF AA money released, sub-granted to partners')
      : !withC ? tr8('of the AA money the Country and Regional Funds released, granted to organisations other than UN agencies')
      : tr8('of the AA money released, passed to partners: the sub-grants of the CERF agencies and the grants of the Country and Regional Funds to organisations other than UN agencies'))
    + (uy.length ? ` (${uy[0]}→)` : '') + (s.rg ? ` · ${tr8(s.rg)}` : '');
  uL.textContent = st ? Math.round(100*lt/st)+'%' : '–';
  uT.textContent = '$'+(sub/1e6).toLocaleString('en-US', {minimumFractionDigits:1, maximumFractionDigits:1})+'M';
  uTl.textContent = (withP ? tr8('passed to partners in total · {0} partners', pids.size) : tr8('sub-granted in total · {0} partners', pids.size)) + (s.rg ? ` · ${tr8(s.rg)}` : '');
  const tot = r => r.local + r.intl + r.untyped, pc = (r, k) => tot(r) ? 100*r[k]/tot(r) : 0;
  const parts = [['local','local and national actors','#72BF44'], ['intl','international NGOs','#64BDEA'], ['untyped','partner not yet typed','#E6E6E6']];
  const ch = mkChart('c10','bar',yl.map(yLab), parts.map(([k,lab,col])=>({label:lab, backgroundColor:col, data:L.map(r=>pc(r,k))})), {stacked:true});
  const localLabel = { id:'localLabel', afterDatasetsDraw(c){ const {ctx, scales:{x, y}} = c;
    if(!c.isDatasetVisible(0)) return;
    ctx.save(); ctx.font = '600 11px ' + Chart.defaults.font.family; ctx.fillStyle = '#FFFFFF'; ctx.textAlign = 'center'; ctx.textBaseline = 'bottom';
    L.forEach((r,i)=>{ const v = pc(r,'local'); if(v >= 8) ctx.fillText(Math.round(v)+'%', x.getPixelForValue(i), y.getPixelForValue(v)+15); });
    ctx.restore(); } };
  ch.config.plugins.push(localLabel);
  ch.options.scales.y.max = 100; ch.options.scales.y.ticks.callback = v=>v+'%';
  ch.options.plugins.tooltip.callbacks.label = c=>{ const r = L[c.dataIndex], k = parts[c.datasetIndex][0];
    return ' ' + (withP ? tr8('{0}: {1}% ({2} of {3} passed to partners)', c.dataset.label, Math.round(c.parsed.y), money(r[k]), money(tot(r)))
      : tr8('{0}: {1}% ({2} of {3} sub-granted)', c.dataset.label, Math.round(c.parsed.y), money(r[k]), money(tot(r)))); };
  ch.update();
}
uniqSorted(D.pre,r=>r.hz).forEach(h=>fHaz.add(new Option(tr8(h),h)));
uniqSorted(D.pre,r=>r.region).forEach(r=>fReg.add(new Option(tr8(r),r)));
[fHaz,fReg,fGho,fCum,fCur,fRet,fAdh,fFund,unC,unP].forEach(el=>el.addEventListener('change',draw));
// a language switch (site_i18n): the options built here, the framework list and every figure
document.addEventListener('aalang', ()=>{
  [fHaz, fReg].forEach(el=>[...el.options].forEach(o=>{ if(o.value) o.text = tr8(o.value); }));
  fwBuild(); fwToDom(); draw(); });
// the flow chart: the layers and the fund switch filter its rows (donors off: it starts at the funds)
window._flowDraw = mountFlow({label:'AA money through funds and agencies to partners', yLab, cy:CY, noYear:CY,
  keep: r=>{ const s = sel(); return relOK(r.g, s) && (!s.fund || (s.fund==='cerf') === (r.fu==='c'))
                                && (!s.rg || r.rg===s.rg); }});
// the framework picker: a group line ticks its lines; with a search typed, the buttons and the
// group lines act on the lines shown
fwBuild(); fwSel = fwFromHash(); fwToDom();
fwRows.addEventListener('change', ev=>{ const l = ev.target.closest('label');
  if(l.classList.contains('grp')) fwLines().filter(x=>x.dataset.g===l.dataset.g && fwShown(x)).forEach(x=>{ x.querySelector('input').checked = ev.target.checked; });
  fwCommit(); });
function fwSetShown(v){ fwLines().filter(fwShown).forEach(l=>{ l.querySelector('input').checked = v; }); fwCommit(); }
fwAll.addEventListener('click', ()=>fwSetShown(true)); fwNone.addEventListener('click', ()=>fwSetShown(false));
fwQ.addEventListener('input', ()=>{ const q = fwQ.value.toLowerCase().split(' ').filter(Boolean);
  fwLines().forEach(l=>{ l.style.display = q.every(w=>l.dataset.t.includes(w)) ? '' : 'none'; });
  fwRows.querySelectorAll('label.grp').forEach(gl=>{ gl.style.display = fwLines().some(l=>l.dataset.g===gl.dataset.g && fwShown(l)) ? '' : 'none'; });
  fwAll.textContent = q.length ? tr8('tick shown') : tr8('tick all'); fwNone.textContent = q.length ? tr8('untick shown') : tr8('untick all'); });
fwNote.addEventListener('click', ev=>{ if(ev.target.tagName==='BUTTON'){ fwSel = null; fwToDom(); fwCommit(); } });
// 'Reset all filters' (2026-10-09 meeting): every control of the bar back to how the page opens —
// the layers and cumulative as the page writes them (defaultChecked: current frameworks and the
// partners section's funds on; non-framework, retired and cumulative off), the fund, hazard, region and GHO selects on their first
// option ('' = all), every framework ticked with the list's search cleared, and no #fw= in the
// address (fwCommit). The money-flow chart's own controls are views of that chart, not filters.
fReset.addEventListener('click', ()=>{
  [fCur, fRet, fAdh, fCum, unC, unP].forEach(el=>{ el.checked = el.defaultChecked; });
  [fFund, fHaz, fReg, fGho].forEach(el=>{ el.value = ([...el.options].find(o=>o.defaultSelected) || el.options[0]).value; });
  if(fwQ.value){ fwQ.value = ''; fwQ.dispatchEvent(new Event('input')); }
  fwPick.open = false; fwSel = null; fwToDom(); fwCommit(); });
// the list never runs below the window, so its total stays in view wherever the bar sits
function fwFit(){ if(!fwPick.open) return; const p = fwPick.querySelector('.fwpanel');
  p.style.maxHeight = Math.max(220, innerHeight - p.getBoundingClientRect().top - 12) + 'px';
  p.style.left = ''; const over = p.getBoundingClientRect().right - (document.documentElement.clientWidth - 8);
  if(over > 0) p.style.left = (10 - over) + 'px'; }
fwPick.addEventListener('toggle', ()=>{   // little room under the bar: bring the bar to the top of the window first
  const bar = fwPick.closest('.fbar');
  if(fwPick.open && innerHeight - bar.getBoundingClientRect().bottom < 360) bar.scrollIntoView();
  fwFit(); });
addEventListener('scroll', fwFit, {passive:true}); addEventListener('resize', fwFit);
document.addEventListener('click', ev=>{ if(fwPick.open && !fwPick.contains(ev.target)) fwPick.open = false; });
document.addEventListener('keydown', ev=>{ if(ev.key==='Escape') fwPick.open = false; });
window.addEventListener('hashchange', ()=>{ fwSel = fwFromHash(); fwToDom(); draw(); });
draw();
redrawOnBack(draw, fwQ);"""
    import figure_check
    figure_check.KEY["financing"] = data     # the cross-page figure check (build_site)
    _dash_page(page, "dash-funding.html", "Financing",
               "",        # no card under the page's box (D266)
               panels, json.dumps(data, default=str), js)
    build_flows_this_year(page, data, flow_rows, flow_years, flow_default)


# the money flows of the current year, which the Financing page's chart leaves out until the
# donors' contributions for it are final (D167): a page of the admin site, behind its own password
# (D245; owner, 2026-11-18: "we need a totally separate page for the 2026 numbers (which we had
# previously hidden here, because they are sensitive). can we put them in the admin page?")
FLOWS_THIS_YEAR = "money-flows-this-year.html"


def build_flows_this_year(page, data, flow_rows, flow_years, flow_default):
    """Every year's flows, the current year's included (the Financing page's data has none)."""
    cy = int(data["cy"])
    years = {m: [int(y) for y in flow_years.get(m) or []] for m in ("p", "r")}
    sub = {"flow": flow_rows, "flowYears": years, "fundNames": data["fundNames"], "cy": cy,
           # it opens on this year, in both views, where there is money for it
           "flowDefault": {m: cy if cy in years[m] else flow_default.get(m) for m in ("p", "r")}}
    opens = (f"Opens on the money released in {cy} so far," if sub["flowDefault"]["r"] == cy else
             f"Nothing is released in {cy} yet: it opens on {sub['flowDefault']['r']},")
    panels = f"""
<div class='card'><b>Not public.</b> The Financing page's money-flow chart with the current year, {cy}, which the
public pages leave out until the donors' contributions for it are final. The figures update every night
until the year closes. Every other year is on the <a href='dash-funding.html'>Financing</a> page too.</div>
<div class='fbar hi'>
 <span class='fbar-t'>Count:</span>
 <label title='frameworks active, being updated or in development'><input type='checkbox' id='fCur' checked> Current frameworks</label>
 <label title='frameworks since retired: their money counts with current frameworks too'><input type='checkbox' id='fRet'> Retired</label>
 <label title='AA money allocated without a framework: released, or pre-arranged and not yet released'><input type='checkbox' id='fAdh'> Non-framework allocations</label>
 <label>Fund <select id='fFund'><option value=''>CERF and Country and Regional Funds</option><option value='cerf'>CERF</option><option value='pooled'>Country and Regional Funds</option></select></label>
</div>
<h2>Where the money flows, {cy} included</h2>
<p class='meta'>{opens} from each fund's donors; switch to <i>pre-arranged</i>
for the envelopes in place today. The year list holds every year.</p>
{_flow_panel(donors_on=True)}"""
    js = FLOW_JS + """
const CY = D.cy, yLab = y => +y===CY ? y+'*' : String(y);
const fCur = document.getElementById('fCur'), fRet = document.getElementById('fRet'),
      fAdh = document.getElementById('fAdh'), fFund = document.getElementById('fFund');
const sel = () => ({cur:fCur.checked, ret:fRet.checked, adh:fAdh.checked, fund:fFund.value});
// as the Financing page counts released money and the envelopes of the years (relOK there)
const relOK = (g, s) => g==='a' ? s.adh : g==='r' ? (s.ret || s.cur) : s.cur;
const redraw = mountFlow({label:'AA money through funds and agencies to partners', yLab, cy:CY,
  keep: r=>{ const s = sel(); return relOK(r.g, s) && (!s.fund || (s.fund==='cerf') === (r.fu==='c')); }});
[fCur, fRet, fAdh, fFund].forEach(el=>el.addEventListener('change', ()=>redraw()));
redrawOnBack(redraw);"""
    _dash_page(page, FLOWS_THIS_YEAR, f"Money flows, {cy}", "", panels, json.dumps(sub, default=str), js)


# --------------------------------------------------------- model (triggers)
LIFE_LABEL = {"active": "active", "updating": "being updated", "development": "in development"}


def build_model(page, d):
    import page_model
    return page_model.build_model(page, d)


# -------------------------------------------------------------- plan (people)
def build_plan(page, d):
    import page_plan
    return page_plan.build_plan(page, d)


# ---------------------------------------------------------------- learning
PREMISES = [("speed", "Speed"), ("cost_effectiveness", "Cost effectiveness"),
            ("lives_livelihoods", "Saving lives and livelihoods"),
            ("development_gains", "Protecting development gains"), ("dignity", "Dignity"),
            ("long_term", "Long-term effects")]
DOC_TYPE_LABEL = {"aar": "after-action review", "evaluation": "evaluation",
                  "impact_evaluation": "impact evaluation", "monitoring_report": "monitoring report",
                  "activation_report": "activation report", "case_study": "case study",
                  "story": "story", "research": "research", "guidance": "guidance",
                  "trigger_analysis": "trigger analysis", "other": "other"}


def _aslist(v):
    """text[] columns arrive as lists (psycopg2) — or None / a '{a,b}' string in a snapshot."""
    if v is None or (not isinstance(v, (list, tuple)) and pd.isna(v)):
        return []
    if isinstance(v, str):
        return [x for x in v.strip("{}").split(",") if x]
    return list(v)


def _doc_li(r):
    """One learning document as a list item: title link · publisher · year · type tag."""
    import html as _h
    title = _h.escape(str(r.title))
    t = (f"<a href='{_h.escape(str(r.url))}' target='_blank' rel='noopener'>{title}</a>"
         if isinstance(r.url, str) and r.url else title)
    who = " · ".join(str(x) for x in [r.publisher if isinstance(r.publisher, str) else None,
                                      int(r.year) if pd.notna(r.year) else None] if x)
    tag = f"<span class='doctag'>{T(code_words(DOC_TYPE_LABEL, r.doc_type, 'document type') or 'document')}</span>"
    ks = (f"<span class='ks'>{_h.escape(str(r.key_stat))}</span>"
          if isinstance(r.key_stat, str) and r.key_stat else "")
    return f"<li>{t}{(' <span class=' + chr(39) + 'who' + chr(39) + '>· ' + who + '</span>') if who else ''}{tag}{ks}</li>"


def _fw_docs(docs, c, h):
    """Country-scope documents of a framework: the ISO3 in country_iso3, hazard null or equal."""
    if not len(docs):
        return docs
    m = [(r.scope == "country") and (c in _aslist(r.country_iso3))
         and (not isinstance(r.hazard, str) or not r.hazard or r.hazard == h)
         for r in docs.itertuples()]
    return docs[m]


def build_learning(page, d):
    import page_learning
    return page_learning.build_learning(page, d)


# ------------------------------------------------------------------ hub + frameworks
MONTHS = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"]


def _cal_strip(cal, c, h):
    on = set(cal.loc[(cal["country_iso3"] == c) & (cal["hazard"] == h), "month"])
    # month initials in each language (Spanish: E for enero)
    cells = "".join(f"<td class='{'on' if m in on else ''}'>{T(MONTHS[m-1], MONTHS[m-1], 'EFMAMJJASOND'[m-1])}</td>"
                    for m in range(1, 13))
    return f"<table class='cal'><tr>{cells}</tr></table>"


ORG_GROUPS = [("government", "Government"), ("un", "UN"), ("ingo", "International NGOs"),
              ("nngo", "National NGOs"), ("rcrc", "Red Cross / Red Crescent"), ("other", "Other")]


def _partners_block(pt, sg, c, h, version):
    """The Partners sub-block of a framework page: aa.framework_partner rows of the version,
    grouped by org type, then the CERF AA sub-grantees of the country by agency."""
    import html as _h
    p = pt[(pt["country_iso3"] == c) & (pt["hazard"] == h)]
    note = ""
    pv = p[p["version"].astype(str) == str(version)] if version else p.iloc[0:0]
    if not len(pv) and len(p):
        alt = sorted(p["version"].astype(str).unique())[-1]
        pv = p[p["version"].astype(str) == alt]
        note = f" <span class='muted' style='font-size:11px'>{TF('(from version {v})', v=alt)}</span>"
    groups = ""
    for key, label in ORG_GROUPS:
        g = pv[pv["org_type"] == key] if key != "other" else pv[
            ~pv["org_type"].isin([k for k, _g in ORG_GROUPS if k != "other"])]
        if not len(g):
            continue
        items = "".join(
            f"<li>{_h.escape(str(r.name))}"
            f"{(' (' + _h.escape(str(r.acronym)) + ')') if isinstance(r.acronym, str) and r.acronym else ''}"
            # a role is a code (translated) or the document's own words (as written)
            f"{(' <span class=' + chr(39) + 'muted' + chr(39) + '>' + ', '.join(TD(_role_words(x)) for x in _aslist(r.roles) if _role_words(x)) + '</span>') if any(map(_role_words, _aslist(r.roles))) else ''}"
            f"{(' <span class=' + chr(39) + 'muted' + chr(39) + '>' + TF('under {p}', p=str(r.agency_parent)) + '</span>') if isinstance(r.agency_parent, str) and r.agency_parent else ''}"
            f"{(' · ' + _fmt_usd(r.amount_usd)) if pd.notna(r.amount_usd) else ''}</li>"
            for r in g.itertuples())
        groups += f"<div class='pg'><h4>{T(label)} · {len(g)}</h4><ul style='margin:0;padding-left:16px'>{items}</ul></div>"
    head = (f"<b>{TF('{n} partners', n=pv['name'].nunique())}</b>{note}" if len(pv)
            else f"<span class='empty'>{T('no partners recorded for this version yet')}</span>")
    s = sg[sg["country_iso3"] == c]
    sub = ""
    if len(s):
        for ag, g in s.groupby("agency", sort=True):
            names = (g.groupby("partner_name")
                     .agg(usd=("subgrant_usd", "sum"), typ=("partner_type", "first"))
                     .sort_values("usd", ascending=False))
            items = "".join(
                f"<li>{_h.escape(str(n))} <span class='muted'>{str(r.typ) if pd.notna(r.typ) else ''}</span>"
                f" · {_fmt_usd(r.usd)}</li>" for n, r in names.iterrows())
            sub += (f"<div class='pg'><h4>{_h.escape(str(ag))} · "
                    f"{TF('{usd} to {n}', usd=_fmt_usd(g['subgrant_usd'].sum()), n=len(names))}"
                    f"</h4><ul style='margin:0;padding-left:16px'>{items}</ul></div>")
        sub = (f"<h3 class='sub'>{T('Funded sub-grantees')} <span class='muted' style='font-weight:400'>"
               f"{TF('— CERF AA sub-grants in {c}, all activations, by agency', c=c)}</span></h3>"
               f"<div class='partners'>{sub}</div>")
    return (f"<h3 class='sub'>{T('Partners')}</h3><p style='margin:4px 0 8px'>{head}</p>"
            + (f"<div class='partners'>{groups}</div>" if groups else "") + sub)


# Drive folder with the trigger-validation material (rendered only when set)
TRIGGER_VALIDATION_URL = ""
MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
ACT_RED = "#ED1847"


def _m(v):
    """$15M / $5.7M / $650k — compact money for the change sentences."""
    v = float(v)
    if v >= 1e6:
        s = f"{v/1e6:.2f}".rstrip("0").rstrip(".")
        return f"${s}M"
    return f"${v/1e3:,.0f}k" if v >= 1e3 else f"${v:,.0f}"


def _has(v):
    """A frontmatter value that is actually recorded (None / '' / [] / {} are not)."""
    if v is None:
        return False
    if isinstance(v, (list, tuple, dict, str)):
        return len(v) > 0
    return not (isinstance(v, float) and pd.isna(v))


def _words(s):
    import re
    return set(re.findall(r"[a-z0-9]+", str(s).lower())) - {"of", "the", "in", "and", "a"}


def _match_triggers(old, new):
    """Greedy pairing of trigger-window rows across two versions by basis + indicator word
    overlap; returns (pairs, dropped old rows, added new rows)."""
    cand = []
    for i, o in enumerate(old):
        for j, n in enumerate(new):
            wo, wn = _words(o.get("indicator", "")), _words(n.get("indicator", ""))
            sim = len(wo & wn) / max(len(wo | wn), 1)
            if o.get("basis") == n.get("basis"):
                sim += 0.2
            cand.append((sim, i, j))
    used_o, used_n, pairs = set(), set(), []
    for sim, i, j in sorted(cand, key=lambda x: (-x[0], x[1], x[2])):
        if sim < 0.3 or i in used_o or j in used_n:
            continue
        used_o.add(i); used_n.add(j); pairs.append((i, j))
    return (pairs, [o for i, o in enumerate(old) if i not in used_o],
            [n for j, n in enumerate(new) if j not in used_n])


_TROW_STD = {"basis", "lead time", "return period", "releases", "releases (usd)", "releases (planned)",
             "monitored by"}


def _trow(t):
    """A trigger-window row with `window` and `indicator` filled in where the page used its own
    column names (Haiti 2024-08-23: 'window (pdf → code)', and the conditions as 'wind' and
    '2-day rain' columns instead of one indicator)."""
    t = dict(t)
    if not _has(t.get("window")):
        k = next((k for k in t if str(k).startswith("window")), None)
        if k is not None and _has(t[k]):
            t["window"] = str(t[k]).split("→")[0].strip()
    if not _has(t.get("indicator")):
        conds = [f"{k} {v}" for k, v in t.items()
                 if k not in _TROW_STD and k not in ("window", "threshold")
                 and not str(k).startswith("window") and _has(v)]
        if conds:
            t["indicator"] = " AND ".join(conds)
    return t


def _version_diff(fo, fn, to, tn, w=lambda x: x):
    """Qualitative change sentences between two versions' structured metadata (frontmatter
    fo -> fn, trigger-window rows to -> tn). Only fields recorded on both sides. w: the
    sentences' words in one language (the recorded values inside them stay as recorded)."""
    import html as _h
    fo, fn = fo or {}, fn or {}
    to = [_trow(t) for t in (to or []) if isinstance(t, dict)]
    tn = [_trow(t) for t in (tn or []) if isinstance(t, dict)]
    out = []
    both = lambda k: _has(fo.get(k)) and _has(fn.get(k))   # noqa: E731
    esc = lambda s: _h.escape(str(s))                        # noqa: E731
    unit = {0: "zones", 1: "admin-1 areas", 2: "admin-2 areas", 3: "admin-3 areas"}
    unit1 = {0: "zone", 1: "admin-1 area", 2: "admin-2 area", 3: "admin-3 area"}
    # geographic scope (with the admin level as the unit where known)
    _sl = lambda x: [str(x)] if isinstance(x, str) else [str(y) for y in (x or [])]   # noqa: E731
    if both("geographic_scope") and sorted(_sl(fo["geographic_scope"])) != sorted(_sl(fn["geographic_scope"])):
        lo, ln = fo.get("admin_level"), fn.get("admin_level")
        go, gn = _sl(fo["geographic_scope"]), _sl(fn["geographic_scope"])
        verb = "changed"
        if isinstance(lo, (int, float)) and isinstance(ln, (int, float)) and ln != lo:
            verb = "narrowed" if ln > lo else "widened"
        elif lo == ln:
            if set(gn) < set(go):
                verb = "narrowed"
            elif set(go) < set(gn):
                verb = "widened"
        def _g(g, lvl):
            u = ((unit1 if len(g) == 1 else unit).get(lvl, "area" if len(g) == 1 else "areas")
                 if isinstance(lvl, (int, float)) else "area" if len(g) == 1 else "areas")
            return f"{len(g)} {w(u)} ({', '.join(esc(x) for x in g)})"
        out.append(w(f"Geographic scope {verb} from {{a}} to {{b}}").format(a=_g(go, lo), b=_g(gn, ln)))
    if both("admin_level") and fo["admin_level"] != fn["admin_level"]:
        out.append(w("Admin level {a} → {b}").format(a=fo["admin_level"], b=fn["admin_level"]))
    # trigger windows
    no = len(to) or (fo.get("trigger_facets") or {}).get("n_windows")
    nn = len(tn) or (fn.get("trigger_facets") or {}).get("n_windows")
    if to and tn:
        pairs, dropped, added = _match_triggers(to, tn)
        bits = ([w("dropped {x}").format(x=f"{esc(t.get('window', '?'))} — {esc(t.get('indicator', ''))}") for t in dropped]
                + [w("added {x}").format(x=f"{esc(t.get('window', '?'))} — {esc(t.get('indicator', ''))}") for t in added])
        if len(to) != len(tn) or bits:
            out.append(w("Trigger windows: {a} → {b}").format(a=len(to), b=len(tn)) + (f" ({'; '.join(bits)})" if bits else ""))
        cut = lambda x: (str(x)[:110] + '…') if len(str(x)) > 111 else str(x)   # noqa: E731
        thr = [f"{esc(to[i].get('window', ''))}: {esc(cut(to[i].get('threshold')))} → {esc(cut(tn[j].get('threshold')))}"
               for i, j in pairs if _has(to[i].get("threshold")) and _has(tn[j].get("threshold"))
               and str(to[i]["threshold"]).strip() != str(tn[j]["threshold"]).strip()]
        if thr:
            out.append(w("Thresholds changed — {x}").format(x="; ".join(thr)))
    elif no and nn and no != nn:
        out.append(w("Trigger windows: {a} → {b}").format(a=no, b=nn))
    # trigger facets: indicators, basis, calibration
    tfo, tfn = fo.get("trigger_facets") or {}, fn.get("trigger_facets") or {}
    io, inn = tfo.get("indicators") or [], tfn.get("indicators") or []
    if io and inn and set(io) != set(inn):
        gone, new = [x for x in io if x not in inn], [x for x in inn if x not in io]
        kept = [x for x in io if x in inn]
        swaps = []
        for g in list(gone):   # same family (text before the first '-') -> "a → b"
            fam = str(g).split("-")[0].lower()
            m = next((n for n in new if str(n).split("-")[0].lower() == fam), None)
            if m is not None:
                swaps.append(f"{esc(g)} → {esc(m)}"); gone.remove(g); new.remove(m)
        bits = (swaps + [w("dropped {x}").format(x=esc(x)) for x in gone]
                + [w("added {x}").format(x=esc(x)) for x in new])
        if kept:
            bits.append(w("{x} kept").format(x=", ".join(esc(x) for x in kept)))
        out.append(w("Indicators: {x}").format(x="; ".join(bits)))
    for k, lab in [("basis", "Trigger basis: {a} → {b}"), ("calibration", "Calibration: {a} → {b}")]:
        if _has(tfo.get(k)) and _has(tfn.get(k)) and tfo[k] != tfn[k]:
            out.append(w(lab).format(a=esc(tfo[k]), b=esc(tfn[k])))
    # monitoring months
    mo = (fo.get("monitoring_period") or {}).get("months") if isinstance(fo.get("monitoring_period"), dict) else None
    mn = (fn.get("monitoring_period") or {}).get("months") if isinstance(fn.get("monitoring_period"), dict) else None
    _mi = lambda ms: sorted({int(x) for x in (ms or []) if isinstance(x, int) and 1 <= x <= 12})  # noqa: E731
    mo, mn = _mi(mo) if _has(mo) else None, _mi(mn) if _has(mn) else None
    if mo and mn and mo != mn:
        nm = lambda ms: ", ".join(w(MONTH_ABBR[x - 1]) for x in ms)  # noqa: E731
        out.append(w("Monitoring months: {a} → {b}").format(a=nm(mo), b=nm(mn)))
    # money
    for k, lab in [("prearranged_funding_usd", "Pre-arranged: {a} → {b}"), ("cofinancing_usd", "Co-financing: {a} → {b}")]:
        if both(k):
            try:
                a, b = float(fo[k]), float(fn[k])
            except (TypeError, ValueError):
                continue
            if abs(a - b) > 0.5:
                out.append(w(lab).format(a=_m(a), b=_m(b)))
    for k, lab in [("funding_by_source", "Funding by source: {x}"), ("funding_by_sector", "Sectors: {x}"),
                   ("funding_by_agency", "Agency budgets: {x}")]:
        if not both(k) or not isinstance(fo[k], dict) or not isinstance(fn[k], dict):
            continue
        def _num_d(dct):
            out_d = {}
            for kk, vv in dct.items():
                try:
                    out_d[kk] = None if vv is None else float(vv)
                except (TypeError, ValueError):
                    continue
            return out_d
        a, b = _num_d(fo[k]), _num_d(fn[k])
        if k == "funding_by_source" and set(a) == set(b) and len(a) == 1:
            continue   # a single source says the same as the pre-arranged line
        bits = []
        for x in sorted(set(a) | set(b), key=lambda s: (-float(b.get(s) or a.get(s) or 0), str(s))):
            va, vb = a.get(x), b.get(x)
            if va is not None and vb is not None:
                if abs(float(va) - float(vb)) > 0.5:
                    bits.append(f"{esc(x)} {_m(va)} → {_m(vb)}")
            elif va is None and vb is not None:
                bits.append(w("{x} added ({v})").format(x=esc(x), v=_m(vb)))
            elif va is not None:
                bits.append(w("{x} dropped (was {v})").format(x=esc(x), v=_m(va)))
        if bits:
            out.append(w(lab).format(x="; ".join(bits)))
    # agencies (the list, else the budget dict's keys)
    ao = fo.get("implementing_agencies") if _has(fo.get("implementing_agencies")) else list((fo.get("funding_by_agency") or {}).keys())
    an = fn.get("implementing_agencies") if _has(fn.get("implementing_agencies")) else list((fn.get("funding_by_agency") or {}).keys())
    if ao and an and set(ao) != set(an):
        add, rem = sorted(set(an) - set(ao)), sorted(set(ao) - set(an))
        out.append(w("Agencies: {x}").format(x="; ".join(
            ([w("added {x}").format(x=", ".join(esc(x) for x in add))] if add else [])
            + ([w("removed {x}").format(x=", ".join(esc(x) for x in rem))] if rem else []))))
    if both("target_people") and fo["target_people"] != fn["target_people"]:
        try:
            out.append(w("Target people {a} → {b}").format(a=f"{int(fo['target_people']):,}",
                                                            b=f"{int(fn['target_people']):,}"))
        except (TypeError, ValueError):
            pass
    if both("data_sources") and set(map(str, fo["data_sources"])) != set(map(str, fn["data_sources"])):
        add = sorted(set(map(str, fn["data_sources"])) - set(map(str, fo["data_sources"])))
        rem = sorted(set(map(str, fo["data_sources"])) - set(map(str, fn["data_sources"])))
        out.append(w("Data sources: {x}").format(x="; ".join(
            ([w("added {x}").format(x=", ".join(esc(x) for x in add))] if add else [])
            + ([w("removed {x}").format(x=", ".join(esc(x) for x in rem))] if rem else []))))
    if fo.get("all_in") is not None and fn.get("all_in") is not None and fo["all_in"] != fn["all_in"]:
        out.append(w("Funding model: split by window → all-in" if fn["all_in"] else "Funding model: all-in → split by window"))
    return out


# the version record's own fields, as a curator's note names them, in words (a note is shown as
# written otherwise; the fix at the source is to reword the note)
_NOTE_FIELDS = {"valid_from": "the start date", "valid_until": "the end date",
                "valid_until_source": "the end date's source",
                "development_since": "the development start date", "kb_status": "the version status",
                "kb_framework": "the framework's page", "endorsed_by": "the endorser",
                "prearranged_usd_doc": "the pre-arranged amount in the document",
                "doc_title": "the document title", "doc_url": "the document link",
                "analysis_ref": "the analysis link", "window_rollup": "how the windows' money adds up",
                "activations_per_year": "the activations the version allows before it must be endorsed again"}
_NOTE_FIELD_RX = re.compile(r"\b(" + "|".join(map(re.escape, _NOTE_FIELDS)) + r")\b")


def _plain_note(note):
    """A version note for a public page: the record's field names in words."""
    return _NOTE_FIELD_RX.sub(lambda m: _NOTE_FIELDS[m.group(1)], str(note))


def _changes_block(fvm, vpage, c, h):
    """'What changed between versions': newest pair first."""
    import html as _h
    v = fvm[(fvm["country_iso3"] == c) & (fvm["hazard"] == h)].copy()
    if len(v) < 2:
        return (f"<div class='blk'><h2>{T('What changed between versions')}</h2>"
                f"<p class='empty'>{T('Only one version is registered — nothing to compare yet.')}</p></div>")
    v["_vf"] = version_start(v)
    v = v.sort_values(["_vf", "version"])
    pg = {(r.kb_framework, str(r.version)): (r.frontmatter, r.triggers) for r in vpage.itertuples()}
    items = ""
    rows = list(v.itertuples())
    for old, new in reversed(list(zip(rows[:-1], rows[1:]))):
        fo, to = pg.get((old.kb_framework, str(old.version)), (None, None))
        fn, tn = pg.get((new.kb_framework, str(new.version)), (None, None))
        # each sentence in every language (the recorded values inside them as they are)
        diff = ({l: _version_diff(fo, fn, to, tn, (lambda x: x) if l == "en" else (lambda x, l=l: i18n.tr(l, x)))
                 for l in ("en",) + i18n.LANGS} if (fo or to) and (fn or tn) else {})
        body = ("<ul>" + "".join("<li>" + "".join(f'<span class="lv lv-{l}">{diff[l][i]}</span>' for l in diff)
                                 + "</li>" for i in range(len(diff["en"]))) + "</ul>" if diff and diff["en"]
                else f"<p class='empty' style='padding:2px 0'>{T('no structured change recorded')}</p>")
        note = (f"<p class='vnote'><b>{T('Note:')}</b> {_h.escape(_plain_note(new.note))}</p>"
                if isinstance(new.note, str) and new.note.strip() else "")
        items += (f"<div class='vchg'><h4>{_h.escape(str(old.version))} → {_h.escape(str(new.version))}"
                  f"</h4>{body}{note}</div>")
    return (f"<div class='blk'><h2>{T('What changed between versions')}</h2>"
            "<p class='meta'>" + TB("Derived from the recorded framework metadata (scope, trigger windows, "
            "indicators, monitoring months, budgets) — only fields recorded for both versions are "
            "compared. Narrative notes on each change can be added to the version record and will "
            "appear under the pair.") + "</p>" + items + "</div>")


def _norm(s):
    import re
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _loose(a, b):
    """Loose window-name match: lower-case alphanumerics, substring either way."""
    na, nb = _norm(a), _norm(b)
    return bool(na) and bool(nb) and (na in nb or nb in na)


def _cerf_page(code, cy):
    y = cy.get(code)
    return (f"https://cerf.un.org/what-we-do/allocation/{int(y)}/summary/{code}"
            if isinstance(code, str) and code and y is not None and pd.notna(y) else None)


def _event_links(d, c, h, umap, ed, window_name, event_type):
    """The funding rows and recorded pages of one real activation: its announcement
    (aa.window_activation url) and CERF allocations [(code, page)]. Since D249 there are no
    other recorded pages: the earlier record's copy of the activations that held them is no
    longer read."""
    wn = window_name if isinstance(window_name, str) else ""
    fund = d["activation"]
    f = fund[(fund["country_iso3"] == c) & (fund["hazard"] == h)
             & (fund["event_date"].astype(str) == ed) & (fund["event_type"] == event_type)
             & (fund["window_name"].fillna("") == wn)]
    ann = umap.get((c, h, ed, wn or window_name))
    cy = dict(zip(d["cerf_year"]["application_code"], d["cerf_year"]["year"]))
    cerf = [(x.allocation_code, _cerf_page(x.allocation_code, cy)) for x in f.itertuples()
            if x.fund_code == "cerf" and isinstance(x.allocation_code, str)]
    return dict(fund=f, ann=ann if isinstance(ann, str) and ann else None, cerf=cerf)


def _event_href(lk):
    """The most relevant page for one real activation, as the activation tables link it:
    the announcement, else the CERF allocation page.
    (url, what it is) — (None, None) when nothing is recorded."""
    if lk["ann"]:
        return lk["ann"], "the activation announcement"
    u = next((u for _c, u in lk["cerf"] if u), None)
    if u:
        return u, "the CERF allocation page"
    return None, None


# ---------------- simulated activations (the backtest)
# Dated columns added 2026-10-02 (schema.ADDITIVE_MIGRATIONS): the day — for storms the
# hour — the trigger would have activated. Read when present, else event_year.
SIM_DATED = ("event_date", "event_time", "time_precision", "source_note")


def read_simulated(e):
    """aa.simulated_activation with the dated columns, NULL on a DB that does not have them
    yet (a missing column must never turn into an empty backtest)."""
    have = set(pd.read_sql(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'aa' AND table_name = 'simulated_activation'", e)["column_name"])
    fmt = {"event_date": "event_date::text",
           "event_time": "to_char(event_time AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI')",
           "time_precision": "time_precision::text", "source_note": "source_note::text"}
    extra = ", ".join(f"{fmt[c] if c in have else 'NULL::text'} AS {c}" for c in SIM_DATED)
    return pd.read_sql(
        f"""SELECT country_iso3, hazard, version::text AS version, window_name, event_year,
                   event_label, {extra}
            FROM aa.simulated_activation ORDER BY event_year DESC""", e)


def _sim_val(r, k):
    v = r.get(k) if isinstance(r, dict) else getattr(r, k, None)
    return v if isinstance(v, str) and v.strip() and v not in ("NaT", "None", "nan") else None


def sim_year(r):
    """The year a simulated activation counts in: of event_time, else event_date, else event_year."""
    for k in ("event_time", "event_date"):
        v = _sim_val(r, k)
        if v and v[:4].isdigit():
            return int(v[:4])
    return int(r["event_year"] if isinstance(r, dict) else r.event_year)


def sim_when(r):
    """When a simulated activation would have happened, as precisely as recorded: '2019',
    '2019-08', '2019-08-12' or '2019-08-12 06:00 UTC' (time_precision, else inferred)."""
    t, dt = _sim_val(r, "event_time"), _sim_val(r, "event_date")
    p = (_sim_val(r, "time_precision") or ("hour" if t else "day" if dt else "year")).lower()
    base = t or dt
    if base and p == "hour" and t:
        return t[:16] + " UTC"
    if base and p in ("day", "hour"):
        return base[:10]
    if base and p == "month":
        return base[:7]
    return str(sim_year(r))


def _sim_tip(window, r):
    """'<window>: would have activated in 2019 (simulation)', in every language (ATTRC)."""
    when = sim_when(r)
    return ATTRC("title", lambda w: f"{window}: " + w(
        "would have activated on {0} (simulation)" if len(when) > 7
        else "would have activated in {0} (simulation)").replace("{0}", when))


def sim_before_start(ss, valid_from):
    """(rows kept, n rows dropped, start year) for one version's simulated rows. A version's
    backtest is fixed before it is endorsed and real activations can only come after, so only
    rows dated strictly before the year the version took effect (valid_from) count as
    simulation; the years from then on show real activations only. Kept rows get `sim_year`."""
    s = valid_from if isinstance(valid_from, pd.Series) else pd.Series([valid_from])
    yrs = pd.to_datetime(s.astype(str), errors="coerce").dt.year.dropna()
    vf_y = int(yrs.max()) if len(yrs) else None
    if not len(ss):
        return ss.assign(sim_year=pd.Series(dtype="int64")), 0, vf_y
    ss = ss.assign(sim_year=[sim_year(r) for r in ss.itertuples()])
    if vf_y is None:
        return ss, 0, None
    keep = ss["sim_year"] < vf_y
    return ss[keep], int((~keep).sum()), vf_y


def version_start(df):
    """Each version's start, for ordering: valid_from, else the date its label gives ('2022' ->
    2022-01-01), so an undated version sits where its label says instead of first or last."""
    lab = df["version"].astype(str).str.extract(r"^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?")
    lab = pd.to_datetime(lab[0] + "-" + lab[1].fillna("01") + "-" + lab[2].fillna("01"), errors="coerce")
    return pd.to_datetime(df["valid_from"].astype(str), errors="coerce").fillna(lab)


def backtest_gaps(wv):
    """Years inside a version's analysis years that none of its windows could assess (D221): a
    year every window with gap years lists, when every window lists some."""
    if not len(wv) or "analysis_gap_years" not in wv.columns:
        return set()
    sets = [{int(y) for y in g} if g is not None and not isinstance(g, float) else set()
            for g in wv["analysis_gap_years"]]
    return set.intersection(*sets) if sets else set()


def backtest_span(ss, wv, vf_y):
    """(first, last, n or None) years a version's backtest analysed. The windows' analysis_start ..
    analysis_end when recorded, the end capped at the year before the version took effect
    (from then on only real activations count); else N analysed years (analysis_years)
    ending at the later of the last simulated year and the year before the version took
    effect; else the simulated years themselves. Always spans every simulated year kept.
    `ss` is sim_before_start's output (has sim_year); `wv` the version's d["windows"] rows."""
    def num(col):
        return (pd.to_numeric(wv[col], errors="coerce").dropna()
                if len(wv) and col in wv.columns else pd.Series(dtype=float))
    a0, a1, ny = num("analysis_start"), num("analysis_end"), num("analysis_years")
    smin = int(ss["sim_year"].min()) if len(ss) else None
    smax = int(ss["sim_year"].max()) if len(ss) else None
    if len(a1):
        y1 = int(a1.max()) if not vf_y else min(int(a1.max()), vf_y - 1)
    else:
        y1 = int(max(smax or 0, (vf_y - 1) if vf_y else 0))
    y0 = (int(a0.min()) if len(a0) else int(y1 - ny.max() + 1) if len(ny)
          else smin if smin is not None else y1)
    if smin is not None:
        y0, y1 = min(y0, smin), max(y1, smax)
    recorded = len(a0) or len(a1) or len(ny)   # n only when the analysis says how long it ran
    gaps = {y for y in backtest_gaps(wv) if y0 <= y <= y1} - ({int(y) for y in ss["sim_year"]} if len(ss) else set())
    return y0, y1, (y1 - y0 + 1 - len(gaps)) if recorded else None


def untested_windows(ss, wv, ev=None):
    """The windows of a version that were never backtested — no simulated year and no analysed
    period recorded — while another of its windows was: Vanuatu storm's readiness trigger ("not
    assessed", its document says), Nigeria flood's monitoring-only flash-flood trigger, Burkina
    Faso flood's deferred scenarios. An empty column for them would read as "never fired", so the
    backtest grid and the History page's timeline leave them out and the grid's note names them
    (owner, 2026-11-03: show when each specific trigger went off; leave out readiness, for which
    there is no information). Empty when no window of the version was backtested: the views say
    so already. `ss` is sim_before_start's output; `wv` the version's d["windows"] rows; `ev`
    its tested events (aa.backtest_event), when any."""
    if not len(wv):
        return set()
    names = {str(x) for x in wv["window_name"].dropna()}
    spanned = {str(r.window_name) for r in wv.itertuples()
               if pd.notna(getattr(r, "analysis_start", None)) or pd.notna(getattr(r, "analysis_end", None))}
    tested = (spanned | ({str(x) for x in ss["window_name"].dropna()} if len(ss) else set())
              | ({str(x) for x in ev["window_name"].dropna()} if ev is not None and len(ev) else set()))
    return (names - tested) if tested else set()


BT_EVENT_COLS = ["country_iso3", "hazard", "version", "window_name", "event_year", "event_label",
                 "met", "value", "unit", "source_note"]


def read_backtest_events(e):
    """aa.backtest_event: every event a version's backtest tested, met or not (D189). Empty on a
    DB the schema pass has not reached yet, so a build never depends on the table existing."""
    if pd.read_sql("SELECT to_regclass('aa.backtest_event') AS r", e)["r"].iloc[0] is None:
        return pd.DataFrame(columns=BT_EVENT_COLS)
    return pd.read_sql(
        """SELECT country_iso3, hazard, version::text AS version, window_name, event_year,
                  event_label, met, value::float AS value, unit, source_note
           FROM aa.backtest_event""", e)


def tested_rows(ev, ss, vf_y=None, where=""):
    """The backtest grid's rows for the events a version's backtest tested (owner, 2026-11-03:
    "include the full record we tested (i.e. including the storms we would NOT have activated
    for)"). `ev` is the version's aa.backtest_event rows, `ss` its simulated rows
    (sim_before_start's output). -> (rows, covered, units):
    rows {(year, label): {"fired": set, "na": set, "vals": {window: value}}} — "na" holds the
    windows the event could not be tested on (met NULL: no forecast record); covered, the
    (window, year) pairs whose simulated activation those rows already draw; units {window: unit}.
    Warns when a window's met years and its simulated years differ: the return periods count
    the simulated ones."""
    rows, units = {}, {}
    if not len(ev):
        return rows, set(), units
    for r in ev.itertuples():
        y = int(r.event_year)
        if vf_y and y >= vf_y:          # a backtest is fixed before the version takes effect
            continue
        w = str(r.window_name)
        x = rows.setdefault((y, str(r.event_label)), {"fired": set(), "na": set(), "vals": {}})
        if r.met is None or pd.isna(r.met):
            x["na"].add(w)
        elif bool(r.met):
            x["fired"].add(w)
        if r.value is not None and pd.notna(r.value):
            x["vals"][w] = float(r.value)
        if isinstance(r.unit, str) and r.unit.strip():
            units.setdefault(w, r.unit.strip())
    met = {(w, y) for (y, _), x in rows.items() for w in x["fired"]}
    sims = ({(str(r.window_name), int(r.sim_year)) for r in ss.itertuples()} if len(ss) else set())
    tested_w = {str(w) for w in ev["window_name"]}
    off = sorted(p for p in met ^ {s for s in sims if s[0] in tested_w})
    if off:
        print(f"  ? {where}: tested events and simulated activations disagree on {off}")
    return rows, met & sims, units


def sim_after_note(n, vf_y):
    """The small note under a backtest when rows dated after the version's start were left out."""
    return (f"{n} simulated row{'' if n == 1 else 's'} dated after the version's start ({vf_y} or later) "
            f"{'is' if n == 1 else 'are'} not shown: a version's backtest is fixed before it is endorsed, "
            f"and from then on only real activations count.") if n else ""


def _register_after_note(n, vf_y):
    """sim_after_note's sentence, registered in every language (looked up by tr / tr8)."""
    tmpl = ("{n} simulated row dated after the version's start ({y} or later) is not shown: a version's "
            "backtest is fixed before it is endorsed, and from then on only real activations count."
            if n == 1 else
            "{n} simulated rows dated after the version's start ({y} or later) are not shown: a version's "
            "backtest is fixed before it is endorsed, and from then on only real activations count.")
    def same(x):
        return {l: str(x) for l in ("en",) + i18n.LANGS}
    return i18n.add(sim_after_note(n, vf_y), tmpl, n=same(n), y=same(vf_y))


def _activation_blocks(d, c, h, version, umap):
    """(Historical activations grid, Actual activations table) for one framework."""
    import html as _h
    esc = lambda s: _h.escape(str(s))   # noqa: E731
    col = PAL[HAZARDS.index(h)] if h in HAZARDS else "#737373"
    sim = d["sim"][(d["sim"]["country_iso3"] == c) & (d["sim"]["hazard"] == h)].copy()
    sim["version"] = sim["version"].astype(str)
    fvm = d["fv_meta"][(d["fv_meta"]["country_iso3"] == c) & (d["fv_meta"]["hazard"] == h)]
    order = list(fvm.assign(_vf=pd.to_datetime(fvm["valid_from"], errors="coerce"))
                 .sort_values("_vf")["version"].astype(str))
    # the version whose backtest is shown: the current one, else the latest with a backtest
    _vm = lambda a, b: a == b or a.startswith(b) or b.startswith(a)   # noqa: E731 — 'YYYY' label vs dated page
    shown = next((sv for sv in set(sim["version"]) if version is not None and _vm(sv, str(version))), None)
    if shown is None and len(sim):
        vs = [v for v in order if v in set(sim["version"])] or sorted(set(sim["version"]))
        shown = vs[-1]
    ss = sim[sim["version"] == shown] if shown else sim.iloc[0:0]
    # only rows dated before the year the version took effect are simulation; from then on
    # the version is in use and only real activations count (sim_before_start)
    vf = fvm.loc[fvm["version"].astype(str) == str(shown), "valid_from"] if shown else fvm["valid_from"].iloc[0:0]
    ss, n_after, vf_y = sim_before_start(ss, vf)
    vf_txt = str(vf.dropna().astype(str).max())[:10] if len(vf.dropna()) else str(vf_y)
    win = d["windows"]
    wv = win[(win["country_iso3"] == c) & (win["hazard"] == h) & (win["version"].astype(str) == str(shown))]
    # every event the backtest tested, met or not (D189): one row each
    bte = d.get("bt_events")
    ev = (bte[(bte["country_iso3"] == c) & (bte["hazard"] == h) & (bte["version"].astype(str) == str(shown))]
          if bte is not None and len(bte) and shown else pd.DataFrame(columns=BT_EVENT_COLS))
    t_rows, covered, units = tested_rows(ev, ss, vf_y, f"{c} {h} {shown}")
    wins = sorted(set(ss["window_name"].dropna()) | set(wv["window_name"].dropna())
                  | set(ev["window_name"].dropna()))
    # backtest range: N analysed years ending at the later of the last simulated year and
    # the year before the version took effect
    n_years = None
    rows = {}   # (year, label) -> {'cell': [...], window: [...]}
    sim_years = set()   # years the historical simulation covers; others are greyed out
    use_years = set()   # from the version's start year: real activations only
    if len(ss) or n_after or t_rows:
        y0, y1, n_years = backtest_span(ss, wv, vf_y)
        labelled = ss[ss["event_label"].fillna("").astype(str) != ""]
        sim_years = set(range(y0, y1 + 1)) - backtest_gaps(wv)   # a year with no data is greyed out
        if vf_y:
            use_years = set(range(vf_y, max(vf_y, pd.Timestamp.now().year) + 1))
        for y in sorted(sim_years | use_years):
            if not (labelled["sim_year"] == y).any() and not any(k[0] == y for k in t_rows):
                rows[(y, "")] = {}
        num = lambda v: f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"   # noqa: E731
        for (y, lab), x in t_rows.items():
            cells = rows.setdefault((y, lab), {})
            for w in sorted(set(x["vals"]) | x["fired"] | x["na"]):
                val = (f" · {num(x['vals'][w])}" + (f" {units[w]}" if units.get(w) else "")
                       if w in x["vals"] else "")
                if w in x["na"]:
                    cells.setdefault("__na", {})[w] = ATTRC("title", lambda t, w=w, lab=lab: f"{w}, {lab}: "
                                                         + t("no record to test this trigger against"))
                elif w in x["fired"]:
                    cells.setdefault(w, []).append(
                        f"<span class='dot sim' style='background:{col}' "
                        + ATTRC("title", lambda t, w=w, y=y, val=val: f"{w}: " + t(
                            "would have activated in {0} (simulation)").replace("{0}", str(y)) + val)
                        + "></span>")
                else:
                    cells.setdefault("__tip", {})[w] = ATTRC("title", lambda t, w=w, val=val: f"{w}: "
                                                          + t("would not have activated") + val)
        for r in ss.itertuples():
            if (str(r.window_name), int(r.sim_year)) in covered:   # drawn on the tested event's row
                continue
            key = (int(r.sim_year), str(r.event_label) if isinstance(r.event_label, str) else "")
            rows.setdefault(key, {}).setdefault(r.window_name, []).append(
                f"<span class='dot sim' style='background:{col}' {_sim_tip(r.window_name, r)}></span>")
    # real activations, one entry per event with its funding rows
    act = d["act_all"][(d["act_all"]["country_iso3"] == c) & (d["act_all"]["hazard"] == h)].copy()
    wa = d["wact"][(d["wact"]["country_iso3"] == c) & (d["wact"]["hazard"] == h)]
    full = {(str(r.event_date), r.window_name): r.full_activation for r in wa.itertuples()}
    events = []
    for r in act.sort_values("event_date", ascending=False).itertuples():
        ed, wn = str(r.event_date), r.window_name
        wn = wn if isinstance(wn, str) else ""
        lk = _event_links(d, c, h, umap, ed, r.window_name, r.event_type)
        events.append(dict(date=ed, win=wn, typ=str(r.event_type),
                           label=r.event_label if isinstance(r.event_label, str) else "",
                           version=str(r.version) if pd.notna(r.version) else "", fund=lk["fund"],
                           ann=lk["ann"], cerf=lk["cerf"],
                           partial=full.get((ed, wn)) is False))
    # a window never backtested gets no column, unless a real activation sits on it
    untested = [w for w in wins if w in untested_windows(ss, wv, ev)
                and not any(_loose(w, ev["win"]) for ev in events)]
    wins = [w for w in wins if w not in untested]
    for ev in events:
        amt = "; ".join(f"{fund_label(x.fund_code)} {_m(x.amount_usd)}" for x in ev["fund"].itertuples()
                        if pd.notna(x.amount_usd))
        href, goes = _event_href(ev)
        vv = "" if ev["version"] is None or str(ev["version"]) in ("nan", "None", "NaT", "<NA>") else str(ev["version"])
        # no version = an ad hoc allocation: neither this version nor an earlier one
        ref = shown if shown is not None else (str(version) if version is not None else None)
        same = (not vv) or (ref is not None and _vm(vv, ref))   # no backtest: compare with the current version
        def tip(w, ev=ev, amt=amt, vv=vv, same=same, href=href, goes=goes):
            return (f"{ev['date']} · {ev['win'] or w(code_words(EVENT_TYPE_LABEL, ev['typ'], 'event type') or 'activation')} · {amt or w('amount not recorded')}"
                    + (" · " + w("non-framework allocation (no framework version)") if not vv else ""
                       if same else " · " + w("under version {0}").replace("{0}", vv))
                    + (" · " + w("partial activation") if ev["partial"] else "")
                    + (" · " + w("opens {0}").replace("{0}", w(goes)) if href else ""))
        mk = (f"<span class='dot {'real' if same else 'old'}'></span>")
        mk = (f"<a href='{esc(href)}' target='_blank' rel='noopener' {ATTRC('title', tip)}>{mk}</a>"
              if href else f"<span {ATTRC('title', tip)}>{mk}</span>")
        y = int(ev["date"][:4]) if ev["date"][:4].isdigit() else None
        if y is None:
            continue
        keys = [k for k in rows if k[0] == y]
        key = next((k for k in keys if ev["label"] and _loose(k[1], ev["label"])), None) \
            or next((k for k in keys if k[1] == ""), None)
        if key is None:
            key = (y, ev["label"] or ("activation" if keys else ""))   # 'activation': translated where shown
            rows.setdefault(key, {})
        wmatch = next((w for w in wins if _loose(w, ev["win"])), None)
        rows[key].setdefault(wmatch or "__cell", []).append(mk)
    # ---- the grid
    if not rows:
        hist = f"<p class='empty'>{T('No backtest and no activation recorded for this framework.')}</p>"
    else:
        head = "".join(f"<th>{esc(w)}</th>" for w in wins)
        use_tip = ("version {v} took effect {d}: from {y} on, real activations only "
                   "(its simulation covers the years before)") if use_years else ""

        def _use(y):   # the 'in use' tooltip of a year, in every language
            return ATTRC("title", lambda w: f"{y}: " + w(use_tip).format(v=shown, d=vf_txt, y=vf_y))
        body = ""
        for (y, lab) in sorted(rows, key=lambda k: (-k[0], k[1])):
            cells = rows[(y, lab)]
            inner = lambda w: "".join(cells.get(w, []))   # noqa: E731
            if y in use_years:
                tds = "".join(f"<td class='use' {_use(y)}>{inner(w)}</td>" for w in wins)
            elif y in sim_years or not sim_years:
                na, tip = cells.get("__na", {}), cells.get("__tip", {})
                tds = "".join(f"<td class='na' {na[w]}>{inner(w)}</td>" if w in na
                              else f"<td {tip[w]}>{inner(w)}</td>" if w in tip
                              else f"<td>{inner(w)}</td>" for w in wins)
            else:
                tds = "".join(f"<td class='na' {ATTR('title', '{y} is not covered by the historical simulation', y=y)}>{inner(w)}</td>"
                              for w in wins)
            lab_html = T(lab) if lab == "activation" else esc(lab)
            body += (f"<tr><td class='yr'>{y}{(' <span class=' + chr(39) + 'muted' + chr(39) + '>' + lab_html + '</span>') if lab else ''}"
                     + (f" <span class='usetag' {ATTRC('title', lambda w: w(use_tip).format(v=shown, d=vf_txt, y=vf_y))}>{T('in use')}</span>"
                        if y in use_years and not lab else "")
                     + f"{' ' + ''.join(cells.get('__cell', [])) if cells.get('__cell') else ''}</td>"
                     + tds + "</tr>")
        def vnote(w):
            if shown is None:
                return w("No backtest recorded for this framework — real activations only.") + " "
            return (w("Backtest of version {v}").format(v=f"<code>{esc(shown)}</code>")
                    + ("" if str(shown) == str(version) else " " + w("(the current version has no recorded backtest)"))
                    + (", " + w("{n} years analysed").format(n=int(n_years)) if n_years and pd.notna(n_years) else "")
                    + ("; " + w("the version took effect {d}, so from {y} on the rows show real activations only")
                       .format(d=esc(vf_txt), y=vf_y) if use_years else "") + ". "
                    + (esc(w(sim_after_note(n_after, vf_y))) + " " if n_after else "")
                    + (w("Not backtested, so no column: {w}.").format(w=esc(", ".join(untested))) + " "
                       if untested else "")
                    + (w("The {n} events the framework document lists from its backtest are shown, including "
                         "those that would not have activated.").format(n=len(t_rows)) + " "
                       + (w("Hover a cell for the trigger's value.") + " " if any(x["vals"] for x in t_rows.values()) else "")
                       if t_rows else ""))
        if n_after:   # the note, registered in every language (it is looked up above)
            _register_after_note(n_after, vf_y)
        hist = (f"<p class='meta'>{TBC(vnote)}"
                + TB("One row per year, newest first; a real activation whose window does not match a "
                     "column sits in the year cell. Markers link to the announcement or the CERF allocation.") + "</p>"
                f"<div class='xscroll'><table class='data hist'><thead><tr><th>{T('year')}</th>{head}</tr></thead><tbody>{body}</tbody></table></div>"
                f"<p class='legend'><span class='dot sim' style='background:{col}'></span> {T('would have activated (simulation)')} · "
                f"<span class='dot real'></span> {T('activated, money released')} · "
                f"<span class='dot old'></span> "
                + T("activated under an earlier version" if str(shown) == str(version) else "activated under a different version (hover for which)")
                + (f" · <span class='sw use'></span> {T('version in use: real activations only')}" if use_years else "")
                + (f" · <span class='sw na'></span> {T('no record to test this trigger against')}"
                   if any(x["na"] for x in t_rows.values()) else "")
                + "</p>")
    # ---- actual activations table
    if not events:
        actual = f"<p class='empty'>{T('No activation recorded.')}</p>"
    else:
        tr = ""
        for ev in events:
            fl = "<br>".join(
                f"{esc(fund_label(x.fund_code))}: {'' if pd.isna(x.amount_usd) else '$' + format(x.amount_usd, ',.0f')}"
                for x in ev["fund"].itertuples()) or f"<span class='muted'>{T('not recorded')}</span>"
            links = [f"<a href='{esc(u)}' target='_blank' rel='noopener'>CERF {esc(code)} ↗</a>"
                     for code, u in ev["cerf"] if u]
            links += [f"<span class='muted'>{esc(code)}</span>" for code, u in ev["cerf"] if not u]
            if ev["ann"]:
                links.append(f"<a href='{esc(ev['ann'])}' target='_blank' rel='noopener'>{T('announcement ↗')}</a>")
            vtag = ("" if (not ev["version"] or str(ev["version"]) == str(version))
                    else f" <span class='doctag' {ATTR('title', 'This activation happened under version {v}, an earlier version of the framework than the current one ({c}); its triggers and budget may differ.', v=ev['version'], c=version)}>{T('earlier version')}</span>")
            tr += (f"<tr><td>{esc(ev['date'])}</td><td>{esc(ev['version'])}{vtag}</td>"
                   f"<td>{esc(ev['win'])}{(' · ' + esc(ev['label'])) if ev['label'] else ''}"
                   f"{'' if ev['typ'] == 'framework_aa' or not code_words(EVENT_TYPE_LABEL, ev['typ'], 'event type') else ' <span class=' + chr(39) + 'muted' + chr(39) + '>(' + T(code_words(EVENT_TYPE_LABEL, ev['typ'], 'event type')) + ')</span>'}"
                   f"{' <span class=' + chr(39) + 'warn-tag' + chr(39) + '>' + T('partial') + '</span>' if ev['partial'] else ''}</td>"
                   f"<td>{fl}</td><td>{' · '.join(links)}</td></tr>")
        actual = ("<div class='xscroll'><table class='data acts'><colgroup><col style='width:10%'><col style='width:17%'>"
                  "<col style='width:28%'><col style='width:17%'><col style='width:28%'></colgroup>"
                  "<thead><tr>" + "".join(f"<th>{T(x)}</th>" for x in ("date", "version", "window", "funding", "links"))
                  + f"</tr></thead><tbody>{tr}</tbody></table></div>")
    return hist, actual


def _gh_url(ref):
    """'repo@branch:path' -> https://github.com/OCHA-DAP/<repo>/tree/<branch>/<path>."""
    import re
    m = re.match(r"^\s*([\w.\-/]+)@([^:]+):(.*)$", str(ref or ""))
    if not m:
        return None
    repo = m.group(1).split("/")[-1]
    return f"https://github.com/OCHA-DAP/{repo}/tree/{m.group(2).strip()}/{m.group(3).strip().lstrip('/')}"


def _validation_block(fvm, c, h, version):
    """Trigger validation & technical work: analysis_ref, framework doc, Drive folder."""
    import html as _h
    esc = lambda s: _h.escape(str(s))   # noqa: E731
    v = fvm[(fvm["country_iso3"] == c) & (fvm["hazard"] == h)].copy()
    v["_vf"] = pd.to_datetime(v["valid_from"], errors="coerce")
    v = v.sort_values("_vf")
    items = []
    cur = v[v["version"].astype(str) == str(version)]
    def _pick(col):
        x = cur[cur[col].notna() & (cur[col].astype(str).str.strip() != "")]
        if len(x):
            return x.iloc[-1], True
        x = v[v[col].notna() & (v[col].astype(str).str.strip() != "")]
        return (x.iloc[-1], False) if len(x) else (None, False)
    r, is_cur = _pick("analysis_ref")
    if r is not None:
        for ref in str(r["analysis_ref"]).split(";"):
            u = _gh_url(ref)
            lab = f"{T('Trigger analysis code')} — <code>{esc(ref.strip())}</code>"
            items.append((f"<a href='{esc(u)}' target='_blank' rel='noopener'>{lab} ↗</a>" if u else lab)
                         + ("" if is_cur else f" <span class='muted'>{TF('(version {v})', v=r['version'])}</span>"))
    r, is_cur = _pick("doc_url")
    if r is not None:
        t = (esc(r["doc_title"]) if isinstance(r["doc_title"], str) and r["doc_title"]
             else T("Framework document"))   # a document's own title stays as written
        items.append(f"<a href='{esc(r['doc_url'])}' target='_blank' rel='noopener'>{t} ↗</a>"
                     + ("" if is_cur else f" <span class='muted'>{TF('(version {v})', v=r['version'])}</span>"))
    if TRIGGER_VALIDATION_URL:
        items.append(f"<a href='{esc(TRIGGER_VALIDATION_URL)}' target='_blank' rel='noopener'>"
                     f"{T('Trigger validation folder (Drive) ↗')}</a>")
    body = ("<ul class='doclist'>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>" if items
            else f"<p class='empty'>{T('Technical documentation not yet linked.')}</p>")
    return (f"<h3 class='sub'>{T('Trigger validation & technical work')}</h3>" + body
            + f"<p class='meta'>{T('The full trigger validation will be published on this page in future.')}</p>")


def _status_words(st):
    """A framework's status (the tracking sheets' code, or the lifecycle when there is none) in
    words; None for one with no words (the badge is then left out, never the code)."""
    from landing import SHEET_STATUS_LABEL
    words = {**LIFE_LABEL, "retired": "retired", "pipeline": "no framework version yet",
             "no framework": "no framework", "no status": "no status", **SHEET_STATUS_LABEL}
    return code_words(words, st, "framework status")


def _role_words(x):
    """A partner role: a code in words, the document's own words as written."""
    x = str(x)
    is_code = x in PARTNER_ROLE_LABEL or re.fullmatch(r"[a-z]+(_[a-z]+)+", x)
    return code_words(PARTNER_ROLE_LABEL, x, "partner role") if is_code else x


def _source_words(src):
    """Where a version record came from, in words ('' for a source with none)."""
    src = current_source(src)
    if isinstance(src, str) and re.fullmatch(r"aa-team-\d{4}-\d{2}-\d{2}", src):
        src = "aa-team"
    w = code_words(VERSION_SOURCE_LABEL, src, "version source")
    return T(w) if w else ""


def _report_list(r):
    """'Anticipation Hub (2024, 2025), CPC (2025)': the reports a framework counts toward, in
    words (a report with none is left out)."""
    yrs = {}
    for x in r.itertuples():
        w = code_words(REPORT_CHANNEL_LABEL, x.channel, "report channel")
        if w:
            yrs.setdefault(w, set()).add(str(x.report_year))
    return ", ".join(f"{T(w)} ({', '.join(sorted(ys))})" for w, ys in sorted(yrs.items()))


def _no_framework_body(d, fw, c, h, umap, docs):
    """(kind, body) of the page of a pair with NO framework version (owner, 2026-10-30: "the
    'framework' pages for non-framework allocations are a bit weird … the page shouldn't just be
    the same format as a framework page"). No model, monitoring window, versions, backtest or
    pre-arranged chart: those belong to a framework. kind: 'allocations' (it received money
    without a framework: the allocations are listed), 'prearranged' (a fund has pre-arranged
    money for it outside a framework and released none yet, D223), 'tech' (OCHA technical
    support only), or 'none' (a pair the records hold with none of these, Madagascar plague).
    Money pre-arranged outside a framework is listed on either of the first two."""
    import html as _h
    esc = lambda x: _h.escape(str(x))   # noqa: E731
    a = d["act_all"][(d["act_all"]["country_iso3"] == c) & (d["act_all"]["hazard"] == h)]
    tech = bool(fw.get("technical_support")) if pd.notna(fw.get("technical_support")) else False
    pa = d.get("pre_adhoc")
    pa = pa[(pa["country_iso3"] == c) & (pa["hazard"] == h)] if pa is not None else []
    kind = "allocations" if len(a) else "prearranged" if len(pa) else "tech" if tech else "none"
    name = T(i18n.add(f"{fw['country_name']} — {hazard_word(h)}", "{country} — {hazard}",
                      country=i18n.country(c, fw["country_name"]), hazard=hazard_word(h)))
    badge = {"allocations": "non-framework allocations", "prearranged": "pre-arranged outside a framework",
             "tech": "technical support", "none": "no framework version recorded"}[kind]
    st = _status_words(fw.get("status")) if _has(fw.get("status")) else ""
    lead = {
        "allocations": T("Anticipatory-action money allocated for this hazard without a framework: no pre-agreed "
                         "trigger, plan or pre-arranged envelope stands behind it, so this page has no model, "
                         "monitoring window or versions. These allocations count on the Map and the Financing page "
                         "under the non-framework allocations layer."),
        "prearranged": T("Anticipatory-action money a fund has pre-arranged for this hazard outside a framework "
                         "and not yet released. No framework stands behind it, so this page has no model, "
                         "monitoring window or versions. It counts as pre-arranged money on the Map and the "
                         "Financing page while their non-framework allocations layer is on, and as released "
                         "money only once the fund releases it."),
        "tech": T("OCHA supports anticipatory action here technically, in general rather than for one hazard, "
                  "without a funding commitment from CERF or the Country and Regional Funds. No framework and "
                  "no allocation are behind it.") if h == "general" else
                T("OCHA supports a framework here technically, without a funding commitment from CERF or the "
                  "Country and Regional Funds. No framework version is recorded yet, and no money has been "
                  "allocated for this hazard."),
        "none": T("No framework version and no allocation are recorded for this hazard."),
    }[kind]
    extra = []
    if kind in ("allocations", "prearranged") and tech:
        extra.append(T("OCHA also supports a framework here technically, without a funding commitment."))
    if kind not in ("allocations", "prearranged") and st:
        extra.append(TC(lambda w: w("Status in the tracking sheets: {s}.").format(s=w(st))))
    # the allocations, newest first: what, the money by fund, people targeted, links
    rows, total, years = "", 0.0, set()
    for r in a.sort_values("event_date", ascending=False).itertuples():
        ed = str(r.event_date)
        lk = _event_links(d, c, h, umap, ed, r.window_name, r.event_type)
        fl = "<br>".join(f"{esc(fund_label(x.fund_code))}: {'' if pd.isna(x.amount_usd) else '$' + format(x.amount_usd, ',.0f')}"
                         for x in lk["fund"].itertuples()) or f"<span class='muted'>{T('not recorded')}</span>"
        total += float(lk["fund"]["amount_usd"].fillna(0).sum())
        if ed[:4].isdigit():
            years.add(int(ed[:4]))
        links = [f"<a href='{esc(u)}' target='_blank' rel='noopener'>CERF {esc(code)} ↗</a>" for code, u in lk["cerf"] if u]
        links += [f"<span class='muted'>{esc(code)}</span>" for code, u in lk["cerf"] if not u]
        if lk["ann"]:
            links.append(f"<a href='{esc(lk['ann'])}' target='_blank' rel='noopener'>{T('announcement ↗')}</a>")
        what = code_words(EVENT_TYPE_LABEL, r.event_type, "event type") or "non-framework allocation"
        lab = r.event_label if isinstance(r.event_label, str) and r.event_label else ""
        ppl = getattr(r, "people_targeted", None)
        if ppl is None or pd.isna(ppl):   # the allocation rows' figure, as the Map counts it
            fp = lk["fund"]["people_targeted"].dropna() if "people_targeted" in lk["fund"] else []
            ppl = float(fp.sum()) if len(fp) else None
        rows += (f"<tr><td>{esc(ed)}</td><td>{esc(lab) + ' ' if lab else ''}<span class='muted'>({T(what)})</span></td>"
                 f"<td>{fl}</td><td class='num'>{f'{int(ppl):,}' if ppl is not None and pd.notna(ppl) else '—'}</td>"
                 f"<td>{' · '.join(links)}</td></tr>")
    span = (f"{min(years)}–{max(years)}" if len(years) > 1 else str(min(years))) if years else "—"
    body = (f"<div class='card'><b>{name}</b> · <span class='badge b-new'>{T(badge)}</span>"
            f"<p style='margin:8px 0 0'>{lead}{''.join(' ' + x for x in extra)}</p></div>")
    if kind == "allocations":
        n = len(a)
        body += (f"<div class='tiles'>"
                 f"<div class='tile'><div class='v'>{n}</div><div class='l'>{T('allocation' if n == 1 else 'allocations')}</div></div>"
                 f"<div class='tile'><div class='v'>{_m(total) if total else '—'}</div><div class='l'>{T('allocated in total')}</div></div>"
                 f"<div class='tile'><div class='v'>{span}</div><div class='l'>{T('year' if len(years) == 1 else 'years')}</div></div></div>"
                 f"<div class='blk'><h2>{T('Allocations')}</h2>"
                 "<div class='xscroll'><table class='data acts'><thead><tr>"
                 + "".join(f"<th>{T(x)}</th>" for x in ("date", "allocation", "funding", "people targeted", "links"))
                 + f"</tr></thead><tbody>{rows}</tbody></table></div></div>")
    if len(pa):   # pre-arranged outside a framework, not yet released (D223): since when, the fund, the people
        import datetime as _dt
        today = _dt.date.today().isoformat()
        prows = ""
        for r in pa.sort_values("arranged_date", ascending=False).itertuples():
            ended = r.ended_date if isinstance(r.ended_date, str) and r.ended_date.strip() else None
            state = (T("pre-arranged, not yet released") if not ended or ended > today
                     else TF("no longer pre-arranged since {d}", d=esc(ended)))
            lab = r.event_label if isinstance(r.event_label, str) and r.event_label else ""
            ppl = r.people_targeted
            prows += (f"<tr><td>{esc(r.arranged_date)}</td><td>{esc(lab) or '—'}</td>"
                      f"<td>{esc(fund_label(r.fund_code))}: ${float(r.amount_usd):,.0f}</td>"
                      f"<td class='num'>{f'{int(ppl):,}' if ppl is not None and pd.notna(ppl) else '—'}</td>"
                      f"<td>{state}</td></tr>")
        body += (f"<div class='blk'><h2>{T('Pre-arranged, not yet released')}</h2>"
                 "<div class='xscroll'><table class='data acts'><thead><tr>"
                 + "".join(f"<th>{T(x)}</th>" for x in ("pre-arranged since", "purpose", "funding", "people targeted", "status"))
                 + f"</tr></thead><tbody>{prows}</tbody></table></div></div>")
    fd = _fw_docs(docs, c, h)
    if len(fd):
        body += (f"<div class='blk'><h2>{T('Documents')}</h2>"
                 f"<ul class='doclist'>{''.join(_doc_li(x) for x in fd.itertuples())}</ul></div>")
    body += (f"<p class='meta'><a href='index.html#{esc(c)}'>{T('See it on the Map →')}</a>"
             + (f" · <a href='dash-funding.html'>{T('Financing →')}</a>" if kind in ("allocations", "prearranged") else "")
             + f"</p><style>{DASH_CSS}</style>")
    return kind, body


def build_framework_pages(page, tbl, d, e=None):
    cur, ver, act = d["current"], d["versions"], d["activation"]
    # the pre-arranged series of the Financing page (funding_series): the current year is
    # pre-arranged now (prearranged_now, N activations allowed counted N times), past years as
    # reported — the sheets' June figure showed Cuba's 2026 as $4M against the map's $9M (2026-10-28).
    # A country with two live frameworks gets its Country and Regional Fund mirror allocations on a
    # 'multi' row, which no framework page shows (none today; the Financing page counts them by country)
    pre, cov = funding_series(d)[0], d["covered"]
    import figure_check
    rep, cal = d["report"], d["calendar"]
    split, env, win = d["split_all"], d["env_all"], d["windows"]
    docs, pt, sg = d["learning"], d["partners"], d["subgrant_aa"]
    urls = d["act_url"]
    umap = {(r.country_iso3, r.hazard, str(r.event_date), r.window_name): r.url
            for r in urls.itertuples()}
    try:
        trig = _kb_trigger_info(e, parts=True) if e is not None else {}
    except Exception as exc:
        print(f"  framework pages: KB trigger info unavailable ({exc.__class__.__name__})")
        trig = {}
    links = []
    for _i, fw in cur.sort_values("country_name").iterrows():
        c, h = fw["country_iso3"], fw["hazard"]
        slug = f"fw-{c.lower()}-{h}"
        # a pair with no framework version (Uganda flood, Zimbabwe drought…) gets a page of its own
        # kind (_no_framework_body): its allocations, or technical support, never a framework shell
        no_fw = ver[(ver["country_iso3"] == c) & (ver["hazard"] == h)].empty
        status = ("no framework" if no_fw else
                  next((x for x in (fw.get("lifecycle"), fw.get("status")) if _has(x)), "no status"))
        cur_v = fw["current_version"] if _has(fw.get("current_version")) else "—"
        links.append((fw["country_name"], h, status, slug, c))
        if no_fw:   # no framework: a page of its own kind, not a framework page's empty shell
            kind, body = _no_framework_body(d, fw, c, h, umap, docs)
            tmpl = ("{country} — technical support, {hazard}" if h == "general" and kind == "tech" else   # D202
                    "{country} {hazard} — " + {"allocations": "non-framework allocations",
                                               "prearranged": "pre-arranged outside a framework",
                                               "tech": "technical support",
                                               "none": "no framework version recorded"}[kind])
            page(f"{slug}.html", i18n.add(tmpl.format(country=fw["country_name"], hazard=hazard_word(h)), tmpl,
                                          country=i18n.country(c, fw["country_name"]), hazard=hazard_word(h)), body)
            continue
        version = (fw["latest_version"] if pd.notna(fw.get("latest_version"))
                   else fw["current_version"] if pd.notna(fw.get("current_version")) else None)
        kb_fw = fw["kb_framework"] if pd.notna(fw.get("kb_framework")) else None
        v = ver[(ver["country_iso3"] == c) & (ver["hazard"] == h)]
        a = act[(act["country_iso3"] == c) & (act["hazard"] == h)]
        p = pre[(pre["country_iso3"] == c) & (pre["hazard"] == h)
                & (pre["kind"] == "prearranged") & (pre["fund_code"] != "all")]
        r = rep[(rep["country_iso3"] == c) & (rep["hazard"] == h)]
        pc = cov[(cov["country_iso3"] == c) & (cov["hazard"] == h)]
        years = sorted(p["year"].unique())
        chart_data = {
            "years": [int(y) for y in years],
            "series": {
                fc: [float(p.loc[(p["year"] == y) & (p["fund_code"] == fc),
                                 "amount_usd"].sum()) for y in years]
                for fc in p["fund_code"].unique()
            },
        }
        # ---- Model: trigger line, windows / backtests of the current version, activations
        trig_line = trig.get((kb_fw, str(version))) if kb_fw and version else None
        w = win[(win["country_iso3"] == c) & (win["hazard"] == h)]
        wv = w[w["version"].astype(str) == str(version)] if version else w.iloc[0:0]
        wrows = "".join(
            f"<tr><td>{x.window_name}</td><td>{TD(x.basis) if pd.notna(x.basis) else ''}"
            f"{' · ' + T('all-in') if x.all_in is True else ''}</td>"
            f"<td>{T('triggered') + (f' ({x.triggered_on})' if pd.notna(x.triggered_on) else '') if x.triggered else T('not triggered')}</td>"
            f"<td class='num'>{_fmt_usd(x.allocation_usd)}</td>"
            f"<td class='num'>{TF('1-in-{n} yr', n=f'{x.return_period:.1f}') if pd.notna(x.return_period) else ''}</td>"
            f"<td class='num'>{f'{x.activation_prob*100:.0f}%' if pd.notna(x.activation_prob) else ''}</td>"
            f"<td class='num'>{TF('{n} in {y} yrs', n=int(x.n_activations), y=int(x.analysis_years)) if pd.notna(x.n_activations) and pd.notna(x.analysis_years) else ''}</td></tr>"
            for x in wv.sort_values("window_name").itertuples())
        hist_html, actual_html = _activation_blocks(d, c, h, version, umap)
        changes_html = _changes_block(d["fv_meta"], d["vpage"], c, h)
        valid_html = _validation_block(d["fv_meta"], c, h, version)
        # ---- Plan: people covered, agencies, the split vs the version envelope, partners
        s = split[(split["country_iso3"] == c) & (split["hazard"] == h)]
        sv = s[s["version"].astype(str) == str(version)] if version else s.iloc[0:0]
        split_note = ""
        split_version = version
        if not len(sv) and len(s):
            split_version = sorted(s["version"].astype(str).unique())[-1]
            sv = s[s["version"].astype(str) == split_version]
            split_note = (" <span class='muted' style='font-size:11px'>"
                          + TF("(split and envelope from version {v} — the current version has no split yet)", v=split_version)
                          + "</span>")
        # the envelope of the SAME version as the split, so the comparison is like for like
        ev = (env[(env["country_iso3"] == c) & (env["hazard"] == h)
                  & (env["version"].astype(str) == str(split_version))]
              if split_version else env.iloc[0:0])
        # by the one envelope rule (envelope_by_fund): Nigeria's 2026 "CBPF" and NHF rows are one $1M
        ebf = envelope_by_fund(ev, d["fund_names"])
        envelope = float(ebf["total_usd"].sum())
        envelope_cerf = float(ebf.loc[ebf["fund_code"] == "cerf", "total_usd"].sum())   # the part that counts N times
        # the Country or Regional Fund part an activation of this version released (pooled_spent):
        # in the version's envelope, no longer in pre-arranged now
        released_pool = (float(ebf.loc[ebf["fund_code"].astype(str).str.startswith(("cbpf", "rhpf")), "total_usd"].sum())
                         if (c, h, str(split_version)) in (d.get("pool_spent") or set()) else 0.0)
        n_apy = (d.get("act_factors") or {}).get((c, h, str(split_version)), 1)
        # the split is an earlier version's while the current one allows N activations: the
        # chart's current-year bar counts the current envelope N times (review of PR #58: Cuba)
        cur_apy = (d.get("act_factors") or {}).get((c, h, str(version)), 1)
        if split_note and cur_apy > 1:
            split_note += (" <span class='muted' style='font-size:11px'>"
                           + TF("The current version ({v}) can activate up to {n} times before it must be endorsed again: the chart, the map and the Financing page count its CERF envelope {n} times.", v=version, n=cur_apy)
                           + "</span>")
        cy_ = pd.Timestamp.now().year     # the cross-page figure check (build_site): this page's pre-arranged figures
        figure_check.KEY.setdefault("fw", {})[f"{c}|{h}"] = dict(
            chart_cy=(sum(v[chart_data["years"].index(cy_)] for v in chart_data["series"].values())
                      if cy_ in chart_data["years"] else 0),
            envelope=envelope, envelope_cerf=envelope_cerf, envelope_released=released_pool,
            envelope_version=split_version, apy=n_apy)
        split_total = float(sv["amount_usd"].sum())
        over = envelope > 0 and split_total > envelope * 1.01
        agencies = sorted(set(sv.loc[sv["agency"].notna(), "agency"]))
        srows = "".join(
            f"<tr><td>{x.window_name or ''}</td><td>{x.agency if pd.notna(x.agency) else ''}</td>"
            f"<td>{x.sector if pd.notna(x.sector) else ''}</td><td>{fund_label(x.fund_code)}</td>"
            f"<td class='num'>${x.amount_usd:,.0f}</td></tr>" for x in sv.itertuples())
        split_foot = (
            f"<tr><th colspan=4>{T('split total')}</th><th class='num'>${split_total:,.0f}</th></tr>"
            f"<tr><th colspan=4>{T('version envelope (pre-arranged)')}</th><th class='num'>"
            f"{f'${envelope:,.0f}' if envelope else '—'}"
            f"{'<span class=' + chr(39) + 'warn-tag' + chr(39) + '>' + TF('split exceeds envelope by {p}%', p=f'{(split_total/envelope - 1)*100:.0f}') + '</span>' if over else ''}"
            # a version that allows N activations: the map and the Financing page count it N times
            f"{' <span class=' + chr(39) + 'muted' + chr(39) + ' style=' + chr(39) + 'font-weight:400;font-size:11px' + chr(39) + '>' + TF('the CERF budget of one activation: this version can activate up to {n} times before it must be endorsed again, so the map and the Financing page count its CERF envelope {n} times', n=n_apy) + '</span>' if envelope and n_apy > 1 else ''}"
            # a Country or Regional Fund envelope an activation released: in the envelope, no longer committed
            f"{' <span class=' + chr(39) + 'muted' + chr(39) + ' style=' + chr(39) + 'font-weight:400;font-size:11px' + chr(39) + '>' + TF('of which {x} from a Country or Regional Fund, released by an activation: no longer counted as pre-arranged now', x=f'${released_pool:,.0f}') + '</span>' if released_pool else ''}</th></tr>")
        # budget by agency / by sector (bars) and agency -> sector (Sankey), same split rows
        split_js = [{"a": x.agency if isinstance(x.agency, str) and x.agency else "(agency not stated)",
                     "s": x.sector if isinstance(x.sector, str) and x.sector else "(sector not stated)",
                     "v": float(x.amount_usd)} for x in sv.itertuples() if pd.notna(x.amount_usd)]
        plan_charts = ("<div class='grid' style='margin-top:12px;grid-template-columns:repeat(auto-fit,minmax(min(100%,460px),1fr))'>"
                       f"<div class='panel'><h3>{T('Budget by agency')}</h3><div id='pAg'></div></div>"
                       f"<div class='panel'><h3>{T('Budget by sector')}</h3><div id='pSe'></div></div>"
                       f"<div class='panel' style='grid-column:1/-1'><h3>{T('Agency → sector')}</h3><div id='pSk'></div>"
                       "<div class='note'>" + TBF("From the split rows above (version {v}); a window-level split that repeats "
                       "the same money across alternative windows is summed as recorded — compare the split total with "
                       "the envelope.", v=split_version or "—") + "</div></div></div>") if split_js else ""
        vrows = "".join(
            f"<tr><td>{x.version}</td><td>{TD(x.kb_status) if pd.notna(x.kb_status) else ''}</td><td>{_source_words(x.source)}</td>"
            f"<td>{f'<a href={x.doc_url!r}>' + T('doc') + '</a>' if pd.notna(x.doc_url) else ''}</td>"
            f"<td style='max-width:340px'>{x.analysis_ref if pd.notna(x.analysis_ref) else ''}</td></tr>"
            for x in v.itertuples())
        rrows = _report_list(r)
        covered_txt = (f"{int(pc['people_covered'].iloc[0]):,}"
                       if not pc.empty else "—")
        # ---- Learning: the framework's documents
        fd = _fw_docs(docs, c, h)
        fd_html = (f"<ul class='doclist'>{''.join(_doc_li(x) for x in fd.itertuples())}</ul>"
                   if len(fd) else f"<div class='empty'>{T('no documents yet')}</div>")
        obs = fw.get("observed_status")
        derived_note = (
            " <span class='muted' style='font-size:11px'>"
            + TC(lambda w: w("(derived from the endorsed {v} version — sheets last said “{s}”)").format(
                 v=cur_v, s=w(_status_words(obs)))) + "</span>"
            if (pd.notna(obs) and obs != fw["status"] and not no_fw and _status_words(obs)
                and _has(fw.get("current_version"))) else "")
        fw_name = T(i18n.add(f"{fw['country_name']} — {hazard_word(h)}", "{country} — {hazard}",
                             country=i18n.country(c, fw["country_name"]), hazard=hazard_word(h)))
        st_raw = fw['status'] if _has(fw.get('status')) and not no_fw else status
        body = f"""
<div class='card'><b>{fw_name}</b> ·
{f"<span class='badge b-new'>{T(_status_words(st_raw))}</span>" if _status_words(st_raw) else ''}{derived_note}
{T('current version:')} <code>{cur_v}</code>
· {T('people covered:')} <b>{covered_txt}</b><br>
{T('Monitoring window:')} {_cal_strip(cal, c, h)}</div>
{changes_html}
<div class='blk'><h2>{T('Model')}</h2>
<p class='meta'>{(T('Trigger:') + ' ' + TC(lambda w: _trigger_line(trig_line, w))) if trig_line else T('No structured trigger information for this version yet — see the framework document.')}</p>
<h3 class='sub'>{TF('Windows and backtests (version {v})', v=version or '—')}</h3>
<section><div class='scroll' style='max-height:260px'><table class='data'><thead>
<tr>{''.join(f'<th>{T(x)}</th>' for x in ('window', 'basis', 'state', 'budget', 'return period', 'annual prob.', 'backtest'))}</tr></thead>
<tbody>{wrows or '<tr><td colspan=7 class="empty">' + T('no windows registered for this version') + '</td></tr>'}</tbody></table></div></section>
<h3 class='sub'>{T('Actual activations')}</h3>
<section>{actual_html}</section>
<h3 class='sub'>{T('Historical activations')}</h3>
<section>{hist_html}</section>
{valid_html}</div>
<div class='blk'><h2>{T('Activities')}</h2>
<div class='tiles'>
 <div class='tile'><div class='v'>{covered_txt}</div><div class='l'>{T('people covered (latest figure)')}</div></div>
 <div class='tile'><div class='v'>{len(agencies) or '—'}</div><div class='l'>{TF('agencies with a budget line: {list}', list=', '.join(agencies)) if agencies else T('agencies with a budget line')}</div></div>
</div>
<h3 class='sub'>{T('Agency × sector split')}{split_note}</h3>
<section><div class='scroll' style='max-height:360px'><table class='data'><thead>
<tr>{''.join(f'<th>{T(x)}</th>' for x in ('window', 'agency', 'sector', 'fund', 'USD'))}</tr></thead>
<tbody>{srows or '<tr><td colspan=5 class="empty">' + T('no split recorded') + '</td></tr>'}</tbody>
<tfoot>{split_foot}</tfoot></table></div></section>
{plan_charts}
{_partners_block(pt, sg, c, h, version)}</div>
<div class='blk'><h2>{T('Financing')}</h2>
<div class='grid'>
<div class='panel'><h3>{T('Pre-arranged funding in place, by year × fund')}</h3><div class='note'>{T('The envelope in place each year — a stock, so the bars are not added up.')}</div><canvas id='pf' height='230'></canvas></div>
<div class='panel'><h3>{T('Versions (endorsed documents)')}</h3>
<div class='scroll' style='max-height:230px'><table class='data'><thead>
<tr>{''.join(f'<th>{T(x)}</th>' for x in ('version', 'status', 'source', 'doc', 'analysis'))}</tr></thead>
<tbody>{vrows or '<tr><td colspan=5>' + T('none registered') + '</td></tr>'}</tbody></table></div></div>
</div>
<p class='meta'>{T('Counted in reports:')} {rrows or '—'}</p></div>
<div class='blk'><h2>{TF('Learning · {n} document', n=len(fd)) if len(fd) == 1 else TF('Learning · {n} documents', n=len(fd))}</h2>
{fd_html}</div>
<script src="chart.umd.js"></script>
<script src="sankey.js"></script>
<script>window.FD = {json.dumps(chart_data)}; window.SPLIT = {json.dumps(split_js)}; window.REGIONAL_FUNDS = {json.dumps(sorted(REGIONAL_FUNDS))};</script>
<script>{DASH_JS}
const ds = Object.entries(FD.series).map(([fc,vals],i)=>({{label:fundName(fc),data:vals,
  backgroundColor:FUND_COLORS[fundType(fc)]||PAL[i]}}));
if(FD.years.length) mkChart('pf','bar',FD.years,ds,{{stacked:true, totals:true}});
else document.getElementById('pf').outerHTML='<p class="meta">' + {json.dumps(T("no funding rows"))} + '</p>';
function drawSplit(){{   // again on a language switch (the two placeholders, the charts' labels)
  if(!(SPLIT.length && window.sankeySVG)) return;
  // the records' agency and sector labels as recorded; our two placeholders translated
  const lab = x => (x === '(agency not stated)' || x === '(sector not stated)') ? tr8(x) : x;
  const bars = k => {{ const g = groupSum(SPLIT, r=>r[k], r=>r.v);
    return Object.keys(g).sort((a,b)=>g[b]-g[a]).map(x=>({{label:lab(x), v:g[x]}})); }};
  const AG = bars('a'), SE = bars('s');
  document.getElementById('pAg').innerHTML = hbarsSVG(AG, {{width:460, fmt:money, labelW:130, colorBy:'a', label:tr8('budget by agency')}});
  document.getElementById('pSe').innerHTML = hbarsSVG(SE, {{width:460, fmt:money, labelW:130, color:'#737373', label:tr8('budget by sector')}});
  const L = {{}}; SPLIT.forEach(r=>{{ const k='a:'+lab(r.a)+'|s:'+lab(r.s); L[k]=(L[k]||0)+r.v; }});
  document.getElementById('pSk').innerHTML = sankeySVG({{
    columns:[AG.map(x=>({{id:'a:'+x.label,label:x.label}})), SE.map(x=>({{id:'s:'+x.label,label:x.label}}))],
    links:Object.entries(L).map(([k,v])=>{{ const [s,t]=k.split('|'); return {{s,t,v}}; }}),
    width:900, height:Math.max(110, Math.max(AG.length,SE.length)*26), fmt:money, labelW:150,
    label:tr8('pre-arranged budget from agency to sector')}});
}}
drawSplit();
document.addEventListener('aalang', drawSplit);
</script>
<style>{DASH_CSS}</style>"""
        tmpl = "{country} {hazard} — framework"
        title = i18n.add(tmpl.format(country=fw["country_name"], hazard=hazard_word(h)), tmpl,
                         country=i18n.country(fw["country_iso3"], fw["country_name"]), hazard=hazard_word(h))
        page(f"{slug}.html", title, body)
    return links


def _fmt_usd(v):
    """$2.3M, $800k, $500: halves round up, as the Map's money() does in the page (Python's own
    formatting rounds 2.25 to 2.2, the page's to 2.3)."""
    if v is None or pd.isna(v):
        return ""
    from decimal import ROUND_HALF_UP, Decimal
    v = float(v)
    def r(x, q):   # the float's exact binary value, as toFixed() reads it: 1.15 -> 1.1, 2.25 -> 2.3
        return Decimal(x).quantize(Decimal(q), ROUND_HALF_UP)
    return f"${r(v / 1e6, '0.1')}M" if v >= 1e6 else f"${r(v / 1e3, '1')}k" if v >= 1e3 else f"${r(v, '1')}"


def _st(status, kind="fw"):
    if status is None or pd.isna(status):
        return ""
    cls = ("st-on" if status in ("active", "activated_implementing", "endorsed")
           else "st-dev" if ("development" in status or "conversation" in status
                            or status == "under_revision")
           else "st-off")
    return f"<span class='st {cls}'>{status.replace('_', ' ')}</span>"


def _kb_trigger_info(e, parts=False):
    """Structured trigger info per (kb_framework, version) from aa.version_page: the English
    line, or (parts=True) its parts — basis, indicators, months — for _trigger_line()."""
    from ds_aa_tracking.kb_pages import load_version_pages

    out = {}
    for (fw, ver), pg in load_version_pages(e).items():
        fm = pg["fm"]
        tf = fm.get("trigger_facets") or {}
        mp = fm.get("monitoring_period") or {}
        months = [m for m in (mp.get("months") or []) if isinstance(m, int) and 1 <= m <= 12]
        x = (str(tf["basis"]) if tf.get("basis") else None,
             ", ".join(map(str, tf["indicators"])) if tf.get("indicators") else None, months)
        if any(x):
            out[(fw, ver)] = x if parts else _trigger_line(x)
    return out


def _trigger_line(x, w=lambda s: s):
    """'forecast · SEAS5-precip · monitored MAMJAS' (w: the words in one language; the
    indicators as recorded; the month initials of that language)."""
    basis, ind, months = x
    names = w("JFMAMJJASOND")
    bits = [w(basis) if basis else None, ind,
            w("monitored {m}").format(m="".join(names[m - 1] for m in months)) if months else None]
    return " · ".join(b for b in bits if b)


# ------------------------------------------------------------------ entry form
FORM_CSS = """
.form-card { background:#FFFFFF; border:1px solid #E3EDF6; border-radius:8px;
  padding:16px 20px; margin:14px 0; }
.form-card h3 { margin:0 0 4px; font-size:14.5px; }
.form-card .hint { color:#737373; font-size:11.5px; margin:0 0 10px; }
.frow { display:flex; gap:12px; flex-wrap:wrap; margin:8px 0; }
.frow label { display:flex; flex-direction:column; gap:3px; font-size:11.5px;
  color:#4D4D4D; font-weight:600; }
.frow input, .frow select, .frow textarea { padding:6px 9px; border:1px solid #BFBFBF;
  border-radius:5px; font-size:13px; font-family:inherit; min-width:160px; }
.frow textarea { min-width:420px; min-height:52px; }
.months { display:flex; gap:4px; }
.months span { width:26px; height:26px; display:grid; place-items:center;
  border:1px solid #BFBFBF; border-radius:5px; font-size:11px; cursor:pointer;
  user-select:none; }
.months span.on { background:#27833A; color:#FFFFFF; border-color:#27833A; }
.rep { background:#F2F2F2; border-radius:8px; padding:8px 12px; margin:8px 0; }
button.small { padding:4px 10px; border:1px solid #BFBFBF; border-radius:5px;
  background:#FFFFFF; cursor:pointer; font-size:12px; }
button.primary { padding:8px 18px; border:0; border-radius:6px; background:#004987;
  color:#FFFFFF; font-size:14px; cursor:pointer; }
#payload { background:#262626; color:#CEE3A0; padding:14px; border-radius:8px;
  font-size:11.5px; overflow-x:auto; display:none; }
.dummy-banner { background:#FAF0BB; border:1px solid #F8E66B; color:#815017;
  border-radius:6px; padding:9px 14px; font-size:12.5px; margin:10px 0; }
"""


def build_entry(page, d, e):
    """Unified data entry (entry.html): optional PDF upload -> Claude extraction
    via the chd-ds-aa-extract proxy (spinner) -> full prefilled form (version
    fields, per-fund totals, windows with triggers and per-window per-fund
    funding) -> live per-field diff against the DB -> Save writes straight to
    aa.entered_* through the proxy, with every field change audited; the same save
    upserts the version into aa.framework_version (entered wins). Heuristic pdf.js
    detection remains the no-proxy fallback."""
    import os as _os
    from pathlib import Path as _P

    token_file = _P(__file__).parents[1] / ".extract_token"
    extract_token = _os.environ.get("EXTRACT_TOKEN", "").strip() or (
        token_file.read_text().strip() if token_file.exists() else "")
    if not extract_token:
        print("  WARNING: no .extract_token / EXTRACT_TOKEN — proxy calls will 401")

    cur = d["current"].sort_values("country_name")
    ver = d["versions"]
    funds = pd.read_sql("SELECT fund_code, name FROM aa.fund ORDER BY fund_code", e)
    fw = [{"iso3": r.country_iso3, "hazard": r.hazard,
           "label": f"{r.country_name} — {r.hazard}",
           "names": [r.country_name],
           "versions": sorted(ver.loc[(ver.country_iso3 == r.country_iso3)
                                      & (ver.hazard == r.hazard), "version"].tolist())}
          for r in cur.itertuples()]
    data = {"frameworks": fw, "funds": funds.to_dict("records")}
    body = r"""
<div class='card'><b>Framework data entry</b> — the one place frameworks are entered
or corrected. Drop an endorsed framework PDF and Claude fills the form (country,
version, validity, per-fund totals, every window with its trigger statement and
funding); or fill it by hand. If the version already exists, the page shows a
<b>field-by-field diff against the database</b> — overwrite what the document
corrects, keep what the database already has right. <b>Save writes straight to the
DB</b> (<code>aa.entered_*</code>, every change audited with who/when/old/new);
entered values win over what the registry held.
Status updates are rows of the <a href='admin.html#framework_status'>framework status table</a>.</div>

<div class='form-card' id='drop' style='border:2px dashed #64BDEA; text-align:center;
     padding:34px; cursor:pointer'>
 <div style='font-size:15px; font-weight:600'>Drop a framework PDF here, or click to choose — or skip and fill the form manually</div>
 <div class='hint' style='margin-top:6px'>sent only to the team extraction service · max 32&nbsp;MB / 100 pages</div>
 <input type='file' id='file' accept='application/pdf' style='display:none'>
</div>

<div id='progress' class='muted' style='margin:8px 0'></div>
<div id='spin' style='display:none; margin:14px 0; align-items:center; gap:12px'>
 <div class='spinner'></div><div id='spintext' class='muted'>Claude is reading the document…</div>
</div>

<div class='form-card' id='entry'>
 <h3>Framework version <span class='hint' id='exmeta'></span></h3>
 <div class='frow'>
  <label>Country <select id='dc'></select></label>
  <label id='dcNew' style='display:none'>ISO3 <input id='dcIso' size='4' maxlength='3' style='text-transform:uppercase'></label>
  <label>Hazard <select id='dh'></select></label>
  <label>Version / endorsement date <input type='date' id='dd'></label>
  <label>Endorsed by <select id='de'>
    <option value=''>— unknown —</option>
    <option value='erc'>ERC (major version)</option>
    <option value='cerf_secretariat'>CERF secretariat (minor revision)</option>
  </select></label>
 </div>
 <div class='frow'>
  <label>Title <input id='dt' style='min-width:420px'></label>
  <label>Document URL <input id='du' style='min-width:360px' placeholder='ReliefWeb / UNOCHA link'></label>
 </div>
 <div class='frow'>
  <label>Valid until <input type='date' id='dv'></label>
  <label>Validity source <select id='dvs'>
    <option value=''>—</option><option>doc-stated</option>
    <option>convention</option><option>inherited</option>
  </select></label>
  <label>Window rollup <select id='dr'>
    <option value=''>— unknown —</option>
    <option value='additive'>additive — every window can activate; total = sum</option>
    <option value='exclusive'>exclusive — either/or; each can draw the pot</option>
    <option value='capped'>capped — windows sum past the envelope</option>
  </select></label>
  <label>Supersedes <input id='ds' size='12' placeholder='YYYY[-MM[-DD]]'></label>
 </div>
 <div class='frow'><label style='flex:1'>Note <input id='dn' style='min-width:420px'></label></div>

 <h3 style='margin-top:14px'>Pre-arranged totals per fund
   <button onclick='addVFund()' style='margin-left:10px'>+ add fund</button></h3>
 <div class='hint'>The explicit stated total per fund — entered, never derived from windows.</div>
 <div id='vfund'></div>

 <h3 style='margin-top:14px'>Windows &amp; triggers
   <button onclick='addWindow()' style='margin-left:10px'>+ add window</button></h3>
 <div id='windows'></div>

 <div id='diffpane'></div>

 <div class='frow' style='margin-top:14px; align-items:center'>
  <label>Entered by <input id='by' size='16' placeholder='your name' required></label>
  <button class='primary' onclick='save()'>Save to database</button>
  <a class='btn-sec' href='#' onclick='downloadJson(); return false'>Download JSON</a>
 </div>
 <div id='result'></div>
</div>

<script src="pdf.min.js"></script>
<script>window.G = __DATA__;
window.PROXY = '__PROXY__'; window.SITE_TOKEN = '__TOKEN__';</script>
<script>
pdfjsLib.GlobalWorkerOptions.workerSrc = 'pdf.worker.min.js';
const HAZ = {
  drought: ['drought','sécheresse','secheresse','sequia','sequía','dry spell'],
  flood: ['flood','inondation','monsoon','riverine','crue'],
  storm: ['cyclone','typhoon','hurricane','tropical storm','tempête','ouragan'],
  cholera: ['cholera','choléra'],
};
const HAZARDS = ['drought','flood','storm','cholera','plague','locusts','other'];
const VFIELDS = {doc_title:'dt', doc_url:'du', endorsed_by:'de', valid_until:'dv',
  valid_until_source:'dvs', window_rollup:'dr', supersedes:'ds', note:'dn'};
const WFIELDS = ['basis','trigger_statement','monitoring_period'];
let cur = null;        // GET /framework response for the selected framework
let matched = null;    // version label in the DB this entry matches
let curHash = null;
let fileHashHits = JSON.parse(localStorage.getItem('ingestHashes')||'{}');
document.getElementById('by').value = localStorage.getItem('enteredBy') || '';

const drop = document.getElementById('drop'), fileEl = document.getElementById('file');
drop.onclick = () => fileEl.click();
drop.ondragover = e => { e.preventDefault(); drop.style.background='#E3EDF6'; };
drop.ondragleave = () => drop.style.background='';
drop.ondrop = e => { e.preventDefault(); drop.style.background='';
  if(e.dataTransfer.files[0]) handle(e.dataTransfer.files[0]); };
fileEl.onchange = () => fileEl.files[0] && handle(fileEl.files[0]);

async function api(path, opts){
  const hdrs = () => {
    const h = {...(opts && opts.headers || {}), 'x-site-token': SITE_TOKEN};
    const et = localStorage.getItem('editorToken');
    if(et) h['x-editor-token'] = et;
    return h;
  };
  let r = await fetch(PROXY + path, {...opts, headers: hdrs()});
  if(r.status === 401){
    const et = prompt('Editor token required (ask Tristan) — saved in this browser:');
    if(et){ localStorage.setItem('editorToken', et.trim());
            r = await fetch(PROXY + path, {...opts, headers: hdrs()}); }
  }
  return r;
}
function showSpin(on, txt){
  document.getElementById('spin').style.display = on ? 'flex' : 'none';
  if(txt) document.getElementById('spintext').textContent = txt;
}
function fundDatalist(){
  const dl = document.createElement('datalist'); dl.id = 'fundlist';
  G.funds.forEach(f=>{ const o = document.createElement('option');
    o.value = f.fund_code; o.label = f.name || f.fund_code; dl.appendChild(o); });
  ['cofinancing','other'].forEach(v=>{ const o = document.createElement('option');
    o.value = v; dl.appendChild(o); });
  document.body.appendChild(dl);
}
function initSelects(){
  const dsel = document.getElementById('dc'), hsel = document.getElementById('dh');
  if(dsel.options.length) return;
  [...new Map(G.frameworks.map(f=>[f.iso3, f.names[0]])).entries()]
    .sort((a,b)=>a[1].localeCompare(b[1]))
    .forEach(([iso,nm])=>dsel.appendChild(new Option(`${nm} (${iso})`, iso)));
  dsel.appendChild(new Option('— other / new country —', 'NEW'));
  HAZARDS.forEach(h=>hsel.appendChild(new Option(h,h)));
  dsel.onchange = () => {
    document.getElementById('dcNew').style.display = dsel.value==='NEW' ? '' : 'none';
    refreshCurrent();
  };
  hsel.onchange = refreshCurrent;
  document.getElementById('dd').onchange = refreshCurrent;
  fundDatalist();
  addVFund(); addWindow();
}
initSelects();

function isoNow(){
  const v = document.getElementById('dc').value;
  return v==='NEW' ? document.getElementById('dcIso').value.toUpperCase() : v;
}

// ------------------------------------------------------------- dynamic rows
function fundRow(container, f, withAmountLabel){
  const div = document.createElement('div');
  div.className = 'frow fundrow';
  div.innerHTML = `
   <label>Fund <input class='ff' list='fundlist' size='12'></label>
   <label>Financier <input class='fi' size='14' placeholder='if cofinancing'></label>
   <label>${withAmountLabel} USD <input class='fa' size='12'></label>
   <button class='fdel'>remove</button>`;
  div.querySelector('.ff').value = (f && f.fund_code) || '';
  div.querySelector('.fi').value = (f && f.financier) || '';
  div.querySelector('.fa').value = (f && f.amount != null) ? f.amount : '';
  div.querySelector('.fdel').onclick = () => div.remove();
  container.appendChild(div);
}
function addVFund(f){ fundRow(document.getElementById('vfund'),
  f && f.fund_code !== undefined ? f : null, 'Total'); }
function addWindow(w){
  w = w && w.window_name !== undefined ? w : {};
  const div = document.createElement('div');
  div.className = 'wrow';
  div.innerHTML = `
   <div class='frow'>
    <label>Window <input class='wn' size='18'></label>
    <label>Basis <select class='wb'><option value=''>—</option>
      <option>observational</option><option>forecast</option><option>mixed</option></select></label>
    <label>Monitoring period <input class='wm' size='16'></label>
    <button class='wdel' style='align-self:flex-end'>remove window</button>
   </div>
   <label style='display:block'>Trigger statement
    <textarea class='wt' rows='2' style='width:100%; box-sizing:border-box'></textarea></label>
   <div class='hint' style='margin-top:6px'>Window funding per fund
    <button class='wfadd small'>+ add</button></div>
   <div class='wfund'></div>`;
  div.querySelector('.wn').value = w.window_name || '';
  div.querySelector('.wb').value = w.basis || '';
  div.querySelector('.wm').value = w.monitoring_period || '';
  div.querySelector('.wt').value = w.trigger_statement || '';
  div.querySelector('.wdel').onclick = () => div.remove();
  const wf = div.querySelector('.wfund');
  div.querySelector('.wfadd').onclick = () => fundRow(wf, null, 'Amount');
  (w.funding || []).forEach(f => fundRow(wf, f, 'Amount'));
  document.getElementById('windows').appendChild(div);
}

// ------------------------------------------------------------- extraction
function mapFund(f, iso){
  const code = (f.fund || '').toLowerCase();
  if(code === 'cbpf'){
    const c = 'cbpf-' + iso.toLowerCase();
    if(G.funds.some(x=>x.fund_code===c)) return c;
  }
  if(code === 'rhpf'){
    const hit = G.funds.find(x=>x.fund_code.startsWith('rhpf') &&
      x.fund_code.endsWith(iso.toLowerCase()));
    if(hit) return hit.fund_code;
  }
  return code;
}

async function handle(f){
  const prog = document.getElementById('progress');
  document.getElementById('result').innerHTML = '';
  if(f.size > 32*1024*1024){ prog.textContent = 'file exceeds 32 MB — extraction service cap'; return; }
  const buf = await f.arrayBuffer();
  curHash = [...new Uint8Array(await crypto.subtle.digest('SHA-256', buf))]
    .map(b=>b.toString(16).padStart(2,'0')).join('');
  prog.textContent = `${f.name} · ${(f.size/1e6).toFixed(1)} MB · sha256 ${curHash.slice(0,12)}…` +
    (fileHashHits[curHash] ? ` · previously processed as ${fileHashHits[curHash]}` : '');
  const t0 = Date.now();
  showSpin(true, 'Claude is reading the document…');
  try {
    const b64 = await new Promise((res, rej) => {
      const r = new FileReader();
      r.onload = () => res(r.result.split(',')[1]);
      r.onerror = rej;
      r.readAsDataURL(f);
    });
    const resp = await api('/extract', {
      method: 'POST',
      headers: {'content-type':'application/json'},
      body: JSON.stringify({pdf_base64: b64, model: 'claude-opus-5'}),
    });
    const out = await resp.json();
    if(!resp.ok || !out.ok) throw new Error(out.error || `service returned ${resp.status}`);
    showSpin(false);
    document.getElementById('exmeta').textContent =
      `— extracted by ${out.model} in ${((Date.now()-t0)/1000).toFixed(0)}s; correct anything that's wrong`;
    fillForm(out.data);
  } catch(err) {
    showSpin(false);
    prog.textContent += ` · AI extraction unavailable (${err.message}) — heuristic detection instead`;
    await heuristic(buf, f.name);
  }
  refreshCurrent();
}

function setVal(id, v){ document.getElementById(id).value = v == null ? '' : v; }
function fillForm(x){
  const dsel = document.getElementById('dc');
  const iso = (x.country_iso3||'').toUpperCase();
  if([...dsel.options].some(o=>o.value===iso)) dsel.value = iso;
  else { dsel.value = 'NEW'; document.getElementById('dcNew').style.display='';
         setVal('dcIso', iso); }
  setVal('dh', x.hazard || 'other');
  setVal('dd', (x.version_date||'').slice(0,10));
  setVal('dt', x.doc_title); setVal('du', x.doc_url);
  setVal('de', (x.endorsed_by==='unknown'?'':x.endorsed_by));
  setVal('dv', (x.valid_until||'').slice(0,10));
  setVal('dvs', (x.valid_until_source==='unknown'?'':x.valid_until_source));
  setVal('dr', (x.window_rollup==='unknown'?'':x.window_rollup));
  setVal('ds', x.supersedes); setVal('dn', x.note);
  document.getElementById('vfund').innerHTML = '';
  (x.version_funding || []).forEach(f => addVFund(
    {fund_code: mapFund(f, iso), financier: f.financier, amount: f.total_usd}));
  if(!(x.version_funding||[]).length) addVFund();
  document.getElementById('windows').innerHTML = '';
  (x.windows && x.windows.length ? x.windows : [{}]).forEach(w => addWindow({
    ...w, funding: (w.funding||[]).map(f =>
      ({fund_code: mapFund(f, iso), financier: f.financier, amount: f.amount_usd}))}));
}

async function heuristic(buf, fname){
  let text = '';
  try {
    const pdf = await pdfjsLib.getDocument({data: buf.slice(0)}).promise;
    const n = Math.min(pdf.numPages, 8);
    for(let i=1;i<=n;i++){
      const pg = await pdf.getPage(i);
      const tc = await pg.getTextContent();
      text += tc.items.map(x=>x.str).join(' ') + '\n';
    }
  } catch(err) { /* fill manually */ }
  const t = (text + ' ' + fname).toLowerCase();
  let best = null, bestN = 0;
  G.frameworks.forEach(f => f.names.forEach(nm => {
    const n = t.split(nm.toLowerCase()).length - 1;
    if(n > bestN) { best = f.iso3; bestN = n; }
  }));
  let bh = null, bhN = 0;
  for(const [h, kws] of Object.entries(HAZ)){
    const n = kws.reduce((a,k)=>a + (t.split(k).length - 1), 0);
    if(n > bhN) { bh = h; bhN = n; }
  }
  fillForm({country_iso3: best || '', hazard: bh || 'other',
    doc_title: (text.split('\n')[0]||'').trim().slice(0,120) || fname.replace(/\.pdf$/i,''),
    windows: []});
}

// ------------------------------------------------------------- live diff
async function refreshCurrent(){
  const iso = isoNow(), hz = document.getElementById('dh').value;
  const pane = document.getElementById('diffpane');
  if(!/^[A-Z]{3}$/.test(iso) || !hz){ pane.innerHTML=''; return; }
  try {
    const r = await api(`/framework?iso3=${iso}&hazard=${hz}`);
    cur = await r.json();
    if(!r.ok || !cur.ok) throw new Error(cur.error || r.status);
  } catch(err) {
    pane.innerHTML = `<div class='dummy-banner'>live DB check unavailable (${err.message}) — you can still save; the diff just can't be shown</div>`;
    cur = null; matched = null; return;
  }
  renderDiff();
}

function matchVersion(){
  const vd = document.getElementById('dd').value;
  if(!cur || !vd) return null;
  const exact = cur.versions.find(v=>v.version===vd);
  if(exact) return vd;
  let best = null, bestD = 46*864e5;
  cur.versions.forEach(v=>{
    if(!v.valid_from) return;
    const dd = Math.abs(new Date(v.valid_from) - new Date(vd));
    if(dd < bestD){ best = v.version; bestD = dd; }
  });
  return best;
}

function esc(s){ return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;'); }
function formVal(id){ return document.getElementById(id).value.trim() || null; }

function renderDiff(){
  const pane = document.getElementById('diffpane');
  matched = matchVersion();
  const iso = isoNow(), hz = document.getElementById('dh').value,
        vd = document.getElementById('dd').value;
  const fwKnown = G.frameworks.some(f=>f.iso3===iso && f.hazard===hz) ||
                  (cur && cur.versions.length);
  if(!matched){
    pane.innerHTML = vd ? `<div class='card' style='margin:12px 0'>${
      fwKnown ? `<b>New version</b> of ${iso}/${hz} — nothing to diff; saving creates version <code>${esc(vd)}</code>.`
              : `<b>Brand-new framework</b> ${iso}/${hz} — saving registers it with version <code>${esc(vd)}</code>.`}</div>` : '';
    return;
  }
  const vrow = cur.versions.find(v=>v.version===matched) || {};
  const erow = (cur.entered_versions||[]).find(v=>v.version===matched) || {};
  const dbv = f => erow[f] != null && String(erow[f]).trim() !== '' ? erow[f] : vrow[f];
  let rows = '';
  for(const [f, id] of Object.entries(VFIELDS)){
    let curV = dbv(f); if(f==='valid_until' && curV) curV = String(curV).slice(0,10);
    const newV = formVal(id);
    if(String(curV??'') === String(newV??'')) continue;
    rows += `<tr><td>${f}</td><td class='cv'>${esc(curV)??''}</td><td class='nv'>${esc(newV)}</td>
      <td><button class='small' onclick="setVal('${id}', ${JSON.stringify(curV==null?'':String(curV))}); renderDiff()">keep current</button></td></tr>`;
  }
  const dbWin = (cur.windows||[]).filter(w=>w.version===matched);
  const dbWinBy = Object.fromEntries(dbWin.map(w=>[w.window_name, w]));
  const formWins = collect().windows;
  const formNames = new Set(formWins.map(w=>w.window_name));
  formWins.forEach(w=>{
    const o = dbWinBy[w.window_name];
    if(!o){ rows += `<tr><td>window “${esc(w.window_name)}”</td><td class='cv'>— not in DB —</td><td class='nv'>added</td><td></td></tr>`; return; }
    WFIELDS.forEach(f=>{
      if(String(o[f]??'') !== String(w[f]??''))
        rows += `<tr><td>“${esc(w.window_name)}” · ${f}</td><td class='cv'>${esc(o[f])}</td><td class='nv'>${esc(w[f])}</td><td></td></tr>`;
    });
  });
  dbWin.forEach(o=>{ if(!formNames.has(o.window_name))
    rows += `<tr><td>window “${esc(o.window_name)}”</td><td class='cv'>${esc(o.trigger_statement||'').slice(0,60)}…</td><td class='nv'>— removed on save —</td><td></td></tr>`; });
  const dbVF = (cur.version_funding||[]).filter(f=>f.version===matched);
  const formVF = collect().version_funding;
  const vfBy = Object.fromEntries(dbVF.map(f=>[f.fund_code, f.total_usd]));
  formVF.forEach(f=>{
    if(String(vfBy[f.fund_code]??'') !== String(f.total_usd??''))
      rows += `<tr><td>total · ${esc(f.fund_code)}</td><td class='cv'>${esc(vfBy[f.fund_code])}</td><td class='nv'>${esc(f.total_usd)}</td><td></td></tr>`;
  });
  dbVF.forEach(f=>{ if(!formVF.some(x=>x.fund_code===f.fund_code))
    rows += `<tr><td>total · ${esc(f.fund_code)}</td><td class='cv'>${esc(f.total_usd)}</td><td class='nv'>— removed on save —</td><td></td></tr>`; });
  const head = `<div class='card' style='margin:12px 0'><b>Version <code>${esc(matched)}</code> exists in the DB</b>
    ${matched!==vd ? ` (matched from your date <code>${esc(vd)}</code> — same version within 45 days; change the date if this is genuinely a new version)` : ''}
    — the table shows exactly what saving would change. <button class='small' onclick='loadCurrent()'>Load ALL current values into the form</button></div>`;
  pane.innerHTML = head + (rows
    ? `<table class='difftable'><tr><th>field</th><th>current (DB)</th><th>new (form)</th><th></th></tr>${rows}</table>`
    : `<div class='hint'>No differences — the form matches the database.</div>`);
}

function loadCurrent(){
  if(!matched || !cur) return;
  const vrow = cur.versions.find(v=>v.version===matched) || {};
  const erow = (cur.entered_versions||[]).find(v=>v.version===matched) || {};
  const dbv = f => erow[f] != null && String(erow[f]).trim() !== '' ? erow[f] : vrow[f];
  for(const [f, id] of Object.entries(VFIELDS)){
    let v = dbv(f); if(f==='valid_until' && v) v = String(v).slice(0,10);
    setVal(id, v);
  }
  document.getElementById('dd').value = /^\d{4}-\d{2}-\d{2}$/.test(matched) ? matched
    : document.getElementById('dd').value;
  document.getElementById('windows').innerHTML = '';
  const wf = cur.window_funding || [];
  const dbWin = (cur.windows||[]).filter(w=>w.version===matched);
  (dbWin.length ? dbWin : [{}]).forEach(w => addWindow({...w,
    funding: wf.filter(f=>f.version===matched && f.window_name===w.window_name)
      .map(f=>({fund_code: f.fund_code, financier: f.financier, amount: f.amount_usd}))}));
  document.getElementById('vfund').innerHTML = '';
  const dbVF = (cur.version_funding||[]).filter(f=>f.version===matched);
  (dbVF.length ? dbVF : [null]).forEach(f => addVFund(f
    ? {fund_code: f.fund_code, financier: f.financier, amount: f.total_usd} : undefined));
  renderDiff();
}

// ------------------------------------------------------------- collect/save
function collectFunding(container){
  return [...container.querySelectorAll('.fundrow')].map(div => ({
    fund_code: div.querySelector('.ff').value.trim().toLowerCase(),
    financier: div.querySelector('.fi').value.trim() || null,
    amount_usd: parseFloat(div.querySelector('.fa').value) || null,
  })).filter(f => f.fund_code && f.amount_usd != null);
}
function collect(){
  const windows = [...document.querySelectorAll('#windows .wrow')].map(div => ({
    window_name: div.querySelector('.wn').value.trim(),
    basis: div.querySelector('.wb').value || null,
    trigger_statement: div.querySelector('.wt').value.trim() || null,
    monitoring_period: div.querySelector('.wm').value.trim() || null,
    funding: collectFunding(div.querySelector('.wfund')),
  })).filter(w => w.window_name);
  return {
    country_iso3: isoNow(),
    hazard: document.getElementById('dh').value,
    version: document.getElementById('dd').value,
    entered_by: document.getElementById('by').value.trim(),
    version_fields: Object.fromEntries(
      Object.entries(VFIELDS).map(([f, id]) => [f, formVal(id)])),
    windows: windows.map(({funding, ...w}) => w),
    window_funding: windows.flatMap(w => w.funding.map(f => ({...f, window_name: w.window_name}))),
    version_funding: collectFunding(document.getElementById('vfund'))
      .map(({amount_usd, ...f}) => ({...f, total_usd: amount_usd})),
  };
}

async function save(){
  const p = collect();
  const out = document.getElementById('result');
  if(!/^[A-Z]{3}$/.test(p.country_iso3) || !p.version){
    out.innerHTML = `<div class='dummy-banner'>need a 3-letter country code and a version date</div>`; return;
  }
  if(!p.entered_by){
    out.innerHTML = `<div class='dummy-banner'>fill “Entered by” — every change is audited</div>`; return;
  }
  localStorage.setItem('enteredBy', p.entered_by);
  if(curHash){ fileHashHits[curHash] = `${p.country_iso3}/${p.hazard}/${p.version}`;
    localStorage.setItem('ingestHashes', JSON.stringify(fileHashHits)); }
  out.innerHTML = `<div class='hint'>saving…</div>`;
  try {
    const r = await api('/entry', {method:'POST',
      headers:{'content-type':'application/json'}, body: JSON.stringify(p)});
    const res = await r.json();
    if(!r.ok || !res.ok) throw new Error(res.error || r.status);
    out.innerHTML = `<div class='card' style='border-color:#006747; background:#E6EFD0'>
      <b>Saved.</b> ${res.changes} field change(s) written to <code>aa.entered_*</code>
      (${res.saved.windows} window(s), ${res.saved.window_funding} window-funding,
      ${res.saved.version_funding} fund-total row(s)), all audited as
      “${esc(p.entered_by)}”. Entered values merge into the registry
      (<code>aa.framework_version</code>) — entered wins; this site's static pages
      show it after the next publish.</div>`;
    refreshCurrent();
  } catch(err) {
    out.innerHTML = `<div class='dummy-banner'>save failed: ${esc(err.message)}</div>`;
  }
}

function downloadJson(){
  const p = collect();
  const blob = new Blob([JSON.stringify(p, null, 2)], {type:'application/json'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `framework-entry-${p.country_iso3||'XXX'}-${p.hazard}-${p.version||'undated'}.json`;
  a.click();
}
</script>
<style>__DASH_CSS____FORM_CSS__
.spinner { width:26px; height:26px; border:4px solid #C5DFEF; border-top-color:#0074B7;
  border-radius:50%; animation:spin .8s linear infinite; }
@keyframes spin { to { transform:rotate(360deg); } }
#spin { display:none; }
.wrow { border:1px solid #C5DFEF; border-radius:8px; padding:10px 12px; margin:8px 0; }
.fundrow { margin:4px 0; }
.btn-sec { display:inline-block; padding:8px 14px; border-radius:6px; border:1.5px solid #004987;
  color:#004987; text-decoration:none; }
.difftable { border-collapse:collapse; margin:8px 0; font-size:12.5px; }
.difftable th, .difftable td { border:1px solid #C5DFEF; padding:5px 10px; text-align:left;
  max-width:340px; overflow-wrap:break-word; }
.difftable .cv { background:#FAF0BB; }
.difftable .nv { background:#E6EFD0; }
</style>"""
    body = (body
            .replace("__DATA__", json.dumps(data))
            .replace("__PROXY__", "https://chd-ds-aa-extract.azurewebsites.net")
            .replace("__TOKEN__", extract_token)
            .replace("__DASH_CSS__", DASH_CSS)
            .replace("__FORM_CSS__", FORM_CSS))
    page("entry.html", "Framework data entry", body)



# ------------------------------------------------------------------ landing
# The landing page (zoomable map -> country -> framework -> version) lives in
# scripts/landing.py; it reuses the frames fetched here.


def build_all(e, page, tbl):
    d = _fetch(e)
    i18n.register_countries(zip(d["current"]["country_iso3"], d["current"]["country_name"]))
    import landing
    d["fwy"] = landing.framework_status_by_year(d, e)   # each framework's status at each year end (the plan split's 'undecided')
    build_funding(page, d)
    build_model(page, d)
    # the map's data, once: the Activities page shows the map's own figures (people covered,
    # reached or targeted) and build_landing below draws the map from the same object
    d["_map"] = landing.assemble(d, e)
    build_plan(page, d)
    import page_partner     # the partner profile, a sub-tab of Activities (D235)
    page_partner.build_partner(page, d)
    build_learning(page, d)
    import page_definitions
    page_definitions.build_definitions(page, d)
    import page_history
    page_history.build_history(page, d)
    build_framework_pages(page, tbl, d, e)
    import page_media
    page_media.build_media(page)
    build_entry(page, d, e)
    import landing
    landing.build_landing(page, d, e)
    import page_coverage    # the development site only (D274); after the map, whose areas it reads
    try:
        page_coverage.build_coverage(page, d, landing.OUT / "dev")
    except Exception as ex:  # noqa: BLE001 — a page still being tried out never stops the nightly site
        import os
        if "GITHUB_ACTIONS" not in os.environ:
            raise
        # anyone can read an Actions log: the kind of error only, never its text (it can quote a figure)
        if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
            raise SystemExit(f"FATAL: the Coverage page was not built ({type(ex).__name__})") from None
        print(f"::warning::the Coverage page was not built, the site goes out without it ({type(ex).__name__})")
    return d                      # the open layer (llm_layer) reuses the frames
