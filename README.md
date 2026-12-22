# ds-aa-tracking

Single authoritative tracking system for OCHA's anticipatory action (AA) portfolio,
superseding the team-member spreadsheets it was seeded from.

This repo owns every table in the dev Postgres `aa` schema except the CERF / CBPF OneGMS
mirrors (`ds-cerf-supplement`), the backtest tables included (see "AA management" below).
It holds:

- **framework lifecycle**: registry of every (country, hazard) framework incl. the
  pipeline (early conversations → active → dormant/expired), status snapshots over time,
  focal points, trigger-window calendar
- **funding**: pre-arranged amounts per year and fund source, co-financing,
  sector-level pre-arranged budgets, hand-entered build earmarks (`aa.build_contribution`)
- **activations**: the full activation-event record 2020→ (framework + ad-hoc, AA + EA,
  CERF + country/regional funds), tied to the CERF mirror's allocations
- **reporting**: which frameworks count toward which external reports (A-Hub, UK BCs,
  SG/CERF/OCHA annual reports, SF KPI, CPC), GHO/HNRP inclusion, people covered
- **CERF depth**: subgrants to implementing partners (imported once from the CERF
  secretariat's workbooks; CERF's feeds publish none), project-level CVA and markers, application-level beneficiary demographics, final-report narratives,
  emergency-type retags, CIRV

Decisions about the site (who made them, when, why, and whether they still stand) are logged in [`docs/DECISIONS.md`](docs/DECISIONS.md).

The data science team's knowledge base, [`ds-knowledge-base`](https://github.com/OCHA-DAP/ds-knowledge-base),
covers a much wider range of topics and goes into more technical detail. It is not a source
for OCHA's AA reporting: for the AA portfolio's figures and statuses, use this database and
its site.

## The record (since 2026-09-28)

This system is **authoritative**. Each framework version's page (scope, monitoring months,
trigger facets, data sources, agencies, the "Trigger windows" table, the page body) was
imported once into `aa.version_page` on 2026-09-28 and is edited here; the site build reads
only the database snapshot.

**AA management (since 2026-10-05).** Every AA table is owned here (DDL and views in
`schema.py`; the loaders that used to write some of them from elsewhere are retired): the
**backtests** — `window`, `simulated_window_event` (the window's simulated event record, D252),
`window_trigger` / `trigger_event`, `version_performance_reported` — are edited here
(`simulated_activation` and `backtest_event` are regenerated from `simulated_window_event` every night,
and dropped once the pages read `simulated_window_event` and that code is promoted), and `funding_breakdown`, `actual_activation`, `activation_allocation` are the
frozen record from before 2026-10-05 (superseded by `window_funding`, `window_activation`,
`activation_funding`). This database is the record
of every AA table; backtests are edited freely and corrected as errors are found
(`v_trk_backtest_check` lists the rows that break a rule). Sealing a backtest once it has
been checked against the endorsed document is a follow-up, not yet implemented.

Two more DB-first tables came with the switch on 2026-09-28: `aa.learning_document` (the AA Compendium of
Available Resources, Sept 2026, plus the website to-add list; `scripts/import_learning.py`;
`internal` rows never render) and `aa.framework_partner` (organisations named in the
endorsed framework documents, extracted once with `scripts/import_partners.py`, curated in
the admin page). Sector/agency splits are read through `aa.v_window_funding_split` (one
source per version, so a budget table can never double-count). Snapshots dated 31 December
are kept forever (the year-end official state, for the map's time view).

## Layout

- `src/ds_aa_tracking/schema.py` — DDL (tables + views), all in schema `aa`; hierarchy
  country_hazard → framework_version → window → {window_activation, simulated_window_event,
  window_funding}; ad hoc / early-action allocations off the pair (adhoc_activation), and money a
  fund has pre-arranged outside a framework and not yet released (adhoc_prearranged, D223:
  never an activation, never released money)
- **windows, triggers and the CERF app** (D207-D209, D212-D214): a window is keyed by a
  `window_code` that says what it is (`ws`, `wt_readiness`, `wg_koshi`, `op_severe`; D213),
  unique in its version; the tables below it (`window_funding`, `simulated_activation`,
  `backtest_event`, `window_activation`, `window_status`, `cerf_uid_crosswalk`) carry the code
  with a foreign key (deferrable, follows a code change). A row written with only a window name
  gets its code from the name (trigger `fill_window_code`), a window inserted links the rows
  waiting under its name, a window renamed renames the rows that carried its old name; labels
  below a window are never rewritten (writers key on them). Versions carry the tracker's own
  number (`framework_version.version_no`, D212) and CERF's id (`cerf_version_id`); every uid
  CERF's sheet gave a window is in `cerf_uid_crosswalk` (the insurer's ids were taken out, D251). Below the
  window, `window_trigger` / `trigger_event` hold the OR'd conditions (with their analysis years)
  and the historical activations RAW, per event (a storm, with its date and hour; D214): a
  window's simulated years are written from its events, and `v_trk_trigger_check` stays empty. A
  real activation names its trigger where known (`window_activation.trigger_code`). The views
  `v_window_trigger` / `v_trigger_event` add every other window's implicit trigger `main` from its
  own record. The financial-exposure app reads `v_cerf_window` (CERF's `window_level` columns,
  uid from the tracker's numbering, `cerf_uids` beside), `v_cerf_activation_history` (uid × year:
  distinct simulated events, real activations, total) and `v_cerf_uid_crosswalk` (old uid → new).
  Curation queues: `v_trk_window_links`, `v_trk_trigger_check`, `v_trk_version_numbers`.
- **simulated or actual, by name** (D254): a table or view whose name starts with `simulated_`
  (`v_simulated_`) holds what a trigger would have done, from the data; one with `activation` in
  its name and no `simulated_` holds what actually happened (`window_activation`,
  `adhoc_activation`, `activation_funding`, …); a view holding both says which a row is in a
  column (`v_window_history.kind`; `v_cerf_activation_history` counts them apart, `n_simulated` /
  `n_real`). Older names that don't follow it yet (`trigger_event`, `v_trigger_event`,
  `version_performance_reported`, `window_status`) are renamed by a later change, which keeps a
  view under each old name until the code that reads the new names is promoted (the open
  site's code reads the old ones).
- **the window's simulated event record** (D252, D253, D254): `simulated_window_event` holds every
  event a window was assessed on, met, not met or not assessed, at any date (before the reference
  years, in them, between them and the version taking effect, or after it), with the storm's
  IBTrACS `sid` where known; `met` is entered, never computed from the triggers.
  `v_window_history` adds each event's period, what the return periods count (`counted`), and the
  window's real activations beside the record, as met events after endorsement, never counted;
  `kind` says which a row is (`simulated` or `activation`). `window_trigger.required` /
  `consecutive` / `cadence` and `window.chance_unit` describe how a window's triggers combine,
  how often they are checked and how a blank reads. Until the pages read the record and that code is promoted,
  `scripts/mirror_backtest.py` (nightly) regenerates `simulated_activation` and `backtest_event`
  from the record for the open site's code, `v_simulated_window_performance` /
  `v_simulated_framework_performance` compute the return periods from it, and `v_trk_simulated_event_check`
  lists disagreements. `scripts/backfill_simulated_events.py` filled it once (nightly
  `--backfill-events`).
  For readers of the old CERF `window_level` / `activation_history` sheets (the financial-exposure
  app): [docs/reading-windows-and-budgets.md](docs/reading-windows-and-budgets.md).
- publishing: `.github/workflows/publish.yml` rebuilds and publishes nightly, on pushes to
  main, by hand (workflow_dispatch, optionally from a dated snapshot) and on
  `repository_dispatch` events `data-updated` (the older name `kb-updated` is still
  accepted). It never touches the dev DB: it restores the blob snapshot
  (below) into a Postgres service container and builds against localhost. Needs the org
  blob secret plus repo secrets `EXTRACT_TOKEN` (the proxy site token), `SITE_PASSWORD`
  (staticrypt, development site) and `ADMIN_PASSWORD` (staticrypt, admin site; no default
  anywhere, the publish fails without it).
- **Publish changes** (D164): an admin-page edit is in the database at once but on the site
  only after the next publish from a fresh copy. The admin page's bar says which copy the
  site shows; its button (editors) has the proxy start `publish.yml` with `fresh_snapshot`,
  which runs the Databricks job first (`scripts/fresh_snapshot.py`) — about 15 minutes to the
  live site. Needs the proxy app setting `GITHUB_TOKEN` (fine-grained, this repo only,
  Actions read and write: it can start, read and cancel this repo's workflow runs; it expires
  within a year, after which the bar shows a GitHub error until it is replaced; unset hides
  the button), and for the workflow the repo variables
  `DATABRICKS_HOST` + `DATABRICKS_CLIENT_ID` and secret `DATABRICKS_CLIENT_SECRET` of the
  service principal `ds-aa-tracking-publish`, which `databricks.yml` lets run the job.
- **open site from `prod`, development site from `main`** (D203, 2026-11-09): a merge to `main`
  is on `dev/` (and `admin/`) a few minutes later; the open site at the root is built from the
  `prod` branch, the commit of `main` last put live. **Put it live** with
  `gh workflow run promote.yml` (or Actions → "Promote to the open site" → Run workflow): it
  moves `prod` forward to `main`'s tip (`-f ref=<sha>` for an earlier commit; `-f rollback=true`
  to move back) and publishes. Every publish builds both from the same snapshot
  (`scripts/assemble_site.py` puts them together, then `publish.sh`'s rules run on the whole with
  `CHECK_ONLY`), so the open site's data is as fresh as dev's; only its code waits. The run's
  summary lists the pull requests not on the open site yet. Keep in step: database changes stay
  additions, the proxy stays backward compatible, and data that needs new code to be drawn right
  is uploaded only after that code is promoted. Every pull request runs the same build and checks
  as its check (`.github/workflows/check.yml`), never deployed; `site_src/open_addresses.txt`
  lists open-site addresses people hold links to, and the publish stops if one is missing.
- **signed-in test copy** (D270, 2026-12-16): when a publish on `main` succeeds, the workflow
  `test-copy.yml` puts the development site on https://aa-tracker-test.datascience.unocha.org/
  (Static Web App `chd-ds-web-aa-tracker-test`): plain pages behind Entra ID sign-in in place of the
  password, for the two Entra groups `OCHA-OCHADS-AATRACKER-TEST-ADMINS-ASGM` and `…-MEMBERS-ASGM`.
  It unlocks the dev pages of the publish run's Pages package with `SITE_PASSWORD`, on its own
  runner, and checks after each deploy that nothing opens without signing in. See
  `swa_test/README.md`. Needs the secret `AZURE_STATIC_WEB_APPS_API_TOKEN_AA_TRACKER_TEST` in the
  environment `aa-tracker-test` (main only); without it the copy is skipped with a warning.
- **open site and development site** (D169, 2026-11-01): the site's address
  (https://ocha-dap.github.io/ds-aa-tracking/) is the **open site**, no password: the map,
  the Learning page (D261), the Definitions page, the accessibility statement and the privacy
  page (`build_site.OPEN_PAGES`), and in place of every other public page a "Coming soon" page (a drawn outline, blurred,
  nothing of the page itself) linking to that page on the **development site**, `dev/`: every
  public page, behind `SITE_PASSWORD` (the old site's password). The open map leaves out the
  figures it may not show (`landing.withheld_on_open_map`: a people-covered figure from a
  framework document none of whose files is registered as public); the development map shows
  them. `site_build/` is laid out as published: the open site at its top, `dev/`, `admin/`.
  `publish.sh` serves a top-level page plain only if the build marked it for the open site
  (`OPEN_META`), and apart from the pages of its own `OPEN_PAGES` list (the same as the
  build's) only a "Coming soon" page, and a small one; everything under
  `dev/` and `admin/` must be encrypted. The admin site links to the development site.
- two sites, one build (2026-10-07): the **public site** is the tabs of its header (map,
  model + historical activations, plan, financing, learning, media) and the
  framework pages the map opens — nothing else, and no link to anything else. Every other
  page (data admin and entry, the schema, the pages of pipeline frameworks the map does not
  show) is the
  **admin site**, published under `admin/` with its own password and its own header; it may
  link to the public site, never the reverse. The builders do not say which site a page is
  on: `page()` collects the pages and `write_site()` in `scripts/build_site.py` sorts them
  (`PUBLIC_TABS`), respells the links and stops the build if a public page carries the
  proxy token. A public page never shows a database name (`aa.<table>`, `v_<view>`) or a raw
  code (a status, hazard, event type, report or fund code: words only, `dashboards.code_words`):
  `write_site()` cleans what slips through (owner, 2026-10-28: auto-remove) — a name is removed, a
  code replaced by its words — and prints a `::warning::` per page cleaned in the publish run, so it
  gets fixed at the source; `AA_SITE_GUARD=strict` stops the build instead (local checks).
  A public page can be **unlisted** (`UNLISTED_TABS`): same password as the
  tabs, but no header link and no link from any page (the build stops if one appears), so
  only people given its address find it. `scripts/publish.sh` allows three directories in
  the published site (`admin/`: encrypted pages and the two pdf.js files; `dev/`: encrypted pages, the
  map's geometry and the vendored scripts; `dev/media/`: the Media page's photos) and refuses
  a page under them that is not encrypted. Every page carries the "internal product under
  development" banner; the development site's adds that it is the development version.
- the **open layer** (`scripts/llm_layer.py`, written by `write_site()`; D66, D181): plain
  Markdown and tables beside the open site's pages, so fetch-based tools and LLMs can read the
  open figures. It carries only the data of the pages served without a password
  (`OPEN_PAGES`; owner, 2026-11-02: "only configure it to put the data live for the one page that
  is actually going live … the map one. we will put the other data live later"): each file has a
  home page (`llm_layer.HOME`) and is written only while that page is open, so opening a page
  puts its data live with it. Today, the Learning page (`aa-learning.json` / `.csv`: the documents
  it lists) and the map: at the site root `llms.txt` (the index: what the
  site is, the counting rules, every file, the dictionary of the map's data,
  `scripts/open_map_fields.py`), `aa-map.md` (the map's headline figures as it opens with the
  map's own notes on them, its frameworks, this year's activations), `aa-map-data.json` (the open
  map's own data as its page embeds it, minus the drawing: whatever the map shows, including the
  country panels and the year selector's past years), `aa-<table>.json` + `.csv` (frameworks,
  versions, activations, prearranged-funding, cofinancing, funds: the frameworks the open map
  shows), `robots.txt` and `sitemap.xml` (these files and the open pages). The figures are the
  open map's own (`landing.OPEN_MAP`: its tiles, its people reached or targeted, its co-financing
  now) and so is its withholding: a people-covered figure from an unpublished framework document
  stays out (`landing.withheld_on_open_map`), and the build stops if a file still carries one.
  Kept in step on every publish, as the data and the site change: `figure_check.open_layer()`
  recomputes every headline figure and each framework's figures from the files as written and
  compares them with the open map's (warnings in the publish run's summary; `llms.txt` states the
  result), the build warns when the map's data gains a field `open_map_fields.py` does not describe
  or the map a tile `aa-map.md` does not state, and when a page is opened whose data no file carries.
  Held until their pages open, code kept but nothing written: the framework pages' Markdown
  (`fw-<iso3>-<hazard>.md`), the structured reads of the framework documents
  (`doc-<framework>-<version>.md`), their full texts (`pdf-<sha256>.txt`, pypdf, cached under
  `data/framework_documents/`), `llms-full.txt`, `aa-portfolio.md` and the Financing,
  Activities, Model and historical-activation tables (the Learning page's `aa-learning` is
  written since that page opened, D261). Never published, whatever is
  open: focal points, the version pages' working notes (frontmatter `extra`, raw extracts, QA
  notes), version provenance notes, activation comments, partner evidence, private documents,
  internal learning documents. Regenerated by every publish; the build and `publish.sh` both
  refuse an open file that carries the proxy token, and the build warns (stops under
  `AA_SITE_GUARD=strict`) if a file names another file it did not write. The open map's head
  points at `llms.txt` (`rel="help"`) and `aa-map.md` (`rel="alternate"`), and the open pages say
  it in their visible text, on the line under the title (`build_site.LLMS_LINE`): a tool that
  reads a page as text drops the head's links (a web-fetch reader never found the files,
  2026-11-03). The open map's "Download CSV" links to `aa-frameworks.csv`; a click still
  downloads the table as the map shows it. GitHub Pages serves
  the site under `/ds-aa-tracking/`, so `robots.txt` and `llms.txt` are not at the host root
  where a crawler looks by convention: discovery relies on those links and on links from
  elsewhere (this README: https://ocha-dap.github.io/ds-aa-tracking/llms.txt).
- snapshot: the dev DB is losing public network access (2026-09); only Databricks reaches
  it. `databricks.yml` defines one job, **AA Tracking Nightly** (03:30 UTC, Job Compute):
  `databricks/nightly.py` runs `scripts/export_snapshot.py`, which writes every `aa` table (parquet) plus the DDL metadata
  (`schema.json`: exact column types, defaults, sequences, constraints, indexes, view
  definitions), each view's rows (`aa_views/`, for readers without Postgres such as the AA
  chatbot; D228) and a `manifest.json` to the dev blob `projects/ds-aa-tracking/snapshot/`
  — `latest/` and a dated copy kept 30 days. `scripts/restore_snapshot.py` rebuilds the
  schema verbatim in a local Postgres (`src/ds_aa_tracking/snapshot.py` holds both halves),
  so nothing in the build is ported to another SQL dialect and the schema page stays
  faithful. Pages carry a "data snapshot <time> UTC" stamp.
- document text (D228): `scripts/extract_document_text.py` (a nightly step, before the
  export) writes each registered framework document's text, page by page, to
  `aa.framework_document_page`; a file is read once, a new extractor version re-reads.
- statuses: version = endorsed | development | pre-development (superseded is inferred);
  retired = a flag on country_hazard; per-window triggered flags in window_status
- `src/ds_aa_tracking/migrations.py` — the status collapse and window_status seeding (run by ensure_schema)
- `scripts/drop_leftovers.py` — one-off (D168): archives, then drops what was left from
  building the tracker (the zz_legacy tables, version_match, the raw page YAML, old views) and
  renames the source labels that named people
- `scripts/build_site.py` — render the GH Pages sites: the open site at the root (the map,
  Learning, Definitions, Accessibility, Privacy, and "Coming soon" pages), the development site under `dev/` and the admin site under
  `admin/` (both password-protected)
- `scripts/admin_page.py` — `admin/admin.html`: Django-admin-style CRUD over every `aa` table,
  populated live from the proxy's `/schema`; viewer = admin-site password, editor = separate
  token prompted for in the browser (never embedded). Supersedes the tracking-tables tab.
- `proxy/server.js` — the one server: PDF extraction, framework entry, and generic
  `/schema` `/rows` `/distinct` `/save` `/delete` for the admin page; every field change is
  audited to `aa.entry_audit`; the frozen tables from before 2026-10-05 and the mirrors are read-only
- `proxy/mirror_tables.json` — the mirrors (D154): every table and view ds-cerf-supplement
  copies into `aa` every day (CERF OneGMS feeds, CBPF OData API, its storm and drought
  matches), each with what it is copied from. The one list: the proxy refuses writes to them,
  the admin page labels them "Mirror — read-only" and never offers to edit them,
  `scripts/apply_entries.py` fails a file that touches one, and the publish run warns
  (`::warning::`) about any `aa` table neither `schema.py` defines nor this file lists. Any
  `cbpf_` table counts as a mirror before it is listed. Python reads it through
  `src/ds_aa_tracking/mirrors.py`; it ships in the proxy's zip, so a change to it needs a
  proxy redeploy (the admin page's labels follow at the next publish)
- `scripts/dashboards.py` — dashboards, per-framework pages, explorer, entry forms
- `scripts/page_coverage.py` (with `site_src/coverage.html`, `coverage.js`, `adaptive_map.js`) — the
  Coverage page, on the development site only (`build_site.DEV_ONLY`, D274). It reads two inputs from
  the private dev blob: `hnrp/`, written nightly by `scripts/export_hnrp.py`, and `raw/cod-ab-new/`,
  written by hand with `scripts/fetch_cod_areas.py` when a country's boundaries change. **The
  plans' area figures belong in the encrypted page only, never in a file beside it, a log or this
  repository.** To work on it locally, `AA_HNRP_DIR=<folder>` reads a local extract
- `scripts/page_model.py` — the Model page. Its trigger timelines ("How much warning do the
  triggers give?") draw `aa.trigger_timeline`: one panel per hazard on its own clock (hours to
  landfall, days to the flood peak, drought months against the rainy season, with a
  season / calendar switch), rows grouped by framework, current version only. The rows are
  hand-entered from the framework documents through an entries file (`op: replace` per
  version) — never committed here; until the nightly's one-off `--ensure-schema` run creates
  the table, every framework reads "trigger windows not recorded yet"
- `scripts/page_media.py` — the Media page: the folder "AA visuals" (OCHA-HFSA SharePoint,
  "(08) External communication"; a Google Drive folder until that was deleted in Oct 2026) as
  it was gathered (photos by country, the social posts of the folder's catalogue), read from
  `site_src/media.json`. A photo is shown from two renditions published under `dev/media/`
  (public files, as the Drive renditions were); the page links to neither the
  folder nor the originals.
  `scripts/sync_media.py --from DIR` (DIR = the folder downloaded from SharePoint and
  unzipped) archives every file on the dev blob (`projects/ds-aa-tracking/raw/media/`), makes
  the renditions once (`…/processed/media/web/`) and rewrites the manifest; it is run by hand
  and its diff is read before it is committed (not part of the nightly build). `publish.sh`
  fetches the renditions with `--fetch`. Not curated yet: no selection, captions or credits.
  A post the team adds after the catalogue goes in `site_src/media_posts_added.json` (one
  per line, same fields as the manifest's posts, plus `added`); a sync never writes it (D173)
- `scripts/page_climate.py` — two unlisted pages that link only to each other.
  `climate-adaptation.html`: CERF projects coded by hand against climate-adaptation indicators
  (a gate question on climate risk, and activity indicators in seven areas), filterable by
  indicator. `climate-coding-accuracy.html`: how closely automated passes (coders named
  `model-*`, listed in `RUNS`) reproduce the hand coding — kappa, precision and recall per
  run, per indicator, and project by project with the model's evidence quotes. Codes in `aa.cerf_climate_coding`
  (project × indicator × coder), project facts from the CERF mirror. A coder's workbook
  becomes an entry file with `scripts/import_climate_coding.py WORKBOOK --coder NAME --out
  FILE.json` (it checks every header before reading), then `apply_entries.py --upload` —
  only once the nightly's one-off `--ensure-schema` run has created the table.
  The workbooks and the proposals they were coded from never go in git
- `scripts/mock_unocha.py` — the mock-up of the public site embedded in
  https://www.unocha.org/anticipatory-action (unlisted, on the development site under its
  password): `dev/mock-unocha.html`
  and a `mock-unocha-<page>` twin of every page reachable from the map, OCHA's page with ours
  under its photo in place of their section tabs, our CSS scoped to `.aa-embed`. Run by
  `publish.sh` after the build. OCHA's page is a committed snapshot (`site_src/unocha-shell.html`,
  `site_src/unocha.css`), refreshed by hand with `scripts/snapshot_unocha.py`
- Brand (D262): the colours are the steps of OCHA's palette, named in `build_site.py`
  (`BRAND_TOKENS`); the type is Roboto and Roboto Condensed, served by the site itself
  (`site_src/roboto*.woff2`, the Latin subset of the variable fonts, SIL Open Font License 1.1);
  the header's logo is OCHA's file, unchanged (`site_src/ocha-logo.svg`); the icons are OCHA's
  Humanitarian Icons (`scripts/ocha_icons.py`, written by `scripts/make_ocha_icons.py` from
  https://github.com/UN-OCHA/humanitarian-icons-2026-BDU, CC BY 4.0, credited in every page's
  footer). A new file the pages load is added in four places: `build_site.BRAND_ASSETS`, the
  two copy loops of `publish.sh`, its check of the files allowed under `dev/`, and
  `site_src/open_addresses.txt`
- `scripts/landing.py` — landing map (base: the United Nations Clear Map, its areas and boundary
  lines, read from `reference/un_clear_map_world.json`, D262; refreshed by hand with
  `scripts/fetch_un_boundaries.py`; zoom: FieldMaps edge-matched COD-AB for every country in view,
  Natural Earth 1:50m only says which neighbours a zoomed frame holds): zoom
  to a country, subnational scope per framework
  version (`geographic_scope` names matched to FieldMaps edge-matched COD-AB boundaries; one
  `adm-<ISO3>.json` per country with its neighbours, simplified as one shared-edge topology; layers cached under `data/fieldmaps/`)
  Scope tiers: inside a block-form `geographic_scope`, a comment line on its own names a tier
  for the items below it (`# riverine window — …`), and an item like `Non-endemic provinces
  (all other)` is a rest-of-country tier; tiers render as shades of the hazard colour.
  The **What's new** box beside the definition box lists the last 30 days: framework
  activations, versions endorsed or in development, non-framework allocations (whatever layers
  are on), and the team's own announcements, which are hand-edited in
  `site_src/announcements.json` — a list of `{"date": "YYYY-MM-DD", "en": "…", "fr": "…",
  "es": "…", "href": "pillar-learning.html"}` (date and en required; href a page of the site or
  an `https://` address). Each shows from its date for 30 days by the reader's clock, so one
  dated ahead appears on its day. It is on the open map too: words only, nothing that is not
  public. The open map is built from `prod`, so an announcement reaches it after the next
  promote; the development map shows it after the next publish (D246)

## Entering data without database access

Since 2026-09-30 laptops cannot reach the dev DB. Two write paths remain: the admin page
(its proxy runs in Azure), and **entry files**: JSON on the private dev blob
(`projects/ds-aa-tracking/entries/`, never in this public repo) that the nightly Databricks
job applies once each, before the snapshot (`scripts/apply_entries.py`; format in its
docstring; upload with `--upload FILE`, test against a restored local copy with `--dir`;
`--dry-run` applies each file in its transaction, lets the database check it, and rolls back).
Every row is audited to `aa.entry_audit`; applied files are recorded in `aa.applied_entries`.
Besides upserts, an item can `"delete"` one row by its full key or `"op": "replace"` a
version's rows in a table (a re-run backtest). A file that fails stays pending and never
blocks the others. A window's backtest goes in `simulated_window_event` (D252): a re-run
backtest is a `"replace"` scoped to the version, or to one window with `window_code` in the
scope; once the record is filled, a file that writes `simulated_activation` or `backtest_event`
fails, because those two are regenerated from it every night.

**Money released before OneGMS shows it, and money refunded.** A CERF amount that went out
before OneGMS records the allocation is an `aa.activation_funding` row with
`match_method: "provisional"` and no `allocation_code` (the activation's key, `fund_code`
`cerf`, the amount). The nightly job (`scripts/resolve_provisional.py`, after the entries)
replaces it with OneGMS's code and approved amount once the allocation appears (rules in its
docstring), and audits the change; when two allocations could fit, or none has come 120 days
on, it warns and leaves the choice to a person. Money
an activation sent back after it was paused or stopped is an `aa.activation_refund` row
(the activation's key, the fund, the allocation when known, the amount): every page counts
released money net of it.

**CERF figures follow OneGMS (D232).** Once a CERF funding row has its allocation code, the
nightly job (`scripts/sync_cerf.py`, after `resolve_provisional.py`) sets its amount to OneGMS's
approved amount and its people targeted to the allocation's planned people, and gives the
activation it pays for the same people figure, whatever else pays for it too. A CERF amount
or people figure typed in by hand on such a row lasts until the next night; to change one,
correct the allocation code (or OneGMS). OneGMS's approved amount is the sum of the projects
funded so far, so it can rise while one is under review; the tracker follows it. An allocation
split over several rows (Ethiopia 2020-12 and 2021-02, Chad 2026 windows 1 and 2) keeps its
amounts as entered, warned when they do not add up to OneGMS's; its planned people go to the
first row (by date, then window: the row the pages give its reach to) and that row's
activation, and the later rows carry none. Left as entered, with a warning in the job's log:
a code of another country; a coded row while another CERF amount of that country, hazard and
year has no code yet (with every other row of its allocation); and the people figure of an
activation with more than one CERF funding row. Every change is audited. People reached is
never stored: the pages read it from the mirror at every build.

## Running

The dev DB is the single source of truth: data is entered and corrected through the
admin site (`admin/entry.html`, `admin/admin.html`) — there is no spreadsheet ingest and no sync from elsewhere,
except that CERF amounts and people targeted follow the OneGMS mirror (D232, above).
DB access via `ocha-stratus` env vars; `PGSSLMODE=require` is set automatically.

```sh
uv run python scripts/ensure_schema.py   # idempotent: create missing tables, additive migrations, views
uv run python scripts/build_site.py      # needs graphviz (`brew install graphviz`) for the ERD
bash scripts/publish.sh                  # build → encrypt → stage in _site/ → check; needs ADMIN_PASSWORD (SKIP_BUILD=1 reuses the build); never deploys
gh workflow run publish.yml              # rebuild and deploy: dev/ + admin/ from main, the open site from prod (D203)
gh workflow run promote.yml              # put main live on the open site: moves prod to main's tip, then publishes
```

The site is deployed as a GitHub Pages artifact (Pages in workflow mode, D195): the published
pages are never committed, so the repository holds code only. Only `main` may deploy (the
github-pages environment's branch policy). To go back to an earlier site: the open site's code
moves back with `gh workflow run promote.yml -f ref=<sha> -f rollback=true` (the promote run's
summary names the commit), the development site's by reverting on `main`; earlier data is published with that day's snapshot,
`gh workflow run publish.yml -f snapshot=YYYY-MM-DD` (dated snapshots are kept 30 days). To publish
again, start a new run rather than re-running an old one (its site package is kept one day).

Once the laptop can no longer reach the dev DB, work from the snapshot in a local Postgres
(the schema/data writes then go through the site's proxy, or through the Databricks job
with `--ensure-schema` for DDL):

```sh
docker run -d --name aa-pg -p 5432:5432 -e POSTGRES_PASSWORD=postgres postgres:16
export DSCI_AZ_DB_DEV_HOST=localhost DSCI_AZ_DB_DEV_UID=postgres DSCI_AZ_DB_DEV_PW=postgres \
       DSCI_AZ_DB_DEV_UID_WRITE=postgres DSCI_AZ_DB_DEV_PW_WRITE=postgres PGSSLMODE=disable
uv run python scripts/restore_snapshot.py            # --snapshot YYYY-MM-DD for an older one
uv run python scripts/build_site.py                  # unchanged: it just sees localhost
```

Deploy or run the Databricks job with `databricks bundle deploy -t prod -p DEFAULT` /
`databricks bundle run aa_tracking_nightly -t prod -p DEFAULT` (see `databricks.yml`).

The proxy (`proxy/`) runs as Azure Web App `chd-ds-aa-extract`; app settings hold the
Anthropic key, the DB write login, `SITE_TOKEN` (viewer), `EDITOR_TOKEN` (editor),
`GITHUB_TOKEN` (Publish changes) and `COUNT_DB_UID` / `COUNT_DB_PW`: the login of the open
site's page counts (D197: `POST /hit`, the one endpoint without a token, adds 1 to a day's row of
`aa.page_count`; that login can only read and add to that table; unset, the write login is used).
`ASSISTANT_TOKEN` switches on the record of the AA assistant's questions (D248): the assistant's
server sends it in `x-assistant-token` to `POST /assistant-log` and `/assistant-rating`, which write
`aa.assistant_question` (no name, login or IP address; texts removed after 180 days; never in a
snapshot; only the table's owner may read it). The table is created by a run of the nightly job
with `--ensure-schema`: until then nothing can be recorded, and the page says so. The admin site's
Assistant use page reads it live from `GET /assistant-usage`.
Redeploy with `az webapp deploy -g IMB-CHD-DataScience-EastUS2 -n chd-ds-aa-extract --type zip --src-path <zip>` from a zip of `proxy/` (`server.js`, `package.json`
and `mirror_tables.json`: the proxy will not start without the mirror list).
