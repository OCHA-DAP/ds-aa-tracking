"""The area figures of the humanitarian needs and response plans, for the Coverage page.

The site build never reaches the dev database, and the needs figures are not in the `aa` schema:
this step (nightly.py, step 4) reads the HNRP mirror (schema `hpc`, OCHA-DAP/ds-hnrp-mirror) and
writes two small tables to the private dev blob, projects/ds-aa-tracking/hnrp/. The build reads
them from there (page_coverage.py). They are kept apart from the `aa` snapshot on purpose: that
one is kept for years, and other readers (the AA chatbot) load all of it.

The figures are shown only inside pages that are locked: nothing here prints one, and the build
must never write them to a file of their own.

  areas.parquet  y · iso · lv · pc · nm · up · pin · tgt · pri · rch · sev · prelim · note
                 one row per area (the deepest level the year's source has) with the overall
                 people in need, targeted, prioritised and reached, and the intersectoral severity
                 (note: a line the page shows with these figures, if any)
  plans.parquet  y · iso · pin · tgt · rch · made   the plan's national figures; the day of the extract

Which source an area figure comes from, per country and year, the first that has people in need:
the monitoring extract (2026 on), the published needs data or the JIAF workbook (the deeper of
the two), then the further table named in source.json, a small settings file kept in the same
private folder: {"use": true, "table": "hpc.<name>", "note": "..."}. With "use" false that table is
left out. The run stops without the file, and the extract already there stays.

Usage: uv run python scripts/export_hnrp.py [--out DIR] [--no-upload]
"""

import argparse
from pathlib import Path

import pandas as pd

CONTAINER, PREFIX = "projects", "ds-aa-tracking/hnrp"
YEAR0 = 2024                       # no area figures in the mirror before it
MEASURES = ["pin", "tgt", "pri", "rch"]
COLS = ["y", "iso", "lv", "pc", "nm", "up", *MEASURES, "sev", "prelim", "note"]


def _deepest(df, codes=("admin1_code", "admin2_code", "admin3_code")):
    """Add lv, pc, nm, up (the parent's name) from the admin columns of a row."""
    df = df.copy()
    df["lv"] = 0
    for i, c in enumerate(codes, 1):
        df.loc[df[c].notna(), "lv"] = i
    n = [c.replace("_code", "_name") for c in codes]
    pick = lambda cs, off=0: [r[cs[l - 1 - off]] if l - 1 - off >= 0 else None   # noqa: E731, E741
                              for l, r in zip(df["lv"], df[list(cs)].to_dict("records"))]
    df["pc"], df["nm"], df["up"] = pick(codes), pick(n), pick(n, 1)
    return df[df["lv"] > 0]


def _agg(df, **how):
    g = df.groupby(["y", "iso", "lv", "pc"], as_index=False)
    first = {c: "first" for c in ("nm", "up") if c in df}
    s = lambda x: x.sum(min_count=1)   # noqa: E731 — all missing stays missing, never 0
    return g.agg({**first, **{k: (s if v == "sum" else v) for k, v in how.items()}})


def settings():
    """source.json, from AA_HNRP_DIR or the private blob."""
    import json
    import os
    import re
    if d := os.environ.get("AA_HNRP_DIR"):
        s = json.loads((Path(d) / "source.json").read_text())
    else:
        import ocha_stratus as stratus
        s = json.loads(stratus.load_blob_data(f"{PREFIX}/source.json", stage="dev", container_name=CONTAINER))
    if s["use"] is not True:
        return {}
    if not re.fullmatch(r"hpc\.[a-z0-9_]+", s["table"]):
        raise SystemExit("source.json: the table must be one of the mirror's")
    return s


def read(e, src):
    """-> (areas, plans) from the mirror; src: see settings(), {} for no further table."""
    q = lambda sql: pd.read_sql(sql, e)   # noqa: E731
    # 1. the monitoring extract: everything in one table, latest snapshot of each year
    m = q(f"""SELECT year AS y, iso3 AS iso, pcode, admin_level, location_path, in_need AS pin, targeted AS tgt,
                     prioritized_target AS pri, reached AS rch, ic_severity AS sev
              FROM hpc.monitoring_admin m WHERE cluster_name = 'HNRP' AND year >= {YEAR0}
                AND snapshot_date = (SELECT max(snapshot_date) FROM hpc.monitoring_admin x WHERE x.year = m.year)""")
    # an oblast is split by population group there; the row of all groups carries its bare code
    split = m["pcode"].str.contains("_")
    m = m[~split | m["pcode"].str.endswith("_UALL")].copy()
    m["pc"] = m["pcode"].str.replace("_UALL", "", regex=False)
    m["lv"] = m["admin_level"].fillna(1).astype(int)
    m["nm"] = m["location_path"].fillna("").str.split(r"\s*[>/|]\s*", regex=True).str[-1].replace("", None)
    m["up"] = None
    m["sev"] = m["sev"].where(m["sev"].between(1, 5))
    mon = _agg(m, **{k: "sum" for k in MEASURES}, sev="max")
    # 2. the published needs data: in need and targeted, all sectors, whole population
    n = q(f"""SELECT extract(year FROM reference_period_start)::int AS y, location_code AS iso, population_status AS s,
                     admin1_code, admin2_code, admin3_code, admin1_name, admin2_name, admin3_name, population AS v
              FROM hpc.needs_admin WHERE sector_code = 'Intersectoral' AND category = 'total' AND admin_level >= 1
                AND population_status IN ('INN', 'TGT') AND reference_period_start >= '{YEAR0}-01-01'""")
    n = _deepest(n)
    n["pin"], n["tgt"] = n["v"].where(n["s"] == "INN"), n["v"].where(n["s"] == "TGT")
    needs = _agg(n, pin="sum", tgt="sum")
    # 3. the JIAF workbooks: people in need by area and population group, final severity
    adm = ", ".join(f"admin{i}_code, admin{i}_name" for i in (1, 2, 3))
    p = _deepest(q(f"SELECT year AS y, iso3 AS iso, {adm}, final_pin AS pin FROM hpc.pin_admin WHERE year >= {YEAR0}"))
    pin = _agg(p, pin="sum")
    s = _deepest(q(f"SELECT year AS y, iso3 AS iso, {adm}, final_severity AS sev FROM hpc.severity_admin WHERE year >= {YEAR0}"))
    sev = _agg(s, sev="max")          # an area whose groups differ takes the highest
    # 4. the further table (source.json)
    f = q(f"""SELECT year AS y, iso3 AS iso, pcode, pocket, {adm}, in_need AS pin, severity AS sev,
                     country_status = 'preliminary' AS prelim
              FROM {src['table']} WHERE cluster_code = 'BP1'""") if src else p.iloc[0:0].assign(
        pocket=None, sev=float("nan"), prelim=False)
    f = _deepest(f)
    # a pocket belongs to the area around it: its people are added there, and its severity counts
    # only where the area has none of its own
    main = f[f["pocket"].isna()].groupby(["y", "iso"])["lv"].max().rename("mlv").reset_index()
    f = f.merge(main, on=["y", "iso"], how="left")
    deep = f["lv"] > f["mlv"]
    for lv in (1, 2):
        k = deep & (f["mlv"] == lv)
        f.loc[k, "pc"], f.loc[k, "nm"], f.loc[k, "lv"] = f.loc[k, f"admin{lv}_code"], f.loc[k, f"admin{lv}_name"], lv
    own = _agg(f[f["pocket"].isna()], sev="max").set_index(["y", "iso", "lv", "pc"])["sev"]
    off = _agg(f, pin="sum", sev="max", prelim="max").set_index(["y", "iso", "lv", "pc"])
    off["sev"] = own.reindex(off.index).fillna(off["sev"])
    off = off.reset_index()

    out = []
    has = lambda d, y, i: d[(d["y"] == y) & (d["iso"] == i)]   # noqa: E731
    keys = sorted({k for d in (mon, needs, pin, sev, off) for k in zip(d["y"], d["iso"])})
    for y, iso in keys:
        a, sv = has(mon, y, iso), has(sev, y, iso)
        note = None
        if not len(a) or not (a["pin"].fillna(0) > 0).any():
            nd, pn, of = has(needs, y, iso), has(pin, y, iso), has(off, y, iso)
            nd = nd[nd["lv"] == nd["lv"].max()]
            pn = pn[(pn["lv"] == pn["lv"].max())]
            if (pn["pin"].fillna(0) > 0).any() and (not len(nd) or pn["lv"].max() > nd["lv"].max()):
                b = pn
            else:
                b = nd if len(nd) else of
            # no people in need anywhere: the monitoring rows, for their severity and people reached
            a = b if len(b) else a
            note = src.get("note") if len(b) and b is of else None
        lv = a["lv"].mode().iloc[0] if len(a) else sv["lv"].max()
        a = a[a["lv"] == lv]
        if len(sv) and "sev" not in a.columns:
            a = a.assign(sev=float("nan"))
        sv = sv[sv["lv"] == lv]
        # the severity sheet can follow another set of areas (DR Congo 2026: health zones beside
        # territories): then the two do not describe the same places and it is left out
        if len(a) and len(sv) and sv["pc"].isin(set(a["pc"])).mean() < 0.5:
            sv = sv.iloc[0:0]
        if len(sv):
            a = a.merge(sv, on=["y", "iso", "lv", "pc"], how="outer", suffixes=("", "_s"))
            a["sev"] = a["sev"].fillna(a["sev_s"])
            for c in ("nm", "up"):
                a[c] = (a[c] if c in a else None)
                a[c] = a[c].where(a[c].notna(), a[f"{c}_s"])
        out.append(a.assign(note=note).reindex(columns=COLS))
    areas = pd.concat([o for o in out if len(o)], ignore_index=True)
    areas["prelim"] = areas["prelim"].fillna(False).astype(bool)
    areas["sev"] = areas["sev"].where(areas["sev"].between(1, 5))
    # a figure that is zero in every area of a country and year was not filled in: missing, not zero
    for c in MEASURES:
        none = ~areas.groupby(["y", "iso"])[c].transform(lambda x: (x.fillna(0) > 0).any())
        areas.loc[none, c] = float("nan")
    areas = areas[~areas["pc"].astype(str).str.contains(r"XXX$|^$", regex=True) | areas[MEASURES].notna().any(axis=1)]
    plans = q("""SELECT year AS y, iso3 AS iso, in_need AS pin, targeted AS tgt, reached AS rch, name
                 FROM hpc.plans WHERE year >= 2020 AND plan_type ILIKE 'humanitarian%%plan'""")
    # an addendum to a plan of the same year is not a second plan
    plans = plans[~plans["name"].str.contains("addendum", case=False, na=False)]
    plans = plans.groupby(["y", "iso"], as_index=False)[["pin", "tgt", "rch"]].sum(min_count=1)
    plans["made"] = pd.Timestamp.now("UTC").date().isoformat()
    return areas, plans


def load():
    """The two tables as the build reads them: a local folder (AA_HNRP_DIR) or the private blob."""
    import os
    if d := os.environ.get("AA_HNRP_DIR"):
        return tuple(pd.read_parquet(Path(d) / f"{n}.parquet") for n in ("areas", "plans"))
    import ocha_stratus as stratus
    return tuple(stratus.load_parquet_from_blob(f"{PREFIX}/{n}.parquet", stage="dev", container_name=CONTAINER)
                 for n in ("areas", "plans"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="also write the two files to this folder")
    ap.add_argument("--no-upload", action="store_true")
    a = ap.parse_args()
    import ocha_stratus as stratus
    areas, plans = read(stratus.get_engine(stage="dev"), settings())
    if len(areas) < 5000 or areas["y"].nunique() < 3:
        raise SystemExit("the mirror returned far fewer areas than expected: the files on the blob are kept")
    # sizes only: this log can be read by more people than the figures
    print(f"  HNRP areas: {len(areas):,} rows; plans: {len(plans):,} rows")
    for n, df in (("areas", areas), ("plans", plans)):
        if a.out:
            Path(a.out).mkdir(parents=True, exist_ok=True)
            df.to_parquet(Path(a.out) / f"{n}.parquet")
        if not a.no_upload:
            stratus.upload_parquet_to_blob(df, f"{PREFIX}/{n}.parquet", stage="dev", container_name=CONTAINER)


if __name__ == "__main__":
    main()
