/* Extraction + entry proxy for the ds-aa-tracking entry page.
 *
 * The GH Pages site is static and credential-free; this app is the ONE place
 * credentials live (App Service app settings): the Anthropic key and the dev-DB
 * write login. Three fixed-purpose endpoints:
 *
 *   POST /extract    base64 framework PDF -> Claude (hard-coded prompt + forced
 *                    structured-output tool) -> registry fields + windows
 *   GET  /framework  ?iso3=&hazard= -> live version rows + windows + funding
 *                    (what the page diffs extracted values against)
 *   POST /entry      upsert aa.entered_version / entered_window / aa.window_funding
 *                    (entered rows; version totals attributed to the window) for one
 *                    (country, hazard, version); every field change is written
 *                    to aa.entry_audit (old, new, who, when). Replace-set
 *                    semantics per version: the posted windows/funding ARE the
 *                    version's rows. The same transaction upserts the version into
 *                    aa.framework_version (entered values win).
 *
 *   GET  /schema     every aa table + column (types, keys, owner, writable, mirror,
 *                    reads_mirror) — the admin page is populated from this, Django-admin style
 *   GET  /rows       ?table=&limit=&offset=&order=&dir=&q=&f.<col>= -> paged rows
 *   GET  /distinct   ?table=&col= -> distinct values for filter sidebars
 *   POST /save       {table, key|null, row, by} -> UPDATE (key given) or INSERT,
 *                    field-level audit to aa.entry_audit
 *   POST /delete     {table, key, by} -> DELETE one row, audited
 *   GET  /whoami     -> {role}
 *
 *   POST /publish    start the publish workflow with a fresh copy of the database (D164:
 *                    the admin page's "Publish changes"; about 15 minutes to the live site)
 *   GET  /publish    the workflow's recent runs, for the page's status line
 *
 *   GET  /usage      ?since=YYYY-MM-DD -> the open site's daily page counts (aa.page_count) and the
 *                    names of the countries they mention: the admin site's Site usage page, live (D197)
 *   POST /hit        the open site's page counts (D197): {page, event, detail, lang, device,
 *                    referrer} -> + 1 on that day's row of aa.page_count. The one endpoint
 *                    that needs no token (the open pages carry none): it can only add 1 to a
 *                    counter, through its own DB login when COUNT_DB_UID is set (INSERT and
 *                    UPDATE on aa.page_count, nothing else). No IP or identifier is stored.
 *
 *   POST /assistant-log     the AA assistant's server records one question (D248): what was asked,
 *                    what the assistant used, how it went -> one row of aa.assistant_question
 *   POST /assistant-rating  {id, rating, comment, answer} -> the reader's "helpful / not helpful" on
 *                    that row. Both need the assistant's own token (header x-assistant-token =
 *                    ASSISTANT_TOKEN, held by the assistant's server, never by a page); neither
 *                    stores a name, a login or an IP address.
 *   GET  /assistant-usage   ?since=YYYY-MM-DD -> those rows, for the admin site's Assistant use page
 *                    (viewer token), live
 *
 * Two roles, two shared secrets in header x-site-token: SITE_TOKEN (viewer —
 * embedded only in the pages of the admin site (admin/, its own staticrypt
 * password), so "has the admin-site password" = viewer) and EDITOR_TOKEN (editor — never embedded; the pages prompt for it
 * once and keep it in localStorage). Reads need viewer; /extract, /entry, /save
 * and /delete (and POST /publish) need editor. Generic writes are refused on the mirrors (tables another repo
 * copies in from an outside source every day, listed in mirror_tables.json — D154), on the
 * frozen KB-era record and on the append-only audit table.
 * The backtest tables (window, simulated_window_event, version_performance_reported, …) are this repo's
 * since 2026-10-05 and editable here like any other owned table, except simulated_activation and
 * backtest_event, which are regenerated every night from simulated_window_event (D252).
 *
 * Other guards: origin allowlist, model allowlist, size cap, per-IP rate limits.
 * The Anthropic key can never be used for arbitrary requests.
 */
const http = require("http");
const crypto = require("crypto");
const { Pool } = require("pg");

const API_KEY = process.env.ANTHROPIC_API_KEY;
const SITE_TOKEN = process.env.SITE_TOKEN || "";
const EDITOR_TOKEN = process.env.EDITOR_TOKEN || "";   // unset -> SITE_TOKEN also edits (bootstrap only)
// the App Service setting ALLOWED_ORIGINS wins; this default matches it (D258: the open site's
// main address is datascience.unocha.org, whose page counts come from there)
const ALLOWED_ORIGINS = (process.env.ALLOWED_ORIGINS ||
  "https://ocha-dap.github.io,https://datascience.unocha.org").split(",").map((o) => o.trim());
const MODELS = new Set(["claude-opus-5"]);
const MAX_BODY = 45 * 1024 * 1024;
// hit: per address and hour, generous for an office behind one address (each reader sends a view
// and a few panel opens), low enough that one script cannot flood the counts
const RATE = { extract: 20, entry: 60, read: 1200, write: 600, publish: 30, hit: 3000, assistant: 6000, windowMs: 60 * 60 * 1000 };
// the AA assistant's server records its questions with this token (D248); unset -> nothing is recorded
const ASSISTANT_TOKEN = process.env.ASSISTANT_TOKEN || "";
// GitHub: a fine-grained token for this repo only, Actions read and write — it can start the
// publish workflow and read its runs, nothing else. Unset -> the page hides the button.
const GH_TOKEN = process.env.GITHUB_TOKEN || "";
const GH_REPO = (process.env.GITHUB_API || "https://api.github.com") + "/repos/OCHA-DAP/ds-aa-tracking/actions";
// the mirrors (D154): tables and views another repo copies in from an outside source every
// day. mirror_tables.json is the one list (the admin page build and scripts/apply_entries.py
// read it too); a table matching one of its prefixes is a mirror before it is listed
const MIRRORS = require("./mirror_tables.json");
function mirrorOf(t) {
  const own = (o, k) => Object.hasOwn(o, k) ? o[k] : null;
  const source = own(MIRRORS.tables, t) || own(MIRRORS.views, t) ||
    Object.entries(MIRRORS.prefixes).find(([p]) => t.startsWith(p))?.[1];
  return source ? { source, repo: MIRRORS.repo, refresh: MIRRORS.refresh, fix: MIRRORS.fix } : null;
}
// tables the generic /save and /delete refuse besides the mirrors: frozen, or append-only
const READONLY_TABLES = new Set([
  "entry_audit",
  // document registry: content-addressed, written only by scripts/register_documents.py
  "framework_document", "version_document",
  // each document's text, page by page: derived from the file by the nightly job (D228)
  "framework_document_page",
  // the KB-era record, frozen 2026-10-05 (superseded by window_funding / window_activation /
  // activation_funding); the backtest tables the KB used to load are editable here
  "funding_breakdown", "actual_activation", "activation_allocation",
  // the open site's daily counts: written only by POST /hit (D197)
  "page_count",
  // regenerated every night from aa.simulated_window_event by scripts/mirror_backtest.py (D252): an edit
  // here would be undone; the events are edited in simulated_window_event
  "simulated_activation", "backtest_event",
  // the AA assistant's questions: written only by POST /assistant-log and /assistant-rating (D248)
  "assistant_question",
]);
const READONLY_PREFIXES = ["zz_legacy_"];
const TABLE_OWNER = (t) =>
  t.startsWith("zz_legacy_") ? "retired" :
  mirrorOf(t) ? MIRRORS.repo :
  ["funding_breakdown", "actual_activation", "activation_allocation"].includes(t)
    ? "nobody — the frozen KB-era record" : "ds-aa-tracking";
const isReadonly = (t) => READONLY_TABLES.has(t) || READONLY_PREFIXES.some((p) => t.startsWith(p)) || !!mirrorOf(t);
const refusal = (t) => t.mirror
  ? `${t.name} is a mirror and cannot be edited here: ${t.mirror.source}, refreshed ${t.mirror.refresh} by ${t.mirror.repo}. ${t.mirror.fix}`
  : `${t.name} is read-only here (owned by ${t.owner})`;
const hits = new Map();

const pool = process.env.DSCI_AZ_DB_DEV_HOST
  ? new Pool({
      host: process.env.DSCI_AZ_DB_DEV_HOST,
      user: process.env.DSCI_AZ_DB_DEV_UID_WRITE,
      password: process.env.DSCI_AZ_DB_DEV_PW_WRITE,
      database: "postgres",
      ssl: process.env.DB_SSL === "disable" ? false : { rejectUnauthorized: false },  // disable: a local test DB
      max: 3,
    })
  : null;
// POST /hit writes through its own login when one is set (COUNT_DB_UID / COUNT_DB_PW: INSERT and
// UPDATE on aa.page_count only), so the one anonymous endpoint cannot reach anything else even
// through a bug; without one it falls back to the write login above
const countPool = process.env.DSCI_AZ_DB_DEV_HOST && process.env.COUNT_DB_UID
  ? new Pool({
      host: process.env.DSCI_AZ_DB_DEV_HOST,
      user: process.env.COUNT_DB_UID,
      password: process.env.COUNT_DB_PW,
      database: "postgres",
      ssl: process.env.DB_SSL === "disable" ? false : { rejectUnauthorized: false },
      max: 2,
    })
  : pool;

const HAZARDS = new Set(["drought", "flood", "storm", "cholera", "plague", "locusts", "other"]);
const VERSION_RE = /^\d{4}(-\d{2}(-\d{2})?)?$/;
const ISO_RE = /^[A-Z]{3}$/;

const VERSION_FIELDS = ["doc_title", "doc_url", "endorsed_by", "valid_until",
  "valid_until_source", "window_rollup", "supersedes", "note"];
const WINDOW_FIELDS = ["basis", "trigger_statement", "monitoring_period", "note"];

const TOOL = {
  name: "record_framework",
  description:
    "Record the structured fields of an OCHA anticipatory action framework document.",
  input_schema: {
    type: "object",
    properties: {
      country_iso3: { type: "string", description: "ISO 3166-1 alpha-3 of the framework country" },
      country_name: { type: "string" },
      hazard: {
        type: "string",
        enum: ["drought", "flood", "storm", "cholera", "plague", "locusts", "other"],
        description: "Canonical hazard. Tropical cyclone/typhoon/hurricane = storm; dry spells = drought.",
      },
      version_date: { type: "string", description: "Endorsement / version date, YYYY-MM-DD. The date the document was endorsed or finalised, NOT the publication of annexes." },
      doc_title: { type: "string", description: "Full document title as printed" },
      endorsed_by: {
        type: "string", enum: ["erc", "cerf_secretariat", "unknown"],
        description: "erc = endorsed by the Emergency Relief Coordinator (major version / new validity); cerf_secretariat = minor revision approved by the CERF secretariat",
      },
      valid_until: { type: "string", description: "End of validity YYYY-MM-DD if the document states one, else empty" },
      valid_until_source: { type: "string", enum: ["doc-stated", "convention", "inherited", "unknown"] },
      window_rollup: {
        type: "string", enum: ["additive", "exclusive", "capped", "unknown"],
        description: "How window funding relates to the total: additive = every window separately funded and all can activate (total = sum); exclusive = either/or, whichever window triggers draws the shared pot (each window's amount ~ the total); capped = windows could together draw more than the envelope, first to fire draws down.",
      },
      supersedes: { type: "string", description: "Date label (YYYY[-MM[-DD]]) of the previous framework version this document supersedes, if stated" },
      version_funding: {
        type: "array",
        description: "The TOTAL pre-arranged amount per fund as stated in the document (CERF allocation, CBPF contribution, co-financing...).",
        items: {
          type: "object",
          properties: {
            fund: { type: "string", enum: ["cerf", "cbpf", "rhpf", "cofinancing", "other"] },
            financier: { type: "string", description: "Named source when fund is cofinancing/other" },
            total_usd: { type: "number" },
          },
          required: ["fund", "total_usd"],
        },
      },
      windows: {
        type: "array",
        description: "Every activation window / trigger stage defined in the document (readiness and action stages of the same window are ONE window; separate geographic or seasonal windows are separate entries).",
        items: {
          type: "object",
          properties: {
            window_name: { type: "string", description: "e.g. 'Window 1', 'Readiness/Activation', 'Jamuna', 'Gu season'" },
            basis: { type: "string", enum: ["observational", "forecast", "mixed"] },
            trigger_statement: { type: "string", description: "The trigger condition verbatim or near-verbatim from the document, <=600 characters" },
            monitoring_period: { type: "string", description: "e.g. 'April-June', 'dekads 21-26'" },
            funding: {
              type: "array",
              description: "What this window can draw, per fund, if the document splits amounts by window",
              items: {
                type: "object",
                properties: {
                  fund: { type: "string", enum: ["cerf", "cbpf", "rhpf", "cofinancing", "other"] },
                  financier: { type: "string" },
                  amount_usd: { type: "number" },
                },
                required: ["fund", "amount_usd"],
              },
            },
          },
          required: ["window_name", "trigger_statement"],
        },
      },
      note: { type: "string", description: "One-sentence caveat if anything above is uncertain or ambiguous in the document" },
    },
    required: ["country_iso3", "hazard", "version_date", "doc_title", "windows"],
  },
};

const PROMPT =
  "This PDF is (probably) an OCHA/CERF anticipatory action framework document. " +
  "Extract its registry fields with the record_framework tool. Dates as printed in " +
  "the document win over inferred dates; if the endorsement date is absent use the " +
  "document date. Capture EVERY activation window with its trigger statement " +
  "(condensed to the operative condition), the total pre-arranged amount PER FUND, " +
  "per-window amounts where the document splits them, and how window amounts roll " +
  "up to the total (additive / exclusive / capped). Amounts in USD. If the document " +
  "is not a framework document, still fill what you can and say so in `note`.";

function cors(req, res) {
  const origin = req.headers.origin || "";
  if (ALLOWED_ORIGINS.includes(origin)) {
    res.setHeader("Access-Control-Allow-Origin", origin);
    res.setHeader("Access-Control-Allow-Headers", "content-type,x-site-token,x-editor-token");
    res.setHeader("Access-Control-Allow-Methods", "GET,POST,OPTIONS");
    return true;
  }
  return false;
}

function role(req) {
  // viewer: x-site-token == SITE_TOKEN (embedded in the encrypted pages);
  // editor: x-editor-token == EDITOR_TOKEN (prompted for, kept in localStorage)
  const st = req.headers["x-site-token"] || "", et = req.headers["x-editor-token"] || "";
  if (EDITOR_TOKEN) {
    if (et === EDITOR_TOKEN || st === EDITOR_TOKEN) return "editor";
    if (!SITE_TOKEN || st === SITE_TOKEN) return "viewer";
    return null;
  }
  if (!SITE_TOKEN) return "editor";                       // nothing configured (local dev)
  return st === SITE_TOKEN ? "editor" : null;             // bootstrap: one token does both
}

function send(res, code, obj) {
  res.writeHead(code, { "content-type": "application/json" });
  res.end(JSON.stringify(obj));
}

function limited(req, res, kind) {
  const ip = (req.headers["x-forwarded-for"] || req.socket.remoteAddress || "?") + ":" + kind;
  const now = Date.now();
  const rec = (hits.get(ip) || []).filter((t) => now - t < RATE.windowMs);
  if (rec.length >= RATE[kind]) { send(res, 429, { error: "rate limit: try later" }); return true; }
  rec.push(now); hits.set(ip, rec);
  return false;
}
// the rate limiter's memory: addresses not seen for an hour are forgotten (the open pages bring
// many addresses, each kept only while it counts against its limit)
setInterval(() => {
  const now = Date.now();
  for (const [k, rec] of hits) if (!rec.length || now - rec[rec.length - 1] >= RATE.windowMs) hits.delete(k);
}, 10 * 60 * 1000).unref();

function readBody(req, res, max = MAX_BODY) {
  return new Promise((resolve) => {
    let size = 0; const chunks = [];
    req.on("data", (c) => {
      size += c.length;
      if (size > max) { send(res, 413, { error: "body too large" }); req.destroy(); resolve(null); }
      else chunks.push(c);
    });
    req.on("end", () => {
      if (res.writableEnded) return resolve(null);
      try { resolve(JSON.parse(Buffer.concat(chunks).toString())); }
      catch { send(res, 400, { error: "bad JSON" }); resolve(null); }
    });
  });
}

// ------------------------------------------------------------------ /extract
async function extract(req, res) {
  if (!API_KEY) return send(res, 500, { error: "ANTHROPIC_API_KEY not configured" });
  if (limited(req, res, "extract")) return;
  const payload = await readBody(req, res);
  if (!payload) return;
  const model = MODELS.has(payload.model) ? payload.model : "claude-opus-5";
  if (!payload.pdf_base64) return send(res, 400, { error: "pdf_base64 required" });
  const oauth = API_KEY.startsWith("sk-ant-oat");
  const auth = oauth
    ? { authorization: `Bearer ${API_KEY}`, "anthropic-beta": "oauth-2025-04-20" }
    : { "x-api-key": API_KEY };
  try {
    const r = await fetch("https://api.anthropic.com/v1/messages", {
      method: "POST",
      headers: { ...auth, "anthropic-version": "2023-06-01", "content-type": "application/json" },
      body: JSON.stringify({
        model,
        max_tokens: 8192,
        ...(oauth ? { system: "You are Claude Code, Anthropic's official CLI for Claude." } : {}),
        tools: [TOOL],
        tool_choice: { type: "tool", name: "record_framework" },
        messages: [{
          role: "user",
          content: [
            { type: "document", source: { type: "base64", media_type: "application/pdf", data: payload.pdf_base64 } },
            { type: "text", text: PROMPT },
          ],
        }],
      }),
    });
    const out = await r.json();
    if (!r.ok) return send(res, 502, { error: out.error?.message || `upstream ${r.status}` });
    const tool = (out.content || []).find((b) => b.type === "tool_use");
    if (!tool) return send(res, 502, { error: "no structured output returned" });
    send(res, 200, { ok: true, data: tool.input, model, usage: out.usage });
  } catch (e) {
    send(res, 502, { error: String(e.message || e) });
  }
}

// ---------------------------------------------------------------- /framework
async function framework(req, res, q) {
  if (!pool) return send(res, 500, { error: "DB not configured" });
  if (limited(req, res, "read")) return;
  const iso3 = (q.get("iso3") || "").toUpperCase(), hazard = q.get("hazard") || "";
  if (!ISO_RE.test(iso3) || !HAZARDS.has(hazard))
    return send(res, 400, { error: "iso3 and hazard required" });
  const key = [iso3, hazard];
  try {
    const [versions, windows, wfunding, vfunding, entered] = await Promise.all([
      pool.query(
        `SELECT version, kb_framework, kb_status, valid_from::text, valid_until::text,
                valid_until_source, endorsed_by, supersedes, window_rollup,
                prearranged_usd_doc, doc_title, doc_url, source, note
         FROM aa.framework_version WHERE country_iso3=$1 AND hazard=$2
         ORDER BY valid_from NULLS LAST`, key),
      pool.query(
        `SELECT version, window_name, basis, trigger_statement, monitoring_period, note,
                entered_by, entered_at::text
         FROM aa.entered_window WHERE country_iso3=$1 AND hazard=$2
         ORDER BY version, window_name`, key),
      pool.query(
        `SELECT version, window_name, coalesce(fund_code, 'cofinancing') AS fund_code, financier,
                amount_usd, provenance
         FROM aa.window_funding
         WHERE country_iso3=$1 AND hazard=$2 AND agency IS NULL AND sector IS NULL
           AND window_name NOT IN ('single','unattributed')`, key),
      pool.query(
        `SELECT version, coalesce(fund_code, 'cofinancing') AS fund_code, financier,
                total_usd
         FROM aa.v_version_funding WHERE country_iso3=$1 AND hazard=$2`, key),
      pool.query(
        `SELECT version, doc_title, doc_url, endorsed_by, valid_until::text,
                valid_until_source, window_rollup, supersedes, note, entered_by,
                entered_at::text
         FROM aa.entered_version WHERE country_iso3=$1 AND hazard=$2`, key),
    ]);
    // KB trigger-performance windows (re-keyed post-cutover); absent pre-cutover
    let kbWindows = [];
    try {
      kbWindows = (await pool.query(
        `SELECT version, window_name, basis, allocation_usd, all_in
         FROM aa.window WHERE country_iso3=$1 AND hazard=$2`, key)).rows;
    } catch (e) { /* pre-cutover shape; ignore */ }
    send(res, 200, {
      ok: true,
      versions: versions.rows, entered_versions: entered.rows,
      windows: windows.rows, kb_windows: kbWindows,
      window_funding: wfunding.rows, version_funding: vfunding.rows,
    });
  } catch (e) {
    send(res, 502, { error: String(e.message || e) });
  }
}

// -------------------------------------------------------------------- /entry
function cleanFunding(rows, withWindow) {
  return (rows || [])
    .map((f) => ({
      window_name: withWindow ? String(f.window_name || "").trim() : undefined,
      fund_code: String(f.fund_code || "").trim().toLowerCase(),
      financier: f.financier ? String(f.financier).trim() : null,
      amount: f.amount_usd ?? f.total_usd,
    }))
    .filter((f) => f.fund_code && f.amount != null && isFinite(f.amount)
      && (!withWindow || f.window_name));
}

async function entry(req, res) {
  if (!pool) return send(res, 500, { error: "DB not configured" });
  if (limited(req, res, "entry")) return;
  const p = await readBody(req, res);
  if (!p) return;
  const iso3 = String(p.country_iso3 || "").toUpperCase();
  const hazard = String(p.hazard || "");
  const version = String(p.version || "").trim();
  const by = String(p.entered_by || "").trim();
  if (!ISO_RE.test(iso3)) return send(res, 400, { error: "bad country_iso3" });
  if (!HAZARDS.has(hazard)) return send(res, 400, { error: "bad hazard" });
  if (!VERSION_RE.test(version)) return send(res, 400, { error: "bad version (YYYY[-MM[-DD]])" });
  if (!by) return send(res, 400, { error: "entered_by required" });
  const key = [iso3, hazard, version];
  const rowKey = key.join("/");
  const audits = [];
  const audit = (table, rk, field, oldV, newV) => {
    const o = oldV == null ? null : String(oldV), n = newV == null ? null : String(newV);
    if (o !== n) audits.push([by, table, rk, field, o, n]);
  };

  const client = await pool.connect();
  try {
    await client.query("BEGIN");
    // --- entered_version upsert with field-level audit
    const vf = {};
    for (const f of VERSION_FIELDS) {
      let v = p.version_fields ? p.version_fields[f] : undefined;
      if (v === "" || v === undefined) v = null;
      vf[f] = v;
    }
    const old = await client.query(
      `SELECT * FROM aa.entered_version
       WHERE country_iso3=$1 AND hazard=$2 AND version=$3`, key);
    const oldRow = old.rows[0] || {};
    for (const f of VERSION_FIELDS)
      audit("entered_version", rowKey, f,
        f === "valid_until" && oldRow[f] ? String(oldRow[f]).slice(0, 10) : oldRow[f],
        vf[f]);
    await client.query(
      `INSERT INTO aa.entered_version (country_iso3, hazard, version,
          doc_title, doc_url, endorsed_by, valid_until, valid_until_source,
          window_rollup, supersedes, note, entered_by)
       VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
       ON CONFLICT (country_iso3, hazard, version) DO UPDATE SET
          doc_title=$4, doc_url=$5, endorsed_by=$6, valid_until=$7,
          valid_until_source=$8, window_rollup=$9, supersedes=$10, note=$11,
          entered_by=$12, entered_at=now()`,
      [...key, vf.doc_title, vf.doc_url, vf.endorsed_by, vf.valid_until,
       vf.valid_until_source, vf.window_rollup, vf.supersedes, vf.note, by]);

    // --- merge into the registry, same transaction (DB-first: visible immediately).
    //     source='entered' only on a brand-new row — it records the first sighting;
    //     valid_from on insert = the version label padded to a date.
    const vfrom = version.length === 4 ? `${version}-01-01` : version.length === 7 ? `${version}-01` : version;
    await client.query(
      `INSERT INTO aa.framework_version (country_iso3, hazard, version, valid_from,
          doc_title, doc_url, endorsed_by, valid_until, valid_until_source,
          window_rollup, supersedes, note, source)
       VALUES ($1,$2,$3,$4::date,$5,$6,$7,$8::date,$9,$10,$11,$12,'entered')
       ON CONFLICT (country_iso3, hazard, version) DO UPDATE SET
          doc_title = COALESCE(EXCLUDED.doc_title, aa.framework_version.doc_title),
          doc_url = COALESCE(EXCLUDED.doc_url, aa.framework_version.doc_url),
          endorsed_by = COALESCE(EXCLUDED.endorsed_by, aa.framework_version.endorsed_by),
          valid_until = COALESCE(EXCLUDED.valid_until, aa.framework_version.valid_until),
          valid_until_source = COALESCE(EXCLUDED.valid_until_source, aa.framework_version.valid_until_source),
          window_rollup = COALESCE(EXCLUDED.window_rollup, aa.framework_version.window_rollup),
          supersedes = COALESCE(EXCLUDED.supersedes, aa.framework_version.supersedes),
          note = COALESCE(EXCLUDED.note, aa.framework_version.note),
          updated_at = now()`,
      [...key, vfrom, vf.doc_title, vf.doc_url, vf.endorsed_by, vf.valid_until,
       vf.valid_until_source, vf.window_rollup, vf.supersedes, vf.note]);

    // --- windows: replace-set with per-field audit
    const oldWin = (await client.query(
      `SELECT * FROM aa.entered_window
       WHERE country_iso3=$1 AND hazard=$2 AND version=$3`, key)).rows;
    const newWin = (p.windows || [])
      .map((w) => ({ ...w, window_name: String(w.window_name || "").trim() }))
      .filter((w) => w.window_name);
    const oldByName = Object.fromEntries(oldWin.map((w) => [w.window_name, w]));
    const newNames = new Set(newWin.map((w) => w.window_name));
    for (const w of oldWin)
      if (!newNames.has(w.window_name))
        audit("entered_window", `${rowKey}/${w.window_name}`, "window", w.window_name, null);
    for (const w of newWin) {
      const o = oldByName[w.window_name] || {};
      if (!oldByName[w.window_name])
        audit("entered_window", `${rowKey}/${w.window_name}`, "window", null, w.window_name);
      for (const f of WINDOW_FIELDS)
        audit("entered_window", `${rowKey}/${w.window_name}`, f, o[f], w[f] || null);
    }
    await client.query(
      `DELETE FROM aa.entered_window
       WHERE country_iso3=$1 AND hazard=$2 AND version=$3`, key);
    for (const w of newWin)
      await client.query(
        `INSERT INTO aa.entered_window (country_iso3, hazard, version, window_name,
            basis, trigger_statement, monitoring_period, note, entered_by)
         VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)`,
        [...key, w.window_name, w.basis || null, w.trigger_statement || null,
         w.monitoring_period || null, w.note || null, by]);

    // --- funding: ALL of it hangs off the window (aa.window_funding). The page's rows
    //     for this version with provenance 'entered' are a replace-set. Per-fund version
    //     totals are attributed to the single window when there is one, else parked on
    //     the 'unattributed' sentinel (a curation queue) — never stored as version rows.
    const fundKind = (fc) => (fc === "cofinancing" || fc === "other") ? "cofinancing" : "prearranged";
    const oldWF = (await client.query(
      `SELECT * FROM aa.window_funding
       WHERE country_iso3=$1 AND hazard=$2 AND version=$3 AND provenance='entered'
         AND agency IS NULL AND sector IS NULL`, key)).rows;
    const newWF = cleanFunding(p.window_funding, true).filter((f) => newNames.has(f.window_name));
    const single = newWin.length === 1 ? newWin[0].window_name : (newWin.length === 0 ? "single" : "unattributed");
    const newVF = cleanFunding(p.version_funding, false)
      .filter((f) => !newWF.some((w) => w.fund_code === f.fund_code))   // window rows win
      .map((f) => ({ ...f, window_name: single }));
    const all = [...newWF, ...newVF];
    const wfKey = (f) => `${f.window_name}|${f.fund_code}|${f.financier || ""}`;
    const oldBy = Object.fromEntries(oldWF.map((f) => [wfKey({window_name: f.window_name, fund_code: f.fund_code || "cofinancing", financier: f.financier}), f]));
    const newKeys = new Set(all.map(wfKey));
    for (const f of oldWF) {
      const k = wfKey({window_name: f.window_name, fund_code: f.fund_code || "cofinancing", financier: f.financier});
      if (!newKeys.has(k)) audit("window_funding", `${rowKey}/${f.window_name}/${f.fund_code || "cofinancing"}`, "amount_usd", f.amount_usd, null);
    }
    for (const f of all)
      audit("window_funding", `${rowKey}/${f.window_name}/${f.fund_code}`, "amount_usd",
        (oldBy[wfKey(f)] || {}).amount_usd, f.amount);
    await client.query(
      `DELETE FROM aa.window_funding
       WHERE country_iso3=$1 AND hazard=$2 AND version=$3 AND provenance='entered'
         AND agency IS NULL AND sector IS NULL`, key);
    for (const f of all) {
      const kind = fundKind(f.fund_code);
      await client.query(
        `INSERT INTO aa.window_funding (country_iso3, hazard, version, window_name, kind,
            fund_code, financier, amount_usd, provenance, source)
         VALUES ($1,$2,$3,$4,$5,$6,$7,$8,'entered',$9)
         ON CONFLICT DO NOTHING`,
        [...key, f.window_name, kind, kind === "cofinancing" ? null : f.fund_code,
         f.financier, f.amount, `entered:${by}`]);
    }

    for (const a of audits)
      await client.query(
        `INSERT INTO aa.entry_audit (entered_by, table_name, row_key, field, old_value, new_value)
         VALUES ($1,$2,$3,$4,$5,$6)`, a);
    await client.query("COMMIT");
    send(res, 200, { ok: true, changes: audits.length,
      saved: { windows: newWin.length, window_funding: newWF.length, version_funding: newVF.length, unattributed: newVF.filter((f) => f.window_name === 'unattributed').length } });
  } catch (e) {
    await client.query("ROLLBACK").catch(() => {});
    send(res, 502, { error: String(e.message || e) });
  } finally {
    client.release();
  }
}

// ------------------------------------------------------ generic admin (CRUD)
// Schema cache: every base table / view in aa with columns and key columns. The
// admin page is populated from this, so new tables and columns show up on their
// own. Identifiers are only ever taken from this cache (never from the request).
let SCHEMA = null, schemaAt = 0;
const IDENT = /^[a-z_][a-z0-9_]*$/;
const q = (id) => '"' + id.replace(/"/g, '""') + '"';
async function schema(force) {
  if (SCHEMA && !force && Date.now() - schemaAt < 60_000) return SCHEMA;
  const cols = (await pool.query(
    `SELECT c.table_name, c.column_name, c.data_type, c.udt_name, c.is_nullable = 'YES' AS nullable,
            c.column_default, c.ordinal_position, t.table_type
     FROM information_schema.columns c
     JOIN information_schema.tables t USING (table_schema, table_name)
     WHERE c.table_schema = 'aa' ORDER BY c.table_name, c.ordinal_position`)).rows;
  const keys = (await pool.query(
    `SELECT c.conrelid::regclass::text AS tbl, c.contype,
            array_agg(a.attname::text ORDER BY k.ord)::text[] AS cols
     FROM pg_constraint c
     JOIN pg_namespace n ON n.oid = c.connamespace
     JOIN LATERAL unnest(c.conkey) WITH ORDINALITY AS k(attnum, ord) ON true
     JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.attnum
     WHERE n.nspname = 'aa' AND c.contype IN ('p','u')
     GROUP BY 1, 2, c.oid ORDER BY (c.contype = 'p') DESC`)).rows;
  const counts = (await pool.query(
    `SELECT relname, n_live_tup FROM pg_stat_user_tables WHERE schemaname = 'aa'`)).rows;
  const nrows = Object.fromEntries(counts.map((r) => [r.relname, Number(r.n_live_tup)]));
  // what each view reads (tables and views), from the rewrite rules: unlike
  // information_schema.view_table_usage, this is not limited to tables our login owns
  const uses = (await pool.query(
    `SELECT DISTINCT v.relname AS view, u.relname AS used
     FROM pg_rewrite r
     JOIN pg_class v ON v.oid = r.ev_class
     JOIN pg_namespace vn ON vn.oid = v.relnamespace
     JOIN pg_depend d ON d.classid = 'pg_rewrite'::regclass AND d.objid = r.oid
                     AND d.refclassid = 'pg_class'::regclass
     JOIN pg_class u ON u.oid = d.refobjid
     JOIN pg_namespace un ON un.oid = u.relnamespace
     WHERE vn.nspname = 'aa' AND un.nspname = 'aa' AND u.oid <> v.oid`)).rows;
  const usedBy = {};
  for (const u of uses) (usedBy[u.view] ??= []).push(u.used);
  const tables = {};
  for (const c of cols) {
    const t = (tables[c.table_name] ??= {
      name: c.table_name, kind: c.table_type === "VIEW" ? "view" : "table", columns: [],
      key: null, key_type: null, owner: TABLE_OWNER(c.table_name),
      writable: false, n_rows: nrows[c.table_name] ?? null,
      mirror: mirrorOf(c.table_name), reads_mirror: [],
    });
    t.columns.push({
      name: c.column_name, type: c.data_type, udt: c.udt_name, nullable: c.nullable,
      has_default: c.column_default != null,
      generated: /identity|nextval/i.test(c.column_default || "") || c.column_name === "updated_at",
    });
  }
  for (const k of keys) {
    const name = k.tbl.replace(/^aa\./, "").replace(/^"|"$/g, "");
    const t = tables[name];
    if (t && !t.key) { t.key = k.cols; t.key_type = k.contype === "p" ? "primary" : "unique"; }
  }
  for (const t of Object.values(tables))
    t.writable = t.kind === "table" && !!t.key && !isReadonly(t.name);
  // a view of ours reads a mirror directly or through other views: name the mirror tables
  const mirrorsUnder = (name, seen = new Set()) => {
    if (seen.has(name)) return [];
    seen.add(name);
    return (usedBy[name] || []).flatMap((u) => mirrorOf(u) && !Object.hasOwn(MIRRORS.views, u) ? [u] : mirrorsUnder(u, seen));
  };
  for (const t of Object.values(tables))
    if (t.kind === "view" && !t.mirror) t.reads_mirror = [...new Set(mirrorsUnder(t.name))].sort();
  SCHEMA = tables; schemaAt = Date.now();
  return SCHEMA;
}
function tableOf(sch, name, res) {
  const t = name && IDENT.test(name) ? sch[name] : null;
  if (!t) { send(res, 404, { error: "unknown table" }); return null; }
  return t;
}
const colOf = (t, name) => t.columns.find((c) => c.name === name) || null;
const rowKey = (t, row) => (t.key || []).map((k) => row[k] == null ? "" : String(row[k])).join("/");

async function adminSchema(req, res, qs) {
  if (limited(req, res, "read")) return;
  try { send(res, 200, { ok: true, role: role(req), tables: Object.values(await schema(qs.get("refresh") === "1")) }); }
  catch (e) { send(res, 502, { error: String(e.message || e) }); }
}

async function adminRows(req, res, qs) {
  if (limited(req, res, "read")) return;
  try {
    const sch = await schema(); const t = tableOf(sch, qs.get("table"), res); if (!t) return;
    const limit = Math.min(Math.max(parseInt(qs.get("limit") || "100", 10) || 100, 1), 500);
    const offset = Math.max(parseInt(qs.get("offset") || "0", 10) || 0, 0);
    const where = [], params = [];
    const search = (qs.get("q") || "").trim();
    if (search) {
      const textCols = t.columns.filter((c) => c.type === "text").map((c) => q(c.name));
      if (textCols.length) { params.push("%" + search + "%"); where.push("(" + textCols.map((c) => `${c} ILIKE $${params.length}`).join(" OR ") + ")"); }
    }
    for (const [k, v] of qs.entries()) {
      if (!k.startsWith("f.")) continue;
      const c = colOf(t, k.slice(2)); if (!c) continue;
      if (v === "∅") where.push(`${q(c.name)} IS NULL`);
      else { params.push(v); where.push(`${q(c.name)}::text = $${params.length}`); }
    }
    const W = where.length ? " WHERE " + where.join(" AND ") : "";
    const oc = colOf(t, qs.get("order") || "") || (t.key ? colOf(t, t.key[0]) : t.columns[0]);
    const dir = qs.get("dir") === "desc" ? "DESC" : "ASC";
    const order = oc ? ` ORDER BY ${q(oc.name)} ${dir} NULLS LAST` : "";
    const sel = t.columns.map((c) =>
      c.type === "date" ? `${q(c.name)}::text AS ${q(c.name)}`
      : c.type.startsWith("timestamp") ? `to_char(${q(c.name)} AT TIME ZONE 'UTC','YYYY-MM-DD HH24:MI') AS ${q(c.name)}`
      : q(c.name)).join(", ");
    const [rows, total] = await Promise.all([
      pool.query(`SELECT ${sel} FROM aa.${q(t.name)}${W}${order} LIMIT ${limit} OFFSET ${offset}`, params),
      pool.query(`SELECT count(*)::int AS n FROM aa.${q(t.name)}${W}`, params),
    ]);
    send(res, 200, { ok: true, rows: rows.rows, total: total.rows[0].n, limit, offset });
  } catch (e) { send(res, 502, { error: String(e.message || e) }); }
}

async function adminDistinct(req, res, qs) {
  if (limited(req, res, "read")) return;
  try {
    const sch = await schema(); const t = tableOf(sch, qs.get("table"), res); if (!t) return;
    const c = colOf(t, qs.get("col") || ""); if (!c) return send(res, 404, { error: "unknown column" });
    const r = await pool.query(
      `SELECT ${q(c.name)}::text AS v, count(*)::int AS n FROM aa.${q(t.name)}
       GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 41`);
    send(res, 200, { ok: true, values: r.rows, truncated: r.rows.length > 40 });
  } catch (e) { send(res, 502, { error: String(e.message || e) }); }
}

// coerce form values: '' -> NULL; booleans; everything else is cast by Postgres
function coerce(c, v) {
  if (v === undefined) return undefined;
  if (v === null || v === "") return null;
  if (c.type === "boolean") return v === true || v === "true" || v === "t" || v === "1";
  return String(v);
}

async function adminSave(req, res) {
  if (limited(req, res, "write")) return;
  const p = await readBody(req, res); if (!p) return;
  const by = String(p.by || "").trim();
  if (!by) return send(res, 400, { error: "'by' (your name) is required" });
  const client = await pool.connect();
  try {
    const sch = await schema(); const t = tableOf(sch, p.table, res); if (!t) return;
    if (!t.writable) return send(res, 403, { error: refusal(t) });
    const row = p.row && typeof p.row === "object" ? p.row : {};
    const editable = t.columns.filter((c) => !c.generated);
    await client.query("BEGIN");
    let key = p.key && typeof p.key === "object" ? p.key : null, oldRow = null;
    if (key) {
      const kc = t.key.map((k, i) => `${q(k)}::text = $${i + 1}`).join(" AND ");
      const cur = await client.query(`SELECT * FROM aa.${q(t.name)} WHERE ${kc}`, t.key.map((k) => String(key[k] ?? "")));
      if (!cur.rows.length) { await client.query("ROLLBACK"); return send(res, 404, { error: "row not found" }); }
      oldRow = cur.rows[0];
    }
    const audits = [], sets = [], params = [];
    const norm = (v) => v == null ? null : v instanceof Date ? v.toISOString().slice(0, 10) : String(v);
    for (const c of editable) {
      if (!(c.name in row)) continue;
      const v = coerce(c, row[c.name]);
      if (oldRow ? norm(oldRow[c.name]) === norm(v) : v === null) continue;   // no-op: skip
      params.push(v); sets.push(`${q(c.name)} = $${params.length}`);
      audits.push([by, t.name, "", c.name, oldRow ? norm(oldRow[c.name]) : null, norm(v)]);
    }
    let saved;
    if (oldRow) {
      if (!sets.length) { await client.query("ROLLBACK"); return send(res, 200, { ok: true, changes: 0, key }); }
      if (colOf(t, "updated_at")) sets.push("updated_at = now()");
      const kc = t.key.map((k) => { params.push(String(key[k] ?? "")); return `${q(k)}::text = $${params.length}`; }).join(" AND ");
      saved = (await client.query(`UPDATE aa.${q(t.name)} SET ${sets.join(", ")} WHERE ${kc} RETURNING *`, params)).rows[0];
    } else {
      const cols = editable.filter((c) => c.name in row && coerce(c, row[c.name]) !== null);
      if (!cols.length) { await client.query("ROLLBACK"); return send(res, 400, { error: "empty row" }); }
      const vals = cols.map((c) => coerce(c, row[c.name]));
      saved = (await client.query(
        `INSERT INTO aa.${q(t.name)} (${cols.map((c) => q(c.name)).join(", ")})
         VALUES (${cols.map((_, i) => `$${i + 1}`).join(", ")}) RETURNING *`, vals)).rows[0];
    }
    const rk = rowKey(t, saved);
    for (const a of audits) {
      a[2] = rk;
      await client.query(
        `INSERT INTO aa.entry_audit (entered_by, table_name, row_key, field, old_value, new_value)
         VALUES ($1,$2,$3,$4,$5,$6)`, a);
    }
    if (!oldRow)
      await client.query(
        `INSERT INTO aa.entry_audit (entered_by, table_name, row_key, field, old_value, new_value)
         VALUES ($1,$2,$3,'(row)',NULL,'created')`, [by, t.name, rk]);
    await client.query("COMMIT");
    send(res, 200, { ok: true, changes: audits.length, key: Object.fromEntries(t.key.map((k) => [k, saved[k]])), row: saved });
  } catch (e) {
    await client.query("ROLLBACK").catch(() => {});
    send(res, 400, { error: String(e.message || e) });
  } finally { client.release(); }
}

async function adminDelete(req, res) {
  if (limited(req, res, "write")) return;
  const p = await readBody(req, res); if (!p) return;
  const by = String(p.by || "").trim();
  if (!by) return send(res, 400, { error: "'by' (your name) is required" });
  const client = await pool.connect();
  try {
    const sch = await schema(); const t = tableOf(sch, p.table, res); if (!t) return;
    if (!t.writable) return send(res, 403, { error: refusal(t) });
    const key = p.key && typeof p.key === "object" ? p.key : null;
    if (!key) return send(res, 400, { error: "key required" });
    const kc = t.key.map((k, i) => `${q(k)}::text = $${i + 1}`).join(" AND ");
    const params = t.key.map((k) => String(key[k] ?? ""));
    await client.query("BEGIN");
    const gone = (await client.query(`DELETE FROM aa.${q(t.name)} WHERE ${kc} RETURNING *`, params)).rows;
    if (gone.length !== 1) { await client.query("ROLLBACK"); return send(res, gone.length ? 409 : 404, { error: gone.length ? "key matches several rows" : "row not found" }); }
    await client.query(
      `INSERT INTO aa.entry_audit (entered_by, table_name, row_key, field, old_value, new_value)
       VALUES ($1,$2,$3,'(row)',$4,'deleted')`, [by, t.name, rowKey(t, gone[0]), JSON.stringify(gone[0]).slice(0, 4000)]);
    await client.query("COMMIT");
    send(res, 200, { ok: true });
  } catch (e) {
    await client.query("ROLLBACK").catch(() => {});
    send(res, 400, { error: String(e.message || e) });
  } finally { client.release(); }
}

// ------------------------------------------------------------------ /publish
// The site is static pages built from a copy of the database that Databricks takes every
// night (D17), so an edit made here reaches the site the next morning. "Publish changes"
// (D164) starts the publish workflow with fresh_snapshot: Databricks copies the database
// first, then the site is rebuilt. publish.yml's concurrency group runs one at a time and
// keeps only the newest waiting run, so a second press never doubles the work.
const COPY_START = "Start a fresh copy of the database (Databricks)";   // publish.yml step names
const COPY_WAIT = "Wait for the fresh copy of the database";
const BUTTON_RUN = "Publish changes";                                   // publish.yml run-name
async function gh(path, opts = {}) {
  const r = await fetch(GH_REPO + path, { ...opts, headers: {
    authorization: `Bearer ${GH_TOKEN}`, accept: "application/vnd.github+json",
    "x-github-api-version": "2022-11-28", "user-agent": "ds-aa-tracking-proxy", ...(opts.headers || {}) } });
  if (!r.ok) throw new Error(`GitHub said ${r.status}: ${(await r.text()).slice(0, 200)}`);
  return r.status === 204 ? null : r.json();
}
let publishSeen = { at: 0, body: null };   // every open admin page polls: ask GitHub at most every 8 s
let publishAsked = 0;                       // GitHub lists a dispatched run a few seconds late
async function publishRuns() {
  if (Date.now() - publishSeen.at < 8000) return publishSeen.body;
  const { workflow_runs } = await gh("/workflows/publish.yml/runs?per_page=10");
  const runs = workflow_runs.map((w) => ({
    id: w.id, status: w.status, conclusion: w.conclusion, event: w.event, url: w.html_url,
    fresh: w.event === "workflow_dispatch" && (w.display_title || "").startsWith(BUTTON_RUN),
    queued_at: w.created_at, started_at: w.run_started_at, finished_at: w.status === "completed" ? w.updated_at : null,
  }));
  // a running publish: copying the database, or building the site (the steps say which)
  for (const run of runs.filter((x) => x.status === "in_progress")) {
    const steps = ((await gh(`/runs/${run.id}/jobs`)).jobs[0] || {}).steps || [];
    const wait = steps.find((st) => st.name === COPY_WAIT), start = steps.find((st) => st.name === COPY_START);
    run.phase = !run.fresh || wait?.status === "completed" ? "building"
      : start?.status === "completed" ? "copying" : "starting";
  }
  publishSeen = { at: Date.now(), body: { ok: true, configured: true, runs } };
  return publishSeen.body;
}
async function publishStatus(req, res) {
  if (!GH_TOKEN) return send(res, 200, { ok: true, configured: false });
  try { send(res, 200, await publishRuns()); }
  catch (e) { send(res, 502, { error: String(e.message || e) }); }
}
async function publishStart(req, res) {
  if (limited(req, res, "publish")) return;
  if (!GH_TOKEN) return send(res, 503, { error: "publishing from this page is not set up (the proxy has no GITHUB_TOKEN)" });
  try {
    // a fresh run still waiting to start will copy the database after this edit anyway
    publishSeen.at = 0;
    const waiting = (await publishRuns()).runs.find((x) => x.fresh && x.status !== "completed" && x.status !== "in_progress");
    if (waiting || Date.now() - publishAsked < 30000) return send(res, 200, { ok: true, started: false, waiting: true });
    await gh("/workflows/publish.yml/dispatches", { method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ ref: "main", inputs: { fresh_snapshot: "true" } }) });
    publishAsked = Date.now(); publishSeen.at = 0;
    send(res, 200, { ok: true, started: true });
  } catch (e) { send(res, 502, { error: String(e.message || e) }); }
}

// --------------------------------------------------------------------- /hit
// The open site's page counts (D197). The page sends one small JSON per event with
// navigator.sendBeacon (text/plain, so no preflight); the answer is never read. Everything is
// checked against a fixed shape and anything else is refused, so the table holds only what the
// open pages send. Bots that say so are not counted.
const HIT_DETAIL = {
  view: /^([A-Z]{3}(\/[a-z]+)?)?$/,                 // the map's ISO/hazard of a deep link, or ''
  panel: /^[A-Z]{3}(\/[a-z]+)?$/,                   // the map's country or framework opened
  lang: /^(en|fr|es)$/,                             // the language switched to
  download: /^[A-Za-z0-9._-]{1,100}$/,              // a file of the site
  out: /^[a-z0-9.-]+\.[a-z]{2,}(\/[^\s]{0,150})?$/i,  // host/path of a link followed out
};
const BOT_UA = /bot|crawl|spider|slurp|headless|lighthouse|preview|monitor|curl|wget|python|node-fetch/i;
async function hit(req, res) {
  const done = (code) => { res.writeHead(code); res.end(); };
  if (!ALLOWED_ORIGINS.includes(req.headers.origin || "")) return done(403);
  if (limited(req, res, "hit")) return;
  const b = await readBody(req, res, 2048);
  if (!b) return;
  if (BOT_UA.test(req.headers["user-agent"] || "")) return done(204);
  const s = (x) => (typeof x === "string" ? x : "");
  const page = s(b.page), event = s(b.event), detail = s(b.detail), lang = s(b.lang) || "en";
  const device = s(b.device), referrer = event === "view" ? s(b.referrer).toLowerCase() : "";
  if (!/^[a-z0-9-]{1,60}\.html$/.test(page) || !Object.hasOwn(HIT_DETAIL, event) || !HIT_DETAIL[event].test(detail)
      || !/^(en|fr|es)$/.test(lang) || !/^(phone|desktop)$/.test(device)
      || !/^([a-z0-9-]{1,63}\.)*[a-z0-9-]{1,63}$|^$/.test(referrer) || referrer.length > 100)
    return send(res, 400, { error: "not a page count" });
  if (!countPool) return send(res, 500, { error: "DB not configured" });
  try {
    await countPool.query(
      `INSERT INTO aa.page_count AS c (day, page, event, detail, lang, device, referrer, n)
       VALUES ((now() AT TIME ZONE 'UTC')::date, $1, $2, $3, $4, $5, $6, 1)
       ON CONFLICT (day, page, event, detail, lang, device, referrer) DO UPDATE SET n = c.n + 1`,
      [page, event, detail, lang, device, referrer]);
    done(204);
  } catch (e) {
    console.error("hit:", e.message);
    send(res, 500, { error: "not counted" });
  }
}

// -------------------------------------------------------------------- /usage
// The admin site's Site usage page reads the counts here, live, with the viewer token (D197):
// the day rows (page names without '.html', as the page embeds its fallback copy) and the
// country names the map's details mention. Daily totals only: nothing here identifies a reader.
async function usage(req, res, qs) {
  if (limited(req, res, "read")) return;
  const since = qs.get("since") || "";
  if (since && !/^\d{4}-\d{2}-\d{2}$/.test(since)) return send(res, 400, { error: "since: YYYY-MM-DD" });
  try {
    const at = new Date().toISOString();
    if (!(await pool.query("SELECT to_regclass('aa.page_count') IS NOT NULL AS ok")).rows[0].ok)
      return send(res, 200, { ok: true, rows: [], names: {}, at });
    const r = await pool.query(
      `SELECT day::text AS day, page, event, detail, lang, device, referrer, n::int AS n FROM aa.page_count
       ${since ? "WHERE day >= $1::date" : ""} ORDER BY day LIMIT 500000`, since ? [since] : []);
    const isos = [...new Set(r.rows.map((x) => x.detail.split("/")[0]).filter((x) => /^[A-Z]{3}$/.test(x)))];
    const nm = isos.length ? await pool.query(
      "SELECT country_iso3, max(country_name) AS name FROM aa.country_hazard WHERE country_iso3 = ANY($1) GROUP BY 1",
      [isos]) : { rows: [] };
    send(res, 200, { ok: true, at,
      rows: r.rows.map((x) => [x.day, x.page.replace(/\.html$/, ""), x.event, x.detail, x.lang, x.device, x.referrer, x.n]),
      names: Object.fromEntries(nm.rows.map((x) => [x.country_iso3, x.name])) });
  } catch (e) { send(res, 502, { error: String(e.message || e) }); }
}

// ------------------------------------------------- /assistant-log, /assistant-rating, /assistant-usage
// The AA assistant's questions (D248). The assistant's own server sends one record when an answer
// ends and one when the reader rates it; a page never calls these. Every field is checked against
// a fixed shape. Nothing identifies a reader: no name, login or IP address is read or stored.
// Texts older than A_KEEP_DAYS are removed here, at most once an hour, as records come in.
const A_KEEP_DAYS = 180;          // = schema.ASSISTANT_KEEP_DAYS: change them together
const A_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const A_OUTCOMES = new Set(["answered", "no_answer", "error", "limit", "timeout", "stopped"]);
const A_HAZARDS = [
  ["drought", /\bdroughts?\b|s[ée]cheresse|sequ[ií]a/i],
  ["flood", /\bflood(s|ing)?\b|inondation|inundaci/i],
  ["storm", /\bstorms?\b|cyclone|hurricane|typhoon|ouragan|hurac[aá]n|cicl[oó]n|temp[êe]te|tormenta/i],
  ["cholera", /chol[ée]ra|c[oó]lera/i],
  ["plague", /\bplague\b|\bpeste\b/i],
  ["locusts", /locusts?\b|criquet|langosta/i],
  ["food_insecurity", /food[ _]insecurity|ins[ée]curit[ée] alimentaire|inseguridad alimentaria/i],
];
// names people type that the tracker's own country names do not contain
const A_ALIASES = { COD: /(^|[^\p{L}])(?:DRC|RDC|democratic republic of (?:the )?congo|DR Congo)(?=$|[^\p{L}])/giu };
function assistantAuth(req) {
  const t = req.headers["x-assistant-token"];
  if (!ASSISTANT_TOKEN || typeof t !== "string" || !t) return false;
  const h = (x) => crypto.createHash("sha256").update(x).digest();
  return crypto.timingSafeEqual(h(t), h(ASSISTANT_TOKEN));
}
// the countries the tracker has, longest name first, and the names of its tables and views:
// re-read hourly
let aKnown = { at: 0, countries: [], relations: new Set() };
const A_OPEN = ["frameworks", "versions", "activations", "prearranged_funding", "cofinancing", "funds"].map((x) => "open." + x);
const aFold = (x) => x.normalize("NFD").replace(/[̀-ͯ]/g, "");      // accents off: Haïti = Haiti
async function assistantKnown() {
  if (Date.now() - aKnown.at < 3600e3) return aKnown;
  const c = await pool.query("SELECT country_iso3, max(country_name) AS name FROM aa.country_hazard GROUP BY 1");
  const t = await pool.query(
    `SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'aa' AND c.relkind IN ('r', 'p', 'v', 'm')`);
  const esc = (x) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  aKnown = { at: Date.now(),
    countries: c.rows.filter((x) => x.name && x.name.length >= 4).sort((a, b) => b.name.length - a.name.length)
      .map((x) => [x.country_iso3, new RegExp("(^|[^\\p{L}])" + esc(aFold(x.name)) + "(?=$|[^\\p{L}])", "giu")]),
    relations: new Set([...t.rows.map((x) => x.relname), ...A_OPEN]) };
  return aKnown;
}
// The countries and hazards a question is about. A country: its name in the question (the longest
// names first, each taken out once found, so "South Sudan" is not also "Sudan"), or its code
// between quotes in the assistant's queries (never a bare three-letter word of the question:
// "AGO", "COL" and "TON" are words too). A hazard: its word in the question or the queries.
async function assistantSubjects(question, hay) {
  const known = await assistantKnown(), iso = new Set(known.countries.map((x) => x[0])), out = new Set();
  let text = aFold(question);
  for (const [code, rx] of [["COD", A_ALIASES.COD], ...known.countries]) {
    rx.lastIndex = 0;
    if (rx.test(text)) { out.add(code); rx.lastIndex = 0; text = text.replace(rx, "$1 "); }
  }
  for (const m of hay.matchAll(/'([A-Z]{3})'/g)) if (iso.has(m[1])) out.add(m[1]);
  const all = question + " " + hay;
  return { countries: [...out].sort(), hazards: A_HAZARDS.filter(([, rx]) => rx.test(all)).map(([h]) => h) };
}
let aTrimmed = 0;
// the texts older than the keeping period go: as records come in and whenever the admin page reads
// (at most once an hour here), and every night whether or not anyone asks (scripts/trim_assistant_log.py)
async function assistantTrim(force) {
  if (!force && Date.now() - aTrimmed < 3600e3) return;
  aTrimmed = Date.now();
  await pool.query(
    `UPDATE aa.assistant_question SET question = NULL, answer = NULL, comment = NULL, error = NULL
     WHERE asked_at < now() - make_interval(days => $1)
       AND (question IS NOT NULL OR answer IS NOT NULL OR comment IS NOT NULL OR error IS NOT NULL)`, [A_KEEP_DAYS]);
}
async function assistantWrite(req, res, path) {
  if (!assistantAuth(req)) return send(res, 401, { error: "bad assistant token" });
  if (limited(req, res, "assistant")) return;
  if (!pool) return send(res, 500, { error: "DB not configured" });
  const b = await readBody(req, res, 600 * 1024);     // the limits below are in characters, up to 4 bytes each
  if (!b) return;
  const str = (x, max) => (typeof x === "string" && x.replace(/\u0000/g, "").trim() ? x.replace(/\u0000/g, "").slice(0, max) : null);
  const list = (x, rx, max) => [...new Set((Array.isArray(x) ? x : []).filter((v) => typeof v === "string" && rx.test(v)))].slice(0, max);
  const int = (x, lo, hi) => (Number.isInteger(x) && x >= lo && x <= hi ? x : null);
  if (typeof b.id !== "string" || !A_ID.test(b.id)) return send(res, 400, { error: "id" });
  try {
    if (path === "/assistant-rating") {
      if (b.rating !== 1 && b.rating !== -1) return send(res, 400, { error: "rating: 1 or -1" });
      // the answer is kept with a "not helpful" (the assistant's server sends its own copy, and an
      // answer already held is never replaced); a later "helpful" drops it again unless the question failed
      const r = await pool.query(
        `UPDATE aa.assistant_question SET rating = $2::smallint, comment = $3, rated_at = now(),
                answer = CASE WHEN $2::smallint = -1 THEN coalesce(answer, $4)
                              WHEN outcome IN ('answered', 'stopped') THEN NULL ELSE answer END
         WHERE id = $1 AND asked_at > now() - interval '7 days'`,
        [b.id.toLowerCase(), b.rating, str(b.comment, 2000), str(b.answer, 30000)]);
      return send(res, r.rowCount ? 200 : 404, r.rowCount ? { ok: true } : { error: "no such question" });
    }
    const outcome = A_OUTCOMES.has(b.outcome) ? b.outcome : null;
    if (!outcome) return send(res, 400, { error: "outcome" });
    const question = str(b.question, 20000);
    if (!question) return send(res, 400, { error: "question" });
    const subj = await assistantSubjects(question, str(b.hay, 60000) || "");
    const relations = (await assistantKnown()).relations;
    const failed = outcome !== "answered" && outcome !== "stopped";      // only a failure keeps what was said
    await pool.query(
      `INSERT INTO aa.assistant_question (id, conversation, turn, surface, from_page, thorough, question,
           countries, hazards, tables_used, tools, n_steps, used_documents, made_chart, made_file, searched_web,
           seconds, outcome, missing, error, answer)
       VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18, $19, $20, $21)
       ON CONFLICT (id) DO NOTHING`,
      [b.id.toLowerCase(), typeof b.conversation === "string" && A_ID.test(b.conversation) ? b.conversation.toLowerCase() : "",
       int(b.turn, 1, 10000) || 1, b.surface === "panel" ? "panel" : "page",
       typeof b.from_page === "string" && /^[a-z0-9-]{1,60}\.html$/.test(b.from_page) ? b.from_page : "",
       b.thorough === true, question, subj.countries, subj.hazards,
       // only what the database has: the assistant's reading of its queries also catches columns and functions
       list(b.tables, /^[a-z][a-z0-9_.]{0,80}$/, 200).filter((t) => relations.has(t)).slice(0, 60),
       list(b.tools, /^[A-Za-z][A-Za-z0-9_]{0,60}$/, 40),
       int(b.n_steps, 0, 10000) || 0, b.used_documents === true, b.made_chart === true, b.made_file === true,
       b.searched_web === true,
       typeof b.seconds === "number" && b.seconds >= 0 && b.seconds < 36000 ? Math.round(b.seconds * 10) / 10 : null,
       outcome, b.missing === true, failed ? str(b.error, 1000) : null, failed ? str(b.answer, 30000) : null]);
    assistantTrim().catch((e) => console.error("assistant trim:", e.message));
    send(res, 200, { ok: true });
  } catch (e) {
    console.error("assistant:", e.message);
    send(res, 500, { error: "not recorded" });
  }
}
// The admin site's Assistant use page reads the rows here, live, with the viewer token: the texts
// are for the people who hold the admin-site password, and are in no built page or snapshot.
async function assistantUsage(req, res, qs) {
  if (limited(req, res, "read")) return;
  const since = qs.get("since") || "";
  if (since && !/^\d{4}-\d{2}-\d{2}$/.test(since)) return send(res, 400, { error: "since: YYYY-MM-DD" });
  try {
    const at = new Date().toISOString();
    if (!(await pool.query("SELECT to_regclass('aa.assistant_question') IS NOT NULL AS ok")).rows[0].ok)
      return send(res, 200, { ok: true, rows: [], names: {}, at, keep_days: A_KEEP_DAYS, recording: !!ASSISTANT_TOKEN, table: false });
    await assistantTrim(true);      // nothing older than the keeping period is ever served
    const r = await pool.query(
      `SELECT id, to_char(asked_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI') AS at, conversation, turn, surface,
              from_page, thorough, question, countries, hazards, tables_used, tools, n_steps, used_documents,
              made_chart, made_file, searched_web, seconds::float AS seconds, outcome, missing, error, rating,
              comment, answer
       FROM aa.assistant_question ${since ? "WHERE asked_at >= ($1::timestamp AT TIME ZONE 'UTC')" : ""}
       ORDER BY asked_at DESC LIMIT 20000`, since ? [since] : []);
    const nm = await pool.query("SELECT country_iso3, max(country_name) AS name FROM aa.country_hazard GROUP BY 1");
    send(res, 200, { ok: true, at, keep_days: A_KEEP_DAYS, recording: !!ASSISTANT_TOKEN, table: true, rows: r.rows,
      names: Object.fromEntries(nm.rows.map((x) => [x.country_iso3, x.name])) });
  } catch (e) { send(res, 502, { error: String(e.message || e) }); }
}

// ------------------------------------------------------------------- server
const server = http.createServer(async (req, res) => {
  const allowed = cors(req, res);
  if (req.method === "OPTIONS") { res.writeHead(allowed ? 204 : 403); return res.end(); }
  const url = new URL(req.url, "http://x");
  if (req.method === "GET" && url.pathname === "/health") {
    let db = false;
    if (pool) { try { await pool.query("SELECT 1"); db = true; } catch (e) {} }
    return send(res, 200, { ok: true, db, llm: !!API_KEY });
  }
  if (!allowed && req.headers.origin) return send(res, 403, { error: "origin not allowed" });
  // the open site's counts: no token (the open pages carry none), checked in hit()
  if (req.method === "POST" && url.pathname === "/hit") return hit(req, res);
  // the assistant's records: its own token, checked in assistantWrite() (never the site's)
  if (req.method === "POST" && (url.pathname === "/assistant-log" || url.pathname === "/assistant-rating"))
    return assistantWrite(req, res, url.pathname);
  const r = role(req);
  if (!r) return send(res, 401, { error: "bad site token" });
  if (req.method === "GET" && url.pathname === "/whoami") return send(res, 200, { ok: true, role: r });
  if (req.method === "GET" && url.pathname === "/framework") return framework(req, res, url.searchParams);
  if (!pool && ["/schema", "/rows", "/distinct", "/save", "/delete", "/usage", "/assistant-usage"].includes(url.pathname))
    return send(res, 500, { error: "DB not configured" });
  if (req.method === "GET" && url.pathname === "/schema") return adminSchema(req, res, url.searchParams);
  if (req.method === "GET" && url.pathname === "/rows") return adminRows(req, res, url.searchParams);
  if (req.method === "GET" && url.pathname === "/distinct") return adminDistinct(req, res, url.searchParams);
  if (req.method === "GET" && url.pathname === "/usage") return usage(req, res, url.searchParams);
  if (req.method === "GET" && url.pathname === "/assistant-usage") return assistantUsage(req, res, url.searchParams);
  if (req.method === "GET" && url.pathname === "/publish") return publishStatus(req, res);
  if (r !== "editor" && ["/extract", "/entry", "/save", "/delete", "/publish"].includes(url.pathname))
    return send(res, 401, { error: "editor token required" });   // 401: pages prompt for it
  if (req.method === "POST" && url.pathname === "/extract") return extract(req, res);
  if (req.method === "POST" && url.pathname === "/entry") return entry(req, res);
  if (req.method === "POST" && url.pathname === "/save") return adminSave(req, res);
  if (req.method === "POST" && url.pathname === "/delete") return adminDelete(req, res);
  if (req.method === "POST" && url.pathname === "/publish") return publishStart(req, res);
  send(res, 404, { error: "not found" });
});

server.listen(process.env.PORT || 8080, () =>
  console.log("aa entry proxy listening", process.env.PORT || 8080));
