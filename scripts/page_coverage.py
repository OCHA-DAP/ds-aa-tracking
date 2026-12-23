"""The Coverage page (coverage.html, D274): where the current frameworks work, on a zoomable
equal-area map, over the people in need, people targeted and severity of the humanitarian needs
and response plans of the same year. DEVELOPMENT SITE ONLY: build_site.DEV_ONLY keeps the page,
its heading and any mention of it off the open site.

What it draws, per year since landing.YEAR_FIRST and for the year ahead:
- frameworks: status, money pre-arranged and money released by fund, people covered, people
  targeted and reached by its activations — the Map's own records (landing.assemble) under the
  Map's own year rules (status_at). Non-framework allocations are left out. The year ahead shows
  the frameworks as they stand today.
- needs plans: area figures since 2024 (scripts/export_hnrp.py: a nightly extract on the private
  blob), national figures since 2020.

THE PLANS' AREA FIGURES STAY INSIDE THE PAGE. They go into the page's own data (the page is locked with
the development site's password), never into a file beside it, never into the build's output: the
messages below name countries and counts of areas, no figure. The geometry files (cov-*.json) are
served as they are and carry boundaries and names only.

A framework area and a plan area need not be the same unit, or from the same boundary set, so the
two are compared by overlap: a plan area counts as covered when frameworks' areas take up at least
FULL of it, partly covered from PART.
"""

import json
import re
from pathlib import Path

import landing as L
import pandas as pd

ROOT = Path(__file__).parents[1]
SRC = ROOT / "site_src"
NEW_DIR = ROOT / "data" / "cod_new"
FULL, PART = 0.9, 0.1
YEAR_AHEAD = L.TODAY.year + 1
# national figures of the plans the mirror holds without them (public: GHO launch workbook, HDX)
GHO_FILL = ROOT / "reference" / "gho_plan_people.csv"
REGION = {"IRQ": "MENA", "LBY": "MENA", "PAK": "Asia", "CAF": "West & Central Africa", "CMR": "West & Central Africa", "PSE": "MENA", "UKR": "Europe"}
OLD, NEW = "", "n"                 # boundary set: the site's usual one, the newer official one
TAIL = re.compile(r"^[A-Z]{2,3}(?=\d)")


def tail(pc):
    """A place code without its country prefix (NER001 / NE001 are the same place)."""
    return TAIL.sub("", str(pc).upper().replace(" ", ""))


def _name(x):
    return L._strip_desc(L._norm(str(x or "")))


def _polys(g):
    import shapely
    if not g.is_valid:
        g = shapely.make_valid(g)
    ps = [p for p in shapely.get_parts(shapely.get_parts(g)) if p.geom_type == "Polygon"]
    return shapely.MultiPolygon(ps)


def zone_south(x):
    """17 for "south-of-17N-zone": a framework area recorded as a latitude (Niger drought)."""
    m = [re.fullmatch(r"south-of-(\d+)N-zone", str(r)) for r in x or []]
    return next((int(k[1]) for k in m if k), None)


class Layers:
    """Every boundary layer the page uses: key (iso, '2') or (iso, '2n') -> frame pc, nm, up, geometry."""

    def __init__(self):
        self.g = {}

    def get(self, iso, key):
        if (iso, key) in self.g:
            return self.g[iso, key]
        if key[0] == "z":                           # 'z17': the country south of 17 degrees north
            import shapely
            land = shapely.union_all(list(self.get(iso, "1")["geometry"]))
            g = _polys(shapely.intersection(land, shapely.box(-180, -90, 180, int(key[1:]))))
            out = pd.DataFrame({"pc": [key], "nm": [f"the zone south of {key[1:]}°N"], "up": [""], "geometry": [g]})
            self.g[iso, key] = out
            return out
        lv, out = int(key[0]), None
        if key.endswith(NEW):
            out = self._new(iso, lv)
        else:
            g = L.load_codab(iso, lv)
            if g is not False and g is not None and len(g):
                n = next((c for c in (f"adm{lv}_name", f"adm{lv}_name1", f"adm{lv}_name2") if g[c].notna().any()), None)
                if n is None:                       # the country has no such level
                    self.g[iso, key] = None
                    return None
                up = f"adm{lv - 1}_name" if lv > 1 else None
                out = pd.DataFrame({"pc": g[f"adm{lv}_src"].astype(str).values, "nm": g[n].fillna("").astype(str).values,
                                    "up": g[up].fillna("").astype(str).values if up else "", "geometry": g.geometry.values})
                out["alt"] = [[_name(x) for x in r if isinstance(x, str)] for r in
                              g[[f"adm{lv}_name", f"adm{lv}_name1", f"adm{lv}_name2"]].itertuples(index=False)]
        if out is not None:
            out = out.reset_index(drop=True)
            out["geometry"] = [_polys(x) for x in out["geometry"]]
            if "alt" not in out:
                out["alt"] = [[_name(x)] for x in out["nm"]]
        self.g[iso, key] = out
        return out

    @staticmethod
    def _new(iso, lv):
        import fetch_cod_areas as F
        import geopandas as gpd
        if (iso, lv) not in F.LAYERS:
            return None
        f = NEW_DIR / f"{iso}_adm{lv}.parquet"
        if not f.exists():
            import ocha_stratus as stratus
            NEW_DIR.mkdir(parents=True, exist_ok=True)
            try:
                f.write_bytes(stratus.load_blob_data(f"{F.PREFIX}/{f.name}", stage="dev", container_name="projects"))
            except Exception as ex:  # noqa: BLE001 — the usual boundaries then serve, and the build says so
                print(f"::warning::coverage page: no newer boundaries for {iso} ({type(ex).__name__})")
                return None
        return pd.DataFrame(gpd.read_parquet(f))


def place(rows, layer):
    """Row number of each area in a layer: by code, else by a name found once (within the parent
    where the name repeats). None where there is no such place."""
    by = {tail(p): i for i, p in enumerate(layer["pc"])}
    names = {}
    for i, alt in enumerate(layer["alt"]):
        for a in set(alt):
            names.setdefault(a, []).append(i)
    ups = [_name(u) for u in layer["up"]]
    out, used = [], set()
    for r in rows.itertuples():
        i = by.get(tail(r.pc))
        out.append(i)
        if i is not None:
            used.add(i)
    for k, r in enumerate(rows.itertuples()):
        if out[k] is None:
            c = [i for i in names.get(_name(r.nm), []) if i not in used]
            if len(c) > 1:
                c = [i for i in c if ups[i] == _name(r.up)]
            if len(c) == 1:
                out[k] = c[0]
                used.add(c[0])
    return out


def _r(v):
    return None if v is None or pd.isna(v) else int(round(float(v)))


def area_years(areas, layers):
    """{year: {iso: {...}}}: the figures by position in the layer drawn that year."""
    out, lost = {}, []
    for (y, iso, lv), g in areas.groupby(["y", "iso", "lv"]):
        best = None
        for suffix in (OLD, NEW):
            lay = layers.get(iso, f"{int(lv)}{suffix}")
            if lay is None:
                continue
            at = place(g, lay)
            miss = [i is None for i in at]
            w = float(g["pin"].fillna(0)[miss].sum()) + 1e-6 * sum(miss)
            if best is None or w < best[0]:
                best = (w, f"{int(lv)}{suffix}", at, sum(miss))
        if best is None:
            lost.append(f"{iso} {y}: no boundaries at level {int(lv)}")
            continue
        _, key, at, n = best
        rec = {"L": key, "i": [], "p": [], "t": [], "q": [], "r": [], "s": [], "un": [],
               "pre": bool(g["prelim"].any()), "note": next(iter(g["note"].dropna()), None) if "note" in g else None}
        for i, x in zip(at, g.itertuples()):
            v = [_r(x.pin), _r(x.tgt), _r(x.pri), _r(x.rch), _r(x.sev)]
            if i is None:
                rec["un"].append([str(x.nm or x.pc), *v])
            elif i in rec["i"]:         # two rows on one shape (a pocket written as its own area)
                j = rec["i"].index(i)
                for k, a in zip("ptqr", v):
                    if a is not None:
                        rec[k][j] = (rec[k][j] or 0) + a
                rec["s"][j] = max([s for s in (rec["s"][j], v[4]) if s is not None], default=None)
            else:
                rec["i"].append(i)
                for k, a in zip("ptqrs", v):
                    rec[k].append(a)
        for k in "ptqrs":
            if all(a is None for a in rec[k]):
                rec[k] = None
        out.setdefault(int(y), {})[iso] = rec
        if n and not rec["note"]:
            lost.append(f"{iso} {y}: {n} of {len(g)}")
    if lost:
        print("  coverage: plan areas with no boundary (listed on the page, counted in the totals): " + "; ".join(lost))
    return out


def frameworks(countries):
    """The Map's frameworks year by year, and the distinct sets of areas they cover."""
    fws, scopes, seen = [], [], {}
    years = list(range(L.YEAR_FIRST, YEAR_AHEAD + 1))
    now = L.TODAY.year

    def scope_id(iso, v):
        s = v.get("scope") or {}
        z = zone_south(v.get("scope_raw"))
        if z:                       # the Map draws the whole country here; this page draws the zone
            s = {"zone": f"z{z}"}
        key = json.dumps([iso, s.get("zone"), s.get("pcodes"), bool(s.get("national")), bool(s.get("approx"))])
        if key not in seen:
            seen[key] = len(scopes)
            scopes.append({"iso": iso, "zone": s.get("zone"), "pc": s.get("pcodes") or [], "nat": bool(s.get("national")),
                           "apx": bool(s.get("approx")), "inh": s.get("inherited_from"),
                           "miss": s.get("unmatched") or []})
        return seen[key]

    d10 = lambda x: str(x or "")[:10]   # noqa: E731
    for iso, cd in countries.items():
        for f in cd["fws"]:
            vers = [v for v in f["versions"] if v["status"] != "retired"]
            H = f.get("hist") or {}
            acts = [a for a in f["activations"] if a["type"] == "framework_aa"]
            ys = {}
            for y in years:
                D = f"{y}-12-31"
                mine = [a for a in acts if str(a["date"])[:4] == str(y)]
                if y >= now:
                    st = f["disp"] if "framework" in f["layers"] else None
                    ver = next((v for v in vers if v["v"] == f["current"]), vers[-1] if vers else None)
                    pp = f.get("pre_parts") or {}
                    pre = {k: pp[k] for k in ("cerf", "cbpf", "rhpf", "all") if pp.get(k)}
                    if not pre and f.get("pre_now"):
                        pre = {"all": f["pre_now"]}
                    cov = f.get("covered")
                else:
                    st = L.status_at(vers, H, D)
                    since = lambda v: min([d10(x) for x in (v.get("valid_from"), v.get("dev_since")) if x] or ["9999"])  # noqa: E731
                    dated = [v for v in vers if since(v) <= D]
                    end = [v for v in dated if v["status"] == "endorsed" and v.get("valid_from") and d10(v["valid_from"]) <= D]
                    ver = (end if st == "active" and end else dated or [None])[-1]
                    p = (H.get("pre") or {}).get(str(y))
                    pre = {k: u for k, u in (p[3] if p else {}).items() if u}
                    cv = [c for c in H.get("cov") or [] if c[0] <= D]
                    cov = cv[-1][1] if cv else None
                if st not in ("active", "updating", "development") and not mine:
                    continue
                rows = []
                for a in mine:
                    for x in a["funding"]:
                        rows.append([str(a["date"])[:10], a.get("window") or "", x.get("fs") or "all", x.get("usd") or 0,
                                     None if x.get("shared") else _r(x.get("planned")),
                                     None if x.get("shared") else _r(x.get("reached")), 1 if x.get("prov") else 0])
                    if not a["funding"]:
                        rows.append([str(a["date"])[:10], a.get("window") or "", "all", 0, None, None, 0])
                ys[y] = {"st": st or "retired", "v": ver["v"] if ver else None,
                         "vu": d10(ver.get("valid_until")) if ver else "",
                         "sc": scope_id(iso, ver) if ver else None, "pre": pre, "cov": _r(cov), "acts": rows}
            if ys:
                fws.append({"iso": iso, "hz": f["hazard"], "hl": f["hz_label"], "page": f["page"] if f.get("page") else None, "y": ys})
    return fws, scopes


def scope_units(scopes, layers):
    """Turn each set of place codes into positions in the boundary layers."""
    for s in scopes:
        z = s.pop("zone")
        s["u"] = [[z, 0]] if z else []
        look = {}
        for lv in "123":
            if all(p in look for p in s["pc"]):
                break                               # a level is read only when a code is still missing
            lay = layers.get(s["iso"], lv)
            if lay is not None:
                for i, p in enumerate(lay["pc"]):
                    look.setdefault(p, (lv, i))
        for p in s.pop("pc"):
            if p in look:
                s["u"].append(list(look[p]))
            else:
                s["miss"].append(p)


def overlaps(fws, scopes, areas, layers):
    """For each year, country and set of framework areas: the plan areas it covers (all or part),
    and where each framework area stands: 2 people in need there · 1 only known for the larger
    area around it · 0 the plan lists it with nobody in need · -1 the plan does not list it."""
    import numpy as np
    import shapely
    small = {}

    def geo(iso, key):
        if (iso, key) not in small:
            g = shapely.make_valid(shapely.simplify(np.array(layers.get(iso, key)["geometry"], dtype=object), 0.005))
            small[iso, key] = (g, shapely.area(g))
        return small[iso, key]
    out = {}
    for y, by in areas.items():
        for iso, rec in by.items():
            for sid in {f["y"][y]["sc"] for f in fws if f["iso"] == iso and y in f["y"]} - {None}:
                s = scopes[sid]
                if s["apx"]:
                    continue                        # its areas are not recorded: nothing to compare
                if s["nat"]:                        # every area: how many the plan does not list
                    out[f"{y}|{iso}|{sid}"] = {"nl": len(layers.get(iso, rec["L"])) - len(rec["i"])}
                    continue
                if not s["u"]:
                    continue
                g, ar = geo(iso, rec["L"])
                idx = np.array(rec["i"])
                ug = np.array([geo(iso, lv)[0][i] for lv, i in s["u"]], dtype=object)
                ua = shapely.area(ug)
                tree = shapely.STRtree(g[idx])
                pairs = tree.query(ug, predicate="intersects")
                share, st = {}, [-1] * len(ug)
                inter = shapely.area(shapely.intersection(ug[pairs[0]], g[idx][pairs[1]]))
                cover = [0.0] * len(ug)
                for u, j, a in zip(pairs[0], pairs[1], inter):
                    share[j] = share.get(j, 0) + a / ar[idx[j]]
                    if a / min(ua[u], ar[idx[j]]) < PART:
                        continue                    # neighbours that only touch along drawn borders
                    pin = (rec["p"] or [None] * len(idx))[j]
                    here = (0 if pin == 0 else -1 if pin is None else 1 if ua[u] < 0.5 * ar[idx[j]] else 2)
                    st[u] = max(st[u], here)
                    cover[u] += a
                out[f"{y}|{iso}|{sid}"] = {"a": [[int(j), 1 if v >= FULL else round(v, 2)]
                                                 for j, v in sorted(share.items()) if v >= PART], "u": st}
                if s["u"][0][0][0] == "z":
                    rest = np.setdiff1d(np.arange(len(g)), idx)
                    cut = shapely.area(shapely.intersection(ug[0], g[rest])) / ar[rest]
                    out[f"{y}|{iso}|{sid}"]["nl"] = int((cut >= PART).sum())
    return out


# ---------------------------------------------------------------- geometry
def _rings(geom, q, keep):
    """A shape's rings as whole numbers (1/q degree), each point as the step from the last. Rings
    too small to see are dropped, the largest always kept."""
    from shapely import Polygon
    from shapely.geometry.polygon import orient
    out = []
    ps = sorted(geom.geoms, key=lambda p: -p.area)
    for n, p in enumerate(ps):
        if n and p.area < keep:
            break
        p = orient(p)       # outlines one way, holes the other: overlapping shapes then fill as one
        for r in [p.exterior, *(h for h in p.interiors if Polygon(h).area >= keep)]:
            pts, last, flat = 0, None, []
            for x, y in r.coords:
                c = (round(x * q), round(y * q))
                if c == last:
                    continue
                flat += [c[0] - (last[0] if last else 0), c[1] - (last[1] if last else 0)]
                last, pts = c, pts + 1
            if pts >= 4:
                out.append(flat)
    return out


def write_geometry(fws, scopes, areas, layers, out):
    """cov-world.json: the UN base and a light copy of every area; cov-<ISO3>.json: one country in
    detail. Boundaries and names only."""
    import shapely
    use = {}                                       # (iso, key) -> None: all of it, or the rows used
    for by in areas.values():
        for iso, rec in by.items():
            use[iso, rec["L"]] = None
    for s in scopes:
        for lv, i in s["u"]:
            if (s["iso"], lv) not in use:
                use[s["iso"], lv] = set()
            if use[s["iso"], lv] is not None:
                use[s["iso"], lv].add(i)
    world, isos = {}, sorted({i for i, _ in use})
    for f in out.glob("cov-*.json"):
        f.unlink()
    for iso in isos:
        fine = {}
        for (i, key), rows in sorted(use.items()):
            if i != iso:
                continue
            lay = layers.get(iso, key)
            ids = list(range(len(lay))) if rows is None else sorted(rows)
            geoms = [lay["geometry"][k] for k in ids]
            b = shapely.total_bounds(geoms)
            tol = min(0.01, max(0.001, max(b[2] - b[0], b[3] - b[1]) / 2500))
            f_ = shapely.coverage_simplify(geoms, tol)
            c_ = shapely.coverage_simplify(geoms, 0.05)
            # [position, name, parent, rings]
            fine[key] = [[k, lay["nm"][k], lay["up"][k], _rings(_polys(g), 1000, tol * tol * 6)]
                         for k, g in zip(ids, f_)]
            world.setdefault(iso, {})[key] = [[k, _rings(_polys(g), 100, 0.004)] for k, g in zip(ids, c_)]
        (out / f"cov-{iso}.json").write_text(json.dumps({"q": 1000, "l": fine}, ensure_ascii=False, allow_nan=False, separators=(",", ":")))
    base = L.un_world()
    q = 100
    enc = lambda ring: [v for a, b in zip([(0, 0), *ring], ring) for v in (round(b[0] * q) - round(a[0] * q), round(b[1] * q) - round(a[1] * q))]  # noqa: E731
    turn = lambda r: sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(r, [*r[1:], r[0]]))   # noqa: E731
    way = lambda r, n: r if (turn(r) > 0) == (n == 0) else r[::-1]   # noqa: E731
    land = [[c, a["n"], [enc(way(r, n)) for p in a["p"] for n, r in enumerate(p)]] for c, a in base["areas"].items()]
    lines = {t: [enc(x) for x in base["lines"][t]["l"]] for t in L.LINE_TYPES}
    (out / "cov-world.json").write_text(json.dumps({"q": q, "land": land, "lines": lines, "a": world}, ensure_ascii=False, allow_nan=False, separators=(",", ":")))
    size = sum(f.stat().st_size for f in out.glob("cov-*.json"))
    print(f"  coverage: geometry of {len(isos)} countries, {size / 1e6:.1f} MB")


def _bbox(geoms):
    """The box of a country around its larger parts; past 180 degrees where it crosses the line."""
    ps = sorted((p for g in geoms for p in g.geoms), key=lambda p: -p.area)
    tot, cum, keep = sum(p.area for p in ps), 0, []
    for p in ps:
        keep.append(p.bounds)
        cum += p.area
        if cum > 0.95 * tot:
            break
    w, e = min(b[0] for b in keep), max(b[2] for b in keep)
    if e - w > 180:
        keep = [(b[0] + 360, b[1], b[2] + 360, b[3]) if b[2] < 0 else b for b in keep]
        w, e = min(b[0] for b in keep), max(b[2] for b in keep)
    return [round(v, 2) for v in (w, min(b[1] for b in keep), e, max(b[3] for b in keep))]


def data(d):
    """The page's data and its boundary layers."""
    countries = d["_map"]
    layers = Layers()
    fws, scopes = frameworks(countries)
    scope_units(scopes, layers)
    import export_hnrp
    try:
        areas, plans = export_hnrp.load()
    except Exception as ex:  # noqa: BLE001 — no extract yet: the map without the plans, and it says so
        print(f"::warning::coverage page: the needs plans' extract could not be read ({type(ex).__name__}): the page shows frameworks only")
        areas, plans = pd.DataFrame(columns=export_hnrp.COLS), pd.DataFrame(columns=["y", "iso", "pin", "tgt", "rch"])
    ay = area_years(areas, layers)
    nat = {}
    for x in plans.itertuples():
        nat.setdefault(int(x.y), {})[x.iso] = [_r(x.pin), _r(x.tgt), _r(x.rch)]
    fill = pd.read_csv(GHO_FILL, comment="#")
    for x in fill.itertuples():
        have = nat.setdefault(int(x.year), {}).setdefault(x.iso3, [None, None, None])
        if have[0] is None:
            have[0], have[1] = int(x.in_need), int(x.targeted)
    ov = overlaps(fws, scopes, ay, layers)
    import shapely
    world = {c: a for c, a in L.un_world()["areas"].items()}
    ctry = {}
    for iso in sorted({f["iso"] for f in fws} | {i for by in ay.values() for i in by} | {i for by in nat.values() for i in by}):
        a, cd = world.get(iso), countries.get(iso) or {}
        g = shapely.MultiPolygon([shapely.Polygon(p[0]) for p in a["p"]]) if a else None
        ctry[iso] = {"n": cd.get("name") or (a or {}).get("n") or iso, "r": cd.get("region") or REGION.get(iso) or "Other",
                     "bb": _bbox([_polys(g)]) if g is not None else None}
        if g is not None:
            p = max(_polys(g).geoms, key=lambda q: q.area).representative_point()
            ctry[iso]["c"] = [round(p.x, 2), round(p.y, 2)]
    # the year ahead is offered once its plans have figures
    last = max([L.TODAY.year, *(y for y in (*nat, *ay) if y <= YEAR_AHEAD)])
    made = str(plans["made"].max()) if "made" in plans and len(plans) else None
    return ({"years": list(range(L.YEAR_FIRST, last + 1)), "made": made, "now": L.TODAY.year, "ctry": ctry, "fw": fws, "scope": scopes,
             "plans": nat, "areas": ay, "ov": ov, "hz": {k: [L.HAZ_LABEL[k], L.HAZ_COLOR.get(k, "#666")] for k in sorted({f["hz"] for f in fws})}},
            layers)


def area_names(scopes, layers):
    """The names of the framework areas, for the tables (the detail files load only on zooming in)."""
    return [[f"{s['iso']}{lv}{i}", str(layers.get(s["iso"], lv)["nm"][i])]
            for s in scopes for lv, i in s["u"]]


def build_coverage(page, d, out):
    out.mkdir(parents=True, exist_ok=True)
    D, layers = data(d)
    write_geometry(D["fw"], D["scope"], D["areas"], layers, out)
    D["names"] = sorted({tuple(x) for x in area_names(D["scope"], layers)})
    js = (SRC / "adaptive_map.js").read_text() + "\n" + (SRC / "coverage.js").read_text()
    body = (SRC / "coverage.html").read_text()
    if any("</script" in x.lower() for x in (js,)):
        raise SystemExit("FATAL: coverage page: a script closes its own tag")
    payload = json.dumps(D, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    body = body.replace("<!--MAPNOTES-->", L.map_notes()).replace(
        "<!--SCRIPT-->", f"<script>const COV={payload};\n{js}</script>")
    page("coverage.html", "Coverage", body)
    return D
