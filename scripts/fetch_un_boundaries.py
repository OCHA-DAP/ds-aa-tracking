"""Fetch the world base of the maps from the United Nations Clear Map and write it, simplified
for a world-scale map, to reference/un_clear_map_world.json (D262).

Run by hand when the base should be refreshed (the site's build reads only the committed file,
so a build never depends on the service):

    uv run python scripts/fetch_un_boundaries.py

Source: UN Geospatial, Clear Map (https://geoservices.un.org/arcgis/rest/services/ClearMap_WebTopo/MapServer):
  layer 109  BNDA_L01-L04             the areas: countries, territories and the areas the UN
                                      shows apart (Jammu and Kashmir, Aksai Chin, ...)
  layer 92   Global Boundaries L04    the boundary lines, each with its type (bdytyp):
                                        1 international boundary, 2 special boundary line,
                                        3 armistice or international administrative line,
                                        4 other line of separation (0, coastline, and 99, not
                                        drawn, are not fetched)
On the page the edge of a shape is drawn only as a coastline: every boundary drawn on land is one
of the service's lines, in the style of its type, so a line the UN draws dashed or dotted is never
redrawn solid as the edge of a shape. The script stops if two areas share an edge that none of the
service's lines follows (such an edge would show as a coastline on land).

What this script does to the data, and nothing else:
  - Antarctica is left out (as on the map before);
  - the two areas of the State of Palestine (Gaza, West Bank) are one entry, PSE;
  - Hong Kong, Macao and Taiwan are part of the entry of China, as the service's colour code
    (isoclr) has them;
  - the areas the UN shows apart (stscod 99) stay apart, under the service's own codes;
  - shapes and lines are simplified to 0.03 degrees and written to 3 decimals; islets under
    0.01 square degrees (about 100 km2) are left out, except an area's three largest pieces; in
    an area smaller than 1 square degree (the small island states) the limit is 0.001;
  - a line that is not an international boundary (types 2 to 4) is written with the areas on
    its two sides ("of"), found from the shapes; "between" keeps the service's labels.
"""

import datetime as dt
import json
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

import shapely
from shapely.geometry import shape
from shapely.ops import linemerge, unary_union

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reference" / "un_clear_map_world.json"
SERVICE = "https://geoservices.un.org/arcgis/rest/services/ClearMap_WebTopo/MapServer"
AREAS, LINES = 109, 92
TOL = 0.03                 # degrees: the simplification of the world-scale base
FOLD = {"HKG": "CHN", "MAC": "CHN", "TWN": "CHN"}      # the service's colour code (isoclr)
NAMES = {"PSE": "State of Palestine"}                  # one entry for Gaza and the West Bank
# where a boundary runs in water narrower than the simplification, the two coasts lie closer than
# the check's reach and no line of types 1-4 is there: square degrees allowed for the pair
# (Canada-United States: Portland Canal and Pearse Canal, between Alaska and British Columbia)
IN_WATER = {"CAN-USA": 0.05}


def get(layer, **params):
    """One query of a layer, as GeoJSON features (curl: the service refuses Python's default client)."""
    q = {"outSR": 4326, "f": "geojson", "geometryPrecision": 4, **params}
    url = f"{SERVICE}/{layer}/query?{urllib.parse.urlencode(q)}"
    for attempt in range(4):
        r = subprocess.run(["curl", "-s", "-m", "240", "-A", "Mozilla/5.0", url], capture_output=True)
        try:
            d = json.loads(r.stdout)
            if "features" in d:
                return d["features"]
        except ValueError:
            pass
        time.sleep(5 * (attempt + 1))
    raise SystemExit(f"FATAL: layer {layer}: no answer for {params}")


def pages(layer, where, size, **params):
    out, off = [], 0
    while True:
        fs = get(layer, where=where, resultOffset=off, resultRecordCount=size, orderByFields="objectid", **params)
        out += fs
        print(f"  layer {layer} [{where}]: {len(out)}", flush=True)
        if len(fs) < size:
            return out
        off += size


def pieces(geom):
    """The pieces of an area that the world-scale base keeps, largest first."""
    polys = sorted(geom.geoms if geom.geom_type == "MultiPolygon" else [geom], key=lambda p: -p.area)
    small = geom.area < 1
    return [p for i, p in enumerate(polys) if i < 3 or p.area >= (0.001 if small else 0.01)]


def rings(polys):
    """Each piece as its rings (the outer ring first, then its holes), each ring as [lon, lat] points."""
    return [[[[round(x, 3), round(y, 3)] for x, y in r.coords] for r in [p.exterior, *p.interiors]] for p in polys]


def merge(geoms):
    """The lines joined end to end where they meet, as a list of single lines."""
    if not geoms:
        return []
    u = unary_union(geoms)
    m = linemerge(u) if u.geom_type == "MultiLineString" else u
    return list(m.geoms) if hasattr(m, "geoms") else [m]


def sides(line, label, tree, codes):
    """The two areas a line runs between: at nine points along it, the area found a short step to
    each side (the commonest on each side). The service's label names the pair, but a line may
    run inside one area (the Ilemi line lies within South Sudan's shape), and the page colours
    the line's underlay by the land it crosses. A side with no area (water) takes the label's."""
    from collections import Counter
    from shapely.geometry import Point
    votes = [Counter(), Counter()]
    for k in range(1, 10):
        d = line.length * k / 10
        a, b, m = line.interpolate(max(d - 0.01, 0)), line.interpolate(min(d + 0.01, line.length)), line.interpolate(d)
        dx, dy = b.x - a.x, b.y - a.y
        h = (dx * dx + dy * dy) ** 0.5
        if h:
            for v, sign in zip(votes, (1, -1)):
                for i in tree.query(Point(m.x - sign * dy / h * 0.08, m.y + sign * dx / h * 0.08), predicate="intersects"):
                    v[codes[i]] += 1
    found = [v.most_common(1)[0][0] if v else None for v in votes]
    if all(found):
        return found
    known = found[0] or found[1]
    return [known, ([c for c in label if c != known] or [known])[0]] if known else label


def main():
    # ---- areas
    feats = pages(AREAS, "iso3cd <> 'ATA'", 25, outFields="iso3cd,romnam,stscod,maplab,isoclr",
                  maxAllowableOffset=0.008)
    groups = {}
    for f in feats:
        p = f["properties"]
        code = FOLD.get(p["iso3cd"], p["iso3cd"])
        g = groups.setdefault(code, {"name": None, "sts": None, "label": None, "geoms": []})
        if code == p["iso3cd"]:
            g["name"], g["sts"], g["label"] = NAMES.get(code, (p["romnam"] or "").strip()), p["stscod"], (p["maplab"] or "").strip()
        g["geoms"].append(shapely.make_valid(shape(f["geometry"])))
    areas, kept = {}, {}
    for code, g in sorted(groups.items()):
        geom = unary_union(g["geoms"]).simplify(TOL, preserve_topology=True)
        geom = unary_union([x for x in (geom.geoms if hasattr(geom, "geoms") else [geom])
                            if x.geom_type in ("Polygon", "MultiPolygon") and not x.is_empty])
        if geom.is_empty:
            print(f"  ! {code}: nothing left after simplifying; left out")
            continue
        kept[code] = pieces(geom)
        areas[code] = {"n": g["name"], "sts": g["sts"], "p": rings(kept[code])}
    from shapely.geometry import MultiLineString, MultiPolygon
    geoms = {c: MultiPolygon(ps).buffer(0) for c, ps in kept.items()}
    tree, codes = shapely.STRtree(list(geoms.values())), list(geoms)
    # ---- lines: the boundaries by type, each line once (the layer holds every line twice)
    lines = {}
    for typ in (1, 2, 3, 4):
        seen, by_pair = set(), {}
        for f in pages(LINES, f"bdytyp = {typ}", 1000, outFields="bdytyp,iso3cd", maxAllowableOffset=0.008):
            g = shape(f["geometry"])
            key = shapely.to_wkb(shapely.set_precision(shapely.normalize(g), 0.001))
            if g.is_empty or key in seen:
                continue
            seen.add(key)
            by_pair.setdefault(f["properties"]["iso3cd"], []).append(g)
        if typ == 1:           # the international boundaries: one set of lines, joined where they meet
            parts, of = merge([g for gs in by_pair.values() for g in gs]), None
        else:                  # the other lines: joined within a pair only, each line with its pair
            parts, of = [], []
            for pair, gs in sorted(by_pair.items()):
                for part in merge(gs):
                    parts.append(part)
                    of.append(sides(part, [FOLD.get(c, c) for c in pair.split("_")], tree, codes))
        lines[str(typ)] = {"between": sorted(by_pair),
                           "l": [[[round(x, 3), round(y, 3)] for x, y in p.simplify(TOL).coords] for p in parts]}
        if of is not None:     # the areas on the line's two sides, as codes of "areas" (the page
            lines[str(typ)]["of"] = of     # colours the line's underlay by them)
    # ---- every edge two areas share is followed by one of the service's lines
    drawn = MultiLineString([l for v in lines.values() for l in v["l"]]).buffer(0.12)
    bare = []
    for i, j in zip(*tree.query(list(geoms.values()), predicate="intersects")):
        if i < j:
            shared = geoms[codes[i]].buffer(0.02).intersection(geoms[codes[j]].buffer(0.02))
            left = shared.difference(drawn)
            if left.area > IN_WATER.get(f"{codes[i]}-{codes[j]}", 0.02):
                bare.append(f"{codes[i]}-{codes[j]} ({left.area:.2f} sq deg near {left.representative_point().wkt})")
    if bare:
        raise SystemExit("FATAL: edges shared by two areas with no boundary line of the service on them: " + "; ".join(bare))
    doc = {"source": "United Nations Geospatial, Clear Map", "service": SERVICE,
           "layers": {"areas": AREAS, "lines": LINES}, "fetched": dt.date.today().isoformat(),
           "simplified_degrees": TOL,
           "line_types": {"1": "international boundary", "2": "special boundary line",
                          "3": "armistice or international administrative line", "4": "other line of separation"},
           "areas": areas, "lines": lines}
    OUT.write_text(json.dumps(doc, separators=(",", ":"), ensure_ascii=False) + "\n")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(areas)} areas, "
          + ", ".join(f"type {k}: {len(v['l'])} lines" for k, v in sorted(lines.items()))
          + f", {OUT.stat().st_size / 1e6:.1f} MB")
    for k in ("2", "3", "4"):
        print(f"  type {k} between: {', '.join(lines[k]['between'])}; sides: {lines[k]['of']}")


if __name__ == "__main__":
    sys.exit(main())
