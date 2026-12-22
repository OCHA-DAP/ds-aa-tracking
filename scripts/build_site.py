"""Render the review site (static HTML) from the dev DB into site_build/.

Every ds-aa-tracking table gets a page with its full contents, plus:
- index with schema overview, ownership map, and source-sheet decisions
- reconciliation page (sheet vs KB vs CERF-mirror conflicts)
- CERF-mirror page for the new cerf_project* tables not yet fully documented in the KB

site_build/ is laid out as the site is published (scripts/publish.sh), before encryption:
  site_build/*.html        the OPEN site, served without a password: the map, the Learning
                           page (D261), the Definitions, Accessibility and Privacy pages, and
                           a "Coming soon" page in place of every other public page (owner,
                           2026-11-01)
  site_build/dev/*.html    the development site: every public page, encrypted with the site
                           password
  site_build/admin/*.html  the admin site, encrypted with its own password
Only the open site's pages are served unencrypted; nothing in site_build/ is committed.
The open layer (scripts/llm_layer.py) is written beside the open site's pages, unencrypted by
design: llms.txt, robots.txt, sitemap.xml and the data behind the pages the open site serves
(OPEN_PAGES: today the map's and the Learning page's), so fetch-based tools and LLMs can read the open figures.
"""

import html
import json
import os
import re
import shutil
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
os.environ.setdefault("PGSSLMODE", "require")

import ocha_stratus as stratus  # noqa: E402

import site_i18n as i18n  # noqa: E402  (EN / FR / ES: the team mechanism, KB D86)
from site_i18n import ATTR, T, TB, TF  # noqa: E402

from ds_aa_tracking import schema as trk_schema  # noqa: E402
from ds_aa_tracking.mirrors import MIRRORS, mirror_of, undescribed  # noqa: E402  (D154)

OUT = Path(__file__).parents[1] / "site_build"
OUT.mkdir(exist_ok=True)

# When the build runs from a restored blob snapshot (restore_snapshot.py), the manifest
# says when the data was taken; against the live DB there is none and the stamp is
# "live". SNAPSHOT_MANIFEST overrides the default location.
_MANIFEST = Path(os.environ.get("SNAPSHOT_MANIFEST",
                                Path(__file__).parents[1] / "data" / "snapshot_manifest.json"))
SNAPSHOT_AT = (json.loads(_MANIFEST.read_text()).get("snapshot_at", "")[:16].replace("T", " ")
               if _MANIFEST.exists() else "")
DATA_STAMP = (f"data snapshot {SNAPSHOT_AT} UTC" if SNAPSHOT_AT else "live dev DB")

# OCHA's brand (D262): the colours are the steps of OCHA's palette (brand.unocha.org, Colours; the
# design system's tokens), named once here and used by every page; the type is Roboto, with Roboto
# Condensed where space is tight (key figures, the map's labels), both served by the site itself
# (site_src/*.woff2: no request leaves for a font service). Blue as text on white is --blue-text
# (#0077B8) or darker: the primary #009EDB is for fills and rules, it fails contrast as text.
BRAND_TOKENS = """
:root { --un-blue:#009EDB; --blue-text:#0077B8; --blue-strong:#005392; --blue-dark:#004987; --blue-darkest:#002E6E;
        --blue-mid:#0074B7; --blue-light:#64BDEA; --blue-lighter:#C5DFEF; --blue-lightest:#E3EDF6;
        --ink:#262626; --text:#4D4D4D; --muted:#737373; --grey-border:#BFBFBF; --line:#E6E6E6; --surface:#F2F2F2;
        --red:#ED1847; --red-text:#EB0045; --orange:#F58220; --orange-text:#CF3F0B; --yellow:#FFC800;
        --green:#72BF44; --green-text:#27833A; --purple:#A05FB4; --purple-text:#733D96;
        --accent:#0077B8; --font:"Roboto",Arial,sans-serif; --font-cond:"Roboto Condensed","Roboto",Arial,sans-serif; }
"""


def font_css(prefix=""):
    """The site's own copies of Roboto and Roboto Condensed (variable weight, Latin: every letter
    of English, French and Spanish); `prefix` is the way to them from the page's folder."""
    face = ("@font-face {{ font-family:'{fam}'; font-style:{style}; font-weight:100 900; font-display:swap; "
            "src:url({prefix}{file}) format('woff2'); }}\n")
    return "".join(face.format(fam=fam, style=style, file=file, prefix=prefix) for fam, style, file in (
        ("Roboto", "normal", "roboto.woff2"), ("Roboto", "italic", "roboto-italic.woff2"),
        ("Roboto Condensed", "normal", "roboto-condensed.woff2")))


CSS = BRAND_TOKENS + """
* { box-sizing:border-box; }
body { font-family:var(--font); margin:0; color:var(--text); background:#fff; }
h1, h2, h3, h4 { color:var(--ink); }
a { color:var(--blue-strong); } a:hover { color:var(--blue-darkest); }
/* the header of OCHA's web apps (the design system's app kit): a white bar under a rule of UN blue,
   the OCHA logo, a divider, the site's name, then the tabs */
header { background:#fff; color:var(--ink); border-top:8px solid var(--un-blue); border-bottom:1px solid var(--line);
         padding:10px 28px; display:flex; align-items:center; flex-wrap:wrap; gap:6px 0; }
header a { color:var(--blue-text); text-decoration:none; margin-right:18px; }
header .logo { margin-right:16px; line-height:0; } header .logo img { height:38px; width:auto; display:block; }
header .t { font-weight:500; font-size:18px; margin-right:26px; }
header .logo + .t { border-left:1px solid var(--line); padding-left:16px; }
header .t a { color:var(--ink); margin-right:0; }
header nav.pub a { display:inline-block; color:var(--text); font-weight:700; font-size:14.5px; padding:6px 0 4px; border-bottom:3px solid transparent; }
header nav.pub a:hover { color:var(--blue-dark); }
header nav.pub a[aria-current=page] { color:var(--blue-text); border-bottom-color:var(--un-blue); }
header a:focus-visible, header button:focus-visible { outline:3px solid var(--blue-light); outline-offset:2px; }
/* a keyboard's first stop: past the header to the page (WCAG 2.4.1) */
.skip { position:absolute; left:-9999px; top:0; z-index:100; background:var(--blue-dark); color:#fff; padding:6px 12px;
        border-radius:0 0 4px 0; font-weight:600; text-decoration:none; }
.skip:focus { left:0; top:0; outline:3px solid var(--blue-light); }
.foot { max-width:1500px; margin:8px auto 18px; padding:0 28px; font-size:12px; color:var(--muted); } .foot a { color:var(--text); }
.foot .gen { margin:4px 0 0; }
main:focus { outline:none; }
@media (prefers-reduced-motion: reduce) { * { scroll-behavior:auto !important; } }
header nav.pub a.sub { color:var(--blue-text); font-weight:400; font-size:12.5px; margin-left:-10px; white-space:nowrap; border-bottom-width:2px; }
/* the admin site keeps a header of its own colour, so nobody takes it for the public site */
header.adm { background:#3b2338; color:#fff; border-top:0; border-bottom:0; padding:12px 28px; }
header.adm a { color:#d9c7d6; } header.adm .t a, header.adm nav.pub a { color:#fff; }
header.adm nav.pub a { border-bottom-width:2px; } header.adm nav.pub a:hover, header.adm nav.pub a[aria-current=page] { color:#fff; border-bottom-color:#d9c7d6; }
header.adm .tag { background:#f0b429; color:#3b2338; font-size:10.5px; font-weight:700; letter-spacing:.06em; padding:1px 7px; border-radius:9px; margin-right:18px; }
header .tosite { margin-left:auto; margin-right:0; font-size:13px; }
.devbanner { background:#FAF0BB; color:var(--ink); border-bottom:1px solid #FFC800; padding:7px 28px; font-size:13px; line-height:1.4; text-align:center; }
.devbanner a { color:var(--ink); text-decoration:underline; }
/* the development version's own strip: its own colour, so it is never taken for a note about the figures */
.devbanner.devver { background:#d5efea; color:#0b3b35; border-bottom-color:#7fc3b7; }
.devbanner.devver a { color:#0b3b35; }
/* the open site's "Coming soon" page: a page-like outline, blurred, under a card. The outline is
   drawn here, not taken from the page: nothing of a page that is not public yet is in it */
.soon { position:relative; min-height:560px; margin-top:6px; border-radius:8px; overflow:hidden; }
.soon-bg { position:absolute; inset:0; display:grid; grid-template-columns:repeat(4,1fr);
           grid-template-rows:96px 230px 150px 1fr; gap:16px; padding:4px 0; filter:blur(7px);
           opacity:.6; pointer-events:none; }
.soon-bg i { display:block; border-radius:6px; background:#E6E6E6; }
.soon-bg i.c { grid-column:span 3; background:#C5DFEF; } .soon-bg i.s { background:#F2F2F2; }
.soon-bg i.h { grid-column:span 2; background:#E3EDF6; } .soon-bg i.w { grid-column:span 4; background:#F2F2F2; }
.soon-card { position:relative; max-width:460px; margin:110px auto 0; background:#fff; border:1px solid var(--line);
             border-radius:10px; padding:26px 30px 22px; text-align:center; }
.soon-card h2 { margin:0 0 8px; font-size:24px; color:var(--blue-dark); }
.soon-card p { margin:8px 0; font-size:15px; color:var(--text); }
.soon-card a { font-weight:600; color:var(--blue-text); }
.soon-card .pw { color:var(--muted); font-size:13px; }
@media (max-width:759px){ .soon-bg { grid-template-columns:repeat(2,1fr); } .soon-bg i.c, .soon-bg i.w { grid-column:span 2; }
  .soon-card { margin-top:60px; padding:22px 18px; } }
ul.adm-list { list-style:none; padding:0; margin:6px 0 0; columns:2 320px; }
ul.adm-list li { margin:4px 0; font-size:13.5px; break-inside:avoid; } ul.adm-list .d { color:var(--muted); font-size:12px; }
@media (max-width:759px){ header { padding:8px 16px; } header .logo { margin-right:10px; } header .logo img { height:30px; }
  header .logo + .t { padding-left:10px; } header .t { margin-right:14px; font-size:16px; } header nav.pub a { margin-right:12px; } }
main { max-width:1500px; margin:0 auto; padding:22px 28px 28px; }
h1 { font-size:24px; font-weight:500; color:var(--blue-dark); } h2 { font-size:19px; margin-top:34px; }
p.meta { color:var(--muted); font-size:13px; }
table.data { border-collapse:collapse; font-size:12.5px; background:#fff; width:100%; }
table.data th { background:var(--surface); text-align:left; padding:5px 8px; position:sticky;
                top:0; border-bottom:2px solid var(--grey-border); color:var(--ink); }
table.data td { padding:4px 8px; border-bottom:1px solid var(--line); vertical-align:top;
                max-width:420px; overflow-wrap:break-word; }
table.data tr:hover td { background:var(--blue-lightest); }
.scroll { overflow-x:auto; max-height:75vh; overflow-y:auto; border:1px solid var(--line); }
.xscroll { overflow-x:auto; }   /* a wide table scrolls inside its box, never the page */
input.filter { padding:6px 10px; width:340px; margin:10px 0; border:1px solid var(--grey-border);
               border-radius:7px; font-size:13px; font-family:inherit; }
button.dl, a.dl { padding:6px 12px; border:1px solid var(--grey-border); color:var(--blue-text); background:#fff;
            border-radius:7px; font-size:12.5px; font-family:inherit; cursor:pointer; white-space:nowrap; }
a.dl { display:inline-block; text-decoration:none; line-height:normal; }
button.dl:hover, a.dl:hover { color:var(--blue-dark); border-color:var(--un-blue); }
.card { background:#fff; border:1px solid var(--line); border-radius:10px; padding:16px 20px;
        margin:14px 0; }
.badge { display:inline-block; padding:1px 8px; border-radius:10px; font-size:11.5px;
         font-weight:600; margin-right:6px; }
.b-new { background:#E6EFD0; color:#006747; }
.b-mirror { background:#FAF0BB; color:#815017; } .b-warn { background:#F7DFDF; color:#A71F36; }
code { background:var(--surface); color:var(--text); padding:1px 5px; border-radius:3px; font-size:12px; }
ul.tight li { margin:3px 0; }
button, input, select, textarea { font-family:inherit; }
""" + i18n.LANG_CSS

FILTER_JS = """
function filt(inp) {
  const q = inp.value.toLowerCase();
  const rows = inp.closest('section').querySelectorAll('table.data tbody tr');
  rows.forEach(r => { r.style.display = r.textContent.toLowerCase().includes(q) ? '' : 'none'; });
}
window.CSVS = window.CSVS || {};
// a box that scrolls can be reached and scrolled by keyboard, and is named after its section's
// heading so a screen reader says what it holds (WCAG 2.1.1; the heading follows the language)
function scrollAccess() {
  document.querySelectorAll('.scroll').forEach((d, i) => {
    if (d.hasAttribute('tabindex') || (d.scrollHeight <= d.clientHeight + 1 && d.scrollWidth <= d.clientWidth + 1)) return;
    d.tabIndex = 0; d.setAttribute('role', 'region');
    const h = d.closest('.panel, section, .blk') && d.closest('.panel, section, .blk').querySelector('h2, h3, h4');
    if (h) { h.id = h.id || 'sx-' + i; d.setAttribute('aria-labelledby', h.id); }
  });
}
addEventListener('load', scrollAccess);
function dlcsv(id, name) {
  const blob = new Blob([window.CSVS[id]], {type: 'text/csv;charset=utf-8'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = name + '.csv';
  a.click();
  URL.revokeObjectURL(a.href);
}
"""

# ---------------------------------------------------------------- two sites, one build
# The PUBLIC site (shared widely) is the tabs of its header and the framework pages the map
# opens: nothing else, and no link to anything else. Every other page — the admin, data
# entry, the schema, the pages of the pipeline frameworks the map does not show — is the
# ADMIN site: written to admin/, with its
# own header, encrypted with its own password (scripts/publish.sh). The builders do not say
# which site a page belongs to: page() collects them all and write_site() sorts them once
# the map is known. An admin page may link to the public site; a public page never links
# to the admin site, and never carries the data service's token.
PUBLIC_TABS = ("index.html", "pillar-model.html", "pillar-history.html", "pillar-plan.html",
               "pillar-partners.html",
               "dash-funding.html", "dash-insurance.html", "pillar-learning.html", "media.html", "definitions.html",
               "climate-adaptation.html", "climate-coding-accuracy.html", "accessibility.html",
               "privacy.html")
              # definitions, accessibility and privacy: public and linked (the legend, the foot), not tabs
# public, so behind the same password as the tabs, but deliberately NOT in NAV nor linked
# from any listed page: reached only by their links (they may link to each other), until
# they are ready to be tabs (user, 2026-10-19)
UNLISTED_TABS = ("climate-adaptation.html", "climate-coding-accuracy.html")
# the development site only (D274; owner, 2026-12-21: "only on the dev site? I don't even want the
# heading showing up on the prod site"): no "Coming soon" page and no heading on the open site, and
# the build stops if a file there names one (_check_dev_only). Their geometry files are cov-*.json
DEV_ONLY = {"coverage.html": "Coverage"}
ROOT_ASSETS = ("chart.umd.js", "sankey.js")           # the public pages load these; admin pages through ../
# the brand's files (D262): the type and the OCHA logo of the header, beside the pages of both sites
BRAND_ASSETS = ("roboto.woff2", "roboto-italic.woff2", "roboto-condensed.woff2", "ocha-logo.svg")
ADMIN_ASSETS = ("pdf.min.js", "pdf.worker.min.js")    # data entry only
ADMIN_DIR = "admin"
# the development site: every public page, behind the site password, under dev/ (owner,
# 2026-11-01: "The dev version should be the whole site at a different link, behind the same
# password as before"). The open site at the root is the map, the two pages it links to for
# reading it (owner, 2026-11-01: "open accessibility and definitions"), the Learning page (D261;
# owner, 2026-12-01, on putting main live: "which should put learning live, right?"; its key
# results signed off by the learning lead, D218), and "Coming soon" for
# the rest. publish.sh holds the same list and serves no other real page plain.
DEV_DIR = "dev"
OPEN_PAGES = ("index.html", "pillar-learning.html", "definitions.html", "accessibility.html", "privacy.html")
OPEN_META = '<meta name="aa-site" content="open">'   # publish.sh serves a page unencrypted only with it
# The open site's page counts (D197; owner, 2026-11-04: "we only need it for the prod site"):
# every page at the root carries this, no page under dev/ or admin/ does (write_site checks).
# One small JSON per event, by navigator.sendBeacon, to the proxy's POST /hit, which adds 1 to
# that day's row of aa.page_count: a page view (with the map's country/framework of a deep link
# and the referring site's host), a map panel opened (the URL's #ISO/hazard changing), a language
# switch (the count's lang is the one left, its detail the one chosen), a file downloaded, a link
# followed out. With each, the page's language and phone or
# desktop. No cookie, nothing kept in the browser, no IP or identifier stored (privacy.html).
# Only on the site's own address: a local preview counts nothing.
COUNT_URL = "https://chd-ds-aa-extract.azurewebsites.net/hit"
COUNT_MARK = "/*aa-count*/"
COUNT_HEAD = ("<script>" + COUNT_MARK + r"""(function(){
if (location.hostname !== 'ocha-dap.github.io' || !navigator.sendBeacon || !window.JSON) return;
var page = location.pathname.split('/').pop() || 'index.html', last;
function lang(){ return window.aaLang ? aaLang() : 'en'; }
function phone(){ return !!(window.matchMedia && matchMedia('(max-width: 759px)').matches); }
function count(event, detail, referrer){
  try { navigator.sendBeacon('""" + COUNT_URL + r"""', JSON.stringify({page: page, event: event,
    detail: detail || '', lang: lang(), device: phone() ? 'phone' : 'desktop', referrer: referrer || ''})); } catch(e){}
}
function place(){ var p = '';
  try { p = decodeURIComponent(location.hash.slice(1)).split('|')[0]; } catch(e){}
  var m = /^([A-Z]{3})(\/([a-z]+))?/.exec(p); return m ? m[1] + (m[3] ? '/' + m[3] : '') : ''; }
// a deep link is the view's detail, not a panel opened: the map rewrites the hash as it boots,
// before the page has loaded, so the starting place is taken now, in the head
last = place();
var first = last;
function view(){ var r = '';
  try { r = document.referrer ? new URL(document.referrer).hostname : ''; } catch(e){}
  count('view', first, r === location.hostname ? '' : r); }
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', view); else view();
window.addEventListener('hashchange', function(){ var p = place(); if (p && p !== last) count('panel', p); last = p; });
// clicks, before the page's own handlers: the language toggle (a reader's switch; the stored
// language re-applied at load is not one), downloads and links out
document.addEventListener('click', function(e){
  var t = e.target && e.target.closest ? e.target : null, a, u; if (!t) return;
  var b = t.closest('.aa-lang button[data-l]');
  if (b) { if (b.getAttribute('data-l') !== lang()) count('lang', b.getAttribute('data-l')); return; }
  a = t.closest('a[href]'); if (!a) return;
  try { u = new URL(a.getAttribute('href'), location.href); } catch(x){ return; }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') return;
  if (u.hostname !== location.hostname) count('out', u.hostname + u.pathname.slice(0, 150));
  else if (/\.(csv|json|md|txt|pdf)$/i.test(u.pathname)) count('download', u.pathname.split('/').pop());
}, true);
})();</script>""")
# the open pages' pointer to the open layer, in their visible text (scripts/llm_layer.py)
LLMS_LINE = "Data for programs and AI assistants, no password: <a href='llms.txt'>llms.txt</a>"

# No disclaimer strip on the public pages (D262; it read "OCHA internal product under development
# ... The figures may be incorrect and should not be used", which a live OCHA site cannot carry).
# The admin site keeps its note; the development site keeps its own strip.
BANNER = ""
ADMIN_BANNER = ("<div class='devbanner' role='note'><b>OCHA internal product under development</b>, subject to change "
                "without warning. The figures may be incorrect and should not be used. Questions and corrections: "
                "<a href='mailto:ocha-datascience@un.org'>ocha-datascience@un.org</a>.</div>")
DEV_BANNER = ("<div class='devbanner devver' role='note'>"
              + TB("<b>Development version</b>, behind a password: every page, including those not public "
                   "yet. <a href='../index.html'>Public version</a>.") + "</div>")

# public nav: the map, then the building blocks of AA (model · plan · financing), learning and
# media. Donor shares left the public site on 2026-10-15 (the Financing page's money flows,
# donors ticked, show the same): it is an admin page now
# (French and Spanish: the toggle at the right, site_i18n; the choice is kept per browser)
NAV = f"""
<header>
  <a class="logo" href="https://www.unocha.org/"><img src="ocha-logo.svg" alt="OCHA" width="158" height="38"></a>
  <span class="t"><a href="index.html">{T("Anticipatory action")}</a></span>
  <nav class="pub">
   <a href="index.html">{T("Map")}</a>
   <a href="pillar-model.html">{T("Model")}</a><a class="sub" href="pillar-history.html" {ATTR("title", "simulated and real activations of the current triggers")}>{T("historical activations")}</a>
   <a href="pillar-plan.html">{T("Activities")}</a><a class="sub" href="pillar-partners.html" {ATTR("title", "one organisation: its frameworks, money, co-financing and sectors")}>{T("partner profile")}</a>
   <a href="dash-funding.html">{T("Financing")}</a><a class="sub" href="dash-insurance.html" {ATTR("title", "the frameworks covered by the insurance and the CERF money released on their activations")}>{T("insurance")}</a>
   <a href="pillar-learning.html">{T("Learning")}</a>
   <a href="media.html">{T("Media")}</a>
  </nav>
  {i18n.TOGGLE_HTML}
</header>
"""

# admin nav: the few pages used every day; index.html (the admin home) lists all of them
NAV_ADMIN = """
<header class="adm">
  <span class="t"><a href="index.html">AA tracking</a></span><span class="tag">ADMIN</span>
  <nav class="pub">
   <a href="index.html">All pages</a>
   <a href="admin.html">Data admin</a>
   <a href="entry.html">Data entry</a>
   <a href="historical-activations.html">Historical activations</a>
   <a href="schema.html">DB schema</a>
  </nav>
  <a class="tosite" href="../dev/index.html">Site (development version) →</a>
</header>
"""

# what the admin home says about each page; a page not listed here still appears, under
# 'Other pages', so nothing built can go missing from the admin site
ADMIN_HOME = [
    ("Data", [
        ("admin.html", "browse and edit every table of the tracking database"),
        ("entry.html", "enter or ingest a framework: upload the PDF or fill the form"),
        ("schema.html", "every table and view of the database, with its columns"),
        ("historical-activations.html", "what each trigger would have done in past years, by framework, "
                                        "window and trigger, with the analysis years: to check the record"),
    ]),
    ("Site", [
        ("usage.html", "how the open site is used: page views, map panels opened, languages, "
                       "downloads and links out, from its daily counts"),
        ("assistant-usage.html", "how the AA assistant is used: the questions put to it, what it used to "
                                 "answer them, the failures and the answers marked not helpful"),
    ]),
    ("Figures not public yet", [
        ("money-flows-this-year.html", "the Financing page's money-flow chart with the current year, "
                                       "which the public pages leave out until the donors' contributions "
                                       "for it are final"),
    ]),
]


from policy_text import POLICY_CSS, policy_box  # noqa: E402  (plain-language box on top of each page)

_PAGES = {}     # file name -> (title, body), in build order; write_site() writes them
_DATA = {}      # "d": the dashboards' frames, "e": the engine — for the open layer written beside the pages
_OPEN_BODY = {}  # file name -> the body the open site gets instead (the map: prod_body)


def page(name, title, body, prod_body=None):
    """Register a page. Nothing is written yet: which site it lands on (and so how its links
    are spelled) is decided in write_site(), once every page is known. prod_body: what the
    open site shows of the page in its place (the map, without the figures it may not show)."""
    _PAGES[name] = (title, body)
    if prod_body is not None:
        _OPEN_BODY[name] = prod_body
    print(f"  {name}")


def _quoted(names):
    """A pattern for any of these file names as a whole quoted string (an href, a src, a
    value in the page data), optionally followed by an anchor or a query."""
    return re.compile(r"""(?<=['"`])(""" + "|".join(sorted(map(re.escape, names), key=len, reverse=True))
                      + r""")(?=[#?'"`])""")


def learning_map_links():
    """The Learning page links a document's framework to the Map with it selected (D259:
    index.html#ISO/hazard). A pair the open Map does not carry (a framework at conversation
    stage, with no layer there) would open the Map with nothing selected, so its link is
    blanked ('#'): the page shows the framework's name as plain text."""
    import landing
    name = "pillar-learning.html"
    if name not in _PAGES:
        return
    on_map = {(c, f["hazard"]) for c, v in landing.OPEN_MAP.get("countries", {}).items() for f in v["fws"]}
    if not on_map:
        raise SystemExit("FATAL: the open map's data is empty: cannot tell which frameworks the Learning page may link to")
    title, body = _PAGES[name]
    cut = set()

    def keep(m):
        if (m.group(1), m.group(2)) in on_map:
            return m.group(0)
        cut.add(f"{m.group(1)} {m.group(2)}")
        return "#"
    _PAGES[name] = (title, re.sub(r'(?<=")index\.html#([A-Z]{3})/([A-Za-z_]+)(?=")', keep, body))
    if cut:
        print(f"  learning: no link to the Map for {', '.join(sorted(cut))} (not on the open map)")


def public_pages():
    """The public site: the tabs, and the framework pages the map opens (a pipeline framework
    with no layer on the map is not shown there, so its page is not public either)."""
    on_map = set(re.findall(r"fw-[A-Za-z0-9_\-]+\.html", _PAGES["index.html"][1])) if "index.html" in _PAGES else set()
    on_map &= set(_PAGES)
    # the rule reads the map's own links: if the map stops spelling them out, every framework
    # page would silently turn admin-only and the tabs' links to them would be cut
    if "index.html" in _PAGES and not on_map and any(n.startswith("fw-") for n in _PAGES):
        raise SystemExit("FATAL: the map (index.html) references no framework page: cannot tell which are public")
    return {n for n in _PAGES if n in PUBLIC_TABS or n in on_map or n in DEV_ONLY}


def _render(name, title, body, nav, meta, public=False, banner=ADMIN_BANNER, policy=True, head="", lead=""):
    """A page. A public page follows the language toggle (site_i18n): its head applies the
    stored language and carries the translations its scripts need; the admin site stays
    English (its pages carry no toggle and ignore the stored choice). policy=False: no
    definition box (a "Coming soon" page); head: extra tags for the head. meta: when the page
    was generated and its data date, at the foot of a public page (D264) and under the title of
    an admin page; lead: a line of the foot of a public page, above that one (the open pages'
    D183 line, which names the open data files; at the foot since D265)."""
    lang_js, h1 = i18n.LANG_STUB_JS, html.escape(title)
    if public:
        h1 = T(title)
        lang_js = (i18n.LANG_HEAD_JS
                   + f"window.I18N = {json.dumps(i18n.js_dict(body), ensure_ascii=False)};\n"
                   + f"window.AA_TITLES = {json.dumps(i18n.titles(title), ensure_ascii=False)};\n"
                   + i18n.LANG_JS)
    # the header marks the page it is on (aria-current; the tab underlined), links only
    i = nav.find("<nav")
    if i >= 0:
        nav = nav[:i] + re.sub(rf'(<a\b[^>]*?)href="{re.escape(name)}"', rf'\1href="{name}" aria-current="page"',
                               nav[i:], count=1)
    skip = T("Skip to content") if public else "Skip to content"
    # the accessibility statement, from the foot of every public page (owner, 2026-10-29)
    # and the privacy note (D197: what the open site counts), beside it
    # and the credit OCHA's Humanitarian Icons ask for (CC BY 4.0; D262)
    foot = (f"<footer class='foot'><a href='accessibility.html'>{T('Accessibility')}</a> · "
            f"<a href='privacy.html'>{T('Privacy')}</a> · "
            + TB("Icons: <a href='https://github.com/UN-OCHA/humanitarian-icons-2026-BDU'>OCHA Humanitarian Icons</a>, CC BY 4.0")
            # whom to write to (D267; the address left the public pages with the strip D262 removed)
            + " · " + TB("Contact: <a href='mailto:ocha-datascience@un.org'>ocha-datascience@un.org</a>")
            + (f"<p class='gen'>{lead}</p>" if lead else "")
            + (f"<p class='gen'>{meta}</p>" if meta else "") + "</footer>") if public else ""
    under = "" if public else meta
    # the page's definition box: at the top, or where the page puts its placeholder (the Map:
    # beside What's new)
    pb = policy_box(name) if policy else ""
    body = body.replace("<!--POLICY-->", pb, 1) if "<!--POLICY-->" in body else pb + body
    # a page's own styles go in the head, in order: left in the body they are parsed only
    # after the page data and scripts (1.6 MB on the Map), so the browser paints what the
    # scripts drew unstyled first — the world map black, the tile icons full-width — for a
    # moment on every load (staticrypt rewrites the page on each visit, so also on the way
    # back from another tab)
    styles = re.findall(r"<style>.*?</style>", body, flags=re.S)
    body = re.sub(r"<style>.*?</style>", "", body, flags=re.S)
    if "<style" in body:  # a styled tag, or one inside a script: the hoist would have missed it
        raise SystemExit(f"FATAL: {name}: a <style> the head hoist did not take")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">{head}
<title>{html.escape(title)}</title><style>{font_css("" if public else "../" + DEV_DIR + "/")}{CSS}{POLICY_CSS}</style>{"".join(styles)}
<script>{lang_js}{FILTER_JS}</script></head><body>
<a class="skip" href="#main">{skip}</a>
{banner}{nav}<main id="main" tabindex="-1"><h1>{h1}</h1>
{f'<p class="meta">{under}</p>' if under else ""}
{body}</main>{foot}</body></html>"""


def _admin_home(admin):
    """admin/index.html: every page of the admin site, grouped."""
    def li(n, note=""):
        return (f"<li><a href='{n}'>{html.escape(_PAGES[n][0])}</a>"
                + (f" <span class='d'>— {html.escape(note)}</span>" if note else "") + "</li>")
    listed, cards = set(), []
    for head, rows in ADMIN_HOME:
        rows = [(n, note) for n, note in rows if n in admin]
        listed |= {n for n, _ in rows}
        if rows:
            cards.append(f"<div class='card'><b>{html.escape(head)}</b><ul class='adm-list'>"
                         + "".join(li(n, note) for n, note in rows) + "</ul></div>")
    fw = sorted(n for n in admin if n.startswith("fw-"))
    if fw:
        cards.append("<div class='card'><b>Framework pages not on the public site</b> (pipeline "
                     "frameworks the map does not show)<ul class='adm-list'>" + "".join(map(li, fw)) + "</ul></div>")
    rest = sorted(n for n in admin if n not in listed and not n.startswith(("fw-", "table-")))
    if rest:
        cards.append("<div class='card'><b>Other pages</b><ul class='adm-list'>" + "".join(map(li, rest)) + "</ul></div>")
    return ("<div class='card'>The admin site: data administration and entry, the schema, and the "
            "pages of frameworks the public map does not show. It is not linked from the public site "
            "and has its own password.</div>" + "".join(cards))


# ---------------------------------------------------------------- no database words, no codes
# Owner's rule (2026-10-27): the public site never shows a table, view or column name, nor a raw
# code (a status, hazard, event type, report, fund…) — always words. The pages map every code to
# its words (dashboards.code_words); this is the safety net for what slips through, mostly
# curators' notes in the data. write_site() runs it on every public page as written.
#
# Default (owner, 2026-10-28: "auto-remove"): the page is CLEANED and the build goes on — a table
# or view name is removed (with what it leaves behind: an empty "()", a dangling separator), a
# code is replaced by its words, a code with none is humanised (underscores → spaces); each page
# cleaned gets a ::warning:: line in the publish run naming every change, so the data or the code
# gets fixed at the source. A data fix should not have to wait for a failed nightly publish.
# AA_SITE_GUARD=strict: the build stops instead, naming each page and hit (for local checks).
#
# Cleaned: the visible text (scripts, styles and comments left alone), the attributes a reader
# sees or the language toggle swaps in (title, placeholder, aria-label, alt, data-en / -fr / -es,
# data-<attr>-<lang>), and the French and Spanish VALUES of the page's script dictionary
# (window.I18N; its keys never). Warned only, never rewritten: the strings the page's scripts
# pass to tr8() / yr() — they are code, and the dictionary's keys. Not seen at all: a data value a
# script prints as it is.
GUARD_STRICT = os.environ.get("AA_SITE_GUARD", "").strip().lower() == "strict"
# aa.<table>[.<column>] and v_<view>. A table name has an underscore (file extensions never do:
# 'aa.pdf' is not one) or is one of the schema's single-word tables; a column, when given, has one
# too ('aa.window.html' is a file). Not followed by '.<letter>' (a file name).
_ONE_WORD_TABLES = sorted({t for names in (trk_schema.TABLES, trk_schema.DURABLE_TABLES,
                                           trk_schema.VIEWS)
                           for t in names if "_" not in t} | {"activation", "cirv", "fund", "window"})
_DB_NAME = (r"(?:aa\.(?:[a-z]+_[a-z_]+|" + "|".join(_ONE_WORD_TABLES) + r")(?:\.[a-z]+_[a-z_]+)?"
            r"|v_[a-z]+(?:_[a-z]+)*)(?!\.?[\w/-])")
_NOT_IN_PATH = (r"(?<![\w/.=?&-])", r"(?![\w/-])")                    # not in a file name, path or query
_GUARD = {}


def _code_words():
    """{code: its words} — the site's coded values that read as codes (an underscore, or a coined
    hyphenation), from the vocabularies the pages already map to words; None where a code has
    none (it is then humanised)."""
    import dashboards
    import landing
    vocabs = (dashboards.EVENT_TYPE_LABEL, dashboards.REPORT_CHANNEL_LABEL,
              dashboards.VERSION_SOURCE_LABEL, dashboards.PARTNER_ROLE_LABEL, dashboards.HAZARD_WORD,
              dashboards.FUND_TYPE_LABEL, dashboards.DOC_TYPE_LABEL, dict(dashboards.PREMISES),
              landing.SHEET_STATUS_LABEL, dashboards._NOTE_FIELDS)      # _NOTE_FIELDS: the version record's columns
    words = {k: w for v in vocabs for k, w in v.items() if "_" in k}
    words |= {k: dashboards.VERSION_SOURCE_LABEL[k] for k in ("pa-monorepo",)}
    words |= {"adhoc aa": dashboards.EVENT_TYPE_LABEL["adhoc_aa"],
              "framework aa": dashboards.EVENT_TYPE_LABEL["framework_aa"],
              "non_aa_mobilised": None, "cerf_secretariat": "CERF secretariat", "rcrc_nat": None,
              "window-unattributed": None}
    return words


def _guard():
    """The guard's patterns and words, built once."""
    if not _GUARD:
        words = _code_words()
        codes = "|".join(map(re.escape, sorted(words, key=len, reverse=True)))
        lb, la = _NOT_IN_PATH
        _GUARD["words"] = words
        # detection: a database name, a fund code (cbpf-afg) or a known code
        _GUARD["any"] = re.compile(lb + r"(?:" + _DB_NAME + r"|(?:cbpf|rhpf)(?:-[a-z]+)+|" + codes + r")" + la)
        _GUARD["code"] = re.compile(lb + r"(?:(?:cbpf|rhpf)(?:-[a-z]+)+|" + codes + r")" + la)
        db = lb + _DB_NAME + la
        # a database name goes with what it leaves behind, the most specific shape first
        _GUARD["drop"] = [
            (re.compile(r"\s*\(\s*" + db + r"\s*\)"), ""),               # "x (aa.t)"        -> "x"
            (re.compile(r"\(\s*" + db + r"\s*[,;:]\s*"), "("),            # "(aa.t, curated"  -> "(curated"
            (re.compile(r"\s*[,;]\s*" + db + r"(?=\s*\))"), ""),          # "reached, aa.t)"  -> "reached)"
            (re.compile(r"\s+[·—–]\s*" + db), ""),                        # "x · aa.t"        -> "x"
            (re.compile(db + r"\s*[·,;]\s*"), ""),                        # "aa.t, x"         -> "x"
            (re.compile(r"[ \t]+" + db), ""),                             # "in aa.t."        -> "in."
            (re.compile(db), ""),
        ]
    return _GUARD


def _words_for(code, lang):
    """A code's words in a language (the site's own tables; English where they have none): a fund
    code as the pages name it, a code with no words humanised — never the code."""
    import dashboards
    if re.fullmatch(r"(?:cbpf|rhpf)(?:-[a-z]+)+", code):
        return dashboards.fund_label(code)
    w = _guard()["words"].get(code) or re.sub(r"[_-]+", " ", code)
    return i18n.TABLES[lang].get(i18n.key(w), w) if lang in i18n.TABLES else w


def _clean_text(t, lang, esc, changes):
    """t without database names and with codes in words; each change appended to changes as
    (original, replacement). esc: how a replacement is escaped where it lands (text / attribute)."""
    g = _guard()
    if not g["any"].search(html.unescape(t)):
        return t

    def word(m):
        w = _words_for(m.group(0), lang)
        changes.append((m.group(0), w))
        return esc(w)
    t = g["code"].sub(word, t)
    for rx, rep in g["drop"]:
        def drop(m, rep=rep):
            changes.append((re.search(_DB_NAME, m.group(0)).group(0), ""))
            return rep
        t = rx.sub(drop, t)
    return t


# a tag's attributes one after another (a quoted value is consumed whole, so a 'title=' inside
# another attribute's value is never taken for an attribute); the ones a reader sees
_TAG_ATTR = re.compile(r"""(\s+)([^\s=/>"']+)(?:(\s*=\s*)("[^"]*"|'[^']*'|[^\s>"']+))?""")
_SHOWN_ATTR = re.compile(r"title|placeholder|aria-label|alt|data-(?:en|fr|es)|data-[a-z-]+-(?:en|fr|es)")
# a page in pieces: scripts, styles, comments, tags (a quoted attribute value may hold a '>'), text
_PIECES = re.compile(r"""(<script\b.*?</script>|<style\b.*?</style>|<!--.*?-->|<(?:[^>"']|"[^"]*"|'[^']*')*>)""",
                     re.S | re.I)
_I18N_RX = re.compile(r"window\.I18N = (\{.*?\});\n")
_TITLES_RX = re.compile(r"window\.AA_TITLES = (\{.*?\});\n")


def _shown_attrs(tag):
    """[(name, value as written, quote)] of the attributes of a tag a reader sees."""
    out = []
    if tag.startswith("<") and not tag.startswith(("</", "<!")):
        for m in _TAG_ATTR.finditer(tag):
            v = m.group(4)
            if v is not None and _SHOWN_ATTR.fullmatch(m.group(2).lower()):
                q = v[0] if v[0] in "\"'" else ""
                out.append((m.group(2).lower(), v[1:-1] if q else v, q))
    return out


def _attr_lang(name):
    return name[-2:] if name[-3:] in ("-en", "-fr", "-es") else "en"


def _is_code_piece(piece):
    return re.match(r"<(?:script|style)\b|<!--", piece, re.I) is not None


def _scripts_strings(doc):
    """The strings a page's scripts pass to tr8() / yr() (code: warned about, never rewritten)."""
    scripts = "\n".join(re.findall(r"<script\b[^>]*>(.*?)</script>", doc, re.S | re.I))
    return list(i18n._call_literals(scripts))


def _shown_identifiers(doc):
    """[(match, context)] of the database names and raw codes a public page shows (strict mode)."""
    g = _guard()
    pieces = _PIECES.split(doc)
    texts = [" ".join(pieces[0::2]), *_scripts_strings(doc)]
    texts += [v for p in pieces[1::2] if not _is_code_piece(p) for _, v, _ in _shown_attrs(p)]
    m = _I18N_RX.search(doc)
    if m:
        texts += [v for tab in json.loads(m.group(1)).values() for v in tab.values()]
    m = _TITLES_RX.search(doc)
    if m:
        texts += list(json.loads(m.group(1)).values())
    out = []
    for t in texts:
        t = html.unescape(t)
        for hit in g["any"].finditer(t):
            out.append((hit.group(0), " ".join(t[max(0, hit.start() - 60):hit.end() + 30].split())))
    return out


def _clean_page(doc):
    """(doc cleaned, [(original, replacement)], [script strings showing one]) — see above."""
    changes = []

    def txt(w):
        return html.escape(w, quote=False)

    def attr(w):
        return html.escape(w, quote=True)

    def tag(t):
        if not t.startswith("<") or t.startswith(("</", "<!")):
            return t

        def one(m):
            name, v = m.group(2).lower(), m.group(4)
            if v is None or not _SHOWN_ATTR.fullmatch(name):
                return m.group(0)
            q = v[0] if v[0] in "\"'" else ""
            new = _clean_text(v[1:-1] if q else v, _attr_lang(name), attr, changes)
            return m.group(1) + m.group(2) + m.group(3) + q + new + q
        return _TAG_ATTR.sub(one, t)

    def values(piece, rx, clean):
        """A JSON object in a head script, its values cleaned (keys never); as it was when clean."""
        m = rx.search(piece)
        if not m:
            return piece
        obj = json.loads(m.group(1))
        new = clean(obj)
        return piece if new == obj else piece[:m.start(1)] + json.dumps(new, ensure_ascii=False) + piece[m.end(1):]
    out = []
    for i, piece in enumerate(_PIECES.split(doc)):
        if i % 2 == 0:
            out.append(_clean_text(piece, "en", txt, changes))           # text between tags
        elif piece[:7].lower() == "<script" and _I18N_RX.search(piece):
            # the script dictionary's values and the tab titles; keys and code never
            piece = values(piece, _I18N_RX, lambda tabs: {
                l: {k: _clean_text(v, l, lambda w: w, changes) for k, v in tab.items()} for l, tab in tabs.items()})
            out.append(values(piece, _TITLES_RX, lambda t: {
                l: _clean_text(v, l if l in i18n.TABLES else "en", lambda w: w, changes) for l, v in t.items()}))
        elif _is_code_piece(piece):
            out.append(piece)
        else:
            out.append(tag(piece))
    g = _guard()
    script_hits = [s for s in _scripts_strings(doc) if g["any"].search(s)]
    return "".join(out), changes, script_hits


def _report_cleaned(cleaned):
    """One ::warning:: line per page the guard cleaned (visible in the publish run's summary), and
    one summary line."""
    if not cleaned:
        print(f"  identifier guard ({'strict' if GUARD_STRICT else 'auto-remove'}): no database names "
              "or raw codes on the public pages")
        return
    n = n_scripts = 0
    for name, (changes, script_hits) in sorted(cleaned.items()):
        n_scripts += len(script_hits)
        pairs = list(dict.fromkeys(f"{a!r}→{b!r}" for a, b in changes))
        n += len(changes)
        bits = []
        if changes:
            bits.append(f"{len(changes)} database name(s) / code(s) cleaned: " + ", ".join(pairs[:8])
                        + (f" (+{len(pairs) - 8} more)" if len(pairs) > 8 else ""))
        if script_hits:
            bits.append(f"{len(script_hits)} script string(s) show one, not rewritten: "
                        + ", ".join(repr(x[:60]) for x in script_hits[:3]))
        print(f"::warning::public page {name}: " + "; ".join(bits))
    print(f"::warning::identifier guard (auto-remove): {n} replacement(s), {n_scripts} script string(s) "
          f"warned, on {len(cleaned)} public page(s) "
          "— fix them at the source (the data, or the label tables in dashboards.py); "
          "AA_SITE_GUARD=strict fails the build instead")


def _soon_body(name):
    """The open site's page in place of one not public yet: a page-like outline, blurred (drawn
    here: nothing of the page itself), "Coming soon", and the link to the page on the development
    site (owner, 2026-11-01: "leave them behind, blurred out or something, saying 'Coming soon',
    and maybe have a little link to the dev version for that page"). The link keeps the address's
    #anchor, so a framework link from the map opens the same place there."""
    outline = "<i class='s'></i>" * 4 + "<i class='c'></i><i class='s'></i><i class='h'></i><i class='h'></i><i class='w'></i>"
    return (f"<section class='soon'><div class='soon-bg' aria-hidden='true'>{outline}</div>"
            f"<div class='soon-card'><h2>{T('Coming soon')}</h2>"
            f"<p>{T('This page is not public yet.')}</p>"
            f"<p><a class='soon-dev' href='{DEV_DIR}/{name}'>{T('See this page on the development site')}</a>"
            f"<br><span class='pw'>{T('(password required)')}</span></p></div></section>"
            "<script>document.querySelectorAll('a.soon-dev').forEach(a => { a.href += location.hash; });</script>")


def _dev_nav():
    """The header of the development site: the open site's, with the pages of DEV_ONLY after the map."""
    at = f'<a href="index.html">{T("Map")}</a>'
    if NAV.count(at) != 1:
        raise SystemExit("FATAL: the header has no map link to put the development pages after")
    return NAV.replace(at, at + "".join(f'\n   <a href="{n}">{html.escape(t)}</a>' for n, t in DEV_ONLY.items() if n in _PAGES))


def _check_dev_only(root):
    """No file of the open site names a page of DEV_ONLY or its geometry."""
    hits = [f.name for f in sorted(root.iterdir()) if f.is_file() and (
        f.name in DEV_ONLY or f.name.startswith("cov-") or (
            f.suffix in (".html", ".md", ".txt", ".json", ".csv", ".xml", ".js")
            and any(n in f.read_text(errors="replace") for n in (*DEV_ONLY, "cov-world.json"))))]
    if hits:
        raise SystemExit("FATAL: the open site names a page of the development site only: " + ", ".join(hits[:10]))


def write_site():
    """Write every registered page: the open site at the root, the development site under dev/,
    the admin site under admin/.

    Development site: every public page. Open site: the pages of OPEN_PAGES (the map as its
    prod_body gave it, the others as they are), and a "Coming soon" page under the name of
    each other public page, so every link and address of the public site still lands
    somewhere. Admin site: the rest.

    Bodies are written as if all pages sat side by side. An admin page reaches the public
    pages and the root scripts through ../dev/ (the development site has them all); a public
    page loses any link to an admin page (a plain link keeps its text, a link carried in the
    page data points nowhere) and the build says so. A public page carrying the data service's
    token stops the build."""
    public = public_pages()
    admin = set(_PAGES) - public
    for n in UNLISTED_TABS:     # hidden means hidden: no listed page and no header names its file
        linked = ([m for m, (_, b) in _PAGES.items() if m not in UNLISTED_TABS and n in b]
                  + (["the header"] if n in NAV else []))
        if linked:
            raise SystemExit(f"FATAL: unlisted page {n} is named on {', '.join(linked)}")
    adm_dir, dev_dir = OUT / ADMIN_DIR, OUT / DEV_DIR
    adm_dir.mkdir(exist_ok=True)
    dev_dir.mkdir(exist_ok=True)
    stamp = date.today().isoformat()
    to_root = _quoted(public | set(ROOT_ASSETS))
    to_admin = _quoted(admin) if admin else None
    anchor = re.compile(r"""<a\b[^>]*?\bhref=(['"])([A-Za-z0-9_\-]+\.html)(?:[#?][^'"]*)?\1[^>]*>(.*?)</a>""", re.S)
    token = os.environ.get("EXTRACT_TOKEN", "").strip() or (
        (Path(__file__).parents[1] / ".extract_token").read_text().strip()
        if (Path(__file__).parents[1] / ".extract_token").exists() else "")
    cut, leaks, cleaned = {}, {}, {}
    # the open layer (scripts/llm_layer.py): unencrypted by design, and only the data of the pages
    # the open site serves (OPEN_PAGES: the data of a page goes live with the page; the rest is not
    # written at all). It must carry no token either.
    import llm_layer
    open_files = (llm_layer.build(_DATA["d"], _DATA["e"], set(OPEN_PAGES), OUT, SNAPSHOT_AT)
                  if _DATA.get("d") is not None else set())
    for n in sorted(open_files):
        doc = (OUT / n).read_text()
        if (token and token in doc) or "x-site-token" in doc:
            raise SystemExit(f"FATAL: open file {n} carries the data service's token")
    # the open pages say where it is, for programs: the map's own Markdown, and the index
    open_head = OPEN_META + ("\n<link rel='help' type='text/plain' href='llms.txt' "
                             "title='Machine-readable data, no password'>" if "llms.txt" in open_files else "")
    map_alt = (open_head + "\n<link rel='alternate' type='text/markdown' href='aa-map.md' "
               "title='This page as Markdown'>") if "aa-map.md" in open_files else open_head
    # and in their visible text, at the top: a tool that reads a page as text drops the head's links
    # (a web-fetch reader never found the files, 2026-11-03; owner: "yup do the changes")
    llms_line = TB(LLMS_LINE) if "llms.txt" in open_files else ""
    # no database wording on a public page (owner, 2026-10-27): the data date, when a snapshot
    meta = TF("Generated {stamp}", stamp=stamp) + (" · " + TF("data snapshot {at} UTC", at=SNAPSHOT_AT)
                                                    if SNAPSHOT_AT else "")

    def public_doc(name, title, body, banner, record=True, **kw):
        """A public page as written, on either site: links to the admin site cut, checked."""
        if to_admin:
            def unlink(m, name=name):
                if m.group(2) not in admin:
                    return m.group(0)
                cut.setdefault(name, set()).add(m.group(2))
                return m.group(3)
            body = anchor.sub(unlink, body)
            for n in set(to_admin.findall(body)):
                cut.setdefault(name, set()).add(n)
            body = to_admin.sub("#", body)
        doc = _render(name, title, body, kw.pop("nav", NAV), kw.pop("meta", meta), public=True, banner=banner, **kw)
        if (token and token in doc) or "x-site-token" in doc:
            raise SystemExit(f"FATAL: public page {name} carries the data service's token")
        # the version notes under "What changed" are the curators' bookkeeping (what a sheet
        # said, what is not entered yet): admin site only (owner, 2026-10-29)
        doc = re.sub(r"<p class=['\"]vnote['\"]>.*?</p>", "", doc, flags=re.S)
        if GUARD_STRICT:
            if hits := _shown_identifiers(doc):
                leaks[name] = hits
        else:
            doc, changes, script_hits = _clean_page(doc)
            if record and (changes or script_hits):
                cleaned[name] = (changes, script_hits)
        return doc

    import landing
    left_out = landing.OPEN_LEFT_OUT    # development site only, no "Coming soon" at the root (D202)
    import page_assistant   # the assistant: the development site only (scripts/page_assistant.py)
    panel = page_assistant.widget()
    dev_nav = _dev_nav()
    for name, (title, body) in _PAGES.items():
        if name in public:
            doc = public_doc(name, title, body, DEV_BANNER, nav=dev_nav)
            doc = doc.replace("</body>", panel + "</body>", 1)     # its corner button, on every page
            (dev_dir / name).write_text(doc)
            if name in left_out["pages"] or name in DEV_ONLY:
                continue
            # the open site: OPEN_PAGES, and "Coming soon" for the rest (its cleaning is the
            # development page's, already reported)
            if name == "index.html":
                if name not in _OPEN_BODY:      # never the development map by default
                    raise SystemExit("FATAL: the map gave no body for the open site (page(..., prod_body=))")
                doc = public_doc(name, title, _OPEN_BODY[name], BANNER, record=False, head=map_alt + COUNT_HEAD,
                                 lead=llms_line)
            elif name in OPEN_PAGES:            # the same page as on dev/ (Learning carries its own data, all public)
                doc = public_doc(name, title, _OPEN_BODY.get(name, body), BANNER, record=False,
                                 head=open_head + COUNT_HEAD, lead=llms_line)
            else:
                doc = public_doc(name, title, _soon_body(name), BANNER, record=False, head=OPEN_META + COUNT_HEAD,
                                 policy=False, meta="")
            (OUT / name).write_text(doc)
        else:
            body = to_root.sub(lambda m: f"../{DEV_DIR}/" + m.group(1), body)
            (adm_dir / name).write_text(_render(
                name, title, body, NAV_ADMIN,
                f"Generated {stamp} from the dev <code>aa</code> schema ({DATA_STAMP}) · admin site"))
    if missing := [n for n in OPEN_PAGES if n not in public]:
        raise SystemExit(f"FATAL: open-site page(s) not built as public pages: {', '.join(missing)}")
    # the page counts are the open site's alone (D197): every page at the root counts, none
    # under dev/ or admin/ does
    for d, want in ((OUT, True), (dev_dir, False), (adm_dir, False)):
        if wrong := sorted(f.name for f in d.glob("*.html") if (COUNT_MARK in f.read_text()) != want):
            raise SystemExit(f"FATAL: {d.name or 'root'}: page counting {'missing from' if want else 'on'} "
                             f"{', '.join(wrong[:8])}")
    (adm_dir / "index.html").write_text(_render(
        "admin/index.html", "AA tracking — admin site", _admin_home(admin), NAV_ADMIN,
        f"Generated {stamp} from the dev <code>aa</code> schema ({DATA_STAMP}) · admin site"))
    if leaks:
        lines = [f"  {n}: {w!r} in “…{c}…”" for n, hits in sorted(leaks.items())
                 for w, c in dict(hits).items()]
        raise SystemExit("FATAL (AA_SITE_GUARD=strict): public pages show database names or raw codes "
                         "(owner's rule: words only — map the code to its words, see dashboards.code_words):\n"
                         + "\n".join(lines[:60]) + (f"\n  … and {len(lines) - 60} more" if len(lines) > 60 else ""))
    _report_cleaned(cleaned)
    src = Path(__file__).parents[1] / "site_src"
    for asset in ROOT_ASSETS + BRAND_ASSETS:   # the open map loads sankey.js; the development site loads both
        shutil.copy(src / asset, OUT / asset)
        shutil.copy(src / asset, dev_dir / asset)
    for asset in ADMIN_ASSETS:
        shutil.copy(src / asset, adm_dir / asset)
        (OUT / asset).unlink(missing_ok=True)
        (dev_dir / asset).unlink(missing_ok=True)
    # the map's country geometry (landing.py writes it at the root): the development map too
    geo = {f.name for f in OUT.glob("adm-*.json")}
    for f in dev_dir.glob("adm-*.json"):
        if f.name not in geo:
            f.unlink()
    for g in sorted(geo):
        shutil.copy(OUT / g, dev_dir / g)
    for g in left_out["geo"]:          # a country the open map leaves out (D202): dev/ only
        (OUT / g).unlink(missing_ok=True)
    # nothing from an earlier build may linger: publish.sh serves what is here (the mock-up's
    # stylesheet sits beside its pages, in dev/, since 2026-11-01)
    (OUT / "unocha.css").unlink(missing_ok=True)
    for d in (OUT, dev_dir):
        for f in list(d.glob("*.html")):
            if f.name not in public or (d == OUT and (f.name in left_out["pages"] or f.name in DEV_ONLY)):
                f.unlink()
    # the open layer's files that this build did not write (a page taken off the open site loses
    # its data with it): publish.sh publishes whatever open files are here
    for f in list(OUT.glob("*.md")) + list(OUT.glob("aa-*.json")) + list(OUT.glob("aa-*.csv")) + list(OUT.glob("pdf-*.txt")) + [
            OUT / "llms.txt", OUT / "llms-full.txt", OUT / "robots.txt", OUT / "sitemap.xml"]:
        if f.exists() and f.name not in open_files:
            f.unlink()
    for f in list(adm_dir.glob("*.html")):
        if f.name not in admin and f.name != "index.html":
            f.unlink()
    for name, gone in sorted(cut.items()):
        # visible in the publish run's summary, not only in its log
        print(f"::warning::public page {name}: link(s) to admin-only page(s) removed: {', '.join(sorted(gone))}")
    page_assistant.check_open_site(OUT)     # not on the open site: a promote must not take it live
    _check_dev_only(OUT)
    import no_kb
    no_kb.check(OUT)    # no reference to the knowledge base on any page or open file (D199)
    n_dev_only = len((left_out["pages"] | set(DEV_ONLY)) & public)
    print(f"  public site: {len(public)} pages ({DEV_DIR}/; open at the root: {', '.join(OPEN_PAGES)}, and "
          f"{len(public) - len(OPEN_PAGES) - n_dev_only} 'Coming soon' pages"
          f"{f', {n_dev_only} on {DEV_DIR}/ only' if n_dev_only else ''}) · admin site: {len(admin) + 1} pages ({ADMIN_DIR}/) · "
          f"open layer: {len(open_files)} files (the data of {', '.join(sorted(OPEN_PAGES))})")


_CSV_SEQ = [0]


def tbl(df, max_rows=8000, name="data"):
    """Render a table view with filter box and a full-data CSV download button.

    The download always carries ALL rows (the view may be capped at max_rows);
    the CSV lives inside the encrypted page — no unencrypted asset is created."""
    import json as _json

    n = len(df)
    shown = df.head(max_rows)
    t = shown.to_html(index=False, classes="data", na_rep="", border=0)
    note = f"<p class='meta'>{n:,} rows" + (
        f" (showing first {max_rows:,}; the download has all)" if n > max_rows else ""
    ) + "</p>"
    _CSV_SEQ[0] += 1
    cid = f"c{_CSV_SEQ[0]}"
    csv_js = (f"<script>window.CSVS=window.CSVS||{{}};"
              f"window.CSVS[{_json.dumps(cid)}]={_json.dumps(df.to_csv(index=False))};"
              f"</script>")
    btn = (f"<button class='dl' onclick='dlcsv({_json.dumps(cid)}, "
           f"{_json.dumps(name)})'>⬇ CSV ({n:,} rows)</button>")
    return (
        f"<section>{note}<div style='display:flex;gap:10px;align-items:center'>"
        f"<input class='filter' placeholder='filter rows…' oninput='filt(this)'>{btn}"
        f"</div>\n<div class='scroll'>{t}</div>{csv_js}</section>"
    )


# per-table reviewer notes (the schema page). build_schema_page warns about a table of this repo
# with none, so a new table gets its note in the same change.
_CODED = ("A row gets its window's <code>window_code</code> from the name it gives (the window's label); "
          "one that names no window of its version has no code, so the key does not check it, and "
          "<code>v_trk_window_links</code> lists it.")
NOTES = {
    "country_hazard": "The (country, hazard) pair — the identity everything hangs off: pipeline entries with no version yet, plus descriptive attributes that aren't approved per version (region, language, coordination group); the manual <code>retired</code> flag (a retired framework is hidden from the map whatever its versions say) and <code>technical_support</code> (OCHA supported the framework technically, without a funding commitment). The framework status everyone shows comes from <code>v_framework_lifecycle</code>. Hierarchy: country_hazard → framework_version → window → {window_trigger → trigger_event, window_activation, simulated_activation, backtest_event, window_funding, window_status}; ad hoc / early-action allocations and pre-arranged money outside a framework attach to the pair (adhoc_activation, adhoc_prearranged).",
    "window": "A framework version's trigger windows as BACKTESTED: analysis span (the RP denominator) and the years in it the backtest could not assess (<code>analysis_gap_years</code>, D221), all-in flag, monitored months, reported RP/prob. Each window has a code, <code>window_code</code>, that says what it is (<code>ws</code>, <code>wt_readiness</code>, <code>wt_action</code>, …; unique within its version, D207, D213): the tables below a window join it on (country, hazard, version, <code>window_code</code>) through declared keys, and <code>window_name</code> stays as its label. CERF's own window uids are in <code>cerf_uid_crosswalk</code>. <code>cannot_trigger_if</code> names the window of the same version after which this one cannot release. With <code>simulated_window_event</code> and <code>version_performance_reported</code> it is the version's backtest. Owned and edited here since 2026-10-05 (entries files with <code>op: replace</code>, this admin page); corrected as errors are found — <code>v_trk_backtest_check</code> lists the rows that break a rule. Written by a loader in another repository until then. <code>chance_unit</code> (D253): one chance to activate per <code>year</code> (a year or season: a year in the analysis span with no event did not activate) or per <code>event</code> (a storm, or any event counted one by one: only the listed events were assessed).",
    "window_trigger": "The conditions inside a window, joined by OR (D208): several can go off for the same window, which still activates once. A window with no row here has one implicit trigger, <code>main</code> (<code>v_window_trigger</code>), whose events are the window's own. Rows are entered where a window has more than one condition, and for every window whose historical activations are entered per event (D214); a trigger can carry analysis years and gap years of its own. <code>trigger_code</code> says what the trigger is (<code>forecast</code>, <code>obsv</code>, <code>readiness_forecast</code>, …; D213). How a window's triggers combine (D253): it activates when every <code>required</code> trigger is met and, if it has optional ones, at least one of them (all optional = any, the default; all required = all); <code>consecutive</code> = forecasts in a row that must meet the threshold; <code>cadence</code> = how often it is checked. Descriptive: the window's met events are entered in <code>simulated_window_event</code>.",
    "trigger_event": "Every event a trigger was tested on, met or not: a year, a date, a storm or any event the document names. Entered only for windows with rows in <code>window_trigger</code>. The window's own record (<code>simulated_window_event</code>, D252) stays what the return periods count; <code>v_trk_simulated_event_check</code> lists a year where the window's triggers, combined by their rule (D253), disagree with it.",
    "simulated_activation": "The years a version's trigger WOULD have fired, per window — never a real activation of the version itself (those are <code>window_activation</code>). Since D252 regenerated every night from <code>simulated_window_event</code> (its met events the return periods count, one row per year) and never edited directly; kept while the pages and the open site's code read it, dropped once the pages read <code>simulated_window_event</code> and that code is promoted. " + _CODED,
    "backtest_event": "Every event a version's backtest tested, met or not, one row per event and window (D189: the storms that would NOT have activated too). Since D252 regenerated every night from <code>simulated_window_event</code> (the named events of the windows that list them one by one) and never edited directly; kept while the pages and the open site's code read it, dropped once the pages read <code>simulated_window_event</code> and that code is promoted. " + _CODED,
    "simulated_window_event": "The window's simulated event record (D252, D254): what the trigger says of each event from the data, never a real activation (those are <code>window_activation</code>). Every event the window was assessed on — a year, a season, a storm, an outbreak — met, not met or not assessed (<code>met</code> NULL), at any date: before the reference years, in them, between them and the version taking effect, or after it, with the storm's IBTrACS <code>sid</code> where known. <code>met</code> is entered, never computed from the triggers; <code>trigger_event</code> is the detail below it, where known. The return periods count its met events of the reference span, by year (<code>v_window_history.counted</code>); <code>v_window_history</code> lists the record beside every real activation of the window (a met event after endorsement, never counted); its <code>kind</code> says which a row is (<code>simulated</code> or <code>activation</code>). Replaces <code>simulated_activation</code> and <code>backtest_event</code>, which <code>scripts/mirror_backtest.py</code> regenerates from it every night until the pages read the record and that code is promoted; <code>v_trk_simulated_event_check</code> lists disagreements.",
    "version_performance_reported": "A version's backtest result as published: the overall return period, probability and spend, one row per version (with <code>window</code> and <code>simulated_activation</code>, the version's backtest). <code>flag</code> is the flag the earlier crosswalk gave it. Owned here since 2026-10-05, like <code>window</code>; written by a loader in another repository until then.",
    "cerf_uid_crosswalk": "The window uids CERF's sheet uses (afg_drought_v2_wt1: its <code>uid</code> and <code>old_uid</code>), each with the window it stands for now and, where two of its windows are one window here, the trigger (D212). It keeps the financial-exposure app and the sheet matchable now that the tracker numbers versions its own way and names windows by what they are (D213); <code>v_cerf_window</code> lists the uids per window. The insurer's ids were taken out in November 2026 (D251).",
    "framework_version": "The unit that actually gets approved: one row per framework version (incl. superseded versions), first recorded from the team's records (<code>source='aa-team'</code>), the historical sweep of the OCHA AA web page and the pa-anticipatory-action monorepo (<code>source='ocha-web'/'pa-monorepo'</code>, with <code>doc_url</code>/<code>analysis_ref</code>), and since then entered here (<code>source='entered'</code>). Version-specific facts (budgets, sector budgets, coverage, calendar, activations, status) carry a <code>version</code>. The tracker numbers each framework's versions itself, from its first version on record (<code>version_no</code>, D212); CERF's own id is <code>cerf_version_id</code>.",
    "framework_status": "Operational lifecycle snapshots from every source sheet, kept side by side (PK includes <code>source</code>). Canonical <code>status</code> vocabulary; raw spelling preserved. This is deliberately distinct from the version status (<code>framework_version</code>).",
    "framework_focal_point": "Focal points by role from the 2026 planning sheet, attributed to the version in force at the snapshot date.",
    "framework_calendar": "Monthly markers recovered from cell <em>colors</em> in the planning sheet: green = trigger window, orange = framework finalization, red = proposal development; 'F' = finalization deadline.",
    "window_funding": "ALL framework funding, off the WINDOW: pre-arranged envelopes, co-financing and the agency × sector split (envelope rows have agency and sector NULL; never sum the two kinds together). <code>window_name</code> is one of the version's windows or a sentinel — <code>single</code> (one-window framework, window not named) / <code>unattributed</code> (a version-level figure for a multi-window framework: a curation queue, see <code>v_trk_funding_rollup</code>). Version totals are derived by <code>v_version_funding</code> under the version's rollup mode. Seeded from the sheets, earlier reads of the framework documents and browser entries; <code>provenance</code> says which. " + _CODED + " The sentinel rows have no code and are not listed there.",
    "people_covered": "People covered per framework, per source; includes double-activation assessment for cyclone frameworks.",
    "fund": "OCHA pooled funds only (CERF, CBPFs, regional funds) — the fund dimension every funding row references. Agency co-financing is deliberately NOT here (free-text financier on commitments instead). Seeded from the CBPF mirror's fund registry.",
    "window_activation": "A framework activation is a WINDOW firing: keyed (country, hazard, version, window, date, label). It joins its window by <code>window_code</code> and, where it is known, the trigger that fired it by <code>trigger_code</code> (D214). The code is given with the row or, when the row's label is one of its version's window names, filled in from it; the label is kept as written (an activation's money is matched by it), so it need not be the window's name. A row with no code is not checked by the key, and <code>v_trk_window_links</code> lists it (window <code>unspecified</code> aside). <code>event_date</code> is partial ISO at the source's precision.",
    "adhoc_activation": "Ad hoc AA and early-action allocations, off the (country, hazard) pair — no version, no window.",
    "adhoc_prearranged": "Anticipatory-action money a fund has set aside outside any framework and not yet released (D223), off the (country, hazard) pair. Never an activation and never released money: the pages add it to pre-arranged money while the non-framework layer is on, from the year of <code>arranged_date</code> until <code>ended_date</code> (empty = still pre-arranged). When it is released, a non-framework allocation (<code>adhoc_activation</code> with its <code>activation_funding</code>) takes over and the row here gets its <code>ended_date</code>.",
    "window_status": "Curated trigger state per window: <code>triggered</code> yes/no (+ date, note). It lives apart from <code>window</code> because the loader that wrote that table until 2026-10-05 emptied it on every run. A version is <i>fully triggered</i> when any window fired (all-in / exclusive rollup) or every window fired (independent windows); that, with validity, drives the framework status on the map. Seeded once from <code>window_activation</code> — a window is flagged when an activation names it, the version has a single window, or an activation is marked full. " + _CODED,
    "activation_funding": "One row per activation × fund allocation — the multi-fund reality (e.g. Nigeria floods Sep 2025 = CERF $5.0M + NHF $2.0M under one activation). <code>allocation_code</code> resolves through <code>aa.v_allocation</code> (CERF application codes and Country and Regional Fund codes alike). A CERF row with an allocation code takes OneGMS's approved amount and planned people every night (D232): a hand edit of either lasts until then. The activation it pays for takes the same planned people. An allocation split over several rows keeps its amounts as entered; its people go to the first row (by date, then window) and that row's activation only.",
    "activation_refund": "Money an activation sent back to its fund after it was paused or stopped (CERF, mostly), keyed like the activation's funding row (fund, and the allocation when known; NULL = the activation's only allocation from that fund). Every page counts released money net of these rows. OneGMS shows a refund months later, so it is recorded here first. A funding row with <code>match_method</code> 'provisional' is an amount entered before OneGMS recorded the CERF allocation; the nightly job gives it OneGMS's code and amount once the allocation appears.",
    "framework_activity": "What each organisation does under a framework version, in a line or two, read from the version's public framework document (the one named by its hash, with the pages). The map panel's Activities tab shows them; a version without lines of its own links to the latest version of the same framework that has them (lines are not carried across versions: the agencies change). A line whose document is not public is never shown.",
    "framework_partner": "Organisations with a role in a framework version (government counterparts, technical partners, sub-grantees named in the plan), extracted from the endorsed framework documents (scripts/import_partners.py) and curated here. Funded partners per allocation stay in <code>cerf_subgrant</code> / <code>cbpf_project_subip</code>: this is the framework's own list, which those cannot give.",
    "framework_document": "The document registry: which file is a version's framework document, by content hash (<code>sha256</code>). The bytes are archived in the dev blob, content-addressed (projects/ds-aa-tracking/raw/framework_documents/&lt;sha256&gt;.pdf), so a file several versions share (the Dry Corridor's one document for SLV/GTM/HND) is stored once; publication stays with OCHA (<code>version_document.official_url</code>). <code>is_public</code> false: never on the public site, though its text is still stored (<code>framework_document_page</code>). Written by scripts/register_documents.py or an entries file, and read-only in the admin page: a changed file is a new row, never an edit.",
    "version_document": "Version ⇄ document, many to many: a version can have several files (the endorsed original, the published rendition, translations, annexes) and a file can serve several versions (a shared regional document). <code>official_url</code> is the version's publication landing page; <code>superseded_by</code> names the file that replaced this one in the same role (one current endorsed and one current published file per version).",
    "framework_document_page": "The text of every registered document, page by page (D228), so a framework document can be searched and quoted with its page number. The nightly job (scripts/extract_document_text.py) reads each registered PDF that has no pages from the current extractor yet; a page without a text layer (a scan) is kept with text ''. Same audience as the file (<code>framework_document.is_public</code>). Read-only in the admin page.",
    "version_page": "One row per framework slug and version: scope, monitoring months, trigger facets, data sources, agencies, learning links and the Trigger windows table (<code>frontmatter</code>, <code>triggers</code>). The first rows were imported once on 2026-09-28, when this database became the record; later ones come from reads of the framework documents and from entries (<code>source</code> says which), and all are edited here. <code>body_md</code> is the page body, kept for reference.",
    "trigger_timeline": "When each trigger window of a framework version can activate, on its hazard's clock (the Model page's trigger timelines): storms in hours (<code>h</code>) and floods in days (<code>d</code>) before (−) / after (+) landfall or the flood peak, as a bar <code>lead_from</code> → <code>lead_to</code>; drought as the calendar <code>months</code> a trigger is checked, against the rainy season (<code>season_start</code>, <code>season_len</code>). A leg is a river or a season; <code>seq</code> orders the rows. Read by hand from the framework document and entered through entries files (<code>op: replace</code> per version); only the current version's rows are drawn.",
    "activation_funding_project": "The projects of a Country or Regional Fund allocation that an activation's money went to, where the allocation paid for other things too (Ethiopia's 2026 Third Reserve Allocation: $1M of anticipatory action beside a refugee response). The money-flow chart takes a release's grantees from the allocation it drew on: only these projects when the allocation is listed here, all of its projects when it is not.",
    "learning_document": "Learning products (AARs, evaluations, monitoring and activation reports, case studies, stories, research, guidance), per framework (country × hazard) or global, seeded from the AA Compendium of Available Resources (Sept 2026) and the AA website's resources list; the Learning page lists them. <code>internal</code> rows never render on the public pages.",
    "report_channel_inclusion": "Which frameworks/countries count toward which external reports per year (A-Hub, UK BCs, SG, CERF/OCHA annual reports, SF KPI, CPC), attributed to the version in force during the report year.",
    "plan_inclusion": "GHO/HNRP plan inclusion + AA feasibility flags per country-year, per source.",
    "start_network": "Start Fund anticipation alerts + Start READY membership per country (from the planning sheet).",
    "cirv": "CERF Index for Risk and Vulnerability, 2025 vintage (150 countries).",
    "cerf_subgrant": "Sub-granting to implementing partners: full CERF 2020–2025 + the curated AA set (with localization tagging). Deduplicated on (project, partner, amount).",
    "cerf_application_people": "Application-level beneficiary demographics (long format): planned/reached × sex-age/disability/displacement-category. GMS 2020–2024 + OneGMS planned figures.",
    "cerf_application_report": "RC/HC report metadata + the seven narrative sections per application (GMS 2020–2024 export).",
    "cerf_allocation_extra": "OneGMS fields the mirror lacks: the structured <code>Is AA Allocation</code> flag, onset type, response funding requirements, people affected.",
    "cerf_project_supplement": "Project-level markers + CVA from the Agency HQ Report export: gender/GBV/disability/cash markers, people receiving cash, CVA amount, displacement-category targeting.",
    "cerf_cva_history": "CVA by country × agency × emergency × year, 2020–2026 (aggregated to the sheet's grain). Parked: no allocation codes, so it can never link to anything — kept as context, may be revived for a CVA workstream; target-state CVA is project-level.",
    "emergency_type_override": "Re-tagged CERF allocations from the CERF workbook: the GMS emergency type vs the actual shock (mostly Flood→Storm, with the storm name).",
    "cerf_climate_coding": "CERF projects coded against climate-adaptation indicators (one row per project × indicator × coder; NULL value = blank cell). Hand coding on the unlisted climate-adaptation page, model runs (coders model-*) scored against it on the unlisted climate-coding-accuracy page (public password; the two link only to each other); indicator wording in scripts/page_climate.py.",
    "build_contribution": "Donor earmarks to the OCHA AA project itself (\"build\" money): not pooled-fund income, so not in the contribution mirrors. A handful of rows a year, entered by hand; donor names follow <code>v_contribution.donor</code> so they line up with the pooled-fund donors.",
    "funding_breakdown": "The earlier record's per-window, per-fund, agency and sector budgets: not loaded since 2026-09-28 (when this database became the record) and read-only in the admin page: only entries files and version relabels can change it. Superseded by <code>window_funding</code> (+ <code>v_window_funding_split</code>). Read only by <code>v_funding_by_sector</code>, <code>v_funding_by_agency</code> and <code>v_funding_by_window</code>, which no page uses; dropped with them after the next promote (D249).",
    "actual_activation": "The earlier record's activations: not loaded since 2026-09-28 (when this database became the record) and read-only in the admin page: only entries files and version relabels can change it. Superseded by <code>window_activation</code>. No page reads it since D249 (the Map takes links and full / partial flags from <code>window_activation</code>); dropped, with the views over it, after the next promote.",
    "activation_allocation": "The earlier record's links from activations to CERF allocations: not loaded since 2026-09-28 (when this database became the record) and read-only in the admin page: only entries files and version relabels can change it. Superseded by <code>activation_funding</code>. Three row kinds: link (framework, date, application code), NO_CERF (no application code), ADHOC_AA (no framework). Its one declared key: <code>application_code</code> → <code>cerf_allocation</code>. Read only by <code>v_aa_allocation</code> and <code>v_activation_funding</code>, which no page uses; dropped with them after the next promote (D249).",
    "entered_version": "A version as entered on the Data entry page (entry.html: upload the framework PDF or fill the form), one row per version, the last entry kept. The same save merges it into <code>framework_version</code> (an entered value wins; <code>source</code> 'entered' on a new row). Every field change is audited in <code>entry_audit</code>.",
    "entered_window": "The windows entered with a version on the Data entry page: basis, the trigger in plain words, the monitoring period. The posted windows are the version's (a replace-set), audited in <code>entry_audit</code>. Not merged into <code>window</code>, which holds the backtested windows.",
    "entered_window_funding": "No longer written by the Data entry page, which puts a window's money straight into <code>window_funding</code> (<code>provenance</code> 'entered'); its rows are from before that change.",
    "entry_audit": "Changes to the data, by row or by field: those made through the admin page (saves, deletes) and the Data entry page, each row an entries file applies (scripts/apply_entries.py; one whole-row entry per row), and the nightly corrections (the CERF sync, D232; provisional amounts resolved; version relabels) — who or what, when, the table, the row's key, the field, the old and the new value. Not every write: the import scripts (partners, learning documents) write without it. Append-only; read-only in the admin page.",
    "applied_entries": "The entries files the nightly job has applied (scripts/apply_entries.py), one row per file: its name, content hash, rows and who entered it. A file is applied once per content, so a later edit in the admin page is not overwritten by a re-run; a file whose content changes is applied again.",
    "page_count": "The open site's usage, as daily totals (D197): page views, map panels opened (the country or framework), language switches, downloads and links followed out, each with the page's language and phone or desktop; a view also with the referring site's host. Written only by the proxy's anonymous <code>POST /hit</code> (one row per day and combination, n + 1 per event) from the pages at the root, never dev/ or admin/; no IP address, identifier or time of day is stored (privacy.html says so to readers). Indicative counts, never audited: an anonymous endpoint can be inflated. The Site usage page (usage.html) shows them as a dashboard, loaded live from the proxy's <code>GET /usage</code>.",
    "assistant_question": "The questions put to the AA assistant (D248), one row each: the question, the countries, hazards, tables and tools it involved, how long it took, how it ended and the reader's rating. Written only by the assistant's own server through the proxy; read-only in the admin page and shown on the admin site's Assistant use page. No name, login or IP address is stored. The answer is kept only for a failure or a \"not helpful\"; questions, comments and answers are removed after 180 days. Not in the snapshots: the assistant reads those, and a year-end snapshot is kept for good.",
}

def main():
    e = stratus.get_engine(stage="dev")

    # ---------- schema page
    build_schema_page(e)

    # ---------- the site's pages
    import dashboards
    _DATA["d"] = dashboards.build_all(e, page, tbl)
    _DATA["e"] = e
    learning_map_links()
    import admin_page
    for t in undescribed(e):   # D154: another writer's new table is editable until it is listed
        print(f"::warning::aa.{t} is neither defined in schema.py nor listed in "
              "proxy/mirror_tables.json: if another repo writes it, list it there so the "
              "admin page stops offering to edit it")
    admin_page.build_admin(page)
    import page_usage   # the open site's page counts, as a dashboard (D197)
    page_usage.build(e, page, DATA_STAMP)
    import page_assistant_usage   # the AA assistant's questions, as a dashboard, live only (D248)
    page_assistant_usage.build(page)
    import page_backtest_table   # historical activations per framework, window and trigger, to check by eye (D221)
    page_backtest_table.build(e, page, DATA_STAMP)
    import page_climate
    page_climate.build(e, page)
    import page_accessibility
    page_accessibility.build(page)
    import page_privacy
    page_privacy.build(page)

    write_site()
    import figure_check
    figure_check.check()      # the figures shown on more than one page agree
    i18n.report_missing()


OWNER_BADGE = {
    "ds-aa-tracking": "<span class='badge b-new'>ds-aa-tracking</span>",
    "ds-cerf-supplement": "<span class='badge b-mirror'>ds-cerf-supplement</span>",
    "other": "<span class='badge'>other</span>",
}


ERD_STYLE = {
    "new": ("#e3f1e6", "#1c6b31"),
    "mirror": ("#fdf1dc", "#8a5c0a"),
    "ext": ("#e8f4f8", "#0b6079"),
}

# (name, owner, key-line) — key columns only, to keep the diagram readable. Every table this
# repo defines is a box here or in a cluster below: build_schema_page warns about one that is not.
ERD_NODES = [
    ("country_hazard", "new", "country_iso3 · hazard"),
    ("framework_version", "new", "+ version (the approved unit)"),
    ("framework_status", "new", "+ as_of · source"),
    ("framework_focal_point", "new", "+ role · person · as_of"),
    ("framework_calendar", "new", "+ month · phase"),
    ("window_status", "new", "+ window_name · triggered · triggered_on"),
    ("window_funding", "new", "+ window_name · kind · fund_code/financier · agency/sector"),
    ("people_covered", "new", "+ as_of · source"),
    ("fund", "new", "fund_code — OCHA pooled funds only"),
    ("window_activation", "new", "+ window_name · event_date · event_label"),
    ("adhoc_activation", "new", "+ event_type · event_date (off the pair)"),
    ("adhoc_prearranged", "new", "+ arranged_date · event_label · fund_code (off the pair)"),
    ("activation_funding", "new", "+ fund_code · allocation_code"),
    ("activation_refund", "new", "the funding row's key (money sent back)"),
    ("activation_funding_project", "new", "allocation_code · project_code"),
    ("report_channel_inclusion", "new", "report_year · channel + …"),
    ("cerf_subgrant", "new", "project_code · partner_name"),
    ("cerf_application_people", "new", "application_code · phase · grp"),
    ("cerf_application_report", "new", "application_code"),
    ("cerf_allocation_extra", "new", "application_code"),
    ("cerf_project_supplement", "new", "project_code"),
    ("cerf_climate_coding", "new", "project_code · indicator · coded_by"),
    ("emergency_type_override", "new", "application_code"),
    ("version_performance_reported", "new", "country_iso3 · hazard · version (reported RP/prob + source tabs)"),
    ("window", "new", "+ window_name · window_code (unique)"),
    ("window_trigger", "new", "+ window_code · trigger_code"),
    ("trigger_event", "new", "+ trigger_code · event_year · event_label"),
    ("simulated_activation", "new", "+ window_name · event_year"),
    ("backtest_event", "new", "+ window_name · event_year · event_label"),
    ("simulated_window_event", "new", "+ window_code · event_year · event_label"),
    ("cerf_uid_crosswalk", "new", "source · cerf_uid"),
    ("trigger_timeline", "new", "+ leg · seq"),
    ("framework_partner", "new", "+ name · source"),
    ("framework_activity", "new", "+ agency"),
    ("version_page", "new", "kb_framework · version (page record)"),
    ("version_document", "new", "+ sha256 (and its role)"),
    ("framework_document", "new", "sha256 (the file)"),
    ("framework_document_page", "new", "sha256 · page"),
    ("learning_document", "new", "id · country_iso3[] · hazard"),
    ("funding_breakdown", "new", "+ window · fund · agency · sector (frozen)"),
    ("actual_activation", "new", "kb_framework · event_date · window_name (frozen)"),
    ("activation_allocation", "new", "kb_framework+event_date ⇄ app_code (frozen)"),
    ("cerf_allocation", "mirror", "application_code"),
    ("cerf_project", "mirror", "project_code"),
    ("cerf_project_sector", "mirror", "project_code + sector"),
    ("cerf_project_country", "mirror", "project_code · country_iso3"),
    ("cerf_allocation_storm", "mirror", "application_code · sid"),
    ("cerf_supplement", "mirror", "application_code"),
    ("ibtracs_storms", "ext", "sid — storms schema"),
    ("cbpf_allocation", "mirror", "pooled_fund_id · allocation_type_id"),
    ("cbpf_fund", "mirror", "pf_id (pooled funds incl. RhPF)"),
    ("cbpf_project", "mirror", "chf_project_code — one implementing partner"),
    ("cbpf_project_cluster", "mirror", "+ cluster"),
    ("cbpf_project_subip", "mirror", "+ subip_name (sub-grants)"),
    ("v_allocation", "mirror", "union view: fund · allocation_code"),
]

# boxed groups: (graphviz id, label, nodes)
ERD_CLUSTERS = [
    # country-level context tables: keyed by country only, no framework relationship
    ("cluster_country", "country-level context (join on country_iso3 only)", [
        ("plan_inclusion", "new", "country_iso3 · year · source"),
        ("start_network", "new", "country_iso3 · as_of"),
        ("cirv", "new", "country_iso3 · year"),
        ("cerf_cva_history", "new", "country · agency · type · year"),
    ]),
    # what the Data entry page was given, and the records of the edits and of the site itself
    ("cluster_entry", "data entry and the site's own records", [
        ("entered_version", "new", "country_iso3 · hazard · version"),
        ("entered_window", "new", "+ window_name"),
        ("entered_window_funding", "new", "+ window_name · fund_code (no longer written)"),
        ("entry_audit", "new", "id · table_name · row_key · field"),
        ("applied_entries", "new", "name (an entries file) · sha256"),
        ("page_count", "new", "day · page · event · detail · lang · device · referrer"),
        ("build_contribution", "new", "donor · year · purpose · source"),
    ]),
]

# crow's-foot cardinalities: child end (tail) / parent end (head)
TAIL = {"many": "crowtee", "many0": "crowodot", "one0": "teeodot"}
HEAD = {"one": "teetee", "one0": "teeodot", "many": "crowtee", "many0": "crowodot"}

# (child, parent, label, child_card, parent_card). Whether an edge is a declared foreign key is
# read from the database (erd_edges): a key's edge is drawn solid and labelled with its columns,
# and a key with no edge here is drawn anyway. The rest are joins by convention, drawn dashed.
# The labels here are what an edge shows when the database lacks its key (schema_doc_gaps warns).
ERD_EDGES = [
    ("framework_version", "country_hazard", "country+hazard", "many0", "one"),
    ("framework_status", "framework_version", "", "many0", "one0"),
    ("framework_focal_point", "framework_version", "", "many0", "one0"),
    ("framework_calendar", "framework_version", "", "many0", "one0"),
    ("window_status", "window", "window_code", "one0", "one"),
    ("window_funding", "window", "window_code", "many0", "one"),
    ("people_covered", "framework_version", "", "many0", "one0"),
    ("window_activation", "window", "window_code", "many0", "one"),
    ("window_activation", "window_trigger", "window_code · trigger_code", "many0", "one0"),
    ("adhoc_activation", "country_hazard", "country · hazard (no version, no window)", "many", "one"),
    ("adhoc_prearranged", "country_hazard", "country · hazard (no version, no window)", "many", "one"),
    ("adhoc_prearranged", "fund", "fund_code", "many", "one"),
    ("activation_funding", "window_activation", "", "many0", "one0"),
    ("activation_funding", "adhoc_activation", "", "many0", "one0"),
    ("activation_funding", "fund", "fund_code", "many", "one"),
    ("activation_refund", "activation_funding", "fund_code · allocation_code", "many0", "one"),
    ("activation_funding_project", "activation_funding", "allocation_code", "many0", "many"),
    ("activation_funding_project", "cbpf_project", "project_code → chf_project_code", "many0", "one"),
    ("report_channel_inclusion", "framework_version", "", "many0", "one0"),
    ("version_performance_reported", "framework_version", "country_iso3 · hazard · version", "one0", "one0"),
    ("window", "framework_version", "country_iso3 · hazard · version", "many0", "one"),
    ("window", "window", "cannot_trigger_if → window_code", "many0", "one0"),
    ("window_trigger", "window", "window_code", "many0", "one"),
    ("trigger_event", "window_trigger", "window_code · trigger_code", "many0", "one"),
    ("simulated_activation", "window", "window_code", "many0", "one"),
    ("backtest_event", "window", "window_code", "many0", "one"),
    ("simulated_window_event", "window", "window_code", "many0", "one"),
    ("cerf_uid_crosswalk", "window", "window_code", "many0", "one"),
    ("cerf_uid_crosswalk", "window_trigger", "window_code · trigger_code", "many0", "one0"),
    ("trigger_timeline", "framework_version", "", "many0", "one"),
    ("framework_partner", "framework_version", "", "many0", "one0"),
    ("framework_activity", "framework_version", "", "many0", "one"),
    ("framework_activity", "framework_document", "sha256", "many0", "one"),
    ("version_page", "framework_version", "kb_framework · version", "one0", "one0"),
    ("version_document", "framework_version", "", "many0", "one"),
    ("version_document", "framework_document", "sha256", "many0", "one"),
    ("framework_document_page", "framework_document", "sha256", "many0", "one"),
    ("learning_document", "country_hazard", "country_iso3[] · hazard (none: global)", "many0", "many0"),
    ("funding_breakdown", "window", "", "many0", "one0"),
    ("actual_activation", "window", "country · hazard · version · window_name", "many0", "one0"),
    ("activation_funding", "v_allocation", "allocation_code", "many0", "one0"),
    ("activation_allocation", "actual_activation", "kb_framework · event_date", "many0", "one0"),
    ("activation_allocation", "cerf_allocation", "application_code", "many0", "one0"),
    ("cerf_project", "cerf_allocation", "application_code", "many0", "one0"),
    ("cerf_project_sector", "cerf_project", "", "many", "one"),
    ("cerf_project_country", "cerf_project", "", "many", "one"),
    ("cerf_project_supplement", "cerf_project", "", "one0", "one"),
    ("cerf_subgrant", "cerf_project", "project_code", "many0", "one0"),
    ("cerf_climate_coding", "cerf_project", "project_code", "many0", "one"),
    ("cerf_allocation_storm", "cerf_allocation", "", "many", "one"),
    ("cerf_allocation_storm", "ibtracs_storms", "sid (m:n via link table)", "many", "one"),
    ("cbpf_allocation", "cbpf_fund", "pooled_fund_id", "many", "one"),
    ("cbpf_project", "cbpf_allocation", "pooled_fund_id + allocation_type_id", "many0", "one0"),
    ("cbpf_project_cluster", "cbpf_project", "", "many", "one"),
    ("cbpf_project_subip", "cbpf_project", "", "many", "one"),
    ("cerf_allocation", "v_allocation", "", "one0", "one"),
    ("cbpf_allocation", "v_allocation", "", "one0", "one"),

    ("cerf_supplement", "cerf_allocation", "", "one0", "one"),
    ("cerf_allocation_extra", "cerf_allocation", "", "one0", "one0"),
    ("cerf_application_people", "cerf_allocation", "", "many", "one0"),
    ("cerf_application_report", "cerf_allocation", "", "one0", "one0"),
    ("emergency_type_override", "cerf_allocation", "", "one0", "one0"),
    ("entered_version", "framework_version", "merged into it on save", "one0", "one"),
    ("entered_window", "entered_version", "", "many0", "one"),
    ("entered_window_funding", "entered_window", "", "many0", "one"),
]

# the columns of a key that every framework-level table shares: a key's edge label leaves them out
_KEY_PREFIX = ("country_iso3", "hazard", "version")


def erd_foreign_keys(e):
    """The declared foreign keys of the aa schema, one row per key: child, parent, the columns on
    each side (in key order) and whether every child column is NOT NULL and the key validated
    (a key added NOT VALID may still have rows that reference nothing)."""
    return pd.read_sql(
        """SELECT c.conname, rel.relname AS child, frel.relname AS parent,
                  array_agg(a.attname::text ORDER BY k.ord) AS child_cols,
                  array_agg(fa.attname::text ORDER BY k.ord) AS parent_cols,
                  bool_and(a.attnotnull) AND c.convalidated AS not_null
           FROM pg_constraint c
           JOIN pg_class rel ON rel.oid = c.conrelid
           JOIN pg_namespace ns ON ns.oid = rel.relnamespace
           JOIN pg_class frel ON frel.oid = c.confrelid
           CROSS JOIN LATERAL unnest(c.conkey, c.confkey) WITH ORDINALITY AS k(ck, fk, ord)
           JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.ck
           JOIN pg_attribute fa ON fa.attrelid = c.confrelid AND fa.attnum = k.fk
           WHERE c.contype = 'f' AND ns.nspname = 'aa'
           GROUP BY c.conname, c.convalidated, rel.relname, frel.relname
           ORDER BY child, parent, c.conname""",
        e,
    )


def _fk_label(child_cols, parent_cols):
    """A key's columns past the shared (country, hazard, version) prefix; 'a → b' where the
    child's column has another name than the parent's."""
    pairs = list(zip(child_cols, parent_cols))
    while pairs and pairs[0][0] == pairs[0][1] and pairs[0][0] in _KEY_PREFIX:
        pairs.pop(0)
    pairs = pairs or list(zip(child_cols, parent_cols))     # a key on the shared columns alone
    return " · ".join(c if c == p else f"{c} → {p}" for c, p in pairs)


def _erd_node(name, owner, keys):
    bg, fg = ERD_STYLE[owner]
    return (
        f'  {name} [label=<<table border="0" cellborder="1" cellspacing="0" cellpadding="4">'
        f'<tr><td bgcolor="{bg}"><font color="{fg}"><b>{name}</b></font></td></tr>'
        f'<tr><td bgcolor="white"><font point-size="9" color="#444">{keys}</font></td></tr>'
        f"</table>>];"
    )


def build_erd_legend():
    """Cheat-sheet SVG for the crow's-foot glyphs, rendered with the same graphviz
    arrowheads the ERDs use so the symbols match exactly."""
    import shutil
    import subprocess

    dot_bin = shutil.which("dot") or "/opt/homebrew/bin/dot"
    rows = [
        ("teetee", "exactly one", "solid", "#8a97a8"),
        ("teeodot", "zero or one", "solid", "#8a97a8"),
        ("crowtee", "one or many", "solid", "#8a97a8"),
        ("crowodot", "zero or many", "solid", "#8a97a8"),
        ("none", "join by convention (not a declared key)", "dashed", "#8a97a8"),
        ("none", "declared foreign key", "solid", "#1c6b31"),
    ]
    lines = [
        "digraph legend {",
        '  rankdir=LR; ranksep=0.25; nodesep=0.12;',
        '  graph [fontname="Helvetica", pad="0.15"];',
        '  node [fontname="Helvetica", fontsize=10];',
        '  edge [arrowsize=0.9];',
    ]
    for i, (glyph, label, style, color) in enumerate(rows):
        lines.append(
            f'  l{i} [shape=plaintext label="{label}"];'
        )
        lines.append(
            f'  t{i} [shape=box label="" width=0.22 height=0.16 color="#9aa7b5"];'
        )
        pw = "1.6" if color != "#8a97a8" else "1.0"
        lines.append(
            f'  l{i} -> t{i} [arrowhead="{glyph}", style={style}, color="{color}",'
            f' penwidth={pw}, minlen=2];'
        )
    lines.append("}")
    svg = subprocess.run([dot_bin, "-Tsvg"], input="\n".join(lines).encode(),
                         capture_output=True, check=True).stdout.decode()
    svg = svg[svg.index("<svg"):]
    return svg.replace("<svg ", "<svg style='max-width:100%;height:auto' ", 1)


LEGEND_CARD = (
    "<div class='card'><b>How to read the diagram</b> — edges point child → parent "
    "(fact → the thing it belongs to). The symbol touching each box states the "
    "cardinality at that end: the glyph at the <em>parent</em> end reads “each child "
    "row relates to … parent row(s)”, the glyph at the <em>child</em> end reads "
    "“each parent row has … child row(s)”.<br>{svg}</div>"
)


def erd_edges(fks):
    """ERD_EDGES with the database's foreign keys folded in: [(child, parent, label, child_card,
    parent_card, declared)]. A key's edge is solid, labelled with the key's columns, and at the
    parent end 'exactly one' only when every child column is NOT NULL (a row with a NULL key
    column references nothing); a key with no edge in ERD_EDGES gets one ('zero or many')."""
    keys = {}
    for _, k in fks.iterrows():
        keys.setdefault((k["child"], k["parent"]), []).append(k)
    edges, seen = [], set()
    for child, parent, label, ccard, pcard in ERD_EDGES:
        ks = keys.get((child, parent))
        if ks:
            seen.add((child, parent))
            label = " / ".join(_fk_label(k["child_cols"], k["parent_cols"]) for k in ks)
            pcard = "one" if all(k["not_null"] for k in ks) else "one0"
        edges.append((child, parent, label, ccard, pcard, bool(ks)))
    for (child, parent), ks in keys.items():
        if (child, parent) not in seen:
            edges.append((child, parent,
                          " / ".join(_fk_label(k["child_cols"], k["parent_cols"]) for k in ks),
                          "many0", "one" if all(k["not_null"] for k in ks) else "one0", True))
    return edges


def build_erd(edges, present=None):
    """Crow's-foot ERD rendered to SVG with graphviz (brew install graphviz).

    Cardinality glyphs: crow = many, double bar = exactly one, bar+circle =
    zero-or-one; crow+circle = zero-or-many. Solid green = declared FK; dashed =
    join by convention. edges: erd_edges(). present: the names the database has; a box for
    anything else (a table schema.py defines whose schema run has not happened yet) and its
    edges are left out."""
    if present is not None:
        keep = lambda n: n in present  # noqa: E731
        edges = [x for x in edges if keep(x[0]) and keep(x[1])]
    else:
        keep = lambda n: True  # noqa: E731
    import shutil
    import subprocess

    dot_bin = shutil.which("dot") or "/opt/homebrew/bin/dot"
    lines = [
        "digraph aa {",
        '  rankdir=RL; splines=true;',
        '  graph [fontname="Helvetica", pad="0.3", nodesep=0.3, ranksep=1.2];',
        '  node [shape=none, fontname="Helvetica", fontsize=11];',
        '  edge [fontname="Helvetica", fontsize=8.5, color="#8a97a8",'
        ' fontcolor="#5a6675", dir=both, arrowsize=0.7];',
    ]
    for name, owner, keys in ERD_NODES:
        if keep(name):
            lines.append(_erd_node(name, owner, keys))
    for cid, label, nodes in ERD_CLUSTERS:
        lines.append(f'  subgraph {cid} {{')
        lines.append(f'    label="{label}";')
        lines.append('    fontname="Helvetica"; fontsize=10; color="#c8d2dc"; style=dashed;')
        for name, owner, keys in nodes:
            if keep(name):
                lines.append("  " + _erd_node(name, owner, keys))
        lines.append("  }")
    for child, parent, label, ccard, pcard, fk in edges:
        attrs = [
            f'arrowtail="{TAIL[ccard]}"',
            f'arrowhead="{HEAD[pcard]}"',
        ]
        if label:
            attrs.append(f'label="{label}"')
        if fk:
            attrs.append('style=solid color="#1c6b31" penwidth=1.6')
        else:
            attrs.append("style=dashed")
        lines.append(f"  {child} -> {parent} [{' '.join(attrs)}];")
    lines.append("}")
    svg = subprocess.run(
        [dot_bin, "-Tsvg"], input="\n".join(lines).encode(),
        capture_output=True, check=True,
    ).stdout.decode()
    svg = svg[svg.index("<svg"):]
    svg = svg.replace("<svg ", "<svg style='max-width:100%;height:auto' ", 1)
    return svg


def schema_doc_gaps(tables, views, fks):
    """What the schema page's hand-written parts miss, as messages: a table of this repo with no
    note or no box in the diagram, a box naming nothing in the database, a key whose tables are
    not both drawn. tables / views: the names in the database."""
    drawn = {n for n, *_ in ERD_NODES} | {n for _, _, nodes in ERD_CLUSTERS for n, *_ in nodes}
    # (a table kept out of the snapshots, D248, is in no build's database but a laptop's: not drawn)
    from ds_aa_tracking.snapshot import NOT_EXPORTED
    ours = ((set(trk_schema.TABLES) | set(trk_schema.DURABLE_TABLES)) & set(tables)) - NOT_EXPORTED
    gaps = [f"aa.{t} has no note on the schema page (build_site.NOTES)" for t in sorted(ours - set(NOTES))]
    gaps += [f"aa.{t} is not drawn in the schema page's diagram (build_site.ERD_NODES)"
             for t in sorted(ours - drawn)]
    pending = (set(trk_schema.TABLES) | set(trk_schema.DURABLE_TABLES)) - set(tables)
    gaps += [f"the schema page's diagram draws {n}, which is not in the aa schema"
             for n in sorted(drawn - set(tables) - set(views) - {"ibtracs_storms"} - pending)]
    # a table schema.py defines that the database read does not have yet: its box is left out
    # until the schema run creates it (build_erd's `present`)
    gaps += [f"aa.{n} is defined in schema.py but not in the database the build read (its schema "
             "run has not happened yet): the schema page leaves its box out" for n in sorted(drawn & pending)]
    gaps += [f"the foreign key {k['conname']} joins aa.{k['child']} to aa.{k['parent']}, "
             "which the schema page's diagram does not both draw"
             for _, k in fks.iterrows() if not {k["child"], k["parent"]} <= drawn]
    # a key on a table the database does not have yet goes with that table's notice above
    on_pending = {k for k, tb in _declared_key_tables().items() if tb in pending}
    gaps += [f"the foreign key {k}, which schema.py adds, is not in the database the build read "
             "(not migrated yet, or lost in the restore): the schema page draws its edge dashed"
             for k in sorted(set(_declared_keys()) - set(fks["conname"]) - on_pending)]
    # a table schema.py defines but the database read does not have yet (its migration has not
    # run) keeps its note quietly
    gaps += [f"the schema page has a note for aa.{t}, which is not in the aa schema"
             for t in sorted(set(NOTES) - set(tables) - set(trk_schema.TABLES)
                             - set(trk_schema.DURABLE_TABLES))]
    gaps += [f"the schema page's diagram has an edge from {c} to {p}, and does not draw {n}"
             for c, p, *_ in ERD_EDGES for n in (c, p) if n not in drawn]
    return gaps


# the one key schema.py does not add itself (its table was created elsewhere; schema.py says so)
_KEYS_NOT_IN_MIGRATIONS = ("activation_allocation_application_code_fkey",)


def _declared_key_tables():
    """{key name: the table schema.py's migrations add it to}."""
    return {m.group(2): m.group(1) for ddl in trk_schema.ADDITIVE_MIGRATIONS
            for m in re.finditer(r"ALTER\s+TABLE\s+aa\.(\w+)\s+ADD\s+CONSTRAINT\s+(\w+)\s+FOREIGN\s+KEY", ddl)}


def _declared_keys():
    """The foreign keys the database should have: the ones schema.py's migrations add, and
    _KEYS_NOT_IN_MIGRATIONS."""
    added = {m for ddl in trk_schema.ADDITIVE_MIGRATIONS
             for m in re.findall(r"ADD\s+CONSTRAINT\s+(\w+)\s+FOREIGN\s+KEY", ddl)}
    return sorted(added | set(_KEYS_NOT_IN_MIGRATIONS))


def build_schema_page(e):
    """Column-level documentation of the whole `aa` schema, grouped by owning repo."""
    cols = pd.read_sql(
        """SELECT c.table_name, c.ordinal_position, c.column_name, c.data_type,
                  c.is_nullable, c.column_default
           FROM information_schema.columns c
           JOIN information_schema.tables t
             ON t.table_schema = c.table_schema AND t.table_name = c.table_name
           WHERE c.table_schema = 'aa' AND t.table_type = 'BASE TABLE'
           ORDER BY c.table_name, c.ordinal_position""",
        e,
    )
    cons = pd.read_sql(
        """SELECT rel.relname AS table_name, con.conname,
                  pg_get_constraintdef(con.oid) AS definition
           FROM pg_constraint con
           JOIN pg_class rel ON rel.oid = con.conrelid
           JOIN pg_namespace ns ON ns.oid = rel.relnamespace
           WHERE ns.nspname = 'aa'
           ORDER BY rel.relname, con.contype DESC""",
        e,
    )
    idx = pd.read_sql(
        """SELECT tablename AS table_name, indexname, indexdef
           FROM pg_indexes WHERE schemaname = 'aa'
           ORDER BY tablename, indexname""",
        e,
    )
    all_views = pd.read_sql(
        """SELECT table_name FROM information_schema.views
           WHERE table_schema='aa' ORDER BY table_name""",
        e,
    )["table_name"].tolist()
    fks = erd_foreign_keys(e)
    edges = erd_edges(fks)
    for gap in schema_doc_gaps(cols["table_name"].unique(), all_views, fks):
        print(f"::warning::{gap}")
    # D252: a return period from the window's event record that differs from the one the pages
    # show means the nightly regeneration of the backtest tables did not run or failed
    if "v_trk_simulated_event_check" in all_views:
        for r in pd.read_sql("SELECT * FROM aa.v_trk_simulated_event_check WHERE position('activation year' in problem) > 0",
                             e).itertuples():
            print(f"::warning::event record vs backtest tables: {r.country_iso3} {r.hazard} {r.version} "
                  f"{r.window_code or ''}: {r.problem}")

    def owner_of(t):
        if t in trk_schema.TABLES or t in trk_schema.DURABLE_TABLES:
            return "ds-aa-tracking"
        if mirror_of(t):
            return MIRRORS["repo"]
        return "other"

    sections = [
        "<div class='card'>Column-level schema of every table in <code>aa</code>, read from the "
        f"dev DB ({html.escape(DATA_STAMP)}) through <code>information_schema</code> and "
        "<code>pg_catalog</code>, grouped by the repo that owns (i.e. is the single writer of) "
        "each table. Constraints and indexes are shown as Postgres reports them; row counts are "
        "as of that copy. The view SQL at the bottom is this repo's (every view "
        "<code>schema.py</code> defines); the mirror repo's view definitions are documented in "
        "that repo.</div>"
    ]
    sections.append("<h2>ERD</h2>" + LEGEND_CARD.format(svg=build_erd_legend()))
    n_fk = len(fks)
    sections.append(
        "<div class='card'><p class='meta'>"
        "<span class='badge b-new'>ds-aa-tracking</span>"
        "<span class='badge b-mirror'>ds-cerf-supplement</span> · "
        "Crow's-foot notation: crow = many, double bar = exactly one, bar+circle = "
        "zero-or-one, crow+circle = zero-or-many. Solid green edges = the schema's "
        f"{n_fk} declared foreign key{'s' if n_fk != 1 else ''}, read from the database and "
        "labelled with their columns after (country, hazard, version); dashed = joins by "
        "convention, which the database does not enforce. "
        "<b>Version and window first:</b> a version's facts attach to "
        "<code>framework_version</code> (the approved unit), and its money, activations and "
        "backtest to its windows (<code>window</code>, joined by <code>window_code</code>); "
        "<code>country_hazard</code> holds only the pair's identity and descriptive "
        "attributes, and money outside a framework hangs off the pair. Two boxes group tables: "
        "the country-level context (joined on country alone), and data entry with the site's "
        "own records. <b>Edits:</b> changes made through the admin page and "
        "the Data entry page, the entries files the nightly job applies and the nightly CERF "
        "sync are logged in <code>entry_audit</code>; the <code>entered_*</code> tables hold "
        "what the Data entry page was given.</p>"
        f"<div class='scroll' style='max-height:none'>"
        f"{build_erd(edges, set(cols['table_name']) | set(all_views) | {'ibtracs_storms'})}</div></div>"
    )
    tables = sorted(cols["table_name"].unique(), key=lambda t: (owner_of(t) != "ds-aa-tracking", t))
    for owner in ("ds-aa-tracking", "ds-cerf-supplement", "other"):
        group = [t for t in tables if owner_of(t) == owner]
        if not group:
            continue
        sections.append(f"<h2 style='border-bottom:2px solid #cbd6e2;padding-bottom:6px'>"
                        f"{OWNER_BADGE[owner]} {len(group)} tables</h2>")
        for t in group:
            n = pd.read_sql(f"SELECT count(*) AS n FROM aa.{t}", e)["n"].iloc[0]
            tc = cols[cols["table_name"] == t][
                ["column_name", "data_type", "is_nullable", "column_default"]
            ].rename(columns={"is_nullable": "nullable", "column_default": "default"})
            tc["default"] = tc["default"].fillna("").str.replace("::.*", "", regex=True)
            note = NOTES.get(t)
            keys = cons[cons["table_name"] == t]
            uniq_idx = idx[
                (idx["table_name"] == t)
                & idx["indexdef"].str.contains("UNIQUE")
                & ~idx["indexname"].str.endswith("_pkey")
            ]
            key_bits = [
                f"<li><code>{html.escape(r['conname'])}</code>: "
                f"<code>{html.escape(r['definition'])}</code></li>"
                for _, r in keys.iterrows()
            ] + [
                f"<li><code>{html.escape(r['indexname'])}</code>: "
                f"<code>{html.escape(r['indexdef'].split(' USING ')[-1])}</code> (unique index)</li>"
                for _, r in uniq_idx.iterrows()
            ]
            keys_html = (
                f"<ul class='tight'>{''.join(key_bits)}</ul>" if key_bits
                else "<p class='meta'>no PK/unique constraint (append-only fact "
                     "table; see notes)</p>"
            )
            sections.append(
                f"<div class='card'><h3 style='margin:2px 0'>aa.{t}"
                f"<span class='meta' style='font-weight:400'> — {n:,} rows</span></h3>"
                + (f"<p class='meta'>{note}</p>" if note else "")
                + keys_html
                + tbl_plain(tc)
                + "</div>"
            )

    sections.append("<h2>Views owned by ds-aa-tracking (SQL)</h2>")
    for name, ddl in trk_schema.VIEWS.items():
        sql = ddl.split("AS", 1)[1].strip() if "AS" in ddl else ddl
        sections.append(
            f"<div class='card'><h3 style='margin:2px 0'>aa.{name}</h3>"
            f"<pre style='overflow-x:auto;font-size:12px;background:#f6f8fa;"
            f"padding:10px;border-radius:4px'>{html.escape(sql)}</pre></div>"
        )
    others = [v for v in all_views if v not in trk_schema.VIEWS]
    if others:
        sections.append(
            "<p class='meta'>Other views in the schema: "
            + ", ".join(f"<code>aa.{v}</code> ({MIRRORS['repo'] if mirror_of(v) else 'writer unknown'})"
                        for v in others)
            + ". Their definitions are documented in the repo that writes them.</p>"
        )
    page("schema.html", "DB schema — the full aa schema by owner", "\n".join(sections))


def tbl_plain(df):
    return (
        "<div class='scroll' style='max-height:none'>"
        + df.to_html(index=False, classes="data", na_rep="", border=0)
        + "</div>"
    )


if __name__ == "__main__":
    main()
