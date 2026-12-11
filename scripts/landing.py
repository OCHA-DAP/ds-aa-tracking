"""Landing page: zoomable world map → country → framework → version.

Click a country: the map zooms to it and draws the subnational areas in scope of the
current version of each framework there (KB `geographic_scope` names matched to CODAB
admin boundaries from the team blob cache). The sidebar lists the country's frameworks;
selecting one shows the chosen version's monitoring months, triggers (KB "Trigger
windows" table + backtested windows), budget by agency/fund, and every recorded
activation across ALL versions (flagged when it fired under a different version), with
the authoritative framework document linked per version.

Geometry is emitted as one small `adm-<ISO3>.json` per country in site_build (fetched
lazily by the page); CODAB layers are cached under data/codab/ (gitignored).
"""

import difflib
import json
import re
import unicodedata
from html import escape as html_escape
from html import unescape as html_unescape
from pathlib import Path

import ocha_icons
import pandas as pd
import site_i18n as i18n
from site_i18n import ATTR, TB, T

from ds_aa_tracking.kb_pages import load_version_pages

ROOT = Path(__file__).parents[1]
OUT = ROOT / "site_build"
CACHE = ROOT / "data" / "fieldmaps"

import copy
import datetime as _dt
import math
from decimal import ROUND_HALF_UP, Decimal

# ---- projections. World view: Equal Earth (endorsed by UN GA resolution A/80/L.104,
# 4 Sep 2026), centred on 30°E so the portfolio (Americas → Pacific) sits in frame.
# Country view: a local equirectangular fit (cos(lat) corrected) — the page morphs
# between the two. The same constants live in the JS below; keep them in sync.
EE_A1, EE_A2, EE_A3, EE_A4 = 1.340264, -0.081106, 0.000893, 0.003796
EE_LAM0 = 30.0
FRAME = (-112.0, -42.0, 184.0, 52.0)   # lon0, lat0, lon1, lat1 shown in the world view
VB_W = 980.0
S_MAX_DEG = 0.8                         # never zoom tighter than this many degrees across


def equal_earth(lon, lat):
    """Equal Earth forward projection (Šavrič, Patterson & Jenny 2018), y up."""
    lam = math.radians(((lon - EE_LAM0 + 540) % 360) - 180)
    th = math.asin(math.sqrt(3) / 2 * math.sin(math.radians(lat)))
    t2 = th * th
    t6 = t2 * t2 * t2
    x = 2 * math.sqrt(3) * lam * math.cos(th) / (3 * (9 * EE_A4 * t6 * t2 + 7 * EE_A3 * t6
                                                      + 3 * EE_A2 * t2 + EE_A1))
    y = th * (EE_A4 * t6 * t2 * th + EE_A3 * t6 * th + EE_A2 * t2 * th + EE_A1)
    return x, -y


def _frame_bbox():
    pts = []
    lon0, lat0, lon1, lat1 = FRAME
    for i in range(0, 101):
        f = i / 100
        pts.append(equal_earth(lon0 + (lon1 - lon0) * f, lat0))
        pts.append(equal_earth(lon0 + (lon1 - lon0) * f, lat1))
        pts.append(equal_earth(lon0, lat0 + (lat1 - lat0) * f))
        pts.append(equal_earth(lon1, lat0 + (lat1 - lat0) * f))
    xs = [x for x, _ in pts]; ys = [y for _, y in pts]
    return min(xs), min(ys), max(xs), max(ys)


EE_BBOX = _frame_bbox()
VB_H = VB_W * (EE_BBOX[3] - EE_BBOX[1]) / (EE_BBOX[2] - EE_BBOX[0])
VB_X, VB_Y = 0.0, 0.0
W, H = VB_W, VB_H                       # kept for callers; the view box is 0 0 VB_W VB_H

# Lifecycle colours, glyphs, callout directions and centroids mirror the KB public map
# (ds-knowledge-base/scripts/gen_public_site.py) so the two sites read the same.
# framework status (aa.v_framework_lifecycle): 'updating' shares the active colour, hatched
STATUS_COLOR = {"active": "#0074B7", "updating": "#0074B7", "development": "#64BDEA"}
STATUS_LABEL = {"active": "Active", "updating": "Being updated", "development": "In development"}
# map layers (index.html toggles). A pair can sit on several layers; the pin takes the
# style of the first ENABLED layer in this order (a framework with ad hoc allocations is
# drawn as a framework while the framework layer is on).
LAYER_ORDER = ("framework", "retired", "adhoc", "tech")
LAYER_COLOR = {"adhoc": "#72BF44", "retired": "#999999", "tech": "#763F98"}
LAYER_LABEL = {"framework": "Current frameworks", "adhoc": "Non-framework allocations", "retired": "Retired",
               "tech": "Technical support"}
DISP_LABEL = {**STATUS_LABEL, "retired": "Retired", "pipeline": "No framework version yet",
              "adhoc": "Non-framework allocation"}   # owner, 2026-10-30: not "... allocations only"
# year selector: the first year it offers (the annual pre-arranged series starts here —
# dashboards._backfill_years) and the status-report -> lifecycle mapping, the CASE that
# aa.v_framework_lifecycle applies to a framework with no version (anything else: not shown)
YEAR_FIRST = 2020
SHEET_LIFECYCLE = {"active": "active", "activated_implementing": "active", "monitoring": "active",
                   "under_revision": "updating", "expired": "updating",
                   "under_development": "development", "project_finalization": "development",
                   "dormant": "retired", "retired": "retired"}
# trigger-validation Drive folder (rendered in the Model pillar when non-empty)
TRIGGER_VALIDATION_URL = ""
# framework_version.analysis_ref is 'repo@branch:path' in the team's GitHub org
ANALYSIS_REPO_BASE = "https://github.com/OCHA-DAP/"
HAZ_COLOR = {"flood": "#0074B7", "drought": "#F58220", "storm": "#A05FB4",
             "cholera": "#338C46", "plague": "#CF9220"}
HAZ_LABEL = {"storm": "Trop. cyclones", "flood": "Floods", "drought": "Drought",
             "cholera": "Cholera", "plague": "Plague", "food_insecurity": "Food insecurity",
             "locusts": "Locusts", "general": "No specific hazard"}
# technical support not tied to one hazard (owner, 2026-11-09, D202): its pair takes the hazard
# GENERAL and holds technical support only, never a framework version or an allocation (the build
# warns when one does). GENERAL_ON_OPEN: the open map shows them too (owner, 2026-11-09: "get it on
# prod"); False leaves them on the development map only, as the fund switch first was (D201).
GENERAL = "general"
GENERAL_ON_OPEN = True
# what the open site leaves out for it (open_map_countries fills it; build_site.write_site reads
# it): the pages of these pairs get no "Coming soon" page at the root, and a country left with no
# pin on the open map keeps its geometry file on the development site only
OPEN_LEFT_OUT = {"pages": set(), "geo": set()}
# the tracking sheets' status codes as words (the Map panel quotes them; a code is never shown)
SHEET_STATUS_LABEL = {"active": "active", "activated_implementing": "activated, being implemented",
                      "monitoring": "monitoring", "under_revision": "under revision", "expired": "expired",
                      "under_development": "in development", "project_finalization": "being finalised",
                      "dormant": "dormant", "retired": "retired", "advanced_conversations": "advanced conversations",
                      "early_conversations": "early conversations"}


def _sheet_status_label(st):
    """A tracking-sheet status in words; an unmapped one is left out of the page (never its
    code) and named in the build log so a label gets added."""
    if st and st not in SHEET_STATUS_LABEL:
        print(f"  ! tracking-sheet status without a label (not shown): {st}")
    return SHEET_STATUS_LABEL.get(st)


def _haz_label(h):
    """A hazard's label; a hazard with none is 'Other hazard' on the page (never its code) and
    named in the build log so a label gets added."""
    if h not in HAZ_LABEL:
        print(f"  ! hazard without a label (shown as 'Other hazard'): {h}")
    return HAZ_LABEL.get(h, "Other hazard")
HAZ_GLYPH = {"storm": "tropical-cyclone", "flood": "flood", "drought": "drought",
             "cholera": "cholera", GENERAL: "general"}
# the glyph inside a pin: OCHA's Humanitarian Icons (D262; scripts/ocha_icons.py), each as
# [viewBox, shapes], coloured by the page's CSS (white inside a pin). Cholera takes the Epidemic
# icon: the set has no cholera icon. Two marks are not hazards and so are not in the set: a dot
# for a hazard without an icon yet, and an open ring for "no specific hazard" (D202), so it
# reads as no hazard rather than an unlabelled one.
HAZARD_SVG = {
    "drought": list(ocha_icons.ICONS["Drought"]),
    "flood": list(ocha_icons.ICONS["Flood"]),
    "tropical-cyclone": list(ocha_icons.ICONS["Cyclone"]),
    "cholera": list(ocha_icons.ICONS["Epidemic"]),
    "other": ["0 0 48 48", "<circle cx='24' cy='24' r='8'/>"],
    "general": ["0 0 48 48", "<circle cx='24' cy='24' r='11' fill='none' stroke='currentColor' stroke-width='4.5'/>"],
}
CENTROID = {   # iso3 -> (lat, lon) for the callout anchor dot
    "AFG": (33.9, 67.7), "BFA": (12.2, -1.6), "BGD": (23.7, 90.4), "COD": (-2.9, 23.6),
    "CUB": (21.7, -79.5), "ETH": (9.1, 40.5), "FJI": (-17.7, 178.0), "GTM": (15.7, -90.2),
    "HND": (15.0, -86.5), "HTI": (19.0, -72.3), "KEN": (0.2, 37.9), "MDG": (-18.8, 46.9),
    "MMR": (21.0, 96.0), "MOZ": (-18.0, 35.5), "MRT": (20.5, -10.9), "MWI": (-13.3, 34.3),
    "NIC": (12.9, -85.2), "NER": (17.6, 9.4), "NGA": (9.1, 8.7), "NPL": (28.2, 84.0),
    "PHL": (12.9, 121.8), "PLW": (7.5, 134.6), "SLV": (13.8, -88.9), "SOM": (5.2, 46.2),
    "SSD": (7.3, 30.3), "TCD": (15.5, 18.7), "VUT": (-16.5, 168.0), "YEM": (15.6, 48.0),
    "CMR": (5.7, 12.4), "MLI": (17.6, -4.0), "PAK": (30.4, 69.3), "SDN": (15.6, 30.2),
    "SYR": (35.0, 38.5), "TON": (-21.2, -175.2), "TUV": (-8.5, 179.1), "ZWE": (-19.0, 29.9),
}
DIRECTIONS = {   # preferred callout direction (screen vector, +y down)
    "AFG": (0.2, -1), "BFA": (-1, 0.2), "BGD": (0.7, -0.8), "COD": (-0.6, 1),
    "CUB": (-0.9, -0.4), "ETH": (0.7, -0.5), "FJI": (-0.6, 0.8), "GTM": (-1, -0.3),
    "HND": (0.3, 1), "HTI": (1, 0.3), "KEN": (1, 0.25), "MDG": (1, 0.1),
    "MMR": (0.8, 0.5), "MOZ": (0.6, 0.8), "MRT": (-0.85, -0.5), "MWI": (-0.9, 0.3),
    "NER": (-0.2, -1), "NGA": (-0.6, 0.85), "NIC": (0.9, 0.6), "NPL": (0.1, -1),
    "PHL": (1, -0.1), "SLV": (-0.8, 0.7), "SOM": (1, 0.2), "SSD": (-0.5, -0.8),
    "TCD": (0.5, -1), "VUT": (-0.7, -0.5), "YEM": (1, -0.1), "CMR": (-0.9, 0.6),
    "TUV": (0.9, -0.5),
    "MLI": (-0.3, -1), "PAK": (-0.6, -0.8), "SDN": (0.3, -1), "SYR": (0.9, -0.5),
}
# tracking-sheet statuses for frameworks without a KB version -> KB lifecycle bucket;
# conversation stages are not frameworks yet and stay off the map
TODAY = _dt.date.today()

# scope-name aliases the generic matcher cannot resolve (normalized KB name -> one or
# more normalized CODAB names). Burkina Faso's 2025 region reform is not in CODAB yet:
# the new regions are mapped to the pre-reform provinces they were carved from
# (approximate — review when CODAB ships the 17-region layer).
ALIASES = {
    "south ethiopia region": ["snnp"],           # carved out of SNNP in 2023; CODAB predates it
    "bahr el gazal": ["barh el gazel"],
    "sar e pul": ["sar e pol"],
    "liptako": ["oudalan", "seno", "yagha"],
    "yaadga": ["loroum", "passore", "yatenga", "zondoma"],
    "koulse": ["bam", "namentenga", "sanmatenga"], "kuilse": ["bam", "namentenga", "sanmatenga"],
    "bankui": ["bale", "banwa", "mouhoun"],
    "sourou": ["kossi", "nayala", "sourou"],
    "djoro": ["bougouriba", "ioba", "noumbiel", "poni"],
}
DESCRIPTORS = ("region", "province", "district", "state", "governorate", "department",
               "departamento", "region de", "région", "province de", "county", "zone",
               "division", "prefecture", "municipality", "palika")


# ---------------------------------------------------------------- announcements
# The team's own lines in the map's "What's new" box (D246; owner, 2026-11-18: "can we include
# specific announcements? like we are going to open the learning page to the public soon, so that
# would go here when we do"). Edited by hand, one object per announcement:
#   {"date": "2026-12-01", "en": "The Learning page is open to everyone", "fr": "…", "es": "…",
#    "href": "pillar-learning.html"}
# date (YYYY-MM-DD) and en are required; fr and es fall back to the English; href (optional) is a
# page of the site or an https:// address. Each shows from its date for the box's 30 days, by the
# reader's clock: one dated ahead appears on its day without a rebuild. Words only: on the open map
# too, so never a figure that is not public.
ANNOUNCEMENTS = ROOT / "site_src" / "announcements.json"


def announcements(path=ANNOUNCEMENTS):
    """The announcements file, checked: a malformed entry stops the build (it would be published)."""
    if not path.exists():
        return []
    rows = json.loads(path.read_text())
    if not isinstance(rows, list):
        raise SystemExit(f"FATAL: {path.name} must hold a list of announcements")
    out = []
    for i, r in enumerate(rows):
        def real_day(x):
            try:
                return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", x)) and bool(_dt.date.fromisoformat(x))
            except ValueError:
                return False
        # every value text (a null would be published as "None"); date a real day; en not empty
        bad = (not isinstance(r, dict) or set(r) - {"date", "en", "fr", "es", "href"}
               or not all(isinstance(v, str) for v in r.values())
               or not real_day(r.get("date", "")) or not r.get("en", "").strip()
               or (r.get("href", "").strip()
                   and not re.fullmatch(r"(https://\S+|[a-z0-9_-]+\.html(#[\w.-]*)?)", r["href"].strip())))
        if bad:
            raise SystemExit(f"FATAL: {path.name}, entry {i + 1}: needs date (a real day, YYYY-MM-DD) and en, "
                             "every value text; optional fr, es, href (a page of the site or an https:// address)")
        out.append({k: v.strip() for k, v in r.items() if v.strip()})
    missing = [r["en"] for r in out if not (r.get("fr") and r.get("es"))]
    if missing:
        print(f"  announcements: {len(missing)} without French or Spanish (shown in English): " + "; ".join(missing))
    return sorted(out, key=lambda r: r["date"], reverse=True)


# ---------------------------------------------------------------- world base
# The world-scale base (the Map, the Learning map, the phone's insets) is the United Nations
# Clear Map (D262): its areas and its boundary lines, prepared by scripts/fetch_un_boundaries.py
# into reference/un_clear_map_world.json, the only thing the build reads (a build never waits on
# the UN's service). The edge of a shape is drawn only as a coastline; every boundary on land is
# one of the service's lines, in the style of its type (LINE_STYLE), so a line the UN draws dashed
# or dotted is never redrawn solid. The areas the UN shows apart (Jammu and Kashmir, Aksai Chin,
# Arunachal Pradesh, and a group of islands the service holds without a name) are shapes of their
# own, under the service's codes, never part of a country.
UN_WORLD = ROOT / "reference" / "un_clear_map_world.json"
# the service's line types as drawn here: 1 international boundary and 2 special boundary line
# solid (as the service draws both at world scale), 3 armistice or international administrative
# line dashed, 4 other line of separation dotted (the Line of Control in Jammu and Kashmir)
LINE_TYPES = ("1", "2", "3", "4")
# the notes the UN asks for beside a map that draws these lines (brand.unocha.org, map
# disclaimers): the line that calls for each, as its type and the service's label (None: any line of the type)
MAP_NOTES = (
    ("4", None, "Dotted line represents approximately the Line of Control in Jammu and Kashmir agreed upon by India "
          "and Pakistan. The final status of Jammu and Kashmir has not yet been agreed upon by the parties."),
    ("3", "SSD_SDN", "Final boundary between the Republic of Sudan and the Republic of South Sudan has not yet been determined."),
)
_UN = {}


def un_world():
    if "d" not in _UN:
        d = json.loads(UN_WORLD.read_text())
        if (set(d["lines"]) != set(LINE_TYPES) or not d["areas"]
                or len(d["lines"]["3"].get("of", [])) != len(d["lines"]["3"]["l"])):
            raise SystemExit(f"FATAL: {UN_WORLD.name}: not the file scripts/fetch_un_boundaries.py writes")
        _UN["d"] = d
    return _UN["d"]


def world_simplified():
    """The world base: one row per area of the UN Clear Map (iso: its ISO3 code, or the
    service's own code for an area shown apart; NAME: the UN's name; sts: the service's status
    code, 99 for an area shown apart), simplified for a world-scale map."""
    import geopandas as gpd
    from shapely.geometry import MultiPolygon, Polygon
    if "g" not in _UN:
        _UN["g"] = gpd.GeoDataFrame(
            [{"iso": code, "NAME": a["n"], "sts": a["sts"],
              "geometry": MultiPolygon([Polygon(p[0], p[1:]) for p in a["p"]])}
             for code, a in un_world()["areas"].items()], geometry="geometry", crs=4326)
    return _UN["g"]


def world_lines():
    """The boundary lines of the world base by the service's type: {type: [[lon, lat], ...] lines}."""
    return {t: un_world()["lines"][t]["l"] for t in LINE_TYPES}


def world_line_sides():
    """For each dashed line (type 3), in the order of world_lines()["3"]: the areas on its two
    sides, as codes of the world base. The page gives the
    line's underlay the colour of the land on its two sides."""
    return un_world()["lines"]["3"]["of"]


def map_notes():
    """The disclaimer under a world map: the UN's short form, then the note for each special
    line the base draws (as paragraphs marked for translation)."""
    ls, notes = un_world()["lines"], []
    for typ, label, note in MAP_NOTES:
        # the dotted line's note goes with any dotted line drawn; the Sudan note with its line
        if ls[typ]["l"] and (label is None or {label, "_".join(reversed(label.split("_")))} & set(ls[typ]["between"])):
            notes.append(note)
        elif ls[typ]["l"]:
            print(f"  ! landing: the UN's file no longer labels a line {label}: its note is not under the maps")
    return (f"<p class='mapdisc'>{T('The boundaries and names shown and the designations used on this map do not imply official endorsement or acceptance by the United Nations.')}"
            + "".join(f" {T(n)}" for n in notes) + f" {T('World boundaries: United Nations Geospatial.')}</p>")


# The zoomed country views stay on the edge-matched set (FieldMaps COD-AB: the country's own
# units and its neighbours from one source, so no two sources meet on screen); Natural Earth
# only says which neighbours a zoomed frame holds.
WORLD_SRC = ROOT / "data" / "world" / "ne_50m_admin_0_countries.geojson"
WORLD_URL = ("https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/"
             "geojson/ne_50m_admin_0_countries.geojson")


def world_gdf():
    """Natural Earth 1:50m countries, one (multi)polygon per ISO3 (Somaliland folded
    into Somalia), full resolution. Downloaded once into data/world/."""
    import geopandas as gpd
    if not WORLD_SRC.exists():
        import urllib.request
        WORLD_SRC.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(WORLD_URL, WORLD_SRC)
    g = gpd.read_file(WORLD_SRC)[["ISO_A3", "ADM0_A3", "NAME", "geometry"]]
    g["iso"] = [a if a != "-99" else b for a, b in zip(g["ISO_A3"], g["ADM0_A3"])]
    g.loc[g["iso"] == "SOL", "iso"] = "SOM"
    g = g[g["iso"] != "ATA"]
    return g.dissolve("iso", as_index=False, aggfunc={"NAME": "first"})


def world_data(shown_iso, country_names):
    """World base as lon/lat rings per country (the page projects them); plus the
    largest-polygon bbox per country for framing."""
    from shapely.geometry import MultiPolygon
    g = world_simplified()
    data, bboxes = {}, {}
    for _, f in g.iterrows():
        iso, geom = f["iso"], f["geometry"]
        polys = list(geom.geoms) if isinstance(geom, MultiPolygon) else [geom]
        rings = [[[round(x, 3), round(y, 3)] for x, y in ring.coords]
                 for poly in polys for ring in [poly.exterior, *poly.interiors]]
        data[iso] = {"n": country_names.get(iso, f["NAME"]), "on": iso in shown_iso, "r": rings}
        if f["sts"] == 99:                 # an area the UN shows apart: never a country's colour
            data[iso]["x"] = 1
        big = max(polys, key=lambda p: p.area)
        bboxes[iso] = [float(x) for x in big.bounds]
    missing = sorted(set(shown_iso) - set(data))
    if missing:     # the build goes on (a nightly refresh must not stop on one code): the log says so
        print(f"  ! landing: no shape in {UN_WORLD.name} for {', '.join(missing)}: not drawn on the world map")
    # the map is a picture for assistive technology: the country names and pins over it (the
    # callouts) are the buttons a keyboard reaches, and the frameworks table lists the same
    svg = (f"<svg id='map' viewBox='0 0 {VB_W:.1f} {VB_H:.1f}' preserveAspectRatio='xMidYMid meet' role='img' tabindex='-1' "
           f"{ATTR('aria-label', 'World map of the anticipatory action frameworks. Select a country by its name or a framework by its pin; the table below the map lists the same frameworks.')}>"
           f"<rect id='sea' x='{-VB_W}' y='{-VB_H}' width='{3*VB_W}' height='{3*VB_H}' fill='transparent'/>"
           f"<g id='world'></g><g id='wlines'></g><g id='adm'></g></svg>")
    return svg, bboxes, data


# ---------------------------------------------------------------- framework pages (DB)
def _kb_pages(e):
    """(kb_framework, version) -> {fm, triggers, tiers} — aa.version_page (the KB pages,
    imported once on 2026-09-28 and edited in the DB since; the KB is not a source)."""
    return load_version_pages(e)


# ---------------------------------------------------------------- CODAB + scope matching
def _norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _strip_desc(s):
    words = [w for w in s.split() if w not in DESCRIPTORS and w not in ("de", "of", "the")]
    return " ".join(words) or s


def load_codab(iso, level):
    """FieldMaps edge-matched COD-AB layer (the team loader's source) for one country,
    read with a predicate filter from the global GeoParquet and cached as a pickle.
    Edge-matched: neighbouring countries and nested admin levels share their edges
    exactly, so a zoomed country fits its neighbours with no slivers."""
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{iso}_adm{level}.pkl"
    if f.exists():
        return pd.read_pickle(f)
    from ocha_stratus import codab
    try:
        gdf = codab.load_codab_from_fieldmaps(iso, admin_level=level)
    except Exception as ex:  # noqa: BLE001 — network / missing country
        print(f"  ! fieldmaps {iso} adm{level}: {ex}")
        gdf = None
    if gdf is None:
        gdf = False
    pd.to_pickle(gdf, f)
    return gdf


def local_scale(b):
    """Scale (view-box units per degree of latitude) of the local country projection —
    identical to `localProj` in the page."""
    lat0 = (b[1] + b[3]) / 2
    cosf = max(0.35, math.cos(math.radians(lat0)))
    bw = max((b[2] - b[0]) * cosf, 0.01)
    bh = max(b[3] - b[1], 0.01)
    S = VB_H                                # the zoomed view is a square of the world height
    return min(S / (bw * 1.25), S / (bh * 1.25), S / S_MAX_DEG), cosf, lat0


def viewport_box(b):
    """Lon/lat box of what the zoomed viewport shows for a country bbox b, plus a 15 %
    margin so clip edges stay off-screen."""
    from shapely.geometry import box
    sc, cosf, lat0 = local_scale(b)
    vis_lon = VB_H / (sc * cosf) * 1.15
    vis_lat = VB_H / sc * 1.15
    cx = (b[0] + b[2]) / 2
    return box(cx - vis_lon / 2, lat0 - vis_lat / 2, cx + vis_lon / 2, lat0 + vis_lat / 2)


_WORLD = {}


def countries_in_view(iso, view):
    """Every other country whose (world-file) shape intersects the zoomed viewport —
    all drawn from the edge-matched set so no two boundary sources meet on screen."""
    if "g" not in _WORLD:
        _WORLD["g"] = world_gdf()
    g = _WORLD["g"]
    from shapely.affinity import translate
    hit = g[g.intersects(view) | g.intersects(translate(view, xoff=-360))].copy()   # frames past 180°
    hit = hit[hit["iso"] != iso]
    if len(hit) > 40:                          # open ocean views: keep what actually shows
        hit["_a"] = hit.geometry.intersection(view).area
        hit = hit.sort_values("_a", ascending=False).head(40)
    return sorted(hit["iso"])


class Matcher:
    """Match KB geographic_scope names to CODAB features at admin levels 1..3."""

    def __init__(self, iso, max_level):
        self.iso = iso
        self.layers = {}
        for lv in range(1, max(1, min(max_level, 3)) + 1):
            g = load_codab(iso, lv)
            if g is False or g is None or not len(g):
                continue
            pcol = f"adm{lv}_src"                     # source pcode
            ncols = [c for c in (f"adm{lv}_name", f"adm{lv}_name1", f"adm{lv}_name2")
                     if c in g.columns and g[c].notna().any()]
            if not ncols or pcol not in g.columns:
                continue
            ncol = ncols[0]
            g = g.copy()
            g["_names"] = g[ncols].apply(lambda r: [str(x) for x in r if pd.notna(x)], axis=1)
            g["_n"] = g["_names"].map(lambda xs: [_norm(x) for x in xs])
            g["_ns"] = g["_n"].map(lambda xs: [_strip_desc(x) for x in xs])
            self.layers[lv] = (g, ncol, pcol)
        self.used = {}   # pcode -> feature record

    def _record(self, lv, row):
        g, ncol, pcol = self.layers[lv]
        pc = row[pcol]
        if pc not in self.used:
            self.used[pc] = {"pcode": pc, "name": row[ncol], "level": lv,
                             "geometry": row["geometry"]}
        return pc

    def _exact_levels(self, name):
        """Admin levels at which this name (or pcode) matches exactly."""
        n = _norm(name)
        if n in ALIASES:
            return set()
        ns = _strip_desc(n)
        code = n.upper().replace(" ", "")
        m_pc = re.fullmatch(r"([A-Z]{2,3})(\d+)", code)
        out = set()
        for lv, (g, ncol, pcol) in self.layers.items():
            if m_pc:
                tail = m_pc.group(2)
                if g[pcol].str.upper().str.replace(" ", "").map(
                        lambda pc: bool(re.fullmatch(r"[A-Z]{2,3}" + re.escape(tail), pc))).sum() == 1:
                    out.add(lv)
            elif (g["_n"].map(lambda xs: n in xs) | g["_ns"].map(lambda xs: ns in xs)).any():
                out.add(lv)
        return out

    def _find(self, name, levels):
        n = _norm(name)
        all_levels = sorted(self.layers)
        if n in ALIASES:
            out = []
            for alias in ALIASES[n]:
                out += self._find_one(alias, all_levels)
            return out
        if re.fullmatch(r"[a-z]{2,3}\s?\d+", n):          # a pcode names its level itself
            return self._find_one(n, all_levels)
        return self._find_one(n, levels)

    def _find_one(self, n, levels):
        ns = _strip_desc(n)
        for lv in levels:
            if lv not in self.layers:
                continue
            g, ncol, pcol = self.layers[lv]
            # pcode given directly — accept the ISO2 (TD18, as in HDX CODs) or ISO3 (TCD18,
            # FieldMaps) prefix style: compare the part after the country prefix
            code = n.upper().replace(" ", "")
            m_pc = re.fullmatch(r"([A-Z]{2,3})(\d+)", code)
            if m_pc:
                tail = m_pc.group(2)
                hit = g[g[pcol].str.upper().str.replace(" ", "").map(
                    lambda pc: bool(re.fullmatch(r"[A-Z]{2,3}" + re.escape(tail), pc)))]
                if len(hit) == 1:
                    return [self._record(lv, r) for _, r in hit.iterrows()]
            hit = g[g["_n"].map(lambda xs: n in xs) | g["_ns"].map(lambda xs: ns in xs)]
            if len(hit):
                return [self._record(lv, r) for _, r in hit.iterrows()]
        if len(ns) >= 4:                                          # unique word-bounded containment
            for lv in levels:                                     # ('bicol' in 'region v bicol region')
                if lv not in self.layers:
                    continue
                g, ncol, pcol = self.layers[lv]
                pat = re.compile(rf"\b{re.escape(ns)}\b")
                hit = g[g["_ns"].map(lambda xs: any(pat.search(x) for x in xs))]
                if len(hit) == 1:
                    return [self._record(lv, r) for _, r in hit.iterrows()]
        for lv in levels:                                         # fuzzy fallback
            if lv not in self.layers:
                continue
            g, ncol, pcol = self.layers[lv]
            pool = {x: i for i, xs in zip(g.index, g["_ns"]) for x in xs}
            cands = difflib.get_close_matches(ns, list(pool), n=1, cutoff=0.86)
            if cands:
                return [self._record(lv, g.loc[pool[cands[0]]])]
        return []

    def match(self, items, admin_level, country_name):
        """-> (pcodes, unmatched_names, national_flag)."""
        pcodes, unmatched, national = [], [], False
        # a name can exist at several levels (Dosso region and Dosso commune; Khulna
        # division and Khulna district): resolve the whole list at the level where MOST of
        # its names match, ties going to the coarser unit
        top = max(1, min(admin_level or 3, 3))
        counts = {}
        for raw in items or []:
            for lv in self._exact_levels(str(raw).split(":", 1)[-1].split("(")[0].strip()):
                counts[lv] = counts.get(lv, 0) + 1
        dominant = min(counts, key=lambda lv: (-counts[lv], lv)) if counts else 1
        levels = [dominant] + [lv for lv in range(1, top + 1) if lv != dominant]
        if dominant > top:
            levels = [dominant] + list(range(1, top + 1))
        for raw in items or []:
            s = str(raw).strip()
            if not s:
                continue
            if re.match(r"^[A-Z]{3}:\s", s):                       # 'GTM: a, b' (multi-country)
                if not s.startswith(self.iso + ":"):
                    continue
                s = s.split(":", 1)[1].strip()
            if s.startswith(self.iso + "/"):                       # 'NPL/Koshi Province/Sunsari district (…)'
                s = s.split("/")[-1].strip()
            # 'Eastern Visayas (R8) — Samar…' -> drop dash suffixes (outside parentheses only)
            s = re.split(r"\s+[—–-]{1,2}\s+(?![^()]*\))", s)[0].strip()
            low = _norm(s)
            if (low in ("national", "nationwide", "all", _norm(country_name), self.iso.lower())
                    or low.startswith("national") or "all other" in low):
                national = True
                continue
            groups = re.findall(r"[^,;()]+\([^()]*\)", s)     # 'A (a1, a2), B (b1)' -> per group
            if len(groups) > 1:
                for grp in groups:
                    pc, um, _ = self.match([grp.strip(" ,;")], admin_level, country_name)
                    pcodes += pc
                    unmatched += um
                continue
            parts = re.match(r"^(.*?)\s*\((.*)\)\s*$", s)
            names = [s]
            if parts:
                outer, inner = parts.group(1).strip(), parts.group(2).strip()
                inner = inner.split(":", 1)[1] if ":" in inner else inner
                children = [c.strip() for c in re.split(r"[,;/]| and ", inner) if c.strip()]
                names = [outer] + children
            if "," in s and not parts:
                names = [c.strip() for c in s.split(",") if c.strip()]
            got = []
            # prefer the children (deeper level) when they all resolve; else the outer name
            if parts and len(names) > 1:
                kids = [self._find(c, levels) for c in names[1:]]
                if kids and all(kids):
                    got = [p for k in kids for p in k]
                else:
                    got = self._find(names[0], levels) or self._find(parts.group(2), levels)
            else:
                for nm in names:
                    got += self._find(nm, levels)
            if got:
                pcodes += got
            else:
                unmatched.append(s)
        return sorted(set(pcodes)), unmatched, national


def _rings(geom):
    """Geometry -> list of rings [[lon,lat],...] (4-decimal coords, slivers dropped)."""
    from shapely.geometry import MultiPolygon, Polygon
    polys = (list(geom.geoms) if isinstance(geom, MultiPolygon)
             else [geom] if isinstance(geom, Polygon) else [])
    polys = [p for p in polys if not p.is_empty]
    if not polys:
        return []
    amax = max(p.area for p in polys)
    rings = []
    for p in polys:
        if p.area < amax * 0.001:
            continue
        rings.append([[round(x, 4), round(y, 4)] for x, y in p.exterior.coords])
        for hole in p.interiors:
            rings.append([[round(x, 4), round(y, 4)] for x, y in hole.coords])
    return rings


def _union(gs):
    return gs.union_all() if hasattr(gs, "union_all") else gs.unary_union


def write_country_geo(iso, matcher, adm0):
    """adm-<ISO>.json: country outline, ADM1 mesh, matched scope areas and the
    neighbours' outlines — simplified TOGETHER as one topology (shared arcs), so
    every edge still matches after simplification."""
    import hashlib

    import geopandas as gpd
    import topojson as tp
    from shapely.geometry import box

    if adm0 is None or adm0 is False or not len(adm0):
        return None
    b = adm0.total_bounds
    if b[2] - b[0] > 180:                      # antimeridian (Fiji): a contiguous frame past 180°
        from shapely.geometry import MultiPolygon
        geom0 = _union(adm0.geometry)
        parts = sorted((list(geom0.geoms) if isinstance(geom0, MultiPolygon) else [geom0]),
                       key=lambda g: -g.area)
        tot = sum(g.area for g in parts)
        keep, cum = [], 0.0
        for g in parts:                          # the islands that make up 90 % of the land
            keep.append(g)
            cum += g.area
            if cum >= 0.90 * tot:
                break
        xs, ys = [], []
        for g in keep:
            x0, y0, x1, y1 = g.bounds
            if x1 < 0:                           # western side of the line -> shift past 180
                x0, x1 = x0 + 360, x1 + 360
            xs += [x0, x1]; ys += [y0, y1]
        b = [min(xs), min(ys), max(xs), max(ys)]
    diag = ((b[2] - b[0]) ** 2 + (b[3] - b[1]) ** 2) ** 0.5
    tol = diag / 900
    view = viewport_box(b)
    neighbours = countries_in_view(iso, view)
    pcodes = sorted(matcher.used)
    sig = hashlib.md5(json.dumps([iso, pcodes, neighbours, round(tol, 6),
                                  1 in matcher.layers, "viewclip-v7"]).encode()).hexdigest()[:10]
    cache_f = CACHE / f"topo_{iso}_{sig}.json"
    if cache_f.exists():
        (OUT / f"adm-{iso}.json").write_text(cache_f.read_text())
        return [float(x) for x in b]

    rows = [{"kind": "a0", "n": iso, "p": iso, "l": 0, "geometry": _union(adm0.geometry)}]
    if 1 in matcher.layers:
        g, ncol, pcol = matcher.layers[1]
        rows += [{"kind": "a1", "n": r[ncol], "p": r[pcol], "l": 1, "geometry": r["geometry"]}
                 for _, r in g.iterrows()]
    for pc, rec in matcher.used.items():
        rows.append({"kind": "sc", "n": rec["name"], "p": pc, "l": rec["level"],
                     "geometry": rec["geometry"]})
    # every other country in the viewport: full-resolution outline clipped to the view
    import gc

    from shapely import clip_by_rect, make_valid
    for n in neighbours:
        gn = load_codab(n, 0)
        if gn is False or gn is None or not len(gn):
            continue
        # rectangle-clip each part BEFORE unioning: full OSM outlines (Mexico, China…)
        # run to millions of vertices and a union of the whole thing costs gigabytes
        clipped = [make_valid(clip_by_rect(g, *view.bounds)) for g in gn.geometry]
        clipped = [g for g in clipped if not g.is_empty]
        del gn
        if not clipped:
            continue
        geom = _union(gpd.GeoSeries(clipped, crs=4326))
        if not geom.is_empty:
            rows.append({"kind": "nb", "n": n, "p": n, "l": 0, "geometry": geom})
        del clipped
        gc.collect()
    gdf = gpd.GeoDataFrame(rows, geometry="geometry", crs=4326)
    # snap every input to one grid first: shared borders snap identically on both sides
    # (so they stay shared) while OSM-density coastlines collapse to a fraction of their
    # vertices — the pure-Python topology step below cannot take millions of points
    import shapely
    gdf["geometry"] = shapely.set_precision(gdf.geometry.values, grid_size=tol / 3)
    gdf = gdf[~gdf.geometry.is_empty]
    print(f"    {iso}: {len(gdf)} features, {int(shapely.get_num_coordinates(gdf.geometry.values).sum()):,} vertices after snapping", flush=True)
    try:
        topo = tp.Topology(gdf, prequantize=False, toposimplify=tol,
                           topoquantize=False, shared_coords=True)
        simp = topo.to_gdf()
    except Exception as ex:  # noqa: BLE001 — fall back to per-feature simplification
        print(f"  ! topology {iso}: {ex}; falling back")
        simp = gdf.copy()
        simp["geometry"] = simp.geometry.simplify(tol, preserve_topology=True)
    out = {"adm0": [], "adm1": [], "areas": {}, "nb": [], "neighbours": neighbours}
    for _, r in simp.iterrows():
        rings = _rings(r["geometry"])
        if r["kind"] == "a0":
            out["adm0"] = rings
        elif r["kind"] == "a1":
            out["adm1"].append({"n": r["n"], "p": r["p"], "r": rings})
        elif r["kind"] == "sc":
            out["areas"][r["p"]] = {"n": r["n"], "l": int(r["l"]), "r": rings}
        else:
            out["nb"].append({"iso": r["p"], "r": rings})
    txt = json.dumps(out, separators=(",", ":"))
    cache_f.write_text(txt)
    for old in CACHE.glob(f"topo_{iso}_*.json"):
        if old != cache_f:
            old.unlink()
    (OUT / f"adm-{iso}.json").write_text(txt)
    return [float(x) for x in b]


# ---------------------------------------------------------------- data assembly
def _f(v):
    return None if v is None or (isinstance(v, float) and pd.isna(v)) or str(v) in ("None", "NaT", "nan") else v


def _flag(v):
    """A boolean column's value as True / False / None. A column with no NULL reads as numpy
    bools, which json.dumps(default=str) writes as the strings "True" / "False" (the page script
    tests a.full === false: every partial badge lost); one with a NULL reads as Python bools.
    Either way this gives a real bool (NaN / NA / NaT: None), and stops the build on anything
    else (a text "False" would otherwise read as True)."""
    if v is None or v is pd.NA or v is pd.NaT or (isinstance(v, float) and math.isnan(v)):
        return None
    if type(v).__name__ in ("bool", "bool_"):       # bool, numpy.bool (numpy 2) / numpy.bool_
        return bool(v)
    raise TypeError(f"not a boolean: {v!r} ({type(v).__name__})")


def _num(v):
    v = _f(v)
    return None if v is None else float(v)


def _s(v):
    v = _f(v)
    return None if v is None else str(v)


def _envelopes(vf):
    """(country, hazard, version) -> pre-arranged USD from v_version_funding rows: the
    'all' total only counts where no per-fund split exists (the dashboards' rule)."""
    return {k: sum(p.values()) for k, p in _envelope_parts(vf).items()}


def _envelope_parts(vf, reg=None):
    """_envelopes() by fund: {'cerf', 'pooled' (the Country and Regional Funds), 'all' (a
    total recorded with no per-fund split)} per (country, hazard, version). Given the fund
    registry (_fund_registry), the pooled part is also split for the map's fund switch (D201):
    'cbpf' + 'rhpf' (= 'pooled'; never summed with it — PRE_FUNDS)."""
    out = {}
    if vf is None or not len(vf):
        return out
    keys = ["country_iso3", "hazard", "version"]
    has_comp = set(map(tuple, vf.loc[vf["fund_code"] != "all", keys].values))
    for r in vf.itertuples():
        k = (r.country_iso3, r.hazard, r.version)
        if r.fund_code == "all" and k in has_comp:
            continue
        if _num(r.total_usd) is not None:
            part = r.fund_code if r.fund_code in ("cerf", "all") else "pooled"
            p = out.setdefault(k, {})
            p[part] = p.get(part, 0.0) + float(r.total_usd)
            if reg is not None and part == "pooled":
                sw = _switch_fund(r.fund_code, None, reg, r.country_iso3)
                p[sw] = p.get(sw, 0.0) + float(r.total_usd)
    return out


PRE_FUNDS = ("cerf", "pooled", "all")   # the fund parts of a pre-arranged envelope (_envelope_parts)
SWITCH_FUNDS = ("cerf", "cbpf", "rhpf")   # the map's fund switch (D201): the 'pooled' part split in two

# A framework's overall return period (any of its windows activating in a year): the figure the
# framework document states (version_performance_reported) where there is one — the endorsed
# document is authoritative, and the owner's sheet quotes it — else the backtest's
# (aa.v_framework_performance: Weibull over the simulated activation years). Swap to prefer the backtest.
RP_PREFER = ("stated", "backtest")
# the two figures, one frame each of (country_iso3, hazard, version, rp) — read here and by the
# Model page's frameworks table (page_model), so the two tables show the same return period
RP_SQL = {"backtest": "SELECT country_iso3, hazard, version, overall_return_period AS rp "
                      "FROM aa.v_framework_performance WHERE overall_return_period IS NOT NULL",
          "stated": "SELECT country_iso3, hazard, version, overall_rp_reported AS rp "
                    "FROM aa.version_performance_reported WHERE overall_rp_reported IS NOT NULL"}


# ... and its overall probability of activation in a year, from the same two places (the trigger
# statistics box shows it beside the return period, from the same source: D267)
PROB_SQL = {"backtest": "SELECT country_iso3, hazard, version, overall_activation_prob AS rp "
                        "FROM aa.v_framework_performance WHERE overall_activation_prob IS NOT NULL",
            "stated": "SELECT country_iso3, hazard, version, overall_prob_reported AS rp "
                      "FROM aa.version_performance_reported WHERE overall_prob_reported IS NOT NULL"}


def _rp_fields(bt, st):
    """A version's overall return period fields: rp (the one shown), rp_src, and both figures."""
    by = {"backtest": bt, "stated": st}
    src = next((k for k in RP_PREFER if by[k] is not None), None)
    return {"rp": by[src] if src else None, "rp_src": src, "rp_bt": bt, "rp_st": st}


# A version's windows in the order a reader expects (owner, 2026-12-03: "Window 1 should come
# before window 2. Readiness should come before activation or action"): by the number, letter
# or Roman numeral a name opens with ('Fenêtre 1', 'Window B', 'Stage II', '2. ASAP'), then the
# season by its first month ('MAM' before 'JJAS', 'Gu (Apr-Jun)' before 'Deyr (Oct-Dec)', Primera
# before Postrera), then readiness, action (or forecast), observational within the windows of one
# place or season — which keep their stored order (the windows query sorts by code, then name).
_WIN_ORD = re.compile(r"^\s*(?:(?:window|fen[êe]tre|ventana|stage|sc[ée]nario|escenario|d[ée]clencheur|"
                      r"trigger|disparador|phase|fase)\s+)?([0-9]+|[ivx]+|[a-d])(?=[\s.:)—–-]|$)", re.I)
_WIN_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6}
_WIN_STAGE = (("pre-activation", 0), ("readiness", 0), ("mobilisation", 0), ("mobilization", 0),
              ("alistamiento", 0), ("early response", 2), ("réponse précoce", 2), ("observ", 2),
              ("obsv", 2), ("action anticipatoire", 1), ("anticipatory action", 1),
              ("acción anticipatoria", 1), ("action", 1), ("activation", 1), ("forecast", 1))
_WIN_STAGE_CODE = re.compile(r"_(readiness|action|obsv|forecast)$")
_WIN_MONTHS = tuple((w, m) for m, ws in enumerate((
    "january jan janvier enero", "february feb février febrero", "march mar mars marzo",
    "april apr avril abril", "may mai mayo", "june jun juin junio", "july jul juillet julio",
    "august aug août agosto", "september sept sep septembre septiembre", "october oct octobre octubre",
    "november nov novembre noviembre", "december dec décembre diciembre"), 1) for w in ws.split())
_WIN_INITIALS = "JFMAMJJASOND"


def _win_season(n):
    """The month a window's season starts in (1-12), from a month word ('Jun–Sep', 'juillet') or
    the months' initials ('MAM', 'JJAS'); Primera 5, Postrera 8; 0 when the name gives none."""
    s = n or ""
    low = s.lower()
    hits = [(m.start(), mo) for w, mo in _WIN_MONTHS for m in re.finditer(rf"(?<![\w]){w}(?![\w])", low)]
    for m in re.finditer(r"\b[JFMASOND]{3,6}\b", s):
        k = next((k for k in range(12) if all(_WIN_INITIALS[(k + j) % 12] == c for j, c in enumerate(m.group(0)))), None)
        if k is not None:
            hits.append((m.start(), k + 1))
    if hits:
        return min(hits)[1]
    return 8 if "postrera" in low and "primera" not in low else 5 if "primera" in low and "postrera" not in low else 0


def window_order(names, codes=None):
    """The positions of a version's windows in reading order (see above): a list of indexes."""
    codes = list(codes) if codes is not None else [None] * len(names)

    def ordinal(n):
        m = _WIN_ORD.match(n or "")
        if not m or not re.match(r"^\s*(?:\d|\w+\s+\S)", n):   # a bare word ('Action') is no ordinal
            return 99
        x = m.group(1).lower()
        return int(x) if x.isdigit() else _WIN_ROMAN.get(x) or (ord(x) - 96 if len(x) == 1 else 99)

    def stage(n, code):
        m = _WIN_STAGE_CODE.search(code or "")
        if m:
            return {"readiness": 0, "action": 1, "forecast": 1, "obsv": 2}[m.group(1)]
        low = (n or "").lower()
        return next((r for w, r in _WIN_STAGE if w in low), 1)

    def group(n, code):   # the place or season a stage belongs to
        if code:
            return _WIN_STAGE_CODE.sub("", code)
        low = (n or "").lower()
        for w, _ in _WIN_STAGE:   # whole words: 'Observational' leaves nothing behind, not 'ational'
            low = re.sub(r"[\w-]*" + re.escape(w) + r"[\w-]*", " ", low)
        return re.sub(r"\b(trigger|déclencheur|disparador)\b|[^a-z0-9]+", " ", low).strip()

    first = {}
    for i, (n, c) in enumerate(zip(names, codes)):
        first.setdefault(group(n, c), i)
    return sorted(range(len(names)), key=lambda i: (ordinal(names[i]), _win_season(names[i]),
                                                    first[group(names[i], codes[i])],
                                                    stage(names[i], codes[i]), i))


def kb_key_match(series, version):
    """A version label against a column of them: the same, or one a prefix of the other
    ('2026' / '2026-04-17')."""
    return series.map(lambda v: v == version or str(v).startswith(version)
                      or version.startswith(str(v)))


def rp_of(df, c, h, version):
    """A version's figure in a (country, hazard, version, rp) frame: its own row, else the one
    row whose label is a prefix of the other ('2026' / '2026-04-17'); none when ambiguous."""
    x = df[(df["country_iso3"] == c) & (df["hazard"] == h)]
    y = x[x["version"].astype(str) == str(version)]
    if not len(y):
        y = x[kb_key_match(x["version"].astype(str), str(version))]
    return _num(y["rp"].iloc[0]) if len(y) == 1 else None


def monitoring_months(fm, cal, c, h):
    """A version's monitoring months in any year and where they come from: its record's
    monitoring_period, else the tracking sheets' calendar for the pair (cal: d["calendar"]).
    The Model page's frameworks table reads them the same way."""
    mp = fm.get("monitoring_period") or {}
    months = [int(m) for m in (mp.get("months") or []) if isinstance(m, int)]
    if months:
        return months, mp.get("source")
    months = sorted(int(m) for m in cal.loc[(cal["country_iso3"] == c) & (cal["hazard"] == h), "month"].unique())
    return months, "calendar sheet" if months else None


def _fund_registry(_try):
    """aa.fund by code and by pooled-fund id: {code: (type, name)}, {pf_id: (type, name)}."""
    f = _try("SELECT fund_code, fund_type, name, pf_id, country_iso3 FROM aa.fund",
             ["fund_code", "fund_type", "name", "pf_id", "country_iso3"])
    pf = f[(f["fund_type"] != "cerf") & f["country_iso3"].notna()]
    return {"code": {r.fund_code: (r.fund_type, _s(r.name)) for r in f.itertuples()},
            "pf": {int(r.pf_id): (r.fund_type, _s(r.name)) for r in f.itertuples() if _num(r.pf_id) is not None},
            # a country's one registered pooled fund (its type), as dashboards._resolve_pooled_fund
            # names a pooled fund the record left unnamed; a country with several has none here
            "one": {c: g["fund_type"].iloc[0] for c, g in pf.groupby("country_iso3") if len(g) == 1}}


# a regional fund's acronym in the registry's names ('Uganda (ESAHF)') or in a fund code
# ('rhpf-esa-uga') -> the region key the page names (fundTitle in LANDING_JS). Only the
# Eastern and Southern Africa fund has its name spelled out (owner, 2026-10-28); the others are
# named as a Regional Humanitarian Pooled Fund window of the country.
REGION_KEY = {"ESAHF": "esa", "ESA": "esa"}


def _fund_kind(code, alloc, reg):
    """[kind, region] of an activation's fund, for its name on the page: 'cerf'; 'country' (a
    country-based pooled fund); 'regional' with its region key when known; 'unrecorded' (a pooled
    fund not named). The registry decides (by code, else by the pooled-fund id in the allocation
    code, 'cbpf-512-1689' -> 512); the code's own prefix is the fallback ('rhpf-esa-moz')."""
    if code == "cerf":
        return ["cerf", None]
    if not code or code == "cbpf-unspecified":
        return ["unrecorded", None]
    row = reg["code"].get(code)
    m = re.match(r"cbpf-(\d+)-", str(alloc or ""))
    if row is None and m:
        row = reg["pf"].get(int(m.group(1)))
    m2 = re.match(r"rhpf-([a-z]+)-", str(code))
    if row is not None and row[0] == "regional_fund":
        acr = re.search(r"\(([^)]+)\)\s*$", row[1] or "")
        return ["regional", REGION_KEY.get(acr.group(1).upper()) if acr else
                (REGION_KEY.get(m2.group(1).upper()) if m2 else None)]
    if row is not None and row[0] == "cbpf":
        return ["country", None]
    if m2:
        return ["regional", REGION_KEY.get(m2.group(1).upper())]
    return ["country", None] if str(code).startswith("cbpf-") else ["unrecorded", None]


def _switch_fund(code, alloc, reg, iso):
    """A money row's box in the map's fund switch (D201): 'cerf'; 'cbpf' (a country-based
    pooled fund); 'rhpf' (a regional humanitarian pooled fund, its country windows filed under
    cbpf- codes included: 'cbpf-vut' is the Asia-Pacific fund's). The registry decides
    (_fund_kind); a pooled fund the record did not name is the country's one registered fund,
    as the Financing page resolves it (dashboards._resolve_pooled_fund), else country-based."""
    if str(code or "").startswith("rhpf"):   # 'rhpf': a regional fund the source did not name
        return "rhpf"
    k = _fund_kind(code, alloc, reg)[0]
    if k == "unrecorded":
        m = re.match(r"cbpf-(\d+)-", str(alloc or ""))   # the allocation code names the fund
        row = reg["pf"].get(int(m.group(1))) if m else None
        t = row[0] if row is not None else reg.get("one", {}).get(iso)
        k = "regional" if t == "regional_fund" else "country"
    return {"cerf": "cerf", "regional": "rhpf"}.get(k, "cbpf")


def _after_note(n, vf_y):
    """dashboards.sim_after_note, registered in every language for the page's script."""
    from dashboards import sim_after_note
    en = sim_after_note(n, vf_y)
    if not en:
        return en
    tmpl = ("{n} simulated row dated after the version's start ({y} or later) is not shown: a version's "
            "backtest is fixed before it is endorsed, and from then on only real activations count."
            if n == 1 else
            "{n} simulated rows dated after the version's start ({y} or later) are not shown: a version's "
            "backtest is fixed before it is endorsed, and from then on only real activations count.")
    same = {"en": str(n), "fr": str(n), "es": str(n)}
    return i18n.add(en, tmpl, n=same, y={"en": str(vf_y), "fr": str(vf_y), "es": str(vf_y)})


def _svg_tr(svg):
    """The status diagram's <text> elements follow the language switch: class 'tr' and a
    data-<lang> attribute each (aaSetLang swaps textContent, SVG text included)."""
    def one(m):
        attrs, en = m.group(1), m.group(2)
        v = i18n.titles(html_unescape(en))
        data = " ".join(f'data-{l}="{html_escape(x)}"' for l, x in v.items())
        attrs = (re.sub(r"class='([^']*)'", r"class='\1 tr'", attrs) if "class='" in attrs
                 else attrs + " class='tr'")
        return f"<text{attrs} {data}>{en}</text>"
    return re.sub(r"<text([^>]*)>([^<]*)</text>", one, svg)


# Off the Map page (owner, 2026-10-27); the Definitions page shows it (page_definitions.py).
def status_help_html(open_=False):
    """The 'How statuses work' block: the version lifecycle and framework status diagram (its
    SVG text follows the language switch) and the map layers, with its CSS."""
    body = f"""<details id='statushelp' class='statushelp'{' open' if open_ else ''}><summary>{T("How statuses work — version lifecycle and the framework status inferred from it")}</summary>
 <div class='sh-grid'>
  <svg viewBox='0 0 960 392' class='sh-svg' role='img' {ATTR("aria-label", "Status diagram")}>
   <defs><linearGradient id='shsplit' x1='0' y1='0' x2='1' y2='1'><stop offset='50%' stop-color='#C5DFEF'/><stop offset='50%' stop-color='#E3EDF6'/></linearGradient><marker id='arr' viewBox='0 0 10 10' refX='9' refY='5' markerWidth='7' markerHeight='7' orient='auto-start-reverse'><path d='M0,0 L10,5 L0,10 z' fill='#737373'/></marker></defs>
   <text x='10' y='22' class='sh-h'>Framework VERSION status (stored: one of three, recorded by the team)</text>
   <g class='sh-box'><rect x='10' y='40' width='120' height='40' rx='8'/><text x='70' y='65'>pre-development</text></g>
   <g class='sh-box'><rect x='170' y='40' width='120' height='40' rx='8'/><text x='230' y='65'>in development</text></g>
   <g class='sh-box sh-on'><rect x='330' y='40' width='120' height='40' rx='8'/><text x='390' y='65'>endorsed</text></g>
   <g class='sh-box sh-ev'><rect x='500' y='20' width='130' height='34' rx='8'/><text x='565' y='42'>windows triggered</text></g>
   <g class='sh-box sh-ev'><rect x='500' y='66' width='130' height='34' rx='8'/><text x='565' y='88'>validity ended</text></g>
   <g class='sh-box sh-off'><rect x='670' y='40' width='100' height='40' rx='8'/><text x='720' y='65'>superseded</text></g>
   <line x1='130' y1='60' x2='168' y2='60' class='sh-arr'/><line x1='290' y1='60' x2='328' y2='60' class='sh-arr'/>
   <line x1='450' y1='55' x2='498' y2='40' class='sh-arr'/><line x1='450' y1='65' x2='498' y2='80' class='sh-arr'/>
   <line x1='630' y1='45' x2='668' y2='56' class='sh-arr'/><line x1='630' y1='78' x2='668' y2='66' class='sh-arr'/>
   <text x='500' y='118' class='sh-note'>inferred, not stored: each window is marked</text>
   <text x='500' y='132' class='sh-note'>triggered / not triggered; the version is fully</text>
   <text x='500' y='146' class='sh-note'>triggered when every window activated (any window</text>
   <text x='500' y='160' class='sh-note'>if all-in). Superseded = a newer endorsed version</text>
   <text x='500' y='174' class='sh-note'>exists. The next version starts in development.</text>
   <text x='10' y='206' class='sh-h'>FRAMEWORK status (inferred from the most recent version)</text>
   <g class='sh-box sh-on'><rect x='10' y='222' width='220' height='34' rx='8'/><text x='120' y='244'>Active</text></g>
   <text x='240' y='236' class='sh-note'>most recent version is endorsed, in validity and has not fully triggered</text>
   <text x='240' y='250' class='sh-note'>(partial triggers of independent windows keep it active) · amber ring = in its monitoring season this month</text>
   <g class='sh-box sh-upd'><rect x='10' y='264' width='220' height='34' rx='8'/><text x='120' y='286'>Being updated</text></g>
   <text x='240' y='278' class='sh-note'>an endorsed framework whose most recent version fully triggered or reached the end of its</text>
   <text x='240' y='292' class='sh-note'>validity, or whose next version is already in development — the framework stands, a new version is coming</text>
   <g class='sh-box sh-dev'><rect x='10' y='306' width='220' height='34' rx='8'/><text x='120' y='328'>In development</text></g>
   <text x='240' y='320' class='sh-note'>no endorsed version yet — the framework is being built for the first time</text>
   <g class='sh-box sh-off'><rect x='10' y='348' width='220' height='34' rx='8'/><text x='120' y='370'>Retired (layer off by default)</text></g>
   <text x='240' y='362' class='sh-note'>a manual flag on the framework (country × hazard) — overrides everything above</text>
  </svg>
  <div class='sh-layers'>
   {TB("<b>Map layers.</b>")} <span class='dot' style='background:{STATUS_COLOR["active"]}'></span>{TB("<b>Current frameworks</b> — every framework whose status is active, being updated or in development (the default view; the headline figures follow whatever is shown).")}
   <span class='dot' style='background:{LAYER_COLOR["adhoc"]}'></span>{TB("<b>Non-framework allocations</b> — countries and hazards with anticipatory-action money outside a framework: released, or pre-arranged and not yet released (light green; a framework that also has non-framework money stays drawn as a framework).")}
   <span class='dot' style='background:{LAYER_COLOR["retired"]}'></span>{TB("<b>Retired</b> — frameworks flagged retired, drawn in grey so past coverage can be compared with today's.")}
   <span class='dot dot-hollow' style='border-color:{LAYER_COLOR["tech"]}'></span>{TB("<b>Technical support</b> — countries where OCHA supports coordinated anticipatory action but neither leads the effort nor provides pre-arranged financing, whatever the framework's status (including pipeline ones like Palau and Tonga), drawn as a hollow teal pin.")}
  </div>
 </div>
</details>
"""
    a = body.index("<svg viewBox='0 0 960 392'")
    b = body.index("</svg>", a) + len("</svg>")
    return body[:a] + _svg_tr(body[a:b]) + body[b:] + "<style>" + STATUS_HELP_CSS + "</style>"


STATUS_HELP_CSS = r"""
.statushelp { margin-top:14px; background:#FFFFFF; border:1px solid #E3EDF6; border-radius:12px; padding:8px 16px; }
.statushelp summary { cursor:pointer; color:var(--ocha); font-size:13px; }
.sh-grid { overflow-x:auto; padding:8px 0 4px; } .sh-svg { width:100%; max-width:960px; height:auto; display:block; font-family:inherit; }
.sh-h { font-size:12px; font-weight:700; fill:#262626; } .sh-note { font-size:10.5px; fill:#4D4D4D; }
.sh-box rect { fill:#F2F2F2; stroke:#C5DFEF; } .sh-box text { font-size:11px; fill:#262626; text-anchor:middle; font-weight:600; }
.sh-box.sh-on rect { fill:#C5DFEF; stroke:#0074B7; } .sh-box.sh-dev rect { fill:#E3EDF6; stroke:#64BDEA; }
.sh-box.sh-ev rect { fill:#FAF0BB; stroke:#CF9220; } .sh-box.sh-off rect { fill:#F2F2F2; stroke:#999999; }
.sh-box.sh-upd rect { fill:url(#shsplit); stroke:#0074B7; }
.sh-arr { stroke:#737373; stroke-width:1.4; marker-end:url(#arr); }
.sh-layers { font-size:12px; color:#4D4D4D; line-height:1.6; margin:6px 0 4px; }
.sh-layers .dot { display:inline-block; width:11px; height:11px; border-radius:50%; margin:0 4px 0 6px; vertical-align:-1px; }
.sh-layers .dot-hollow { background:#FFFFFF !important; border:2.5px solid #763F98; box-sizing:border-box; }
"""


def _analysis_url(ref):
    """'repo@branch:path' -> GitHub tree URL in the team org; anything else stays text."""
    m = re.match(r"^([\w.-]+)@([\w./-]+):(.*)$", str(ref or ""))
    if not m:
        return None
    repo, branch, path = m.groups()
    return f"{ANALYSIS_REPO_BASE}{repo}/tree/{branch}/{path.strip('/')}"


ORG_GROUP = {"government": "Government", "un": "UN", "ingo": "International NGOs",
             "nngo": "National NGOs", "rcrc": "Red Cross / Red Crescent"}


def _partner_rows(df):
    return [{"name": _s(x.name), "acronym": _s(x.acronym),
             "group": ORG_GROUP.get(_s(x.org_type), "Other"),
             "roles": _list(x.roles),
             "parent": _s(x.agency_parent), "usd": _num(x.amount_usd)} for x in df.itertuples()]


def _list(v):
    """A Postgres text[] as read by pandas (list / ndarray / '{a,b}' text / NULL) -> list[str]."""
    if v is None or isinstance(v, float):
        return []
    if isinstance(v, str):
        return [s for s in v.strip("{}").split(",") if s]
    try:
        return [str(s) for s in v]
    except TypeError:
        return []


HZ_EMERGENCY = {"drought": ("drought",), "flood": ("flood",), "storm": ("storm", "cyclone", "hurricane", "typhoon"),
                "cholera": ("cholera",), "locusts": ("insect", "locust"), "plague": ("plague",),
                "food_insecurity": ("food",)}


def _adhoc_cerf(e, acts, actf, _try):
    """(country, hazard) -> [CERF allocation dicts] behind the pair's non-framework AA allocations.
    The allocation code from activation_funding when recorded; otherwise the CERF allocation
    of that country and year whose emergency type matches the hazard (closest amount wins).
    Each carries agencies, sectors and planned / reached people from the CERF mirror."""
    ad = acts[acts["event_type"] == "adhoc_aa"]
    if ad.empty:
        return {}
    isos = sorted(set(ad["country_iso3"]))
    q = ", ".join(f"'{c}'" for c in isos)
    al = _try(f"""SELECT application_code, year, country_iso3, emergency_type, title, amount_approved,
                         individuals_planned, individuals_reached, aa_keyword
                  FROM aa.cerf_allocation WHERE country_iso3 IN ({q})""",
              ["application_code", "year", "country_iso3", "emergency_type", "title", "amount_approved",
               "individuals_planned", "individuals_reached", "aa_keyword"])
    out = {}
    for (c, h), evs in ad.groupby(["country_iso3", "hazard"]):
        picked = []
        for ev in evs.itertuples():
            y = int(str(ev.event_date)[:4]) if str(ev.event_date)[:4].isdigit() else None
            f = actf[(actf["country_iso3"] == c) & (actf["hazard"] == h)
                     & (actf["event_date"] == ev.event_date) & (actf["event_type"] == "adhoc_aa")
                     & (actf["fund_code"] == "cerf")]                 # CERF rows only
            mine = al[al["country_iso3"] == c]                         # never another country
            codes = [x for x in f["allocation_code"].dropna() if x]
            cand = mine[mine["application_code"].isin(codes)] if codes else mine.iloc[0:0]
            how = "recorded allocation code"
            if cand.empty and y is not None:
                # same country and year, emergency type matching the hazard; AA-tagged
                # allocations first; never the underfunded-emergencies window (-UF-)
                keys = HZ_EMERGENCY.get(h, (h,))
                cand = mine[(mine["year"] == y)
                            & mine["emergency_type"].fillna("").str.lower().map(lambda t: any(k in t for k in keys))
                            & ~mine["application_code"].str.contains("-UF-", na=False)]
                if cand["aa_keyword"].fillna(False).astype(bool).any():
                    cand = cand[cand["aa_keyword"].fillna(False).astype(bool)]
                target = f["amount_usd"].sum()
                if len(cand) > 1:
                    cand = (cand.iloc[[int((cand["amount_approved"] - target).abs().argmin())]]
                            if target > 0 else cand.iloc[0:0])        # ambiguous: show nothing
                how = "matched by country, year and emergency type"
            part = set(f.loc[f["match_method"].fillna("") == "part", "allocation_code"].dropna())
            for a in cand.itertuples():
                if a.application_code not in [p["code"] for p in picked]:
                    picked.append({"code": a.application_code, "year": int(a.year), "emergency": a.emergency_type,
                                   "title": a.title, "usd": _num(a.amount_approved), "how": how,
                                   "event": str(ev.event_date),
                                   # D250: the activation drew only part of it (its amount is the row's)
                                   **({"part": True} if a.application_code in part else {}),
                                   "url": f"https://cerf.un.org/what-we-do/allocation/{int(a.year)}/summary/{a.application_code}"})
        if not picked:
            continue
        codes = ", ".join(f"'{p['code']}'" for p in picked)
        pr = _try(f"""SELECT application_code, project_code, agency_short_name AS agency, amount_approved,
                             people_planned, people_reached, sector_name
                      FROM aa.cerf_project WHERE application_code IN ({codes})""",
                  ["application_code", "project_code", "agency", "amount_approved", "people_planned",
                   "people_reached", "sector_name"])
        ps = _try(f"""SELECT p.application_code, s.cerf_sector_name AS sector, s.sector_amount
                      FROM aa.cerf_project_sector s JOIN aa.cerf_project p USING (project_code)
                      WHERE p.application_code IN ({codes})""",
                  ["application_code", "sector", "sector_amount"])
        for p_ in picked:
            x = pr[pr["application_code"] == p_["code"]]
            p_["agencies"] = [{"agency": a, "usd": float(g["amount_approved"].sum())}
                              for a, g in x.groupby("agency")] if len(x) else []
            p_["agencies"].sort(key=lambda z: -z["usd"])
            p_["planned"] = _num(x["people_planned"].sum()) if len(x) else None
            p_["reached"] = _num(x["people_reached"].sum()) if len(x) and x["people_reached"].notna().any() else None
            y_ = ps[ps["application_code"] == p_["code"]]
            p_["sectors"] = sorted(({"sector": k, "usd": float(v)} for k, v in
                                    y_.groupby("sector")["sector_amount"].sum().items()), key=lambda z: -z["usd"])
        out[(c, h)] = picked
    return out


def _cerf_reached(codes, _try):
    """CERF allocation code -> (people reached, interim?, people planned): the allocation record
    (CERF's de-duplicated figure, from the final report) or, where it has none yet, the sum over
    the allocation's projects that report one (interim; a person reached by two projects counts
    twice) — the Plan page's rule; reached None when neither has a figure. Planned: the
    allocation's individuals planned, the stand-in the Map's Reached tile uses where there is no
    report yet (owner's request, 2026-10-27). Country and regional funds have no such figure."""
    if not codes:
        return {}
    q = ", ".join(f"'{c}'" for c in codes)
    al = _try(f"""SELECT c.application_code, c.individuals_reached, c.individuals_planned,
                         (SELECT sum(p.people_reached) FILTER (WHERE p.people_reached > 0)
                          FROM aa.cerf_project p
                          WHERE p.application_code = c.application_code) AS proj_reached
                  FROM aa.cerf_allocation c WHERE c.application_code IN ({q})""",
              ["application_code", "individuals_reached", "individuals_planned", "proj_reached"])
    out = {}
    for r in al.itertuples():
        a, pj, pl = _num(r.individuals_reached), _num(r.proj_reached), _num(r.individuals_planned) or None
        out[r.application_code] = (a, False, pl) if a else (pj, True, pl) if pj else (None, False, pl)
    return out


PRE_SERIES = {}   # year -> the whole annual pre-arranged series (assemble fills it; the tile label quotes it)
# the open map's data, its withheld figures and its headline figures (build_landing fills it): the
# open layer (scripts/llm_layer.py) is written from it, so its files show what the open map shows
OPEN_MAP = {}


def status_at(versions, hist, D):
    """The Map's statusAt(), in Python: a framework's status as at day D (ISO date), from its
    versions and its year-selector history. Mirrors the script in LANDING_JS so the Financing
    page's chart of frameworks by year says what the Map's year bar says. Returns the status
    (active · updating · development · retired) or None (did not exist yet)."""
    H = hist or {}
    d10 = lambda x: str(x or "")[:10]   # noqa: E731
    since = lambda v: min([d10(x) for x in (v.get("valid_from"), v.get("dev_since")) if x] or [""])  # noqa: E731
    dated = [v for v in versions if v.get("status") != "retired" and since(v) and since(v) <= D]
    S = D[:4] + "-01-01"
    if H.get("retired") and H.get("ret_on") and H["ret_on"] <= S:
        return "retired"
    if dated:
        endorsed = [v for v in dated if v.get("status") == "endorsed" and v.get("valid_from") and d10(v["valid_from"]) <= D]
        if any(not v.get("valid_until") or d10(v["valid_until"]) >= S for v in endorsed):
            return "active"
        return "updating" if endorsed else "development"
    sc = None
    for a, cat in H.get("sh") or []:
        if a <= D:
            sc = cat
        else:
            break
    if not sc or sc in ("pipeline", "retired"):
        return None
    return "development" if versions else sc


def _try_sql(e, sql, cols):
    """Read a table or column that may not exist yet on this DB: an empty frame, never a crash."""
    try:
        return pd.read_sql(sql, e)
    except Exception as ex:  # noqa: BLE001
        print(f"  ! {sql.split('FROM')[1].split()[0] if 'FROM' in sql else sql}: {ex}")
        return pd.DataFrame(columns=cols)


def framework_status_by_year(d, e):
    """For the Financing page: the status of every pair the Map draws at the end of each year
    since YEAR_FIRST, with the keys the page filters on. Past years follow status_at(), the
    Map's rule (a year the pair had nothing in is left out, as the Map leaves it off the
    layers); the current year is today's status, as the Map and the Financing tiles count it.
    The year-selector history it reads is kept on d for assemble(), which needs the same."""
    from dashboards import EXCLUDED_EVENT_TYPES, haz
    cy = TODAY.year
    excl = ", ".join(f"'{t}'" for t in EXCLUDED_EVENT_TYPES)
    d["_hist"] = _year_history(d, e, excl, lambda sql, cols: _try_sql(e, sql, cols))
    hist = d["_hist"]["pair"]
    fv = _try_sql(e, """SELECT country_iso3, hazard, version, kb_status, valid_from, valid_until,
                               development_since FROM aa.framework_version
                        ORDER BY country_iso3, hazard, valid_from NULLS LAST, version""",
                  ["country_iso3", "hazard", "version", "kb_status", "valid_from", "valid_until", "development_since"])
    vers = {}
    for x in fv.itertuples():
        vers.setdefault((x.country_iso3, x.hazard), []).append(
            {"v": x.version, "status": _s(x.kb_status), "valid_from": _s(x.valid_from),
             "valid_until": _s(x.valid_until), "dev_since": _s(x.development_since)})
    # the pairs the Map draws: a framework (any status, retired included), one hosting a
    # replaced framework, one with non-framework allocations, or one OCHA supported technically
    ad = _try_sql(e, f"SELECT country_iso3, hazard, count(*) AS n FROM aa.adhoc_activation "
                     f"WHERE event_type NOT IN ({excl}) GROUP BY 1, 2", ["country_iso3", "hazard", "n"])
    n_adhoc = {(a.country_iso3, a.hazard): int(a.n) for a in ad.itertuples()}
    pa_ = d.get("pre_adhoc")
    pre_ad_pairs = set(zip(pa_["country_iso3"], pa_["hazard"])) if pa_ is not None else set()   # D223
    old_pairs = {(c, h) for c, h, _ in (d.get("old") or set())}
    gho = {(c, int(y)): bool(g) for c, y, g in zip(d["gho"]["country_iso3"], d["gho"]["year"], d["gho"]["in_gho"])}
    rows = []
    for r in d["current"].itertuples():
        c, h, lc = r.country_iso3, r.hazard, _s(r.lifecycle)
        is_fw = lc in ("active", "updating", "development", "retired")
        if not (is_fw or (c, h) in old_pairs or n_adhoc.get((c, h)) or (c, h) in pre_ad_pairs
                or bool(_f(r.technical_support) or False)):
            continue
        by = {}
        for y in range(YEAR_FIRST, cy):
            st = status_at(vers.get((c, h), []), hist.get((c, h)), f"{y}-12-31")
            if st:
                by[str(y)] = st
        if is_fw:
            by[str(cy)] = lc
        rows.append({"k": f"{c}|{h}", "hz": haz(h), "region": _s(r.region) or "?",
                     "gho": {str(y): gho.get((c, y), False) for y in range(YEAR_FIRST, cy + 1)}, "y": by})
    return rows


def _year_history(d, e, excl, _try):
    """What the year selector needs to show a past year AS AT 31 DECEMBER, per (country,
    hazard): the status reports (mapped as aa.v_framework_lifecycle maps them, consecutive
    repeats dropped), the people-covered figures, the years of the non-framework allocations, the
    pre-arranged stock of each year (dashboards.funding_series: a stock as at year end, never
    summed over years; flagged when inferred from the version record) and, for a framework
    flagged retired today, a DERIVED retirement date (none is recorded): the day after its last
    version's validity ended, else the first status report saying dormant / retired.
    Only past years are kept — the current year is the live record."""
    from dashboards import cofinancing_now, funding_series
    past = f"{TODAY.year}-01-01"
    pair, country, series = {}, {}, {}

    def slot(c, h):
        return pair.setdefault((c, h), {})
    st = _try("""SELECT country_iso3, hazard, as_of, status FROM aa.framework_status
                 WHERE as_of IS NOT NULL ORDER BY country_iso3, hazard, as_of, updated_at""",
              ["country_iso3", "hazard", "as_of", "status"])
    sh_all = {}
    for (c, h), g in st.groupby(["country_iso3", "hazard"]):
        day = {}                                   # one per day: the last one entered
        for x in g.itertuples():
            day[str(x.as_of)[:10]] = SHEET_LIFECYCLE.get(x.status, "pipeline")
        rows = []
        for a, cat in sorted(day.items()):
            if not rows or rows[-1][1] != cat:
                rows.append([a, cat])
        sh_all[(c, h)] = rows
        if any(a < past for a, _ in rows):
            slot(c, h)["sh"] = [r for r in rows if r[0] < past]
    pc = _try("""SELECT country_iso3, hazard, as_of, source, people_covered FROM aa.people_covered
                 WHERE people_covered IS NOT NULL AND as_of IS NOT NULL""",
              ["country_iso3", "hazard", "as_of", "source", "people_covered"])
    pc = pc[pc["as_of"].astype(str) < past]
    for (c, h, a), g in pc.groupby(["country_iso3", "hazard", "as_of"]):
        rep = g[g["source"].fillna("").str.contains("reporting")]   # the year-end report first
        slot(c, h).setdefault("cov", []).append([str(a)[:10], int((rep if len(rep) else g)["people_covered"].iloc[0])])
    ad = _try(f"SELECT country_iso3, hazard, event_date FROM aa.adhoc_activation "
              f"WHERE event_type NOT IN ({excl})", ["country_iso3", "hazard", "event_date"])
    for x in ad.itertuples():
        if str(x.event_date)[:4].isdigit():
            slot(x.country_iso3, x.hazard).setdefault("adhoc", []).append(int(str(x.event_date)[:4]))
    pre, _ = funding_series(d)
    fac = d.get("act_factors") or {}
    # co-financing pre-arranged (money from outside the OCHA-managed funds, recorded with the
    # pre-arranged figures): per pair and year, every year — what the Financing page's
    # "Co-financing pre-arranged, by year" counts (a stock per year, as reported for the year;
    # the current year is each framework's co-financing now, dashboards.cofinancing_now: its
    # yearly total, or the lines its latest framework document states where it has none)
    cof = {}
    cf = pre[(pre["kind"] == "cofinancing") & pre["amount_usd"].notna() & pre["year"].notna()]
    for (c, h, y), g in cf.groupby(["country_iso3", "hazard", "year"]):
        if int(y) != TODAY.year:   # the current year is co-financing now, below, and nothing else: a
            # framework with none now (its money released, D188) must not keep its yearly total
            cof.setdefault((c, h), {})[str(int(y))] = float(g["amount_usd"].sum())
    for (c, h), g in cofinancing_now(d, cf, TODAY.year).groupby(["country_iso3", "hazard"]):
        cof.setdefault((c, h), {})[str(TODAY.year)] = float(g["amount_usd"].sum())
    pre = pre[(pre["kind"] == "prearranged") & pre["amount_usd"].notna()
              & (pre["year"].astype(int) >= YEAR_FIRST) & (pre["year"].astype(int) < TODAY.year)]
    pairs = set(zip(d["current"]["country_iso3"], d["current"]["hazard"]))
    reg = _fund_registry(_try)
    for (c, h, y), g in pre.groupby(["country_iso3", "hazard", "year"]):
        y = str(int(y))
        usd, drv = float(g["amount_usd"].sum()), int((g["source"] == "version-inferred").any())
        # ... by the map's fund switch (D201): cerf / cbpf / rhpf, 'all' for a row naming no fund
        fy = {}
        for fc, u in zip(g["fund_code"], g["amount_usd"]):
            k = ("all" if not isinstance(fc, str) or fc in ("", "all") else
                 "cerf" if fc == "cerf" else _switch_fund(fc, None, reg, c))
            fy[k] = fy.get(k, 0.0) + float(u)
        # the activations allowed funding_series counted the rows with (dashboards.activation_factors)
        ap = max([fac.get((c, h, str(v)), 1) for v in g["version"]] or [1])
        series[y] = series.get(y, 0.0) + usd
        # rows of no single framework (a pooled-fund allocation of a country with several
        # hazards): the country's, counted while any of its frameworks is shown
        tgt = slot(c, h).setdefault("pre", {}) if (c, h) in pairs else country.setdefault(c, {})
        old = tgt.get(y, [0.0, 0, 1, {}])
        fy = {k: old[3].get(k, 0.0) + fy.get(k, 0.0) for k in {*old[3], *fy}}
        # [usd, inferred?, activations allowed, {fund: usd} for the fund switch]
        tgt[y] = [old[0] + usd, old[1] or drv, max(old[2], ap), fy]
    ret = pd.read_sql(
        """SELECT r.country_iso3, r.hazard,
                  (SELECT v.valid_until FROM aa.framework_version v
                   WHERE v.country_iso3 = r.country_iso3 AND v.hazard = r.hazard
                   ORDER BY v.valid_from DESC NULLS LAST, v.version DESC LIMIT 1) AS last_until
           FROM aa.country_hazard r WHERE r.retired""", e)
    for x in ret.itertuples():
        s = slot(x.country_iso3, x.hazard)
        s["retired"] = True
        if _s(x.last_until):
            s["ret_on"] = str(pd.Timestamp(str(x.last_until)).date() + _dt.timedelta(days=1))
            d10 = str(x.last_until)[:10]
            s["ret_note"] = i18n.add(f"last version valid until {d10}", "last version valid until {d}",
                                     d={"en": d10, "fr": d10, "es": d10})
        else:
            first = next((a for a, cat in sh_all.get((x.country_iso3, x.hazard), []) if cat == "retired"), None)
            if first:
                s["ret_on"], s["ret_note"] = first, i18n.add(
                    f"first status report saying dormant / retired, {first}",
                    "first status report saying dormant / retired, {d}", d={"en": first, "fr": first, "es": first})
    return {"pair": pair, "country": country, "series": series, "cof": cof}


def assemble(d, e):
    cur = d["current"].sort_values("country_name")
    ver = pd.read_sql("SELECT * FROM aa.framework_version", e)
    old_v = d.get("old") or set()   # (country, hazard, version) of replaced frameworks (old_versions)
    win = pd.read_sql(
        """WITH w AS (
             SELECT country_iso3, hazard, version, window_name, all_in, basis, allocation_usd, window_code
             FROM aa.window
             UNION ALL
             SELECT e.country_iso3, e.hazard, e.version, e.window_name, NULL, e.basis, NULL, NULL
             FROM aa.entered_window e
             WHERE NOT EXISTS (SELECT 1 FROM aa.window k
                               WHERE (k.country_iso3, k.hazard, k.version, k.window_name)
                                   = (e.country_iso3, e.hazard, e.version, e.window_name)))
           SELECT w.*, p.n_activations AS sim_activations,
                  p.analysis_years, p.analysis_start, p.analysis_end,
                  p.return_period, p.activation_prob,
                  s.triggered, s.triggered_on
           FROM w LEFT JOIN aa.v_window_performance p
             USING (country_iso3, hazard, version, window_name)
           LEFT JOIN aa.window_status s
             USING (country_iso3, hazard, version, window_name)
           -- a stable stored order for window_order's ties (D267)
           ORDER BY country_iso3, hazard, version, window_code NULLS LAST, window_name""", e)
    # the agency x sector split of each version's funding, per window (KB pages, sheets,
    # entered) — window_funding split rows; fund_source = pooled fund or financier
    fb = pd.read_sql(
        """SELECT country_iso3, hazard, version, window_name, kind,
                  coalesce(fund_code, financier, 'unspecified') AS fund_source,
                  agency, sector, amount_usd, provenance
           FROM aa.v_window_funding_split
           WHERE amount_usd IS NOT NULL AND (agency IS NOT NULL OR sector IS NOT NULL)""", e)
    from dashboards import (BT_EVENT_COLS, EXCLUDED_EVENT_TYPES, _loose, funding_sql, read_backtest_events,
                            read_simulated, sim_before_start, sim_when, tested_rows, untested_windows)
    sim = read_simulated(e)   # with event_date / event_time when the DB has them
    bte = d.get("bt_events")   # every event a backtest tested, met or not (D189)
    if bte is None:
        try:
            bte = read_backtest_events(e)
        except Exception:   # noqa: BLE001 — the build never depends on the table
            bte = pd.DataFrame(columns=BT_EVENT_COLS)
    psb = fb.iloc[0:0]                                    # folded into window_funding
    excl = ", ".join(f"'{t}'" for t in EXCLUDED_EVENT_TYPES)
    acts = pd.read_sql(
        f"""SELECT a.country_iso3, a.hazard, a.event_type, a.event_date, a.window_name,
                  a.event_label, a.version, a.kb_framework, a.kb_event_date,
                  a.people_targeted, a.comments
           FROM aa.activation a WHERE a.event_type NOT IN ({excl}) ORDER BY a.event_date DESC""", e)
    actf = pd.read_sql(
        """SELECT f.country_iso3, f.hazard, f.event_date, f.window_name, f.event_label,
                  f.event_type, f.fund_code, f.allocation_code, f.amount_usd, f.people_targeted,
                  f.refund_usd, f.provisional, f.match_method, c.year AS alloc_year
           FROM """ + funding_sql(e) + """ f
           LEFT JOIN (SELECT DISTINCT ON (application_code) application_code, year
                      FROM aa.cerf_allocation ORDER BY application_code, year) c
             ON c.application_code = f.allocation_code
           WHERE f.event_type NOT IN (""" + excl + ")", e)
    # an activation's announcement and whether it was full, from its own row (D249: the
    # knowledge-base era's copy of the activations is no longer read)
    aurl = pd.read_sql(
        """SELECT country_iso3, hazard, version, event_date, window_name, event_label, url,
                  full_activation
           FROM aa.window_activation""", e)
    cal = d["calendar"]
    kb = _kb_pages(e)

    def _try(sql, cols):
        """Read a table that may not exist yet on this DB: an empty frame, never a crash."""
        try:
            return pd.read_sql(sql, e)
        except Exception as ex:  # noqa: BLE001
            print(f"  ! {sql.split('FROM')[1].split()[0] if 'FROM' in sql else sql}: {ex}")
            return pd.DataFrame(columns=cols)

    # ad hoc AA allocations sit on the (country, hazard) pair, not on a version
    adhoc = _try(f"SELECT country_iso3, hazard, count(*) AS n FROM aa.adhoc_activation "
                 f"WHERE event_type NOT IN ({excl}) GROUP BY 1, 2",   # all years (a year selector will filter)
                 ["country_iso3", "hazard", "n"])
    adhoc_cerf = _adhoc_cerf(e, acts, actf, _try)
    # the framework's OVERALL return period (any of its windows activating in a year), per version
    fperf = _try(RP_SQL["backtest"], ["country_iso3", "hazard", "version", "rp"])
    frep = _try(RP_SQL["stated"], ["country_iso3", "hazard", "version", "rp"])
    fprob = {k: _try(q, ["country_iso3", "hazard", "version", "rp"]) for k, q in PROB_SQL.items()}
    freg = _fund_registry(_try)
    # versions that allow more than one activation a year (tropical cyclones: two storms in a
    # season; aa.framework_version.activations_per_year). Their pre-arranged money is multiplied
    # CENTRALLY — dashboards.prearranged_now (d["vfund"], so pre_now / pre_parts below) and
    # funding_series (the past years) — and never again here: this page only marks the
    # multiplied figures. The factors come from the same place (dashboards.activation_factors,
    # d["act_factors"]), so a figure is marked exactly when it was multiplied; none (a database
    # without the column, or a build before that code): nothing is marked
    apy_of = d.get("act_factors") or {}
    # people reached, per CERF allocation the activation record draws on. An allocation drawn by
    # two activations (two windows, or a second trigger months later) reports ONE figure: its
    # earliest activation carries it, the others are marked shared, so no sum counts it twice
    # A 'part' row (D250) counts its own people, so it never carries the allocation's figure
    cerf_f = actf[(actf["fund_code"] == "cerf") & actf["allocation_code"].notna()
                  & (actf["match_method"].fillna("") != "part")]
    reach = _cerf_reached(sorted(set(cerf_f["allocation_code"])), _try)
    reach_row = {code: g.sort_values(["event_date", "window_name"]).index[0]
                 for code, g in cerf_f.groupby("allocation_code")}
    n_adhoc = {(a.country_iso3, a.hazard): int(a.n) for a in adhoc.itertuples()}
    # money a fund has pre-arranged outside a framework and not yet released (D223;
    # dashboards.read_adhoc_prearranged): on the pair, drawn on the non-framework layer and added
    # to pre-arranged money while that layer is on — never an activation, never released money
    pre_ad = {}
    for x in (d["pre_adhoc"].itertuples() if d.get("pre_adhoc") is not None else ()):
        code = _s(x.allocation_code)
        pre_ad.setdefault((x.country_iso3, x.hazard), []).append({
            "date": str(x.arranged_date), "label": _s(x.event_label), "fund": x.fund_code, "code": code,
            "usd": _num(x.amount_usd), "people": _num(x.people_targeted), "until": _s(x.ended_date),
            "fk": _fund_kind(x.fund_code, code, freg), "fs": _switch_fund(x.fund_code, code, freg, x.country_iso3)})
    hist = d.get("_hist") or _year_history(d, e, excl, _try)   # the year selector's dated records, per pair (read once per build)
    from dashboards import NOT_SOCIAL_SQL
    learn = _try(
        f"""SELECT id, title, url, publisher, year, doc_type, country_iso3, hazard, key_stat
           FROM aa.learning_document
           WHERE scope = 'country' AND NOT internal AND {NOT_SOCIAL_SQL}
           ORDER BY year DESC NULLS LAST, title""",
        ["id", "title", "url", "publisher", "year", "doc_type", "country_iso3", "hazard", "key_stat"])
    from dashboards import no_placeholder
    learn["url"] = no_placeholder(learn["url"])
    partners = _try(
        """SELECT country_iso3, hazard, version, name, acronym, org_type, roles, agency_parent,
                  amount_usd FROM aa.framework_partner ORDER BY org_type, name""",
        ["country_iso3", "hazard", "version", "name", "acronym", "org_type", "roles",
         "agency_parent", "amount_usd"])
    # what each organisation does under a version (aa.framework_activity, D196): only lines read
    # from a document that is still public, so a document made internal takes its lines off the map
    fw_act = _try(
        """SELECT a.country_iso3, a.hazard, a.version, a.agency, a.summary, a.sector
           FROM aa.framework_activity a JOIN aa.framework_document d USING (sha256)
           WHERE d.is_public ORDER BY a.agency""",
        ["country_iso3", "hazard", "version", "agency", "summary", "sector"])
    # ...and say which lines that leaves out, or which name a document that is not the version's own
    for r in _try(
            """SELECT a.country_iso3, a.hazard, a.version, count(*) AS n,
                      bool_or(d.sha256 IS NULL) AS unregistered, bool_or(NOT d.is_public) AS internal,
                      bool_or(NOT EXISTS (SELECT 1 FROM aa.version_document vd
                                          WHERE vd.sha256 = a.sha256 AND vd.country_iso3 = a.country_iso3
                                            AND vd.hazard = a.hazard AND vd.version = a.version)) AS other_doc
               FROM aa.framework_activity a LEFT JOIN aa.framework_document d USING (sha256)
               GROUP BY 1, 2, 3
               HAVING bool_or(d.sha256 IS NULL OR NOT d.is_public) OR bool_or(NOT EXISTS (
                   SELECT 1 FROM aa.version_document vd WHERE vd.sha256 = a.sha256
                     AND vd.country_iso3 = a.country_iso3 AND vd.hazard = a.hazard
                     AND vd.version = a.version))""",
            ["country_iso3", "hazard", "version", "n", "unregistered", "internal", "other_doc"]).itertuples():
        why = ", ".join(w for w, on in (("its document is not registered", r.unregistered),
                                        ("its document is not public: left off the map", r.internal),
                                        ("its document is not one of the version's", r.other_doc)) if on)
        print(f"  ! activities {r.country_iso3} {r.hazard} {r.version}: {why}")
    # the CERF AA sub-grants of the framework pages and the Financing page (d["subgrant_aa"]: the
    # allocations the activation record draws on, amounts recorded) — the sheet's own AA flag
    # missed four allocations (2026-10-28)
    subg = (d["subgrant_aa"][d["subgrant_aa"]["country_iso3"].notna()]
            .groupby(["country_iso3", "agency", "partner_name", "partner_acronym", "partner_type"],
                     as_index=False, dropna=False)["subgrant_usd"].sum().rename(columns={"subgrant_usd": "usd"})
            .sort_values(["country_iso3", "agency", "usd"], ascending=[True, True, False], na_position="last"))
    # every version's pre-arranged envelope (all funds; an 'all' total is dropped where the
    # per-fund split exists — the dashboards' rule) for the budget sanity check
    vfa = pd.read_sql(
        """SELECT country_iso3, hazard, version, fund_code, total_usd
           FROM aa.v_version_funding WHERE kind = 'prearranged' AND total_usd IS NOT NULL""", e)
    from dashboards import envelope_by_fund
    ebf_ = envelope_by_fund(vfa, d["fund_names"])
    envelope = _envelopes(ebf_)   # the one envelope rule
    # the CERF part of each version's envelope: the part a version allowing N activations
    # counts N times (prearranged_now; owner, 2026-10-28: a pooled-fund envelope counts once)
    env_cerf = {(r.country_iso3, r.hazard, r.version): float(r.total_usd)
                for r in ebf_[ebf_["fund_code"] == "cerf"].itertuples()}
    # each version's envelope by fund (the same rows): the panel's CERF / Country and Regional
    # Funds breakdown of its pre-arranged figure (owner, 2026-11-03)
    env_funds = {}
    for r in ebf_.sort_values("total_usd", ascending=False).itertuples():
        env_funds.setdefault((r.country_iso3, r.hazard, r.version), []).append(
            {"fund": _s(r.fund_code) or "unspecified", "usd": float(r.total_usd)})
    pre_parts = {}                        # pair -> pre-arranged now by fund, and the version it comes from
    for (c_, h_, v_), parts in _envelope_parts(d["vfund"], freg).items():
        p = pre_parts.setdefault((c_, h_), {"version": v_})
        if p["version"] != v_:            # prearranged_now() picks one version per pair: never two
            p["version"] = None
        for k_, usd in parts.items():
            p[k_] = p.get(k_, 0.0) + usd
    # a version that allows N activations (per version): d["vfund"] already counts its envelope N times
    # (owner, 2026-10-28); mark the pair ('apy': the page adds '†' and says the budget per
    # activation) — tile_figures / updateTiles, the table, the panel and the CSV read the mark
    for k_, p in pre_parts.items():
        n_ = apy_of.get((*k_, str(p["version"]))) if p.get("version") else None
        if n_ and n_ > 1:
            p["apy"] = n_
    # pair -> pre-arranged now (the landing tile's rule): the sum of its parts, by construction
    pre_now = {k_: sum(u for x, u in p.items() if x in PRE_FUNDS) for k_, p in pre_parts.items()}

    # ad hoc pairs absent from country_hazard (food insecurity, locusts…) still get a pin
    # on the ad hoc layer: synthesise a row with the country's name from any known row
    have = set(zip(cur["country_iso3"], cur["hazard"]))
    iso_name = dict(zip(cur["country_iso3"], cur["country_name"]))
    iso_region = dict(zip(cur["country_iso3"], cur["region"])) if "region" in cur else {}
    extra = [{"country_iso3": c_, "hazard": h_, "country_name": iso_name.get(c_),
              "region": iso_region.get(c_), "lifecycle": None, "technical_support": False,
              "retired": False, "synthetic": True}
             for (c_, h_) in sorted(set(n_adhoc) | set(pre_ad)) if (c_, h_) not in have]
    if extra:
        cur = pd.concat([cur, pd.DataFrame(extra)], ignore_index=True)

    def kb_page(kb_fw, version):
        if not kb_fw:
            return None
        p = kb.get((kb_fw, version))
        if p:
            return p
        for (f, v), pg in kb.items():          # 'YYYY' registry label vs dated page
            if f == kb_fw and (v.startswith(version) or version.startswith(v)):
                return pg
        return None

    countries = {}
    for _, r in cur.iterrows():
        c, h = r["country_iso3"], r["hazard"]
        kb_fw = _s(r.get("kb_framework"))
        countries.setdefault(c, {"name": _s(r["country_name"]), "region": _s(r.get("region")),
                                 "fws": []})
        vs = ver[(ver["country_iso3"] == c) & (ver["hazard"] == h)].copy()
        # by start date; an undated version sorts by its label ('2022' -> 2022-01-01)
        lab = vs["version"].astype(str).str.extract(r"^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?")
        lab = pd.to_datetime(lab[0] + "-" + lab[1].fillna("01") + "-" + lab[2].fillna("01"), errors="coerce")
        vs = vs.assign(_k=pd.to_datetime(vs["valid_from"].astype(str), errors="coerce").fillna(lab))
        vs = vs.sort_values("_k", na_position="first").drop(columns="_k")
        a_f = acts[(acts["country_iso3"] == c) & (acts["hazard"] == h)]

        versions = []
        for v in vs.itertuples():
            pg = kb_page(kb_fw, v.version)
            fm = pg["fm"] if pg else {}
            mp = fm.get("monitoring_period") or {}
            tf = fm.get("trigger_facets") or {}
            months, months_src = monitoring_months(fm, cal, c, h)
            # backtested windows for this version
            w_v = win[(win["country_iso3"] == c) & (win["hazard"] == h)
                      & kb_key_match(win["version"], v.version)]
            # in reading order: window 1 before window 2, readiness before action (window_order)
            w_v = w_v.iloc[window_order([str(x) for x in w_v["window_name"]],
                                        [_s(x) for x in w_v["window_code"]])]
            windows = [{"name": w.window_name, "basis": _s(w.basis), "all_in": _f(w.all_in),
                        "budget": _num(w.allocation_usd), "rp": _num(w.return_period),
                        "prob": _num(w.activation_prob), "sim": _num(w.sim_activations),
                        "years": _num(w.analysis_years),
                        # the window's analysis span, under its name in the statistics box (D267)
                        "from": None if _f(w.analysis_start) is None else int(w.analysis_start),
                        "to": None if _f(w.analysis_end) is None else int(w.analysis_end),
                        "triggered": (None if w.triggered is None or pd.isna(w.triggered)
                                      else bool(w.triggered)),
                        "triggered_on": _s(w.triggered_on)} for w in w_v.itertuples()]
            # backtest: which window would have fired in which year (or storm)
            s_v = sim[(sim["country_iso3"] == c) & (sim["hazard"] == h)
                      & kb_key_match(sim["version"], v.version)]
            # a version's backtest is fixed before it is endorsed and real activations come
            # after: only rows dated before the year it took effect are simulation
            s_v, n_after, vf_y = sim_before_start(s_v, v.valid_from)
            e_v = bte[(bte["country_iso3"] == c) & (bte["hazard"] == h)
                      & kb_key_match(bte["version"], v.version)] if len(bte) else bte
            t_rows, covered, units = tested_rows(e_v, s_v, vf_y, f"{c} {h} {v.version}")
            backtest = None
            if len(s_v) or n_after or t_rows:
                wins_bt = list(dict.fromkeys(w.window_name for w in w_v.itertuples())) or sorted(s_v["window_name"].unique())
                wins_bt = [wins_bt[i] for i in window_order(wins_bt)] if not len(w_v) else wins_bt
                # a window never backtested gets no column (dashboards.untested_windows, D184), unless
                # a real framework activation sits on it
                fired = [_s(a.window_name) for a in a_f.itertuples()
                         if a.event_type == "framework_aa" and _s(a.window_name)]
                gone = untested_windows(s_v, w_v, e_v)
                wins_bt = [w for w in wins_bt if w not in gone or any(_loose(w, x) for x in fired)]
                per_event = bool(s_v["event_label"].notna().any()) or bool(t_rows)   # numpy bool -> str under default=str
                rows, when = {k: set(x["fired"]) for k, x in t_rows.items()}, {}
                for sr in s_v.itertuples():
                    if (sr.window_name, int(sr.sim_year)) in covered:   # drawn on the tested storm's row
                        continue
                    key = (int(sr.sim_year), _s(sr.event_label) if per_event else None)
                    rows.setdefault(key, set()).add(sr.window_name)
                    if sim_when(sr) != str(sr.sim_year):   # the day / hour when recorded
                        when.setdefault(key, {})[sr.window_name] = sim_when(sr)
                yrs = [int(x) for x in w_v["analysis_start"].dropna()] + [int(x) for x in w_v["analysis_end"].dropna()]
                y0, y1 = ((min(yrs), max(yrs)) if yrs else
                          (int(s_v["sim_year"].min()), int(s_v["sim_year"].max())) if len(s_v) else
                          (vf_y - 1, vf_y - 1))
                if vf_y:
                    y1 = min(y1, vf_y - 1)
                    y0 = min(y0, y1)
                # the years the version has been in use: real activations only
                vu = pd.to_datetime(str(v.valid_until), errors="coerce") if _s(v.valid_until) else None
                use_end = int(vu.year) if vu is not None and pd.notna(vu) else TODAY.year
                if not per_event:
                    for y in range(y0, y1 + 1):
                        rows.setdefault((y, None), set())
                    if vf_y:
                        for y in range(vf_y, max(vf_y, min(use_end, TODAY.year)) + 1):
                            rows.setdefault((y, None), set())
                backtest = {"windows": wins_bt, "per_event": per_event, "start": y0, "end": y1,
                            "in_use_from": vf_y, "in_use_to": use_end if vu is not None and pd.notna(vu) else None,
                            "n_after": n_after, "after_note": _after_note(n_after, vf_y),
                            "rows": [{"year": k[0], "label": k[1], "fired": sorted(ws),
                                      "when": when.get(k, {}),
                                      **({"tested": True, "na": sorted(t_rows[k]["na"]),
                                          "vals": t_rows[k]["vals"]} if k in t_rows else {})}
                                     for k, ws in sorted(rows.items(), key=lambda kv: (-kv[0][0], str(kv[0][1])))],
                            **({"n_tested": len(t_rows), "units": units} if t_rows else {})}
            # budget breakdown: KB funding_breakdown for this version, else sheet sector budget
            f_v = fb[(fb["country_iso3"] == c) & (fb["hazard"] == h)
                     & (fb["version"] == v.version)]
            # the split is of the pre-arranged money, as on the framework page; an agency's own
            # co-financing lines are listed apart (owner, 2026-11-03: the panel mixed them in with
            # the funds, and its split total then exceeded the envelope)
            co_v = f_v[f_v["kind"] == "cofinancing"] if "kind" in f_v else f_v.iloc[0:0]
            f_v = f_v[f_v["kind"] != "cofinancing"] if "kind" in f_v else f_v
            fund_src = "document"
            if not len(f_v):
                p_v = psb[(psb["country_iso3"] == c) & (psb["hazard"] == h)
                          & (psb["version"] == v.version)]
                f_v = p_v.assign(fund_source="CERF (sheet)", provenance="sheet")
                fund_src = "sheet" if len(p_v) else None
            by_agency = (f_v.dropna(subset=["agency"])
                         .groupby(["agency", "fund_source"], dropna=False)["amount_usd"].sum()
                         .reset_index()) if len(f_v) else pd.DataFrame()
            by_sector = (f_v.dropna(subset=["sector"])
                         .groupby(["sector", "fund_source"], dropna=False)["amount_usd"].sum()
                         .reset_index()) if len(f_v) else pd.DataFrame()
            by_fund = (f_v.groupby("fund_source", dropna=False)["amount_usd"].sum()
                       .reset_index()) if len(f_v) else pd.DataFrame()
            by_pair = (f_v.dropna(subset=["agency", "sector"])
                       .groupby(["agency", "sector"])["amount_usd"].sum()
                       .reset_index()) if len(f_v) else pd.DataFrame()
            scope_raw = fm.get("geographic_scope") or []
            if isinstance(scope_raw, str):
                scope_raw = [scope_raw]
            regional = isinstance(fm.get("country_iso3"), list) and len(fm["country_iso3"]) > 1
            if regional:   # 'GTM: a, b' entries belong to one country each
                scope_raw = [x for x in scope_raw
                             if not re.match(r"^[A-Z]{3}[:/]", str(x)) or str(x).startswith(c)]
            versions.append({
                "v": v.version, "status": _s(v.kb_status), "valid_from": _s(v.valid_from),
                "dev_since": _s(getattr(v, "development_since", None)),
                "valid_until": _s(v.valid_until), "valid_until_source": _s(v.valid_until_source),
                "endorsed_by": _s(v.endorsed_by), "supersedes": _s(v.supersedes),
                "doc_url": _s(v.doc_url), "doc_title": _s(v.doc_title),
                "doc_date": _s(fm.get("framework_doc_date")),
                "prearranged_doc": _num(v.prearranged_usd_doc)
                                   or _num(fm.get("prearranged_funding_usd")),
                "regional": regional,
                "cofin": _num(fm.get("cofinancing_usd")),
                "cofin_sources": fm.get("cofinancing_sources") or [],
                "agencies": fm.get("implementing_agencies") or [],
                "target_people": _num(fm.get("target_people")),
                "all_in": fm.get("all_in", None),
                "rollup": _s(v.window_rollup),
                "n_windows": tf.get("n_windows") if isinstance(tf.get("n_windows"), int) else None,
                "months": months, "months_src": months_src, "months_note": _s(mp.get("note")),
                "basis": _s(tf.get("basis")), "calibration": _s(tf.get("calibration")),
                "indicators": tf.get("indicators") or [],
                "data_sources": fm.get("data_sources") or [],
                "triggers": pg["triggers"] if pg else [],
                "learning": [x for x in (fm.get("learning") or fm.get("lessons_learned") or [])
                             if isinstance(x, dict)],
                "windows": windows, "backtest": backtest,
                **(rpf := _rp_fields(rp_of(fperf, c, h, v.version), rp_of(frep, c, h, v.version))),
                # the overall probability of activation in a year, from the source `rp` is from
                "rp_prob": rp_of(fprob[rpf["rp_src"]], c, h, v.version) if rpf["rp_src"] else None,
                "apy": apy_of.get((c, h, str(v.version))),
                "funding": {
                    "src": fund_src,
                    "agency": [{"agency": _s(x.agency), "fund": _s(x.fund_source) or "unspecified",
                                "usd": float(x.amount_usd)} for x in by_agency.itertuples()],
                    "sector": [{"sector": _s(x.sector), "fund": _s(x.fund_source) or "unspecified",
                                "usd": float(x.amount_usd)} for x in by_sector.itertuples()],
                    "fund": [{"fund": _s(x.fund_source) or "unspecified", "usd": float(x.amount_usd)}
                             for x in by_fund.itertuples()],
                    "pair": [{"agency": _s(x.agency), "sector": _s(x.sector), "usd": float(x.amount_usd)}
                             for x in by_pair.itertuples()],
                    "cofin": [{"from": _s(k), "usd": float(u)} for k, u in
                              (co_v.groupby("fund_source")["amount_usd"].sum().sort_values(ascending=False).items()
                               if len(co_v) else [])],
                },
                "admin_level": fm.get("admin_level") if isinstance(fm.get("admin_level"), int) else None,
                "scope_raw": [str(x) for x in scope_raw],
                "scope_tiers_raw": (pg["tiers"] if pg else []) if not regional else [],
                "scope": None,      # filled by the geo pass
                # no "note": the version's working notes name people and the page never shows them
                "doc_read": bool(pg), "source": _s(v.source),
                # budget sanity: the version's pre-arranged envelope (v_version_funding, all
                # funds) — the sidebar compares the agency x sector split total against it
                "envelope": envelope.get((c, h, v.version)),
                "env_cerf": env_cerf.get((c, h, v.version)),
                "env_funds": env_funds.get((c, h, v.version)) or [],
                # its Country or Regional Fund envelope released by an activation (dashboards.pooled_spent)
                "pool_spent": (c, h, str(v.version)) in (d.get("pool_spent") or set()),
                "analysis_ref": _s(v.analysis_ref), "analysis_url": _analysis_url(_s(v.analysis_ref)),
                "partners": _partner_rows(partners[(partners["country_iso3"] == c)
                                                   & (partners["hazard"] == h)
                                                   & (partners["version"] == v.version)]),
                "partners_from": None,
                "activities": [{"agency": _s(x.agency), "text": _s(x.summary), "sector": _s(x.sector)}
                               for x in fw_act[(fw_act["country_iso3"] == c) & (fw_act["hazard"] == h)
                                               & (fw_act["version"] == v.version)].itertuples()],
                "activities_from": None,
            })
        # partners: a version without its own list borrows the latest version that has one — of
        # the same framework: never across a replaced framework (old_versions: Somalia drought
        # 2026 does not take the 2019 list)
        own_p = [(x, (c, h, str(x["v"])) in old_v) for x in versions if x["partners"]]
        for x in versions:
            x_old = (c, h, str(x["v"])) in old_v
            with_p = [y for y, y_old in own_p if y_old == x_old]
            if not x["partners"] and with_p:
                src = with_p[-1]
                x["partners"], x["partners_from"] = src["partners"], src["v"]
        # activities are NOT borrowed like partners: what an agency does changes between versions (an
        # older version's agencies differ: Bangladesh floods 2020 had no UNICEF), so a version without
        # lines of its own points to the latest version of the same framework that has them
        own_a = [(x["v"], (c, h, str(x["v"])) in old_v) for x in versions if x["activities"]]
        for x in versions:
            x_old = (c, h, str(x["v"])) in old_v
            with_a = [y for y, y_old in own_a if y_old == x_old]
            if not x["activities"] and with_a:
                x["activities_from"] = with_a[-1]

        activations = []
        for a in a_f.itertuples():
            fr = actf[(actf["country_iso3"] == c) & (actf["hazard"] == h)
                      & (actf["event_date"] == a.event_date)
                      & (actf["event_type"] == a.event_type)
                      # _s(): a missing string is NaN under pandas 3, and `nan or ""` is NaN —
                      # ad hoc rows (no window) matched nothing and showed no money
                      & (actf["event_label"].fillna("") == (_s(a.event_label) or ""))
                      & (actf["window_name"].fillna("") == (_s(a.window_name) or ""))]
            u = (aurl[(aurl["country_iso3"] == c) & (aurl["hazard"] == h)
                      & (aurl["version"] == _s(a.version)) & (aurl["event_date"] == a.event_date)
                      & (aurl["window_name"].fillna("") == (_s(a.window_name) or ""))
                      & (aurl["event_label"].fillna("") == (_s(a.event_label) or ""))]
                 if a.event_type == "framework_aa" else aurl.iloc[0:0])
            u = u.iloc[0] if len(u) == 1 else None
            activations.append({
                "date": a.event_date, "exact_date": _s(a.kb_event_date),
                "type": a.event_type, "window": _s(a.window_name), "version": _s(a.version),
                # an activation of an earlier framework that a distinct new one replaced
                # (dashboards.old_versions: Somalia drought 2020, 2021): a RETIRED framework's,
                # counted on the retired layer, never as the current framework's
                "old": (c, h, _s(a.version)) in old_v,
                "people": _num(a.people_targeted),
                "url": _s(u["url"]) if u is not None else None,
                "released": None,     # D249: kept in the open data's shape; `funding` has the amounts
                "full": _flag(u["full_activation"]) if u is not None else None,
                "funding": [{"fund": x.fund_code, "code": _s(x.allocation_code),
                             "usd": _num(x.amount_usd),     # net of any refund (funding_sql)
                             # money sent back after the activation stopped; an amount entered
                             # before OneGMS recorded the allocation (both marked in the panel)
                             **({"refund": _num(x.refund_usd)} if _num(x.refund_usd) else {}),
                             **({"prov": True} if _f(x.provisional) in (True, "True", "true") else {}),
                             "fk": _fund_kind(x.fund_code, _s(x.allocation_code), freg),
                             # its box in the map's fund switch (D201): cerf, cbpf or rhpf
                             "fs": _switch_fund(x.fund_code, _s(x.allocation_code), freg, c),
                             # the allocation's public CERF page (year = allocation year)
                             "cerf_url": (f"https://cerf.un.org/what-we-do/allocation/"
                                          f"{int(x.alloc_year)}/summary/{x.allocation_code}"
                                          if x.fund_code == "cerf" and _s(x.allocation_code)
                                          and pd.notna(x.alloc_year) else None),
                             **_reach_fields(x, reach, reach_row)}
                            for x in fr.itertuples()],
            })

        # the map and the sidebar default to the MOST RECENT version (as the KB map does);
        # the tracking view's in-force version is kept for reference
        for i, x in enumerate(versions):          # inferred: a newer endorsed version exists
            x["superseded"] = (x["status"] == "endorsed"
                               and any(y["status"] == "endorsed" for y in versions[i + 1:]))
            x["fully_triggered"] = fully_triggered(x, activations)
        latest = versions[-1]["v"] if versions else None
        in_force = _s(r.get("current_version"))
        if in_force not in {x["v"] for x in versions}:
            in_force = latest
        sheet_status = _s(r.get("status"))
        disp = _s(r.get("lifecycle"))                 # aa.v_framework_lifecycle — the one rule
        tech = bool(_f(r.get("technical_support")) or False)
        synthetic = bool(_f(r.get("synthetic")) or False)
        # map layers (the page filters; LAYER_ORDER decides the pin style)
        layers = []
        if disp in STATUS_LABEL:
            layers.append("framework")                # active · updating · development
        if disp == "retired" or any(k[:2] == (c, h) for k in old_v):
            layers.append("retired")                  # retired, or hosts a replaced framework
        if n_adhoc.get((c, h)) or pre_ad.get((c, h)):
            # non-framework AA money on the pair: released, or pre-arranged (D223). A record that has
            # ended keeps the pair on the map for the years it counted: the page takes the layer off
            # in a year with neither (applyYear)
            layers.append("adhoc")
        if tech:
            layers.append("tech")                     # OCHA technical support, whatever the lifecycle
        if not layers:
            continue                                  # conversation stage with nothing to show
        general = h == GENERAL and layers == ["tech"] and not versions   # its wording only when it is what D202 says
        if h == GENERAL and not general:
            print(f"::warning::{c} {GENERAL} (no specific hazard) holds technical support only (D202); "
                  f"it is on the layers {', '.join(layers)} with {len(versions)} framework version(s)")
        if disp is None or (disp == "pipeline" and not tech):
            disp = "adhoc" if "adhoc" in layers else "pipeline"
        months_now = (versions[-1]["months"] if versions else [])
        ring = "now" if disp == "active" and TODAY.month in months_now else None   # currently monitored
        n_fw_act = sum(1 for a in activations if a["type"] == "framework_aa" and not a["old"])
        docs = learn[learn["country_iso3"].map(lambda xs: c in _list(xs))
                     & (learn["hazard"].isna() | (learn["hazard"] == h))] if len(learn) else learn
        countries[c]["fws"].append({
            "hazard": h, "status": sheet_status, "status_label": _sheet_status_label(sheet_status),
            "disp": disp, "disp_label": DISP_LABEL.get(disp, disp), "ring": ring, "n_act": n_fw_act,
            "n_act_all": len(activations), "n_adhoc": n_adhoc.get((c, h), 0),
            "adhoc_cerf": adhoc_cerf.get((c, h), []),
            "pre_ad": pre_ad.get((c, h), []),         # pre-arranged outside a framework, not yet released (D223)
            "layers": layers, "layer": next(l for l in LAYER_ORDER if l in layers),
            "tech": tech,
            "general": general,                      # technical support for no specific hazard (D202)
            "hz_label": _haz_label(h),
            "glyph": HAZ_GLYPH.get(h, "other"),
            "latest": latest, "in_force": in_force,
            "page": None if synthetic else f"fw-{c.lower()}-{h}.html",
            "prearranged": _num(r.get("cerf_prearranged_usd")),
            "prearranged_year": _num(r.get("prearranged_year")),
            "pre_now": pre_now.get((c, h)),           # the landing tile's pre-arranged 'now'
            "pre_parts": pre_parts.get((c, h)),       # ... by fund, for the frameworks table
            "apy": (pre_parts.get((c, h)) or {}).get("apy"),   # activations allowed counted in pre_now (>1 only)
            "cofin_y": hist["cof"].get((c, h)) or {},  # co-financing pre-arranged, per year (the Financing page's)
            "covered": _num(r.get("people_covered")),
            "current": latest, "versions": versions, "activations": activations,
            "hist": hist["pair"].get((c, h)) or {},   # the year selector's past-year records
            "learning_docs": [{"id": int(x.id), "title": _s(x.title), "url": _s(x.url),
                               "publisher": _s(x.publisher),
                               "year": int(x.year) if _num(x.year) is not None else None,
                               "type": _s(x.doc_type), "stat": _s(x.key_stat)}
                              for x in docs.itertuples()],
        })
    out = {iso: cd for iso, cd in countries.items() if cd["fws"]}
    for iso, cd in out.items():                   # pre-arranged of no single framework, per year
        if hist["country"].get(iso):
            cd["pre_x"] = hist["country"][iso]
    PRE_SERIES.clear(); PRE_SERIES.update(hist["series"])   # every row of each past year
    # funded sub-grantees (CERF AA allocations) are per country: one list per country
    for iso, cd in out.items():
        s = subg[subg["country_iso3"] == iso] if len(subg) else subg
        groups = {}
        for x in s.itertuples():
            groups.setdefault(_s(x.agency) or "unspecified agency", []).append(
                {"name": _s(x.partner_name), "acronym": _s(x.partner_acronym),
                 "type": _s(x.partner_type), "usd": _num(x.usd)})
        cd["subgrants"] = [{"agency": a, "partners": ps} for a, ps in
                           sorted(groups.items(), key=lambda kv: -sum(p["usd"] or 0 for p in kv[1]))]
    return out


def _reach_fields(x, reach, reach_row):
    """The people-reached fields of one activation funding row. CERF: the allocation's figure
    on the row that carries it (`interim` when summed over projects; `planned`, the people it
    planned to reach, when there is no figure yet — the estimate's stand-in), `shared` on a
    later activation drawing on the same allocation. A Country or Regional Fund allocation
    reports too late to count, so the people it targets stand in (`planned`; owner, 2026-10-28).
    A CERF row whose allocation gives neither figure — none recorded, or no allocation code to look
    it up by (two 2025 non-framework allocations) — counts the people its own record targets: the
    owner's rule, "for allocations awaiting reports, we use the number targeted" (2026-11-02)."""
    if x.fund_code != "cerf":
        return {"planned": _num(x.people_targeted)} if pd.notna(x.people_targeted) else {}
    if _s(getattr(x, "match_method", None)) == "part":
        # D250: only part of the allocation is this activation's, so the allocation's people are
        # not; the people its own record targets stand in, as for an allocation awaiting a report
        return {"reached": None, "planned": _num(x.people_targeted) or None, "part": True}
    code = _s(x.allocation_code)
    if code and reach_row.get(code) != x.Index:
        return {"reached": None, "shared": True}
    n, interim, planned = reach.get(code, (None, False, None))
    if n is None and not planned and pd.notna(x.people_targeted):
        planned = _num(x.people_targeted) or None
    return ({"reached": n, "interim": True} if interim else {"reached": n} if n is not None
            else {"reached": None, "planned": planned} if planned else {"reached": None})


def _expired(valid_until):
    if not valid_until:
        return False
    m = re.match(r"(\d{4})(?:-(\d{1,2}))?", str(valid_until))
    if not m:
        return False
    mo = int(m.group(2)) if m.group(2) and 1 <= int(m.group(2)) <= 12 else 12
    return (int(m.group(1)), mo) < (TODAY.year, TODAY.month)


def fully_triggered(v, activations):
    """Did this version fire in full? Same rule as aa.v_framework_lifecycle (which decides
    the framework status): from the windows' curated trigger state (aa.window_status) — any
    window for an all-in / exclusive framework, every window for independent ones; a version
    with no windows registered falls back to its activations (any not marked partial)."""
    wins = v["windows"]
    if not wins:
        return any(a["version"] == v["v"] and a["type"] == "framework_aa"
                   and a["full"] is not False for a in activations)
    fired = [w["triggered"] is True for w in wins]
    any_mode = v["rollup"] == "exclusive" or any(w["all_in"] is True for w in wins)
    return any(fired) if any_mode else all(fired)


def geo_pass(countries, bboxes):
    """Match every version's scope to CODAB and write one geometry file per country."""
    for iso, cd in countries.items():
        levels = [v["admin_level"] for f in cd["fws"] for v in f["versions"]
                  if v["admin_level"]]
        has_scope = any(v["scope_raw"] for f in cd["fws"] for v in f["versions"])
        deeper = any("(" in x for f in cd["fws"] for v in f["versions"] for x in v["scope_raw"])
        max_level = (min(max(levels) if levels else 1, 3) + (1 if deeper else 0)) if has_scope else 1
        max_level = min(max_level, 3)
        try:
            m = Matcher(iso, max_level)
            adm0 = load_codab(iso, 0)
            adm0 = None if adm0 is False else adm0
        except Exception as ex:  # noqa: BLE001 — a missing CODAB must not break the build
            print(f"  ! CODAB unavailable for {iso}: {ex}")
            m, adm0 = None, None
        for f in cd["fws"]:
            for v in f["versions"]:
                if m is None:
                    v["scope"] = {"pcodes": [], "unmatched": v["scope_raw"], "national": False}
                    continue
                pcodes, unmatched, national = m.match(v["scope_raw"], v["admin_level"], cd["name"])
                if not v["scope_raw"] and v["admin_level"] == 0:
                    national = True
                tiers = []
                for t in v.get("scope_tiers_raw") or []:
                    if t["rest"]:   # whole: the whole country, the areas named above included (D190)
                        tiers.append({"label": t["label"], "pcodes": [], "rest": True,
                                      **({"whole": True} if t.get("whole") else {})})
                        national = True
                    else:
                        pc, um, _ = m.match(t["items"], v["admin_level"], cd["name"])
                        tiers.append({"label": t["label"], "pcodes": pc, "rest": False})
                        unmatched += um
                if tiers:
                    pcodes = sorted({pc for t in tiers for pc in t["pcodes"]})
                    unmatched = sorted(set(unmatched))
                v["scope"] = {"pcodes": pcodes, "unmatched": unmatched, "national": national,
                              "tiers": tiers}
                if unmatched:
                    print(f"  ? {iso} {f['hazard']} {v['v']}: unmatched scope {unmatched}")
        for f in cd["fws"]:
            prev = None
            for v in f["versions"]:
                sc = v["scope"]
                if not sc["pcodes"] and not sc["national"] and prev is not None:
                    v["scope"] = dict(prev, inherited_from=prev["from"])
                elif sc["pcodes"] or sc["national"]:
                    prev = dict(sc, **{"from": v["v"]})
                elif not sc["pcodes"]:
                    # zone unknown or not mappable (a zone south of 17°N, communes without
                    # names…): show the whole country rather than nothing, and say so
                    v["scope"] = dict(sc, national=True, approx=True)
        if m is not None:
            cd["area_names"] = {pc: rec["name"] for pc, rec in m.used.items()}
            b = write_country_geo(iso, m, adm0)
            if b is not None:
                bboxes[iso] = [float(x) for x in b]
        cd["bbox"] = bboxes.get(iso)
        cd["has_geo"] = m is not None


def _flow_acts(f, layers, year=None):
    """The activation records a pair contributes to the flow tiles (activations, money released,
    people reached) — mirrors flowActs() in LANDING_JS: those of `year` (None: all years, to
    today), its framework activations while its own framework layer is on, its non-framework
    allocations while the non-framework layer is on, and the activations of a framework since
    retired — a retired pair's, or those of an earlier framework a pair replaced (`old`) — while
    the retired layer is on (owner, 2026-11-03: the tiles "can follow the box ticking on and off
    now"; all years ticks it on, D185, amending D150 for the map). A current pair that hosts a
    replaced framework is on both layers: its own activations stay current. A pair whose
    activations count is always listed in the frameworks table, so the tiles are its totals.
    `year` is today's or None here (a past year is reconstructed in JS, where `old` is false)."""
    own = next((k for k in ("framework", "retired") if k in f["layers"]), None)
    return [a for a in f["activations"]
            if (year is None or str(a["date"])[:4] == str(year))
            and ("adhoc" in layers if a["type"] == "adhoc_aa"
                 else "retired" in layers if (a["old"] or own == "retired") else own in layers)]


# headline tile icons (24x24 strokes; coloured by CSS)
# the tiles' notes, in the owner's words (2026-11-02: "hover text simplifications"); the page's
# script (updateTiles, countryTiles) has the same sentences, translated by tr8
PRE_NOTE = ("Total funding recorded for the frameworks shown, including those being updated or developed. "
            "This is funding arranged ahead of possible activations, rather than funding already released.")
COF_NOTE = ("Additional funding pre-arranged for the frameworks outside OCHA-managed pooled funds "
            "(CERF and country-based and regional pooled funds).")
COF_MISSING = "A missing figure does not necessarily mean that no co-financing exists."
COV_NOTE = ("The combined number of people the current frameworks plan to assist if activated. "
            "This describes planned coverage, rather than people already reached.")
ACT_PROV = ("If not yet recorded in OCHA's grant management system, the number includes the estimated "
            "released funding from recent activations.")
ACT_REFUND = "The total deducts funding returned, if applicable."
# people reached or targeted (owner, 2026-11-02). Only CERF reports people reached; the Country
# and Regional Fund allocations always count with the people they target (_reach_fields): the
# owner's "results ... from CERF and country/regional based funds" is said as it is
REACH_NOTE = ("This estimate combines reported results with planned reach from activated anticipatory action "
              "frameworks only. Where results are available from CERF, we count people reported reached "
              "(results from country/regional based funds are not available yet). For allocations awaiting "
              "reports, we use the number targeted for assistance. Allocations without either figure are "
              "excluded, as are allocations outside AA frameworks. The estimate will change as reports "
              "become available.")

# the icon beside each key figure: OCHA's Humanitarian Icons (D262), in UN blue
TILE_ICONS = {"doc": "Document", "money": "Financing", "people": "People-covered", "reach": "People-reached",
              "bolt": "Cash-transfer", "cofin": "Partnership"}


def cof_of(f, year=None):
    """A framework's co-financing pre-arranged for `year` (None: now) — fwRows' cofin in the page."""
    return (f.get("cofin_y") or {}).get(str(year or TODAY.year))


def pre_ad_rows(countries, layers, year=None):
    """[(iso3, record)]: the money pre-arranged outside a framework and not yet released (D223;
    a pair's `pre_ad`) that counts for `year` (None: today) while the non-framework layer is on —
    preAdRows() in LANDING_JS; the year rule is dashboards.adhoc_pre_in_year."""
    from dashboards import adhoc_pre_in_year
    if "adhoc" not in layers:
        return []
    return [(iso, x) for iso, cd in countries.items() for f in cd["fws"] for x in (f.get("pre_ad") or [])
            if adhoc_pre_in_year(x["date"], x.get("until"), year or TODAY.year, TODAY)]


def tile_figures(countries, layers, year=None):
    """Headline figures for a set of enabled layers — mirrors updateTiles() in LANDING_JS.
    A pair is shown when any of its layers is enabled; the stock figures (count, pre-arranged
    now, people covered now) count pairs shown ON the framework layer; the flow figures
    (activations, released, people reached) count _flow_acts(): to date, or of `year` — the
    current year only: the stock figures are today's (a past year is reconstructed in JS).
    The flows are taken over every pair: a retired framework's releases count while the retired
    layer is on (_flow_acts)."""
    shown = [f for cd in countries.values() for f in cd["fws"] if set(f["layers"]) & set(layers)]
    fw = [f for f in shown if "framework" in layers and "framework" in f["layers"]]
    acts = [a for cd in countries.values() for f in cd["fws"] for a in _flow_acts(f, layers, year)]
    rows = [x for a in acts for x in a["funding"]]
    # people reached: CERF allocations only, each counted once (see _reach_fields); where CERF
    # has no figure yet, the allocation's planned people stand in (the estimate)
    cerf = [x for x in rows if x["fund"] == "cerf" and not x.get("shared")]
    tgt = [x for x in cerf if x.get("reached") is None and x.get("planned")]
    # Country and Regional Fund allocations: the people they target (owner, 2026-10-28), each
    # allocation once
    seen, pool = set(), []
    for x in rows:
        if x["fund"] != "cerf" and not (x["code"] and x["code"] in seen):
            seen.add(x["code"]); pool.append(x)
    ptgt = [x for x in pool if x.get("planned")]
    # pre-arranged outside a framework, not yet released (D223): counted with pre-arranged money
    # while the non-framework layer is on (preAdRows() in LANDING_JS); a stock, as at `year`
    pad = pre_ad_rows(countries, layers, year)
    part = lambda k: (sum(((f["pre_parts"] or {}).get(k) or 0) for f in fw)
                      + sum(x["usd"] or 0 for _, x in pad
                            if (x.get("fs") in ("cbpf", "rhpf") if k == "pooled" else x.get("fs") == k)))
    return {"n_fw": len(fw),
            # the countries those frameworks are in (owner, 2026-11-02: "29 frameworks in XX countries")
            "n_ctry": sum(1 for cd in countries.values() if any(id(f) in {id(g) for g in fw} for f in cd["fws"])),
            "n_active": sum(1 for f in fw if f["disp"] == "active"),
            "n_upd": sum(1 for f in fw if f["disp"] == "updating"),
            "n_dev": sum(1 for f in fw if f["disp"] == "development"),
            "pre": sum(f["pre_now"] or 0 for f in fw) + sum(x["usd"] or 0 for _, x in pad),
            # ... the part of it outside a framework (D223), and the countries it is in
            "pre_ad": sum(x["usd"] or 0 for _, x in pad), "n_pre_ad": len(pad),
            "n_pre_ad_ctry": len({iso for iso, _ in pad}),
            "covered": sum(f["covered"] or 0 for f in fw),
            "n_cov": sum(1 for f in fw if f["covered"]),
            "n_act": len(acts),
            "released": sum(x["usd"] or 0 for x in rows),
            "released_cerf": sum(x["usd"] or 0 for x in rows if x["fund"] == "cerf"),
            # ... the pooled part by the fund switch's boxes (D201): country-based, regional
            "released_cbpf": sum(x["usd"] or 0 for x in rows if x.get("fs") == "cbpf"),
            "released_rhpf": sum(x["usd"] or 0 for x in rows if x.get("fs") == "rhpf"),
            "reached": sum(x.get("reached") or 0 for x in cerf),
            "n_rep": sum(1 for x in cerf if x.get("reached") is not None),
            "n_interim": sum(1 for x in cerf if x.get("reached") is not None and x.get("interim")),
            "targeted": sum(x["planned"] for x in tgt), "n_tgt": len(tgt),
            "n_cerf": len(cerf),
            "ptargeted": sum(x["planned"] for x in ptgt), "n_ptgt": len(ptgt), "n_pool": len(pool),
            "n_nousd": sum(1 for a in acts if not any(x["usd"] or x.get("shared") for x in a["funding"])),
            # refunded after an activation stopped (already off usd); entered before OneGMS has it
            "refund": sum(x.get("refund") or 0 for x in rows),
            "prov": sum(x["usd"] or 0 for x in rows if x.get("prov")),
            "pre_cerf": part("cerf"), "pre_pooled": part("pooled"), "pre_all": part("all"),
            "pre_cbpf": part("cbpf"), "pre_rhpf": part("rhpf"),   # pre_pooled split (D201)
            # co-financing pre-arranged for the year (the current year: now), the table's column
            "cofin": sum(cof_of(f, year) or 0 for f in fw), "n_cofin": sum(1 for f in fw if cof_of(f, year) is not None),
            # frameworks whose pre-arranged money counts N activations (apy: assemble)
            "apy": [(f["apy"], cd["name"], f["hazard"], f["hz_label"]) for cd in countries.values()
                    for f in cd["fws"] if id(f) in {id(g) for g in fw} and (f.get("apy") or 0) > 1]}


def _money(v):
    """money() in LANDING_JS: $12M, $4.5M, $800k."""
    return (f"${_tofixed(v / 1e6, 0 if v >= 1e7 else 1)}M" if v >= 1e6
            else f"${_jsround(v / 1e3)}k" if v >= 1e3 else f"${_jsround(v)}")


def _tile_money(v):
    """tileMoney() in LANDING_JS: whole millions, but $3.3M under $10M (a single fund's total, D201)."""
    return _money(v) if 0 < v < 1e7 else f"${_jsround(v / 1e6)}M"


def _jsround(x):
    """Math.round(): halves up (Python's round() goes to the even neighbour)."""
    return math.floor(x + 0.5)


def _tofixed(x, nd):
    """Number.prototype.toFixed(): half up on the double's exact value ($12.5M -> $13M, as
    the page repaints it; Python's format rounds that tie to the even neighbour)."""
    return f"{Decimal(x).quantize(Decimal(1).scaleb(-nd), ROUND_HALF_UP):.{nd}f}"


def _people(v):
    """people() in LANDING_JS: 1.2M, 450k."""
    return f"{_tofixed(v / 1e6, 1)}M" if v >= 1e6 else f"{_jsround(v / 1e3)}k" if v >= 1e3 else str(_jsround(v))


# ---------------------------------------------------------------- page
def withheld_on_open_map(e):
    """{(iso3, hazard): {(as_of, people)}}: the people-covered figures the open map does not
    show — those taken from a framework document that is not published (no file of that
    version is public, or none is registered). The owner's rule: an unpublished document's
    figures stay off anything public; the development site, behind its password, shows them
    (2026-11-01, when the map was opened). Registering the published document
    (register_documents.py) brings the figure back."""
    # no fallback: if this cannot be read, the open map is not built (the build stops and the
    # site stays as it was), rather than built with nothing withheld
    try:
        w = pd.read_sql("""SELECT p.country_iso3, p.hazard, p.as_of, p.people_covered FROM aa.people_covered p
                           WHERE p.source = 'framework-doc' AND p.people_covered IS NOT NULL
                             AND NOT EXISTS (SELECT 1 FROM aa.version_document vd
                                             JOIN aa.framework_document f ON f.sha256 = vd.sha256
                                             WHERE vd.country_iso3 = p.country_iso3 AND vd.hazard = p.hazard
                                               AND vd.version = p.version AND f.is_public)""", e)
    except Exception as ex:  # noqa: BLE001
        raise SystemExit(f"FATAL: cannot tell which people-covered figures the open map must leave out: {ex}")
    out = {}
    for x in w.itertuples():
        out.setdefault((x.country_iso3, x.hazard), set()).add((str(x.as_of)[:10], int(x.people_covered)))
    return out


def open_map_countries(countries, withheld):
    """The map's data for the open site: a copy without the withheld figures (the framework's
    people covered now, the year selector's past figures, and a version's people targeted when
    it is the same figure: the document reader writes one from the other). The development
    map, and the cross-page figure check, keep them. Technical support for no specific hazard
    (D202) is left out too, until the owner puts it on the open map (GENERAL_ON_OPEN)."""
    out = copy.deepcopy(countries)
    OPEN_LEFT_OUT["pages"].clear()
    OPEN_LEFT_OUT["geo"].clear()
    if not GENERAL_ON_OPEN:
        gen = sorted(iso for iso, cd in out.items() if any(f.get("hazard") == GENERAL for f in cd.get("fws", [])))
        for iso in gen:
            OPEN_LEFT_OUT["pages"].update(f["page"] for f in out[iso]["fws"] if f.get("hazard") == GENERAL and f.get("page"))
            out[iso]["fws"] = [f for f in out[iso]["fws"] if f.get("hazard") != GENERAL]
            if not out[iso]["fws"]:
                del out[iso]
                OPEN_LEFT_OUT["geo"].add(f"adm-{iso}.json")
        for cd in out.values():       # and its flag: the open data stays as it was (the field
            for f in cd.get("fws", []):   # gets its line in open_map_fields when it goes public)
                f.pop("general", None)
        print(f"  open map: technical support for no specific hazard left out (D202): {', '.join(gen) or 'none'}")
    n = 0
    for iso, cd in out.items():
        for f in cd.get("fws", []):
            gone = withheld.get((iso, f.get("hazard")))
            if not gone:
                continue
            if f.get("covered") is not None and int(f["covered"]) in {v for _, v in gone}:
                f["covered"] = None
                n += 1
            for v in f.get("versions") or []:
                if v.get("target_people") is not None and int(v["target_people"]) in {x for _, x in gone}:
                    v["target_people"] = None
                    n += 1
            h = f.get("hist") or {}
            if h.get("cov"):
                keep = [c for c in h["cov"] if (str(c[0])[:10], int(c[1])) not in gone]
                n += len(h["cov"]) - len(keep)
                h["cov"] = keep
    print(f"  open map: {n} people-covered figure(s) from unpublished documents left out "
          f"({', '.join(sorted(f'{i} {h}' for i, h in withheld)) or 'none'})")
    return out


def build_landing(page, d, e):
    from dashboards import regional_fund_labels
    cur = d["current"]
    names = dict(zip(cur["country_iso3"], cur["country_name"]))
    countries = d.get("_map") or assemble(d, e)   # assembled once per build (dashboards.build_all)
    import figure_check
    figure_check.KEY["map"] = countries      # the cross-page figure check (build_site)
    svg, bboxes, wdata = world_data(set(countries), names)
    for iso, cd in countries.items():
        if not cd.get("name"):                        # non-framework-only country: the UN Clear Map's name
            cd["name"] = (wdata.get(iso) or {}).get("n") or iso
        cd["lbbox"] = bboxes.get(iso)                 # the country's box (world file, largest polygon): its dot and the phone overview
        cd["centroid"] = CENTROID.get(iso) or (
            [(cd["lbbox"][1] + cd["lbbox"][3]) / 2, (cd["lbbox"][0] + cd["lbbox"][2]) / 2]
            if cd["lbbox"] else None)
        cd["dir"] = DIRECTIONS.get(iso, (0.7, -0.7))
    geo_pass(countries, bboxes)
    # the open site's copy of the map's data: without the figures it may not show
    withheld = withheld_on_open_map(e)
    open_countries = open_map_countries(countries, withheld)

    # headline tiles follow the map: the same rule as the page's updateTiles() (JS), here
    # for the default layer set AND the default year so the static HTML matches what the page
    # first shows. The map opens on the current year (team meeting, 9 Oct 2026): stock figures
    # as of today, activations / released / reached of this year.
    # Status from aa.v_framework_lifecycle; pre-arranged = the latest version's envelope of
    # every framework shown (development ones included — they just have no envelope yet)
    Y = TODAY.year
    t = tile_figures(countries, {"framework"}, Y)
    n_shown = t["n_fw"]
    # the flow tiles name what the layers switched off would add (updateTiles: notShown): the
    # non-framework allocations, then the activations of frameworks since retired (_flow_acts;
    # none in the current year so far, but the page's rule is mirrored)
    ad = tile_figures(countries, {"adhoc"}, Y)
    rt = tile_figures(countries, {"retired"}, Y)

    def not_shown(*xs):
        xs = [x for x in xs if x]
        return f"Not shown: {', '.join(xs)}." if xs else ""

    def est(g):   # people reached, with the targeted stand-ins: '~' marks an estimate
        return ("~" if g["n_tgt"] or g["n_ptgt"] else "") + _people(g["reached"] + g["targeted"] + g["ptargeted"])
    def usd(g):   # ' ($17M)' after a count of activations the layers switched off would add
        return f" ({_money(g['released'])})" if g["released"] >= 5e4 else ""
    ns_act = not_shown(ad["n_act"] and f"{ad['n_act']} non-framework allocation{'s' if ad['n_act'] > 1 else ''}{usd(ad)}",
                       rt["n_act"] and f"{rt['n_act']} on retired frameworks{usd(rt)}")
    ns_reach = not_shown((ad["n_rep"] or ad["n_tgt"] or ad["n_ptgt"]) and f"non-framework allocations {est(ad)}",
                         (rt["n_rep"] or rt["n_tgt"] or rt["n_ptgt"]) and f"retired frameworks {est(rt)}")

    # pre-arranged outside a framework, not yet released (D223): the non-framework layer adds it
    ns_pre = not_shown(ad["pre_ad"] and f"{_money(ad['pre_ad'])} pre-arranged outside a framework, not yet released")

    def funds(cerf, cbpf, rhpf, other=0):   # fundBullets() in LANDING_JS (every fund ticked)
        return [x for x in (cerf >= 5e4 and f"CERF {_money(cerf)}", cbpf >= 5e4 and f"CBPF {_money(cbpf)}",
                            rhpf >= 5e4 and f"RHPF {_money(rhpf)}",
                            other >= 5e4 and f"not split by fund {_money(other)}") if x]
    def apy_notes(xs):   # apyTileNotes() in LANDING_JS: one line per number of activations allowed
        by = {}
        for n, name, hz, hz_label in xs:
            by.setdefault(n, []).append((name, hz, hz_label))
        out = []
        for n, v in sorted(by.items()):
            if len(v) == 1:
                out.append(f"For the {v[0][0]} {v[0][2].lower()} framework, the total allows for "
                           f"{'two' if n == 2 else n} activations before the framework must be endorsed again, "
                           "each with its own CERF envelope.")
                continue
            storm = all(hz == "storm" for _, hz, _ in v)
            who = ", ".join(name if storm else f"{name} {hz_label.lower()}" for name, _, hz_label in v)
            out.append(f"For some {'tropical cyclone ' if storm else ''}frameworks ({who}), the total allows for "
                       f"{'two' if n == 2 else n} activations before the framework must be endorsed again, "
                       "each with its own CERF envelope.")
        return out

    def act_sentence(usd, n):   # actSentence() in LANDING_JS
        return f"<b>{_money(usd)}</b> released in <b>{n}</b> activation{'' if n == 1 else 's'}" if n else "0"
    n_cerf, n_rep, n_tgt = t["n_cerf"], t["n_rep"], t["n_tgt"]
    n_pool, n_ptgt = t["n_pool"], t["n_ptgt"]
    reach_note = " ".join(x for x in (REACH_NOTE, ns_reach) if x) if n_cerf or n_pool else ns_reach
    # each tile opens with an icon and its name in large type (2026-10-27 review comments)
    def tile_key(icon, name):
        return f"<div class='k'>{ocha_icons.svg(TILE_ICONS[icon])}<span>{T(name)}</span></div>"

    # a tile: its figure, a short lead line, bullet lines, and its notes in a popover shown on
    # hover, focus or tap (owner's review, 2026-10-27: captions short, caveats on hover) — the
    # same markup updateTiles() writes (its set()); the script rewrites it in the reader's language
    def tile(id_, icon, name, value, lead, bul=(), note="", sub="", mark=False, vs=False):
        ul = f"<ul class='tb'>{''.join(f'<li>{html_escape(x)}</li>' for x in bul)}</ul>" if bul else ""
        sub = f"<div class='tsub'>{html_escape(sub)}</div>" if sub else ""
        attrs = f" tabindex='0' aria-describedby='{id_}-n'" if note else ""
        mark = "<span class='tmark'>*</span>" if mark else ""
        return (f"<div class='tile{' hasnote' if note else ''}' id='{id_}'{attrs}>{tile_key(icon, name)}"
                f"<div class='v{' vs' if vs else ''}'>{value}</div><div class='l'>{html_escape(lead)}{mark}{sub}{ul}</div>"
                f"<div class='tnote' id='{id_}-n' role='tooltip'>{html_escape(note)}</div></div>")
    def fw_lead(n):     # the t-fw set() in LANDING_JS
        return (f"frameworks in {n} countries on the map today" if n != 1
                else "frameworks in 1 country on the map today")

    def cov_tile(t):
        """The people-covered tile: the open map's leaves out what it withholds."""
        return tile("t-cov", "people", "People covered", _tofixed(t["covered"] / 1e6, 1) + "M" if t["n_fw"] else "—",
                    "people covered now by the frameworks shown" if t["n_fw"] else "people covered now: no framework shown",
                    note=f"{COV_NOTE} Coverage figures are available for {t['n_cov']} of the {t['n_fw']} frameworks shown."
                    if t["n_fw"] else "")
    t_open = tile_figures(open_countries, {"framework"}, Y)
    OPEN_MAP.clear()
    OPEN_MAP.update(countries=open_countries, withheld=withheld, year=Y, tiles=t_open,
                    adhoc=tile_figures(open_countries, {"adhoc"}, Y))
    tiles = "".join((
        tile("t-fw", "doc", "Frameworks", t["n_fw"], fw_lead(t["n_ctry"]),
             [f"{t['n_active']} active", f"{t['n_upd']} being updated", f"{t['n_dev']} in development"]),
        tile("t-pre", "money", "Pre-arranged", _tile_money(t["pre"]), "pre-arranged now",
             funds(t["pre_cerf"], t["pre_cbpf"], t["pre_rhpf"], t["pre_all"]),
             " ".join([PRE_NOTE] + apy_notes(t["apy"]) + ([ns_pre] if ns_pre else [])) if t["n_fw"] else ns_pre),
        # co-financing beside pre-arranged (owner, 2026-10-30)
        tile("t-cof", "cofin", "Co-financing", _tile_money(t["cofin"]) if t["n_cofin"] else "—",
             "co-financing pre-arranged now",
             note=" ".join((COF_NOTE, f"This is additional to the {_tile_money(t['pre'])} pre-arranged.",
                            f"Co-financing is recorded for {t['n_cofin']} of the {t['n_fw']} frameworks shown.", COF_MISSING))
             if t["n_fw"] else ""),
        "<!--AA_TCOV-->",   # people covered: one per site (cov_tile)
        # activations and the money they released, in one tile (owner, 2026-10-27)
        tile("t-act", "bolt", "Activations", act_sentence(t["released"], t["n_act"]),
             f"framework activations in {Y}" if t["n_act"] else f"no activation in {Y} on the layers shown",
             funds(t["released_cerf"], t["released_cbpf"], t["released_rhpf"]) if t["n_act"] else [],
             " ".join(x for x in (t["n_act"] and f"Funding released following the activation of anticipatory action in {Y}.",
                                  t["prov"] and ACT_PROV, t["refund"] and ACT_REFUND,
                                  t["n_nousd"] and f"{t['n_nousd']} of the {t['n_act']} have no amount recorded.", ns_act) if x),
             vs=bool(t["n_act"])),
        tile("t-reach", "reach", "Reached or targeted by activations", est(t) if n_rep or n_tgt or n_ptgt else "—",
             f"people reached or targeted: no allocation in {Y} on the layers shown" if not n_cerf and not n_pool
             else f"people reached or targeted with the {Y} releases — estimate" if n_tgt or n_ptgt
             else f"people reached with the {Y} releases — CERF allocations" if n_rep
             else f"people reached with the {Y} releases: no report yet for the CERF allocation" if n_cerf == 1
             else f"people reached with the {Y} releases: no report yet for the {n_cerf} CERF allocations",
             note=reach_note)))
    # the tiles' notes as the open map shows them first (the open layer quotes them: llm_layer)
    OPEN_MAP["notes"] = {m.group(1): html_unescape(re.sub(r"<[^>]+>", "", m.group(2))).strip()
                         for m in re.finditer(r"<div class='tnote' id='(t-[\w-]+?)-n' role='tooltip'>(.*?)</div>",
                                              tiles.replace("<!--AA_TCOV-->", cov_tile(t_open), 1), re.S)}

    # What's new sits beside the definition box (owner, 2026-10-30); build_site puts the box at
    # the placeholder
    news_js = json.dumps(announcements()).replace("</", "<\\/")   # the box's announcements (D246)
    body = f"""
<div class='toprow'><!--POLICY-->
 <section class='tile news' id='news' {ATTR("aria-label", "What's new in the last 30 days")}>
  <div class='k'><span>{T("What's new")}</span><span class='news-w'>· {T("last 30 days")}</span></div>
  <ul class='news-l' id='newsl'></ul>
 </section>
</div>
<div class='hero'>
 <div class='yearbar' id='yearbar' role='group' {ATTR("aria-label", "Year shown on the map")}><span class='yl'>{T("Year")}</span>
  {"".join(
      f"<button type='button' data-y='{y}'{' class=' + chr(39) + 'on' + chr(39) if y == Y else ''} aria-pressed='{str(y == Y).lower()}'>{y}{' ' + T('(today)') if y == Y else ''}</button>"
      for y in range(TODAY.year, YEAR_FIRST - 1, -1))}
  <button type='button' data-y='' aria-pressed='false'>{T("All years, to today")}</button>
  <!-- beside the years, its room kept while hidden: showing it moves nothing (owner, 2026-10-30) -->
  <span class='yearnote off' id='yearnote' aria-hidden='true'>{T("Not based on live data")}<span class='info down' id='yearnote-i' role='note' {ATTR("aria-label", "A past year is not based on live data. It is reconstructed from the framework records (version dates and status history): a framework counts for a year if a version was valid at any time during it, and one whose validity ended during the year still counts as active for that year. Where a year has no reported pre-arranged figure, the envelope of the version valid during the year is used. Past years will be replaced by the official year-end figures once those are loaded.")}>i</span></span>
  <!-- what the tiles count, only while it is not the whole portfolio (a country open, the fund switch) -->
 </div>
 <div class='tiles gtiles' id='gtiles'>
  {tiles}
 </div>
</div>
<div class='maprow' id='maprow'>
 <div class='mapbox' id='mapbox'>
  <button id='back' class='backbtn' hidden>{T("← world")}</button>
  <div id='tip' class='tip' hidden></div>
  {svg}
  <div id='mapov' class='mapov'></div>
  <div id='lpane' class='labelpane'><svg id='leaders' class='leadersvg'></svg></div>
  <div class='maplegend' id='legend'></div>
 </div>
 <div class='side' id='side'>
  <div class='muted' style='padding:20px 6px'>{T("Select a country or a pin to see its frameworks — status, funding, monitoring window, triggers, versions and activations.")}</div>
 </div>
</div>
{map_notes()}
<details class='maphelp'><summary>{T("Reading the map and keyboard use")}</summary>
<p>{TB("Published triggers, windows, pre-arranged financing and activations across the AA portfolio — CERF, country-based and regional pooled funds. Pin colour = framework status, inferred from the most recent version; each red dot = one past activation; a red ring = activated in the last 30 days; an amber ring = in its monitoring season this month. <b>Click a country or a pin</b> to zoom in and see the areas each framework covers; the <b>layer toggles</b> and the <b>fund switch</b> (CERF, CBPF, RHPF) in the map legend choose what is drawn, and the figures above follow them.")}
 {TB("<b>Keyboard.</b> Tab to a country name or a pin, Enter opens it, Escape goes back to the world; the table under the map lists the same frameworks. A dashed pin border = in development, a two-tone pin = being updated. <a href='accessibility.html'>Accessibility statement</a>.")}</p></details>
<section class='fwt' id='fwt'>
 <div class='fwt-head'><h2>{T("Frameworks and allocations on the map")}</h2>
  {T("Download CSV").join(("<button type='button' class='dl' onclick='fwCSV()'>", "</button>"))}</div>
 <p class='fwt-cap' id='fwtcap'></p>
 <div class='fwt-scroll'><table class='fwtab' id='fwtab'></table></div>
 <p class='fwt-note' id='fwtfoot' hidden></p>
 <p class='fwt-note'>{TB("<b>Overall return period</b>: how often the framework's latest version would activate (any of its trigger windows, in a year), as the framework states it where it does, otherwise from its historical simulation. <b>Pre-arranged (OCHA-managed funds)</b>: for each framework, the envelope of its most recent version that has one, from CERF and the Country and Regional Funds; a framework being updated keeps its last envelope, and one in development shows the envelope recorded for it so far. <b>Co-financing</b>: money from outside the OCHA-managed funds pre-arranged for the framework, as reported for the year (the Financing page's figure). <b>Activations</b> and <b>released from OCHA</b> count the activations of the rows listed. Non-framework allocations and retired frameworks are listed while their layer is on in the map legend; with the non-framework layer on, pre-arranged money also counts what a fund has pre-arranged outside a framework and not yet released; <b>All years, to today</b> switches retired frameworks on. Released money is split by fund as pre-arranged money is, and is net of money refunded after an activation was stopped; a CERF amount that OneGMS has not recorded yet is provisional. Click a country to open it on the map; click a column heading to sort.")}</p>
</section>
<!-- 2026-10-02 meeting: the internal links that sat here (dashboards, explorer, data entry,
     data & schema review) were easy to miss below the map; they all live in the Internal menu -->
<script>window.L = /*AA_L*/null;
window.FUNDLAB = {json.dumps(regional_fund_labels())}; window.NEWS = {news_js};
window.HAZ = {json.dumps(HAZ_COLOR)}; window.COLOR = {json.dumps(STATUS_COLOR)};
window.DISPLABEL = {json.dumps(DISP_LABEL)}; window.GLYPH = {json.dumps(HAZARD_SVG)};
window.LAYER_ORDER = {json.dumps(list(LAYER_ORDER))}; window.LAYER_COLOR = {json.dumps(LAYER_COLOR)};
window.LAYER_LABEL = {json.dumps(LAYER_LABEL)}; window.TRIGGER_VALIDATION_URL = {json.dumps(TRIGGER_VALIDATION_URL)};
window.WORLD = /*AA_W*/null; window.WLINES = {json.dumps(world_lines(), separators=(",", ":"))}; window.WSIDES = {json.dumps(world_line_sides(), separators=(",", ":"))};
window.VB = {{w:{VB_W:.2f}, h:{VB_H:.2f}}}; window.EEBOX = {json.dumps([round(x, 6) for x in EE_BBOX])};
window.EE = {{lam0:{EE_LAM0}, smax:{S_MAX_DEG}}};
window.CURMONTH = {json.dumps(TODAY.strftime("%B %Y"))};
window.YEARS = {json.dumps({"first": YEAR_FIRST, "now": TODAY.year, "today": TODAY.isoformat(),
                            "series": {y: round(v) for y, v in PRE_SERIES.items()}})};</script>
<script src="sankey.js"></script>
<script>{LANDING_JS}</script>
<style>{LANDING_CSS}</style>"""
    # the countries' names in every language (an ad hoc-only country has the map's name)
    i18n.register_countries((iso, cd.get("name")) for iso, cd in countries.items())
    i18n.register_countries((iso, w.get("n")) for iso, w in wdata.items())
    # the open site's map: the same page without the figures it may not show
    if body.count("/*AA_L*/null") != 1 or body.count("<!--AA_TCOV-->") != 1 or body.count("/*AA_W*/null") != 1:
        raise SystemExit("FATAL: the map's data, world or people-covered placeholder is not in its page exactly once")
    # the world base: a country is shaded ('on') when the map has pins for it; the open copy
    # shades only the countries its own data keeps (D202 leaves some out)
    w_open = {iso: ({**w, "on": False} if w["on"] and iso not in open_countries else w) for iso, w in wdata.items()}
    w_json = lambda w: json.dumps(w, separators=(",", ":"))      # noqa: E731
    # the open map's "Download CSV" is a link to the open layer's table, so a program reading the
    # page finds a file behind it (owner, 2026-11-03); a click still downloads the table as the map
    # shows it (fwCSV: the year and layers chosen). The development map keeps its button
    csv_btn = f"<button type='button' class='dl' onclick='fwCSV()'>{T('Download CSV')}</button>"
    csv_link = (f"<a class='dl' href='aa-frameworks.csv' download onclick='fwCSV(); return false;'>"
                f"{T('Download CSV')}</a>")
    if body.count(csv_btn) != 1:
        raise SystemExit("FATAL: the map's Download CSV button is not in its page exactly once")
    page("index.html", "OCHA Anticipatory Action — portfolio",
         body.replace("/*AA_L*/null", json.dumps(countries, default=str), 1).replace("<!--AA_TCOV-->", cov_tile(t), 1)
             .replace("/*AA_W*/null", w_json(wdata), 1),
         prod_body=body.replace("/*AA_L*/null", json.dumps(open_countries, default=str), 1)
                       .replace("<!--AA_TCOV-->", cov_tile(t_open), 1).replace(csv_btn, csv_link, 1)
                       .replace("/*AA_W*/null", w_json(w_open), 1))


LANDING_CSS = r"""
:root { --ocha:#0077B8; --ink:#262626; --muted:#737373; --line:#E6E6E6; }   /* --muted #737373 is 4.7:1 on white; on a tinted box text takes #4D4D4D */
.hero { text-align:left; padding:6px 0 2px; }
.hero p { color:#4D4D4D; max-width:860px; font-size:13.5px; }
.tiles { display:flex; gap:14px; flex-wrap:wrap; margin:12px 0; }
.tile { background:#FFFFFF; border:1px solid #E3EDF6; border-radius:12px; padding:12px 18px; min-width:150px; box-shadow:0 1px 2px rgba(16,24,40,.05); }
.tile .v { font-size:22px; font-weight:700; } .tile .l { font-size:12px; color:var(--muted); }
.tile a { color:var(--ocha); }
/* the sidebar slides in only when a country is selected: the card keeps the world view's
   height (--maph, set by the page), the map goes square and the sidebar takes the rest */
.maprow { --maph: 420px; display:grid; grid-template-columns: minmax(0,1fr) 0px; gap:0; align-items:start;
  transition: grid-template-columns .9s cubic-bezier(.22,.8,.2,1), gap .9s; }
.maprow.open { grid-template-columns: var(--maph) minmax(0,1fr); gap:16px; }
.maprow .side { opacity:0; visibility:hidden; transition: opacity .3s; height:var(--maph); }
/* closed, the sidebar sits in a 0 px column: its own box (the scrollbar gutter) still poked
   6 px past the page edge and gave the Map a sideways scroll. Desktop only: on phones the
   sidebar is the world list and stays open */
@media (min-width: 761px) { .maprow:not(.open) .side { width:0; padding:0; border:0; overflow:hidden; } }
.maprow.open .side { opacity:1; visibility:visible; transition: opacity .4s .5s; }
@media (max-width: 760px) {
  .maprow, .maprow.open { gap:12px; }
  .maprow .side, .maprow.open .side { height:auto; max-height:none; opacity:1; visibility:visible; }
  .mapbox.compact .callout, .mapbox.compact .leader { display:none; }
  .mapbox.compact .cdot { r:2.5; }
  /* a phone: the legend sits under the map (legendHome), in the world view too: it holds the layer
     boxes and the fund switch, which nothing else on the page offers (owner, 2026-11-30: "on mobile
     on the map page, I cannot toggle non-framework/funds") */
  .mapbox.compact .maplegend { display:none; }
  /* ... in a column that its content cannot widen (the legend's own rules are further down, after
     the rules they override) */
  .maprow, .maprow.open { grid-template-columns:minmax(0,1fr); }
  /* the world in two panels, each about twice the scale (buildOverview) */
  .mapbox.ov { height:auto; }
  .mapbox.ov #map, .mapbox.ov .labelpane { display:none; }   /* the hidden map's callout dots too */
  .mapbox.ov .mapov { display:block; }
  .mapov svg { display:block; width:100%; height:auto; }
  .mapov svg + svg { border-top:1px dashed #C5DFEF; }
  .ovdot { fill:#4D4D4D; stroke:#FFFFFF; stroke-width:1.2; vector-effect:non-scaling-stroke; }
  .mapbox.compact #map.zoomed ~ .maplegend { display:block; left:8px; bottom:8px; font-size:10.5px; padding:6px 9px; max-width:70%; }
  .backbtn { top:8px; left:8px; padding:5px 10px; font-size:12px; }
  .hero p { font-size:13px; }
  .wl-pins { display:flex; flex-wrap:wrap; gap:6px 14px; margin-top:6px; }
  .wl-pin { display:inline-flex; align-items:center; gap:5px; }
  .wl-pin .iconbox { width:20px; height:20px; cursor:default; } .wl-pin .iconbox svg.hz { width:13px; height:13px; }
  .tiles { gap:8px; } .tile { min-width:0; flex:1 1 40%; padding:10px 12px; } .tile .v { font-size:18px; }
}
.mapov { display:none; }
/* keyboard: the pins, country names, framework cards, pillars and the panel's links are buttons
   (kbd() in the script); their focus ring */
.cname:focus-visible, .iconbox:focus-visible, .fcardx:focus-visible, .pillar:focus-visible, .side [role=button]:focus-visible,
.yearbar button:focus-visible, .backbtn:focus-visible, table.fwtab .sortbtn:focus-visible { outline:2px solid var(--ocha); outline-offset:2px; }
/* reduced motion (WCAG 2.3.3): no zoom morph (animate()), no sliding panel, no fades */
@media (prefers-reduced-motion: reduce) {
  .maprow, .maprow .side, .maprow.open .side, .cty, #adm, .labelpane, .gtiles, .gtiles .tile > *, .maplegend, .iconbox, .fcardx, .pillar { transition:none !important; }
  .iconbox:hover { transform:none; }
}
.mapbox { background:#E1E8F6; border-radius:12px; box-shadow:0 1px 2px rgba(16,24,40,.06), 0 8px 24px -12px rgba(16,24,40,.18); position:relative; overflow:hidden; border:1px solid #E3EDF6; height:var(--maph); }
#map { width:100%; height:100%; display:block; }
/* OCHA's map style (D262): the sea, the countries around in grey, the countries with a framework
   in white, an area the UN shows apart in grey whatever its neighbours' colour; a shape's edge is
   the coastline, the boundaries are the UN's lines */
.cty { fill:#E6E7E8; stroke:#64BDEA; stroke-width:.5; vector-effect:non-scaling-stroke; stroke-linejoin:round; transition: opacity .5s, fill .3s; }
.cty.on { fill:#FFFFFF; cursor:pointer; }
.cty.on:hover { fill:#E3EDF6; }
.cty.xa { fill:#E6E6E6; }
.bl, .blx { fill:none; pointer-events:none; vector-effect:non-scaling-stroke; stroke-linejoin:round; }
.bl { stroke:#737373; stroke-width:.6; }
.bl3 { stroke-dasharray:3.5 2.5; }
.bl4 { stroke-width:1.1; stroke-linecap:round; stroke-dasharray:.1 2.6; }
.blx { stroke:#E6E7E8; stroke-width:1.2; } .blx.w { stroke:#FFFFFF; }
#wlines { transition: opacity .3s; }
#map.zoomed #wlines, #map.zooming #wlines { opacity:0; transition:none; }
#map.zoomed .cty { opacity:0; pointer-events:none; }
#map.zooming .cty { transition: none; stroke:none; }   /* no shape edge may read as a boundary while the UN's lines are off */
#map.zooming .cty.on { fill:#FFFFFF; }
.nb { fill:#F2F2F2; stroke:#BFBFBF; stroke-width:.6; vector-effect:non-scaling-stroke; stroke-linejoin:round; }
.nb:hover { fill:#F2F2F2; }
.a0 { fill:#FFFFFF; stroke:#4D4D4D; stroke-width:1.25; vector-effect:non-scaling-stroke; stroke-linejoin:round; }
.a1 { fill:#F2F2F2; stroke:#BFBFBF; stroke-width:.55; vector-effect:non-scaling-stroke; stroke-linejoin:round; transition: fill .15s; }
.a1:hover { fill:#E3EDF6; }
.sc { stroke:#FFFFFF; stroke-width:.7; vector-effect:non-scaling-stroke; fill-opacity:.82; cursor:pointer; transition: fill-opacity .2s; stroke-linejoin:round; }
.sc:hover { fill-opacity:1; }
.nat { fill-opacity:.82; pointer-events:none; }
#adm { opacity:0; transition: opacity .5s ease; } #adm.show { opacity:1; }
/* callouts */
.labelpane { position:absolute; inset:0; pointer-events:none; transition: opacity .35s; }
.labelpane.hide { opacity:0; }
.labelpane.hide .callout { visibility:hidden !important; transition: visibility 0s linear .35s; }
.leadersvg { position:absolute; inset:0; width:100%; height:100%; overflow:visible; }
.leader { stroke:#999999; stroke-width:1; stroke-linecap:round; }
.cdot { fill:#4D4D4D; stroke:#FFFFFF; stroke-width:1.6; }
.callout { position:absolute; display:flex; flex-direction:column; align-items:flex-start; visibility:hidden; }   /* only its name and pins take the pointer: the country under the rest stays clickable (D220) */
.callout .cname, .callout .iconbox { pointer-events:auto; }
.cname { font-family:var(--font-cond); font-weight:650; font-size:11.5px; color:#262626; white-space:nowrap; line-height:1.15; margin-bottom:1px; cursor:pointer; letter-spacing:.1px; text-shadow:0 0 3px #FFFFFF,0 0 3px #FFFFFF; }
.cname:hover { text-decoration:underline; }
.hrow { display:flex; align-items:center; gap:4px; margin:1px 0; }
.hlab { font-family:var(--font-cond); font-size:10.5px; font-weight:450; color:#4D4D4D; white-space:nowrap; line-height:1.15; text-shadow:0 0 3px #FFFFFF,0 0 3px #FFFFFF; }
.iconbox { position:relative; display:inline-flex; align-items:center; justify-content:center; width:22px; height:22px;
  border-radius:7px; border:1.5px solid #FFFFFF; box-shadow:0 1px 2px rgba(15,23,42,.28), 0 2px 6px rgba(15,23,42,.14); cursor:pointer; flex:none; transition: transform .15s; }
.iconbox svg.hz { width:15px; height:15px; display:block; fill:#FFFFFF; color:#FFFFFF; }
/* 'being updated': a diagonal two-tone fill (active on one half, development on the other);
   'in development': a dashed border — so the three statuses are not told apart by shade alone */
.iconbox.dev { border:1.5px dashed #262626; }
.iconbox:hover { transform:scale(1.12); filter:brightness(1.06); }
/* in its monitoring season: a calm, static amber ring — no animation (2026-10-01: the pulse
   read as false urgency and is a problem for motion-sensitive readers) */
.iconbox.able-now { box-shadow:0 0 0 2px #FFFFFF, 0 0 0 4px #FFC800, 0 1px 3px rgba(0,0,0,.35); }
.iconbox.able-off { box-shadow:0 0 0 2px #FFDE2F, 0 1px 3px rgba(0,0,0,.4); }
.actdots { position:absolute; right:-4px; bottom:calc(100% - 5px); width:31px; display:flex; flex-direction:row-reverse; flex-wrap:wrap-reverse; gap:1px; pointer-events:none; }
/* a real activation: larger than the simulation's dot, and its row's label tinted (D267) */
.rm { display:inline-block; width:11px; height:11px; border-radius:50%; background:#ED1847; box-shadow:0 0 0 2px #FFFFFF, 0 0 0 3.5px #ED1847; margin:0 5px; vertical-align:-1px; }
.rm.old { background:#FFFFFF; box-shadow:none; border:3px solid #ED1847; width:7px; height:7px; margin:0 3px; }
table.bt tr.bt-real td.lbl { background:#FDE8ED; font-weight:700; }
a.rm:hover { transform:scale(1.3); }
/* the backtest grid keeps its natural width: year | wt1 | wt2, not spread over the sidebar */
table.mini.bt { table-layout:auto; width:auto; } table.bt th.bt-c { font-size:10.5px; line-height:1.2; white-space:normal; min-width:40px; max-width:120px; }
.bt-key { margin:4px 0 8px; color:#737373; }
/* the trigger mechanism statistics: the grey box of the framework documents (D267) */
table.tstat { border-collapse:collapse; width:100%; font-size:12px; background:#F2F2F2; border:1px solid #CCCCCC; margin:2px 0 8px; }
table.tstat th, table.tstat td { padding:5px 8px; border:1px solid #CCCCCC; vertical-align:top; text-align:left; }
table.tstat thead th { background:#E6E6E6; font-weight:700; color:#262626; }
table.tstat tbody th { font-weight:600; color:#262626; } table.tstat .num { text-align:right; white-space:nowrap; }
table.tstat .ts-sub { font-weight:400; font-size:11px; color:#4D4D4D; }
table.tstat tfoot td { background:#E6E6E6; color:#262626; }
td.bt-na { background:#F2F2F2; }
table.bt td.bt-use { background:#FAF0BB; }
.bt-usetag { display:inline-block; padding:0 5px; border-radius:8px; font-size:9.5px; font-weight:600; background:#FAF0BB; color:#815017; margin-left:3px; vertical-align:1px; }
.bt-sw { display:inline-block; width:13px; height:10px; border:1px solid #E6E6E6; vertical-align:-1px; background:#FAF0BB; }
.bt-sw.bt-na { background:#F2F2F2; border-color:#C5DFEF; }
table.acttbl { table-layout:fixed; width:100%; } table.acttbl td, table.acttbl th { overflow-wrap:anywhere; vertical-align:top; }
table.acttbl tr.oldv td { background:#FFFFFF; }
.fhead .actdots, .wl-pin .actdots { display:none; }
.actdot { width:7px; height:7px; border-radius:50%; background:#ED1847; border:1.5px solid #FFFFFF; display:inline-block; }
/* activated in the last 30 days (2026-10-27, option B of the mock-up; replaces the blinking dot of
   2026-10-08): a static red ring — thicker and closer than the amber monitoring ring, so the two
   read apart. When both apply the red ring stays inside and the amber one shows as a thin outer
   line. Static: a screenshot keeps it, and nothing moves on the map. */
.iconbox.act-recent { box-shadow:0 0 0 1.5px #FFFFFF, 0 0 0 4.5px #ED1847, 0 1px 3px rgba(0,0,0,.35); }
.iconbox.act-recent.able-now { box-shadow:0 0 0 1.5px #FFFFFF, 0 0 0 4.5px #ED1847, 0 0 0 6px #FFFFFF, 0 0 0 8px #FFC800, 0 1px 3px rgba(0,0,0,.35); }
.actchip { display:inline-block; margin-left:4px; padding:0 6px; border-radius:8px; font-size:10.5px; font-weight:600; background:#F7DFDF; color:#A71F36; white-space:nowrap; vertical-align:1px; }
.maplegend { position:absolute; left:12px; bottom:12px; font-size:11.5px; line-height:1.55; background:rgba(255,255,255,.86); backdrop-filter:blur(6px); -webkit-backdrop-filter:blur(6px); padding:9px 12px;
  border-radius:10px; box-shadow:0 1px 2px rgba(16,24,40,.08), 0 6px 18px -8px rgba(16,24,40,.25); border:1px solid rgba(226,232,240,.9); z-index:3; color:#4D4D4D; transition: opacity .3s; }
.maplegend b { color:#262626; }
/* placed by placeLegend() over a zoomed country: the corner it leaves clearest */
.maplegend.lg-br { left:auto; right:12px; }
.maplegend.lg-tr { left:auto; right:12px; bottom:auto; top:12px; }
.maplegend.lg-tl { bottom:auto; top:56px; }
/* a map too narrow to hold it: under the map, the world legend's parts side by side (legendHome) */
.maplegend.below { position:static; grid-column:1; width:auto; max-width:none; margin-top:10px;
  background:#FFFFFF; backdrop-filter:none; -webkit-backdrop-filter:none; box-shadow:none; }
.maplegend.below > .layerctl { display:inline-flex; vertical-align:top; margin:0 28px 0 0; padding:0; border:0; }
.maplegend.below > .lsub { display:inline-flex; flex-wrap:wrap; vertical-align:top; margin:3px 28px 0 0; }
.maplegend.below > .deflink { display:inline-block; vertical-align:top; margin-top:3px; }
.maplegend .dot { display:inline-block; width:12px; height:12px; border-radius:50%; margin-right:5px; vertical-align:-1px; }
.maplegend .sq { display:inline-block; width:12px; height:12px; border-radius:3px; margin-right:5px; vertical-align:-1px; }
.backbtn { position:absolute; top:12px; left:12px; z-index:4; padding:6px 13px; border:1px solid #C5DFEF;
  border-radius:18px; background:rgba(255,255,255,.9); backdrop-filter:blur(6px); cursor:pointer; font-size:12.5px; color:#262626; box-shadow:0 1px 2px rgba(16,24,40,.08), 0 4px 12px -6px rgba(16,24,40,.25); }
.backbtn:hover { background:#FFFFFF; border-color:#BFBFBF; }
.tip { position:absolute; z-index:5; background:rgba(0,46,110,.94); color:#FFFFFF; font-size:12px; padding:5px 10px;
  border-radius:6px; pointer-events:none; white-space:nowrap; transform:translate(-50%,-135%); box-shadow:0 4px 12px -4px rgba(0,0,0,.35); }
/* sidebar (info-pop styling) */
.side { background:#FFFFFF; border:1px solid #E3EDF6; border-radius:12px; padding:12px 16px 16px;
  overflow-y:auto; scrollbar-gutter:stable; font-size:12.5px; line-height:1.45; color:var(--ink); box-shadow:0 1px 2px rgba(16,24,40,.06), 0 8px 24px -12px rgba(16,24,40,.18); box-sizing:border-box; }
.side a { color:var(--ocha); }
.side h3 { margin:2px 0 4px; font-size:17px; color:#004987; } .side h4 { margin:14px 0 4px; font-size:11.5px;
  text-transform:uppercase; letter-spacing:.05em; color:var(--muted); }
.crumb { font-size:12px; color:var(--muted); margin-bottom:8px; } .crumb a { cursor:pointer; text-decoration:none; }
.crumb a:hover { text-decoration:underline; }
.fwlist .fcardx { border:1px solid var(--line); border-radius:8px; padding:10px 12px; margin:8px 0; cursor:pointer;
  transition: background .15s; }   /* no bar down the left (D262): the hazard's icon beside the name carries the hazard */
.fwlist .fcardx:hover { background:#F2F2F2; }
.fhead { display:flex; justify-content:space-between; align-items:center; gap:8px; }
.fhead b { font-size:13.5px; display:inline-flex; align-items:center; gap:6px; }
.fhead .iconbox { width:20px; height:20px; cursor:default; } .fhead .iconbox svg.hz { width:13px; height:13px; }
.badge { display:inline-block; padding:1px 7px; border-radius:9px; font-size:11px; font-weight:600; white-space:nowrap; }
.b-endorsed { background:#E6EFD0; color:#006747; } .b-recently-triggered { background:#FFEAD5; color:#C15025; }
.b-expired { background:#FAF0BB; color:#815017; } .b-development { background:#FAF0BB; color:#815017; }
.b-updating { background:linear-gradient(135deg,#C5DFEF 0 50%,#E3EDF6 50% 100%); color:#005392; border:1px solid #64BDEA; }
.b-tech { background:#E4D7E8; color:#5B2C86; }
.pillars { display:grid; grid-template-columns:repeat(3,1fr); gap:8px; margin:12px 0 8px; }
.pillars.four { grid-template-columns:repeat(4,1fr); }
.pillar { border:1px solid #E3EDF6; border-radius:10px; padding:8px 10px; cursor:pointer; background:#FFFFFF; transition:border-color .15s, background .15s; }
.pillar:hover { border-color:#64BDEA; } .pillar.on { border-color:var(--ocha); background:#E3EDF6; box-shadow:inset 0 -3px 0 var(--ocha); }
.pillar .pk { font-size:10.5px; text-transform:uppercase; letter-spacing:.04em; color:#4D4D4D; }
.pillar .pv { font-size:15px; font-weight:700; color:#262626; margin-top:2px; line-height:1.2; }
.pillar .ps { font-size:11px; color:#4D4D4D; margin-top:2px; }
@media (max-width:759px){ .pillars, .pillars.four { grid-template-columns:repeat(2,1fr); } }
.b-retired, .b-superseded { background:#E6E6E6; color:#4D4D4D; } .b-pre-development { background:#E3EDF6; color:#005392; }
table.mini { border-collapse:collapse; font-size:12px; width:100%; }
table.mini td, table.mini th { padding:3px 6px; border-bottom:1px solid #F2F2F2; vertical-align:top; text-align:left; }
table.mini th { font-weight:600; color:#4D4D4D; background:#F2F2F2; white-space:nowrap; }
table.mini td.lbl { color:var(--muted); width:118px; white-space:nowrap; }
table.mini td.num { text-align:right; white-space:nowrap; font-variant-numeric:tabular-nums; }
.mm { display:inline-grid; place-items:center; width:17px; height:17px; font-size:9px;
  border-radius:3px; background:#F2F2F2; color:#4D4D4D; margin-right:1px; }
.mm.on { background:#0074B7; color:#FFFFFF; }
.mm { position:relative; }
.mm.act::after { content:''; position:absolute; top:-3px; right:-3px; width:7px; height:7px; border-radius:50%; background:#ED1847; box-shadow:0 0 0 1.5px #FFFFFF; }
.muted { color:var(--muted); font-size:12px; }
.small { font-size:11.5px; color:#4D4D4D; }
.verbar { display:flex; align-items:center; gap:8px; flex-wrap:wrap; margin:8px 0 4px; }
.verbar select { padding:4px 8px; border:1px solid #BFBFBF; border-radius:5px; font-size:12.5px; background:#FFFFFF; }
.docbtn { display:inline-block; padding:5px 11px; border-radius:5px; background:var(--ocha); color:#FFFFFF !important;
  text-decoration:none; font-size:12.5px; font-weight:600; }
.warnbox { background:#FAF0BB; border:1px solid #FFC800; color:#815017; border-radius:6px; padding:6px 10px; font-size:12px; margin:8px 0; }
.trig { border:1px solid var(--line); border-radius:6px; padding:7px 10px; margin:6px 0; background:#FFFFFF; }
.trig .tn { font-weight:650; color:var(--ocha); } .trig .tt { margin-top:2px; }
.trig .tm { color:var(--muted); font-size:11.5px; margin-top:3px; }
.actrow { border-bottom:1px solid #F2F2F2; padding:6px 0; }
.actrow .ah { display:flex; justify-content:space-between; gap:8px; align-items:baseline; }
.actrow .ad { font-weight:650; white-space:nowrap; color:#A71F36; }
.actrow .ad a { color:#A71F36; }
.vtag { display:inline-block; font-size:10.5px; padding:0 6px; border-radius:8px; background:#E3EDF6; color:#4D4D4D; margin-left:6px; font-family:ui-monospace,monospace; }
.vtag.other { background:#FAF0BB; color:#815017; }
.chips span { display:inline-block; background:#F2F2F2; border-radius:9px; padding:0 7px; font-size:11px; margin:2px 3px 2px 0; }
.scopelist { font-size:12px; color:#262626; line-height:1.5; margin:3px 0; }
table.bt th { position:sticky; top:0; } table.bt td { padding:2px 6px; } table.bt tr.bt-on td { background:#FFFFFF; }
table.bt .bt-c { text-align:center; min-width:40px; } table.bt td.lbl { width:auto; min-width:44px; }
.bt-dot { display:inline-block; width:9px; height:9px; border-radius:50%; }
/* headline tiles follow the map layers; when a country is open they step back as the GLOBAL
   portfolio (caption + subdued) and the country's own figures sit at the top of the sidebar */
.yearbar { display:flex; flex-wrap:wrap; align-items:center; gap:4px; margin:-4px 0 6px; font-size:12px; }
.yearbar .yl { color:#737373; font-size:11px; text-transform:uppercase; letter-spacing:.05em; margin-right:4px; }
.yearbar button { font:inherit; padding:2px 9px; border:1px solid #C5DFEF; border-radius:12px; background:#FFFFFF; color:#4D4D4D; cursor:pointer; }
.yearbar button:hover { border-color:#0074B7; }
.yearbar button.on { background:#0074B7; border-color:#0074B7; color:#FFFFFF; font-weight:600; }
.yearnote { margin-left:6px; font-size:11.5px; color:#90371C; background:#FAF0BB; border:1px solid #F8E66B; border-radius:12px; padding:1px 4px 1px 9px; white-space:nowrap; }
.yearnote.off { visibility:hidden; }
.info.down::after { bottom:auto; top:calc(100% + 6px); left:auto; right:-4px; transform:none; max-width:300px; }
/* lockTiles(): natural heights while measuring */
.gtiles.measuring { align-items:start; } .gtiles.measuring > * { min-height:0 !important; }
/* six figures in one row: three as at now (frameworks, pre-arranged, people covered), then three
   to date (activations, released, people reached); the labels wrap inside equal columns */
.gtiles { position:relative; display:grid; grid-template-columns:repeat(6, minmax(0, 1fr)); gap:10px; }
.gtiles .tile { min-width:0; padding:8px 12px; }
/* a key figure, as OCHA sets one: the heading and the lines under it in Roboto Condensed, the figure in Roboto bold */
.gtiles .tile .k { display:flex; align-items:center; gap:7px; font-family:var(--font-cond); font-size:16px; font-weight:700; color:#262626; line-height:1.2; margin-bottom:3px; }
.gtiles .tile .l { font-family:var(--font-cond); }
.gtiles .tile .k svg { width:24px; height:24px; flex:0 0 auto; fill:#009EDB; }
.gtiles .tile .v { font-size:22px; line-height:1.15; }
/* the activations tile: '$39M released in 14 activations', the two figures in bold (owner, 2026-10-28) */
.gtiles .tile .v.vs { font-size:13.5px; font-weight:400; line-height:1.3; color:#262626; }
.gtiles .tile .v.vs b { font-size:20px; font-weight:700; }
@media (max-width:759px){ .gtiles .tile .v.vs b { font-size:18px; } }
@media (max-width:1199px){ .gtiles { grid-template-columns:repeat(3, minmax(0, 1fr)); } }
@media (max-width:759px){ .gtiles { grid-template-columns:repeat(2, minmax(0, 1fr)); gap:8px; }
  .gtiles .tile .k { font-size:13.5px; gap:5px; } .gtiles .tile .k svg { width:20px; height:20px; } .gtiles .tile .v { font-size:19px; } }
/* tile captions (owner's review, 2026-10-27): a short lead line, bullet lines, and the notes in a
   popover on hover, focus or tap; an 'i' in the tile's name says there is one */
.gtiles .tile { position:relative; }
/* the lines under a figure, one after the other on a line (D267: shorter tiles) */
.gtiles .tile .l ul.tb { margin:1px 0 0; padding:0; list-style:none; } .gtiles .tile .l ul.tb li { display:inline; margin:0; }
.gtiles .tile .l ul.tb li + li::before { content:' · '; }
.tmark { color:#C15025; font-weight:700; margin-left:2px; }
.gtiles .tile.hasnote { cursor:help; }
.gtiles .tile.hasnote .k::after { content:'i'; display:inline-grid; place-items:center; width:13px; height:13px; border-radius:50%; margin-left:auto;
  font:700 9.5px/1 Georgia,serif; color:#FFFFFF; background:#737373; flex:0 0 auto; }
.gtiles .tile:focus { outline:none; } .gtiles .tile:focus-visible { outline:2px solid var(--ocha); outline-offset:2px; }
.tnote { display:none; position:absolute; left:0; right:0; top:calc(100% + 4px); z-index:8; background:rgba(0,46,110,.95); color:#FFFFFF;
  font-size:11.5px; font-weight:400; line-height:1.4; padding:7px 10px; border-radius:6px; box-shadow:0 4px 12px -4px rgba(0,0,0,.35); }
.gtiles .tile.hasnote:hover .tnote, .gtiles .tile.hasnote:focus .tnote { display:block; }
/* what's new (9 Oct 2026 meeting; owner, 2026-10-27): the last 30 days, the sixth box of the tiles'
   row — so the 6 / 3 / 2-column grid holds it like a tile. It takes the row's height and scrolls
   inside (height:0 keeps it from growing the row); on a phone it spans the row, as does the tile
   before it (five tiles in two columns would leave a hole) */
/* What's new beside the definition box (owner, 2026-10-30): the row takes the definition's
   height (the box's own content does not count: contain:size) and the list scrolls inside it */
.toprow { display:flex; gap:14px; align-items:stretch; margin:4px 0 14px; }
.toprow > .policy { flex:1 1 0; min-width:0; margin:0; max-width:none; }
/* set apart by a light background, like the definition box beside it: no border, no icon (D262) */
.toprow > .news { flex:0 0 330px; min-width:0; contain:size; min-height:150px; display:flex; flex-direction:column; padding:12px 16px;
  background:#F2F2F2; border:0; border-radius:10px; box-shadow:none; }
.toprow .news .k { display:flex; flex-wrap:wrap; align-items:center; gap:7px; row-gap:0; font-size:15px; font-weight:700; color:#262626; line-height:1.2; margin-bottom:3px; }
.toprow .news .news-w { font-size:11.5px; font-weight:400; color:#4D4D4D; }
/* the list scrolls inside the tile; a fade at the foot shows there is more, instead of a line cut in half
   (the bottom padding keeps the last entry clear of the fade when everything fits) */
.news-l { list-style:none; margin:2px 0 0; padding:0 0 14px; font-size:12px; line-height:1.35; flex:1 1 auto; height:0; overflow-y:auto;
  -webkit-mask-image:linear-gradient(#000000 calc(100% - 14px), transparent); mask-image:linear-gradient(#000000 calc(100% - 14px), transparent); }
.news-l li { padding:2px 0; }
.news-l button { background:none; border:0; padding:0; font:inherit; color:#4D4D4D; text-align:left; cursor:pointer; }
.news-l button:hover, .news-l button:focus-visible { color:var(--ocha); text-decoration:underline; }
.news-l .nd { color:#A71F36; font-weight:650; margin-right:2px; }
.news-l li.news-a { color:#262626; font-weight:600; }   /* the team's announcements (D246) */
.news-l li.news-a a { color:#005392; }
.news-0 { color:#4D4D4D; }
.gtiles .tile .l .tsub { color:#4D4D4D; font-weight:600; margin-top:2px; }
@media (max-width:759px){ .news-l { height:auto; max-height:150px; }
  .toprow { flex-direction:column; gap:10px; } .toprow > .news { flex:none; contain:none; min-height:0; } }
/* the legend's definitions (they replace the status diagram, 2026-10-27) */
.layerctl .lrow { display:flex; align-items:center; gap:2px; }
.maplegend .info::after { left:0; transform:none; }
.hasdef { position:relative; cursor:help; }
.hasdef:focus { outline:none; } .hasdef:focus-visible { outline:2px solid var(--ocha); outline-offset:1px; border-radius:3px; }
.hasdef::after { content:attr(data-tip); position:absolute; left:0; bottom:calc(100% + 6px); width:max-content; max-width:240px; background:rgba(0,46,110,.95);
  color:#FFFFFF; font-size:11.5px; font-weight:400; line-height:1.35; padding:6px 9px; border-radius:6px; white-space:normal; text-align:left;
  box-shadow:0 4px 12px -4px rgba(0,0,0,.35); display:none; z-index:6; }
.hasdef:hover::after, .hasdef:focus::after { display:block; }
.maplegend .deflink { display:block; margin-top:6px; font-size:12px; color:var(--ocha); text-decoration:none; } .maplegend .deflink:hover { text-decoration:underline; }
.sr { position:absolute; width:1px; height:1px; overflow:hidden; clip:rect(0 0 0 0); clip-path:inset(50%); white-space:nowrap; }
/* a country open: the world's tiles fade. The fade is on their parts, not on the row: opacity on
   the row made it a layer of its own, painted under the map card that follows it, so a tile's
   note opened behind the map, and at the row's 72% (owner, 2026-11-03). The note keeps full
   strength; the background and border carry the fade in their colours. */
.gtiles.global .tile { background:rgba(246,248,250,.72); border-color:rgba(230,234,239,.72); border-style:dashed; box-shadow:none; }
.gtiles .tile > :not(.tnote) { transition:opacity .3s; }
.gtiles.global .tile > :not(.tnote) { opacity:.72; }
.gtiles.global .tile .v { font-size:18px; color:#4D4D4D; } .gtiles.global .tile .k { color:#4D4D4D; } .gtiles.global .tile .k svg { fill:#737373; }
/* one box for the country's figures (D267) */
.ctiles { display:grid; grid-template-columns:repeat(3,1fr); gap:0 6px; margin:8px 0 6px; background:#E3EDF6; border:1px solid #C5DFEF; border-radius:8px; padding:3px 4px; }
.ctiles .ctile { padding:5px 8px; border-radius:6px; }
/* ... compact and plainer while a framework is open: they are the country's, not that framework's */
.ctiles.one { grid-template-columns:repeat(auto-fit, minmax(112px, 1fr)); background:#F2F2F2; border-color:#E6E6E6; margin:4px 0 10px; }
.ctiles.one .ctile { padding:2px 8px 3px; } .ctiles.one .ctile .v { font-size:13px; } .ctiles.one .ctile .l { font-size:10px; line-height:1.25; }
.ctiles.one .ccap { color:#4D4D4D; }
.ctiles .ctile .v { font-size:15px; font-weight:700; color:#262626; line-height:1.2; } .ctiles .ctile .l { font-size:10.5px; color:#4D4D4D; }
.ctiles { position:relative; }
.ctiles .ctile.hasnote { cursor:help; }
.ctiles .ctile.hasnote .v::after { content:'i'; display:inline-grid; place-items:center; width:12px; height:12px; border-radius:50%; margin-left:5px;
  vertical-align:2px; font:700 9px/1 Georgia,serif; color:#FFFFFF; background:#737373; }
.ctiles .ctile:focus { outline:none; } .ctiles .ctile:focus-visible { outline:2px solid var(--ocha); outline-offset:1px; }
.ctiles .ctile.hasnote:hover .tnote, .ctiles .ctile.hasnote:focus .tnote { display:block; }
.ctiles .ctile ul.cb { margin:2px 0 0; padding-left:13px; font-size:10px; color:#4D4D4D; } .ctiles .ctile ul.cb li { margin:0; }
.ctiles .ccap { grid-column:1 / -1; font-size:10.5px; text-transform:uppercase; letter-spacing:.05em; color:#005392; font-weight:700; padding:3px 8px 0; }
@media (max-width:759px){ .ctiles { grid-template-columns:repeat(2,1fr); } .ctiles.one { grid-template-columns:repeat(3,1fr); } }
/* map layer toggles (world legend) */
.layerctl { display:flex; flex-direction:column; gap:1px; margin:0 0 5px; padding-bottom:5px; border-bottom:1px solid #E3EDF6; }
.maplegend { width:max-content; font-variant-numeric:tabular-nums; }
.maplegend .cnt { color:#737373; display:inline-block; min-width:1.6em; }
.maplegend .lsub { display:flex; gap:10px; white-space:nowrap; font-size:10.5px; color:#4D4D4D; }
.layerctl .lsub { margin:0 0 2px 22px; }
/* the fund switch (D201): one row under the layers, its three boxes side by side */
.fundctl .lrow { gap:10px; flex-wrap:wrap; }
.fundctl .lhead { color:#4D4D4D; font-weight:600; }
.fundctl label { gap:4px; }
.maplegend .lsub.off { opacity:.35; }
.maplegend .lsub .dot { width:9px; height:9px; margin-right:4px; }
.maplegend .dot-dev { border:1.5px dashed #262626; box-sizing:border-box; }
.maplegend .lsub .dot-dev { width:12px; height:12px; }   /* at 9 px the dashes read as dots */
.layerctl label { display:flex; align-items:center; gap:6px; cursor:pointer; white-space:nowrap; }
.layerctl input { margin:0; accent-color:#0074B7; }
.layerctl .cnt { color:#737373; }
.maplegend .dot-hollow { background:#FFFFFF !important; border:2.5px solid #763F98; box-sizing:border-box; }
/* a phone (D260): the legend under the map is as wide as the map and no wider, and its rows wrap.
   A row that cannot wrap would widen the page's one column, and the page would scroll sideways.
   These rules come after the legend's general ones because they override them. */
@media (max-width: 760px) {
  .maplegend.below { box-sizing:border-box; width:100%; margin-top:0; }
  .maplegend.below > .layerctl { display:flex; margin-right:0; }
  .maplegend.below > .lsub { margin-right:0; }
  .maplegend.below .lsub { white-space:normal; flex-wrap:wrap; gap:2px 10px; }
  .maplegend.below .layerctl label { white-space:normal; }
}
.maphelp { font-size:13px; color:#4D4D4D; line-height:1.55; margin:8px 2px 6px; max-width:980px; }
.maphelp summary { cursor:pointer; color:#005392; font-weight:600; width:fit-content; } .maphelp p { margin:4px 0 0; }
/* technical support: a hollow teal pin (the glyph takes the teal too) */
.iconbox.tech { background:#FFFFFF !important; border:2px solid #763F98; }
.iconbox.tech svg.hz { fill:#763F98; color:#763F98; }
.b-adhoc { background:#FFFFFF; color:#006747; border:1px solid #72BF44; } .b-pipeline { background:#F2F2F2; color:#4D4D4D; }
/* plain-language help: ⓘ with a hover / focus tooltip (keyboard reachable) */
.info { display:inline-grid; place-items:center; width:13px; height:13px; border-radius:50%; font-size:9.5px; font-weight:700; line-height:1;
  color:#FFFFFF; background:#737373; margin-left:3px; cursor:help; position:relative; vertical-align:2px; font-style:normal; user-select:none; text-transform:none; letter-spacing:0; font-family:Georgia,serif; }
.info:hover, .info:focus { background:var(--ocha); outline:none; }
.info::after { content:attr(data-tip); position:absolute; left:50%; bottom:calc(100% + 6px); transform:translateX(-50%); width:max-content; max-width:240px;
  background:rgba(0,46,110,.95); color:#FFFFFF; font-size:11.5px; font-weight:400; line-height:1.35; padding:6px 9px; border-radius:6px; text-align:left; white-space:normal;
  box-shadow:0 4px 12px -4px rgba(0,0,0,.35); display:none; z-index:6; text-transform:none; letter-spacing:0; }
.info:hover::after, .info:focus::after, .info:focus-visible::after { display:block; }
.info.left::after { left:auto; right:-4px; transform:none; }
/* the glossary's and the legend's tips, placed by the script (placeTip) in one box on the page,
   kept inside the window: a tip drawn by ::after was cut off by the side panel, which scrolls,
   and by the window's edge (owner, 2026-11-03). Without the script the ::after tips stay. */
.ftip { position:fixed; z-index:50; display:none; width:max-content; max-width:min(240px, calc(100% - 16px));
  background:rgba(0,46,110,.95); color:#FFFFFF; font-size:11.5px; font-weight:400; line-height:1.35; padding:6px 9px; border-radius:6px;
  text-align:left; white-space:normal; box-shadow:0 4px 12px -4px rgba(0,0,0,.35); }
.ftip.wide { max-width:min(300px, calc(100% - 16px)); }
/* the pointer crosses the 6px gap to the tip without leaving it */
.ftip::before { content:''; position:absolute; left:0; right:0; height:8px; top:-8px; }
.ftip.above::before { top:auto; bottom:-8px; }
.jstip .info::after, .jstip .hasdef::after { display:none !important; }
abbr[title] { text-decoration:underline dotted #999999; text-underline-offset:2px; cursor:help; }
/* partners */
.pgrp { margin:6px 0 2px; font-weight:650; color:#004987; font-size:12px; }
.prow { font-size:12px; padding:2px 0 2px 8px; }
.act { font-size:12px; margin:5px 0 0; line-height:1.4; }
.act .ag { font-weight:650; color:#004987; }
.rtag { display:inline-block; font-size:10px; padding:0 6px; border-radius:8px; background:#F2F2F2; color:#4D4D4D; margin-left:4px; vertical-align:1px; }
.dtag { display:inline-block; font-size:10px; padding:0 6px; border-radius:8px; background:#E4D7E8; color:#5B2C86; margin-left:4px; vertical-align:1px; }
.warntag { display:inline-block; font-size:10.5px; padding:0 7px; border-radius:8px; background:#F7DFDF; color:#A71F36; font-weight:600; margin-left:6px; }
.tdoc { font-size:12px; margin:4px 0; }
/* the frameworks table under the map */
.fwt { margin-top:14px; background:#FFFFFF; border:1px solid #E3EDF6; border-radius:12px; padding:12px 16px; }
.fwt-head { display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; }
.fwt h2 { font-size:17px; margin:0; color:#262626; }
.fwt-cap { font-size:12.5px; color:#4D4D4D; margin:6px 0 8px; }
.fwt-note { font-size:12px; color:#737373; margin:8px 0 0; line-height:1.45; }
.fwt-scroll { overflow-x:auto; }   /* a phone scrolls the table, never the page */
table.fwtab { border-collapse:collapse; width:100%; font-size:12.5px; }
table.fwtab th { text-align:left; font-weight:600; color:#4D4D4D; background:#F2F2F2; border-bottom:2px solid #C5DFEF;
  padding:6px 8px; line-height:1.25; white-space:normal; cursor:pointer; user-select:none; vertical-align:bottom; }
table.fwtab th.num { max-width:110px; } table.fwtab th.nosort { cursor:default; }
table.fwtab .sortbtn { background:none; border:0; padding:0; margin:0; font:inherit; color:inherit; text-align:inherit; cursor:pointer; }
table.fwtab th:hover { color:var(--ocha); }
table.fwtab th .ar { color:#4D4D4D; font-size:10px; margin-left:3px; }
/* an 'of which' column: part of the figure to its left, in grey (D267) */
table.fwtab th.sub { font-weight:500; font-size:11.5px; color:#4D4D4D; } table.fwtab td.sub { color:#595959; }
table.fwtab td { padding:5px 8px; border-bottom:1px solid #F2F2F2; vertical-align:middle; }
table.fwtab tbody tr:hover td { background:#F2F2F2; }
table.fwtab .num { text-align:right; font-variant-numeric:tabular-nums; } table.fwtab td.num { white-space:nowrap; }
table.fwtab td .sm { display:block; font-size:10.5px; color:#737373; white-space:nowrap; }
table.fwtab tfoot td { font-weight:700; background:#FFFFFF; border-top:2px solid #C5DFEF; border-bottom:none; }
table.fwtab tfoot tr.x td { font-weight:400; color:#4D4D4D; border-top:1px solid #E3EDF6; }
table.fwtab .mstrip, table.fwtab td.nw { white-space:nowrap; }
table.fwtab .mm { width:14px; height:15px; font-size:8.5px; }
/* the standard UN map disclaimer, under the map (owner, 2026-10-29) */
.mapdisc { font-size:11.5px; line-height:1.4; color:#737373; margin:6px 0 2px; font-style:italic; }
"""

LANDING_JS = r"""
// what the script writes follows the language switch (tr8, site_i18n); the records' own text
// (trigger statements, window and area names, document titles, notes) is shown as recorded
const MONL = () => tr8('JFMAMJJASOND');   // month initials (Spanish: E for enero)
const yr = (toDate, inYear) => YEAR != null ? tr8(inYear, YEAR) : tr8(toDate);   // 'to date' / 'in <year>'
const svg = document.getElementById('map'), world = document.getElementById('world'),
      adm = document.getElementById('adm'), side = document.getElementById('side'),
      back = document.getElementById('back'), tip = document.getElementById('tip'),
      legend = document.getElementById('legend'), lpane = document.getElementById('lpane'),
      leaders = document.getElementById('leaders'), mapbox = document.getElementById('mapbox'),
      maprow = document.getElementById('maprow');
const GEO = {};
let state = { iso:null, hz:null, ver:null, pillar:'model' };
// ---------- map layers: what the map draws (the legend's toggles); the tiles follow
const LAYERS = { framework:true, adhoc:false, retired:false, tech:false };
// ---------- the fund switch (D201: CERF / CBPF / RHPF tick boxes in the legend, all ticked): an
// unticked fund's money leaves the tiles, the table and the country figures, and a pin with no money
// from a fund still ticked leaves the map. Every fund ticked is no filter at all: a framework with
// no money recorded yet is drawn, and money not split by fund counts. Technical support is not
// money: its pins ignore the switch.
const FKEYS = ['cerf', 'cbpf', 'rhpf'];
const FUNDS = { cerf:true, cbpf:true, rhpf:true };
const FUND_LABEL = { cerf:'CERF', cbpf:'CBPF', rhpf:'RHPF' };
const allFunds = () => FKEYS.every(k => FUNDS[k]);
// a money row's box (Python: _switch_fund; the registry decides, so 'cbpf-vut', the Asia-Pacific
// regional fund's Vanuatu window, is RHPF)
const rowFund = x => x.fs || (x.fund === 'cerf' ? 'cerf' : 'cbpf');
const fundRows = rows => allFunds() ? rows : rows.filter(x => FUNDS[rowFund(x)]);
const actFundOK = a => allFunds() || (a.funding || []).some(x => FUNDS[rowFund(x)]);
// a pair's pre-arranged money by fund: today its envelope's parts; a past year its rows of that
// year (applyYear: pre_fy)
const preParts = f => (pastY() ? f.pre_fy : f.pre_parts) || {};
// ... under the switch: the ticked funds' parts (null: none of them has a part)
function preOf(f){ if(allFunds()) return f.pre_now;
  const P = preParts(f), ks = FKEYS.filter(k => FUNDS[k] && P[k] != null);
  return ks.length ? ks.reduce((s, k) => s + P[k], 0) : null; }
// a country's pooled-fund rows of no single framework in a past year ([usd, inferred?, activations a
// year, {fund: usd}]), under the switch
const preXOf = x => allFunds() ? x[0] : FKEYS.reduce((s, k) => s + (FUNDS[k] ? (x[3] || {})[k] || 0 : 0), 0);
// money a fund has pre-arranged outside a framework and not yet released (D223; f.pre_ad): a stock,
// counted with pre-arranged money while the non-framework layer is on. The records in place in the
// year shown: a past year, from the year it was arranged to the year it ended; this year (and all
// years), not ended by today — dashboards.adhoc_pre_in_year and landing.pre_ad_rows in Python.
// anyFund: before the fund switch
function preAdRows(f, anyFund){
  const past = pastY(), Y = past ? YEAR : YEARS.now;
  const rows = (f.pre_ad || []).filter(x => { const end = x.until ? String(x.until) : null;
    return +String(x.date).slice(0, 4) <= Y && (!end || (past ? Y <= +end.slice(0, 4) : end > YEARS.today)); });
  return anyFund ? rows : fundRows(rows); }
const usdOf = rows => rows.reduce((s, x) => s + (x.usd || 0), 0);
// ... of the pairs given, while the non-framework layer is on (LY: a layer set other than the one shown)
const preAdOn = (fs, LY) => (LY || LAYERS).adhoc ? fs.flatMap(f => preAdRows(f)) : [];
// ... added to pre-arranged money by fund (partsOf)
const withPreAd = (P, rows) => { rows.forEach(x => { const k = rowFund(x); P[k] = (P[k] || 0) + (x.usd || 0); }); return P; };
const preAdWhen = x => dayOf(x.date) ? shortDate(x.date) + ' ' + String(x.date).slice(0, 4) : String(x.date);
// the boxes a pair has money from on layer l: the envelope (the current-frameworks layer), the
// activations that layer counts (flowActs) in the year shown, and on the non-framework layer the
// money pre-arranged outside a framework
function fundsOf(f, l){
  const s = new Set();
  if(l === 'framework'){ const P = preParts(f); FKEYS.forEach(k => { if(P[k] > 0) s.add(k); }); }
  if(l === 'adhoc') preAdRows(f, true).forEach(x => s.add(rowFund(x)));
  flowActs(f, {[l]: true}, true).forEach(a => (a.funding || []).forEach(x => s.add(rowFund(x))));
  return s; }
const fundOK = (f, l) => allFunds() || l === 'tech' || [...fundsOf(f, l)].some(k => FUNDS[k]);
// the funds ticked, in words, for captions and notes: '' when all are
const fundWords = () => allFunds() ? '' : FKEYS.filter(k => FUNDS[k]).map(k => FUND_LABEL[k]).join(' + ') || tr8('no fund');
function setFund(k, on){ FUNDS[k] = !!on; applyLayers(); }
function allFundsOn(){ FKEYS.forEach(k => FUNDS[k] = true); applyLayers(); }
// the pin takes the style of the first ENABLED layer of the pair (LAYER_ORDER: framework > retired >
// ad hoc > tech) on which it has money from a ticked fund
function visLayer(f){ return LAYER_ORDER.find(l => LAYERS[l] && f.layers.includes(l) && fundOK(f, l)) || null; }
function vis(c){ return c.fws.filter(f => visLayer(f)); }
function hidden(c){ return c.fws.filter(f => f.layers.length && !visLayer(f)); }   // a pair with no layer did not exist in the year shown
function setLayer(k, on){ LAYERS[k] = !!on; applyLayers(); }
// ---------- year selector: the map AS AT 31 DECEMBER of a year (the current year: today).
// null = all years, to today (the live record: current status, every activation). The
// current year keeps the live status and filters activations / ad hoc allocations to it;
// a past year is RECONSTRUCTED from the version dates and the status reports (f.hist).
// The page opens on the current year (team meeting, 9 Oct 2026; set at boot from the link).
let YEAR = null;
const LIVE = new Map();   // f -> its live (all-years) fields, which applyYear() overwrites
const LIVE_KEYS = ['disp','disp_label','layers','layer','n_act','n_act_all','n_adhoc','ring','current','pre_now','pre_parts','prearranged','covered'];
function snapLive(){ Object.values(L).forEach(c => c.fws.forEach(f => { const o = {}; LIVE_KEYS.forEach(k => o[k] = f[k]); LIVE.set(f, o); })); }
const pastY = () => YEAR != null && YEAR < YEARS.now;
const dateY = () => YEAR == null || YEAR >= YEARS.now ? YEARS.today : `${YEAR}-12-31`;
function lastAt(rows, D){ let x = null; for(const r of rows || []){ if(r[0] <= D) x = r; else break; } return x; }
// status of a framework as at D: the latest version dated on or before D decides (an endorsed one
// in validity -> active; expired, or a newer development version -> being updated; development
// only -> in development); no version by then -> the status report as at D; retired once the
// derived retirement date has passed. [status, version shown] — status null = did not exist yet.
function statusAt(f, D){
  const H = f.hist || {}, d10 = s => String(s || '').slice(0, 10);
  // a version exists from its start, or from the day it went into development when recorded;
  // one marked retired was never (or is no longer) a framework version
  const since = v => [v.valid_from, v.dev_since].filter(Boolean).map(d10).sort()[0];
  const dated = f.versions.filter(v => v.status !== 'retired' && since(v) && since(v) <= D);
  const last = dated[dated.length - 1], ver = last ? last.v : null;
  // the yearly view shows a framework as ACTIVE if it was ever active in the year: an endorsed
  // version in force at any time in it (validity that ended during the year still counts)
  const S = D.slice(0, 4) + '-01-01';
  if(H.retired && H.ret_on && H.ret_on <= S) return ['retired', ver];
  if(last){
    const endorsed = dated.filter(v => v.status === 'endorsed' && v.valid_from && d10(v.valid_from) <= D);
    if(endorsed.some(v => !v.valid_until || d10(v.valid_until) >= S)) return ['active', endorsed[endorsed.length - 1].v];
    return [endorsed.length ? 'updating' : 'development', ver];
  }
  const s = lastAt(H.sh, D), sc = s ? s[1] : null;
  if(!sc || sc === 'pipeline' || sc === 'retired') return [null, null];
  return [f.versions.length ? 'development' : sc, null];   // its first version came later: being built
}
// an activation of an earlier framework that a distinct new one replaced (a.old: Somalia drought
// 2020, 2021 — dashboards.old_versions): a RETIRED framework's, counted on the retired layer only,
// never as the current framework's. A past year shows each pair as it stood then (statusAt: the
// old framework WAS the pair's framework in 2020), so there no activation is old.
const isOld = a => !!a.old && !pastY();
// the framework activations a pin's dots stand for: the year view's filter, as applyYear() counts
// them; a framework's since retired (a retired pair's, or a replaced framework's) while the retired
// layer is on, as flowActs counts them (D185) — a retired pair drawn on another layer has no dot
function dotActs(f){ const ret = !f.layers.includes('framework') && f.layers.includes('retired');
  return f.activations.filter(a => a.type === 'framework_aa' && (!(isOld(a) || ret) || LAYERS.retired)
  && (YEAR == null || String(a.date).slice(0, 4) === String(YEAR)) && actFundOK(a)); }
// ---------- flow figures: activations, money released, people reached (all 'to date', or in the year shown)
// What a pair contributes: its framework activations while its own framework layer is on, its
// ad hoc allocations while the ad hoc layer is on, and the activations of a framework since
// retired — a retired pair's, or a replaced framework's (isOld) — while the RETIRED layer is on
// (owner, 2026-11-03: the tiles "can follow the box ticking on and off now", all years ticking it
// on — yearLayers; D185, amending D150 for the map). A current pair that hosts a replaced
// framework is on both layers, its own activations stay current; in a past year isOld is false (the
// framework replaced since was current then). So a pair whose activations count is always listed
// in the table (fwRows: visLayer), and the tiles are the table's totals. Mirrored by _flow_acts() /
// tile_figures() in Python. LY: a layer set other than the one shown.
// The fund switch keeps the activations with money from a ticked fund (D201); anyFund: all of them.
function flowActs(f, LY, anyFund){
  LY = LY || LAYERS;
  const own = ['framework', 'retired'].find(k => f.layers.includes(k)), fwOn = !!(own && LY[own]);
  return f.activations.filter(a => (YEAR == null || String(a.date).slice(0, 4) === String(YEAR))
    && (a.type === 'adhoc_aa' ? !!LY.adhoc : (isOld(a) || own === 'retired') ? !!LY.retired : fwOn)
    && (anyFund || actFundOK(a)));
}
function flowFigures(fs, LY){ return flowFiguresOf(fs.flatMap(f => flowActs(f, LY))); }
function flowFiguresOf(acts){
  const rows = fundRows(acts.flatMap(a => a.funding || []));   // the ticked funds' money (D201)
  const sum = (xs, k) => xs.reduce((t, x) => t + (x[k] || 0), 0);
  // people reached: CERF's figures; an allocation drawn by two activations is counted once, on
  // the first (the others: shared); where CERF has no figure yet, the allocation's planned people
  // stand in (the estimate). Country and Regional Fund allocations report too late, so the people
  // they target count (owner, 2026-10-28), each allocation once — tile_figures() in Python
  const cerf = rows.filter(x => x.fund === 'cerf' && !x.shared), rep = cerf.filter(x => x.reached != null),
        tgt = cerf.filter(x => x.reached == null && x.planned);
  const seen = new Set(), pool = rows.filter(x => x.fund !== 'cerf' && !(x.code && seen.has(x.code)) && (seen.add(x.code), true)),
        ptgt = pool.filter(x => x.planned);
  return { n: acts.length, nAd: acts.filter(a => a.type === 'adhoc_aa').length,
           usd: sum(rows, 'usd'), usdCerf: sum(rows.filter(x => x.fund === 'cerf'), 'usd'),
           usdCbpf: sum(rows.filter(x => rowFund(x) === 'cbpf'), 'usd'), usdRhpf: sum(rows.filter(x => rowFund(x) === 'rhpf'), 'usd'),
           noUsd: acts.filter(a => !fundRows(a.funding || []).some(x => x.usd || x.shared)).length,
           reached: sum(rep, 'reached'), nRep: rep.length, nCerf: cerf.length, nInterim: rep.filter(x => x.interim).length,
           targeted: sum(tgt, 'planned'), nTgt: tgt.length,
           ptargeted: sum(ptgt, 'planned'), nPtgt: ptgt.length, nPool: pool.length,
           // money sent back after an activation stopped (already taken off usd), and amounts
           // entered before OneGMS recorded the allocation
           refund: sum(rows, 'refund'), prov: sum(rows.filter(x => x.prov), 'usd') };
}
// what the flow figures count under the layers shown, in words
function flowWhat(F){ return F.nAd === 0 ? 'framework activations' : F.nAd === F.n ? 'non-framework allocations' : 'framework activations and non-framework allocations'; }
// the tile's label for each of them, to date and in a year (spelled out: the page's translations
// are found by their literal text)
const WHAT_WHEN = {'framework activations': ['framework activations to date', 'framework activations in {0}'],
  'non-framework allocations': ['non-framework allocations to date', 'non-framework allocations in {0}'],
  'framework activations and non-framework allocations': ['framework activations and non-framework allocations to date', 'framework activations and non-framework allocations in {0}']};
const people = v => v >= 1e6 ? (v/1e6).toFixed(1) + 'M' : v >= 1e3 ? Math.round(v/1e3) + 'k' : String(Math.round(v));
// 'recent' = in the last RECENT_DAYS days, by the browser's clock (the page is static: one
// published weeks ago must not keep showing it on the build date). ONE rule for the pin's red
// ring, the frameworks table's chip and the what's-new box. Dates are partial ISO: a full date
// counts from that day (an activation's second recorded date sharpens a month-only one when it falls
// in that month); a month-only date counts from the 1st of the month (the owner's rule,
// 2026-10-27; it was the month's last day while the dot blinked); a year-only date is too coarse.
const RECENT_DAYS = 30;
// a partial ISO date -> [UTC day in ms, month only?]; null when coarser than a month
function dayOf(s){ s = String(s || ''); if(!/^\d{4}-\d{2}/.test(s)) return null;
  const full = /^\d{4}-\d{2}-\d{2}/.test(s);
  return [Date.UTC(+s.slice(0, 4), +s.slice(5, 7) - 1, full ? +s.slice(8, 10) : 1), !full]; }
function actDate(a){ const d = String(a.date || ''), k = String(a.exact_date || '');
  return d.length === 7 && k.length === 10 && k.startsWith(d) ? k : d; }   // only a month-only date is sharpened
// a partial ISO date's age in days, by the reader's calendar; null when too coarse
function ageOf(s){ const d = dayOf(s); if(!d) return null;
  const n = new Date(); return (Date.UTC(n.getFullYear(), n.getMonth(), n.getDate()) - d[0]) / 864e5; }
// within the last `days` days of the reader's today (a date still to come is not)
function inWindow(s, days = RECENT_DAYS){ const a = ageOf(s); return a != null && a >= 0 && a <= days; }
const isRecent = a => inWindow(actDate(a));
// '15 Oct' in the page's language; a month-only date shows the month alone ('Oct')
function shortDate(s){ const d = dayOf(s); if(!d) return String(s || '');
  return new Date(d[0]).toLocaleDateString({fr: 'fr-FR', es: 'es-ES'}[aaLang()] || 'en-GB',
    d[1] ? {month: 'short', timeZone: 'UTC'} : {day: 'numeric', month: 'short', timeZone: 'UTC'}); }
// the framework's most recent framework activation, when it is recent: the pin's red ring and
// the chip. Not the year filter's (a December activation is still recent in January); none in a
// past year's view, like the monitoring ring. A replaced framework's activations are not its own.
function recentAct(f){ if(pastY()) return null;
  return f.activations.filter(a => a.type === 'framework_aa' && !a.old && isRecent(a))
    .sort((a, b) => dayOf(actDate(b))[0] - dayOf(actDate(a))[0])[0] || null; }
function actLabel(a){ const d = actDate(a); return tr8(dayOf(d)[1] ? 'activated in {0}' : 'activated {0}', shortDate(d)); }
// the chip next to a status badge (frameworks table, panel): 'activated 15 Oct'
function actChip(f){ const a = recentAct(f); return a ? ` <span class='actchip'>${esc(actLabel(a))}</span>` : ''; }
function applyYear(){
  const Y = String(YEAR), D = dateY();
  Object.values(L).forEach(c => c.fws.forEach(f => {
    const B = LIVE.get(f); Object.assign(f, B); f.pre_drv = false; f.pre_apy = null; f.pre_fy = null;
    if(YEAR == null){   // all years, to today: a pair whose only non-framework money was pre-arranged and has ended has none today
      if(B.layers.includes('adhoc') && !B.n_adhoc && !preAdRows(f, true).length){
        f.layers = B.layers.filter(l => l !== 'adhoc'); f.layer = LAYER_ORDER.find(l => f.layers.includes(l)) || null; }
      return; }
    const acts = f.activations.filter(a => String(a.date).slice(0, 4) === Y), H = f.hist || {};
    f.n_act = acts.filter(a => a.type === 'framework_aa' && !isOld(a)).length; f.n_act_all = acts.length;
    f.n_adhoc = (H.adhoc || []).filter(y => String(y) === Y).length;
    const nPa = preAdRows(f, true).length;   // pre-arranged outside a framework, in place in the year (D223)
    let layers;
    if(!pastY()){ layers = B.layers.filter(l => l !== 'adhoc' || f.n_adhoc || nPa); }
    else {
      const [st, ver] = statusAt(f, D); layers = [];
      if(['active','updating','development'].includes(st)) layers.push('framework');
      if(st === 'retired') layers.push('retired');
      if(f.n_adhoc || nPa) layers.push('adhoc');
      if(f.tech && st) layers.push('tech');
      f.disp = st || (f.n_adhoc || nPa ? 'adhoc' : 'pipeline'); f.disp_label = DISPLABEL[f.disp] || f.disp;
      f.ring = null; f.current = ver; f.prearranged = null; f.pre_parts = null;   // a past year's figure has no split by fund
      const p = (H.pre || {})[Y]; f.pre_now = p ? p[0] : null; f.pre_drv = !!(p && p[1]); f.pre_apy = p && p[2] > 1 ? p[2] : null;
      f.pre_fy = p ? p[3] || {} : null;   // ... by the fund switch's boxes (D201)
      const cv = lastAt(H.cov, D); f.covered = cv ? cv[1] : null;
    }
    f.layers = layers; f.layer = LAYER_ORDER.find(l => layers.includes(l)) || null;
  }));
}
// the year in a deep link: the current year is the default and is left out; all years is 'all'
const yearTag = () => YEAR == null ? 'all' : YEAR === YEARS.now ? '' : String(YEAR);
function hashFor(parts){ const p = parts.filter(Boolean).join('/'), y = yearTag();
  return p ? p + (y ? '|' + y : '') : y; }
function syncYearUI(){
  document.querySelectorAll('#yearbar button').forEach(b => { const on = b.dataset.y === (YEAR == null ? '' : String(YEAR));
    b.classList.toggle('on', on); b.setAttribute('aria-pressed', on ? 'true' : 'false'); });
  const n = document.getElementById('yearnote'), ni = document.getElementById('yearnote-i');
  if(n){ n.classList.toggle('off', !pastY()); if(pastY()) n.removeAttribute('aria-hidden'); else n.setAttribute('aria-hidden', 'true'); }
  // the tip is the aria-label, which the language switch translates
  if(ni){ ni.dataset.tip = ni.getAttribute('aria-label'); if(pastY()) ni.tabIndex = 0; else ni.removeAttribute('tabindex'); }
}
// ---------- the tiles keep one height (owner, 2026-10-30: "I just don't like the map jumping"):
// each tile, and the caption, gets the tallest height it takes over every layer set and every
// year, measured in one go before the browser paints (nothing flickers) — and again after a
// resize, a language switch or the fonts arriving. Switching a layer or a year then moves nothing.
function lockTiles(){
  const g = document.getElementById('gtiles'); if(!g || !g.offsetParent) return;
  const kids = [...g.children], mx = new Map(kids.map(k => [k, 0]));
  const L0 = {...LAYERS}, F0 = {...FUNDS}, Y0 = YEAR, I0 = state.iso;
  const long = Object.keys(L).sort((a, b) => tr8(L[b].name).length - tr8(L[a].name).length)[0];
  const take = () => kids.forEach(k => mx.set(k, Math.max(mx.get(k), Math.ceil(k.getBoundingClientRect().height))));   // up, not to the nearest: a fraction of a pixel moved the map (D267)
  g.classList.add('measuring');
  try {
    // every fund ticked: the tallest tiles (the 'not split by fund' bullet), whatever the reader has ticked
    Object.assign(FUNDS, {cerf: true, cbpf: true, rhpf: true});
    for(let y = YEARS.first; y <= YEARS.now + 1; y++){
      YEAR = y > YEARS.now ? null : y; applyYear();
      for(let m = 0; m < 8; m++){
        LAYERS.framework = !!(m & 1); LAYERS.adhoc = !!(m & 2); LAYERS.retired = !!(m & 4);
        state.iso = null; updateTiles(); take(); }
      Object.assign(LAYERS, L0); state.iso = long; updateTiles(); take();   // a country open: the tiles greyed
      // ... and the fund switch's longest words in it (D201); fewer funds only take bullets away
      Object.assign(FUNDS, {cerf: false, cbpf: true, rhpf: true}); updateTiles(); take();
      Object.assign(FUNDS, {cerf: true, cbpf: true, rhpf: true});
    }
  } finally {
    Object.assign(LAYERS, L0); Object.assign(FUNDS, F0); YEAR = Y0; state.iso = I0; applyYear(); updateTiles();
    g.classList.remove('measuring');
  }
  kids.forEach(k => { k.style.minHeight = mx.get(k) + 'px'; });
}
let lockT = null;
window.addEventListener('resize', () => { clearTimeout(lockT); lockT = setTimeout(lockTiles, 200); });
// all years, to today ticks the retired layer on (owner, 2026-11-03: "automatically tick ON the
// 'retired' box when we select all years to today on the map, to make sure that the table shows
// the retired versions too which should still count towards the total disbursed"; D185). Only
// on: the reader may untick it, and another year leaves it as it is
function yearLayers(){ if(YEAR == null) LAYERS.retired = true; }
function setYear(y){
  YEAR = (y === '' || y == null) ? null : +y; yearLayers(); applyYear(); syncYearUI();
  if(state.iso){ state.ver = null; if(state.hz && !c_has(state.iso, state.hz)) state.hz = null; }
  applyLayers();
  const h = hashFor(state.iso ? [state.iso, state.hz, state.ver] : []);
  history.replaceState(null, '', location.pathname + (h ? '#' + h : ''));
}
function c_has(iso, hz){ const f = L[iso].fws.find(x => x.hazard === hz); return !!(f && f.layers.length); }
document.querySelectorAll('#yearbar button').forEach(b => b.addEventListener('click', () => setYear(b.dataset.y)));
// a past year is reconstructed: the note beside the years says so, once (D264; each status and
// figure carried a mark of its own before)

function money(v){ return v==null ? '—' : v>=1e6 ? '$'+(v/1e6).toFixed(v>=1e7?0:1)+'M' : v>=1e3 ? '$'+Math.round(v/1e3)+'k' : '$'+Math.round(v); }
// a money tile's figure: whole millions, but $3.3M under $10M (a single fund's total, D201) — _tile_money()
const tileMoney = v => v > 0 && v < 1e7 ? money(v) : '$' + Math.round(v / 1e6) + 'M';
function num(v){ return v==null ? '—' : Math.round(v).toLocaleString('en-US'); }   // one number format in every language
function esc(s){ return s==null ? '' : String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;'); }
const SPLIT = `linear-gradient(135deg,${'#0074B7'} 0 50%,${'#64BDEA'} 50% 100%)`;   // 'being updated': half active, half development
function bgFor(st){ return st==='updating' ? SPLIT : (COLOR[st] || COLOR.development); }
// pin background for a pair given the layer it is drawn on
function pinStyle(f){ const l = visLayer(f) || f.layer;
  if(l==='framework') return {bg: bgFor(f.disp), cls: f.disp==='updating' ? 'upd' : f.disp==='development' ? 'dev' : ''};
  if(l==='tech') return {bg: '#FFFFFF', cls: 'tech'};
  return {bg: LAYER_COLOR[l], cls: l}; }
function techBadge(){ return `<span class='badge b-tech'>${esc(tr8('technical support'))}</span>`; }
function badge(st, label){ st = st || 'development';
  const cls = st==='active' ? 'endorsed' : st==='updating' ? 'updating' : st==='retired' ? 'retired' : st==='adhoc' ? 'adhoc' : st==='pipeline' ? 'pipeline' : 'development';
  return `<span class='badge b-${cls}'>${esc(tr8(label || DISPLABEL[st] || 'not recorded'))}</span>`; }   // never the code
function verBadge(st){ st=st||''; const m = {endorsed:'endorsed', superseded:'superseded', development:'development', 'pre-development':'pre-development', retired:'retired'};
  const lbl = {development:'in development', 'pre-development':'pre-development'}[st] || st || '?';
  return `<span class='badge b-${m[st]||'retired'}'>${esc(tr8(lbl))}</span>`; }
function hzColor(h){ return HAZ[h] || '#737373'; }
// a pin: status colour, the amber ring in its monitoring season, the red ring for 30 days after
// a framework activation (recentAct: static, so a screenshot keeps it — the dot no longer blinks)
function iconHTML(f, extra=''){ const ps = pinStyle(f), n = dotActs(f).length;
  const ttl = tr8(n > 1 ? '{0} activations' : '{0} activation', n);
  return `<span class='iconbox ${f.ring==='now'?'able-now':''} ${recentAct(f)?'act-recent':''} ${ps.cls} ${extra}' style='background:${ps.bg}' data-hz='${f.hazard}'>`
  + `<svg viewBox='${(GLYPH[f.glyph]||GLYPH.other)[0]}' class='hz' aria-hidden='true'>${(GLYPH[f.glyph]||GLYPH.other)[1]}</svg>`
  + (n ? `<span class='actdots' aria-hidden='true' title='${ttl}'>${'<span class="actdot"></span>'.repeat(Math.min(n, 16))}</span>` : '') + `</span>`; }
// ---------- projections
// World: Equal Earth (UN GA A/80/L.104, Sep 2026), centred on EE.lam0, fitted to the view box.
// Country: local equirectangular fit (cos-lat corrected). Zooming MORPHS one into the other.
const EEA = {A1:1.340264, A2:-0.081106, A3:0.000893, A4:0.003796}, SQ3 = Math.sqrt(3), D2R = Math.PI/180;
const EEK = VB.w / (EEBOX[2]-EEBOX[0]);
function eeRaw(lon, lat){
  let lam = ((lon - EE.lam0 + 540) % 360 - 180) * D2R;
  const th = Math.asin(SQ3/2 * Math.sin(lat*D2R)), t2 = th*th, t6 = t2*t2*t2;
  const x = 2*SQ3*lam*Math.cos(th) / (3*(9*EEA.A4*t6*t2 + 7*EEA.A3*t6 + 3*EEA.A2*t2 + EEA.A1));
  const y = th*(EEA.A4*t6*t2*th + EEA.A3*t6*th + EEA.A2*t2*th + EEA.A1);
  return [x, -y];
}
function worldProj(lon, lat){ const [x,y] = eeRaw(lon, lat); return [(x-EEBOX[0])*EEK, (y-EEBOX[1])*EEK]; }
// the zoomed view is a SQUARE of the world view's height (the card keeps its height, the
// sidebar takes the freed width); the local projection fits the country into that square
function localProj(b){
  const S = VB.h, lat0 = (b[1]+b[3])/2, cosf = Math.max(.35, Math.cos(lat0*D2R));
  const bw = Math.max((b[2]-b[0])*cosf, .01), bh = Math.max(b[3]-b[1], .01);
  const s = Math.min(S/(bw*1.25), S/(bh*1.25), S/EE.smax), cx = (b[0]+b[2])/2;
  return (lon, lat) => [S/2 + (((lon-cx+540)%360)-180)*cosf*s, S/2 - (lat-lat0)*s];
}
function setViewW(w){ svg.setAttribute('viewBox', `0 0 ${w.toFixed(1)} ${VB.h}`); }
// the card's height is the world view's height for the current width; it never changes
// while zooming (the map goes square and the sidebar takes the rest)
const isMobile = () => window.matchMedia('(max-width: 760px)').matches;
function fixHeight(){
  const w = maprow.getBoundingClientRect().width;
  // phones: the map is full width — world view at the world aspect, zoomed view square
  if(isMobile()){ maprow.style.setProperty('--maph', Math.round(state.iso ? w : w * VB.h / VB.w) + 'px'); return; }
  if(state.iso) return;
  maprow.style.setProperty('--maph', Math.round(w * VB.h / VB.w) + 'px');
}
// the hazard's name beside a pin; technical support for no specific hazard has none (D219): its open ring stands alone
function hlab(f){ return f.general ? '' : `<span class='hlab'>${esc(tr8(f.hz_label))}</span>`; }
// phones: callouts are unusable at 350 px, so the panel lists the countries instead
function renderWorldList(){
  const rows = Object.entries(L).filter(([iso,c]) => vis(c).length).sort((a,b)=>tr8(a[1].name).localeCompare(tr8(b[1].name))).map(([iso,c]) =>
    `<div class='fcardx wl' data-iso='${iso}' role='button' tabindex='0' style='--hz:${hzColor(vis(c)[0].hazard)}' onclick='selectCountry("${iso}", null, null, {focus: true})'>
      <div class='fhead'><b>${esc(tr8(c.name))}</b><span class='muted'>${nounCount(vis(c))}</span></div>
      <div class='wl-pins'>${vis(c).map(f=>`<span class='wl-pin'>${iconHTML(f)}${f.general ? `<span class='sr'>${esc(tr8(f.hz_label))}</span>` : hlab(f)} ${f.general ? techBadge() : badge(f.disp)}${actChip(f)}</span>`).join('')}</div>
    </div>`).join('');
  side.innerHTML = `<div class='muted' style='margin:2px 0 8px'>${esc(tr8('Tap a country to zoom in.'))}</div><div class='fwlist'>${rows}</div>`;
}
// phones, world view: the world at 332 px is ~135 px tall, too small to tap. The overview draws the
// part of the world the portfolio covers in two stacked panels, split at 55°E (Americas · Africa ·
// Yemen | Asia · Pacific): each about twice the scale. Tap a country -> the usual zoomed view.
const ov = document.getElementById('mapov');
let OVBOX = null, OVPATHS = null;
function ovBoxes(){   // the two panels' view boxes, from every country the map can show (any year, any layer)
  if(OVBOX) return OVBOX;
  const cut = worldProj(55, 10)[0], pad = 14, G = [[], []];
  Object.values(L).forEach(c => {
    if(!c.lbbox || !c.fws.some(f => ((LIVE.get(f) || f).layers || []).length)) return;
    const b = c.lbbox; let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
    for(let i = 0; i <= 8; i++) for(let j = 0; j <= 8; j++){
      const q = worldProj(b[0] + (b[2]-b[0])*i/8, b[1] + (b[3]-b[1])*j/8);
      x0 = Math.min(x0, q[0]); x1 = Math.max(x1, q[0]); y0 = Math.min(y0, q[1]); y1 = Math.max(y1, q[1]); }
    G[(x0 + x1)/2 < cut ? 0 : 1].push([x0, y0, x1, y1]); });   // by place on the map (Tonga sits right of Fiji)
  OVBOX = G.map(g => { const x0 = Math.min(...g.map(b=>b[0])) - pad, y0 = Math.min(...g.map(b=>b[1])) - pad;
    return [x0, y0, Math.max(...g.map(b=>b[2])) + pad - x0, Math.max(...g.map(b=>b[3])) + pad - y0]; });
  return OVBOX;
}
function buildOverview(){
  const on = isMobile() && !state.iso;
  mapbox.classList.toggle('ov', on);
  if(!on){ ov.innerHTML = ''; return; }
  if(!OVPATHS) OVPATHS = Object.entries(WORLD).map(([iso, c]) => {   // each country once: its path and its box
    let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
    c.r.forEach(r => r.forEach(([lon, lat]) => { const q = worldProj(lon, lat);
      x0 = Math.min(x0, q[0]); x1 = Math.max(x1, q[0]); y0 = Math.min(y0, q[1]); y1 = Math.max(y1, q[1]); }));
    return {iso, d: ringsD(c.r, worldProj), b: [x0, y0, x1, y1]}; });
  const w = ov.clientWidth || mapbox.clientWidth || 330;
  ov.innerHTML = ovBoxes().map(([x, y, bw, bh], i) => {
    const r = 3.6 * bw / w;   // a dot of about 3.6 px whatever the panel's scale
    const paths = OVPATHS.filter(o => o.b[2] > x && o.b[0] < x + bw && o.b[3] > y && o.b[1] < y + bh)
      .map(o => `<path class='cty${L[o.iso] && vis(L[o.iso]).length ? ' on' : ''}${WORLD[o.iso].x ? ' xa' : ''}' data-iso='${o.iso}' d='${o.d}'/>`).join('') + linesHTML();
    const dots = Object.entries(L).filter(([iso, c]) => c.centroid && vis(c).length).map(([iso, c]) => {
      const q = worldProj(c.centroid[1], c.centroid[0]);
      return `<circle class='ovdot' data-iso='${iso}' cx='${q[0].toFixed(1)}' cy='${q[1].toFixed(1)}' r='${r.toFixed(2)}'/>`; }).join('');
    return `<svg viewBox='${x.toFixed(1)} ${y.toFixed(1)} ${bw.toFixed(1)} ${bh.toFixed(1)}' role='img' aria-label='${esc(tr8(i ? 'Asia and the Pacific' : 'The Americas, Africa and Yemen'))}'>${paths}${dots}</svg>`;
  }).join('');
}
ov.addEventListener('click', ev => { const t = ev.target.closest('[data-iso]'), c = t && L[t.dataset.iso];
  if(c && vis(c).length) selectCountry(t.dataset.iso, null, null, {focus: true}); });
let P = worldProj;                                    // projection the country layers use
function ringsD(rings, proj=P){ let d=''; for(const r of rings){ let first=true; for(const [x,y] of r){ const q=proj(x,y); d += (first?'M':'L') + q[0].toFixed(1) + ',' + q[1].toFixed(1); first=false; } d+='Z'; } return d; }
// the UN's boundary lines over the shapes (D262): a shape's own edge is drawn only as a
// coastline, so under a dashed or dotted line a wider stroke of the land's colour first covers
// the two shapes' edges, and the line reads dashed or dotted, never solid
function lineD(l){ let d = ''; l.forEach(([x, y], i) => { const q = worldProj(x, y); d += (i ? 'L' : 'M') + q[0].toFixed(1) + ',' + q[1].toFixed(1); }); return d; }
// the underlay of a dashed line is white where the areas on both its sides are white, else grey
let WLD = null, WLC = null;
const shownIso = iso => !!(L[iso] && vis(L[iso]).length);
function linesHTML(){
  if(!WLD){ WLD = Object.fromEntries(Object.entries(WLINES).map(([t, ls]) => [t, ls.map(lineD).join('')])); WLC = WLINES['3'].map(lineD); }
  return WLC.map((d, i) => `<path class='blx${WSIDES[i].every(shownIso) ? ' w' : ''}' data-s='${WSIDES[i].join(' ')}' d='${d}'/>`).join('')
       + (WLD['4'] ? `<path class='blx' d='${WLD['4']}'/>` : '')
       + Object.entries(WLD).map(([t, d]) => d ? `<path class='bl bl${t}' d='${d}'/>` : '').join('');
}
function kpx(){ return svg.getBoundingClientRect().width / VB.w; }
function toPx(lon, lat){ const [x,y]=worldProj(lon,lat), k=kpx(); return [x*k, y*k]; }

// ---------- world base: rings projected in the browser; precomputed for morphing
const WP = {};   // iso -> {el, w: Float64Array (world coords), n: ring lengths}
function buildWorld(){
  let html = '';
  for(const [iso, c] of Object.entries(WORLD)) html += `<path class='cty${c.on?' on':''}${c.x?' xa':''}' data-iso='${iso}' d='${ringsD(c.r, worldProj)}'/>`;
  world.innerHTML = html;
  document.getElementById('wlines').innerHTML = linesHTML();
  for(const [iso, c] of Object.entries(WORLD)){
    const n = c.r.reduce((s,r)=>s+r.length, 0), w = new Float64Array(n*2); let k = 0;
    for(const r of c.r) for(const [lon,lat] of r){ const q = worldProj(lon,lat); w[k++]=q[0]; w[k++]=q[1]; }
    WP[iso] = { el: world.querySelector(`.cty[data-iso='${iso}']`), w, lens: c.r.map(r=>r.length) };
  }
}
function pathFrom(coords, lens){ let d='', k=0; for(const n of lens){ for(let i=0;i<n;i++){ d += (i?'L':'M') + coords[k].toFixed(1) + ',' + coords[k+1].toFixed(1); k+=2; } d+='Z'; } return d; }
// morph the whole base between two projections (t: 0 = from, 1 = to), only for shapes that
// can be on screen in either state — everything else is parked off-canvas
function morphWorld(fromP, toP, t){
  for(const [iso, c] of Object.entries(WORLD)){
    const wp = WP[iso]; if(!wp) continue;
    if(!wp.to){ const n = wp.w.length, a = new Float64Array(n); let k=0; for(const r of c.r) for(const [lon,lat] of r){ const q = toP(lon,lat); a[k++]=q[0]; a[k++]=q[1]; } wp.to = a;
      let minx=1e9,maxx=-1e9,miny=1e9,maxy=-1e9; for(let i=0;i<n;i+=2){ if(a[i]<minx)minx=a[i]; if(a[i]>maxx)maxx=a[i]; if(a[i+1]<miny)miny=a[i+1]; if(a[i+1]>maxy)maxy=a[i+1]; }
      // shapes that end up far away, or blown up to many times the canvas (a continent-sized
      // neighbour at island zoom), would sweep across the view as bands: park them instead
      wp.vis = !(maxx < -VB.w || minx > 2*VB.w || maxy < -VB.h || miny > 2*VB.h)
            && (maxx-minx) < 2.5*VB.w && (maxy-miny) < 2.5*VB.h; }
    if(!wp.vis){ wp.el.style.display = 'none'; continue; }
    wp.el.style.display = '';
    const a = wp.w, b = wp.to, n = a.length, out = new Float64Array(n);
    for(let i=0;i<n;i++) out[i] = a[i] + (b[i]-a[i])*t;
    wp.el.setAttribute('d', pathFrom(out, wp.lens));
  }
}
function resetWorld(){ for(const wp of Object.values(WP)){ wp.el.style.display=''; wp.el.setAttribute('d', pathFrom(wp.w, wp.lens)); wp.to = null; } }

// ---------- zoom: a projection morph (world -> local), eased, hidden-tab safe; none for a reader
// who asks for reduced motion (WCAG 2.3.3)
const RM = window.matchMedia('(prefers-reduced-motion: reduce)');
let animId = null, animSeq = 0, zoomTarget = null, inflight = null;
function finishInflight(){ if(!inflight) return; const a = inflight; inflight = null; if(animId){ cancelAnimationFrame(animId); animId = null; } a.step(1); a.done && a.done(); }
function animate(ms, step, done){
  finishInflight();                                   // a click mid-animation snaps the old one to its end first
  const seq = ++animSeq, t0 = performance.now(), ease = x => x<.5 ? 4*x*x*x : 1 - Math.pow(-2*x+2, 3)/2;
  inflight = {step, done};
  const end = () => { if(inflight && inflight.step === step){ inflight = null; animId = null; done && done(); } };
  if(document.hidden || RM.matches){ step(1); end(); return; }   // reduced motion: no morph
  function frame(now){ if(seq !== animSeq) return; const k = Math.min(1, (now-t0)/ms); step(ease(k)); if(k<1) animId = requestAnimationFrame(frame); else end(); }
  animId = requestAnimationFrame(frame);
  setTimeout(()=>{ if(seq===animSeq && animId){ cancelAnimationFrame(animId); animId=null; step(1); end(); } }, ms+120);
}
// the map column and the view box shrink together from the SAME eased value: because the
// card height equals width x VB.h/VB.w, their ratio — the on-screen scale — stays constant
// for the whole animation, so nothing lurches while the sidebar opens
function colAt(t){
  if(isMobile()) return;
  const w0 = maprow._w0, h = parseFloat(getComputedStyle(maprow).getPropertyValue('--maph'));
  maprow.style.transition = 'none';
  maprow.style.gridTemplateColumns = `${(w0 + (h - w0)*t).toFixed(1)}px minmax(0,1fr)`;
  maprow.style.gap = `${(16*t).toFixed(1)}px`;
}
function colDone(){ maprow.style.transition = ''; maprow.style.gridTemplateColumns = ''; maprow.style.gap = ''; }
function zoomTo(bbox, done){
  const to = localProj(bbox); zoomTarget = bbox;
  for(const wp of Object.values(WP)) wp.to = null;
  P = to;
  if(!maprow.classList.contains('open') || !maprow._w0) maprow._w0 = maprow.getBoundingClientRect().width;
  svg.classList.add('zooming');
  animate(1050, t => { morphWorld(worldProj, to, t); world.style.opacity = 1 - 0.75*t; setViewW(VB.w + (VB.h - VB.w)*t); colAt(t); },
          () => { svg.classList.remove('zooming'); svg.classList.add('zoomed'); world.style.opacity = ''; setViewW(VB.h); colDone(); done && done(); });
}
function zoomOut(done){
  const from = P; if(from === worldProj){ done && done(); return; }
  svg.classList.remove('zoomed'); svg.classList.add('zooming');
  // reuse the stored target coords: morph back from local (t=1) to world (t=0)
  animate(850, t => { morphWorld(worldProj, from, 1 - t); world.style.opacity = 0.25 + 0.75*t; setViewW(VB.h + (VB.w - VB.h)*t); colAt(1 - t); },
          () => { resetWorld(); P = worldProj; zoomTarget = null; svg.classList.remove('zooming'); world.style.opacity = ''; setViewW(VB.w); colDone(); maprow.classList.remove('open'); done && done(); });
}

// ---------- admin layers (country view)
async function loadGeo(iso){
  if(GEO[iso] !== undefined) return GEO[iso];
  try { const r = await fetch(`adm-${iso}.json`); GEO[iso] = r.ok ? await r.json() : null; }
  catch(e){ GEO[iso] = null; }
  return GEO[iso];
}
// lighter shades of a hazard colour for the tiers of one framework (t: 0 = full, 1 = lightest)
function shade(hex, t){ const n = parseInt(hex.slice(1),16), r=n>>16, g=(n>>8)&255, b=n&255, k = 0.55*t;
  return '#' + [r,g,b].map(v => Math.round(v + (255-v)*k).toString(16).padStart(2,'0')).join(''); }
// diagonal stripes alternating the colours of the tiers that share an area
function hatchId(cols){
  const id = 'hatch-' + cols.map(c=>c.slice(1)).join('-'); const hzs = cols;
  let defs = svg.querySelector('defs'); if(!defs){ defs = document.createElementNS(NS,'defs'); svg.insertBefore(defs, svg.firstChild); }
  if(!defs.querySelector('#'+id)){
    const n = hzs.length, w = 4.5;
    const pat = document.createElementNS(NS,'pattern');
    pat.setAttribute('id', id); pat.setAttribute('patternUnits','userSpaceOnUse'); pat.setAttribute('width', w*n); pat.setAttribute('height', w*n);
    pat.setAttribute('patternTransform','rotate(45)');
    hzs.forEach((h,i)=>{ const r = document.createElementNS(NS,'rect'); r.setAttribute('x', i*w); r.setAttribute('y', 0); r.setAttribute('width', w); r.setAttribute('height', w*n); r.setAttribute('fill', h); pat.appendChild(r); });
    defs.appendChild(pat);
  }
  return id;
}
function drawAdmin(iso, fade){
  const g = GEO[iso]; adm.innerHTML=''; if(fade) adm.classList.remove('show');
  if(!g) return;
  const c = L[iso];
  let html = '';
  (g.nb||[]).forEach(n => html += `<path class='nb' d='${ringsD(n.r)}'/>`);   // a neighbour: no name on hover (D263)
  if(g.adm0.length) html += `<path class='a0' d='${ringsD(g.adm0)}'/>`;
  g.adm1.forEach(a => html += `<path class='a1' data-n='${esc(a.n)}' d='${ringsD(a.r)}'/>`);

  // one entry per framework tier: {hz, label, color, pcodes, rest}
  const targets = state.hz ? c.fws.filter(f=>f.hazard===state.hz) : vis(c);
  const tiers = [];
  targets.forEach(f => {
    const v = f.versions.find(x => x.v === (state.hz && state.ver ? state.ver : f.current));
    if(!v || !v.scope) return;
    const ts = (v.scope.tiers && v.scope.tiers.length) ? v.scope.tiers
             : [{label:null, pcodes:v.scope.pcodes, rest:!!v.scope.national}];
    ts.forEach((t, i) => tiers.push({hz:f.hazard, hzl:tr8(f.hz_label), label:t.label, pcodes:t.pcodes||[], rest:!!t.rest, whole:!!t.whole,
      color: shade(hzColor(f.hazard), ts.length > 1 ? i/(ts.length-1) : 0)}));
  });
  // country-wide tiers (national trigger, 'all other provinces', unmapped zone): a wash under everything
  const rests = tiers.filter(t => t.rest);
  rests.forEach(t => { if(g.adm0.length) html += `<path class='nat' fill='${t.color}' d='${ringsD(g.adm0)}'/>`; });
  // areas: collect every tier covering each admin area; a national tier covers them all
  const paint = {};
  tiers.filter(t => !t.rest).forEach(t => t.pcodes.forEach(p => (paint[p] ??= []).push(t)));
  let multi = false;
  Object.entries(paint).forEach(([p, ts]) => {
    const a = g.areas[p]; if(!a) return;
    const cover = [...ts, ...rests.filter(r => !ts.some(t => t.hz === r.hz))];   // other hazards' national tiers
    const fill = cover.length > 1 ? `url(#${hatchId(cover.map(t=>t.color))})` : cover[0].color;
    if(cover.length > 1) multi = true;
    // the same hazard's whole-country tier covers the area too (Vanuatu's observational trigger): named on hover, not striped
    const also = rests.filter(r => r.whole && ts.some(t => t.hz === r.hz));
    html += `<path class='sc' fill='${fill}' data-n='${esc(a.n)}' data-hz='${esc([...cover, ...also].map(t=>t.hzl + (t.label?` (${t.label})`:'')).join(' + '))}' d='${ringsD(a.r)}'/>`;
  });
  adm.innerHTML = html;
  if(fade) void adm.getBoundingClientRect();
  adm.classList.add('show');
  legend.innerHTML = `<b>${esc(tr8(c.name))}</b><br>` + tiers.map(t =>
      `<span class='sq' style='background:${t.color}'></span>${esc(t.hzl)}${t.label?` — ${esc(t.label)}`:''}${t.rest?' ' + esc(tr8('(whole country)')):''}<br>`).join('');
  placeLegend();
}

// ---------- where the legend goes (owner, 2026-10-30: "when you zoom in, sometimes the legend covers
// some things"). A map narrower than LEGEND_OVER px has no room for it: it sits under the map
// (decided by width only, so toggling a layer never moves the page). Over a zoomed country it
// takes the corner the country leaves clearest; over the world, the bottom left as before.
const LEGEND_OVER = 1100;
function legendHome(){
  const below = maprow.getBoundingClientRect().width < LEGEND_OVER;
  if(!below){ if(legend.parentNode !== mapbox) mapbox.appendChild(legend); }
  else if(isMobile()){ if(mapbox.nextElementSibling !== legend) mapbox.after(legend); }   // a phone: right under the map, above the panel
  else if(maprow.lastElementChild !== legend) maprow.appendChild(legend);                 // the grid's next row, under the map's column
  legend.classList.toggle('below', below);
}
function placeLegend(){
  legend.classList.remove('lg-tr', 'lg-br', 'lg-tl');
  maprow.classList.toggle('cview', !!state.iso);
  if(legend.classList.contains('below') || !state.iso || !svg.classList.contains('zoomed')) return;
  const m = mapbox.getBoundingClientRect(), r = legend.getBoundingClientRect(), w = r.width + 12, h = r.height + 12;
  const bb = back.hidden ? 0 : back.getBoundingClientRect().bottom - m.top;
  // how much of the map a box would cover: the country's own areas and its pins, sampled on a grid
  // each shape's screen-to-map transform once (an admin-2 country has hundreds of shapes)
  const shapes = [...adm.querySelectorAll('path:not(.nb)')].map(p => [p, p.getScreenCTM()]).filter(([, M]) => M).map(([p, M]) => [p, M.inverse()]), pins = [...mapbox.querySelectorAll('.iconbox')].filter(e => !e.closest('.hide')).map(e => e.getBoundingClientRect());   // the world's callouts stay in the page, hidden
  const cover = (x0, y0) => { let n = 0;
    for(let i = 0; i < 16; i++) for(let j = 0; j < 8; j++){
      const x = x0 + (i + .5) * w / 16, y = y0 + (j + .5) * h / 8;
      if(pins.some(p => x >= p.left && x <= p.right && y >= p.top && y <= p.bottom)){ n += 3; continue; }
      if(shapes.some(([p, I]) => p.isPointInFill(new DOMPoint(x, y).matrixTransform(I)))) n++;
    }
    return n; };
  // the bottom left, where it always was, unless another corner covers less of the country
  let best = '', low = cover(m.left, m.bottom - h);
  for(const [k, x, y] of [['lg-br', m.right - w, m.bottom - h], ['lg-tr', m.right - w, m.top], ['lg-tl', m.left, m.top + bb]]){
    const v = cover(x, y); if(v < low){ low = v; best = k; } }
  if(best) legend.classList.add(best);
}

// ---------- world legend. Each status and layer carries a one-sentence definition (owner,
// 2026-10-27: they replace the status diagram), shown on hover, focus or tap like the tiles' notes
// and read out by screen readers (a hidden copy in the entry; the layer rows' 'i' is a role=note)
const LDEF = {
  active: () => tr8('The most recent version is endorsed, still valid and has not fully triggered (a partial trigger of independent windows keeps it active).'),
  updating: () => tr8('A framework that is currently being improved, including based on learning or the need to reconfirm pre-arranged financing.'),
  development: () => tr8('No endorsed version yet: the framework is being built for the first time.'),
  framework: () => tr8('Every framework whose status is active, being updated or in development.'),
  adhoc: () => tr8('Countries and hazards with anticipatory-action money outside a framework: released, or pre-arranged and not yet released.'),
  retired: () => tr8("Frameworks flagged retired, drawn in grey so past coverage can be compared with today's."),
  tech: () => tr8('Countries where OCHA supports coordinated anticipatory action but neither leads the effort nor provides pre-arranged financing.'),   // the AA team's wording (review, 2026-11-10)
  funds: () => tr8('CERF: the Central Emergency Response Fund. CBPF: the country-based pooled funds. RHPF: the regional humanitarian pooled funds, through their country windows. Untick a fund to leave its money out of the figures, the table and the country panels; a pin with no money from a fund still ticked leaves the map (technical support stays). With all three ticked, frameworks with no money recorded yet are shown too, and money not split by fund counts.')};
const defSpan = (k, inner) => `<span class='hasdef' tabindex='0' data-tip='${esc(LDEF[k]())}'>${inner}<span class='sr'>: ${esc(LDEF[k]())}</span></span>`;
const defInfo = k => `<span class='info' tabindex='0' role='note' aria-label='${esc(LDEF[k]())}' data-tip='${esc(LDEF[k]())}'>i</span>`;
function worldLegend(){
  const all = Object.values(L).flatMap(c=>c.fws), shown = all.filter(f=>visLayer(f));
  const onLayer = k => all.filter(f=>f.layers.includes(k));
  const n = k => onLayer('framework').filter(f=>f.disp===k).length;
  const nAct = flowFigures(all).n, nNow = shown.filter(f=>f.ring==='now').length;
  const nRec = shown.filter(f => recentAct(f)).length;   // frameworks with the red ring
  const swatch = { framework: `<span class='dot' style='background:${COLOR.active}'></span>`, adhoc: `<span class='dot' style='background:${LAYER_COLOR.adhoc}'></span>`,
                   retired: `<span class='dot' style='background:${LAYER_COLOR.retired}'></span>`, tech: `<span class='dot dot-hollow'></span>` };
  const lab = k => k === 'framework' && pastY() ? tr8('Frameworks at the end of {0}', YEAR) : k === 'adhoc' && YEAR != null ? tr8('Non-framework allocations in {0}', YEAR) : tr8(LAYER_LABEL[k]);
  // the definition's 'i' sits outside the <label>: a tap on it must not switch the layer
  const row = k => `<div class='lrow'><label><input type='checkbox' ${LAYERS[k]?'checked':''} onchange='setLayer("${k}", this.checked)'>${swatch[k]}${lab(k)} <span class='cnt'>${onLayer(k).length}</span></label>${defInfo(k)}</div>`;
  const st = `<div class='lsub${LAYERS.framework?'':' off'}'>`
    + defSpan('active', `<span class='dot' style='background:${COLOR.active}'></span>${esc(tr8('Active'))} <span class='cnt'>${n('active')}</span>`)
    + defSpan('updating', `<span class='dot' style='background:${SPLIT}'></span>${esc(tr8('Being updated'))} <span class='cnt'>${n('updating')}</span>`)
    + defSpan('development', `<span class='dot dot-dev' style='background:${COLOR.development}'></span>${esc(tr8('In development'))} <span class='cnt'>${n('development')}</span>`) + `</div>`;
  // the fund switch (D201): beside each fund, how many of the pairs the layers draw have money from
  // it (on a layer drawn, in the year shown), whatever the other boxes say
  const drawnL = f => LAYER_ORDER.filter(l => l !== 'tech' && LAYERS[l] && f.layers.includes(l));
  const nFund = k => all.filter(f => drawnL(f).some(l => fundsOf(f, l).has(k))).length;
  const fbox = k => `<label><input type='checkbox' ${FUNDS[k]?'checked':''} onchange='setFund("${k}", this.checked)'>${FUND_LABEL[k]} <span class='cnt'>${nFund(k)}</span></label>`;
  const fundctl = `<div class='layerctl fundctl' role='group' aria-label='${esc(tr8('Funds'))}'><div class='lrow'><span class='lhead'>${esc(tr8('Funds'))}</span>`
    + FKEYS.map(fbox).join('') + defInfo('funds') + `</div></div>`;
  legend.innerHTML = `<div class='layerctl' role='group' aria-label='${esc(tr8('Map layers'))}'>` + row('framework') + st + row('adhoc') + row('retired') + row('tech') + `</div>` + fundctl
    + `<div class='lsub'><span><span class='dot' style='background:#ED1847'></span>${esc(YEAR != null ? tr8('Activations in {0}', YEAR) : tr8('Activations'))} <span class='cnt'>${nAct}</span></span>`
    + (pastY() ? '' : `<span><span class='dot' style='background:#FFFFFF;border:3px solid #ED1847;box-sizing:border-box'></span>${esc(tr8('Activated in the last {0} days', RECENT_DAYS))} <span class='cnt'>${nRec}</span></span>`
      + `<span><span class='dot' style='background:#FFFFFF;border:2px solid #FFC800;box-sizing:border-box'></span>${esc(tr8('In monitoring season'))} <span class='cnt'>${nNow}</span></span>`) + `</div>`
    + `<a class='deflink' href='definitions.html'>${esc(tr8('Definitions'))} →</a>`;
  placeLegend();
}
// what a list of map entries is called: frameworks, unless some are ad hoc allocations or technical support
function nounCount(fs){
  const k = {framework:0, retired:0, adhoc:0, tech:0};
  fs.forEach(f => { k[visLayer(f) || f.layer] = (k[visLayer(f) || f.layer] || 0) + 1; });
  const out = [];
  if(k.framework) out.push(tr8(k.framework > 1 ? '{0} frameworks' : '{0} framework', k.framework));
  if(k.retired) out.push(tr8(k.retired > 1 ? '{0} retired frameworks' : '{0} retired framework', k.retired));
  if(k.adhoc) out.push(tr8('{0} with non-framework allocations', k.adhoc));
  if(k.tech) out.push(tr8('{0} with technical support', k.tech));
  return out.join(' · ') || tr8('nothing shown');
}
// re-draw everything that depends on the layer set: pins, callouts, legend, tiles, sidebar
function syncOn(){ for(const [iso, c] of Object.entries(L)){ const el = WP[iso] && WP[iso].el; if(el) el.classList.toggle('on', vis(c).length > 0); }
  document.querySelectorAll('.blx[data-s]').forEach(p => p.classList.toggle('w', p.dataset.s.split(' ').every(shownIso))); }
function applyLayers(){
  syncOn(); worldLegend(); updateTiles(); buildNews(); buildFwTable();
  if(state.iso){ renderSide(); if(GEO[state.iso]) drawAdmin(state.iso, false); }
  else { buildCallouts(); runLayout(); if(isMobile()) renderWorldList(); buildOverview(); }
}
// ---------- what's new (team meeting, 9 Oct 2026; owner, 2026-10-27: the last 30 days — the red
// ring's window — in a box beside the tiles): what changed by the reader's clock, newest first — framework
// activations, versions endorsed (the version's valid_from: the records carry no separate
// endorsement date) and versions that went into development (development_since; its nightly
// stamp's first run, 5 Oct 2026, dated every version then in development, so a version listed as
// such must still be in development). Dates follow the ring's rule (dayOf / actDate). It is about
// today, so it reads the live records whatever year the map shows; a framework's own items follow
// the current-frameworks layer, as the tiles do (a replaced framework's activations are never news).
// Non-framework allocations are news whatever the layers (D246; owner, 2026-11-18: "this should
// include non-framework allocations"): money released, and money a fund pre-arranged outside a
// framework (its arranged date); a click on one turns the non-framework layer on. The fund switch
// applies to all of them. The team's own announcements (site_src/announcements.json) come first.
const NEWS_DAYS = RECENT_DAYS;
function newsItems(){
  const out = [];
  Object.entries(L).forEach(([iso, c]) => c.fws.forEach(f => {
    // the fund switch (D201): an activation with money from a fund ticked; a version of a framework
    // whose envelope today has such money
    const P = (LIVE.get(f) || f).pre_parts || {};
    const cur = LAYERS.framework && (LIVE.get(f) || f).layers.includes('framework'), curV = cur && (allFunds() || FKEYS.some(k => FUNDS[k] && P[k] > 0));
    const who = `${tr8(c.name)} ${tr8(f.hz_label).toLowerCase()}`, add = (d, what, adh) => out.push({d, iso, hz: f.hazard, who, what, adh: !!adh});
    f.activations.forEach(a => { if(a.old || !inWindow(actDate(a), NEWS_DAYS) || !actFundOK(a)) return;
      if(a.type === 'framework_aa' && cur) add(actDate(a), '{0} activated');
      else if(a.type === 'adhoc_aa') add(actDate(a), '{0}: non-framework allocation released', true); });
    fundRows(f.pre_ad || []).forEach(x => { if(inWindow(x.date, NEWS_DAYS)) add(String(x.date), '{0}: non-framework allocation pre-arranged', true); });
    if(!curV) return;
    f.versions.forEach((v, i) => { const again = f.versions.slice(0, i).some(x => x.status === 'endorsed');
      if(v.status === 'endorsed' && inWindow(v.valid_from, NEWS_DAYS)) add(v.valid_from, again ? '{0}: new version endorsed' : '{0} endorsed');
      if(['development', 'pre-development'].includes(v.status) && inWindow(v.dev_since, NEWS_DAYS))
        add(v.dev_since, again ? '{0}: new version in development' : '{0} entered development'); });
  }));
  return out.sort((a, b) => dayOf(b.d)[0] - dayOf(a.d)[0] || a.who.localeCompare(b.who));
}
// the team's announcements (site_src/announcements.json, landing.announcements): each from its date
// for NEWS_DAYS days, by the reader's clock (one dated ahead appears on its day), in the page's
// language where it has one
function newsNotes(){
  return (window.NEWS || []).filter(n => inWindow(n.date, NEWS_DAYS))
    .map(n => ({d: n.date, text: n[aaLang()] || n.en, href: n.href || null}));
}
function buildNews(){
  const ul = document.getElementById('newsl'); if(!ul) return;
  const xs = newsItems(), ns = newsNotes();
  const note = n => `<li class='news-a'><span class='nd'>${esc(shortDate(n.d))}</span> `
      + (n.href ? `<a href='${esc(n.href)}'${/^https?:/.test(n.href) ? " target='_blank' rel='noopener'" : ''}>${esc(n.text)}</a>` : esc(n.text)) + '</li>';
  ul.innerHTML = ns.length || xs.length ? ns.map(note).join('') + xs.map(x => `<li><button type='button' data-iso='${x.iso}' data-hz='${esc(x.hz)}'${x.adh ? " data-adh='1'" : ''}>`
      + `<span class='nd'>${esc(shortDate(x.d))}</span> ${esc(tr8(x.what, x.who))}</button></li>`).join('')
    : `<li class='news-0'>${esc(tr8('Nothing new on the layers shown.'))}</li>`;
}
(function(){ const box = document.getElementById('news'); if(!box) return;
  box.addEventListener('click', e => { const b = e.target.closest('button[data-iso]'); if(!b) return;
    if(b.dataset.adh && !LAYERS.adhoc) setLayer('adhoc', true);   // a non-framework allocation: its layer on
    if(pastY()) setYear(YEARS.now);   // the news is today's: a past year may not have the framework
    // an ad hoc allocation of last December read in January: only all years still shows that pair
    if(!c_has(b.dataset.iso, b.dataset.hz)) setYear('');
    selectCountry(b.dataset.iso, b.dataset.hz, null, {focus: true}); }); })();
// a split by fund as bullet lines (Pre-arranged, Released): the funds ticked in the fund switch,
// CERF, CBPF and RHPF (D201), then the part not split by fund while all three are; a fund under
// $50k is not named — funds() in Python. P: {cerf, cbpf, rhpf, all}
function fundBullets(P){
  return FKEYS.filter(k => FUNDS[k]).map(k => (P[k] || 0) >= 5e4 && `${FUND_LABEL[k]} ${money(P[k])}`)
    .concat([allFunds() && (P.all || 0) >= 5e4 && `${tr8('not split by fund')} ${money(P.all)}`]).filter(Boolean); }
// the pre-arranged parts of frameworks, summed for fundBullets
const partsOf = fs => Object.fromEntries(FKEYS.concat(['all']).map(k => [k, fs.reduce((s, f) => s + ((f.pre_parts || {})[k] || 0), 0)]));
// the fund switch in the tiles' notes: what is counted, and how to see everything
const switchNote = () => allFunds() ? '' : tr8('Counts the money of {0} only (the fund switch in the map legend); money not split by fund is left out.', fundWords());
// a framework version that allows N activations (per version) (tropical cyclones: two storms in a season,
// aa.framework_version activations_per_year): its envelope is per activation, so the money
// pre-arranged for the year is N times it — counted so centrally (dashboards: pre_now / pre_parts
// today, the year series for a past year), never multiplied here. Marked '†' wherever shown, with
// the note ('*' already marks a past year's total that leaves frameworks out). f.apy: today's
// figure; f.pre_apy: the year shown's (applyYear).
const apyOf = f => pastY() ? (f.pre_apy || null) : f.apy > 1 ? f.apy : null;
// ... in a figure the fund switch filters: the doubled envelope is CERF's, so only while CERF is ticked (D201)
const apyIn = f => FUNDS.cerf ? apyOf(f) : null;
const apyNote = n => n === 2 ? tr8('can activate up to twice before it must be endorsed again; its CERF envelope is counted twice (the CERF budget per activation is half).')
  : tr8('can activate up to {0} times before it must be endorsed again; its CERF envelope is counted {0} times (the CERF budget per activation is that divided by {0}).', n);
const apyMark = n => n ? `<span class='tmark' title='${esc(apyNote(n))}'>†</span>` : '';
// the pre-arranged notes' line on the frameworks counting N activations, one per N, in the
// owner's words (2026-11-02) — apy_notes() in Python. Only the CERF part of the envelope is per
// activation (a pooled-fund envelope counts once), hence 'its own CERF envelope'. No '†' on the
// tiles: their 'i' opens this note (owner, 2026-11-02: "the cross is redundant now that we have the i")
function apyTileNotes(fs){
  const by = {}; Object.values(L).forEach(c => c.fws.forEach(f => { if(fs.includes(f)) (by[apyOf(f)] ||= []).push([c, f]); }));
  return Object.keys(by).sort((a, b) => a - b).map(n => { const xs = by[n], storm = xs.every(([, f]) => f.hazard === 'storm');
    const who = xs.map(([c, f]) => storm ? tr8(c.name) : `${tr8(c.name)} ${tr8(f.hz_label).toLowerCase()}`).join(', ');
    if(xs.length === 1){ const [c, f] = xs[0], one = `${tr8(c.name)} ${tr8(f.hz_label).toLowerCase()}`;
      return (+n === 2 ? tr8('For the {0} framework, the total allows for two activations before the framework must be endorsed again, each with its own CERF envelope.', one)
                             : tr8('For the {0} framework, the total allows for {1} activations before the framework must be endorsed again, each with its own CERF envelope.', one, n)); }
    return (storm ? (+n === 2 ? tr8('For some tropical cyclone frameworks ({0}), the total allows for two activations before the framework must be endorsed again, each with its own CERF envelope.', who)
                                     : tr8('For some tropical cyclone frameworks ({0}), the total allows for {1} activations before the framework must be endorsed again, each with its own CERF envelope.', who, n))
                         : (+n === 2 ? tr8('For some frameworks ({0}), the total allows for two activations before the framework must be endorsed again, each with its own CERF envelope.', who)
                                     : tr8('For some frameworks ({0}), the total allows for {1} activations before the framework must be endorsed again, each with its own CERF envelope.', who, n))); });
}
// the tiles' notes in the owner's words (2026-11-02: "hover text simplifications"), for the global
// tiles and a country's own (countryTiles) — PRE_NOTE, COV_NOTE… in Python
const preNote = () => tr8('Total funding recorded for the frameworks shown, including those being updated or developed. This is funding arranged ahead of possible activations, rather than funding already released.');
// people covered: n frameworks shown, nCov of them with a figure; star: the figure is marked '*'
// when a past year's total leaves some out (the global tile; a country's figure has no mark)
function covNote(nCov, n, star = true){
  if(!n) return [];
  const has = tr8('Coverage figures are available for {0} of the {1} frameworks shown.', nCov, n);
  return !pastY() ? [tr8('The combined number of people the current frameworks plan to assist if activated. This describes planned coverage, rather than people already reached.'), has]
    : [tr8('The combined number of people the frameworks shown planned to assist if activated. This describes planned coverage, rather than people already reached.'),
       (star && nCov < n ? '* ' : '') + has, tr8('Each framework counts with the latest figure it reported by the end of {0}.', YEAR)];
}
// money released (flowFiguresOf F)
function actNote(F){
  if(!F.n) return [];
  return [YEAR != null ? tr8('Funding released following the activation of anticipatory action in {0}.', YEAR) : tr8('Funding released following the activation of anticipatory action to date.'),
    F.prov ? tr8("If not yet recorded in OCHA's grant management system, the number includes the estimated released funding from recent activations.") : '',
    F.refund ? tr8('The total deducts funding returned, if applicable.') : '',
    F.noUsd ? tr8('{0} of the {1} have no amount recorded.', F.noUsd, F.n) : ''];
}
// people reached or targeted (owner, 2026-11-02): reported reached where CERF has a figure (the
// Country and Regional Funds report none here: their allocations always count with the people
// they target), else the people targeted. The first sentence says what the figure counts
// (framework activations, non-framework allocations, both); 'outside AA frameworks are
// excluded' only while the non-framework layer is off (on, they would count)
function reachNote(F){
  if(!F.nCerf && !F.nPool) return [];
  const fwIn = F.n > F.nAd, adIn = F.nAd > 0, adOn = LAYERS.adhoc;
  return [fwIn && adIn ? tr8('This estimate combines reported results with planned reach from activated anticipatory action frameworks and from the non-framework allocations shown.')
          : adIn ? tr8('This estimate combines reported results with planned reach from the non-framework allocations shown.')
          : tr8('This estimate combines reported results with planned reach from activated anticipatory action frameworks only.'),
    tr8('Where results are available from CERF, we count people reported reached (results from country/regional based funds are not available yet). For allocations awaiting reports, we use the number targeted for assistance.'),
    adOn ? tr8('Allocations without either figure are excluded.') : tr8('Allocations without either figure are excluded, as are allocations outside AA frameworks.'),
    tr8('The estimate will change as reports become available.')];
}
// the activations tile's figure: '$39M released in 14 activations', both numbers in bold (owner,
// 2026-10-28) — act_sentence() in Python
function actSentence(usd, n){
  if(!n) return '0';
  return esc(tr8(n === 1 ? '{0} released in {1} activation' : '{0} released in {1} activations', '\u0001', '\u0002'))
    .replace('\u0001', `<b>${money(usd)}</b>`).replace('\u0002', `<b>${n}</b>`);
}
// headline tiles: recomputed from the pairs the map currently shows (see tile_figures in Python)
function updateTiles(){
  const shown = Object.values(L).flatMap(c=>c.fws).filter(f=>visLayer(f));
  const fw = shown.filter(f=>visLayer(f) === 'framework');   // drawn as a framework (with a fund ticked: money from it there)
  const n = k => fw.filter(f=>f.disp===k).length;
  // a tile: its figure, a short lead line ('*' when a past year's total
  // leaves out frameworks with no figure), bullet lines, and its notes in a popover shown on hover,
  // focus or tap (owner's review, 2026-10-27: captions short, caveats in the note). The static
  // HTML is the same markup (tile() in build_landing).
  const set = (id, v, lead, o = {}) => { const el = document.getElementById(id); if(!el) return;
    const vb = el.querySelector('.v'); vb.classList.toggle('vs', !!o.vhtml);
    if(o.vhtml) vb.innerHTML = v; else vb.textContent = v;
    el.querySelector('.l').innerHTML = esc(lead) + (o.mark ? "<span class='tmark'>*</span>" : '')
      + (o.sub ? `<div class='tsub'>${esc(o.sub)}</div>` : '')
      + (o.bul && o.bul.length ? `<ul class='tb'>${o.bul.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : '');
    const note = (o.note || []).filter(Boolean).join(' '), nb = el.querySelector('.tnote');
    if(nb) nb.textContent = note;
    el.classList.toggle('hasnote', !!note);
    if(note){ el.tabIndex = 0; el.setAttribute('aria-describedby', id + '-n'); }
    else { el.removeAttribute('tabindex'); el.removeAttribute('aria-describedby'); } };
  const past = pastY();
  // '29 frameworks in 25 countries' (owner, 2026-11-02) — fw_lead() in Python
  const nC = Object.values(L).filter(c => c.fws.some(f => fw.includes(f))).length;
  set('t-fw', fw.length, past ? (nC === 1 ? tr8('frameworks in 1 country on the map at the end of {0}', YEAR) : tr8('frameworks in {1} countries on the map at the end of {0}', YEAR, nC))
      : YEAR != null ? (nC === 1 ? tr8('frameworks in 1 country on the map today') : tr8('frameworks in {0} countries on the map today', nC))
      : (nC === 1 ? tr8('frameworks in 1 country on the map') : tr8('frameworks in {0} countries on the map', nC)),
      {bul: [tr8('{0} active', n('active')), tr8('{0} being updated', n('updating')), tr8('{0} in development', n('development'))]});
  const noEnv = []; Object.values(L).forEach(c => c.fws.forEach(f => { if(fw.includes(f) && !preOf(f)) noEnv.push(`${tr8(c.name)} ${tr8(f.hz_label).toLowerCase()}`); }));
  // pre-arranged outside a framework, not yet released (D223): counted while the non-framework
  // layer is on, named under the figure; off, the note says what the layer would add
  const everyFw = Object.values(L).flatMap(c=>c.fws);
  const pad = preAdOn(everyFw), preAd = usdOf(pad), padOff = LAYERS.adhoc ? 0 : usdOf(preAdOn(everyFw, {adhoc: true}));
  const padNote = padOff ? tr8('Not shown: {0}.', tr8('{0} pre-arranged outside a framework, not yet released', money(padOff))) : '';
  let pre = fw.reduce((s,f)=>s+(preOf(f)||0),0) + preAd, preX = 0;
  if(past){   // pooled-fund rows of no single framework count with the country's frameworks shown
    Object.entries(L).forEach(([iso, c]) => { const x = (c.pre_x || {})[String(YEAR)]; if(x && c.fws.some(f => fw.includes(f))) preX += preXOf(x); }); pre += preX; }
  const ser = (YEARS.series || {})[String(YEAR)];
  // a past year's total leaves out the frameworks with no figure for it: marked '*'; today a
  // framework without an envelope simply has none yet (owner: no note)
  const apyFw = fw.filter(f => apyIn(f));
  set('t-pre', tileMoney(pre), past ? tr8('pre-arranged in {0}', YEAR) : tr8('pre-arranged now'),
      {bul: past ? [] : fundBullets(withPreAd(partsOf(fw), pad)),   // a past year: no bullets (its split by fund only filters)
       sub: preAd ? tr8('{0} of it outside a framework, not yet released', money(preAd)) : '',
       mark: past && noEnv.length > 0,
       note: !fw.length ? [padNote] : !past ? [preNote(), switchNote()].concat(apyTileNotes(apyFw), [padNote]) : [preNote(), switchNote()].concat(apyTileNotes(apyFw), [padNote,
         noEnv.length ? '* ' + tr8('No figure for {0}: {1}.', YEAR, noEnv.join(', ')) : '',
         tr8('A stock for {0}: each framework valid at any time in the year, counted once; never summed over years.', YEAR),
         preX ? tr8('Includes {0} of pooled-fund allocations not tied to one hazard.', money(preX)) : '',
         ser != null && allFunds() && Math.abs(ser - pre) >= 5e5 ? tr8("The funding page's {0} figure ({1}) also counts AA-tagged pooled-fund allocations in countries without a framework shown here.", YEAR, money(ser)) : ''])});
  const cov = fw.reduce((s,f)=>s+(f.covered||0),0), nCov = fw.filter(f=>f.covered).length;
  set('t-cov', (past && !cov) || !fw.length ? '—' : (cov/1e6).toFixed(1) + 'M', past
      ? (cov ? tr8('people covered at the end of {0}', YEAR) : tr8('people covered: no figure recorded by the end of {0}', YEAR))
      : fw.length ? tr8('people covered now by the frameworks shown') : tr8('people covered now: no framework shown'),
      {mark: past && cov > 0 && nCov < fw.length,
       note: past && !cov ? [] : covNote(nCov, fw.length)});
  // the flows: every activation to date (or of the year shown) on the layers shown — over every
  // pair: a framework since retired brings its releases while the retired layer is on (flowActs)
  const all = Object.values(L).flatMap(c=>c.fws);
  const F = flowFigures(all), what = flowWhat(F);
  // what the layers switched off would ADD: named in each tile's note, so no figure is taken for
  // the whole (the retired layer adds the releases of the frameworks since retired)
  const cur = new Set(all.flatMap(f => flowActs(f)));
  const offs = [['adhoc','non-framework allocations'],['retired','retired frameworks'],['framework','current frameworks']]
    // each layer adds its own (flowActs: a framework since retired is the retired layer's only)
    .filter(([k]) => !LAYERS[k]).map(([k, lab]) => [lab, flowFiguresOf(all.flatMap(f => flowActs(f, {...LAYERS, [k]: true})
      .filter(a => !cur.has(a))))]);
  const notShown = fn => { const xs = offs.map(([lab, G]) => fn(lab, G)).filter(Boolean); return xs.length ? tr8('Not shown: {0}.', xs.join(', ')) : ''; };
  // the non-framework allocations counted, while their layer is on: a line of their own under the
  // framework activations, with the countries they are in (owner, 2026-11-02: "the headline figures
  // on the map page should change when 'non-framework allocations' is selected" — then "put that
  // point under activations")
  const nAdC = Object.values(L).filter(c => c.fws.some(f => flowActs(f).some(a => a.type === 'adhoc_aa'))).length, nFw = F.n - F.nAd;
  const adSub = !LAYERS.adhoc || F.nAd === F.n ? '' : !F.nAd ? tr8('no non-framework allocation on the map')
    : F.nAd === 1 ? tr8('+ 1 non-framework allocation in 1 country')
    : nAdC === 1 ? tr8('+ {0} non-framework allocations in 1 country', F.nAd) : tr8('+ {0} non-framework allocations in {1} countries', F.nAd, nAdC);
  // activations and the money they released, in one tile (owner, 2026-10-27): the count, then the
  // amount and its split by fund; the note names what the layers switched off would add
  set('t-act', actSentence(F.usd, F.n), !F.n ? yr('no activation to date on the layers shown', 'no activation in {0} on the layers shown')
      : F.nAd && F.nAd < F.n ? (YEAR != null ? (nFw === 1 ? tr8('1 framework activation in {0}', YEAR) : tr8('{0} framework activations in {1}', nFw, YEAR))
                                             : (nFw === 1 ? tr8('1 framework activation to date') : tr8('{0} framework activations to date', nFw)))
      : yr(...WHAT_WHEN[what]),
      {vhtml: F.n > 0, sub: adSub,
       bul: F.n ? fundBullets({cerf: F.usdCerf, cbpf: F.usdCbpf, rhpf: F.usdRhpf}) : [],
       note: actNote(F).concat([switchNote(),
         // a past year shows the frameworks as they stood at its end: with the current-frameworks layer
         // off, a framework retired since is not counted here, while the Financing page counts its releases
         pastY() && !LAYERS.framework ? tr8('For a past year the map shows the frameworks as they stood at its end: a framework retired since counts here under current frameworks, while the Financing page counts its releases under either layer.') : '',
         notShown((lab, G) => G.n ? (G.nAd ? tr8(G.n === 1 ? '{0} non-framework allocation' : '{0} non-framework allocations', G.n)
                                          : tr8(lab === 'retired frameworks' ? '{0} on retired frameworks' : '{0} on current frameworks', G.n))
                                    + (G.usd >= 5e4 ? ` (${money(G.usd)})` : '') : null)])});
  // people reached: CERF's figures, and where it has none yet the allocation's planned people —
  // an estimate, marked '~' (owner's request, 2026-10-27)
  const est = G => (G.nTgt || G.nPtgt ? '~' : '') + people(G.reached + G.targeted + G.ptargeted);
  set('t-reach', F.nRep || F.nTgt || F.nPtgt ? est(F) : '—',
      !F.nCerf && !F.nPool ? yr('people reached or targeted: no allocation on the layers shown', 'people reached or targeted: no allocation in {0} on the layers shown')
      : F.nTgt || F.nPtgt ? yr('people reached or targeted to date — estimate', 'people reached or targeted with the {0} releases — estimate')
      : F.nRep ? yr('people reached to date — CERF allocations', 'people reached with the {0} releases — CERF allocations')
      : !F.nCerf ? yr('people reached or targeted to date: no figure recorded for these allocations', 'people reached or targeted with the {0} releases: no figure recorded for these allocations')
      : F.nCerf === 1 ? yr('people reached to date: no report yet for the CERF allocation', 'people reached with the {0} releases: no report yet for the CERF allocation')
      : tr8(YEAR != null ? 'people reached with the {1} releases: no report yet for the {0} CERF allocations' : 'people reached to date: no report yet for the {0} CERF allocations', F.nCerf, YEAR),
      {note: reachNote(F).concat([switchNote(), notShown((lab, G) => G.nRep || G.nTgt || G.nPtgt ? `${tr8(lab)} ${est(G)}` : null)])});
  // co-financing pre-arranged by the frameworks shown, for the year (owner, 2026-10-30: in the
  // What's new box's place) — the table's column total (fwRows: cofin)
  const cofY = String(YEAR != null ? YEAR : YEARS.now), cofs = fw.map(f => (f.cofin_y || {})[cofY]).filter(v => v != null);
  set('t-cof', cofs.length ? tileMoney(cofs.reduce((t, v) => t + v, 0)) : '—',
      past ? tr8('co-financing pre-arranged in {0}', YEAR) : tr8('co-financing pre-arranged now'),
      {note: fw.length ? [tr8('Additional funding pre-arranged for the frameworks outside OCHA-managed pooled funds (CERF and country-based and regional pooled funds).'),
                          tr8('This is additional to the {0} pre-arranged.', tileMoney(pre)),
                          tr8('Co-financing is recorded for {0} of the {1} frameworks shown.', cofs.length, fw.length),
                          tr8('A missing figure does not necessarily mean that no co-financing exists.'),
                          allFunds() ? '' : tr8('The fund switch does not apply to co-financing (money from outside the OCHA-managed funds): this is the co-financing of the frameworks shown.')] : []});
  const g = document.getElementById('gtiles'); if(g) g.classList.toggle('global', !!state.iso);
  // no caption over or beside the tiles (D267: "I don't think this is needed"): greyed tiles say a country is open,
  // the legend's fund boxes say which funds count
}

// ---------- callouts: one per country, each as near its country's dot as the others allow
const NS = 'http://www.w3.org/2000/svg';
let labels = [];
// one callout per country with something on the enabled layers; rebuilt on every layer change
function buildCallouts(){
  lpane.querySelectorAll('.callout').forEach(el => el.remove()); leaders.innerHTML = ''; labels = [];
  Object.entries(L).forEach(([iso, c]) => {
    const fws = vis(c);
    if(!c.centroid || !fws.length) return;
    const el = document.createElement('div'); el.className = 'callout';
    el.innerHTML = `<span class='cname' data-iso='${iso}'>${esc(tr8(c.name))}</span>` +
      fws.map(f => { const extra = Math.ceil(Math.min(f.n_act||0,16)/4) - 1;   // stacked activation-dot rows need head room
        return `<span class='hrow'${extra>0?` style='margin-top:${extra*11}px'`:''}>${iconHTML(f)}${hlab(f)}</span>`; }).join('');
    const cn = el.querySelector('.cname'); cn.onclick = e => { e.stopPropagation(); selectCountry(iso, null, null, {focus: true}); };
    cn.setAttribute('role', 'button'); cn.tabIndex = 0;
    el.querySelectorAll('.iconbox').forEach(ib => { ib.onclick = e => { e.stopPropagation(); selectCountry(iso, ib.dataset.hz, null, {focus: true}); };
      const fb = c.fws.find(x => x.hazard === ib.dataset.hz);
      ib.setAttribute('role', 'button'); ib.tabIndex = 0;
      ib.setAttribute('aria-label', `${tr8(c.name)} — ${tr8(fb.hz_label)}: ${tr8(fb.general ? 'technical support' : fb.disp_label)}`);
      ib.onmouseenter = ev => { const f = c.fws.find(x=>x.hazard===ib.dataset.hz); const nA = f.n_act_all;
        showTip(ev, `${tr8(c.name)} — ${tr8(f.hz_label)}${f.general ? '' : ': ' + tr8(f.disp_label)}${f.tech ? ' · ' + tr8('technical support') : ''}`
          + (nA ? ' · ' + (YEAR != null ? tr8(nA > 1 ? '{0} activations in {1}' : '{0} activation in {1}', nA, YEAR) : tr8(nA > 1 ? '{0} activations' : '{0} activation', nA)) : '')
          + (recentAct(f) ? ' · ' + actLabel(recentAct(f)) : '')); };
      ib.onmouseleave = () => tip.hidden = true; });
    lpane.appendChild(el);
    const ln = document.createElementNS(NS, 'line'); ln.setAttribute('class','leader'); leaders.appendChild(ln);
    const dot = document.createElementNS(NS, 'circle'); dot.setAttribute('class','cdot'); dot.setAttribute('r','3.5'); leaders.appendChild(dot);
    labels.push({iso, lat:c.centroid[0], lon:c.centroid[1], dir:c.dir, el, ln, dot});
  });
}
const PAD = 8;   // clear space kept between two callouts
let KEEPOUT = [];   // rectangles no callout may touch: the legend
// The shaded countries' shapes, each as a coarse grid over its own box (one cell per four
// pixels each way), summed so that how much of a country lies under any box is four look-ups.
// Drawn from the map's own paths.
let SHADE = [];
let ROOM = 1;   // a small map has little free room, so covering a country is charged less there (D220)
function shadeGrids(W, H){
  const S = 4, gw = Math.ceil(W/S), gh = Math.ceil(H/S), k = kpx()/S, out = [];
  const cv = document.createElement('canvas'); cv.width = gw; cv.height = gh;
  const ctx = cv.getContext('2d', {willReadFrequently: true});
  if(!ctx || !gw || !gh) return out;
  svg.querySelectorAll('.cty.on').forEach(el => {
    let bb; try { bb = el.getBBox(); } catch(e){ return; }
    const x0 = Math.max(0, Math.floor(bb.x*k)), y0 = Math.max(0, Math.floor(bb.y*k));
    const w = Math.min(gw, Math.ceil((bb.x+bb.width)*k)) - x0, h = Math.min(gh, Math.ceil((bb.y+bb.height)*k)) - y0;
    if(w <= 0 || h <= 0) return;
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, gw, gh); ctx.setTransform(k, 0, 0, k, 0, 0);
    ctx.fill(new Path2D(el.getAttribute('d')));
    const px = ctx.getImageData(x0, y0, w, h).data, sat = new Float64Array((w+1)*(h+1));
    for(let y = 0; y < h; y++){ let row = 0;
      for(let x = 0; x < w; x++){ row += px[4*(y*w+x)+3]/255; sat[(y+1)*(w+1)+x+1] = sat[y*(w+1)+x+1] + row; } }
    const total = sat[(w+1)*(h+1)-1];
    if(total >= 1) out.push({S, x0, y0, w, h, sat, total});   // a speck of an island has its dot's clear space
  });
  return out;
}
// The summed grid read at a fractional cell position (between the four corners), so that a box
// is measured on its own area and not on the cells it touches.
function satAt(g, x, y){
  x = Math.max(0, Math.min(g.w, x)); y = Math.max(0, Math.min(g.h, y));
  const xa = Math.floor(x), ya = Math.floor(y), xb = Math.min(g.w, xa+1), yb = Math.min(g.h, ya+1), fx = x-xa, fy = y-ya, w = g.w+1;
  return (g.sat[ya*w+xa]*(1-fx) + g.sat[ya*w+xb]*fx)*(1-fy) + (g.sat[yb*w+xa]*(1-fx) + g.sat[yb*w+xb]*fx)*fy;
}
// What a box costs for the shaded countries under it, from 0 to 1: the larger of the share of
// the box that is over shaded countries and the largest share of any one country that is under
// the box (a callout on a small country hides it, however little of the callout that takes),
// square-rooted, so that a corner of a country under the callout already counts for a good deal.
function shadedCost(x1, y1, x2, y2){
  let over = 0, hidden = 0;
  for(const g of SHADE){
    const a = x1/g.S-g.x0, b = x2/g.S-g.x0, t = y1/g.S-g.y0, d = y2/g.S-g.y0;
    if(b <= 0 || a >= g.w || d <= 0 || t >= g.h) continue;
    const under = satAt(g, b, d) - satAt(g, b, t) - satAt(g, a, d) + satAt(g, a, t);
    if(under <= 0) continue;
    over += under; hidden = Math.max(hidden, under/g.total);
  }
  const box = (x2-x1)*(y2-y1)/16;   // in cells (S = 4)
  return Math.sqrt(Math.min(1, Math.max(over/box, hidden)));
}
function segCross(p1, p2, p3, p4){
  const d = (a,b,c) => (c[0]-a[0])*(b[1]-a[1]) - (b[0]-a[0])*(c[1]-a[1]);
  const d1 = d(p3,p4,p1), d2 = d(p3,p4,p2), d3 = d(p1,p2,p3), d4 = d(p1,p2,p4);
  return ((d1>0&&d2<0)||(d1<0&&d2>0)) && ((d3>0&&d4<0)||(d3<0&&d4>0)); }
function segHitsRect(p, q, x1, y1, x2, y2){
  if(Math.max(p[0],q[0]) < x1 || Math.min(p[0],q[0]) > x2 || Math.max(p[1],q[1]) < y1 || Math.min(p[1],q[1]) > y2) return false;
  const c = [[x1,y1],[x2,y1],[x2,y2],[x1,y2]];
  for(let i=0;i<4;i++) if(segCross(p, q, c[i], c[(i+1)%4])) return true;
  return false; }
// Placement (D220). Each callout has a ring of candidate places around its country's dot: sixteen
// directions, eight distances, and at each either the callout's box or its first pin that far
// from the dot. A place's cost is the leader's length, plus a price for each thing that makes
// the map hard to read: sitting on another callout or on a country's dot, a leader that
// crosses another leader or runs through a callout (its own words included), covering the
// shaded countries' shapes, and, a little, leaving the country's usual side (dir). Callouts are placed most-crowded first, shuffled
// (anneal), then each is re-placed against the others until none moves, and last slid to the
// cheapest spot nearby (nudge), a far one changing places with the one in its way (relieve): the total cost is what
// is brought down, so one callout may take a dearer place to free a better one for another.
// Overlap is a price, not a rule: on a map too small for its callouts some still overlap.
const RING_DIRS = 16, RING_DISTS = [8, 18, 30, 46, 66, 92, 126, 170];
const COST = { far: 300, overlap: 4000, dot: 1500, through: 500, cross: 300, ownText: 1.5, shaded: 80, dir: 10 };
const DOT_M = 6;   // clear space kept round a country's dot
// A place for a callout with its box's corner at (x1, y1), with what it costs on its own; null
// where the callout may not go (off the map, on its own dot, on the legend).
function placeAt(Lb, x1, y1, W, H){
  const x2 = x1+Lb.w, y2 = y1+Lb.h;
  if(x1 < 3 || y1 < 3 || x2 > W-3 || y2 > H-3) return null;
  if(Lb.px > x1-DOT_M && Lb.px < x2+DOT_M && Lb.py > y1-DOT_M && Lb.py < y2+DOT_M) return null;   // on its own dot
  for(const r of KEEPOUT) if(Math.min(x2,r.x2) > Math.max(x1,r.x1) && Math.min(y2,r.y2) > Math.max(y1,r.y1)) return null;
  const ax = x1+Lb.iox, ay = y1+Lb.ioy, vx = Lb.px-ax, vy = Lb.py-ay, len = Math.hypot(vx, vy);
  // how far the leader runs under the callout's own words before it reaches the pin
  const tx = vx > 0 ? (x2-ax)/vx : vx < 0 ? (x1-ax)/vx : Infinity, ty = vy > 0 ? (y2-ay)/vy : vy < 0 ? (y1-ay)/vy : Infinity;
  const inside = Math.min(1, tx, ty)*len;
  // which side of the dot the callout is on, against the country's usual side
  const cx = (x1+x2)/2-Lb.px, cy = (y1+y2)/2-Lb.py, cl = Math.hypot(cx, cy) || 1, dl = Math.hypot(Lb.dir[0], Lb.dir[1]) || 1;
  const c = len + len*len/COST.far + COST.ownText*Math.max(0, inside-16)
    + COST.dir*(1-(cx*Lb.dir[0]+cy*Lb.dir[1])/(cl*dl)) + COST.shaded*ROOM*shadedCost(x1, y1, x2, y2);
  return {x1, y1, x2, y2, ax, ay, c};
}
function candidatesOf(Lb, W, H){
  if(!Lb.w || !Lb.h) return [];   // hidden (phones list the countries instead): only its dot is drawn
  const out = [];
  const add = (slot, x1, y1) => { const k = placeAt(Lb, x1, y1, W, H); if(k){ k.slot = slot; out.push(k); } };
  for(let k=0; k<RING_DIRS; k++){
    const t = 2*Math.PI*k/RING_DIRS, ux = Math.cos(t), uy = Math.sin(t);
    const edge = Math.min(Math.abs(ux) > 1e-6 ? Lb.w/2/Math.abs(ux) : Infinity, Math.abs(uy) > 1e-6 ? Lb.h/2/Math.abs(uy) : Infinity);
    RING_DISTS.forEach((d, j) => {
      // two places per direction and distance: the callout's box d away from the dot, and
      // the callout's first pin d away from the dot
      add(2*(j*RING_DIRS+k), Lb.px + ux*(d+edge) - Lb.w/2, Lb.py + uy*(d+edge) - Lb.h/2);
      add(2*(j*RING_DIRS+k)+1, Lb.px + ux*(d+14) - Lb.iox, Lb.py + uy*(d+14) - Lb.ioy);
    });
  }
  return out.sort((a, b) => a.c - b.c);
}
// The ring's places are some way apart, so a callout can be left a ring further out than it
// need be. Last of all each callout slides, a few pixels at a time, to wherever next to it is
// cheaper, until none can: usually closer to its dot, up to the clear space round its neighbours.
const NUDGES = [[3,0],[-3,0],[0,3],[0,-3],[2,2],[2,-2],[-2,2],[-2,-2]];
function nudge(W, H){
  for(let pass = 0; pass < 60; pass++){
    let moved = false;
    for(const Lb of labels){ if(!Lb.at) continue;
      let best = Lb.at, bc = costOf(Lb);
      for(const [dx, dy] of NUDGES){ const k = placeAt(Lb, Lb.at.x1+dx, Lb.at.y1+dy, W, H); if(!k) continue;
        const c = k.c + clashCost(Lb, k); if(c < bc - .01){ bc = c; best = k; } }
      if(best !== Lb.at){ Lb.at = best; moved = true; } }
    if(!moved) break;
  }
}
// what a place costs against the callouts already placed, and against every country's dot
function clashCost(Lb, k){
  let c = 0; const p = [Lb.px, Lb.py], a = [k.ax, k.ay];
  const lx1 = Math.min(Lb.px, k.x1), lx2 = Math.max(Lb.px, k.x2), ly1 = Math.min(Lb.py, k.y1), ly2 = Math.max(Lb.py, k.y2);   // the callout and its leader
  for(const o of labels){ if(o === Lb) continue;
    if(o.px > k.x1-DOT_M && o.px < k.x2+DOT_M && o.py > k.y1-DOT_M && o.py < k.y2+DOT_M) c += COST.dot;
    if(!o.at) continue;
    const q = o.at, ox = Math.min(k.x2, q.x2)-Math.max(k.x1, q.x1)+PAD, oy = Math.min(k.y2, q.y2)-Math.max(k.y1, q.y1)+PAD;
    if(ox > 0 && oy > 0) c += COST.overlap + ox*oy;
    // the two leaders' boxes apart: neither leader can meet the other or its callout
    if(Math.max(o.px, q.x2) < lx1 || Math.min(o.px, q.x1) > lx2 || Math.max(o.py, q.y2) < ly1 || Math.min(o.py, q.y1) > ly2) continue;
    const op = [o.px, o.py], oa = [q.ax, q.ay];
    if(segCross(p, a, op, oa)) c += COST.cross;
    if(segHitsRect(p, a, q.x1, q.y1, q.x2, q.y2)) c += COST.through;
    if(segHitsRect(op, oa, k.x1, k.y1, k.x2, k.y2)) c += COST.through;
  }
  return c;
}
// the cheapest place for a callout against the others; with a bound, only a place cheaper than it
function bestPlace(Lb, bound = Infinity){
  let best = null, bc = bound;
  for(const k of Lb.cands){ if(k.c >= bc) break; const c = k.c + clashCost(Lb, k); if(c < bc){ bc = c; best = k; } }   // cheapest first
  return [best, bc];
}
// Annealing: each callout in turn tries a place at random and keeps it if the map is better
// for it, or, early on, now and then if it is worse, so that a crowd can shuffle out of a bad
// arrangement; the best arrangement seen is the one kept. Each callout draws from its own
// stream of numbers, seeded by its country's code, and picks a place by its slot on the ring
// (not by its rank among the places that fit), so the same map always gives the same layout
// and a map one pixel wider disturbs it little.
function anneal(){
  const live = labels.filter(Lb => Lb.at && Lb.cands.length > 1).sort((a, b) => a.iso < b.iso ? -1 : 1);
  if(live.length < 2) return;
  live.forEach(Lb => { let h = 2166136261; for(const ch of Lb.iso) h = Math.imul(h ^ ch.charCodeAt(0), 16777619);
    Lb.seed = h; Lb.slots = []; Lb.cands.forEach(k => { Lb.slots[k.slot] = k; }); });
  const rnd = Lb => { Lb.seed = Lb.seed + 0x6D2B79F5 | 0; let t = Math.imul(Lb.seed ^ Lb.seed >>> 15, 1 | Lb.seed);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
  const steps = Math.min(2500*live.length, 120000), T0 = 200, T1 = 1, ND = RING_DISTS.length;
  let cur = 0, best = 0, moves = 0; let keep = live.map(Lb => Lb.at);
  live.forEach(Lb => { Lb.costAt = -1; });
  for(let i = 0; i < steps; i++){
    const T = T0*Math.pow(T1/T0, i/steps), Lb = live[i % live.length];
    const r = rnd(Lb), dir = Math.floor(rnd(Lb)*RING_DIRS), fam = rnd(Lb) < .5 ? 0 : 1, u = rnd(Lb);
    const k = Lb.slots[2*(Math.floor(r*r*ND)*RING_DIRS + dir) + fam];   // near places more often
    if(!k || k === Lb.at) continue;
    if(Lb.costAt !== moves){ Lb.cost = costOf(Lb); Lb.costAt = moves; }   // its cost where it is holds until a callout moves
    const d = k.c + clashCost(Lb, k) - Lb.cost;
    if(d < 0 || u < Math.exp(-d/T)){ Lb.at = k; cur += d; moves++;
      if(cur < best - 1e-6){ best = cur; keep = live.map(l => l.at); } }
  }
  live.forEach((Lb, i) => { Lb.at = keep[i]; });
}
function costOf(Lb){ return Lb.at.c + clashCost(Lb, Lb.at); }
// what a few callouts cost together, each pair between them counted once
function groupCost(g){
  const at = g.map(l => l.at); let c = 0;
  g.forEach((l, i) => { for(let j = i+1; j < g.length; j++) g[j].at = null; c += costOf(l); for(let j = i+1; j < g.length; j++) g[j].at = at[j]; });
  return c;
}
// A callout left far from its dot because one or two other callouts hold the nearer room: it
// takes a place cheaper on its own (as a rule a nearer one), the others find their best places again, and the exchange is kept if
// they are better off together. Farthest callouts first.
function relieve(){
  const reach = Lb => Math.hypot(Lb.at.ax-Lb.px, Lb.at.ay-Lb.py);
  const far = labels.filter(Lb => Lb.at && reach(Lb) > 40).sort((a, b) => reach(b) - reach(a) || (a.iso < b.iso ? -1 : 1));
  let any = false;
  for(const a of far){
    const curA = costOf(a); let tries = 0;
    for(const k of a.cands){
      if(k.c >= curA - 15 || tries >= 10) break;   // only places clearly better on their own
      const inWay = labels.filter(o => o !== a && o.at && o.cands.length
        && Math.min(k.x2,o.at.x2)-Math.max(k.x1,o.at.x1)+PAD > 0 && Math.min(k.y2,o.at.y2)-Math.max(k.y1,o.at.y1)+PAD > 0);
      if(!inWay.length || inWay.length > 2) continue;
      tries++;
      const g = [a, ...inWay], was = g.map(l => l.at), before = groupCost(g);
      a.at = k; inWay.forEach(o => { o.at = null; });
      // what the others may still cost for the exchange to pay: each looks no further than that
      let left = before - .5 - costOf(a), ok = true;
      inWay.forEach((o, i) => { if(!ok) return;
        const rest = inWay.slice(i+1).reduce((t, r) => t + r.cands[0].c, 0), [place, c] = bestPlace(o, left - rest);
        if(place){ o.at = place; left -= c; } else ok = false; });
      if(ok){ any = true; break; }
      g.forEach((l, i) => { l.at = was[i]; });
    }
  }
  return any;
}
function runLayout(){
  legendHome();
  const r = svg.getBoundingClientRect(), W = r.width, H = r.height;
  if(!W) return;
  const mobile = window.matchMedia('(max-width: 760px)').matches;
  mapbox.classList.toggle('compact', mobile);
  const lr = legend.getBoundingClientRect(), mr = mapbox.getBoundingClientRect();
  KEEPOUT = lr.width && !legend.classList.contains('below') ? [{x1:lr.left-mr.left-6, y1:lr.top-mr.top-6, x2:lr.right-mr.left+6, y2:lr.bottom-mr.top+6}] : [];
  SHADE = mobile ? [] : shadeGrids(W, H); ROOM = Math.max(.25, Math.min(1, (W-600)/700));
  labels.forEach(Lb => {
    const p = toPx(Lb.lon, Lb.lat); Lb.px = p[0]; Lb.py = p[1];
    Lb.w = Lb.el.offsetWidth; Lb.h = Lb.el.offsetHeight;
    const ib = Lb.el.querySelector('.iconbox');
    Lb.iox = ib ? ib.offsetLeft + ib.offsetWidth/2 : 12; Lb.ioy = ib ? ib.offsetTop + ib.offsetHeight/2 : Lb.h/2;
  });
  placeAll(W, H);
  labels.forEach(Lb => {
    // no place on the map at all (a dot off the edge): beside the dot, as near as the map allows
    const k = Lb.at || {x1: Math.max(3, Math.min(W-3-Lb.w, Lb.px+10)), y1: Math.max(3, Math.min(H-3-Lb.h, Lb.py-Lb.h/2))};
    Lb.el.style.visibility = 'visible'; Lb.el.style.left = k.x1+'px'; Lb.el.style.top = k.y1+'px';
    Lb.ln.setAttribute('x1', Lb.px); Lb.ln.setAttribute('y1', Lb.py);
    Lb.ln.setAttribute('x2', k.x1+Lb.iox); Lb.ln.setAttribute('y2', k.y1+Lb.ioy);
    Lb.dot.setAttribute('cx', Lb.px); Lb.dot.setAttribute('cy', Lb.py);
  });
}
// every callout's place (Lb.at), from the dots, the callouts' sizes and the shaded countries
function placeAll(W, H){
  labels.forEach(Lb => { Lb.at = null; });
  labels.forEach(Lb => { Lb.cands = candidatesOf(Lb, W, H);
    Lb.crowd = labels.reduce((n, o) => n + (o !== Lb && Math.hypot(o.px-Lb.px, o.py-Lb.py) < 140 ? 1 : 0), 0); });
  const order = labels.slice().sort((a, b) => b.crowd - a.crowd || (a.iso < b.iso ? -1 : 1));
  order.forEach(Lb => { Lb.at = bestPlace(Lb)[0]; });
  anneal();
  // each callout re-placed on its ring against the others, until none moves
  const settle = () => { for(let sweep = 0; sweep < 20; sweep++){
    let moved = false;
    for(const Lb of order){ if(!Lb.at) continue;
      const now = costOf(Lb), [k, c] = bestPlace(Lb);
      if(k && k !== Lb.at && c < now - .5){ Lb.at = k; moved = true; } }
    if(!moved) break; } };
  settle(); nudge(W, H);
  // a far callout may change places with those in its way (twice at most); the rest then take
  // any ring place that freed, and all slide again
  for(let round = 0; round < 2 && relieve(); round++){ settle(); nudge(W, H); }
}
// relayout whenever the map's rendered size changes (window resize, sidebar sliding in or
// out) — callouts are positioned in CSS px, so a stale width puts them off the countries
let rto = null;
let lastLayoutW = 0;
function scheduleLayout(){ clearTimeout(rto); rto = setTimeout(() => { if(!state.iso){ if(!isMobile()) maprow.classList.remove('open');   // a phone turned to landscape: the world view's own layout
  fixHeight(); runLayout(); lpane.classList.remove('hide'); buildOverview(); if(isMobile()){ maprow.classList.add('open'); if(!side.querySelector('.wl')) renderWorldList(); }
  if(pendingFocus !== undefined && !state.iso){ focusWorld(pendingFocus); pendingFocus = undefined; }   // not if a country was opened during the zoom-out
  lastLayoutW = svg.getBoundingClientRect().width;
  // a resize can land while this tab is throttled: re-check once the dust settles
  setTimeout(() => { if(!state.iso && Math.abs(svg.getBoundingClientRect().width - lastLayoutW) > 1) scheduleLayout(); }, 600); }
  else { legendHome(); placeLegend(); } }, 120); }   // a country open: only the legend's place may change
new ResizeObserver(() => scheduleLayout()).observe(svg);
window.addEventListener('resize', scheduleLayout);

// ---------- tooltips
function showTip(ev, txt){ const box = mapbox.getBoundingClientRect(); tip.textContent = txt; tip.hidden = false;
  tip.style.left = (ev.clientX-box.left)+'px'; tip.style.top = (ev.clientY-box.top)+'px'; }
svg.addEventListener('mousemove', ev => {
  const t = ev.target; let txt = null;
  if(t.classList.contains('cty') && !state.iso){ const c = L[t.dataset.iso], nv = c ? vis(c).length : 0; if(nv) txt = `${tr8(c.name)} · ${nounCount(vis(c))}`; }   // a country with nothing shown has no name on hover (D263)
  else if(t.classList.contains('sc')) txt = `${t.dataset.n} · ${t.dataset.hz}`;
  else if(t.classList.contains('a1')) txt = t.dataset.n;   // area names as recorded
  if(txt) showTip(ev, txt); else tip.hidden = true;
});
svg.addEventListener('mouseleave', ()=> tip.hidden = true);

// ---------- selection
svg.addEventListener('click', ev => {
  const t = ev.target;
  if(t.classList.contains('cty') && t.classList.contains('on') && L[t.dataset.iso]) selectCountry(t.dataset.iso, null, null, {focus: true});
  else if(t.id === 'sea' && state.iso) goWorld();
});
back.addEventListener('click', goWorld);
document.addEventListener('keydown', e => { if(e.key !== 'Escape' || !state.iso) return;
  const a = document.activeElement;   // an open tile note or legend definition: this Escape closes it
  if(a && a.matches && a.matches('.tile.hasnote, .ctile.hasnote, .hasdef, .info')) return;
  goWorld(); });

function goWorld(){
  const prev = state.iso;
  state = { iso:null, hz:null, ver:null, pillar: state.pillar };
  document.querySelectorAll('.cty.sel').forEach(x=>x.classList.remove('sel'));
  adm.classList.remove('show'); back.hidden = true; worldLegend(); updateTiles();
  if(isMobile()){ renderWorldList(); fixHeight(); } else { side.innerHTML = `<div class='muted' style='padding:20px 6px'>${esc(tr8('Select a country or a pin on the map.'))}</div>`; side.style.opacity = '0'; setTimeout(()=>{ side.style.opacity=''; }, 900); }
  setTimeout(()=>{ adm.innerHTML=''; }, 300);
  pendingFocus = prev;   // focus returns to the country's callout once the layout pass has rebuilt it
  zoomOut(() => scheduleLayout());
  const h = hashFor([]); history.replaceState(null, '', location.pathname + (h ? '#' + h : ''));
}
async function selectCountry(iso, hz, ver, opts={}){
  const c = L[iso]; if(!c) return;
  const changed = state.iso !== iso;
  // a deep link to a pair whose layer is off: switch that layer on so the map and the panel agree
  const want = hz ? c.fws.find(f=>f.hazard===hz) : null;
  if(want && want.layer && !visLayer(want)){ LAYERS[want.layer] = true; syncOn(); buildFwTable(); }   // the table follows the layer the link turned on
  const fws = vis(c);
  state = { iso, hz: hz || (fws.length===1 ? fws[0].hazard : null), ver: ver || null, pillar: state.pillar };
  buildOverview();   // a phone: the map itself shows the country
  document.querySelectorAll('.cty.sel').forEach(x=>x.classList.remove('sel'));
  svg.querySelectorAll(`.cty[data-iso='${iso}']`).forEach(el => el.classList.add('sel'));
  back.hidden = false; lpane.classList.add('hide'); tip.hidden = true; maprow.classList.add('open');
  renderSide(); updateTiles(); buildNews(); if(want && !changed) worldLegend();
  if(opts.focus) focusSide();   // the reader chose it (a click, Enter): not a deep link at boot
  if(isMobile()){ fixHeight(); setTimeout(() => window.scrollTo({top: side.getBoundingClientRect().top + window.scrollY - 8, behavior: RM.matches ? 'auto' : 'smooth'}), 1150); }
  location.hash = hashFor([iso, state.hz, state.ver]);
  if(changed){
    adm.classList.remove('show'); adm.innerHTML='';
    const geoP = loadGeo(iso);
    let zoomed = false, geoDone = false;
    const finish = () => { if(zoomed && geoDone && state.iso === iso) drawAdmin(iso, true); };
    if(c.bbox) zoomTo(c.bbox, () => { zoomed = true; finish(); }); else { zoomed = true; }
    await geoP; geoDone = true; finish();
  } else {
    await loadGeo(iso);
    if(state.iso === iso) drawAdmin(iso, false);
  }
}
function selectFramework(hz){ selectCountry(state.iso, hz, null, {focus: true}); }
// keyboard and screen-reader readers follow the selection: focus moves to the panel's heading
// when a country or framework opens, and back to the country's callout (else the map) on '← world'
let pendingFocus;   // the country whose callout gets focus back after '← world', once the layout pass has rebuilt it
function focusSide(){ const h = side.querySelector('h3') || side.querySelector('.fhead') || side.querySelector('.crumb'); if(!h) return;
  h.setAttribute('tabindex', '-1'); h.focus({preventScroll: true}); }
// phones hide the map and its callouts in the world view: the country's card in the world list is the target there
function focusWorld(iso){
  const t = (iso && (isMobile() ? side.querySelector(`.wl[data-iso='${iso}']`) : lpane.querySelector(`.cname[data-iso='${iso}']`))) || svg;
  t.focus({preventScroll: true});
  if(document.activeElement !== t) svg.focus({preventScroll: true}); }
function selectVersion(v){ state.ver = v; renderSide(); drawAdmin(state.iso, false); location.hash = hashFor([state.iso, state.hz, v]); }

// ---------- sidebar
function monthStrip(months, acts){ months = months||[]; acts = acts || {};
  return [...MONL()].map((m,i)=>{ const a = acts[i+1], t = a ? tr8('activated: {0}', a.join(', ')) : '';
    return `<span class='mm ${months.includes(i+1)?'on':''}${a?' act':''}'${a?` title='${esc(t)}'`:''}>${m}${a?`<span class='sr'> (${esc(t)})</span>`:''}</span>`; }).join(''); }
// month -> the dates of the framework activations a table row counts (the year shown; all years:
// every one), for the red dots on its monitoring months (owner, 2026-11-02: "a little red dot in the
// frameworks table on the month where frameworks activated"). A year-only date has no month; an
// earlier framework's activation that a row counts (isOld: Somalia drought 2020, 2021) is not on
// the months of the framework the row shows
function actMonths(acts){
  const out = {};
  acts.filter(a => a.type === 'framework_aa' && !isOld(a)).forEach(a => { const d = actDate(a); if(!/^\d{4}-\d{2}/.test(d)) return;
    const k = +d.slice(5, 7); (out[k] ||= []).includes(d.slice(0, 7)) || out[k].push(d.slice(0, 7)); });
  Object.values(out).forEach(v => v.sort());
  return out;
}
// the country's OWN figures, at the top of the panel — never to be confused with the global tiles —
// in one box (D267). With a framework open (`compact`) the box is compact and sits ABOVE the framework's
// name, under a line naming the country: the figures are the country's, every framework of it.
// Each has the global tile's note, on hover, focus or tap (owner, 2026-11-02: "have the same/similar
// tool tips / hovers to the headline figures ... in general, not just Chad"); the note spans the
// panel under the tiles
function countryTiles(c, compact){
  const fws = vis(c), fw = fws.filter(f=>visLayer(f)==='framework');
  const pad = preAdOn(c.fws), preAd = usdOf(pad);   // pre-arranged outside a framework, not yet released (D223)
  const pre = fw.reduce((s,f)=>s+(preOf(f)||0),0) + preAd, cov = fw.reduce((s,f)=>s+(f.covered||0),0), nCov = fw.filter(f=>f.covered).length;
  // pre-arranged now by fund, as the global tile (a past year has no bullets there either)
  const preBul = pastY() || !pre ? [] : fundBullets(withPreAd(partsOf(fw), pad));
  const F = flowFigures(c.fws);   // the global tiles' rule, this country (a retired pin's releases while that layer is on)
  const kind = F.nAd && F.nAd === F.n ? 'non-framework allocation' : F.nAd ? 'activation' : 'framework activation', one = F.n === 1;
  const ACT = {'non-framework allocation': one ? ['non-framework allocation to date', 'non-framework allocation in {0}'] : ['non-framework allocations to date', 'non-framework allocations in {0}'],
               'activation': one ? ['activation to date', 'activation in {0}'] : ['activations to date', 'activations in {0}'],
               'framework activation': one ? ['framework activation to date', 'framework activation in {0}'] : ['framework activations to date', 'framework activations in {0}']};
  const actL = yr(...ACT[kind]) + (F.nAd && F.nAd < F.n ? ', ' + tr8('{0} of them non-framework', F.nAd) : '');
  const apyFw = fw.filter(f => apyIn(f));
  // a past year: the frameworks with no pre-arranged figure for it (updateTiles: noEnv)
  const noEnv = pastY() ? fw.filter(f => !preOf(f)).map(f => tr8(f.hz_label).toLowerCase()) : [];
  // people reached or targeted: the global tile's estimate (reported where CERF has a figure, else
  // targeted; '~' when any figure is a target) — it read 'people reached —' while no report was in
  const hasR = F.nRep || F.nTgt || F.nPtgt, estR = F.nTgt || F.nPtgt;
  const reachL = !F.nCerf && !F.nPool ? tr8('people reached or targeted') : estR ? tr8('people reached or targeted — estimate')
    : F.nRep ? tr8('people reached') : tr8('people reached or targeted: no figure yet');
  let k = 0;
  const tile = (v, l, note, bul) => { const nt = (note || []).filter(Boolean).join(' '), id = `ctn${++k}`;
    if(bul && bul.length && !compact) l += `<ul class='cb'>${bul.map(x => `<li>${esc(x)}</li>`).join('')}</ul>`;
    return nt ? `<div class='ctile hasnote' tabindex='0' aria-describedby='${id}'><div class='v'>${v}</div><div class='l'>${l}</div><div class='tnote' id='${id}' role='tooltip'>${esc(nt)}</div></div>`
              : `<div class='ctile'><div class='v'>${v}</div><div class='l'>${l}</div></div>`; };
  const cap = [compact ? tr8('{0}: all frameworks', tr8(c.name)) : '', allFunds() ? '' : tr8('{0} only', fundWords())].filter(Boolean).join(' · ');
  return `<div class='ctiles${compact ? ' one' : ''}'>` + (cap ? `<div class='ccap'>${esc(cap)}</div>` : '')
    + tile(fw.length, esc(tr8(fw.length === 1 ? 'framework' : 'frameworks')) + (fws.length>fw.length?' · ' + esc(tr8('{0} other', fws.length-fw.length)):''))
    + tile(pre ? money(pre) : '—', esc(pastY() ? tr8('pre-arranged in {0}', YEAR) : tr8('pre-arranged now')),
           (fw.length ? [preNote(), switchNote()].concat(apyTileNotes(apyFw), [noEnv.length ? tr8('No figure for {0}: {1}.', YEAR, noEnv.join(', ')) : '']) : [])
             .concat([preAd ? tr8('{0} of it outside a framework, not yet released', money(preAd)) + '.' : '']), preBul)
    + tile(cov?num(cov):'—', esc(tr8(pastY() ? 'people covered' : 'people covered now')), pastY() && !cov ? [] : covNote(nCov, fw.length, false))
    + tile(F.n, esc(actL))
    + tile(F.n?money(F.usd):'—', esc(yr('released to date', 'released in {0}')), actNote(F).concat([switchNote()]))
    + tile(hasR ? (estR ? '~' : '') + num(F.reached + F.targeted + F.ptargeted) : '—', esc(reachL), reachNote(F).concat([switchNote()]))
    + `</div>`;
}
function hiddenNote(c){
  const h = hidden(c); if(!h.length) return '';
  // its layer on: the fund switch hides it (D201) — the link ticks every fund
  return `<div class='small' style='margin:6px 0;color:#737373'>${esc(tr8('Not drawn by the current layers:'))} ` + h.map(f => f.layers.some(l => LAYERS[l])
      ? `${esc(tr8(f.hz_label))} (<a style='cursor:pointer' onclick='allFundsOn()'>${esc(tr8('no money from {0}', fundWords()))}</a>)`
      : `${esc(tr8(f.hz_label))} (<a style='cursor:pointer' onclick='setLayer("${f.layer}", true)'>${esc(tr8(LAYER_LABEL[f.layer]).toLowerCase())}</a>)`).join(', ') + `</div>`;
}
function renderSide(){
  const c = L[state.iso];
  const crumb = `<div class='crumb'><a onclick='goWorld()'>${esc(tr8('World'))}</a> › ` +
    (state.hz ? `<a onclick='selectCountry("${state.iso}", null, null, {focus: true})'>${esc(tr8(c.name))}</a> › ${esc(tr8(c.fws.find(f=>f.hazard===state.hz)?.hz_label||state.hz))}` : `<b>${esc(tr8(c.name))}</b>`) + `</div>`;
  if(!state.hz){
    const fws = vis(c);
    side.innerHTML = crumb + `<h3>${esc(tr8(c.name))}</h3><div class='muted'>${esc(tr8(c.region||''))} · ${esc(tr8('{0} — select one', nounCount(fws)))}</div>` + countryTiles(c) + hiddenNote(c) +
      `<div class='fwlist'>` + fws.map(f => {
        const v = f.versions.find(x=>x.v===f.current);
        return `<div class='fcardx' style='--hz:${hzColor(f.hazard)}' onclick='selectFramework("${f.hazard}")'>
          <div class='fhead'><b>${iconHTML(f)}${esc(tr8(f.hz_label))}</b><span>${f.general ? '' : badge(f.disp)}${actChip(f)}</span>${f.tech?` <span class='badge b-tech'>${esc(tr8('technical support'))}</span>`:''}</div>
          <table class='mini'>
           <tr><td class='lbl'>${esc(pastY() ? tr8('Version, end of {0}', YEAR) : tr8('Latest version'))}</td><td>${f.current ? `<code>${f.current}</code> <span class='muted'>${esc(tr8('({0} total)', f.versions.length))}</span>` : `<span class="muted">${esc(tr8('no framework version'))}</span>`}</td></tr>
           <tr><td class='lbl'>${esc(tr8('Pre-arranged'))}</td><td>${f.pre_now == null && preAdOn([f]).length ? money(usdOf(preAdOn([f]))) + ` <span class='muted'>(${esc(tr8('outside a framework, not yet released'))})</span>` : money(f.pre_now ?? f.prearranged)}${f.pre_now==null && f.prearranged_year?` <span class='muted'>(${f.prearranged_year})</span>`:''}${apyOf(f) && f.pre_now != null ? apyMark(apyOf(f)) + `<div class='muted'>† ${esc(apyNote(apyOf(f)))}</div>` : ''}</td></tr>
           <tr><td class='lbl'>${esc(tr8('People covered'))}</td><td>${num(f.covered)}</td></tr>
           <tr><td class='lbl'>${esc(tr8('Activations'))}${YEAR!=null?` ${YEAR}`:''}</td><td>${f.n_act_all||'—'}${f.n_adhoc?` <span class='muted'>${esc(tr8('({0} non-framework)', f.n_adhoc))}</span>`:''}</td></tr>
           <tr><td class='lbl'>${esc(tr8('Monitoring'))}</td><td>${monthStrip(v ? v.months : [])}</td></tr>
          </table></div>`; }).join('') + `</div>`;
    annotate(side, side);
    return;
  }
  const f = c.fws.find(x=>x.hazard===state.hz); if(!f){ state.hz=null; return renderSide(); }
  if(!f.versions.length){
    const st = f.status_label ? tr8(f.status_label) : '';   // the sheet's status in words, never its code
    const why = f.general ? esc(tr8('OCHA technical support for anticipatory action in general, not for one hazard, and without a funding commitment.'))
              : f.layer==='adhoc' && !f.activations.some(a => a.type === 'adhoc_aa') ? esc(tr8('Anticipatory-action money pre-arranged for this hazard outside a framework, not yet released.'))
              : f.layer==='adhoc' ? esc(tr8('Non-framework anticipatory-action allocations for this hazard — no framework behind them.'))
              : f.layer==='tech' ? (st ? esc(tr8('OCHA technical support — no framework version in the registry yet (tracking sheets: {0}).', st)) : esc(tr8('OCHA technical support — no framework version in the registry yet.')))
              : st ? esc(tr8('No framework version in the registry yet — status comes from the tracking sheets ({0}).', st)) : esc(tr8('No framework version in the registry yet.'));
    side.innerHTML = crumb + countryTiles(c, true) + fwHeader(c, f) + `<p class='muted'>${why}</p>` + preAdBlock(f) + adhocBlock(f) +
      learningBlock(f, null) + partnersBlock(c, f, null) + subgrantBlock(c)
      // no framework: its page lists the non-framework allocations (owner, 2026-10-30: not a
      // framework page); a pair with none (technical support only) has nothing more to show
      + (f.page && f.activations.some(a => a.type === 'adhoc_aa') ? `<p><a href='${f.page}'>${esc(tr8('every non-framework allocation →'))}</a></p>`
         : f.page && (f.pre_ad || []).length ? `<p><a href='${f.page}'>${esc(tr8('more on this pre-arranged money →'))}</a></p>` : '');
    annotate(side, side);
    return;
  }
  const ver = state.ver || f.current; state.ver = ver;
  const v = f.versions.find(x=>x.v===ver) || f.versions[f.versions.length-1];
  const isCur = v.v === f.current;
  side.innerHTML = crumb + countryTiles(c, true) + fwHeader(c, f) + versionBar(f, v, isCur) +
    (isCur ? '' : f.current ? `<div class='warnbox'>${esc(tr8(pastY() ? 'Viewing another version ({0}). The map shows this version\'s scope.' : 'Viewing an older version ({0}). The map shows this version\'s scope.', tr8(v.superseded?'superseded':(v.status||'past'))))} ${esc(pastY() ? tr8('In force or most recent at the end of {0}', YEAR) : tr8('Most recent'))}: <a onclick='selectVersion("${f.current}")' style='cursor:pointer'>${f.current}</a>.</div>`
       : `<div class='warnbox'>${esc(tr8(f.layers.length ? 'No dated version by the end of {0} (in development by the status reports); showing the latest version.' : 'No dated version by the end of {0}; showing the latest version.', YEAR))}</div>`) +
    factsBlock(f, v) + pillarsBar(f, v) + `<div id='pillarbody'>${pillarBody(f, v)}</div>`;
  annotate(side, side);
}
// a version's pre-arranged money: its envelope (dashboards.envelope_by_fund, the one rule), the
// figure the tiles, the table and the Financing page count — not the document's figure first
// (2026-10-28: Fiji read $3.94M here against the table's $2.75M); the document's own figure, where
// it differs, is a row of its own (pillarBody). A version that allows N activations (per version) shows N
// times its envelope, as the tiles count it. The budget check (fundingBlock) keeps the envelope.
// committed now: only CERF counts N times, and a Country or Regional Fund envelope an activation
// released (pool_spent) no longer counts — prearranged_now's rules; null when nothing is committed
const verPre = v => { if(!(v.envelope > 0)) return null;
  const c = v.env_cerf || 0, x = (v.pool_spent ? 0 : v.envelope - c) + c * (v.apy > 1 ? v.apy : 1);
  return x > 0.5 ? x : null; };
// verPre's figure by fund (owner, 2026-11-03: "put the CERF / country/regional breakdown in the
// per-framework panel"): CERF (counted N times when N activations are allowed, as verPre),
// the Country and Regional Funds with the funds named, a total not split by fund. Its parts add up
// to verPre: a Country or Regional Fund envelope an activation released is no longer counted
function preSplit(v){
  const ef = v.env_funds || []; if(verPre(v) == null || !ef.length) return [];
  const sum = xs => xs.reduce((t, x) => t + x.usd, 0);
  const cerf = sum(ef.filter(x => x.fund === 'cerf')) * (v.apy > 1 ? v.apy : 1);
  const pf = v.pool_spent ? [] : ef.filter(x => x.fund !== 'cerf' && x.fund !== 'all');
  const all = v.pool_spent ? 0 : sum(ef.filter(x => x.fund === 'all'));
  const names = pf.map(x => fundName(x.fund)).filter(x => x && x !== 'unspecified');
  return [cerf > 0.5 && `CERF ${money(cerf)}`,
          pf.length && `${tr8('Country and Regional Funds')} ${money(sum(pf))}${names.length ? ` (${names.join(', ')})` : ''}`,
          all > 0.5 && `${tr8('not split by fund')} ${money(all)}`].filter(Boolean);
}
// ---------- the building blocks of AA: model · plan · funding · learning (always shown)
const PILLARS = ['model', 'plan', 'funding', 'learning'];
function pillarsBar(f, v){
  const F = v.funding, funds = [...new Set(F.fund.map(x=>x.fund))].filter(x=>x!=='unspecified');
  const nTrig = v.triggers.length || v.windows.length || v.n_windows || 0;
  const nDocs = (f.learning_docs||[]).length + (v.learning||[]).length;
  const Pv = (v.partners||[]).length ? v.partners : (([...f.versions].reverse().find(x => (x.partners||[]).length) || {}).partners || []);
  const nPart = new Set(Pv.map(p => (p.name||'').toLowerCase())).size;
  const nUN = new Set(F.agency.map(x => x.agency)).size || v.agencies.length;
  const nA = f.activations.length;
  const boxes = [
    ['model', tr8('Model'), nTrig ? esc(tr8(nTrig > 1 ? '{0} trigger windows' : '{0} trigger window', nTrig)) : (v.basis ? esc(tr8(v.basis)) : '—'),
     esc([v.basis && tr8(v.basis), v.months.length ? tr8('{0} months monitored', v.months.length) : null, nA ? tr8(nA > 1 ? '{0} activations' : '{0} activation', nA) : tr8('never activated')].filter(Boolean).join(' · '))],
    ['plan', tr8('Activities'), nUN ? esc(tr8(nUN > 1 ? '{0} UN agencies funded' : '{0} UN agency funded', nUN)) : '—',
     [v.target_people ? esc(tr8('{0} people targeted', num(v.target_people))) : (f.covered ? esc(tr8('{0} people covered', num(f.covered))) : null), nPart ? esc(tr8(nPart > 1 ? '{0} partners in total' : '{0} partner in total', nPart)) : null].filter(Boolean).join('<br>')],
    ['funding', tr8('Financing'), verPre(v) == null ? '—' : money(verPre(v)) + apyMark(v.apy > 1 && v.apy), esc(verPre(v) != null ? tr8('pre-arranged') + (funds.length?' · '+funds.map(fundName).join(', '):'')
       : v.pool_spent && v.envelope > 0 ? tr8('released by an activation: the Country or Regional Fund envelope ({0}) is no longer committed', money(v.envelope))
       : v.prearranged_doc != null ? tr8('no envelope recorded; the document states {0}', money(v.prearranged_doc)) : tr8(f.tech ? 'technical support only' : 'no figure yet'))],
    ['learning', tr8('Learning'), esc(nDocs ? tr8(nDocs > 1 ? '{0} documents' : '{0} document', nDocs) : tr8('no documents yet')), esc(tr8('evaluations, reviews, reports'))],
  ];
  if(!PILLARS.includes(state.pillar)) state.pillar = 'model';
  return `<div class='pillars four'>` + boxes.map(([k, name, val, sub]) =>
    `<div class='pillar ${state.pillar===k?'on':''}' aria-pressed='${state.pillar===k}' onclick='selectPillar("${k}")'><div class='pk'>${name}</div><div class='pv'>${val}</div><div class='ps'>${sub||''}</div></div>`).join('') + `</div>`;
}
function selectPillar(k){ state.pillar = k; const c = L[state.iso], f = c.fws.find(x=>x.hazard===state.hz); const v = f.versions.find(x=>x.v===state.ver) || f.versions[f.versions.length-1];
  document.querySelectorAll('.pillar').forEach(el=>{ const on = el.getAttribute('onclick').includes(`"${k}"`); el.classList.toggle('on', on); el.setAttribute('aria-pressed', on); });
  const pb = document.getElementById('pillarbody'); pb.innerHTML = pillarBody(f, v); annotate(pb, side); }
function pillarBody(f, v){
  const rows = [];
  const c = L[state.iso];
  if(state.pillar==='funding'){
    if(v.pool_spent && v.envelope > (v.env_cerf || 0)) rows.push([tr8('Released, no longer committed'), `${money(v.envelope - (v.env_cerf || 0))} <span class='muted'>${esc(tr8('the Country or Regional Fund envelope an activation drew on'))}</span>`]);
    const ps = preSplit(v);
    rows.push([tr8('Pre-arranged'), `${verPre(v) == null ? '—' : money(verPre(v))}${v.apy > 1 && verPre(v) != null ? apyMark(v.apy) + ` <span class='muted'>· ${esc(apyNote(v.apy))}</span>` : ''}${v.regional?` <span class='muted'>· ${esc(tr8('regional document total (all countries)'))}</span>`:''}${v.all_in===false?` <span class='muted'>· ${esc(tr8('split budget per window'))}</span>`:v.all_in===true?` <span class='muted'>· ${esc(tr8('all-in'))}</span>`:''}${ps.length ? `<div class='small muted'>${esc(ps.join(' · '))}</div>` : ''}`]);
    // the document's own figure, where it differs from the envelope counted (or there is none)
    // — not when the document's figure IS the figure counted (verPre): a version allowing N
    // activations whose document states the all-activations total (DRC cholera's US$4M, D231), or
    // one whose pooled envelope was released (Somalia floods 2026: the CERF part left)
    const near = (a, b) => Math.abs(a - b) <= 0.01*Math.max(a, b);
    if(v.prearranged_doc!=null && (!(v.envelope > 0) || !near(v.envelope, v.prearranged_doc)) && !(verPre(v) != null && near(verPre(v), v.prearranged_doc))) rows.push([tr8('In the framework document'), `${money(v.prearranged_doc)} <span class='muted'>${esc(tr8("the figure the document states; the tiles, the table and the Financing page count the envelope recorded for the version"))}${v.regional?' · '+esc(tr8('regional document total (all countries)')):''}</span>`]);
    // the page's co-financing figure, else the document's co-financing lines (the split's, kept apart)
    const coL = (v.funding && v.funding.cofin) || [], coT = v.cofin || coL.reduce((t, x) => t + x.usd, 0) || null;
    const coS = v.cofin_sources.length ? v.cofin_sources : v.cofin ? [] : coL.map(x => fundName(x.from));
    if(coT) rows.push([tr8('Co-financing'), `${money(coT)}${coS.length?` <span class='muted'>${esc(coS.join(', '))}</span>`:''}`]);
    if(f.tech) rows.push([tr8('OCHA role'), `<span class='badge b-tech'>${esc(tr8('technical support'))}</span> <span class='muted'>${esc(tr8('no funding commitment'))}</span>`]);
    return miniTable(rows) + fundingBlock(v) + subgrantBlock(c);
  }
  if(state.pillar==='model'){
    rows.push([tr8('Monitored'), `${monthStrip(v.months)}${v.months_src?` <span class='muted'>${esc(tr8(v.months_src))}</span>`:''}${v.months_note?`<div class='small' style='margin-top:3px'>${esc(v.months_note)}</div>`:''}`]);
    if(v.basis||v.indicators.length) rows.push([tr8('Trigger basis'), `${esc(tr8(v.basis||''))}${v.calibration?` · ${esc(v.calibration)}`:''}${v.indicators.length?`<div class='chips'>${v.indicators.map(i=>`<span>${esc(i)}</span>`).join('')}</div>`:''}`]);
    if(v.data_sources.length) rows.push([tr8('Data sources'), esc(v.data_sources.map(d=>typeof d==='string'?d:(d.name||d.source||JSON.stringify(d))).join(', '))]);
    // trigger design, then (at the bottom of the trigger section) the historical activations
    // simulation with the real ones marked in, the table of real activations, scope, docs
    return miniTable(rows) + triggersBlock(v) + actualBlock(f, v) + backtestBlock(f, v) + scopeBlock(v) + techDocsBlock(v);
  }
  if(state.pillar==='plan'){
    if(v.agencies.length) rows.push([tr8('Agencies'), esc(v.agencies.join(', '))]);
    if(v.target_people) rows.push([tr8('People targeted'), num(v.target_people)]);
    if(f.covered && f.current===v.v) rows.push([tr8('People covered'), `${num(f.covered)} <span class='muted'>${esc(tr8('(tracking sheet)'))}</span>`]);
    return miniTable(rows) + activitiesBlock(f, v) + partnersBlock(c, f, v) + sectorBlock(v);
  }
  return learningBlock(f, v);
}
// Learning: curated documents (aa.learning_document, country scope, hazard-matched or
// hazard-less, public only) + the version page's learning links; then the activations
const DOCTYPE = {aar:'AAR', evaluation:'evaluation', impact_evaluation:'impact evaluation', monitoring_report:'monitoring', activation_report:'activation report',
                 case_study:'case study', story:'story', research:'research', guidance:'guidance', trigger_analysis:'trigger analysis', other:'other'};
function learningBlock(f, v){
  const docs = f.learning_docs || [], links = (v && v.learning) || [];
  const n = docs.length + links.length;
  let html = `<h4>${esc(tr8('Learning'))} · ${esc(n ? tr8(n > 1 ? '{0} documents' : '{0} document', n) : tr8('no documents yet'))}</h4>`;
  if(!n) return html + `<div class='muted'>${esc(tr8('No learning documents recorded for this framework yet — after-action reviews, evaluations and activation reports will appear here.'))}</div>`;
  html += `<ul class='small' style='margin:2px 0 6px;padding-left:18px'>`;
  docs.forEach(d => { html += `<li>${d.url?`<a href='${esc(d.url)}' target='_blank' rel='noopener'>${esc(d.title)}</a>`:esc(d.title)}${d.publisher?` · ${esc(d.publisher)}`:''}${d.year?` · ${d.year}`:''}${DOCTYPE[d.type]?` <span class='dtag'>${esc(tr8(DOCTYPE[d.type]))}</span>`:''}${d.stat?`<div class='muted'>${esc(d.stat)}</div>`:''}</li>`; });
  links.forEach(d => { html += `<li>${d.url?`<a href='${esc(d.url)}' target='_blank' rel='noopener'>${esc(d.title||d.url)}</a>`:esc(d.title||'')}${d.date?` <span class='muted'>(${esc(d.date)})</span>`:''} <span class='dtag'>${esc(tr8('framework page'))}</span></li>`; });
  return html + `</ul>`;
}
// Model: technical documentation links (trigger analysis, framework document, validation folder)
function techDocsBlock(v){
  const items = [];
  if(v.analysis_ref) items.push(v.analysis_url ? `<a href='${esc(v.analysis_url)}' target='_blank' rel='noopener'>${esc(tr8('trigger analysis ↗'))}</a> <span class='muted'>${esc(v.analysis_ref)}</span>` : `${esc(tr8('trigger analysis:'))} <code>${esc(v.analysis_ref)}</code>`);
  if(v.doc_url) items.push(`<a href='${esc(v.doc_url)}' target='_blank' rel='noopener'>${esc(tr8('framework document ↗'))}</a>${v.doc_title?` <span class='muted'>${esc(v.doc_title)}</span>`:''}`);
  if(TRIGGER_VALIDATION_URL) items.push(`<a href='${esc(TRIGGER_VALIDATION_URL)}' target='_blank' rel='noopener'>${esc(tr8('trigger validation (Drive) ↗'))}</a>`);
  if(!items.length) return '';
  return `<h4>${esc(tr8('Technical documentation'))}</h4>` + items.map(x=>`<div class='tdoc'>${x}</div>`).join('');
}
// Plan: the framework's partner list (aa.framework_partner, this version or the latest that has one)
const PGROUPS = ['Government', 'UN', 'International NGOs', 'National NGOs', 'Red Cross / Red Crescent', 'Other'];
const ROLE = {implementing:'implementing', sub_grantee:'sub-grantee', technical:'technical', coordination:'coordination', government_counterpart:'counterpart', funding:'funding'};
function partnersBlock(c, f, v){
  const P = (v && v.partners) || [], S = c.subgrants || [];   // the sub-grantees: subgrantBlock, under Financing
  let html = `<h4>${esc(tr8('Partners'))}${P.length?` · ${P.length}`:''}</h4>`;
  if(!P.length && !S.length) return html + `<div class='muted'>${esc(tr8('No partner list yet.'))}</div>`;
  if(P.length){
    html += `<div class='small'>${tr8(P.length > 1 ? '<b>{0} partners</b> named in the framework' : '<b>{0} partner</b> named in the framework', P.length)}${v && v.partners_from ? ` <span class='muted'>${esc(tr8('(from version {0} — none extracted for {1})', v.partners_from, v.v))}</span>` : ''}</div>`;
    PGROUPS.forEach(g => { const rows = P.filter(p=>p.group===g); if(!rows.length) return;
      html += `<div class='pgrp'>${esc(tr8(g))} <span class='muted' style='font-weight:400'>(${rows.length})</span></div>` + rows.map(p =>
        `<div class='prow'>${esc(p.name)}${p.acronym?` (${esc(p.acronym)})`:''}${p.parent?` <span class='muted'>· ${esc(tr8('under {0}', p.parent))}</span>`:''}${p.roles.filter(r => ROLE[r]).map(r=>`<span class='rtag'>${esc(tr8(ROLE[r]))}</span>`).join('')}${p.usd?` <span class='muted'>· ${money(p.usd)}</span>`:''}</div>`).join(''); });
  } else html += `<div class='muted'>${esc(tr8('No partner list extracted from the framework document yet.'))}</div>`;
  return html;
}
// the funded sub-grantees of the country's CERF AA allocations (aa.cerf_subgrant; every hazard of
// the country): who passed how much to whom, as a flow chart and as the list — under the
// framework's Financing tab (D267: it sat with the partners under Activities)
const SUBGRANT_TOP = 10;
function subgrantBlock(c){
  const S = c.subgrants || []; if(!S.length) return '';
  const tot = S.reduce((s,a)=>s+a.partners.reduce((t,p)=>t+(p.usd||0),0),0), nP = S.reduce((s,a)=>s+a.partners.length,0);
  let html = `<h4>${esc(tr8('Funded sub-grantees'))} <span class='muted' style='text-transform:none'>${esc(tr8('(CERF AA allocations, {0}, all hazards)', tr8(c.name)))}</span></h4>
      <div class='small'>${esc(tr8(nP > 1 ? '{0} sub-grants' : '{0} sub-grant', nP))} · ${money(tot)}</div>`;
  // the flow: each agency to the sub-grantees it funded — the largest named, the rest together
  const by = {}; S.forEach(a => a.partners.forEach(p => { if(p.usd > 0) by[p.name] = (by[p.name] || 0) + p.usd; }));
  const names = Object.keys(by).sort((a, b) => by[b] - by[a] || a.localeCompare(b));
  if(names.length > 1 || S.length > 1){
    const top = new Set(names.slice(0, names.length > SUBGRANT_TOP + 1 ? SUBGRANT_TOP : names.length));
    const other = tr8('Other sub-grantees ({0})', names.length - top.size), L2 = {};
    S.forEach(a => a.partners.forEach(p => { if(!(p.usd > 0)) return; const k = a.agency + '\u0001' + (top.has(p.name) ? p.name : other); L2[k] = (L2[k] || 0) + p.usd; }));
    const ag = S.map(a => [a.agency, a.partners.reduce((t, p) => t + (p.usd || 0), 0)]).filter(x => x[1] > 0).sort((a, b) => b[1] - a[1]).map(x => x[0]);
    const CW = Math.max(280, Math.min(560, (side.clientWidth || 420) - 36));
    html += sankeySVG({columns:[ag.map(a => ({id:'a:'+a, label:a})), [...top].concat(names.length > top.size ? [other] : []).map(x => ({id:'p:'+x, label:x}))],
      links: Object.entries(L2).map(([k, v]) => { const [a, x] = k.split('\u0001'); return {s:'a:'+a, t:'p:'+x, v}; }), width:CW, fmt:money, labelL:64, labelW:Math.round(CW * 0.44), labelMax:Math.max(22, Math.round(CW * 0.44 / 7.2)), label:tr8('agency to sub-grantee')});
  }
  return html + S.map(a =>
      `<div class='pgrp'>${esc(a.agency)} <span class='muted' style='font-weight:400'>· ${money(a.partners.reduce((t,p)=>t+(p.usd||0),0))}</span></div>` +
      a.partners.map(p=>`<div class='prow'>${esc(p.name)}${p.acronym&&p.acronym!==p.name?` (${esc(p.acronym)})`:''}${p.type?`<span class='rtag'>${esc(p.type)}</span>`:''}${p.usd?` <span class='muted'>· ${money(p.usd)}</span>`:''}</div>`).join('')).join('');
}
// Activities: what each organisation does under the version, in a line or two (aa.framework_activity,
// D196), read from its public framework document: the organisations named first, by budget (largest
// first; alphabetical where no split is recorded), then a line for a group (GROUP_LINE: a fund's NGO
// partners, government and partners, all agencies). A version without
// lines of its own points to the version of the same framework that has them (activities_from)
const GROUP_LINE = /^(NGO partners|Government and partners|All agencies)\b/;
function activitiesBlock(f, v){
  const A = (v && v.activities) || [];
  let html = `<h4>${esc(tr8('Activities by organisation'))}</h4>`;
  if(!A.length){
    if(f.disp === 'retired' && !(v && v.activities_from)) return '';   // a retired framework: nothing to come
    return html + `<div class='muted small'>${esc(tr8('No summary of the activities yet.'))}${v && v.activities_from ? ` <a href='#' onclick='selectVersion("${esc(v.activities_from)}"); return false;'>${esc(tr8('See version {0}', v.activities_from))}</a>` : ''}</div>`;
  }
  const usd = groupBy(v.funding.agency, x => x.agency, x => x.usd);
  const rows = [...A].sort((a, b) => GROUP_LINE.test(a.agency) - GROUP_LINE.test(b.agency)
    || (usd[b.agency] || 0) - (usd[a.agency] || 0) || a.agency.localeCompare(b.agency));
  html += rows.map(a => `<div class='act'><span class='ag'>${esc(a.agency)}</span>${a.sector ? ` <span class='muted'>· ${esc(a.sector)}</span>` : ''}<div>${esc(a.text)}</div></div>`).join('');
  return html + `<div class='muted small' style='margin-top:4px'>${v.doc_url ? `<a href='${esc(v.doc_url)}' target='_blank' rel='noopener'>${esc(tr8('Summarised from the framework document'))} ↗</a>` : esc(tr8('Summarised from the framework document'))}</div>`;
}
function miniTable(rows){ return rows.length ? `<table class='mini' style='margin-top:4px'>${rows.map(([k,val])=>`<tr><td class='lbl'>${esc(k)}</td><td>${val}</td></tr>`).join('')}</table>` : ''; }
function sectorBlock(v){
  const F = v.funding; if(!F.sector.length) return '';
  const tot = groupBy(F.sector, x=>x.sector, x=>x.usd);
  const keys = Object.keys(tot).sort((a,b)=>tot[b]-tot[a]);
  return `<h4>${esc(tr8('Budget by sector'))}</h4><table class='mini'><tr><th>${esc(tr8('sector'))}</th><th class='num'>USD</th></tr>` + keys.map(k=>`<tr><td>${esc(k)}</td><td class='num'>${money(tot[k])}</td></tr>`).join('') + `</table>`;
}
// the fund a non-framework allocation came from, in words (owner, 2026-10-28: the panel must say
// which fund): CERF; a country's pooled fund; a regional fund's window for the country (the
// Eastern and Southern Africa fund by name); a pooled fund not recorded. x.fk: [kind, region], from
// the fund registry (_fund_kind in Python)
const REGION_FUND = {esa: 'Eastern and Southern Africa Regional Humanitarian Fund'};
function fundTitle(x, c){
  const [k, rg] = x.fk || [x.fund === 'cerf' ? 'cerf' : 'unrecorded', null], cn = tr8(c.name);
  return k === 'cerf' ? 'CERF'
    : k === 'country' ? tr8('Country-Based Pooled Fund for {0}', cn)
    : k === 'regional' ? tr8('{0} — {1} window', tr8(REGION_FUND[rg] || 'Regional Humanitarian Pooled Fund'), cn)
    : tr8('a pooled fund (which one is not recorded)'); }
// the pair's money pre-arranged outside a framework and not yet released (D223), in place in the
// year shown: the fund, the amount, since when and the people it targets
function preAdBlock(f){
  const c = L[state.iso], rows = LAYERS.adhoc ? preAdRows(f, true) : []; if(!rows.length) return '';
  // a record that has ended (a past year's view): until when
  const ended = x => x.until ? ' · ' + esc(tr8('until {0}', dayOf(x.until) ? shortDate(x.until) + ' ' + String(x.until).slice(0, 4) : String(x.until))) : '';
  return `<h4>${esc(tr8('Pre-arranged, not yet released ({0})', rows.length))}</h4>` + rows.map(x => `<div class='trig'><div class='tn'>${esc(fundTitle(x, c))}</div>
      <div class='tt'><b>${x.usd != null ? money(x.usd) : esc(tr8('amount not recorded'))}</b> · ${esc(tr8('since {0}', preAdWhen(x)))}${ended(x)}${x.people ? ' · ' + esc(tr8('{0} people targeted', num(x.people))) : ''}</div></div>`).join('')
    + `<p class='muted small'>${esc(tr8('Set aside by the fund for anticipatory action outside a framework. It counts as pre-arranged money, and as released money only once the fund releases it.'))}</p>`;
}
// the pair's non-framework allocations (in the year shown), one item each (D269): the fund and,
// for a CERF one, the code of the CERF allocation behind it (a link to CERF's page); the amount
// and the year; then the allocation's title, its people (planned, reached), agencies and sectors.
// The allocation's own total is shown only where it differs from the amount recorded before any
// refund by 1% or more and the two read differently.
function adhocBlock(f){
  const c = L[state.iso], A = f.adhoc_cerf || [];
  const acts = f.activations.filter(a => a.type === 'adhoc_aa' && (YEAR == null || String(a.date).slice(0, 4) === String(YEAR)));
  if(!acts.length) return '';
  const CW = Math.max(280, Math.min(560, (side.clientWidth || 420) - 36)), used = new Set();
  // the allocation of the row's own code first; else, as before, one of the same activation
  const cerfOf = (a, x) => { const free = p => !used.has(p.code);
    const p = (x.code && A.find(p => free(p) && p.code === x.code)) || A.find(p => free(p) && p.event === String(a.date));
    if(p) used.add(p.code); return p; };
  const gross = x => x.usd == null ? null : x.usd + (x.refund || 0);
  const differs = (p, x) => !p.part && p.usd != null
    && (gross(x) == null || (money(p.usd) !== money(gross(x)) && Math.abs(p.usd - gross(x)) >= 0.01 * p.usd));
  const people = p => [p.planned ? tr8('{0} people planned', num(p.planned)) : null,
                       p.reached ? tr8('{0} reached', num(p.reached)) : null].filter(Boolean).join(' · ');
  const detail = (p, x) => `${p.title?`<div class='tm'>${esc(p.title)}</div>`:''}
      ${people(p) ? `<div class='tm'>${esc(people(p))}</div>` : ''}
      ${differs(p, x) ? `<div class='tm'>${esc(gross(x) == null ? tr8('This CERF allocation is {0}.', money(p.usd)) : tr8('This CERF allocation is {0}; the amount recorded here is {1}. The people, agencies and sectors shown here are the whole allocation’s.', money(p.usd), money(gross(x))))}</div>` : ''}
      ${p.part?`<div class='tm'>${esc(x.usd != null ? tr8('Only {0} of this {1} CERF allocation was anticipatory action. The people, agencies and sectors shown here are the whole allocation’s.', money(x.usd), money(p.usd)) : tr8('Only part of this {0} CERF allocation was anticipatory action. The people, agencies and sectors shown here are the whole allocation’s.', money(p.usd)))}</div>`:''}
      ${p.agencies.length?`<div class='small' style='margin-top:4px'><b>${esc(tr8('Agencies'))}</b></div>` + hbarsSVG(p.agencies.map(x=>({label:x.agency, v:x.usd})), {width:CW, fmt:money, colorBy:'a', label:tr8('CERF allocation by agency')}):''}
      ${p.sectors.length?`<div class='small' style='margin-top:4px'><b>${esc(tr8('Sectors'))}</b></div>` + hbarsSVG(p.sectors.map(x=>({label:x.sector, v:x.usd})), {width:CW, fmt:money, color:'#737373', label:tr8('CERF allocation by sector')}):''}
      <div class='tm'>${esc(p.how === 'recorded allocation code' ? tr8('Allocation code recorded with the non-framework allocation.') : tr8('No allocation code is recorded with this amount. The allocation shown is the CERF allocation of the same country, year and emergency type.'))}</div>`;
  const rows = acts.flatMap(a => (a.funding && a.funding.length ? a.funding : [{fund: null, usd: null}]).map(x => ({a, x})));
  return `<h4>${esc(tr8('Non-framework allocations ({0})', rows.length))}</h4>` + rows.map(({a, x}) => {
    const p = x.fund === 'cerf' ? cerfOf(a, x) : null;
    return `<div class='trig'><div class='tn'>${esc(x.fund ? fundTitle(x, c) : tr8('fund not recorded'))}${p ? ` · <a href='${esc(p.url)}' target='_blank' rel='noopener'>${esc(p.code)} ↗</a>` : ''}</div>
      <div class='tt'><b>${x.usd != null ? money(x.usd) : esc(tr8('amount not recorded'))}</b>${x.usd != null ? withNote(x, !!p) : ''} · ${esc(String(a.date).slice(0, 4))}</div>
      ${p ? detail(p, x) : x.fund === 'cerf' ? `<div class='tm'>${esc(tr8('No CERF allocation found for this allocation in the CERF data.'))}</div>` : ''}</div>`; }).join('');
}
function groupBy(rows, kf, vf){ const m = {}; rows.forEach(r=>{ const k = kf(r); m[k] = (m[k]||0) + (vf(r)||0); }); return m; }
function fwHeader(c, f){
  return `<h3 style='display:flex;align-items:center;gap:8px'>${iconHTML(f)}<span>${esc(tr8(c.name))} — ${esc(tr8(f.hz_label))}</span></h3>
   <div>${pastY() && !f.layers.length ? `<span class='badge b-retired'>${esc(tr8('no framework at the end of {0}', YEAR))}</span>` : f.general ? '' : badge(f.disp)}${f.tech?` <span class='badge b-tech'>${esc(tr8('OCHA technical support'))}</span>`:''}${actChip(f)} ${f.ring ? `<span class='small' style='color:#815017'>&bull; ${esc(tr8('in its monitoring season'))}</span>` : ''}
   ${f.in_force && f.in_force!==f.current ? ` <span class='muted'>· ${esc(tr8('tracking view in force: {0}', f.in_force))}</span>` : ''}</div>`;
}
function versionBar(f, v, isCur){
  const opts = [...f.versions].reverse().map(x=>`<option value='${x.v}' ${x.v===v.v?'selected':''}>${x.v}${x.v===f.current?' ' + esc(pastY() ? tr8('(at the end of {0})', YEAR) : tr8('(latest)')):''} — ${esc(tr8(x.superseded?'superseded':(x.status||'?')))}</option>`).join('');
  return `<div class='verbar'><label class='small'>${esc(tr8('Version'))}</label><select onchange='selectVersion(this.value)'>${opts}</select>
    ${v.doc_url ? `<a class='docbtn' href='${esc(v.doc_url)}' target='_blank' rel='noopener' title='${esc(v.doc_title||'')}'>${esc(tr8('Framework doc ↗'))}</a>` : `<span class='badge b-retired'>${esc(tr8('no document link'))}</span>`}</div>`;
}
function factsBlock(f, v){
  const rows = [];
  rows.push([tr8('Status'), `${verBadge(v.superseded?'superseded':v.status)}${v.endorsed_by?` <span class='muted'>${esc(tr8('endorsed by {0}', v.endorsed_by))}</span>`:''}${v.superseded?` <span class='muted'>· ${esc(tr8('a newer endorsed version exists'))}</span>`:''}`]);
  if(v.windows.length){ const n = v.windows.filter(w=>w.triggered===true).length, m = v.windows.length;
    rows.push([tr8('Triggered'), `${n ? tr8(m > 1 ? '<b>{0}</b> of {1} windows' : '<b>{0}</b> of {1} window', n, m) : esc(tr8(m > 1 ? 'none of {0} windows' : 'none of {0} window', m))}${v.fully_triggered?` <span class='badge b-endorsed'>${esc(tr8('fully triggered'))}</span>`:''}${n&&!v.fully_triggered?` <span class='muted'>· ${esc(tr8('partial (independent windows)'))}</span>`:''}`]); }
  rows.push([tr8('Valid'), `${v.valid_from||'?'} → ${v.valid_until||`<span class="muted">${esc(tr8('open'))}</span>`}${v.valid_until_source?` <span class='muted'>(${esc(v.valid_until_source)})</span>`:''}`]);
  if(v.doc_title) rows.push([tr8('Document'), `${esc(v.doc_title)}${v.doc_date?` <span class='muted'>(${v.doc_date})</span>`:''}`]);
  if(v.supersedes) rows.push([tr8('Supersedes'), `<a onclick='selectVersion("${esc(v.supersedes)}")' style='cursor:pointer'>${esc(v.supersedes)}</a>`]);
  return `<table class='mini' style='margin-top:6px'>${rows.map(([k,val])=>`<tr><td class='lbl'>${k}</td><td>${val}</td></tr>`).join('')}</table>`;
}
// two window names for one window: the same words, or one's words inside the other's as whole
// words ('Déclencheur I' is not inside 'Déclencheur II'; D267)
const winKey = s => String(s).toLowerCase().replace(/[^a-z0-9]+/g,' ').trim();
function sameWin(a, b){ if(!a||!b) return false; a = winKey(a); b = winKey(b); if(!a||!b) return false;
  return a===b || (' '+a+' ').includes(' '+b+' ') || (' '+b+' ').includes(' '+a+' '); }
// the windows a name points at: the one of the same name if there is one, else every one it names
// ('readiness (21 Oct) + action (22 Oct)' is both)
function winsOf(list, name, key = x => x){ if(!name) return [];
  const ex = list.filter(x => winKey(key(x)) === winKey(name)); return ex.length ? ex : list.filter(x => sameWin(key(x), name)); }
// a window as the reader knows it: the trigger's own name where one matches, and never the
// single-window code (D213: 'ws' is a code)
function winLabel(v, w){
  const T = v.triggers || [], nm = t => t.window || t.trigger || Object.values(t)[0];
  const m = winsOf(T, w, nm), t = m.length === 1 ? m[0] : (w === 'ws' && T.length === 1 ? T[0] : null), n = t ? String(nm(t)) : null;   // one trigger only: 'Jamuna' covers a readiness and an action trigger
  return n && n.toLowerCase() !== String(w).toLowerCase() ? n : w === 'ws' ? tr8('Single window') : String(w);
}
// The trigger mechanism statistics, set out as the grey box of the framework documents (D267:
// "our standard gray boxes ... that's what people are used to"): one row per window — its return
// period, its probability of activation in a year, the years (or storms) in which the historical
// simulation has it activating — then the overall figures. Every window of the version is in the
// box, with what the table it replaces also gave (basis, budget, whether it triggered) under its name.
function statsBlock(v){
  const W = v.windows; if(!W.length) return '';
  const bt = v.backtest, use0 = bt ? bt.in_use_from : null, isSim = r => !(use0 != null && r.year >= use0);
  // the years (storms) the simulation has the window activating: none listed for a window with no
  // analysis span or no column in the simulation (it was never tested)
  const yrs = w => w.years == null || !(bt && bt.windows.includes(w.name)) ? null
    : bt.rows.filter(r => isSim(r) && r.fired.includes(w.name)).map(r => r.label && !String(r.label).includes(r.year) ? `${r.label} ${r.year}` : String(r.label || r.year)).reverse();
  // a window's figures are the simulation's, never a stated one (the stated window figures of the
  // registry mix trigger thresholds with statistics: D267); the overall row says its own source
  const pct = x => (x * 100).toFixed(0) + '%', rpY = x => tr8('{0} years', x.toFixed(1)), B = (s, x) => esc(s).replace('\u0001', `<b>${esc(x)}</b>`);   // s: tr8(…, '\u0001'), a literal the build can find
  let any = v.rp != null;
  const rows = W.map(w => { const y = yrs(w), F = y == null ? {rp: null, prob: null} : {rp: w.rp, prob: w.prob}; if(F.rp != null || F.prob != null || (y && y.length)) any = true;
    const sub = [w.basis ? tr8(w.basis) : '', w.all_in === true ? tr8('all-in') : '', w.budget ? tr8('budget {0}', money(w.budget)) : '',
                 w.triggered === true ? tr8('triggered') + (w.triggered_on ? ' ' + w.triggered_on : '') : w.triggered === false ? tr8('not triggered') : '',
                 w.from != null && w.to != null ? (w.years != null && w.years !== w.to - w.from + 1 ? tr8('analysis {0}–{1}, {2} years with data', w.from, w.to, w.years) : tr8('analysis {0}–{1}', w.from, w.to)) : ''].filter(Boolean).join(' · ');
    return `<tr><th scope='row'>${esc(winLabel(v, w.name))}${sub ? `<div class='ts-sub'>${esc(sub)}</div>` : ''}</th><td class='num'>${F.rp != null ? esc(rpY(F.rp)) : '—'}</td><td class='num'>${F.prob != null ? pct(F.prob) : '—'}</td><td>${y == null ? '—' : y.length ? esc(y.join(', ')) : esc(tr8('none'))}</td></tr>`; }).join('');
  const overall = v.rp != null ? `<tfoot><tr><td colspan='4' title='${esc(rpTitle(v))}'>${B(tr8('Overall return period: {0}', '\u0001'), rpY(v.rp))}${v.rp_prob != null ? ` · ${B(tr8('Overall probability of activation: {0}', '\u0001'), pct(v.rp_prob))}` : ''} · ${esc(v.rp_src === 'stated' ? tr8('as the framework states it') : tr8('from the historical simulation'))}</td></tr></tfoot>` : '';
  const how = esc(tr8('Each window: from the historical simulation.')) + (bt && bt.per_event ? ' ' + esc(tr8('The return periods count the years with at least one storm that would have activated; the list names every storm.')) : '');
  return `<h4>${esc(tr8('Trigger mechanism statistics'))}</h4><div class='small muted'>${any ? how : esc(tr8('No statistics are recorded for this version yet.'))}</div>
    <table class='tstat'><thead><tr><th>${esc(tr8('Window'))}</th><th class='num'>${esc(tr8('Return period'))}</th><th class='num'>${esc(tr8('Activation probability'))}</th><th>${esc(bt && bt.per_event ? tr8('Storms activated in the simulation') : tr8('Years activated in the simulation'))}</th></tr></thead><tbody>${rows}</tbody>${overall}</table>`;
}
function triggersBlock(v){
  let html = '';
  if(v.triggers.length){
    html += `<h4>${esc(tr8(v.triggers.length > 1 ? 'Triggers ({0} windows)' : 'Triggers ({0} window)', v.triggers.length))}</h4>`;
    v.triggers.forEach(t => {
      const name = t.window || t.trigger || t.component || Object.values(t)[0];
      const sub = [t.basin, t.basis && tr8(t.basis), t.country].filter(Boolean).join(' · ');
      const ind = t.indicator || t.indicators || '', thr = t.threshold || t.condition || '';
      const meta = [t['lead time'] ? tr8('lead {0}', t['lead time']) : null, t['return period'] ? tr8('RP {0}', t['return period']) : null,
                    t.releases ? tr8('releases: {0}', t.releases) : null].filter(Boolean);
      const bt = winsOf(v.windows, name, w => w.name)[0];
      html += `<div class='trig'><div class='tn'>${esc(name)}${sub?` <span class='muted'>· ${esc(sub)}</span>`:''}</div>
        <div class='tt'>${esc(ind)}${ind&&thr?' — ':''}<b>${esc(thr)}</b></div>
        ${meta.length?`<div class='tm'>${esc(meta.join(' · '))}</div>`:''}
        ${bt && bt.triggered===true?`<div class='tm'><b style='color:#C15025'>${esc(tr8('triggered'))}${bt.triggered_on?' '+bt.triggered_on:''}</b></div>`:''}
      </div>`;
    });
  }
  html += statsBlock(v);
  if(!html) html = `<h4>${esc(tr8('Triggers'))}</h4><div class='muted'>${esc(tr8('No structured trigger information for this version yet — see the framework document.'))}</div>`;
  return html;
}
// a fund as the pages name it ('CERF', 'CBPF AFG'; dashboards.fund_label), never its code; a
// financier recorded in words is shown as written; a regional fund's window filed under a cbpf-
// code as the regional fund it is ('RHPF AP VUT', window.FUNDLAB from the fund registry)
function fundName(x){ return x === 'cerf' ? 'CERF' : x === 'cbpf-unspecified' ? 'CBPF'
  : (window.FUNDLAB || {})[x] || (/^(cbpf|rhpf)(-[a-z]+)+$/.test(x || '') ? x.toUpperCase().replace(/-/g, ' ') : x); }
function fundingBlock(v){
  const F = v.funding, CO = F.cofin || []; if(!F.agency.length && !F.sector.length && !F.fund.length && !CO.length) return '';
  // budget sanity: the split rows (one source per version, v_window_funding_split) must not
  // add up to more than the version's envelope — a flag here is a genuine data problem
  const splitTot = F.fund.reduce((s,x)=>s+x.usd,0), env = v.envelope ?? v.prearranged_doc;
  const over = env != null && splitTot > env * 1.01;
  // no split of the pre-arranged money (only co-financing lines): no split line either
  let html = !F.fund.length ? '' : `<div class='small' style='margin:8px 0 4px'>${esc(tr8('Split total'))} <b>${money(splitTot)}</b>${env!=null?' ' + esc(tr8('of a {0} envelope', money(env))):' — ' + esc(tr8('no envelope recorded'))}${F.src==='sheet'?` <span class="muted">${esc(tr8('(tracking sheet)'))}</span>`:''}${over?`<span class='warntag' title='${esc(tr8('the agency × sector split adds up to more than the version envelope'))}'>${esc(tr8('split exceeds envelope'))}</span>`:''}</div>`;
  if(F.fund.length > 1) html += `<div class='small muted'>${esc(tr8('By fund:'))} ${F.fund.map(x=>`${esc(fundName(x.fund))} ${money(x.usd)}`).join(' · ')}</div>`;
  // an agency's own co-financing: beside the split, never in it (the split is the pre-arranged money)
  if(CO.length) html += `<div class='small muted'>${esc(tr8('Co-financing, not in the split:'))} ${CO.map(x=>`${esc(fundName(x.from))} ${money(x.usd)}`).join(' · ')}</div>`;
  const CW = Math.max(280, Math.min(560, (side.clientWidth || 420) - 36));
  const bars = (rows, label) => { const m = groupBy(rows, x=>x[label], x=>x.usd);
    return hbarsSVG(Object.entries(m).sort((a,b)=>b[1]-a[1]).map(([k,u])=>({label:k, v:u})), {width:CW, fmt:money, label:tr8(label === 'agency' ? 'budget by agency' : 'budget by sector'), colorBy: label==='agency' ? 'a' : null, color:'#737373'}); };
  if(F.agency.length) html += `<h4>${esc(tr8('Budget by agency'))}</h4>` + bars(F.agency, 'agency');
  if(F.sector.length) html += `<h4>${esc(tr8('Budget by sector'))}</h4>` + bars(F.sector, 'sector');
  if((F.pair||[]).length > 1){
    const ag = [...new Set(F.pair.map(x=>x.agency))], se = [...new Set(F.pair.map(x=>x.sector))];
    html += `<h4>${esc(tr8('Sectors by agency'))}</h4>` + sankeySVG({columns:[ag.map(a=>({id:'a:'+a, label:a})), se.map(x=>({id:'s:'+x, label:x}))],
      links: F.pair.map(x=>({s:'a:'+x.agency, t:'s:'+x.sector, v:x.usd})), width:CW, fmt:money, labelW:110, label:tr8('agency to sector')});
  }
  return html;
}
function scopeBlock(v){
  const s = v.scope; if(!s) return '';
  const names = (L[state.iso].area_names) || {};
  const nm = pcs => pcs.map(p => names[p] || p).sort((a,b)=>a.localeCompare(b));
  let html = `<h4>${esc(tr8('Geographic scope'))}${v.admin_level!=null?` <span class='muted' style='text-transform:none'>${esc(tr8('(trigger at admin {0})', v.admin_level))}</span>`:''}</h4>`;
  if(s.inherited_from) html += `<div class='warnbox'>${esc(tr8('Scope not yet extracted for this version — the map shows the {0} scope.', s.inherited_from))}</div>`;
  if(s.approx) html += `<div class='warnbox'>${esc(s.unmatched.length ? tr8("The framework's zone could not be mapped to admin areas ({0}) — the whole country is shown.", s.unmatched.join('; ')) : tr8("The framework's zone could not be mapped to admin areas — the whole country is shown."))}</div>`;
  const nt = (s.tiers||[]).length;
  if(nt){
    html += s.tiers.map((t,i)=>`<div class='scopelist'><span class='sq' style='display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:-1px;background:${shade(hzColor(state.hz), nt>1?i/(nt-1):0)}'></span><b>${esc(t.label||tr8('named areas'))}</b>${t.rest ? ' — ' + esc(tr8(t.whole ? 'the whole country, the areas above included' : 'everywhere not named above')) : `: ${nm(t.pcodes).map(esc).join(', ')}`}</div>`).join('');
  } else if(s.national && !s.approx) html += `<div class='scopelist'>${esc(tr8('National trigger — whole country.'))}</div>`;
  else if(s.pcodes.length) html += `<div class='scopelist'>${nm(s.pcodes).map(esc).join(', ')}</div>`;
  if(!s.national && !s.pcodes.length && !s.inherited_from) html += `<div class='muted'>${esc(tr8('Scope not extracted for this version yet.'))}</div>`;
  if(s.unmatched.length && !s.approx) html += `<div class='small' style='margin-top:4px;color:#815017'>${esc(tr8('Not on the map (no boundary match):'))} ${s.unmatched.map(esc).join('; ')}</div>`;
  return html;
}
// the link for a real activation: its announcement, else its CERF allocation page
function actLinks(a){
  const out = [];
  if(a.url) out.push(`<a href='${esc(a.url)}' target='_blank' rel='noopener'>${esc(tr8('announcement↗'))}</a>`);
  (a.funding||[]).forEach(x => { if(x.cerf_url) out.push(`<a href='${esc(x.cerf_url)}' target='_blank' rel='noopener'>${esc(tr8('CERF allocation↗'))}</a>`); });
  return [...new Set(out)];
}
// what a funding line carries beside its amount: the allocation it is net of and the money
// refunded after the activation was stopped ('$2.3M (of $4.5M; $2.3M refunded)'), an amount
// entered before OneGMS recorded the allocation. With a CERF allocation shown beside it (the Map's
// non-framework list, D269, which finds one by country, year and emergency type), the note says only
// that no code is recorded: OneGMS may well hold the allocation already.
const fundNote = (x, found) => [x.refund ? tr8('of {0}; {1} refunded', money(x.usd + x.refund), money(x.refund)) : null,
                       x.prov ? (found ? tr8('provisional: entered by hand, no allocation code recorded') : tr8('provisional until OneGMS records it')) : null].filter(Boolean).join('; ');
const withNote = (x, found) => fundNote(x, found) ? ` (${esc(fundNote(x, found))})` : '';
function actMoney(a){ return (a.funding||[]).filter(x=>x.usd!=null).map(x=>`${esc(a.type === 'adhoc_aa' && state.iso ? fundTitle(x, L[state.iso]) : fundName(String(x.fund)))} ${money(x.usd)}${withNote(x)}`).join(' + ') || (a.released ? money(a.released) : ''); }
function realMark(a, v){
  const old = !!(v && a.version && a.version !== v.v && !String(a.version).startsWith(v.v) && !String(v.v).startsWith(a.version));
  const title = `${a.date} · ${a.window||tr8('window not recorded')}${actMoney(a)?' · '+actMoney(a):''}${old?' · ' + tr8('under version {0}', a.version):''}${a.full===false?' · ' + tr8('partial'):''}`;
  const href = a.url || ((a.funding||[]).find(x=>x.cerf_url)||{}).cerf_url;
  return href ? `<a class='rm ${old?'old':''}' href='${esc(href)}' target='_blank' rel='noopener' title='${esc(title)}'></a>`
              : `<span class='rm ${old?'old':''}' title='${esc(title)}'></span>`;
}
// historical activations: the simulation of this version's triggers (one row per year or storm,
// one column per window), with every REAL activation of the framework marked into the grid
function backtestBlock(f, v){
  const bt = v.backtest; if(!bt) return '';
  const trigName = w => esc(winLabel(v, w));
  const rows = bt.rows.map(r => ({...r, real:{}, realYear:[]}));
  f.activations.filter(a => a.type === 'framework_aa').forEach(a => {
    const y = +String(a.date).slice(0,4), cols = winsOf(bt.windows, a.window);
    if(!y) return;
    let r = bt.per_event ? null : rows.find(x => x.year === y && !x.label);
    if(!r){ r = {year:y, label: bt.per_event ? tr8('activation') : null, fired:[], real:{}, realYear:[], extra:true}; rows.push(r); }
    if(cols.length) cols.forEach(col => (r.real[col] ??= []).push(a)); else r.realYear.push(a);
  });
  rows.sort((a,b) => b.year - a.year || String(a.label||'').localeCompare(String(b.label||'')));
  // from the year the version took effect: real activations only (its backtest was fixed before)
  const use0 = bt.in_use_from || null, inUse = y => use0 != null && y >= use0;
  const useTip = y => bt.in_use_to && y > bt.in_use_to
    ? tr8('{0}: after version {1} was replaced ({2}) — real activations only', y, v.v, bt.in_use_to)
    : tr8('{0}: version {1} in use (took effect {2}) — real activations only; its simulation covers the years before', y, v.v, v.valid_from || use0);
  const simYears = new Set(bt.rows.filter(r => !inUse(r.year)).map(r => r.year));
  // a tested storm's value for the trigger (D189): ' · 49,587 people exposed to …'
  const val = (r, w) => r && r.vals && r.vals[w] != null ? ` · ${num(r.vals[w])}${bt.units && bt.units[w] ? ' ' + bt.units[w] : ''}` : '';
  const dot = (w, r) => `<span class='bt-dot' style='background:${hzColor(f.hazard)}' title='${esc((r && r.when && r.when[w] ? tr8('would have activated on {0} (simulation)', r.when[w]) : tr8('would have activated in {0} (simulation)', r ? r.year : tr8('that year'))) + val(r, w))}'></span>`;
  const cell = (r, w) => inUse(r.year) ? `<td class='bt-c bt-use' title='${esc(useTip(r.year))}'>`
    : r.tested && (r.na||[]).includes(w) ? `<td class='bt-c bt-na' title='${esc(tr8('no record to test this trigger against'))}'>`
    : r.tested && !r.fired.includes(w) ? `<td class='bt-c' title='${esc(tr8('would not have activated') + val(r, w))}'>`
    : simYears.has(r.year) && !r.extra ? `<td class='bt-c'>`
    : `<td class='bt-c bt-na' title='${esc(tr8('{0} is not covered by the historical simulation', r.year))}'>`;
  // the key first: what a dot and a ring are, before the grid (D267)
  const key = `<div class='small bt-key'>${dot()} ${esc(tr8('would have activated (simulation)'))} · <span class='rm'></span> ${esc(tr8('activated, money released'))} · <span class='rm old'></span> ${esc(tr8('activated under an earlier version'))}${use0 ? ` · <span class='bt-sw bt-use'></span> ${esc(tr8('version in use: real activations only'))}` : ''}${bt.rows.some(r => (r.na||[]).length) ? ` · <span class='bt-sw bt-na'></span> ${esc(tr8('no record to test this trigger against'))}` : ''}</div>`;
  let html = `<h4>${esc(tr8('Simulated historical activations'))}</h4>
    <div class='small' style='margin-bottom:4px'>${esc(tr8(bt.per_event ? 'Simulation {0}–{1}: would each trigger of this version have activated for each storm?' : 'Simulation {0}–{1}: would each trigger of this version have activated each year?', bt.start, bt.end))}${bt.n_tested ? ' ' + esc(tr8('The {0} storms the framework document lists from its backtest are shown, including those that would not have activated.', bt.n_tested)) + (bt.rows.some(r => r.vals && Object.keys(r.vals).length) ? ' ' + esc(tr8('Hover a cell for the trigger\'s value.')) : '') : ''}${use0 ? ' ' + esc(tr8('From {0}, when the version took effect, real activations only.', use0)) : ''} ${esc(tr8('Real activations are marked in, linked to their announcement.'))}${bt.after_note ? ` <span class='muted'>${esc(tr8(bt.after_note))}</span>` : ''}</div>${key}
    <table class='mini bt'><thead><tr><th>${esc(tr8(bt.per_event?'storm':'year'))}</th>${bt.windows.map(w=>`<th class='bt-c'>${trigName(w)}</th>`).join('')}</tr></thead><tbody>`;
  html += rows.map(r => `<tr class='${r.fired.length?'bt-on':''}${r.realYear.length || Object.keys(r.real).length ? ' bt-real' : ''}'><td class='lbl'>${r.year}${r.label?` <span class='muted'>${esc(r.label)}</span>`:''}${inUse(r.year) && !r.label && !(bt.in_use_to && r.year > bt.in_use_to) ? ` <span class='bt-usetag' title='${esc(useTip(r.year))}'>${esc(tr8('in use'))}</span>` : ''}${r.realYear.map(a=>realMark(a, v)).join('')}</td>`
    + bt.windows.map(w => `${cell(r, w)}${r.fired.includes(w) && !inUse(r.year) ? dot(w, r) : ''}${(r.real[w]||[]).map(a=>realMark(a, v)).join('')}</td>`).join('') + `</tr>`).join('');
  return html + `</tbody></table>`;
}
// the real activations of the framework, all versions: when, which window, how much, links
function actualBlock(f, v){
  const A = f.activations;
  let html = `<h4>${esc(tr8('Actual activations ({0})', A.length))}</h4>`;
  if(!A.length) return html + `<div class='muted'>${esc(tr8('Never activated.'))}</div>`;
  return html + `<table class='mini acttbl'><colgroup><col style='width:22%'><col style='width:30%'><col style='width:22%'><col style='width:26%'></colgroup>
    <tr>${['date','window','funding','links'].map(h=>`<th>${esc(tr8(h))}</th>`).join('')}</tr>` + A.map(a => {
      const old = !!(v && a.version && a.version !== v.v && !String(a.version).startsWith(v.v) && !String(v.v).startsWith(a.version));
      const tags = (a.type==='adhoc_aa'?` <span class='badge b-retired'>${esc(tr8('non-framework allocation'))}</span>`:'')   // a type's label, never its code
        + (a.full===false?` <span class='badge b-development'>${esc(tr8('partial'))}</span>`:'')
        + (old?` <span class='vtag other' title='${esc(tr8('Fired under version {0}, an earlier version than the one shown ({1}); its triggers and budget may differ.', a.version, v.v))}'>v ${esc(a.version)}</span>`:'');
      return `<tr${old?" class='oldv'":''}><td>${esc(a.date)}${tags}</td><td>${a.window?esc(a.window):`<span class="muted">${esc(tr8('not recorded'))}</span>`}${a.people?`<div class='muted'>${esc(tr8('{0} people', num(a.people)))}</div>`:''}</td><td>${actMoney(a)||'<span class="muted">—</span>'}</td><td>${actLinks(a).join('<br>')||'<span class="muted">—</span>'}</td></tr>`;
    }).join('') + `</table>`;
}

// ---------- plain-language help: ⓘ after the first use of a term, <abbr> around the first
// use of an acronym, applied to the TEXT NODES of a rendered block (never by hand in strings).
// `scope` is the container whose earlier annotations count as "already explained".
const HELP = [
  ['pre-arranged', /\bpre-?arranged\b/i, 'funding approved and committed before a shock, then released for the pre-agreed activities when the trigger is met'],
  ['trigger', /\btriggers?\b/i, 'the pre-agreed forecast or observation threshold that releases the money'],
  ['window', /\bwindows?\b/i, 'the period in the year during which a trigger is monitored'],
  ['return period', /\breturn periods?\b/i, 'how rare the trigger threshold is: a 1-in-5-year trigger is expected to be met about once every five years'],
  ['activation probability', /\b(activation probability|annual prob(?:ability)?)\b/i, 'the chance the trigger is met in any given year'],
  ['all-in', /\ball-in\b/i, 'all windows share one envelope: the first window to fire takes it'],
  ['lead time', /\blead time\b/i, 'how far ahead of the shock the money is released'],
  ['readiness', /\b(readiness(?: vs\.? action)?|readiness and action)\b/i, 'readiness money prepares the response before the shock is certain; action money delivers it'],
];
const ABBR = {CERF:'Central Emergency Response Fund', CBPF:'Country-Based Pooled Fund', RhPF:'Regional Humanitarian Pooled Fund', RHPF:'Regional Humanitarian Pooled Fund', ERC:'Emergency Relief Coordinator',
  AA:'anticipatory action', GHO:'Global Humanitarian Overview', HRP:'Humanitarian Response Plan', IPC:'Integrated Food Security Phase Classification',
  CH:'Cadre Harmonisé', SEAS5:'ECMWF seasonal forecast system', ECMWF:'European Centre for Medium-Range Weather Forecasts', GloFAS:'Global Flood Awareness System',
  ASAP:'Anomaly hot Spots of Agricultural Production', 'FEWS NET':'Famine Early Warning Systems Network', ENSO:'El Niño–Southern Oscillation', NDMO:'National Disaster Management Office',
  UNFPA:'United Nations Population Fund', UNHCR:'UN Refugee Agency', UNICEF:'United Nations Children\'s Fund', WFP:'World Food Programme', FAO:'Food and Agriculture Organization of the United Nations',
  IOM:'International Organization for Migration', WHO:'World Health Organization', IFRC:'International Federation of Red Cross and Red Crescent Societies'};
const ABBR_RE = new RegExp('(?<![\\w-])(' + Object.keys(ABBR).sort((a,b)=>b.length-a.length).join('|') + ')(?![\\w-])');
// the same terms in the French and Spanish panels (the tips are translated by tr8); \p{L}
// rather than \b, which takes an accented letter for a word boundary
const HELP_RE = {
  fr: {'pre-arranged': /(?<!\p{L})pré-?arrangée?s?(?!\p{L})/iu, trigger: /(?<!\p{L})déclencheurs?(?!\p{L})/iu,
       window: /(?<!\p{L})fenêtres?(?!\p{L})/iu, 'return period': /(?<!\p{L})périodes? de retour(?!\p{L})/iu,
       'activation probability': /(?<!\p{L})(probabilité d’activation|prob\. annuelle)(?!\p{L})/iu,
       'all-in': /(?<!\p{L})(all-in|enveloppe unique)(?!\p{L})/iu, 'lead time': /(?<!\p{L})délais?(?!\p{L})/iu,
       readiness: /(?<!\p{L})mobilisation(?!\p{L})/iu},
  es: {'pre-arranged': /(?<!\p{L})preestablecid[oa]s?(?!\p{L})/iu, trigger: /(?<!\p{L})disparador(es)?(?!\p{L})/iu,
       window: /(?<!\p{L})ventanas?(?!\p{L})/iu, 'return period': /(?<!\p{L})períodos? de retorno(?!\p{L})/iu,
       'activation probability': /(?<!\p{L})(probabilidad de activación|prob\. anual)(?!\p{L})/iu,
       'all-in': /(?<!\p{L})all-in(?!\p{L})/iu, 'lead time': /(?<!\p{L})tiempo de anticipación(?!\p{L})/iu,
       readiness: /(?<!\p{L})alistamiento(?!\p{L})/iu}};
const SKIP = new Set(['SCRIPT','STYLE','SELECT','OPTION','TEXTAREA','CODE','ABBR','INPUT']);
function annotate(root, scope){
  scope = scope || root;
  const doneHelp = new Set([...scope.querySelectorAll('.info[data-term]')].map(e=>e.dataset.term));
  const doneAbbr = new Set([...scope.querySelectorAll('abbr[data-ab]')].map(e=>e.dataset.ab));
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, { acceptNode: n => {
    for(let p = n.parentNode; p && p !== root.parentNode; p = p.parentNode){ if(p.nodeType===1 && (SKIP.has(p.tagName) || p.namespaceURI === NS || (p.classList && (p.classList.contains('info') || p.classList.contains('tnote') || p.classList.contains('hasnote'))))) return NodeFilter.FILTER_REJECT; }
    return n.nodeValue.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP; } });
  const nodes = []; for(let n; (n = walker.nextNode());) nodes.push(n);
  const RE = HELP_RE[aaLang()] || {};
  for(let node of nodes){
    for(;;){
      const txt = node.nodeValue; let best = null;
      for(const [key, re0, tip] of HELP){ if(doneHelp.has(key)) continue; const m = (RE[key] || re0).exec(txt); if(m && (!best || m.index < best.idx)) best = {idx:m.index, len:m[0].length, key, tip:tr8(tip), kind:'help'}; }
      const am = ABBR_RE.exec(txt); if(am && !doneAbbr.has(am[1]) && (!best || am.index < best.idx)) best = {idx:am.index, len:am[0].length, key:am[1], tip:tr8(ABBR[am[1]]), kind:'abbr'};
      if(!best) break;
      const after = node.splitText(best.idx), rest = after.splitText(best.len);   // node | after (the match) | rest
      if(best.kind==='abbr'){ const ab = document.createElement('abbr'); ab.title = best.tip; ab.dataset.ab = best.key; ab.textContent = after.nodeValue; after.replaceWith(ab); doneAbbr.add(best.key); }
      else { const i = document.createElement('span'); i.className = 'info'; i.tabIndex = 0; i.setAttribute('role','note'); i.setAttribute('aria-label', best.tip); i.dataset.term = best.key; i.dataset.tip = best.tip; i.textContent = 'i';
             after.parentNode.insertBefore(i, rest); doneHelp.add(best.key); }
      node = rest;
    }
  }
}

// ---------- the frameworks table under the map: one row per framework the tiles count (the
// current-frameworks layer, in the year shown), so its pre-arranged and people-covered totals
// are the tiles' figures; activations and released count the framework activations listed
const FWT = {k: 'country', dir: 1};
const ST_ORDER = {active: 0, updating: 1, development: 2, retired: 3, adhoc: 4, tech: 5};
// one row per pair the map draws, by the tiles' rules (owner, 2026-10-29: the map, the table and
// the totals locked together): a pair is listed when one of its layers is switched on (visLayer);
// the stock figures (pre-arranged, people covered, co-financing) count only a pair shown on the
// current-frameworks layer, as the tiles do (updateTiles: fw); the flow figures (activations,
// released) are flowActs, the tiles' own — so every total equals its tile, whatever the layers and year
function fwRows(){
  const R = [];
  Object.entries(L).forEach(([iso, c]) => c.fws.forEach(f => {
    const lay = visLayer(f); if(!lay) return;
    const stock = lay === 'framework';   // drawn as a framework (LAYERS.framework and on that layer, with a fund ticked: money from it)
    const v = f.versions.find(x => x.v === f.current), acts = flowActs(f), P = stock ? (f.pre_parts || {}) : {};
    const rows = fundRows(acts.flatMap(a => a.funding || []));   // the ticked funds' money (D201)
    // pre-arranged outside a framework, not yet released (D223): added to the pair's pre-arranged
    // money and its split by fund while the non-framework layer is on, as the tile adds it
    const pad = preAdOn([f]), padOf = k => pad.some(x => rowFund(x) === k) ? usdOf(pad.filter(x => rowFund(x) === k)) : null;
    const plus = (v, x) => x == null ? v : (v || 0) + x;
    const relOf = k => rows.some(x => x.usd != null && rowFund(x) === k) ? rows.reduce((s, x) => s + (rowFund(x) === k ? x.usd || 0 : 0), 0) : null;
    // the status the map shows for the pair: its framework status on the current-frameworks layer,
    // else the layer it is drawn on (retired, non-framework allocation, technical support)
    const st = lay === 'framework' ? f.disp : lay;
    R.push({iso, c, f, v, lay, st, country: tr8(c.name), hazard: tr8(f.hz_label), status: ST_ORDER[st] ?? 9,
            version: f.current || '', pre: plus(stock ? preOf(f) : null, pad.length ? usdOf(pad) : null), pad: pad.length ? usdOf(pad) : null,
            cerf: plus(P.cerf, padOf('cerf')), cbpf: plus(P.cbpf, padOf('cbpf')), rhpf: plus(P.rhpf, padOf('rhpf')), all: allFunds() ? P.all : null, pre_v: P.version,
            covered: stock ? f.covered : null, n: acts.length, apy: stock ? apyIn(f) : null,
            // the overall return period of the version shown (the latest; a past year: the one at its end)
            rp: v && v.rp != null ? v.rp : null,
            // co-financing pre-arranged as reported for the year (this year: today's figure)
            cofin: stock ? (f.cofin_y || {})[String(YEAR != null ? YEAR : YEARS.now)] ?? null : null,
            // no amount recorded for any of them: '—', not $0
            released: rows.some(x => x.usd != null) ? rows.reduce((s, x) => s + (x.usd || 0), 0) : null,
            // ... by fund (owner, 2026-10-30), as pre-arranged is: CERF, CBPF, RHPF (D201)
            rel_cerf: relOf('cerf'), rel_cbpf: relOf('cbpf'), rel_rhpf: relOf('rhpf'),
            // the red dots: a row shown as a framework (current or retired) — a pair drawn as a
            // non-framework allocation gets none, though it counts a retired framework's activation
            months: (v && v.months) || [], am: lay === 'framework' || lay === 'retired' ? actMonths(acts) : {}});
  }));
  const {k, dir} = FWT;
  const cmp = (a, b) => { const x = a[k], y = b[k];
    if(typeof x === 'string' || typeof y === 'string') return dir * String(x ?? '').localeCompare(String(y ?? ''));
    if(x == null || y == null) return x == null && y == null ? 0 : x == null ? 1 : -1;   // no figure: last, either way
    return dir * (x - y); };
  return R.sort((a, b) => cmp(a, b) || a.country.localeCompare(b.country) || a.hazard.localeCompare(b.hazard));
}
// a past year: the pooled-fund money of no single framework, as the pre-arranged tile counts it
function fwPreX(R){
  if(!pastY()) return 0;
  const fs = new Set(R.filter(r => r.lay === 'framework').map(r => r.f)); let x = 0;   // the tile's frameworks (updateTiles: fw)
  Object.values(L).forEach(c => { const p = (c.pre_x || {})[String(YEAR)]; if(p && c.fws.some(f => fs.has(f))) x += preXOf(p); });
  return x;
}
// a return period as the table shows it ('1-in-3.2 yr'), and both figures behind it on hover
const rpText = x => tr8('1-in-{0} yr', x.toFixed(1));
function rpTitle(v){
  return [v.rp_bt != null ? tr8('historical simulation: {0}', rpText(v.rp_bt)) : null,
          v.rp_st != null ? tr8('stated in the framework: {0}', rpText(v.rp_st)) : null].filter(Boolean).join(' · '); }
function buildFwTable(){
  const tab = document.getElementById('fwtab'), cap = document.getElementById('fwtcap'), foot0 = document.getElementById('fwtfoot'); if(!tab) return;
  // a past year has no split columns; an unticked fund has none (D201)
  if((pastY() && FKEYS.includes(FWT.k)) || (/^(rel_)?(cerf|cbpf|rhpf)$/.test(FWT.k) && !FUNDS[FWT.k.replace('rel_', '')])) Object.assign(FWT, {k: 'country', dir: 1});
  const R = fwRows(), past = pastY(), split = !past, preX = fwPreX(R), n = R.length;
  const sum = k => R.reduce((s, r) => s + (r[k] || 0), 0);
  const usd = v => v == null ? '—' : `<span title='$${Math.round(v).toLocaleString('en-US')}'>${money(v)}</span>`;
  // the owner's order (2026-10-28): who, status, when monitored, how often it would activate,
  // how often it did, people covered, then the money: pre-arranged by the OCHA-managed funds
  // (total, CERF, Country and Regional Funds), co-financing, released
  const cols = [['country', tr8('Country')], ['hazard', tr8('Hazard')], ['status', tr8('Status / type')], [null, tr8('Monitoring')],
      ['rp', tr8('Overall return period'), 1],
      ['n', YEAR != null ? tr8('Activations in {0}', YEAR) : tr8('Activations to date'), 1],
      ['covered', tr8('People covered'), 1],
      ['pre', past ? tr8('Pre-arranged (OCHA-managed funds) in {0}', YEAR) : tr8('Pre-arranged (OCHA-managed funds) total'), 1]]
    .concat(split ? FKEYS.filter(k => FUNDS[k]).map(k => [k, tr8('of which {0}', FUND_LABEL[k]), 1, 'sub']) : [])
    .concat([['cofin', past ? tr8('Co-financing in {0}', YEAR) : tr8('Co-financing'), 1],
             ['released', YEAR != null ? tr8('Released from OCHA in {0}', YEAR) : tr8('Released from OCHA to date'), 1],
            ].concat(FKEYS.filter(k => FUNDS[k]).map(k => ['rel_' + k, tr8('of which {0}', FUND_LABEL[k]), 1, 'sub'])));
  const on = k => FWT.k === k;
  const head = '<thead><tr>' + cols.map(([k, lab, isNum, cls]) => k
      ? `<th data-k='${k}' aria-sort='${on(k) ? (FWT.dir > 0 ? 'ascending' : 'descending') : 'none'}' class='${isNum ? 'num' : ''} ${cls || ''}'><button type='button' class='sortbtn'>${esc(lab)}<span class='ar' aria-hidden='true'>${on(k) ? (FWT.dir > 0 ? '▲' : '▼') : ''}</span></button></th>`
      : `<th class='nosort'>${esc(lab)}</th>`).join('') + '</tr></thead>';
  const body = '<tbody>' + R.map(r => { const f = r.f, mk = apyMark(r.apy);
    const notes = [r.pre_v && r.pre_v !== f.current ? tr8('envelope of version {0}', r.pre_v) : null,
                   r.all ? tr8('not split by fund') : null,
                   r.pad ? (r.pad < r.pre ? tr8('{0} of it outside a framework, not yet released', money(r.pad)) : tr8('outside a framework, not yet released')) : null].filter(Boolean).map(t => `<span class='sm'>${esc(t)}</span>`).join('');
    const cell = {
      // the country opens the framework on the map above, not its framework page (owner, 2026-10-30)
      country: `<a class='fwopen' href='#${esc(hashFor([r.iso, f.hazard]))}' data-iso='${esc(r.iso)}' data-hz='${esc(f.hazard)}'>${esc(r.country)}</a>`, hazard: esc(r.hazard),
      status: r.lay === 'tech' ? `<span class='badge b-tech'>${esc(tr8('technical support'))}</span>`
        : r.lay === 'framework' ? badge(f.disp) + (past ? '' : actChip(f)) : badge(r.st),
      rp: r.rp == null ? '—' : `<span title='${esc(rpTitle(r.v))}'>${esc(rpText(r.rp))}</span>`,
      n: r.n || '—', covered: num(r.covered),
      pre: usd(r.pre) + mk + notes, cerf: usd(r.cerf) + (r.cerf != null ? mk : ''), cbpf: usd(r.cbpf), rhpf: usd(r.rhpf),
      cofin: usd(r.cofin), released: usd(r.released), rel_cerf: usd(r.rel_cerf), rel_cbpf: usd(r.rel_cbpf), rel_rhpf: usd(r.rel_rhpf)};
    return '<tr>' + cols.map(([k, , isNum, cls]) => k == null ? `<td class='mstrip'>${r.months.length || Object.keys(r.am).length ? monthStrip(r.months, r.am) : '—'}</td>`
      : `<td class='${isNum ? 'num' : k === 'status' ? 'nw' : ''} ${cls || ''}'>${cell[k]}</td>`).join('') + '</tr>'; }).join('') + '</tbody>';
  // the totals: every money and count column; a return period has none. The label spans the
  // columns before the first figure (computed: the year view drops the split columns)
  const lead = cols.findIndex(c => c[0] === 'rp'), anyApy = R.some(r => r.apy);
  const tot = {n: sum('n') || '—', covered: num(R.some(r => r.covered != null) ? sum('covered') : null),
               pre: usd(sum('pre') + preX) + (anyApy ? "<span class='tmark'>†</span>" : ''), cerf: usd(sum('cerf')), cbpf: usd(sum('cbpf')), rhpf: usd(sum('rhpf')),
               cofin: usd(R.some(r => r.cofin != null) ? sum('cofin') : null),
               released: usd(R.some(r => r.released != null) ? sum('released') : null),
               rel_cerf: usd(R.some(r => r.rel_cerf != null) ? sum('rel_cerf') : null),
               rel_cbpf: usd(R.some(r => r.rel_cbpf != null) ? sum('rel_cbpf') : null),
               rel_rhpf: usd(R.some(r => r.rel_rhpf != null) ? sum('rel_rhpf') : null)};
  const iPre = cols.findIndex(c => c[0] === 'pre');
  const xrow = preX ? `<tr class='x'><td colspan='${iPre}'>${esc(tr8('Country and Regional Fund allocations in {0} not tied to one framework', YEAR))}</td>`
      + `<td class='num'>${usd(preX)}</td><td colspan='${cols.length - iPre - 1}'></td></tr>` : '';
  const foot = n ? `<tfoot>${xrow}<tr><td colspan='${lead}'>${esc(tr8(n === 1 ? 'Total, {0} shown on the map' : 'Total, {0} shown on the map', n))}</td>`
      + cols.slice(lead).map(([k, , , cls]) => `<td class='num ${cls || ''}'>${k === 'rp' ? '' : tot[k]}</td>`).join('') + `</tr></tfoot>` : '';
  tab.innerHTML = head + body + foot;
  // the footnote: the dagger's, one line per number of activations allowed among the rows, and the red dots'
  if(foot0){ const ns = [...new Set(R.map(r => r.apy).filter(Boolean))].sort((a, b) => a - b), dots = R.some(r => Object.keys(r.am).length);
    const xs = ns.map(k => '† ' + apyNote(k)).concat(dots ? [YEAR != null ? tr8('A red dot on a month: the framework activated that month in {0}.', YEAR) : tr8('A red dot on a month: the framework activated that month (any year).')] : []);
    foot0.hidden = !xs.length; foot0.textContent = xs.join(' '); }
  if(cap) cap.textContent = !n ? tr8('Nothing is shown on the map: switch on a layer in the map legend to list what it shows.')
    : (past ? tr8('Everything shown on the map at the end of {0} ({1}); the totals are the figures at the top of the page.', YEAR, n)
            : tr8('Everything shown on the map ({0}); the totals are the figures at the top of the page. The table follows the map legend and the year above the map.', n))
      + (LAYERS.framework ? '' : ' ' + tr8('Pre-arranged money and people covered of the current frameworks are counted only while that layer is on.'))
      + (allFunds() ? '' : ' ' + tr8('Money from {0} only (the fund switch in the map legend).', fundWords()));
}
function fwSort(k){ FWT.dir = FWT.k === k ? -FWT.dir : (['country', 'hazard', 'status', 'rp'].includes(k) ? 1 : -1); FWT.k = k; buildFwTable(); }
(function(){ const tab = document.getElementById('fwtab'); if(!tab) return;
  // the header's button is a real button (Enter and Space come free); the table is rebuilt
  // on a sort, so focus is put back on the same column's button
  tab.addEventListener('click', e => { const h = e.target.closest('th[data-k]'); if(!h) return;
    fwSort(h.dataset.k); tab.querySelector(`th[data-k='${h.dataset.k}'] .sortbtn`)?.focus(); });
  // a country in the table: that framework opens on the map, which scrolls into view (the link's
  // address is the same deep link, so a new tab opens it too)
  tab.addEventListener('click', e => { const a = e.target.closest('a.fwopen'); if(!a || e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    maprow.scrollIntoView({behavior: RM.matches ? 'auto' : 'smooth', block: 'start'});
    selectCountry(a.dataset.iso, a.dataset.hz, null, {focus: true}); }); })();
// the table as a CSV file: English labels and whole dollars (data files are not translated)
function fwCSV(){
  const R = fwRows(), split = !pastY(), MON = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  const q = v => v == null ? '' : /[",\n]/.test(String(v)) ? '"' + String(v).replace(/"/g, '""') + '"' : String(v);
  const r0 = v => v == null ? null : Math.round(v);
  const yr = (YEAR == null ? 'to date' : String(YEAR)).replace(' ', '_');
  // the table's columns in its order, then the version, its document and the framework page
  const cols = ['country', 'country_iso3', 'hazard', 'status', 'monitoring_months', 'return_period_years', 'return_period_basis',
                `activations_${yr}`, 'people_covered',
                pastY() ? `prearranged_ocha_funds_${YEAR}_usd` : 'prearranged_ocha_funds_now_usd', 'prearranged_cerf_usd',
                'prearranged_cbpf_usd', 'prearranged_rhpf_usd', pastY() ? `cofinancing_${YEAR}_usd` : 'cofinancing_usd',
                `released_from_ocha_${yr}_usd`, `released_cerf_${yr}_usd`, `released_cbpf_${yr}_usd`, `released_rhpf_${yr}_usd`,
                'activations_per_year', 'prearranged_from_version', 'version',
                'framework_document', 'framework_page'];
  const RPB = {backtest: 'historical simulation', stated: 'stated in the framework'};
  const ST_EN = {retired: 'retired', adhoc: 'non-framework allocation', tech: 'technical support'};   // the status as drawn (fwRows: st)
  const lines = [cols.join(',')].concat(R.map(r => [r.c.name, r.iso, r.f.hz_label, r.lay === 'framework' ? r.f.disp_label : ST_EN[r.lay],
      r.months.map(m => MON[m - 1]).join(' '), r.rp == null ? null : +r.rp.toFixed(2), r.rp == null ? null : RPB[r.v.rp_src],
      // the fund switch (D201): an unticked fund's columns are empty, as the table leaves them out
      r.n, r0(r.covered), r0(r.pre), ...['cerf', 'cbpf', 'rhpf'].map(k => split && FUNDS[k] ? r0(r[k]) : null), r0(r.cofin), r0(r.released),
      ...['cerf', 'cbpf', 'rhpf'].map(k => FUNDS[k] ? r0(r['rel_' + k]) : null),
      r.apy || 1, split ? r.pre_v : null, r.f.current, r.v && r.v.doc_url,
      r.f.page ? new URL(r.f.page, location.href).href : null].map(q).join(',')));
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob(['﻿' + lines.join('\n') + '\n'], {type: 'text/csv;charset=utf-8'}));
  a.download = `aa-frameworks-${YEAR == null ? YEARS.today : YEAR}.csv`; a.click(); URL.revokeObjectURL(a.href);
}

// tiles' notes and the legend's definitions: shown on hover or focus (CSS); a tap focuses the element
// (touch screens have no hover; a tap elsewhere blurs it) and Escape closes it
document.addEventListener('click', e => { const t = e.target.closest && e.target.closest('.tile.hasnote, .ctile.hasnote, .hasdef'); if(t && document.activeElement !== t) t.focus(); });
document.addEventListener('keydown', e => { const a = document.activeElement;
  if(e.key === 'Escape' && a && a.matches && a.matches('.tile.hasnote, .ctile.hasnote, .hasdef, .info')) a.blur(); });
// glossary and legend tips (.info, .hasdef): one box on the page, placed beside the marker and
// kept inside the window, on hover or focus as the CSS tips were (a tap focuses: the handlers
// above). The ::after tips were cut off by the side panel, which scrolls, and by the window's
// edge (owner, 2026-11-03: the 'trigger' tip in a framework's Model box). Above the marker, or
// below when there is no room; a .down marker (the year note) prefers below. The tip is for the
// eye: the marker carries its text for a screen reader (aria-label, or a .sr span). The pointer
// can move onto the tip without closing it (WCAG 1.4.13); its ::before bridges the gap.
const FTIP = document.createElement('div'); FTIP.className = 'ftip'; FTIP.setAttribute('aria-hidden', 'true');
document.body.appendChild(FTIP); document.documentElement.classList.add('jstip');
const TIPS = '.info[data-tip], .hasdef[data-tip]';
let tipFor = null;
// the window less its scrollbars
const viewW = () => document.documentElement.clientWidth, viewH = () => document.documentElement.clientHeight;
// the marker can be seen: inside the window and inside every box around it that clips (the side
// panel scrolls); a tip whose marker is scrolled out of sight hides
function seen(el){ const r = el.getBoundingClientRect();
  if(!r.width || r.bottom < 0 || r.top > viewH() || r.right < 0 || r.left > viewW()) return false;
  for(let p = el.parentElement; p && p !== document.body; p = p.parentElement){
    const cs = getComputedStyle(p); if(cs.overflowX === 'visible' && cs.overflowY === 'visible') continue;
    const q = p.getBoundingClientRect(); if(r.bottom <= q.top || r.top >= q.bottom || r.right <= q.left || r.left >= q.right) return false; }
  return true; }
function placeTip(el){ const t = el.dataset.tip; if(!t) return;
  tipFor = el; FTIP.textContent = t; FTIP.classList.toggle('wide', el.classList.contains('down'));
  if(!seen(el)){ FTIP.style.display = 'none'; return; }
  FTIP.style.display = 'block';
  const r = el.getBoundingClientRect(), w = FTIP.offsetWidth, h = FTIP.offsetHeight, m = 8, g = 6, W = viewW(), H = viewH();
  const x = Math.max(m, Math.min(r.left + r.width / 2 - w / 2, W - w - m));
  const up = r.top - g - h, down = r.bottom + g, roomUp = up >= m, roomDown = down + h <= H - m;
  const above = el.classList.contains('down') ? !(roomDown || !roomUp) : roomUp;
  FTIP.classList.toggle('above', above);
  FTIP.style.left = x + 'px'; FTIP.style.top = Math.max(m, above ? up : down) + 'px'; }
// closing a tip: the focused marker, if any, gets its own back (a hover elsewhere had replaced it)
function dropTip(el){ if(el && el !== tipFor) return; tipFor = null; FTIP.style.display = 'none';
  const a = document.activeElement; if(el && a && a !== el && a.matches && a.matches(TIPS)) placeTip(a); }
const tipOf = e => e.target && e.target.closest ? e.target.closest(TIPS) : null;
const onTip = n => !!n && (n === FTIP || FTIP.contains(n));
// stays open while the pointer is on the marker or the tip, or the marker has focus
const keep = n => tipFor && (onTip(n) || tipFor.contains(n) || document.activeElement === tipFor);
// a marker redrawn under the pointer (the panel re-renders) sends no mouseout: the next move
// elsewhere closes its tip
document.addEventListener('mouseover', e => { if(onTip(e.target)) return; const el = tipOf(e);
  if(el){ if(el !== tipFor) placeTip(el); } else if(tipFor && (!tipFor.isConnected || document.activeElement !== tipFor)) dropTip(tipFor); });
document.addEventListener('mouseout', e => {
  if(onTip(e.target)){ if(!keep(e.relatedTarget)) dropTip(tipFor); return; }
  const el = tipOf(e); if(el && el === tipFor && !keep(e.relatedTarget)) dropTip(el); });
document.addEventListener('focusin', e => { const el = tipOf(e); if(el) placeTip(el); });
document.addEventListener('focusout', e => { const el = tipOf(e);
  if(el && !el.matches(':hover') && !FTIP.matches(':hover')) dropTip(el); });
// it is fixed to the window: on a scroll (the page's or a panel's; a keyboard focus scrolls its
// marker into view) it follows its marker. A resize moves things again once the map's layout has
// run (scheduleLayout, lockTiles: up to 600 ms later), so it follows again then.
function followTip(){ if(!tipFor) return; if(!tipFor.isConnected) return dropTip(tipFor); placeTip(tipFor); }
let tipTimer = 0;
addEventListener('scroll', followTip, true);
addEventListener('resize', () => { followTip(); clearTimeout(tipTimer); tipTimer = setTimeout(followTip, 700); });
document.addEventListener('keydown', e => { if(e.key === 'Escape'){ tipFor = null; FTIP.style.display = 'none'; } });
// ---------- keyboard (WCAG 2.1.1): an element the script makes clickable with an onclick — a framework
// card, a pillar, a link without an address, a list entry — is a button for the keyboard too:
// focusable, and Enter or Space activates it. Applied to whatever the script writes (an observer).
const NATIVE = 'a[href], button, input, select, textarea, summary';
function kbd(root){
  if(!root || root.nodeType !== 1) return;
  [root, ...root.querySelectorAll('[onclick]')].forEach(el => {
    if(!el.hasAttribute('onclick') || el.matches(NATIVE)) return;
    if(!el.hasAttribute('tabindex')) el.tabIndex = 0;
    if(!el.hasAttribute('role')) el.setAttribute('role', 'button'); });
}
document.addEventListener('keydown', e => {
  if(e.key !== 'Enter' && e.key !== ' ') return;
  const t = e.target; if(!t || !t.matches || t.matches(NATIVE) || t.getAttribute('role') !== 'button') return;
  e.preventDefault(); t.click(); });
new MutationObserver(ms => ms.forEach(m => m.addedNodes.forEach(kbd))).observe(document.body, {childList: true, subtree: true});
kbd(document.body);
// ---------- boot
// deep links: #ISO/hazard/version, with the year as a '|2024' suffix, or a bare #2024; 'all'
// for all years. No year (or one out of range): the current year, the page's default.
const HASH0 = (function(){ let [p, y] = decodeURIComponent(location.hash.replace('#','')).split('|');
  if(!y && /^(\d{4}|all)$/.test(p || '')){ y = p; p = ''; }
  const year = y === 'all' ? null : +y >= YEARS.first && +y <= YEARS.now ? +y : YEARS.now;
  return {path: (p || '').split('/'), year}; })();
snapLive();
YEAR = HASH0.year; yearLayers(); applyYear(); syncYearUI();
fixHeight(); buildWorld(); syncOn(); worldLegend(); updateTiles(); buildNews(); buildFwTable(); buildCallouts(); runLayout();
if(isMobile()){ maprow.classList.add('open'); renderWorldList(); }
buildOverview();
lockTiles();
if(document.fonts && document.fonts.ready) document.fonts.ready.then(lockTiles);
setTimeout(runLayout, 300);   // once fonts have settled
// a language switch: everything the script wrote is written again (legend, tiles, callouts —
// laid out anew, their widths change — or the open country's panel and area legend)
document.addEventListener('aalang', () => { applyLayers(); syncYearUI(); lockTiles(); });
(function(){ const h = HASH0.path; if(h[0] && L[h[0]]) selectCountry(h[0], h[1]||null, h[2]||null); })();
"""
