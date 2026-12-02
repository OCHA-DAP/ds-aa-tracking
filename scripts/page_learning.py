"""The Learning page (pillar-learning.html): a map of headline findings, then the repository.

Reworked on 2026-10-05 into two things only. (1) A world map of findings from the strongest
studies so far (FEATURED), each called out of the countries it is about: on saving lives
and livelihoods, on cost effectiveness and on speed. A small dot beside a country says
what its findings are about, and hovering the country keeps its own callouts lit and shows
its further headlines (HEADLINES, then its documents' key statistics). (2) The repository:
every public learning document, filterable by country and hazard, newest first by publication
month and year (re-sortable).

A finding or a document opens in a panel INSIDE the page: over the map when it was opened
from the map, beside its row when it was opened from the list. Nothing is fixed to the
window and no layout depends on the window's width, because the page is meant to be
embedded in a larger one.

Documents come from aa.learning_document (public rows only: internal ones are excluded in
dashboards._fetch). The findings are curated below, each tied to the document that states
it."""

import itertools
import json
import re

import landing
import pandas as pd
import site_i18n as i18n
from dashboards import DOC_TYPE_LABEL, PREMISES, _aslist, hazard_word
from import_learning import PLACEHOLDER
from site_i18n import ATTR, OPT, OPTC, TB, TF, T

# ---- the findings ---------------------------------------------------------------------------
# The learning lead's selection ("What acting early achieves", mock-up of 5 October 2026):
# findings from the strongest studies so far, each with how the study was designed, what the
# anticipatory group was compared against, and its caveat. The wording and the figures are
# the mock-up's, checked against the sources. A finding is about one or several countries
# (`iso`: one card, a leader to each). `url` is its source: when that is a public document
# of aa.learning_document the card opens that document's panel, otherwise the finding shows
# with its own citation and link.
#
# The map showcases (calls out, without being asked) the findings of SHOWCASE_PREMISES: all
# three premises since 2026-10-08, so every finding below — the mock-up's seven, speed
# included, and one more. The first brief for the page asked for three on cost effectiveness
# and the mock-up has two; the third (South Sudan) is not from it: same form, from the OCHA
# lessons paper in the repository. A premise left out of SHOWCASE_PREMISES stays on the map
# without callouts: its findings lead their country's card.
SHOWCASE_PREMISES = ("lives_livelihoods", "cost_effectiveness", "speed")
CDP_2021 = ("https://www.disasterprotection.org/publications-centre/"
            "anticipatory-cash-transfers-in-climate-disaster-response")


def _f(premise, iso, design, where, big, claim, cite, url, chips=(), vs=None, caveat=None):
    return {"premise": premise, "iso": iso, "design": design, "where": where, "big": big,
            "claim": claim, "cite": cite, "url": url, "chips": chips, "vs": vs,
            "caveat": caveat}


FEATURED = [
    _f("lives_livelihoods", ("BGD", "NPL"), "Randomised trial",
       "Bangladesh and Nepal, floods (2022 and 2024)", "−6.8%",
       "less reliance on harmful food-coping strategies when cash arrived within days of "
       "the flood, rather than a month or more later.",
       "Christian et al., NBER Working Paper 34414 (2025)",
       "https://www.nber.org/papers/w34414",
       chips=[("+0.18 SD", "life satisfaction"), ("+12%", "days eating meat")],
       vs="the same transfer paid 1 to 1.5 months after the flood peak; 438 villages "
          "randomly assigned.",
       caveat="Gains came in the weeks after the flood. Once the later group was paid, "
              "outcomes converged, with no differences in income or assets."),
    _f("lives_livelihoods", ("NER",), "Randomised trial", "Niger, drought (2022)", "+17.6%",
       "food consumption from large cash transfers before the lean season, compared with "
       "the traditional lean-season response.",
       "Pople et al., World Bank Policy Research Working Paper 11138 (2025)",
       "https://openknowledge.worldbank.org/entities/publication/"
       "a3623fbf-4ad8-4678-8841-e603321e07e9",
       chips=[("+0.28 SD", "mental health"), ("−38%", "monthly borrowing")],
       vs="the same total amount (about US$885 PPP) paid during the lean season; 171 "
          "villages randomly assigned.",
       caveat="A satellite-triggered government safety-net response, not a CERF framework. "
              "Benefits held through the lean season, then converged after the harvest."),
    _f("lives_livelihoods", ("BGD",), "Natural experiment",
       "Bangladesh, floods (2020, first CERF-funded pilot)", "−36%",
       "chance of going a day without eating for families who received cash before the "
       "flood peak.",
       "Pople, Hill, Dercon and Brunckhorst, Centre for Disaster Protection (2021)", CDP_2021,
       chips=[("+17%", "evacuated livestock"), ("−12%", "interest on loans")],
       vs="similar households on the same lists who could not be reached in time; 8,954 "
          "households surveyed.",
       caveat="Not randomised, and compared with no assistance rather than a later "
              "response. Effects three months on were broad but small."),
    _f("cost_effectiveness", ("LSO", "MDG", "MOZ"), "Modelled estimate",
       "Lesotho, Madagascar and Mozambique, El Niño drought (2023–24)", "$1.23–1.28",
       "of benefits from post-shock aid matched by every $1 spent ahead of the drought.",
       "de Brauw, CGIAR/IFPRI technical report (2025)", "https://hdl.handle.net/10568/173370",
       chips=[("$1.28", "Lesotho"), ("$1.23", "Madagascar"), ("$1.23", "Mozambique")],
       caveat="Monetises food-security gains and livestock kept, from non-randomised WFP "
              "survey data; internally reviewed, not peer-reviewed."),
    _f("cost_effectiveness", ("BGD",), "Programme data", "Bangladesh, floods (2020)", "Half",
       "the cost per person reached, compared with CERF's 2019 flood response.",
       "CERF allocation report 20-RR-BGD-44022 (2020)",
       "https://cerf.un.org/sites/default/files/resources/"
       "20-RR-BGD-44022_Bangladesh_CERF_Report.pdf",
       chips=[("$26", "2019 response"), ("$13", "2020 anticipatory")],
       caveat="Cost per person reached, not cost per outcome; the assistance packages "
              "differed between years."),
    _f("cost_effectiveness", ("SSD",), "Programme estimate", "South Sudan, floods (2022)",
       "4 times",
       "cheaper to bring supplies in by the reopened road between Bentiu and Mayom junction "
       "than to fly them in.",
       "OCHA, Innovating anticipatory action: lessons from the 2022 South Sudan floods (2024)",
       "https://reliefweb.int/report/south-sudan/"
       "innovating-anticipatory-action-lessons-2022-south-sudan-floods",
       caveat="An estimate for one supply route, with no method given. It compares road "
              "with air transport, not the cost per person or per outcome."),
    # the fastest CERF releases on record (2025), added 2026-10-22: as reported by OCHA/CERF,
    # from the activation being confirmed to the allocation — not the time to reach people
    _f("speed", ("PHL",), "Programme data",
       "Philippines, Super Typhoon Fung-wong (November 2025)", "2 min",
       "from confirming the activation to nearly US$6 million released by CERF, ahead of "
       "the typhoon's landfall.",
       "UN, How anticipatory action shaped the response to the Philippines' twin typhoons (2025)",
       "https://www.un.org/en/delegate/"
       "how-anticipatory-action-shaped-response-philippines%E2%80%99-twin-typhoons",
       caveat="The time to release the money once the activation was confirmed, as OCHA "
              "reports it; not the time for assistance to reach people."),
    _f("speed", ("CUB",), "Programme data", "Cuba, Hurricane Melissa (October 2025)", "4 min",
       "to allocate US$4 million to Cuba ahead of Hurricane Melissa.",
       "CERF, CERF at the forefront of anticipatory action (2025)",
       "https://cerf.un.org/sites/default/files/resources/CERF_Atforefront_AA.pdf",
       caveat="The time to allocate the money, as CERF reports it; not the time for "
              "assistance to reach people."),
    _f("speed", ("BGD",), "Programme data", "Bangladesh, floods (July 2024)", "16 min",
       "from the flood alert to a US$6.2 million CERF allocation. About 430,000 people "
       "were reached within five days, before the peak.",
       "OCHA, Working against the clock (2024)",
       "https://www.unocha.org/news/working-against-clock-anticipating-floods-bangladesh"),
    _f("speed", ("BGD",), "Programme data", "Bangladesh, floods (2020 vs 2019)", "100 days",
       "earlier: cash reached households before the 2020 flood peak; in 2019 it came about "
       "100 days after.",
       "Pople et al., Centre for Disaster Protection (2021)", CDP_2021),
]
LEDE = "Findings from the strongest studies so far"

# ---- further headlines, per country (shown on hover) ----------------------------------------
# One finding of one learning document about ONE country, under one premise: `big` is the
# figure, `text` the sentence around it. Both are the document's own statement, tightened to
# fit a card: the figures are the document's, nothing is added. `src` is the document's url
# in aa.learning_document (a finding whose document is not there, or is internal, is dropped
# at build time). A country shows its own, in this order, after its default callouts.
EVIDENCE = ("https://reliefweb.int/report/world/"
            "saving-lives-time-and-money-evidence-anticipatory-action-may-2025")
DRC_STORY = ("https://data.humdata.org/dataset/2048a947-5714-4220-905b-e662cbcd14c8/resource/"
             "9e47fd0e-c0e0-4fa3-ab93-4efa4d740552/download/aa_impact_story_cholera_drc_final.pdf")


def _h(iso, premise, big, text, src=EVIDENCE):
    return {"iso": iso, "premise": premise, "big": big, "text": text, "src": src}


HEADLINES = [
    # saving lives and livelihoods
    _h("SOM", "lives_livelihoods", "About 118 deaths, against 2,300",
       "Loss of life in the 2023 El Niño floods, after early warning and anticipatory action, "
       "against a comparable event in 1997."),
    _h("COD", "lives_livelihoods", "0.27% case fatality",
       "Fewer than 3 deaths per 1,000 cholera cases in the targeted health zones of North and "
       "South Kivu, February to May 2023.", src=DRC_STORY),
    _h("ETH", "lives_livelihoods", "13,000 children stayed in school",
       "Cash assistance ahead of the 2021 drought prevented them from dropping out."),
    _h("AFG", "lives_livelihoods", "From 6% to over 50%",
       "Families with acceptable food consumption, before and after anticipatory action "
       "ahead of the 2021 La Niña drought."),
    _h("SOM", "lives_livelihoods", "From 22% to 89%",
       "People with access to a functioning water point, after water points were built and "
       "rehabilitated ahead of the 2020–2022 drought."),
    _h("HND", "lives_livelihoods", "40% higher maize yields",
       "Farmers assisted in the anticipatory activation for the 2023–2024 El Niño drought."),
    _h("SDN", "lives_livelihoods", "0.8 litre more milk a day",
       "Per agropastoral household, after livestock vaccination, animal feed and destocking "
       "training ahead of the 2017 drought."),
    _h("LSO", "lives_livelihoods", "12 points more people avoided negative coping",
       "The share who did not have to sell livestock or adopt other negative livelihood "
       "coping mechanisms, with anticipatory assistance."),
    _h("PHL", "lives_livelihoods", "No seed loans at up to 15% interest",
       "Drought-tolerant seeds distributed ahead of the exceptionally dry 2019 season "
       "spared farmers from buying seed on credit."),
    _h("NER", "lives_livelihoods", "Not forced to migrate",
       "Families assisted ahead of the 2022 drought did not have to leave to find income; "
       "cash let them buy food, protect livestock and keep children in school."),
    _h("MDG", "lives_livelihoods", "80% felt better prepared",
       "People supported ahead of the forecast 2023 drought, who also reported improved "
       "mental well-being."),
    # cost effectiveness
    _h("NPL", "cost_effectiveness", "$1 could save $35",
       "Modelled over 20 years: each dollar invested in acting ahead of floods could save "
       "about $35 in future emergency response costs."),
    _h("KEN", "cost_effectiveness", "$3.50 back for every $1",
       "Animal feed distributed ahead of the 2017 drought peak: the benefit to households "
       "for each dollar invested."),
    # speed
    _h("NPL", "speed", "6 minutes",
       "From the early-warning trigger for flooding in 2024 to CERF funds released to "
       "agencies."),
    _h("MOZ", "speed", "13 minutes",
       "To provide CERF funding to partners, days ahead of Tropical Cyclone Jude's landfall "
       "in 2025."),
    _h("AFG", "speed", "8 months earlier",
       "Anticipatory actions started eight months before the La Niña drought emergency was "
       "declared in June 2021."),
    _h("MNG", "speed", "4 months earlier",
       "Action against the harsh winter (dzud) of 2017/18 began four months before the "
       "standard emergency response."),
    # dignity
    _h("COL", "dignity", "74% reported better community relations",
       "Households in community production centres set up ahead of the 2018 drought: "
       "nearly double the share among households not assisted."),
]
PER_COUNTRY = 3        # what a country's card shows on hover, beyond its callouts on the map
# premise -> (accent colour, text colour on white): the mock-up's three; the premises with no
# default callout share a neutral one
PREMISE_COLOR = {"lives_livelihoods": ("#0074B7", "#0074B7"),
                 "cost_effectiveness": ("#338C46", "#27833A"),
                 "speed": ("#C15025", "#C15025")}
NEUTRAL = ("#737373", "#737373")
HAZARD_LABEL = {"drought": "Drought", "flood": "Floods", "storm": "Tropical cyclones",
                "cholera": "Cholera", "other": "Other"}
# a country's own best key statistics, behind its curated findings: evaluations first
# the documents that report what was learned (evaluations, monitoring reports such as PDMs, after-
# action reviews, research, case studies): their hover card lists key results (D218: signed off
# by the learning lead before the Learning page opened, D261)
LEARNING_TYPES = {"impact_evaluation", "evaluation", "monitoring_report", "aar", "research", "case_study"}
TYPE_RANK = {"impact_evaluation": 0, "evaluation": 1, "research": 2, "aar": 3,
             "monitoring_report": 4, "case_study": 5}


def _t(v):
    """A non-empty string, or None (pandas missing values are truthy: never `v or ...`)."""
    return v.strip() if isinstance(v, str) and v.strip() else None


def _url(v):
    """The document's link: http(s) only, and not the compendium's placeholder link."""
    u = _t(v)
    if not u or not u.lower().startswith(("http://", "https://")):
        return None
    return None if any(p in u for p in PLACEHOLDER) else u


def _key(u):
    return (u or "").lower().rstrip("/")


def _restates(text, bigs):
    """Whether a key statistic carries the figure of a headline finding already shown next
    to it ('36% less likely…' beside '−36%'), so that it is not said twice."""
    return any(re.search(rf"(?<![\d.,]){re.escape(n)}(?!\d|[.,]\d)", text)
               for b in bigs for n in re.findall(r"\d+(?:\.\d+)?", b)
               if len(n) > 1)      # a single digit ('4 times') is too common to tell a repeat by


def _world(on):
    """The world base, server-rendered in the landing map's projection and frame.

    Returns (svg paths, {iso: name}, {iso: [x1, y1, x2, y2]} of each country's largest
    polygon, xy) in view-box units; `xy(lon, lat)` projects a point the same way."""
    from shapely.geometry import MultiPolygon
    x0, y0, x1, _ = landing.EE_BBOX
    k, W, H = landing.VB_W / (x1 - x0), landing.VB_W, landing.VB_H

    def xy(lon, lat):
        x, y = landing.equal_earth(lon, lat)
        return (x - x0) * k, (y - y0) * k

    paths, names, boxes = [], {}, {}
    for f in landing.world_simplified().itertuples():
        polys = list(f.geometry.geoms) if isinstance(f.geometry, MultiPolygon) else [f.geometry]
        names[f.iso] = f.NAME
        d = []
        for poly in sorted(polys, key=lambda p: -p.area):
            for i, ring in enumerate([poly.exterior, *poly.interiors]):
                pts = [xy(lon, lat) for lon, lat in ring.coords]
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                # a ring cut by the projection's edge would sweep across the map; one
                # wholly outside the frame is not drawn
                if (any(abs(a - b) > W / 2 for a, b in itertools.pairwise(xs))
                        or max(xs) < 0 or min(xs) > W or max(ys) < 0 or min(ys) > H):
                    continue
                if i == 0 and f.iso not in boxes:
                    boxes[f.iso] = [round(v, 1) for v in (min(xs), min(ys), max(xs), max(ys))]
                seg, last = [], None
                for x, y in pts:
                    p = f"{x:.1f},{y:.1f}"
                    if p != last:
                        seg.append(p)
                        last = p
                if len(seg) > 2:
                    d.append("M" + "L".join(seg) + "Z")
        if d:
            paths.append(f"<path class='cty{' on' if f.iso in on else ''}{' xa' if f.sts == 99 else ''}' data-iso='{f.iso}' "
                         f"d='{''.join(d)}'/>")
    # the UN's boundary lines over the shapes, as on the Map (landing.py: a shape's own edge is
    # only a coastline; a cover of the land's colour goes under a dashed or dotted line)
    ld = {}
    for typ, ls in landing.world_lines().items():
        segs = []
        for line in ls:
            pts = [xy(lon, lat) for lon, lat in line]
            if any(abs(a[0] - b[0]) > W / 2 for a, b in itertools.pairwise(pts)):
                continue
            segs.append("M" + "L".join(f"{x:.1f},{y:.1f}" for x, y in pts))
        ld[typ] = "".join(segs)
    # a dashed line's underlay: white where the areas on both its sides are white, else grey
    cover = []
    for line, sides in zip(landing.world_lines()["3"], landing.world_line_sides()):
        pts = [xy(lon, lat) for lon, lat in line]
        if not any(abs(a[0] - b[0]) > W / 2 for a, b in itertools.pairwise(pts)):
            cover.append(f"<path class='blx{' w' if all(s in on for s in sides) else ''}' d='M"
                         + "L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + "'/>")
    lines = ("".join(cover) + (f"<path class='blx' d='{ld['4']}'/>" if ld["4"] else "")
             + "".join(f"<path class='bl bl{typ}' d='{d}'/>" for typ, d in ld.items() if d))
    return "".join(paths) + f"<g id='lwl'>{lines}</g>", names, boxes, xy


def _curated_missing():
    """The findings and headlines are this page's own copy (the documents' text is not
    translated): the page's script translates them, so the build looks each up once, which
    lists a missing translation like any other string."""
    for f in FEATURED:
        for x in [f["design"], f["where"], f["big"], f["claim"], f["vs"], f["caveat"],
                  *(v for c in f["chips"] for v in c)]:
            if x and re.search(r"[A-Za-z]", x):      # a bare figure ('−6.8%') reads the same
                for l in i18n.LANGS:
                    i18n.tr(l, x)
    for h in HEADLINES:
        for x in (h["big"], h["text"]):
            if re.search(r"[A-Za-z]", x):
                for l in i18n.LANGS:
                    i18n.tr(l, x)


def build_learning(page, d):
    docs = d["learning"]          # public documents only (internal rows never leave _fetch)
    cur = d["current"]
    cnames = {c: _t(n) for c, n in zip(cur["country_iso3"], cur["country_name"])}
    fw_of = {}                    # iso -> hazards of its frameworks (each is on the Map)
    for r in cur.itertuples():
        fw_of.setdefault(r.country_iso3, []).append(r.hazard)
    premise_label = dict(PREMISES)

    # ---- documents
    recs, by_url = [], {}
    for r in docs.itertuples():
        isos = [str(x) for x in _aslist(r.country_iso3)]
        hz = _t(r.hazard)
        recs.append({
            "id": int(r.id), "t": str(r.title).strip(), "u": _url(r.url),
            "pub": _t(r.publisher), "y": int(r.year) if pd.notna(r.year) else None,
            # the publication month (1-12), when recorded; an older snapshot has no column
            "m": int(r.month) if pd.notna(getattr(r, "month", None)) else None,
            "ty": DOC_TYPE_LABEL.get(r.doc_type, "document").capitalize(),
            "type": r.doc_type, "iso": isos, "hz": hz,
            "pr": [p for p in _aslist(r.premises) if p in premise_label],
            "ks": _t(r.key_stat), "s": _t(r.summary), "ff": [],
            # the frameworks the document belongs to: its hazard's, or (a document with no
            # hazard) every framework of the country. Each links to the Map, which opens with
            # the framework selected (#ISO/hazard, landing.py's deep link): the Map is open to
            # everyone, the framework pages are not yet (D259; owner, 2026-11-30)
            "fw": [[f"index.html#{c}/{h}",
                    i18n.add(f"{cnames.get(c) or c} · {HAZARD_LABEL.get(h, hazard_word(h))}",
                             "{country} · {hazard}", country=i18n.country(c, cnames.get(c) or c),
                             hazard=HAZARD_LABEL.get(h, hazard_word(h)))]
                   for c in isos for h in fw_of.get(c, []) if hz in (None, h)],
        })
        if _t(r.url):
            by_url.setdefault(_key(r.url), recs[-1])

    # ---- further headlines per country: the curated ones (the country's own key
    # statistics are added below, once the default callouts are known)
    heads = {}
    for h in HEADLINES:
        doc = by_url.get(_key(h["src"]))
        if doc is None:
            print(f"  learning: headline dropped, its document is not public / not found: "
                  f"{h['iso']} — {h['big']}")
            continue
        heads.setdefault(h["iso"], []).append(
            {"b": h["big"], "t": h["text"], "p": h["premise"], "d": doc["id"]})
        # the same finding stated for several countries is one key fact of its document
        doc.setdefault("hl", {}).setdefault((h["big"], h["text"]), []).append(h["iso"])
    n_docs = {}
    for r in recs:
        for c in r["iso"]:
            n_docs[c] = n_docs.get(c, 0) + 1

    # ---- the map
    shaded = set(heads) | set(n_docs) | {c for f in FEATURED for c in f["iso"]}
    paths, wnames, boxes, xy = _world(shaded)

    def name(c):
        return cnames.get(c) or wnames.get(c) or c
    # the country names the page shows, in every language (the map's names included)
    i18n.register_countries((c, name(c)) for c in set(wnames) | set(cnames))
    _curated_missing()

    # the findings, on the countries of theirs that the map shows (feat_of: every finding of
    # a country, showcased or not)
    featured, feat_of = [], {}
    for f in FEATURED:
        isos = [c for c in f["iso"] if c in boxes]
        if not isos or f["premise"] not in premise_label:
            print(f"  learning: default finding not shown (no country on the map, or an "
                  f"unknown premise): {f['where']} — {f['big']}")
            continue
        doc = by_url.get(_key(f["url"]))
        if doc is not None:
            doc["ff"].append(len(featured))
        for c in isos:
            feat_of.setdefault(c, []).append(len(featured))
        featured.append({"isos": isos, "p": f["premise"], "g": f["design"], "w": f["where"],
                         "b": f["big"], "t": f["claim"], "ch": [list(x) for x in f["chips"]],
                         "vs": f["vs"], "cav": f["caveat"], "cite": f["cite"],
                         "u": _url(f["url"]), "d": doc["id"] if doc is not None else None})

    # a country's own key statistics, after its curated headlines: not from a document
    # already behind one of its findings, and not a figure one of its findings already gives
    def _rank(r):
        strong = any(p in PREMISE_COLOR for p in r["pr"])
        return (not strong, not r["pr"], TYPE_RANK.get(r["type"], 9), -(r["y"] or 0), r["t"])

    for c in n_docs:
        own = heads.setdefault(c, [])
        mine_f = [featured[i] for i in feat_of.get(c, [])]
        used = {x["d"] for x in own} | {f["d"] for f in mine_f}
        bigs = [f["b"] for f in mine_f]
        mine = [r for r in recs if c in r["iso"] and r["id"] not in used]
        for r in sorted((r for r in mine if r["ks"]), key=_rank):
            if len(own) >= PER_COUNTRY:
                break
            if _restates(r["ks"], bigs):
                continue
            # a document tagged with several premises does not say which one its key
            # statistic speaks to: the card names a premise only when there is one
            own.append({"b": None, "t": r["ks"], "d": r["id"],
                        "p": r["pr"][0] if len(r["pr"]) == 1 else None})
        if not own and not mine_f:        # documents but no figure yet: its newest documents
            newest = sorted(mine, key=lambda r: (-(r["y"] or 0), r["t"]))
            own.extend({"b": None, "t": r["t"], "p": None, "d": r["id"], "doc": True}
                       for r in newest[:PER_COUNTRY])

    on = [k for k in dict.fromkeys(f["p"] for f in featured) if k in SHOWCASE_PREMISES]
    def_of = {c: [i for i in ix if featured[i]["p"] in on] for c, ix in feat_of.items()}
    countries = {}
    for c in sorted(set(heads) | set(feat_of)):
        if c not in boxes:        # not on the map (outside the frame): findings stay in the list
            print(f"  learning: {c} is not on the map, its headlines are not shown")
            continue
        b = boxes[c]
        lat, lon = landing.CENTROID.get(c) or (None, None)
        x, y = xy(lon, lat) if lat is not None else ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        # f: its findings (the showcased ones are its callouts; the others lead its card,
        # before the further headlines, which fill what room is left in it)
        mine = feat_of.get(c, [])
        more = heads.get(c, [])[:max(0, PER_COUNTRY - sum(featured[i]["p"] not in on for i in mine))]
        # pips: what the country's findings and headlines are about, among the premises with
        # a colour of their own — so that a country with no callout still says what it holds
        about = {featured[i]["p"] for i in mine} | {h["p"] for h in more if h["p"]}
        countries[c] = {"n": name(c), "x": round(x, 1), "y": round(y, 1), "r": b,
                        "dir": landing.DIRECTIONS.get(c, (0.7, -0.7)), "nd": n_docs.get(c, 0),
                        "h": more, "f": mine, "pips": [k for k in PREMISE_COLOR if k in about]}

    def dot(c, v):
        cls, r = ("ldot feat", 4.2) if def_of.get(c) else ("ldot", 2.8)
        pips = "".join(
            f"<circle class='lpip' cx='{v['x'] + r + 3.2 + 4.2 * j:.1f}' cy='{v['y']}' r='1.7' "
            f"style='fill:{PREMISE_COLOR[k][0]}'/>" for j, k in enumerate(v["pips"]))
        return f"<circle class='{cls}' data-iso='{c}' cx='{v['x']}' cy='{v['y']}' r='{r}'/>{pips}"

    # the dots of the countries with a showcased finding are drawn last, on top
    dots = "".join(dot(c, v) for c, v in sorted(countries.items(),
                                                key=lambda kv: bool(def_of.get(kv[0]))))
    for r in recs:
        r["cn"] = [name(c) for c in r["iso"]]
        r["hl"] = [{"n": [name(c) for c in isos], "b": b, "t": t}
                   for (b, t), isos in r.get("hl", {}).items()]
        # the panel shows the document's default findings in full: its key statistic is not
        # repeated under them when it is the same figure
        if r["ks"] and _restates(r["ks"], [featured[i]["b"] for i in r["ff"]]):
            r["ks"] = None
        r["lr"] = 1 if r["type"] in LEARNING_TYPES else 0
        del r["type"]

    prem = {k: {"l": lab, "c": PREMISE_COLOR.get(k, NEUTRAL)[0],
                "ink": PREMISE_COLOR.get(k, NEUTRAL)[1]} for k, lab in PREMISES}
    # the legend: the premises that are on the map, as callouts or as pips
    seen = {k for v in countries.values() for k in v["pips"]} | set(on)
    legend = "".join(
        f"<span class='lg-i'><span class='lg-d' style='background:{PREMISE_COLOR[k][0]}'></span>"
        f"{T(premise_label[k])}</span>" for k in PREMISE_COLOR if k in seen)

    # ---- the repository's filters
    c_opts = "".join(OPTC(c, lambda w, n=n, c=c: f"{w(n)} ({n_docs[c]})")
                     for n, c in sorted((name(c), c) for c in n_docs))
    n_global = sum(1 for r in recs if not r["iso"])
    hz_n = {}
    for r in recs:
        hz_n[r["hz"]] = hz_n.get(r["hz"], 0) + 1
    h_opts = "".join(OPTC(h, lambda w, h=h: f"{w(HAZARD_LABEL.get(h, h))} ({hz_n[h]})")
                     for h in [*[h for h in HAZARD_LABEL if h in hz_n],
                               *sorted(h for h in hz_n if h and h not in HAZARD_LABEL)])
    n_int = int(d.get("n_internal_docs", 0))

    n_shown = sum(f["p"] in on for f in featured)
    called = "" if n_shown == len(featured) else TF("{n} of them are called out. ", n=n_shown)

    data = {"docs": recs, "countries": countries, "featured": featured, "prem": prem,
            "on": on,
            "hazard": HAZARD_LABEL, "vb": {"w": landing.VB_W, "h": round(landing.VB_H, 1),
                                           "cut": round(xy(55, 10)[0], 1)}}   # a phone's two panels
    # "</" never appears inside the page's script element, whatever a title holds
    data_js = json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    body = f"""<style>{LEARNING_CSS}</style>
<div class='lmapwrap'>
<div class='lmapbox' id='lmapbox' style='--ar:{landing.VB_W:.0f}/{landing.VB_H:.1f}'>
 <svg id='lmap' viewBox='0 0 {landing.VB_W:.1f} {landing.VB_H:.1f}' preserveAspectRatio='xMidYMid meet'
  role='img' {ATTR("aria-label", "World map of headline findings on anticipatory action")}>
  <g id='lworld'>{paths}</g><g id='ldots'>{dots}</g></svg>
 <div id='lmapov' class='lmapov'></div>
 <div id='lpane' class='lpane'><svg id='leaders' class='leadersvg'></svg></div>
 <div id='hcard' class='hcard' hidden></div>
 <div class='llegend' id='llegend'><b>{T(LEDE)}</b>{legend}
  <span class='lg-h'>{called}{TB("The small dots beside a country say what its findings are about: hover the country for more, click to keep it open. Click a finding for how the study was designed.")}</span></div>
</div>
{landing.map_notes()}
<div id='hlstack' class='hlstack'></div>
<aside id='mpanel' class='lpanel mpanel' role='region' {ATTR("aria-label", "The finding or document opened from the map")} tabindex='-1' hidden></aside>
</div>
<div class='lrepo' id='lrepo'>
 <h2>{T("Learning documents")}</h2>
 <div class='lbar'>
  <label>{T("Country")} <select id='f-c'>{OPT("", "All countries")}{
      OPTC("_global", lambda w: w("Global, not country-specific ({n})").format(n=n_global)) if n_global else ""}{c_opts}</select></label>
  <label>{T("Hazard")} <select id='f-h'>{OPT("", "All hazards")}{h_opts}{
      OPTC("_none", lambda w: w("Not hazard-specific ({n})").format(n=hz_n[None])) if None in hz_n else ""}</select></label>
  <span class='lcount' id='lcount'></span>
  <button type='button' class='lclear' id='lclear' hidden>{T("clear filters")}</button>
 </div>
 <div class='lbody' id='lbody'>
 <table class='data ldocs'><thead><tr><th>{T("Document")}</th>
  <th aria-sort='none'><button type='button' class='lsort' data-k='country' {ATTR("title", "Sort by country, A to Z")}>{T("Country")} <span class='larrow off'>↕</span></button></th>
  <th aria-sort='none'><button type='button' class='lsort' data-k='hazard' {ATTR("title", "Sort by hazard, A to Z")}>{T("Hazard")} <span class='larrow off'>↕</span></button></th>
  <th class='yr' aria-sort='descending'><button type='button' class='lsort' data-k='date' {ATTR("title", "Sort by publication date")}>{T("Published")} <span class='larrow'>▼</span></button></th>
  <th>{T("Link")}</th></tr></thead><tbody id='lrows'></tbody></table>
 <aside id='tpanel' class='lpanel tpanel' role='region' {ATTR("aria-label", "The document opened from the list")} tabindex='-1' hidden></aside>
 </div>
 <div id='tpeek' class='tpeek' aria-hidden='true' hidden></div>
 {f"<p class='meta'>{TF('{n} internal document held in the database is not listed here.' if n_int == 1 else '{n} internal documents held in the database are not listed here.', n=n_int)}</p>" if n_int else ""}
</div>
<script>window.LD = {data_js};</script>
<script>{LEARNING_JS}</script>"""
    page("pillar-learning.html", "Learning", body)


LEARNING_CSS = r"""
.lmapbox { position:relative; width:100%; overflow:hidden; border-radius:12px; border:1px solid #E3EDF6;
  background:#E1E8F6;
  box-shadow:0 1px 2px rgba(16,24,40,.06), 0 8px 24px -12px rgba(16,24,40,.18); aspect-ratio:var(--ar); }
#lmap { width:100%; height:100%; display:block; }
/* the map and, on a phone, its two panels (.lmapov) */
/* OCHA's map style, as on the Map (D262): the countries around in grey, those with a finding
   white, a shape's edge the coastline, the boundaries the UN's lines */
.lmapbox .cty { fill:#E6E7E8; stroke:#64BDEA; stroke-width:.5; vector-effect:non-scaling-stroke; stroke-linejoin:round; transition:fill .2s; }
.lmapbox .cty.on { fill:#FFFFFF; cursor:pointer; }
.lmapbox .cty.on:hover, .lmapbox .cty.on.sel { fill:#C5DFEF; }
.lmapbox .cty.xa { fill:#E6E6E6; }
.mapdisc { font-size:11.5px; line-height:1.4; color:#737373; margin:6px 0 2px; font-style:italic; }
.lmapbox .bl, .lmapbox .blx { fill:none; pointer-events:none; vector-effect:non-scaling-stroke; stroke-linejoin:round; }
.lmapbox .bl { stroke:#737373; stroke-width:.6; }
.lmapbox .bl3 { stroke-dasharray:3.5 2.5; }
.lmapbox .bl4 { stroke-width:1.1; stroke-linecap:round; stroke-dasharray:.1 2.6; }
.lmapbox .blx { stroke:#E6E7E8; stroke-width:1.2; } .lmapbox .blx.w { stroke:#FFFFFF; }
.lmapbox .ldot { fill:#737373; stroke:#FFFFFF; stroke-width:1.2; vector-effect:non-scaling-stroke; cursor:pointer; }
.lmapbox .ldot.feat { fill:#262626; stroke-width:1.8; }
.lmapbox .lpip { stroke:#FFFFFF; stroke-width:.8; vector-effect:non-scaling-stroke; pointer-events:none; }
.lmapov { display:none; }
@media (max-width:760px){
  /* a phone: the countries in two stacked panels, each about twice the scale (buildOverview) */
  .lmapbox.ov { aspect-ratio:auto; }
  .lmapbox.ov #lmap { display:none; }
  .lmapbox.ov .lmapov { display:block; }
  .lmapov svg { display:block; width:100%; height:auto; }
  .lmapov svg + svg { border-top:1px dashed #C5DFEF; }
}
.lpane { position:absolute; inset:0; pointer-events:none; transition:opacity .2s; }
.leadersvg { position:absolute; inset:0; width:100%; height:100%; overflow:visible; }
.leader { stroke:#999999; stroke-width:1; stroke-linecap:round; transition:opacity .2s; }
/* a finding as a card: where it was measured, premise and study design, the figure, the claim */
.hl { display:flex; flex-direction:column; align-items:flex-start; gap:2px; text-align:left; font:inherit; color:#262626;
  background:#FFFFFF; border:1px solid #E3EDF6; border-radius:8px; padding:7px 10px 8px;
  cursor:pointer; box-shadow:0 1px 2px rgba(15,23,42,.10), 0 6px 16px -8px rgba(15,23,42,.28); }
.hl:hover, .hl:focus-visible { border-color:#64BDEA; outline:none; box-shadow:0 2px 4px rgba(15,23,42,.14), 0 10px 22px -8px rgba(15,23,42,.36); }
/* the premise's colour as a dot before the card's first line (D262: no bar down the left) */
.hl-k > :first-child::before { content:''; display:inline-block; width:8px; height:8px; border-radius:50%; background:var(--pc,#999999); margin-right:5px; }
.hl-w { font-size:10.5px; font-weight:700; line-height:1.25; color:#262626; }
.hl-k { display:flex; flex-wrap:wrap; align-items:center; gap:2px 6px; }
.hl-p { font-size:10px; font-weight:600; letter-spacing:.02em; }
.hl-g { font-size:9px; font-weight:600; color:#737373; border:1px solid #C5DFEF; border-radius:3px; padding:0 3px; white-space:nowrap; }
.hl-b { font-size:16.5px; font-weight:750; line-height:1.15; color:#262626; font-variant-numeric:tabular-nums; }
.hl-t { font-size:11px; line-height:1.32; color:#4D4D4D; }
.hl-s { font-size:9.5px; color:#737373; }
/* a callout: the findings about one country (or one set of countries), stacked in one card */
.callout { position:absolute; width:250px; pointer-events:auto; visibility:hidden; transition:opacity .2s; display:flex; flex-direction:column;
  background:#FFFFFF; border:1px solid #E3EDF6; border-radius:8px; overflow:hidden; box-shadow:0 1px 2px rgba(15,23,42,.10), 0 6px 16px -8px rgba(15,23,42,.28); }
.callout .hl { width:100%; border:0; border-radius:0; box-shadow:none; }
.callout .hl + .hl { border-top:1px solid #E3EDF6; }
.callout.wide { width:470px; display:grid; grid-template-columns:1fr 1fr; }
.callout.wide .hl { border-top:0; } .callout.wide .hl:nth-child(n+3) { border-top:1px solid #E3EDF6; }
.callout.wide .hl:nth-child(even) { box-shadow:-1px 0 0 #E3EDF6; }
.callout .hl:hover, .callout .hl:focus-visible { background:#F2F2F2; box-shadow:none; }
.callout .hl-b, .hlstack .hl[data-f] .hl-b { font-size:19px; }
.lmapbox.tight .callout { width:214px; } .lmapbox.tight .callout.wide { width:410px; } .lmapbox.tight .callout .hl { padding:6px 8px 7px; }
.lmapbox.tight .callout .hl-b { font-size:17px; } .lmapbox.tight .callout .hl-t { font-size:10.5px; }
/* a country hovered or pinned: its own callouts stay lit, the others step back */
.lmapbox.hovering .callout:not(.keep), .lmapbox.hovering .leader:not(.keep) { opacity:.14; }
.lmapbox.hovering:not(.pin) .callout:not(.keep) { pointer-events:none; }   /* a preview lets the pointer through to the countries */
/* the hovered / pinned country's further headlines */
.hcard { position:absolute; z-index:5; width:290px; background:#FFFFFF; border:1px solid #C5DFEF; border-radius:10px; padding:10px 12px;
  pointer-events:none; box-shadow:0 2px 6px rgba(15,23,42,.16), 0 14px 30px -10px rgba(15,23,42,.4); }
.hcard.pinned { pointer-events:auto; }
.hc-h { display:flex; align-items:baseline; gap:8px; margin-bottom:6px; }
.hc-h b { font-size:14px; color:#262626; } .hc-h span { font-size:11px; color:#737373; }
.hc-x { margin-left:auto; border:0; background:none; font-size:18px; line-height:1; color:#737373; cursor:pointer; padding:0 2px; }
.hc-i { width:100%; margin:0 0 6px; box-shadow:none; }
.hc-i .hl-b { font-size:15px; } .hc-i[data-f] .hl-b { font-size:17px; }
.hc-k { font-size:10px; text-transform:uppercase; letter-spacing:.05em; color:#737373; margin:0 0 4px; }
.hc-hint { font-size:10.5px; color:#737373; }
.hc-more, .lclear { border:0; background:none; padding:0; font:inherit; font-size:12px; color:#005392; cursor:pointer; }
.hc-more:hover, .lclear:hover { text-decoration:underline; }
.llegend { position:absolute; left:12px; bottom:12px; max-width:262px; background:rgba(255,255,255,.93); border:1px solid #E3EDF6;
  border-radius:8px; padding:8px 10px; font-size:11px; color:#4D4D4D; display:flex; flex-direction:column; gap:3px; }
.llegend b { font-size:11px; color:#262626; }
.lg-i { display:flex; align-items:center; gap:6px; } .lg-d { width:9px; height:9px; border-radius:50%; flex:none; }
.lg-h { color:#737373; font-size:10.5px; line-height:1.3; margin-top:2px; }
/* under the map when the map is too narrow to hold it beside the callouts (runLayout) */
.llegend.below { position:static; max-width:none; margin-top:8px; flex-direction:row; flex-wrap:wrap; gap:3px 18px; align-items:center; }
.llegend.below .lg-h { flex-basis:100%; margin-top:0; }
.lmapbox.compact ~ .llegend { display:none; }
/* narrow screens: the callouts do not fit on the map, the findings are listed under it */
.hlstack { display:none; scroll-margin-top:35vh; }
.lmapbox.compact .lpane, .lmapbox.compact .hcard, .lmapbox.compact .llegend { display:none; }
.lmapbox.compact + .hlstack { display:grid; grid-template-columns:repeat(auto-fill,minmax(230px,1fr)); gap:8px; margin-top:10px; }
.hlstack .hc-h, .hlstack .hc-f, .hlstack .hc-k { grid-column:1/-1; margin:0; }
.hlstack .hl { width:auto; box-shadow:none; }
/* the repository */
.lrepo { margin-top:28px; position:relative; }   /* the hover card is placed against it: the list's own box clips */
.lrepo h2 { margin:0 0 6px; }
.lbar { display:flex; flex-wrap:wrap; gap:8px 16px; align-items:center; margin:8px 0 10px; }
.lbar label { font-size:12.5px; color:#4D4D4D; }
.lbar select { padding:5px 8px; border:1px solid #BFBFBF; border-radius:4px; font-size:13px; max-width:260px; background:#FFFFFF; }
.lcount { font-size:12.5px; color:#737373; }
table.ldocs { border:1px solid #E6E6E6; }
table.ldocs td { padding:7px 8px; font-size:13px; max-width:none; }
table.ldocs tbody tr { cursor:pointer; }
table.ldocs tbody tr.sel td { background:#E3EDF6; }
table.ldocs tbody tr:focus-visible { outline:2px solid #0074B7; outline-offset:-2px; }
table.ldocs td.lt { width:58%; } .lt-t { font-weight:600; color:#262626; } .lt-p { color:#4D4D4D; font-size:12px; margin-left:8px; }
table.ldocs td.yr, table.ldocs th.yr { text-align:right; white-space:nowrap; }
table.ldocs td.lk { white-space:nowrap; } table.ldocs td.lk .lask { white-space:normal; }
table.ldocs td.lk a { color:#005392; text-decoration:none; } table.ldocs td.lk a:hover { text-decoration:underline; }
.lsort { border:0; background:none; font:inherit; font-weight:700; color:inherit; cursor:pointer; padding:0; text-align:inherit; }
.lsort:hover { color:#005392; } .larrow { font-size:9px; } .larrow.off { opacity:.4; }   /* ↕: this column can sort the list too */
/* the hover preview of a row: floats over the list (it never moves it), lets the pointer through,
   and is only made where there is a pointer that hovers; a click opens the full panel */
.tpeek { position:absolute; z-index:5; width:340px; max-width:calc(100% - 16px); pointer-events:none;
  background:#FFFFFF; border:1px solid #C5DFEF; border-radius:10px; padding:12px 14px 13px;
  box-shadow:0 2px 4px rgba(15,23,42,.10), 0 12px 28px -8px rgba(15,23,42,.30); }
.tpeek[hidden] { display:none; }
.tpeek .sd-k { margin:0; } .tpeek h3 { font-size:14.5px; line-height:1.3; margin:4px 0 3px; color:#262626; }
.tpeek .sd-pub { font-size:12px; color:#737373; }
.tpeek p { font-size:12.5px; line-height:1.5; margin:8px 0 0; color:#262626; }
.tpeek .tp-more { font-size:11.5px; color:#005392; margin-top:9px; }
/* key results in the hover card of a learning document */
.tpeek h4 { font-size:10.5px; text-transform:uppercase; letter-spacing:.05em; color:#737373; margin:10px 0 4px; }
.tpeek ul.tp-kr { margin:0; padding-left:16px; } .tpeek ul.tp-kr li { font-size:12.5px; line-height:1.45; color:#262626; margin:0 0 4px; }
.tpeek ul.tp-kr b { color:#262626; } .tpeek .tp-none { font-size:12px; color:#737373; font-style:italic; margin:2px 0 0; }
.lnone { color:#737373; font-style:italic; }
/* the detail panel of a finding or a document. It lives INSIDE the page — over the map, or beside
   its row in the list — and is never fixed to the window: the page may be embedded in a larger one */
.lmapwrap { position:relative; }
.lpanel { position:relative; background:#FFFFFF; border:1px solid #C5DFEF; border-radius:10px; padding:16px 18px 20px;
  box-shadow:0 2px 6px rgba(15,23,42,.16), 0 14px 30px -10px rgba(15,23,42,.4); }
.lpanel[hidden] { display:none; }
.lpanel:focus { outline:none; }
.mpanel { position:absolute; z-index:8; top:10px; bottom:10px; right:10px; width:min(380px, calc(100% - 20px)); overflow-y:auto; }
.mpanel.left { right:auto; left:10px; }
.lmapbox.compact ~ .mpanel { position:relative; inset:auto; width:auto; margin-top:10px; overflow:visible; }
.lbody { position:relative; overflow-x:auto; }   /* five columns: on a phone the list scrolls, not the page */
.lbody.open:not(.narrow) table.ldocs { width:calc(100% - 400px); }
/* a wide screen: a document is always open beside the list (D247; owner, 2026-11-18), so the list
   keeps its width; the open document's row and its panel share the same blue, and a notch on the
   panel points at the row */
.lbody:not(.narrow) table.ldocs { width:calc(100% - 400px); }
.tpanel { position:absolute; z-index:4; right:0; top:0; width:384px; }
.lbody:not(.narrow) .tpanel::before { content:''; position:absolute; top:var(--nt, 12px); left:-9px;
  border:9px solid transparent; border-left:0; border-right-color:#C5DFEF; }
.lbody:not(.narrow) .tpanel .sd-x { display:none; }   /* always open: nothing to close */
.lbody.narrow .tpanel { left:0; width:auto; }
table.ldocs tr.lspacer, table.ldocs tr.lspacer:hover td { cursor:default; background:none; } table.ldocs tr.lspacer td { padding:0; border:0; }
.sd-x { position:absolute; top:10px; right:12px; border:0; background:none; font-size:24px; line-height:1; color:#737373; cursor:pointer; }
.sd-k { font-size:11px; font-weight:600; text-transform:uppercase; letter-spacing:.05em; color:#737373; margin-right:30px; }
.lpanel h3 { font-size:17px; line-height:1.3; margin:6px 0 4px; color:#262626; }
.lpanel h4 { font-size:11px; text-transform:uppercase; letter-spacing:.05em; color:#737373; margin:18px 0 6px; }
.lpanel p { font-size:13.5px; line-height:1.55; margin:0; color:#262626; }
.sd-pub { font-size:13px; color:#4D4D4D; }
.sd-tags { display:flex; flex-wrap:wrap; gap:5px; margin-top:8px; }
.sd-tag { font-size:11.5px; padding:2px 9px; border-radius:10px; background:#F2F2F2; color:#4D4D4D; }
.sd-open { display:inline-block; margin-top:14px; padding:8px 14px; border-radius:6px; background:#0074B7; color:#FFFFFF; font-size:13px;
  font-weight:600; text-decoration:none; }
.sd-open:hover { background:#004987; }
.sd-nolink { margin-top:14px; font-size:12.5px; color:#4D4D4D; } .sd-nolink a { color:#005392; }
.sd-facts { list-style:none; margin:0; padding:0; }
.sd-facts li { font-size:13.5px; line-height:1.45; padding:7px 12px; background:#E3EDF6; margin:0 0 6px;
  border-radius:8px; color:#262626; }
.sd-facts li.lead { background:#C5DFEF; }
.sd-facts li b { color:#262626; } .sd-facts li i { font-style:normal; font-size:11px; font-weight:600; text-transform:uppercase; letter-spacing:.04em; color:#737373; display:block; }
.sd-fw a, .sd-fw span { display:block; font-size:13px; margin:2px 0; } .sd-fw a { color:#005392; } .sd-fw span { color:#4D4D4D; }
/* a default finding in full: design, where, figure, claim, secondary results, comparison, caveat */
.fd { border:1px solid #E3EDF6; border-radius:8px; padding:11px 13px 12px; margin:0 0 8px; }
.fd.lead { box-shadow:0 0 0 2px var(--pc,#999999) inset; }
.fd-top { display:flex; flex-wrap:wrap; align-items:center; gap:4px 8px; }
.fd-badge { font-size:11px; font-weight:600; border-radius:4px; padding:2px 8px; background:#262626; color:#FFFFFF; }
.fd-prem { font-size:11px; font-weight:600; color:var(--pi,#737373); }
.fd-prem::before { content:''; display:inline-block; width:8px; height:8px; border-radius:50%; background:var(--pc,#999999); margin-right:5px; }
.fd-where { font-size:12.5px; font-weight:600; color:#262626; margin-top:7px; }
.fd-big { font-size:32px; font-weight:750; line-height:1.05; letter-spacing:-.01em; font-variant-numeric:tabular-nums; color:var(--pi,#262626); margin:7px 0 4px; }
.lpanel p.fd-claim { font-size:14px; line-height:1.45; font-weight:600; color:#262626; margin:0 0 9px; }
.fd-chips { display:flex; flex-wrap:wrap; gap:6px; margin:0 0 9px; }
.fd-chip { background:#F2F2F2; border-radius:8px; padding:5px 9px; font-size:11.5px; color:#262626; }
.fd-chip b { display:block; font-size:15px; color:var(--pi,#262626); font-variant-numeric:tabular-nums; }
.lpanel p.fd-vs { font-size:12.5px; line-height:1.45; color:#262626; margin:0 0 5px; }
.lpanel p.fd-cav { font-size:12px; line-height:1.5; color:#737373; margin:0 0 5px; }
.lpanel p.fd-cite { font-size:11.5px; color:#737373; margin:0; }
.lbody.narrow table.ldocs td.lt { width:auto; } .lbody.narrow .lt-p { display:block; margin:2px 0 0; }
@media (max-width:480px){ table.ldocs th, table.ldocs td { padding:6px 4px; font-size:12px; } }   /* a phone: the five columns fit */
"""

LEARNING_JS = r"""
const LD = window.LD, C = LD.countries, DOCS = LD.docs, F = LD.featured, VB = LD.vb;
// the showcased premises: their findings are the callouts. A finding of any other premise is
// on the map through its country: its pip, and its card on hover.
const ON = new Set(LD.on), shown = i => ON.has(F[i].p);
const BYID = new Map(DOCS.map(d => [d.id, d]));
const P = k => LD.prem[k] || {l:'', c:'#999999', ink:'#737373'};
// what the page writes follows the language (tr8): the findings and headlines, which are this
// page's own copy, included; the documents' titles, publishers, summaries and key statistics are
// shown as recorded
const PL = k => tr8(P(k).l), CN = iso => tr8(C[iso].n);
const $ = id => document.getElementById(id);
const svg = $('lmap'), mapbox = $('lmapbox'), lpane = $('lpane'), leaders = $('leaders'),
      legend = $('llegend'), hcard = $('hcard'), stack = $('hlstack');
const NS = 'http://www.w3.org/2000/svg';
function esc(s){ return s==null ? '' : String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;'); }
// "Mar 2025" in the page's language, or the bare year when no month is recorded
const pubDate = d => d.y == null ? null : d.m
  ? new Date(d.y, d.m - 1, 15).toLocaleDateString(aaLang(), {month:'short', year:'numeric'}) : String(d.y);
// sort key: year, then month; a document with a year but no month sorts after that year's dated ones
const pubKey = d => d.y * 100 + (d.m || 0);
const srcOf = d => [d.pub, pubDate(d)].filter(Boolean).join(' · ');
// a default finding as a card: where and study design / the figure / the claim. On the map its
// colour says the premise (the legend names the three); listed under the map, the card says it.
function featButton(i, named, cls){
  const f = F[i], p = P(f.p), pl = PL(f.p), w = tr8(f.w), g = tr8(f.g), b = tr8(f.b), t = tr8(f.t);
  return `<button type='button' class='hl ${cls || ''}' data-f='${i}' style='--pc:${p.c}' aria-label='${esc(`${pl}. ${w}: ${b} ${t} ${g}.`)}' title='${esc(tr8('{0}: how the study was designed and what it was compared against', pl))}'>`
    + `<span class='hl-k'><span class='hl-w'>${esc(w)}</span><span class='hl-g'>${esc(g)}</span></span>`
    + (named ? `<span class='hl-p' style='color:${p.ink}'>${esc(pl)}</span>` : '')
    + `<span class='hl-b' style='color:${p.ink}'>${esc(b)}</span><span class='hl-t'>${esc(t)}</span></button>`;
}
// a further headline of a country: [premise] / the figure / the sentence / its source
function hlButton(h, cls){
  const p = h.p ? P(h.p) : null, d = BYID.get(h.d);
  const s = d ? (srcOf(d) || (h.doc ? '' : d.t)) : '';       // h.doc: the sentence IS the document's title
  return `<button type='button' class='hl ${cls}' data-doc='${h.d}' data-b='${esc(h.b || '')}' style='--pc:${p ? p.c : '#999999'}' title='${esc(tr8('Open the source document'))}'>`
    + (p ? `<span class='hl-k'><span class='hl-p' style='color:${p.ink}'>${esc(PL(h.p))}</span></span>` : '')
    + (h.b ? `<span class='hl-b'>${esc(tr8(h.b))}</span>` : '')
    + `<span class='hl-t'>${esc(h.b ? tr8(h.t) : h.t)}</span>`
    + (s ? `<span class='hl-s'>${esc(s)}</span>` : '') + `</button>`;
}

// ---------- the callouts: the showcased findings. Findings about the same
// countries share one callout (one card, not a leader each), and a callout about
// several countries has a leader to each. Each takes the free spot nearest its countries.
// Candidate spots lie on rays from the box around the countries of the callout (16
// directions from the preferred side, a few distances). A spot costs more the more of a shaded
// country it hides (its own most), the longer its leaders and the more shaded countries they
// run over; two cards never overlap, and a leader should not run through another card, leader
// or dot. Cards are placed one by one, then each is re-placed against the others for a few
// sweeps. The order of placing matters, so many orders are tried (the same ones every time)
// and the cheapest layout is kept.
const labels = [];
function buildCallouts(){
  const groups = new Map();
  F.forEach((f, i) => { if(!shown(i)) return; const key = f.isos.join('+'); if(!groups.has(key)) groups.set(key, []); groups.get(key).push(i); });
  groups.forEach(idx => {
    const isos = F[idx[0]].isos, el = document.createElement('div');
    el.className = 'callout' + (idx.length > 2 ? ' wide' : '');           // three or more: two columns, not a tower
    el.innerHTML = idx.map(i => featButton(i, false)).join('');
    lpane.appendChild(el);
    const lns = isos.map(() => { const ln = document.createElementNS(NS, 'line'); ln.setAttribute('class', 'leader'); leaders.appendChild(ln); return ln; });
    labels.push({isos, dir:C[isos[0]].dir, el, lns, at:null});
  });
}
const rectPx = (c, k) => ({x1:c.r[0]*k, y1:c.r[1]*k, x2:c.r[2]*k, y2:c.r[3]*k});
const area = r => (r.x2-r.x1)*(r.y2-r.y1);
function inter(a, b){ const w = Math.min(a.x2,b.x2)-Math.max(a.x1,b.x1), h = Math.min(a.y2,b.y2)-Math.max(a.y1,b.y1); return w>0 && h>0 ? w*h : 0; }
const grow = (r, p) => ({x1:r.x1-p, y1:r.y1-p, x2:r.x2+p, y2:r.y2+p});
const inside = (r, x, y) => x > r.x1 && x < r.x2 && y > r.y1 && y < r.y2;
// where a card's leader ends: the point of its edge nearest the country
const edgePt = (b, p) => [Math.max(b.x1, Math.min(b.x2, p[0])), Math.max(b.y1, Math.min(b.y2, p[1]))];
function segCross(p1, p2, p3, p4){
  const d = (a,b,c) => (c[0]-a[0])*(b[1]-a[1]) - (b[0]-a[0])*(c[1]-a[1]);
  const d1 = d(p3,p4,p1), d2 = d(p3,p4,p2), d3 = d(p1,p2,p3), d4 = d(p1,p2,p4);
  return ((d1>0&&d2<0)||(d1<0&&d2>0)) && ((d3>0&&d4<0)||(d3<0&&d4>0)); }
function segHitsBox(p, q, b){
  if(inside(b, p[0], p[1]) || inside(b, q[0], q[1])) return true;
  const c = [[b.x1,b.y1],[b.x2,b.y1],[b.x2,b.y2],[b.x1,b.y2]];
  for(let i=0;i<4;i++) if(segCross(p, q, c[i], c[(i+1)%4])) return true;
  return false; }
// every spot a card can take, with the part of its cost that does not depend on the other cards
function spots(Lb, W, H, k, shaded, keepOut){
  const rs = Lb.isos.map(iso => rectPx(C[iso], k));
  const rc = {x1:Math.min(...rs.map(r => r.x1)), y1:Math.min(...rs.map(r => r.y1)), x2:Math.max(...rs.map(r => r.x2)), y2:Math.max(...rs.map(r => r.y2))};
  const mx = (rc.x1+rc.x2)/2, my = (rc.y1+rc.y2)/2, hx = (rc.x2-rc.x1)/2, hy = (rc.y2-rc.y1)/2;
  const a0 = Math.atan2(Lb.dir[1], Lb.dir[0]), out = [];
  for(let i=0; i<16; i++){
    const a = a0 + i*Math.PI/8, ux = Math.cos(a), uy = Math.sin(a);
    const reach = Math.abs(ux)*hx + Math.abs(uy)*hy + 6 + Math.abs(ux)*Lb.w/2 + Math.abs(uy)*Lb.h/2;
    for(const far of [0, 30, 70, 120, 180, 250, 330]){
      const cx = Math.max(4+Lb.w/2, Math.min(W-4-Lb.w/2, mx + ux*(reach+far))), cy = Math.max(4+Lb.h/2, Math.min(H-4-Lb.h/2, my + uy*(reach+far)));
      const b = {x1:cx-Lb.w/2, y1:cy-Lb.h/2, x2:cx+Lb.w/2, y2:cy+Lb.h/2}, es = Lb.ps.map(p => edgePt(b, p));
      let cost = Math.min(i, 16-i) * .08;                                            // its preferred side, other things equal
      Lb.ps.forEach((p, j) => { cost += Math.hypot(es[j][0]-p[0], es[j][1]-p[1]) / 90; });   // short leaders
      for(const s of shaded){
        const own = Lb.isos.includes(s.iso);
        cost += (own ? 6 : 4.5) * inter(b, s.r) / Math.max(area(s.r), 1);
        if(inside(b, s.x, s.y)) cost += s.feat ? 10 : 5;                            // not on a country's dot, a default callout's least of all
        if(!own) Lb.ps.forEach((p, j) => { if(segHitsBox(p, es[j], s.r)) cost += .8; });
      }
      for(const r of keepOut) if(inter(b, r)) cost += 30;
      out.push({b, es, g:grow(b, 8), cost});
    }
  }
  return out;
}
// what a spot of one card costs against another card where it now stands
function pairCost(Lb, c, o){
  const ov = inter(c.g, o.at.b); let cost = ov ? 1000 + ov/50 : 0;
  Lb.ps.forEach((p, j) => {
    if(segHitsBox(p, c.es[j], o.at.b)) cost += 8;
    o.ps.forEach((q, m) => {
      if(segCross(p, c.es[j], q, o.at.es[m])) cost += 6;
      if((q[0] !== p[0] || q[1] !== p[1]) && segHitsBox(p, c.es[j], o.dots[m])) cost += 3;   // over another country's dot
    });
  });
  o.ps.forEach((q, m) => { if(segHitsBox(q, o.at.es[m], c.b)) cost += 8; });
  return cost;
}
const costOf = (Lb, c) => labels.reduce((s, o) => o === Lb || !o.at ? s : s + pairCost(Lb, c, o), c.cost);
function seeded(a){ return () => { a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }
// a phone: the map at 332 px is ~135 px tall and most of its countries a few pixels wide. The
// overview draws the countries in two stacked panels split at 55°E, as on the map page (the
// Americas and Africa | Asia and the Pacific): each about twice the scale. A tap works as on the map.
const ov = $('lmapov'), PHONE = window.matchMedia('(max-width: 760px)');
let OVBOX = null, OVPATHS = null;
function ovBoxes(){   // the two panels' view boxes, from the countries on the map
  if(OVBOX) return OVBOX;
  const pad = 14, G = [[], []];
  Object.values(C).forEach(c => G[(c.r[0] + c.r[2])/2 < VB.cut ? 0 : 1].push(c.r));   // by place on the map
  OVBOX = G.filter(g => g.length).map(g => { const x0 = Math.min(...g.map(b=>b[0])) - pad, y0 = Math.min(...g.map(b=>b[1])) - pad;
    return [x0, y0, Math.max(...g.map(b=>b[2])) + pad - x0, Math.max(...g.map(b=>b[3])) + pad - y0]; });
  return OVBOX;
}
function buildOverview(on){
  mapbox.classList.toggle('ov', on);
  if(!on){ ov.innerHTML = ''; return; }
  if(!OVPATHS) OVPATHS = [...svg.querySelectorAll('#lworld .cty')].map(p => {   // each country once: its path and its box
    const d = p.getAttribute('d'), n = d.match(/-?[\d.]+/g).map(Number);
    let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
    for(let i = 0; i < n.length; i += 2){ x0 = Math.min(x0, n[i]); x1 = Math.max(x1, n[i]); y0 = Math.min(y0, n[i+1]); y1 = Math.max(y1, n[i+1]); }
    return {html: `<path class='cty${p.classList.contains('on') ? ' on' : ''}' data-iso='${p.dataset.iso}' d='${d}'/>`, b: [x0, y0, x1, y1]}; });
  const w = ov.clientWidth || mapbox.clientWidth || 330;
  const feat = iso => C[iso].f.some(shown);
  const isos = Object.keys(C).sort((a, b) => feat(a) - feat(b));   // the countries with a callout on top, as on the map
  ov.innerHTML = ovBoxes().map(([x, y, bw, bh], i) => {
    const u = 1.2 * bw / w;   // the map's dots and pips at 1.2 px a unit, whatever the panel's scale
    const paths = OVPATHS.filter(o => o.b[2] > x && o.b[0] < x + bw && o.b[3] > y && o.b[1] < y + bh).map(o => o.html).join('') + document.getElementById('lwl').innerHTML;
    const dots = isos.filter(iso => C[iso].x > x && C[iso].x < x + bw && C[iso].y > y && C[iso].y < y + bh).map(iso => {
      const c = C[iso], r = (feat(iso) ? 4.2 : 2.8) * u;
      return `<circle class='ldot${feat(iso) ? ' feat' : ''}' data-iso='${iso}' cx='${c.x}' cy='${c.y}' r='${r.toFixed(2)}'/>`
        + c.pips.map((k, j) => `<circle class='lpip' cx='${(c.x + r + (3.2 + 4.2*j)*u).toFixed(1)}' cy='${c.y}' r='${(1.7*u).toFixed(2)}' style='fill:${P(k).c}'/>`).join('');
    }).join('');
    return `<svg viewBox='${x.toFixed(1)} ${y.toFixed(1)} ${bw.toFixed(1)} ${bh.toFixed(1)}' role='img' aria-label='${esc(tr8(i ? 'Asia and the Pacific' : 'The Americas and Africa'))}'>${paths}${dots}</svg>`;
  }).join('');
  if(pinned) mark(pinned);
}
let compact = false;
function runLayout(){
  const phone = PHONE.matches; buildOverview(phone);
  const r = svg.getBoundingClientRect(), W = phone ? mapbox.clientWidth : r.width, H = r.height;
  if(!W) return;
  const k = W / VB.w, was = compact;
  compact = W < 1100;                                     // the cards no longer fit on the map: list them under it
  mapbox.classList.toggle('compact', compact); mapbox.classList.toggle('tight', W < 1300);
  // a map too narrow for the legend beside the callouts: the legend goes under the map (owner,
  // 2026-10-30: zoomed in, it covered the findings); by the map's width only, so nothing moves
  // on a click
  const below = W < 1300;
  if(below && legend.parentNode === mapbox) stack.after(legend);
  else if(!below && legend.parentNode !== mapbox) mapbox.appendChild(legend);
  legend.classList.toggle('below', below);
  if(compact !== was || !stack.dataset.init){ stack.dataset.init = '1'; unpin(); }
  if(compact || !labels.length) return;
  const feat = new Set(labels.flatMap(Lb => Lb.isos));
  const shaded = Object.entries(C).map(([iso, c]) => ({iso, feat:feat.has(iso), r:rectPx(c, k), x:c.x*k, y:c.y*k}));
  const lr = legend.getBoundingClientRect(), mr = mapbox.getBoundingClientRect();
  const keepOut = lr.width && !below ? [{x1:lr.left-mr.left-6, y1:lr.top-mr.top-6, x2:lr.right-mr.left+6, y2:lr.bottom-mr.top+6}] : [];
  labels.forEach(Lb => { Lb.ps = Lb.isos.map(iso => [C[iso].x*k, C[iso].y*k]);
    Lb.dots = Lb.ps.map(p => grow({x1:p[0], y1:p[1], x2:p[0], y2:p[1]}, 7));
    Lb.w = Lb.el.offsetWidth; Lb.h = Lb.el.offsetHeight; });
  labels.forEach(Lb => { Lb.spots = spots(Lb, W, H, k, shaded, keepOut); });
  const rnd = seeded(7); let best = null;
  for(let t=0; t<40; t++){
    const order = labels.slice();
    if(t) for(let i=order.length-1; i>0; i--){ const j = Math.floor(rnd()*(i+1)); [order[i], order[j]] = [order[j], order[i]]; }
    labels.forEach(Lb => { Lb.at = null; });
    for(let sweep=0; sweep<3; sweep++) order.forEach(Lb => {
      let pick = null, low = Infinity;
      for(const c of Lb.spots){ const v = costOf(Lb, c); if(v < low){ low = v; pick = c; } }
      Lb.at = pick; });
    const total = labels.reduce((s, Lb) => s + costOf(Lb, Lb.at), 0);
    if(!best || total < best.total) best = {total, at:labels.map(Lb => Lb.at)};
  }
  labels.forEach((Lb, i) => {
    const {b, es} = Lb.at = best.at[i];
    Lb.el.style.visibility = 'visible'; Lb.el.style.left = b.x1+'px'; Lb.el.style.top = b.y1+'px';
    Lb.lns.forEach((ln, j) => { ln.setAttribute('x1', Lb.ps[j][0]); ln.setAttribute('y1', Lb.ps[j][1]); ln.setAttribute('x2', es[j][0]); ln.setAttribute('y2', es[j][1]); });
  });
}

// ---------- a country on hover (a preview) and on click (kept open): its own default callouts
// stay lit, and a card lists its other findings and its further headlines
let pinned = null;
function countryHTML(iso, pin, inStack){
  const c = C[iso], nd = c.nd;
  const on = c.f.filter(shown), off = c.f.filter(i => !shown(i)), has = c.f.length, more = c.h;
  const label = !more.length ? '' : more[0].doc ? tr8(has ? 'Newest documents' : 'No headline figure yet · newest documents') : has ? tr8('More from {0}', CN(iso)) : '';
  return `<div class='hc-h'><b>${esc(CN(iso))}</b><span>${esc(nd ? tr8(nd > 1 ? '{0} documents' : '{0} document', nd) : tr8('no country document'))}</span>`
    + (pin ? `<button type='button' class='hc-x' aria-label='${esc(tr8('Close'))}'>×</button>` : '') + `</div>`
    + (inStack ? on.map(i => featButton(i, true)).join('') : '')             // on the map they are the lit callouts
    + off.map(i => featButton(i, true, 'hc-i')).join('')                     // its findings that are not showcased
    + (label ? `<div class='hc-k'>${esc(label)}</div>` : '')
    + more.map(h => hlButton(h, 'hc-i')).join('')
    + `<div class='hc-f'>` + (pin ? (nd ? `<button type='button' class='hc-more' data-iso='${iso}'>${esc(nd > 1 ? tr8('Show its {0} documents in the list ↓', nd) : tr8('Show its document in the list ↓'))}</button>` : '')
                                  : `<span class='hc-hint'>${esc(tr8('Click the country to keep this open'))}</span>`) + `</div>`;
}
function placeCard(iso){
  const r = svg.getBoundingClientRect(), k = r.width / VB.w, c = C[iso], rc = rectPx(c, k);
  const w = hcard.offsetWidth, h = hcard.offsetHeight, mx = (rc.x1+rc.x2)/2, my = (rc.y1+rc.y2)/2;
  const hx = (rc.x2-rc.x1)/2, hy = (rc.y2-rc.y1)/2, [dx, dy] = c.dir;
  // clear of the country and of its own callouts: its preferred side first, then the others, then further out
  const avoid = [rc, ...labels.filter(Lb => Lb.at && Lb.isos.includes(iso)).map(Lb => Lb.at.b)];
  let best = null;
  for(const far of [0, 90, 190]){
    for(const [vx, vy] of [[dx,dy], [-dx,dy], [dx,-dy], [-dx,-dy], [1,0], [-1,0], [0,1], [0,-1]]){
      const dl = Math.hypot(vx, vy) || 1, ux = vx/dl, uy = vy/dl;
      const reach = Math.abs(ux)*hx + Math.abs(uy)*hy + 12 + far + Math.abs(ux)*w/2 + Math.abs(uy)*h/2;
      const cx = Math.max(6+w/2, Math.min(r.width-6-w/2, mx + ux*reach)), cy = Math.max(6+h/2, Math.min(r.height-6-h/2, my + uy*reach));
      const b = {x1:cx-w/2, y1:cy-h/2, x2:cx+w/2, y2:cy+h/2}, over = avoid.reduce((s, a) => s + inter(b, a), 0);
      if(!best || over < best.over) best = {cx, cy, over};
      if(!over) break;
    }
    if(!best.over) break;
  }
  hcard.style.left = (best.cx-w/2)+'px'; hcard.style.top = (best.cy-h/2)+'px';
}
function mark(iso){ mapbox.querySelectorAll('.cty.sel').forEach(e => e.classList.remove('sel'));   // the map and a phone's panels
  if(iso) mapbox.querySelectorAll(`.cty[data-iso='${iso}']`).forEach(p => p.classList.add('sel')); }
function lit(iso){ labels.forEach(Lb => { const on = !!iso && Lb.isos.includes(iso);
  Lb.el.classList.toggle('keep', on); Lb.lns.forEach(ln => ln.classList.toggle('keep', on)); }); }
function showCountry(iso, pin){
  if(!C[iso]) return;
  if(compact){ if(!pin) return;
    stack.innerHTML = countryHTML(iso, true, true) + `<div class='hc-f'><button type='button' class='hc-more' data-back='1'>${esc(tr8('← The headline findings'))}</button></div>`;
    mark(iso); return; }
  hcard.innerHTML = countryHTML(iso, pin, false); hcard.classList.toggle('pinned', !!pin); hcard.hidden = false;
  mapbox.classList.add('hovering'); mapbox.classList.toggle('pin', !!pin); mark(iso); lit(iso); placeCard(iso);
}
function hideCountry(){ hcard.hidden = true; hcard.classList.remove('pinned'); mapbox.classList.remove('hovering', 'pin'); mark(null); lit(null); }
// under a narrow map: the showcased findings, then the others (there is no hover there)
function unpin(){ pinned = null; hideCountry();
  const rest = F.map((f, i) => shown(i) ? '' : featButton(i, true)).join('');
  stack.innerHTML = F.map((f, i) => shown(i) ? featButton(i, true) : '').join('')
    + (rest ? `<div class='hc-k'>${esc(tr8('Also on the map'))}</div>` + rest : ''); }
const isoOf = t => (t && t.dataset && t.dataset.iso && C[t.dataset.iso] && (t.classList.contains('on') || t.classList.contains('ldot'))) ? t.dataset.iso : null;
svg.addEventListener('mouseover', e => { const iso = isoOf(e.target); if(iso && !pinned) showCountry(iso, false); });
svg.addEventListener('mouseout', e => { if(!pinned && isoOf(e.target) && !isoOf(e.relatedTarget)) hideCountry(); });
function tap(e){ const iso = isoOf(e.target); closeMapPanel(false);
  if(iso && iso !== pinned){ pinned = iso; showCountry(iso, true); if(compact) reveal(stack); } else unpin(); }
// narrow: the country's card is under the map, often below the screen; bring its top up, with
// the end of the map still above it (scroll-margin-top)
function reveal(el){ if(el.getBoundingClientRect().top > innerHeight * .7) el.scrollIntoView({behavior:'smooth', block:'start'}); }
svg.addEventListener('click', tap); ov.addEventListener('click', tap);
// a finding opens its source in the panel over the map; the pinned card can also filter the list
function onHeadlineClick(e){
  const b = e.target.closest('button'); if(!b) return;
  if(b.dataset.f) openFinding(+b.dataset.f, b);
  else if(b.dataset.doc){ const d = BYID.get(+b.dataset.doc); if(d) openOnMap(docHTML(d, {b: b.dataset.b}), b); }
  else if(b.dataset.iso) filterTo(b.dataset.iso);
  else unpin();
}
[lpane, hcard, stack].forEach(el => el.addEventListener('click', onHeadlineClick));

// ---------- the repository: filter by country and hazard, sort by year, a row opens the panel
const fC = $('f-c'), fH = $('f-h'), rows = $('lrows'), repo = $('lrepo'), lbody = $('lbody'),
      mpanel = $('mpanel'), tpanel = $('tpanel');
// sorted by publication date, newest first, unless a column header says otherwise: country or
// hazard A to Z (a second click reverses), the newest first within each
const state = {key:'date', desc:true, sel:null};
const loc = () => aaLang();
const cmpTxt = (a, b) => a.localeCompare(b, loc(), {sensitivity:'base'});
const byDate = (a, b) => (a.y == null) - (b.y == null) || pubKey(b) - pubKey(a) || cmpTxt(a.t, b.t);
// a document's country and hazard as listed (in the page's language); Global and no hazard go last
const cKey = d => d.cn.length ? d.cn.map(n => tr8(n)).sort(cmpTxt).join(', ') : null;
const hKey = d => d.hz ? tr8(LD.hazard[d.hz] || LD.hazard.other) : null;
function sortBy(key, a, b){
  if(key === 'date') return state.desc ? byDate(a, b)
    : (a.y == null) - (b.y == null) || pubKey(a) - pubKey(b) || cmpTxt(a.t, b.t);
  const f = key === 'country' ? cKey : hKey, x = f(a), z = f(b);
  return (x == null) - (z == null) || (x == null ? 0 : state.desc ? cmpTxt(z, x) : cmpTxt(x, z)) || byDate(a, b);
}
function matches(d){
  const c = fC.value, h = fH.value;
  if(c === '_global' ? d.iso.length : c && !d.iso.includes(c)) return false;
  if(h === '_none' ? d.hz : h && d.hz !== h) return false;
  return true;
}
// fresh: a new filter or sort — on a wide screen the first document listed opens, next to the top
// of the list (a document kept from before could be far down the reordered list)
function renderTable(fresh){
  if(fresh === true && wideList()) closeListPanel(false);
  const list = DOCS.filter(matches).sort((a, b) => sortBy(state.key, a, b));
  rows.innerHTML = list.map(d => `<tr data-id='${d.id}' tabindex='0'>`
    + `<td class='lt'><span class='lt-t'>${esc(d.t)}</span>${d.pub ? `<span class='lt-p'>${esc(d.pub)}</span>` : ''}</td>`
    + `<td>${d.cn.length ? esc(cKey(d)) : esc(tr8('Global'))}</td><td>${d.hz ? esc(tr8(LD.hazard[d.hz] || LD.hazard.other)) : '—'}</td>`
    + `<td class='yr'>${d.y == null ? '—' : esc(pubDate(d))}</td>`
    + `<td class='lk'>${d.u ? `<a href='${esc(d.u)}' target='_blank' rel='noopener'>${esc(tr8('open ↗'))}</a>` : `<a class='lask' href='${askHref(d)}'>${esc(tr8('contact OCHA'))}</a>`}</td></tr>`).join('')
    || `<tr><td colspan='5' class='lnone'>${esc(tr8('No document matches these filters.'))}</td></tr>`;
  const filtered = !!(fC.value || fH.value);
  $('lcount').textContent = filtered ? tr8('{0} of {1} documents', list.length, DOCS.length) : tr8('{0} documents', DOCS.length);
  $('lclear').hidden = !filtered;
  document.querySelectorAll('#lrepo .lsort').forEach(b => { const on = b.dataset.k === state.key;
    // ▼ descending (newest first, Z to A), ▲ ascending (oldest first, A to Z)
    const ar = b.querySelector('.larrow'); ar.textContent = on ? (state.desc ? '▼' : '▲') : '↕'; ar.classList.toggle('off', !on);
    b.closest('th').setAttribute('aria-sort', !on ? 'none' : state.desc ? 'descending' : 'ascending'); });
  hidePeek();
  markRow(); placeListPanel(); keepOpen();
}
function markRow(){ rows.querySelectorAll('tr.sel').forEach(tr => tr.classList.remove('sel'));
  const tr = state.sel == null ? null : rows.querySelector(`tr[data-id='${state.sel}']`); if(tr) tr.classList.add('sel'); }
function filterTo(iso){ fC.value = iso; fH.value = ''; renderTable(true); repo.scrollIntoView({behavior:'smooth', block:'start'}); }
fC.addEventListener('change', () => renderTable(true)); fH.addEventListener('change', () => renderTable(true));
$('lclear').addEventListener('click', () => { fC.value = ''; fH.value = ''; renderTable(true); });
document.querySelectorAll('#lrepo .lsort').forEach(b => b.addEventListener('click', () => {
  const k = b.dataset.k;
  if(state.key === k) state.desc = !state.desc;
  else { state.key = k; state.desc = k === 'date'; }        // a new column starts newest first / A to Z
  renderTable(true); }));
rows.addEventListener('click', e => { if(e.target.closest('a')) return; const tr = e.target.closest('tr[data-id]'); if(tr) openInList(+tr.dataset.id); });
// hovering anywhere on a row (not only its link) previews the document; a click opens it in full
const peek = $('tpeek'), canHover = matchMedia('(hover: hover) and (pointer: fine)');
// a document's key results: its headline findings, then its further headlines, then its key
// statistic, clause by clause — the panel's own facts, at most three, each kept short
function keyResults(d){
  const out = [];
  // a headline finding brings its figure and claim, then its secondary figures (its chips)
  d.ff.forEach(i => { const f = F[i]; out.push(`<b>${esc(tr8(f.b))}</b> ${esc(trim(tr8(f.t), 160))}`);
    f.ch.forEach(([v, l]) => out.push(`<b>${esc(tr8(v))}</b> ${esc(tr8(l))}`)); });
  d.hl.forEach(h => out.push(`<b>${esc(tr8(h.b))}.</b> ${esc(trim(tr8(h.t), 160))}`));
  if(d.ks) d.ks.split(/;\s+/).forEach(x => { x = x.trim().replace(/\.$/, ''); if(!x) return;
    x = trim(x.charAt(0).toUpperCase() + x.slice(1), 170); out.push(esc(x) + (x.endsWith('…') ? '' : '.')); });
  return out.slice(0, 3);
}
let peekId = null, peekT = null;
const trim = (s, n) => s.length > n ? s.slice(0, s.lastIndexOf(' ', n) > n * .6 ? s.lastIndexOf(' ', n) : n).replace(/[,;:.\s]+$/, '') + '…' : s;
function peekHTML(d){
  const fact = d.ff.length ? (() => { const f = F[d.ff[0]]; return `${tr8(f.b)} ${tr8(f.t)}`; })()
    : d.hl.length ? `${tr8(d.hl[0].b)}. ${tr8(d.hl[0].t)}` : d.ks || d.s || '';
  return `<div class='sd-k'>${esc(tr8(d.ty))}${d.y ? ' · ' + esc(pubDate(d)) : ''}</div><h3>${esc(d.t)}</h3>`
    + (d.pub ? `<div class='sd-pub'>${esc(d.pub)}</div>` : '')
    + tagsHTML([...(d.cn.length ? d.cn : ['Global']), ...(d.hz ? [LD.hazard[d.hz] || LD.hazard.other] : [])].map(x => tr8(x)))
    + (d.lr ? (kr => kr.length ? `<h4>${esc(tr8('Key results'))}</h4><ul class='tp-kr'>${kr.map(x => `<li>${x}</li>`).join('')}</ul>`
                                         : `<h4>${esc(tr8('Key results'))}</h4><p class='tp-none'>${esc(tr8('No key results recorded yet.'))}</p>`)(keyResults(d))
       : fact ? `<p>${esc(trim(fact, 260))}</p>` : '')
    + `<div class='tp-more'>${esc(tr8('Click the row for the full details'))}</div>`;
}
function hidePeek(){ clearTimeout(peekT); peekId = null; peek.hidden = true; }
function showPeek(tr){
  const id = +tr.dataset.id, d = BYID.get(id);
  if(!d || !tpanel.hidden) { hidePeek(); return; }   // a document is open in full: click another row to switch
  peekId = id; peek.innerHTML = peekHTML(d); peek.hidden = false;
  // under the row, from the start of the Country column (the title stays readable); above it
  // when the window would cut it off below and has the room above. Placed against the whole
  // list section, not the list's own box (which scrolls sideways and so clips what leaves it)
  const box = repo.getBoundingClientRect(), r = tr.getBoundingClientRect(), c = tr.cells[1].getBoundingClientRect();
  const h = peek.offsetHeight, below = r.bottom + h + 8 < innerHeight || r.top - h - 8 < 0;
  peek.style.top = ((below ? r.bottom + 4 : r.top - h - 4) - box.top) + 'px';
  peek.style.left = Math.max(8, Math.min(c.left - box.left, repo.clientWidth - peek.offsetWidth - 8)) + 'px';
}
rows.addEventListener('mouseover', e => {
  if(!canHover.matches) return;
  const tr = e.target.closest('tr[data-id]');
  if(!tr){ hidePeek(); return; }
  if(+tr.dataset.id === peekId) return;
  clearTimeout(peekT); peekT = setTimeout(() => showPeek(tr), peek.hidden ? 220 : 60);   // a short pause: no flicker while the pointer crosses the list
});
rows.addEventListener('mouseleave', hidePeek);
rows.addEventListener('click', hidePeek);
rows.addEventListener('keydown', e => { if(e.key !== 'Enter' && e.key !== ' ') return; const tr = e.target.closest('tr[data-id]');
  if(tr && e.target === tr){ e.preventDefault(); openInList(+tr.dataset.id); } });

// ---------- the detail panel: a document (link, findings, key facts, summary), or a finding
// whose source is not in the repository. It opens INSIDE the page, where it was asked for:
// over the map (a finding or a headline clicked there), or beside its row in the list. Nothing
// is fixed to the window, and widths are read off the page's own boxes, never off the window:
// the page is meant to be embedded in a larger one. One panel is open at a time.
// a finding in full, as the mock-up gives it; `cite` when the panel is not its document's
function findingHTML(f, lead, cite){
  const p = P(f.p);
  return `<div class='fd${lead ? ' lead' : ''}' style='--pc:${p.c};--pi:${p.ink}'>`
    + `<div class='fd-top'><span class='fd-badge'>${esc(tr8(f.g))}</span><span class='fd-prem'>${esc(PL(f.p))}</span></div>`
    + `<div class='fd-where'>${esc(tr8(f.w))}</div><div class='fd-big'>${esc(tr8(f.b))}</div><p class='fd-claim'>${esc(tr8(f.t))}</p>`
    + (f.ch.length ? `<div class='fd-chips'>${f.ch.map(([v, l]) => `<span class='fd-chip'><b>${esc(tr8(v))}</b>${esc(tr8(l))}</span>`).join('')}</div>` : '')
    + (f.vs ? `<p class='fd-vs'><b>${esc(tr8('Compared with:'))}</b> ${esc(tr8(f.vs))}</p>` : '')
    + (f.cav ? `<p class='fd-cav'>${esc(tr8(f.cav))}</p>` : '')
    + (cite ? `<p class='fd-cite'>${esc(f.cite)}</p>` : '') + `</div>`;
}
// lead: what the panel was opened from, shown first — {f: a finding} or {b: a headline's figure}
function facts(d, lead){
  const out = [...d.hl].sort((a, b) => (b.b === lead.b) - (a.b === lead.b))
    .map(h => `<li${h.b === lead.b ? " class='lead'" : ''}><i>${esc(h.n.map(n => tr8(n)).join(', '))}</i><b>${esc(tr8(h.b))}.</b> ${esc(tr8(h.t))}</li>`);
  // the document's key statistic, one fact per clause
  if(d.ks) d.ks.split(/;\s+/).forEach(s => { s = s.trim().replace(/\.$/, ''); if(s) out.push(`<li>${esc(s.charAt(0).toUpperCase() + s.slice(1))}.</li>`); });
  return out.join('');
}
// a document with no public link (none recorded, or the page it was on is gone): the reader
// asks OCHA for it (D259; owner, 2026-11-30: "just say contact OCHA for the document")
const ASK = 'ocha-datascience@un.org';
const askHref = d => esc('mailto:' + ASK + '?subject=' + encodeURIComponent('Learning document: ' + d.t));
const tagsHTML = tags => `<div class='sd-tags'>${tags.map(t => `<span class='sd-tag'>${esc(t)}</span>`).join('')}</div>`;
function docHTML(d, lead){
  const ff = [...d.ff].sort((a, b) => (b === lead.f) - (a === lead.f)), f = facts(d, lead);
  return `<div class='sd-k'>${esc(tr8(d.ty))}${d.y ? ' · ' + esc(pubDate(d)) : ''}</div><h3>${esc(d.t)}</h3>`
    + (d.pub ? `<div class='sd-pub'>${esc(d.pub)}</div>` : '')
    + tagsHTML([...(d.cn.length ? d.cn : ['Global']), ...(d.hz ? [LD.hazard[d.hz] || LD.hazard.other] : [])].map(x => tr8(x)))
    + (d.u ? `<a class='sd-open' href='${esc(d.u)}' target='_blank' rel='noopener'>${esc(tr8('Open the document ↗'))}</a>` : `<div class='sd-nolink'>${esc(tr8('Contact OCHA for the document:'))} <a href='${askHref(d)}'>${ASK}</a></div>`)
    + (ff.length ? `<h4>${esc(tr8(ff.length > 1 ? 'Headline findings' : 'Headline finding'))}</h4>${ff.map(i => findingHTML(F[i], ff.length>1 && i === lead.f, false)).join('')}` : '')
    + (f ? `<h4>${esc(tr8('Key facts'))}</h4><ul class='sd-facts'>${f}</ul>` : '')
    + (d.s ? `<h4>${esc(tr8('Summary'))}</h4><p>${esc(d.s)}</p>` : '')
    + (d.pr.length ? `<h4>${esc(tr8('Evidence on'))}</h4>${tagsHTML(d.pr.map(p => PL(p)))}` : '')
    // each framework opens on the Map (D259); one the open Map does not carry arrives with its
    // link blanked ('#', build_site.learning_map_links): plain text then
    + (d.fw.length ? `<h4>${esc(tr8('Framework on the map'))}</h4><div class='sd-fw'>${d.fw.map(([href, label]) => href && href !== '#' ? `<a href='${esc(href)}'>${esc(tr8(label))} →</a>` : `<span>${esc(tr8(label))}</span>`).join('')}</div>` : '');
}
function sourceHTML(f){
  return `<div class='sd-k'>${esc(tr8('Source not in the list below'))}</div><h3>${esc(f.cite)}</h3>`
    + tagsHTML(f.isos.map(CN))
    + (f.u ? `<a class='sd-open' href='${esc(f.u)}' target='_blank' rel='noopener'>${esc(tr8('Open the source ↗'))}</a>` : '')
    + `<h4>${esc(tr8('Headline finding'))}</h4>${findingHTML(f, false, false)}`;
}
const closeBtn = () => `<button type='button' class='sd-x' aria-label='${esc(tr8('Close'))}'>×</button>`;
// what a panel was opened from gets the focus back when it closes: the element itself, or (the
// list and the cards are re-rendered by sorting, filtering and pinning) the one now in its place
// (one per panel: both can be open on a wide screen, D247)
const OPENER = {map: {el: null, key: null}, list: {el: null, key: null}};
function refocus(which, yes){
  const o = OPENER[which];
  const el = o.el && document.contains(o.el) && o.el.offsetParent ? o.el
    : o.key ? [...document.querySelectorAll(o.key)].find(e => e.offsetParent) : null;
  if(yes && el) el.focus({preventScroll:true});
  o.el = o.key = null;
}
function closeMapPanel(back){ if(mpanel.hidden) return false; mpanel.hidden = true; mpanel.innerHTML = ''; refocus('map', back); return true; }
function dropSpacer(){ rows.querySelectorAll('tr.lspacer').forEach(tr => tr.remove()); }
function closeListPanel(back){
  if(tpanel.hidden) return false;
  tpanel.hidden = true; tpanel.innerHTML = ''; lbody.classList.remove('open'); lbody.style.minHeight = ''; dropSpacer();
  state.sel = null; markRow(); refocus('list', back); return true;
}
// over the map, on the side away from what was clicked, so that the card it came from stays in view
function openOnMap(html, from){
  if(!wideList()) closeListPanel(false);
  closeMapPanel(false);
  OPENER.map.el = from || null;
  OPENER.map.key = !from ? null : from.dataset.f != null ? `.hl[data-f='${+from.dataset.f}']` : from.dataset.doc ? `.hl[data-doc='${+from.dataset.doc}']` : null;
  const m = mapbox.getBoundingClientRect(), r = from ? from.getBoundingClientRect() : null;
  mpanel.classList.toggle('left', !!r && (r.left + r.right) / 2 > (m.left + m.right) / 2);
  mpanel.innerHTML = closeBtn() + html; mpanel.hidden = false; mpanel.scrollTop = 0;
  mpanel.focus({preventScroll:true});
  if(compact) mpanel.scrollIntoView({behavior:'smooth', block:'nearest'});      // it sits under the cards there
}
function openFinding(i, from){
  const f = F[i], d = f.d != null ? BYID.get(f.d) : null;
  openOnMap(d ? docHTML(d, {f:i}) : sourceHTML(f), from);
}
// in the list, beside the row it belongs to; where the list is too narrow for both, under the row,
// with the rows below moved down to make room
function openInList(id, quiet){
  const d = BYID.get(id); if(!d) return;
  hidePeek(); if(!quiet) closeMapPanel(false); closeListPanel(false);
  if(!quiet){ OPENER.list.key = `#lrows tr[data-id='${id}']`; OPENER.list.el = document.querySelector(OPENER.list.key); }
  state.sel = id; tpanel.innerHTML = closeBtn() + docHTML(d, {});
  tpanel.hidden = false; lbody.classList.add('open');
  markRow(); placeListPanel(); if(!quiet) tpanel.focus({preventScroll:true});
}
// narrow: the list cannot keep ~450 px beside the 400 px panel (a tablet in portrait is narrow)
function syncNarrow(){ lbody.classList.toggle('narrow', lbody.clientWidth < 860); }
function placeListPanel(){
  if(tpanel.hidden) return;
  const tr = rows.querySelector(`tr[data-id='${state.sel}']`);
  if(!tr){ closeListPanel(false); return; }                     // its row is no longer listed
  syncNarrow(); lbody.style.minHeight = ''; dropSpacer();
  const narrow = lbody.classList.contains('narrow');
  if(narrow){                                                   // an empty row of the panel's height, under its row
    const sp = document.createElement('tr'); sp.className = 'lspacer';
    sp.innerHTML = `<td colspan='5' style='height:${tpanel.offsetHeight + 12}px'></td>`; tr.after(sp);
  }
  const box = lbody.getBoundingClientRect(), row = tr.getBoundingClientRect();
  const top = (narrow ? row.bottom + 6 : row.top) - box.top;
  // always level with its row; the list grows when the panel runs past its end
  tpanel.style.top = top + 'px'; lbody.style.minHeight = (top + tpanel.offsetHeight) + 'px';
  tpanel.style.setProperty('--nt', Math.max(6, Math.round(row.height / 2 - 9)) + 'px');   // the notch, at the row's middle
}
// a wide screen: a document is always open beside the list, the first one listed until another is
// chosen (D247; owner, 2026-11-18: "can we always have a document open on the right, starting
// with the first document by default? then the table doesn't keep changing size"). A phone keeps
// the panel under its row, opened by a click and closed by its ×
const wideList = () => !lbody.classList.contains('narrow');
function keepOpen(){
  if(!wideList()) return;
  const sel = state.sel != null && rows.querySelector(`tr[data-id='${state.sel}']`);
  if(sel && !tpanel.hidden) return;
  const tr = sel || rows.querySelector('tr[data-id]');      // the one chosen (a language switch keeps it), else the first
  if(tr) openInList(+tr.dataset.id, true);
}
mpanel.addEventListener('click', e => { if(e.target.closest('.sd-x')) closeMapPanel(true); });
tpanel.addEventListener('click', e => { if(e.target.closest('.sd-x')) closeListPanel(true); });
document.addEventListener('keydown', e => { if(e.key !== 'Escape') return;
  if(closeMapPanel(true)) return;
  if(!wideList()){ if(closeListPanel(true)) return; }
  else if(tpanel.contains(document.activeElement)){          // the panel stays open: back to its row
    const tr = rows.querySelector(`tr[data-id='${state.sel}']`);
    if(tr){ tr.focus({preventScroll:true}); tr.scrollIntoView({block:'nearest'}); return; } }
  if(pinned) unpin(); });

// relayout whenever the map's rendered size changes: the callouts are positioned in CSS px
// (a hidden tab gets no resize observations, hence the two extra listeners)
// (the box's width, not the map's: on a phone the map is hidden behind its two panels)
let rto = null, laidW = 0;
const boxW = () => mapbox.getBoundingClientRect().width;
function relayout(){ clearTimeout(rto); rto = setTimeout(() => {
  const w = boxW(); syncNarrow(); placeListPanel(); keepOpen();
  if(Math.abs(w - laidW) < 1) return;
  laidW = w; runLayout(); if(pinned && !compact) placeCard(pinned); }, 120); }
new ResizeObserver(relayout).observe(mapbox);
window.addEventListener('resize', relayout);
document.addEventListener('visibilitychange', relayout);
buildCallouts(); syncNarrow(); renderTable(); runLayout(); laidW = boxW();
// a language switch: the callouts are rebuilt and laid out again (their widths change), the
// cards, the list and its count are written again; an open panel closes
document.addEventListener('aalang', () => {
  labels.forEach(Lb => { Lb.el.remove(); Lb.lns.forEach(ln => ln.remove()); }); labels.length = 0;
  const keep = wideList() && !tpanel.hidden ? state.sel : null;
  buildCallouts(); closeMapPanel(false); closeListPanel(false);
  const pin = pinned; unpin();
  if(keep != null) state.sel = keep;          // renderTable opens it again (keepOpen), in the new language
  renderTable(); runLayout(); laidW = boxW();
  if(pin && C[pin]){ pinned = pin; showCountry(pin, true); }
});
"""
