"""Newer official boundaries for the countries whose needs plan uses areas that the site's usual
set (FieldMaps COD-AB, landing.load_codab) does not have: districts split or renamed since, and
DR Congo's health zones. Public data (HDX, cod-ab-<iso3>, CC BY-IGO).

Run by hand when a plan moves to new areas; the build reads the result from the private dev blob
(projects/ds-aa-tracking/raw/cod-ab-new/) and caches it. Each layer is simplified once here
(about 200 m, shared borders kept shared): the originals are up to 330 MB.

Since 18 December 2026 HDX writes a new kind of code in adm<n>_pcode ('AFG.001.001'); the code the
plans use ('AF0101') is in adm<n>_srcid, which is what is kept.

Usage: uv run python scripts/fetch_cod_areas.py --dir DIR [--no-upload]
  DIR holds one folder per country: afg/b.zip (the GeoJSON zip) or cod/b.gdb.zip (the geodatabase)
"""

import argparse
from pathlib import Path

PREFIX = "ds-aa-tracking/raw/cod-ab-new"
LAYERS = {("AFG", 2), ("BFA", 2), ("CAF", 2), ("COD", 3), ("MLI", 2), ("SOM", 2)}
TOL = 0.002


def polygons(x):
    """The polygons of a shape, valid (a repaired shape can come with stray lines and points)."""
    import shapely
    if not x.is_valid:
        x = shapely.make_valid(x)
    ps = [p for p in shapely.get_parts(shapely.get_parts(x)) if p.geom_type in ("Polygon", "MultiPolygon")]
    return shapely.union_all(ps) if len(ps) > 1 and not x.geom_type.endswith("Polygon") else (
        x if x.geom_type.endswith("Polygon") else shapely.MultiPolygon(ps))


def prepare(iso, lv, src):
    import geopandas as gpd
    import shapely
    i = iso.lower()
    z = f"zip://{src}"
    try:
        g = gpd.read_file(f"{z}!{i}_admin{lv}.geojson")
    except Exception:  # noqa: BLE001 — a geodatabase zip: named layers
        gdb = Path(src).with_name("b.gdb.zip")   # the reader knows a zipped geodatabase by its name
        g = gpd.read_file(gdb, layer=f"{i}_admin{lv}")
    g = g.to_crs(4326)
    g["geometry"] = shapely.coverage_simplify([polygons(x) for x in g.geometry.values], TOL)
    out = g[[f"adm{lv}_srcid", f"adm{lv}_name", f"adm{lv - 1}_name", "geometry"]].copy()
    out.columns = ["pc", "nm", "up", "geometry"]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--out", default="data/cod_new")
    ap.add_argument("--no-upload", action="store_true")
    a = ap.parse_args()
    from concurrent.futures import ProcessPoolExecutor
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    jobs = sorted(LAYERS)
    with ProcessPoolExecutor(3) as ex:
        for (iso, lv), g in zip(jobs, ex.map(prepare, *zip(*[(i, n, str(Path(a.dir) / i.lower() / "b.zip")) for i, n in jobs]))):
            f = out / f"{iso}_adm{lv}.parquet"
            g.to_parquet(f)
            print(f"  {iso} adm{lv}: {len(g)} areas, {f.stat().st_size / 1e6:.1f} MB")
            if not a.no_upload:
                import ocha_stratus as stratus
                stratus.upload_blob_data(f.read_bytes(), f"{PREFIX}/{f.name}", stage="dev", container_name="projects")


if __name__ == "__main__":
    main()
