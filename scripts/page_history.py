"""The historical trigger explorer (pillar-history.html), written 2026-10-01.

For every current framework (active, being updated, in development; retired ones left out):
would its trigger have activated in each past year (the backtest — aa.simulated_activation),
and when did it activate for real (aa.activation, framework_aa rows; the money from
aa.activation_funding). The same material the team sends the insurance broker as snapshots,
kept up to date from the tracking DB.

At the top, an interactive timeline (TL_JS, inline SVG, no library): every framework's real
activations by month (by day when recorded), then one framework version by version, with each
version's simulated activations drawn only before it took effect, at the precision the backtest
gives (year today; day or hour once aa.simulated_activation.event_date / event_time are filled).

The version simulated per framework follows dashboards._activation_blocks: the current
version, else the latest version with a backtest (the row says which). `_backtest` below
replicates its selection and year-range logic line for line, so the overview grid and the
framework pages' grids agree — change both together.

Every view draws each framework's reference period with one rule: from the year the version
simulated took effect, the years are the version in use (cream: real activations only, never a
simulation — the grid's shade since 2026-10-01, the timelines' since 2026-10-27, when Bangladesh
flood's 2025 was cream in the grid and hatched in its timeline); before it, the years its
backtest analysed (backtest_span, capped at the year before the version took effect) are plain
and the years outside them hatched (no simulation there, so an empty year says nothing about the
trigger), with the span written per row ('analysed 2001–2025') — or, where there is no backtest
or its span is not recorded, a note saying so instead of a guess (no backtest: no in-use years
either, in every view). The cream runs open for a current framework; in the timelines it ends
with the version (version view) or with the framework's last version (a retired framework).

Under the grid, a matrix says which current frameworks would have activated in the same years
(D273): the correlation of the any-window backtest series of each pair (_correlations), drawn by
COR_JS for the frameworks the page's filter bar shows.

An earlier framework that a distinct new one replaced on the same country and hazard
(dashboards.old_versions: Somalia drought's 2019 / 2020-06-23 food security framework, replaced by
the 2026 one) is a retired framework: its activations are not the current framework's (not on
its grid row, in its summary, its CSV rows or its timeline row) but on a retired row of their
own in the portfolio timeline, and the version view keeps its versions under their own heading,
"earlier framework, replaced by the 2026 framework".
"""

import html
import json
import math
import re
from datetime import date

import pandas as pd
import site_i18n as i18n
from dashboards import (HAZARDS, backtest_gaps, backtest_span, LIFE_LABEL, PAL, _dash_page, _event_href,
                        _event_links, _fmt_usd, _loose, fund_label, haz, hazard_word, sim_before_start, sim_when,
                        untested_windows, version_start)
from site_i18n import ATTR, ATTRC, OPT, TB, TBC, TBF, TC, TF, T

LIVE = ["active", "updating", "development"]
LIFE_ON = {"active": True, "updating": True, "development": False}   # default filter state
SPLIT_YEAR = 2000          # years before this are summarised in one column
SIM_COL = PAL[0]           # one colour for simulated activations across the page
ACT_RED = "#ED1847"        # real activations (as on the framework pages)


def _nofire(s):
    """Display vocabulary: triggers are 'activated', never 'fired' (also inside source text)."""
    s = "" if s is None or (isinstance(s, float) and pd.isna(s)) else str(s)
    s = re.sub(r"\bfiring\b", "activating", s, flags=re.IGNORECASE)
    return re.sub(r"\bfire(d|s)?\b", lambda m: "activate" + (m.group(1) or ""), s,
                  flags=re.IGNORECASE)


def _esc(s):
    return html.escape(_nofire(s))


def _str(v):
    return "" if v is None or (not isinstance(v, str) and pd.isna(v)) else str(v)


def _fwname(iso3, country, hazard):
    """'Niger — drought', registered in every language (the country's exonym, the hazard's
    label) so T() and the page's tr8() show it translated."""
    return i18n.add(f"{country} — {hazard}", "{country} — {hazard}",
                    country=i18n.country(iso3, country), hazard=hazard)


def _vm(a, b):
    """Version match as on the framework pages: 'YYYY' label vs a dated version."""
    return a == b or a.startswith(b) or b.startswith(a)


def _backtest(d, c, h, version, exclude=frozenset()):
    """(shown version, its simulated rows, first year, last year, years analysed, year the
    version took effect, simulated rows dropped) — the same choice, start-year cut and range as
    dashboards._activation_blocks. Only rows dated before the version's start year are
    simulation (sim_before_start); the kept rows carry `sim_year`. `exclude`: versions never
    shown — an earlier framework's that a distinct new one replaced (_old_line), so the new
    framework's row never falls back to the old framework's backtest."""
    sim = d["sim"][(d["sim"]["country_iso3"] == c) & (d["sim"]["hazard"] == h)].copy()
    sim["version"] = sim["version"].astype(str)
    fvm = d["fv_meta"][(d["fv_meta"]["country_iso3"] == c) & (d["fv_meta"]["hazard"] == h)]
    if exclude:
        fv_lab = [str(x) for x in fvm["version"]]
        sim = sim[sim["version"].map(lambda v: (_tl_match(fv_lab, v) or v) not in exclude).astype(bool)]
    order = list(fvm.assign(_vf=version_start(fvm))
                 .sort_values("_vf")["version"].astype(str))
    shown = next((sv for sv in set(sim["version"])
                  if version is not None and _vm(sv, str(version))), None)
    if shown is None and len(sim):
        vs = [v for v in order if v in set(sim["version"])] or sorted(set(sim["version"]))
        shown = vs[-1]
    ss = sim[sim["version"] == shown] if shown else sim.iloc[0:0]
    vf = (fvm.loc[fvm["version"].astype(str) == str(shown), "valid_from"] if shown
          else fvm["valid_from"].iloc[0:0])
    ss, n_after, vf_y = sim_before_start(ss, vf)
    win = d["windows"]
    wv = win[(win["country_iso3"] == c) & (win["hazard"] == h)
             & (win["version"].astype(str) == str(shown))]
    y0 = y1 = n_years = None
    if len(ss) or n_after:
        y0, y1, n_years = backtest_span(ss, wv, vf_y)
    return shown, ss, y0, y1, n_years, vf_y, n_after


def _cover(f):
    """(years the backtest shown analysed as [first, last], or None; why there are none:
    'nb' no backtest recorded, 'nr' its analysed period not recorded — backtest_span would
    only infer one from the simulated years, which the page does not present as analysed)."""
    if not f.get("shown") or f.get("y0") is None:
        return None, "nb"
    if f.get("n_years") is None:
        return None, "nr"
    return [f["y0"], f["y1"]], ""


def _na_why(f, w=lambda x: x):
    """Why a year shows no simulation although the version was not yet in use (w: one
    language's words): outside the analysed period, or no recorded period at all."""
    cov, why = _cover(f)
    if why == "nb":
        return w("no backtest recorded")
    if why == "nr":
        return w("analysed period not recorded")
    return w("not in the analysed period ({a}–{b})").format(a=cov[0], b=cov[1])


def _frameworks(d, lifecycles=LIVE):
    cur = d["current"]
    live = cur[cur["lifecycle"].isin(lifecycles)].sort_values(["country_name", "hazard"])
    out = []
    for r in live.itertuples():
        version = (r.latest_version if pd.notna(r.latest_version)          # latest version, as the map and Model page
                   else r.current_version if pd.notna(r.current_version) else None)
        out.append(dict(c=r.country_iso3, h=r.hazard, name=_fwname(r.country_iso3, r.country_name, hazard_word(r.hazard)),
                        life=r.lifecycle, version=None if version is None else str(version),
                        slug=f"fw-{r.country_iso3.lower()}-{r.hazard}.html"))
    return out


def _old_line(d, c, h):
    """(the versions of the pair's earlier framework that a distinct new one replaced —
    dashboards.old_versions, d["old"] — as labels; the label the new framework goes by: the first
    version of the pair's current line, by start), or (empty set, None) where nothing was
    replaced. Somalia drought: ({'2019', '2020-06-23'}, '2026')."""
    olds = {str(v) for cc, hh, v in (d.get("old") or set()) if (cc, hh) == (c, h)}
    if not olds:
        return set(), None
    fvm = d["fv_meta"][(d["fv_meta"]["country_iso3"] == c) & (d["fv_meta"]["hazard"] == h)]
    line = fvm[~fvm["version"].astype(str).isin(olds)]
    if not len(line):
        return set(), None
    return olds, str(line.assign(_vf=version_start(line)).sort_values("_vf")["version"].iloc[0])


def _split_old(f, evs):
    """A framework's real activations split by framework: (its own, the earlier replaced
    framework's — f['olds']), the latter tagged with the new framework's label (ev['by'])."""
    for ev in evs:
        ev["by"] = f["by"] if ev["version"] in f["olds"] else ""
    return [ev for ev in evs if not ev["by"]], [ev for ev in evs if ev["by"]]


def _in_use(f, groups, closed, old=False):
    """The years a portfolio row draws as the version in use — the grid's cream: from the year the
    version simulated took effect (only with a backtest, as the grid), to the end of the
    framework's last version when it is closed (retired, or replaced), else open. `groups`: the
    framework's version-view groups (_tl_detail); `old`: the row is the earlier, replaced
    framework's."""
    if not f.get("shown") or f.get("vf_y") is None:
        return dict(use=None, ue=None, uv=None, ul=0)
    ends = [g["end"] for g in groups if g["v"] and bool(g.get("old")) == old]
    ue = max(ends) if closed and ends and all(ends) else None
    return dict(use=int(f["vf_y"]), ue=ue, uv=str(f["shown"]), ul=int(str(f["shown"]) != str(f["version"])))


def _events(d, c, h, ref, umap=None, slug=None, adhoc=False):
    """Real framework activations of one framework, with the money released and the page
    each one links to (as the activation tables: announcement, else CERF allocation — else the
    framework page `slug`). adhoc=True: its non-framework
    allocations instead (money released without a pre-agreed trigger)."""
    act = d["act_all"]
    act = act[(act["country_iso3"] == c) & (act["hazard"] == h)
              & ((act["event_type"] != "framework_aa") if adhoc
                 else (act["event_type"] == "framework_aa"))]
    evs = []
    for r in act.sort_values("event_date").itertuples():
        ed, wn = _str(r.event_date), _str(r.window_name)
        if not ed[:4].isdigit():
            continue
        lk = _event_links(d, c, h, umap or {}, ed, r.window_name, r.event_type)
        f = lk["fund"]
        href, goes = _event_href(lk)
        if not href and slug:
            href, goes = slug, "the framework page"
        amt = pd.to_numeric(f["amount_usd"], errors="coerce")
        vv = _str(r.version)
        vv = "" if vv in ("nan", "None", "NaT", "<NA>") else vv
        evs.append(dict(date=ed, year=int(ed[:4]), win=wn, label=_str(r.event_label), version=vv,
                        amount=float(amt.sum()) if amt.notna().any() else None,
                        funds="; ".join(f"{fund_label(x.fund_code)} {_fmt_usd(x.amount_usd)}{_fund_note(x)}".strip()
                                        for x in f.itertuples() if isinstance(x.fund_code, str)),
                        funds_csv="; ".join(f"{x.fund_code}: {x.amount_usd:.0f}" if pd.notna(x.amount_usd)
                                            else f"{x.fund_code}: not recorded"
                                            for x in f.itertuples() if isinstance(x.fund_code, str)),
                        same=(not vv) or (ref is not None and _vm(vv, str(ref))),
                        href=href, goes=goes))
    return evs


def _fund_note(x):
    """Beside a funding line's amount: the allocation it is net of and the money refunded after
    the activation was stopped ('of $4.5M; $2.3M refunded'), or 'provisional' for an amount
    OneGMS does not show yet (dashboards.funding_sql)."""
    ref = pd.to_numeric(getattr(x, "refund_usd", None), errors="coerce")
    net = pd.to_numeric(getattr(x, "amount_usd", None), errors="coerce")
    notes = ([f"of {_fmt_usd((net if pd.notna(net) else 0) + ref)}; {_fmt_usd(ref)} refunded"]
             if pd.notna(ref) and ref > 0 else []) \
        + (["provisional"] if getattr(x, "provisional", None) in (True,) else [])
    return f" ({'; '.join(notes)})" if notes else ""


# ---------------- the interactive timeline (top of the page), data for its JS
TL_START = 2020            # the portfolio timeline opens here (first activation on record)
TL_RETIRED = ["retired"]


def _tl_versions(d, c, h, olds=frozenset()):
    """One framework's versions as bands: start = valid_from; end = its own valid_until
    (fv_meta), else the next version's start — of the same framework: `olds`, the versions of an
    earlier framework a distinct new one replaced (_old_line), and the others are two frameworks;
    an earlier framework's last version with no end recorded ends where the new one starts —
    else open."""
    v = d["versions"]
    v = v[(v["country_iso3"] == c) & (v["hazard"] == h)].copy()
    v["vf_dt"] = pd.to_datetime(v["valid_from"].astype(str), errors="coerce")
    v = v.sort_values("vf_dt", na_position="last")
    vu = {}
    fvm = d["fv_meta"]
    if "valid_until" in fvm.columns:
        for r in fvm[(fvm["country_iso3"] == c) & (fvm["hazard"] == h)].itertuples():
            if _str(r.valid_until):
                vu[str(r.version)] = _str(r.valid_until)[:10]
    cr = d["current"][(d["current"]["country_iso3"] == c) & (d["current"]["hazard"] == h)]
    if len(cr) and _str(cr.iloc[0]["current_version"]) and _str(cr.iloc[0]["valid_until"]):
        vu.setdefault(str(cr.iloc[0]["current_version"]), _str(cr.iloc[0]["valid_until"])[:10])
    starts = sorted(x for x in v["vf_dt"] if pd.notna(x))
    line = {o: sorted(x for x, vv in zip(v["vf_dt"], v["version"]) if pd.notna(x) and (str(vv) in olds) == o)
            for o in (False, True)}
    out = []
    for r in v.itertuples():
        st = r.vf_dt.strftime("%Y-%m-%d") if pd.notna(r.vf_dt) else None
        old = str(r.version) in olds
        nxt = next((x for x in line[old] if st and x > r.vf_dt), None)
        end, why = vu.get(str(r.version)), "valid until (as recorded)"
        if nxt is not None and (end is None or nxt.strftime("%Y-%m-%d") < end):
            end, why = nxt.strftime("%Y-%m-%d"), "replaced by the next version"
        new = next((x for x in starts if old and end is None and st and x > r.vf_dt), None)
        if new is not None:
            end, why = new.strftime("%Y-%m-%d"), "replaced by a new framework"
        out.append(dict(v=str(r.version), st=_str(r.kb_status), start=st, end=end,
                        why=why if end else "no end recorded"))
    return out


def _tl_match(labels, v):
    """The version label among `labels` that version string `v` means: exact, else _vm."""
    return (v if v in labels else next((x for x in labels if _vm(x, v)), None)) if v else None


def _tl_ev(ev, adhoc=False):
    # o: the new framework's label when the activation is an earlier, replaced framework's
    return dict(d=ev["date"], w=_nofire(ev["win"]), v=ev["version"], lab=_nofire(ev["label"]),
                a=ev["amount"], fu=ev["funds"], href=ev["href"] or "", goes=ev["goes"] or "",
                ah=1 if adhoc else 0, o=ev.get("by") or "")


def _tl_detail(d, f):
    """The framework view of one framework: per version, its band and one lane per window,
    with its simulated activations (only those dated before the version took effect —
    sim_before_start) and the real activations under it. The versions of an earlier framework a
    distinct new one replaced (f['olds']) come first, flagged `old`, with that framework's
    activations (f['events_old'])."""
    c, h = f["c"], f["h"]
    olds = f.get("olds") or set()
    groups = {g["v"]: dict(g, lanes={}, cover=None, n_after=0, vf_y=None, bt=False, old=g["v"] in olds)
              for g in _tl_versions(d, c, h, olds)}
    sim = d["sim"][(d["sim"]["country_iso3"] == c) & (d["sim"]["hazard"] == h)].copy()
    sim["version"] = sim["version"].astype(str)
    fvm = d["fv_meta"][(d["fv_meta"]["country_iso3"] == c) & (d["fv_meta"]["hazard"] == h)]
    win = d["windows"][(d["windows"]["country_iso3"] == c) & (d["windows"]["hazard"] == h)]
    fv_lab = [str(x) for x in fvm["version"]]

    def lane(g, w):
        return g["lanes"].setdefault(w, dict(w=w, sims=[], reals=[]))

    for sv in sorted(set(sim["version"])):
        key = _tl_match(list(groups), sv)
        if key is None:
            key = sv
            groups[sv] = dict(v=sv, st="", start=None, end=None, why="version not on record",
                              lanes={}, cover=None, n_after=0, vf_y=None, bt=False, old=sv in olds)
        g = groups[key]
        fk = _tl_match(fv_lab, sv)
        vf = fvm.loc[fvm["version"].astype(str) == fk, "valid_from"] if fk else fvm["valid_from"].iloc[0:0]
        ss, n_after, vf_y = sim_before_start(sim[sim["version"] == sv], vf)
        wv = win[win["version"].astype(str) == sv]
        if not len(wv):
            wv = win[[_vm(str(x), sv) for x in win["version"]]] if len(win) else win
        if len(ss) or n_after:   # the analysed span, as _backtest; none drawn when not recorded
            y0, y1, n = backtest_span(ss, wv, vf_y)
            g["cover"] = [y0, y1] if n is not None else None
        g.update(bt=True, n_after=g["n_after"] + n_after, vf_y=vf_y, sv=sv)
        # a window never backtested gets no lane of its own (dashboards.untested_windows); a
        # real activation on it still opens one below
        for w in sorted({_str(x) for x in wv["window_name"]} - {""} - untested_windows(ss, wv)):
            lane(g, _nofire(w))
        for r in ss.sort_values("sim_year").itertuples():
            lane(g, _nofire(_str(r.window_name)) or "window not recorded")["sims"].append(
                dict(t=sim_when(r), lab=_nofire(_str(r.event_label)), note=_nofire(_str(r.source_note))))
        if g["cover"]:
            # the years not assessed, the grid's rule (_assessed) lane by lane: the version's gap
            # years on every lane, and a window's years with an event it could not test and no
            # simulated activation of its own (Vanuatu storm's Action and Readiness windows)
            y0, y1 = g["cover"]
            hit = {int(y) for y in ss["sim_year"]} if len(ss) else set()
            g["gap"] = sorted(y for y in backtest_gaps(wv) if y0 <= y <= y1 and y not in hit)
            ev = d.get("bt_events")
            if ev is not None and len(ev):
                ev = ev[(ev["country_iso3"] == c) & (ev["hazard"] == h) & ev["met"].isna()]
                ev = ev[[_vm(str(x), sv) for x in ev["version"]]] if len(ev) else ev
                for wn, ge in ev.groupby("window_name"):
                    hw = {int(y) for y in ss.loc[ss["window_name"] == wn, "sim_year"]} if len(ss) else set()
                    ys = sorted(y for y in {int(y) for y in ge["event_year"]} - hw - set(g["gap"]) if y0 <= y <= y1)
                    if ys and _nofire(_str(wn)) in g["lanes"]:
                        g["lanes"][_nofire(_str(wn))]["nx"] = ys
    for ev in f["events"] + f.get("events_old", []):
        key = _tl_match(list(groups), ev["version"])
        if key is None:
            key = "?"
            groups.setdefault("?", dict(v="", st="", start=None, end=None,
                                        why="version not recorded", lanes={}, cover=None,
                                        n_after=0, vf_y=None, bt=False, old=False))
        g = groups[key]
        w = _nofire(ev["win"]) or "window not recorded"
        w = w if w in g["lanes"] else next((x for x in g["lanes"] if _loose(x, w)), w)
        lane(g, w)["reals"].append(_tl_ev(ev))
    out = []
    for g in sorted(groups.values(), key=lambda g: (not g["old"], g["start"] is None, g["start"] or "", g["v"])):
        out.append(dict(g, old=int(g["old"]), lanes=list(g["lanes"].values())))
    return out


# The timeline's script: inline SVG, no library. Dates are parsed by hand into UTC ms ('YYYY',
# 'YYYY-MM', 'YYYY-MM-DD', 'YYYY-MM-DD HH:MM UTC'); a mark sits at the centre of the span its
# date is known to (at the hour itself when an hour is given), drawn faintly behind it.
TL_JS = r"""
const TL = D.tl, DAY = 864e5, HOUR = 36e5, AX = 24;
const MON_EN = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
let MON = MON_EN.map(m => tr8(m));   // the page's language (again on a switch, tlLang)
const tlq = id => document.getElementById(id);
const tlEsc = s => String(s == null ? '' : s).replace(/[&<>"']/g,
  c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
function tlParse(s){   // -> [start, end, precision]
  const m = /^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?(?:[ T](\d{2}):(\d{2}))?/.exec(String(s || ''));
  if(!m) return null;
  const y = +m[1], mo = m[2] ? +m[2] - 1 : null, d = m[3] ? +m[3] : null;
  if(m[4] != null && d != null){ const t = Date.UTC(y, mo, d, +m[4], +m[5]); return [t, t + HOUR, 'hour']; }
  if(d != null){ const t = Date.UTC(y, mo, d); return [t, t + DAY, 'day']; }
  if(mo != null) return [Date.UTC(y, mo, 1), Date.UTC(y, mo + 1, 1), 'month'];
  return [Date.UTC(y, 0, 1), Date.UTC(y + 1, 0, 1), 'year'];
}
const tlMid = p => p[2] === 'hour' ? p[0] : (p[0] + p[1]) / 2;
const p2 = n => String(n).padStart(2, '0');
function tlFmt(s, plainYear){
  const p = tlParse(s); if(!p) return String(s || '');
  const t = new Date(p[0]), y = t.getUTCFullYear(), m = MON[t.getUTCMonth()], d = t.getUTCDate();
  return p[2] === 'year' ? (plainYear ? String(y) : tr8('{0} (month not recorded)', y))
       : p[2] === 'month' ? m + ' ' + y : p[2] === 'day' ? d + ' ' + m + ' ' + y
       : d + ' ' + m + ' ' + y + ', ' + p2(t.getUTCHours()) + ':' + p2(t.getUTCMinutes()) + ' UTC';
}
const tlIso = t => new Date(t).toISOString().slice(0, 10);
const tlToday = tlParse(TL.today)[0];
const tlEnd = (() => { const t = new Date(tlToday); return Date.UTC(t.getUTCFullYear(), t.getUTCMonth() + 1, 1); })();
const tlCol = h => TL.hz[h] || TL.other;
let tlMaxA = 1; TL.rows.forEach(r => r.ev.forEach(e => { if(e.a > tlMaxA) tlMaxA = e.a; }));
const tlR = a => a ? 3.5 + 8.5 * Math.sqrt(a / tlMaxA) : 4.5;
// the reference period, one rule with the grid: hatched spans over the years outside [cov[0],
// cov[1]], the years the backtest analysed (all of them where there is none: why 'nb', or its
// span is not recorded: 'nr') — but never over the years the version is in use (use: {y, t1},
// from 1 January of the year it took effect to t1), which tlUse draws in the grid's cream
const NA0 = Date.UTC(1900, 0, 1), NA1 = Date.UTC(2200, 0, 1);
function tlNa(cov, why, who, y, hh, use){
  const tip = why === 'nb' ? tr8('{0}: no backtest recorded, so no analysed period', who)
            : why === 'nr' ? tr8('{0}: analysed period not recorded', who)
            : tr8('{0}: not in the analysed period ({1}–{2}), so no simulation is shown here', who, cov[0], cov[1]);
  const sp = (t0, t1) => ({t0, t1, y, hh, cls: 'tlna', tip});
  const u0 = use ? Date.UTC(use.y, 0, 1) : NA1;
  const out = cov ? [sp(NA0, Math.min(Date.UTC(cov[0], 0, 1), u0)), sp(Date.UTC(cov[1] + 1, 0, 1), u0)] : [sp(NA0, u0)];
  if(use && use.t1 < NA1) out.push(sp(Math.max(use.t1, cov ? Date.UTC(cov[1] + 1, 0, 1) : NA0), NA1));
  return out.filter(p => p.t1 > p.t0);
}
// the version in use, as the grid's cream: real activations only, no simulation from that year on
function tlUse(use, y, hh, tip){ return use ? [{t0: Date.UTC(use.y, 0, 1), t1: use.t1, y, hh, cls: 'tluse', tip}] : []; }

function tlTicks(a, b, W){   // [t, label, major] at a step that leaves room for the labels
  const ppd = W / ((b - a) / DAY);
  const steps = [['y',10,3652],['y',5,1826],['y',2,730],['y',1,365],['m',6,182],['m',3,91],['m',1,30.4],
                 ['d',7,7],['d',1,1],['h',6,.25],['h',1,1/24]];
  let st = steps[0]; for(const s of steps){ if(s[2] * ppd >= 62) st = s; else break; }
  const [u, n] = st, out = [], d0 = new Date(a);
  let y = d0.getUTCFullYear(), mo = d0.getUTCMonth(), dd = d0.getUTCDate();
  if(u === 'y'){ y = Math.floor(y / n) * n;
    for(;; y += n){ const t = Date.UTC(y, 0, 1); if(t > b) break; if(t >= a) out.push([t, String(y), true]); } }
  else if(u === 'm'){ mo = Math.floor(mo / n) * n;
    for(;; mo += n){ const t = Date.UTC(y, mo, 1); if(t > b) break; if(t < a) continue;
      const m = new Date(t).getUTCMonth();
      out.push([t, m === 0 || !out.length ? MON[m] + ' ' + new Date(t).getUTCFullYear() : MON[m], m === 0]); } }
  else if(u === 'd'){
    for(let k = 0;; k++){ const t = Date.UTC(y, mo, dd + k); if(t > b) break; if(t < a) continue;
      const x = new Date(t), day = x.getUTCDate();
      if(n === 7 && [1, 8, 15, 22].indexOf(day) < 0) continue;
      out.push([t, day + ' ' + MON[x.getUTCMonth()] + (!out.length || (day === 1 && x.getUTCMonth() === 0) ? ' ' + x.getUTCFullYear() : ''), day === 1]); } }
  else { const h0 = Math.floor(d0.getUTCHours() / n) * n;
    for(let k = 0;; k += n){ const t = Date.UTC(y, mo, dd, h0 + k); if(t > b) break; if(t < a) continue;
      const x = new Date(t), H = x.getUTCHours();
      out.push([t, (H === 0 || !out.length ? x.getUTCDate() + ' ' + MON[x.getUTCMonth()] + ' ' : '') + p2(H) + ':00', H === 0]); } }
  return out;
}

function tlEvMark(e, r, inFw){   // a real activation (circle) or a non-framework allocation (diamond)
  const p = tlParse(e.d); if(!p) return null;
  const lines = [tr8(r.name),
    (e.ah ? tr8('non-framework allocation (no pre-agreed trigger; not a framework activation): {0}', tlFmt(e.d))
          : tr8('activated {0}', tlFmt(e.d))) + (e.w ? ' · ' + e.w : ''),
    (e.a ? tr8('{0} released', money(e.a)) : tr8('amount not recorded')) + (e.fu ? ' (' + e.fu + ')' : '')];
  if(e.v) lines.push(tr8('version {0}', e.v));
  if(e.o) lines.push(tr8('earlier framework, replaced by the {0} framework', e.o));
  if(e.lab) lines.push(e.lab);
  lines.push(e.href ? tr8('click: opens {0}', tr8(e.goes || 'its page')) : tr8('no page recorded'));
  return {t0: p[0], t1: p[1], tc: tlMid(p), r: tlR(e.a), shape: e.ah ? 'd' : 'c', hollow: !e.a,
          fill: inFw ? TL.red : tlCol(r.h), href: e.href, tip: lines.join('\n'), txt: e.a ? money(e.a) : '',
          kind: e.ah ? 'adhoc' : 'real', prec: p[2]};
}
function tlSimMark(s, g, l, r){   // a simulated activation: a block for its year, a square on its day / hour
  const p = tlParse(s.t); if(!p) return null;
  const lines = [tr8(r.name) + ' · ' + tr8('version {0}', g.v), tlWin(l.w),
    tr8(p[2] === 'year' || p[2] === 'month'
        ? 'would have activated in {0} (backtest, fixed before the version took effect)'
        : 'would have activated on {0} (backtest, fixed before the version took effect)', tlFmt(s.t, true))];
  if(s.lab) lines.push(s.lab);
  if(s.note) lines.push(s.note);
  return {t0: p[0], t1: p[1], tc: tlMid(p), r: 5, shape: p[2] === 'year' ? 'blk' : 's', fill: TL.sim,
          tip: lines.join('\n'), kind: 'sim', prec: p[2]};
}

function tlRowSvg(r, y0, X, a, b, W, labels){
  let s = ''; const mid = y0 + r.h / 2, cl = x => Math.max(-4, Math.min(W + 4, x));
  (r.spans || []).forEach(p => {
    if(p.t1 < a || p.t0 > b) return;
    const x0 = cl(X(p.t0)), x1 = cl(X(p.t1));
    s += `<rect x='${x0.toFixed(1)}' y='${y0 + p.y}' width='${Math.max(1, x1 - x0).toFixed(1)}' height='${p.hh}' class='${p.cls}'`
       + (p.tip ? ` data-tip='${tlEsc(p.tip)}'` : '') + '/>';
    if(p.txt && x1 - x0 > p.txt.length * 5.6 + 12)
      s += `<text x='${(Math.max(x0, 0) + 5).toFixed(1)}' y='${y0 + p.y + p.hh / 2 + 3.5}' class='tlbt${p.cls === 'tlcovt' ? ' tlnote' : ''}'>${tlEsc(p.txt)}</text>`;
  });
  (r.lines || []).forEach(t => { if(t >= a && t <= b){ const x = X(t).toFixed(1);
    s += `<line x1='${x}' x2='${x}' y1='${y0}' y2='${y0 + r.h}' class='tlvs'/>`; } });
  const ms = (r.marks || []).filter(m => m && m.t1 >= a && m.t0 <= b)
    .map(m => Object.assign({x: X(m.tc)}, m)).sort((p, q) => p.x - q.x);
  const placed = [], SL = [0, -7, 7, -12, 12];
  let labEnd = -1e9;
  ms.forEach(m => {
    let dy = 0;
    if(m.shape !== 'blk'){
      dy = SL.find(o => !placed.some(p => p.o === o && Math.abs(p.x - m.x) < p.r + m.r + 1));
      if(dy === undefined) dy = 0;
      placed.push({x: m.x, r: m.r, o: dy});
    }
    const yy = mid + dy, e0 = X(m.t0), e1 = X(m.t1);
    if(m.shape !== 'blk' && e1 - e0 > 2 * m.r + 2)
      s += `<rect x='${cl(e0).toFixed(1)}' y='${mid - 3}' width='${(cl(e1) - cl(e0)).toFixed(1)}' height='6' rx='3' fill='${m.fill}' class='tlext'/>`;
    let g;
    if(m.shape === 'blk'){ const w = Math.max(6, e1 - e0 - Math.min(8, Math.max(2, (e1 - e0) * .2)));
      g = `<rect class='mk' x='${((e0 + e1) / 2 - w / 2).toFixed(1)}' y='${mid - 6}' width='${w.toFixed(1)}' height='12' rx='2' fill='${m.fill}'/>`; }
    else if(m.shape === 's')
      g = `<rect class='mk' x='${(m.x - 4.5).toFixed(1)}' y='${yy - 4.5}' width='9' height='9' rx='1.5' fill='${m.fill}' stroke='#FFFFFF' stroke-width='1'/>`;
    else if(m.shape === 'd'){ const q = m.r + 1.5;
      g = `<path class='mk' d='M${m.x.toFixed(1)} ${yy - q}l${q} ${q}l${-q} ${q}l${-q} ${-q}z' fill='${m.hollow ? '#FFFFFF' : m.fill}' stroke='${m.hollow ? m.fill : '#FFFFFF'}' stroke-width='1.5'/>`; }
    else
      g = `<circle class='mk' cx='${m.x.toFixed(1)}' cy='${yy}' r='${m.r.toFixed(1)}' fill='${m.hollow ? '#FFFFFF' : m.fill}' stroke='${m.hollow ? m.fill : '#FFFFFF'}' stroke-width='1.5'/>`;
    const tip = tlEsc(m.tip), ext = m.href && !(/\.html$/.test(m.href) && m.href.indexOf('://') < 0);
    s += m.href
      ? `<a class='tlm' data-kind='${m.kind}' data-prec='${m.prec}' href='${tlEsc(m.href)}'${ext ? " target='_blank' rel='noopener'" : ''} data-tip='${tip}' aria-label='${tip}'>${g}</a>`
      : `<g class='tlm' data-kind='${m.kind}' data-prec='${m.prec}' tabindex='0' role='img' data-tip='${tip}' aria-label='${tip}'>${g}</g>`;
    if(labels && m.txt && m.x + m.r + 3 > labEnd){
      s += `<text x='${(m.x + m.r + 3).toFixed(1)}' y='${yy + 3.5}' class='tlamt'>${tlEsc(m.txt)}</text>`;
      labEnd = m.x + m.r + 3 + m.txt.length * 6 + 6; }
  });
  return s;
}

function tlRender(v){
  if(!v.rows) return;
  const W = Math.max(v.sc.clientWidth || 0, 620), rows = v.rows, a = v.a, b = v.b;
  const H = 2 * AX + rows.reduce((s, r) => s + r.h, 0), k = W / (b - a), X = t => (t - a) * k;
  const labels = 30.4 * DAY * k >= 44;   // amounts written out once a month is wide enough
  v.W = W;
  let s = '', y = AX; const ys = [];
  rows.forEach(r => { ys.push(y); if(r.bg) s += `<rect x='0' y='${y}' width='${W}' height='${r.h}' fill='${r.bg}'/>`; y += r.h; });
  tlTicks(a, b, W).forEach(([t, txt, maj]) => { const x = X(t);
    s += `<line x1='${x.toFixed(1)}' x2='${x.toFixed(1)}' y1='${AX}' y2='${H - AX}' class='tlg${maj ? ' maj' : ''}'/>`
       + `<text x='${(x + 3).toFixed(1)}' y='${AX - 8}' class='tlt'>${txt}</text>`
       + `<text x='${(x + 3).toFixed(1)}' y='${H - 8}' class='tlt'>${txt}</text>`; });
  rows.forEach((r, i) => { s += tlRowSvg(r, ys[i], X, a, b, W, labels); });
  if(tlToday >= a && tlToday <= b){ const x = X(tlToday).toFixed(1);
    s += `<line x1='${x}' x2='${x}' y1='${AX - 4}' y2='${H - AX + 4}' class='tltoday'/>`; }
  s += `<rect class='tlbr' x='0' y='0' width='${W}' height='${AX}'><title>${tr8('drag to zoom')}</title></rect>`
     + `<rect class='tlbr' x='0' y='${H - AX}' width='${W}' height='${AX}'><title>${tr8('drag to zoom')}</title></rect>`
     + `<rect class='tlsel' x='0' y='0' width='0' height='${H}'/>`;
  v.svg.setAttribute('width', W); v.svg.setAttribute('height', H); v.svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  v.svg.innerHTML = s;
  v.lab.innerHTML = `<div style='height:${AX}px'></div>`
    + rows.map(r => `<div class='tlrow ${r.lcls || ''}' style='height:${r.h}px'>${r.lab}</div>`).join('')
    + `<div style='height:${AX}px'></div>`;
  v.ra.value = tlIso(a); v.rb.value = tlIso(b - 1);
  const y0 = new Date(a).getUTCFullYear();
  v.ry.value = a === Date.UTC(y0, 0, 1) && b === Date.UTC(y0 + 1, 0, 1) ? String(y0) : '';
}
function tlZoom(v, a, b){
  a = Math.max(v.full[0], a); b = Math.min(v.full[1], b);
  if(!(b > a)) return tlRender(v);
  if(b - a < 2 * HOUR){ b = Math.min(v.full[1], a + 2 * HOUR); a = b - 2 * HOUR; }
  v.a = a; v.b = b; tlRender(v);
}
function tlSetFull(v, a, b){
  v.full = [a, b]; v.a = a; v.b = b;
  const y0 = new Date(a).getUTCFullYear(), y1 = new Date(b - 1).getUTCFullYear();
  v.ry.innerHTML = `<option value=''>${tlEsc(tr8('zoom to a year…'))}</option>`
    + Array.from({length: y1 - y0 + 1}, (_, i) => y1 - i).map(y => `<option>${y}</option>`).join('');
  v.ra.min = v.rb.min = tlIso(a); v.ra.max = v.rb.max = tlIso(b - 1);
}

const tlTip = document.createElement('div'); tlTip.id = 'tltip'; tlTip.setAttribute('role', 'tooltip');
document.body.appendChild(tlTip);
function tlShow(el, x, y){
  tlTip.textContent = el.dataset.tip; tlTip.style.display = 'block';
  const w = tlTip.offsetWidth, h = tlTip.offsetHeight;
  let L = x + 14, T = y + 14;
  if(L + w > innerWidth - 8) L = Math.max(8, x - w - 14);
  if(T + h > innerHeight - 8) T = Math.max(8, y - h - 14);
  tlTip.style.left = L + 'px'; tlTip.style.top = T + 'px';
}
function tlHide(){ tlTip.style.display = 'none'; }
document.addEventListener('keydown', ev => { if(ev.key === 'Escape') tlHide(); });

const tlV = {p: {id: 'tl-p'}, f: {id: 'tl-f'}};
function tlInitView(v){
  v.el = tlq(v.id); v.sc = v.el.querySelector('.tlsc'); v.svg = v.sc.querySelector('svg'); v.lab = v.el.querySelector('.tll');
  const box = tlq(v.id + '-r');
  box.innerHTML = "<label><span data-t8='from'></span> <input type='date' class='ra'></label><label><span data-t8='to'></span> <input type='date' class='rb'></label>"
    + "<select class='ry' data-t8-aria='zoom to one year'></select>"
    + "<button type='button' class='rall' data-t8='whole period'></button><span class='rhint' data-t8='or drag along the dates'></span>";
  tlTexts(box);
  v.ra = box.querySelector('.ra'); v.rb = box.querySelector('.rb'); v.ry = box.querySelector('.ry');
  v.ra.addEventListener('change', () => { const p = tlParse(v.ra.value); if(p) tlZoom(v, p[0], v.b); });
  v.rb.addEventListener('change', () => { const p = tlParse(v.rb.value); if(p) tlZoom(v, v.a, p[1]); });
  v.ry.addEventListener('change', () => { const y = +v.ry.value; if(y) tlZoom(v, Date.UTC(y, 0, 1), Date.UTC(y + 1, 0, 1)); });
  box.querySelector('.rall').addEventListener('click', () => tlZoom(v, v.full[0], v.full[1]));
  const px = ev => ev.clientX - v.svg.getBoundingClientRect().left;
  v.svg.addEventListener('pointerdown', ev => {
    if(!ev.target.classList.contains('tlbr')) return;
    v.drag = px(ev); ev.preventDefault();
    try { v.svg.setPointerCapture(ev.pointerId); } catch(e) {} });
  v.svg.addEventListener('pointermove', ev => {
    if(v.drag != null){ const x = px(ev), sel = v.svg.querySelector('.tlsel');
      sel.setAttribute('x', Math.min(x, v.drag)); sel.setAttribute('width', Math.abs(x - v.drag)); return; }
    const m = ev.target.closest && ev.target.closest('[data-tip]');
    if(m) tlShow(m, ev.clientX, ev.clientY); else tlHide(); });
  v.svg.addEventListener('pointerup', ev => {
    if(v.drag == null) return;
    const x = px(ev), x0 = Math.min(x, v.drag), x1 = Math.max(x, v.drag); v.drag = null;
    if(x1 - x0 > 5){ const inv = q => v.a + q / v.W * (v.b - v.a); tlZoom(v, inv(x0), inv(x1)); } else tlRender(v); });
  v.svg.addEventListener('pointerleave', tlHide);
  v.svg.addEventListener('focusin', ev => { const m = ev.target.closest('[data-tip]');
    if(m){ const r = m.getBoundingClientRect(); tlShow(m, r.right, r.bottom); } });
  v.svg.addEventListener('focusout', tlHide);
}

function tlPRows(){   // the portfolio rows the filters let through
  const {on, hz} = hstate(), ret = tlq('tlret').checked, adh = tlq('tladh').checked;
  return TL.rows.filter(r => (!hz || r.h === hz) && (r.life === '' ? adh : r.life === 'retired' ? ret : on.has(r.life)))
    .map((r, i) => {
      const nm = tlEsc(tr8(r.name)), fk = r.fk || r.k;   // fk: a replaced framework opens its pair's view
      const lab = (TL.fw[fk]
          ? `<button type='button' class='tlb' data-k='${fk}' title='${tlEsc(tr8('{0}: see it version by version', tr8(r.name)))}'>${nm}</button>`
          : `<span class='tln' title='${nm}'>${nm}</span>`)
        + (r.life ? `<span class='lf lf-${r.life}'>${tlEsc(tr8(TL.life[r.life] || r.life))}</span>` : `<span class='lf lf-ah'>${tlEsc(tr8('non-framework only'))}</span>`);
      // a framework's reference period: plain over the years its backtest analysed, hatched
      // outside them, cream from the year the version simulated took effect (the grid's rule;
      // ad hoc-only rows have no framework, so none)
      const use = r.use ? {y: r.use, t1: r.ue ? tlParse(r.ue)[0] : NA1} : null;
      const utip = r.ul ? tr8('{0}: version {1} and later versions in use from {2} — real activations only', tr8(r.name), r.uv, r.use)
                        : tr8('{0}: version {1} in use from {2} — real activations only', tr8(r.name), r.uv, r.use);
      const spans = r.life === '' ? [] : tlNa(r.cov, r.why, tr8(r.name), 4, 20, use).concat(tlUse(use, 4, 20, utip), r.cov
        ? [{t0: Date.UTC(r.cov[0], 0, 1), t1: Date.UTC(r.cov[1] + 1, 0, 1), y: 4, hh: 20, cls: 'tlcovt',
            tip: tr8('{0}: analysed {1}–{2}; its simulated activations are in the views below', tr8(r.name), r.cov[0], r.cov[1])}] : []);
      return {h: 28, lab, bg: i % 2 ? '#FFFFFF' : '', spans,
              marks: r.ev.filter(e => adh || !e.ah).map(e => tlEvMark(e, r, false))};
    });
}
function tlDraw(){
  const v = tlV.p; if(!v.el) return;
  v.rows = tlPRows(); tlRender(v);
  const ms = v.rows.flatMap(r => r.marks.filter(Boolean)), nr = ms.filter(m => m.kind === 'real').length;
  const na = ms.length - nr;
  const n = v.rows.length;
  tlq('tl-p-n').textContent = tr8(n === 1 ? '{0} row' : '{0} rows', n) + ' · '
    + tr8(nr === 1 ? '{0} real activation' : '{0} real activations', nr)
    + (na ? ' · ' + tr8(na === 1 ? '{0} non-framework allocation' : '{0} non-framework allocations', na) : '');
}

function tlFRows(k){   // the framework view: per version a band row, then one lane per window
  const r = TL.rows.find(x => x.k === k), out = [], by = (TL.by || {})[k];
  let sec = null;
  (TL.fw[k] || []).forEach(g => {
    // a pair whose earlier framework a distinct new one replaced (dashboards.old_versions): a
    // heading over each framework's versions, the earlier one's first, its bands in grey
    if(by && sec !== !!g.old){ sec = !!g.old;
      const head = tlEsc(g.old ? tr8('Earlier framework, replaced by the {0} framework', by) : tr8('The {0} framework', by));
      out.push({h: g.old ? 34 : 22, lcls: 'tlsec', bg: '#E3EDF6', lab: `<span class='tlw tlsect' title='${head}'>${head}</span>`}); }
    const st = g.start ? tlParse(g.start)[0] : null, en = g.end ? tlParse(g.end)[0] : tlEnd;
    const dev = /development/.test(g.st || '');
    const vl = g.v ? tr8('version {0}', g.v) : tr8('version not recorded');
    const stat = tr8(g.st === 'endorsed' ? 'endorsed' : dev ? g.st.replace('development', 'in development').replace('pre-in ', 'pre-') : (g.st || ''));
    const tip = [tr8(r.name) + ' · ' + vl + (stat ? ' (' + stat + ')' : ''),
      g.old ? tr8('earlier framework, replaced by the {0} framework', by) : '',
      g.start ? tr8('took effect {0}', tlFmt(g.start)) : tr8('start date not recorded'),
      g.end ? tr8('until {0} ({1})', tlFmt(g.end), tr8(g.why)) : tr8('no end recorded'),
      g.bt ? (g.cover ? tr8('backtest over {0}–{1}, simulated activations shown before {2}', g.cover[0], g.cover[1], g.vf_y || tr8('its start'))
                      : tr8('backtest, simulated activations shown before {0}', g.vf_y || tr8('its start')))
           : tr8('no backtest recorded'),
      g.n_after ? tr8('{0} simulated row(s) dated after the start are not shown', g.n_after) : ''].filter(Boolean).join('\n');
    // the version's reference period, written in its row: 'analysed 2000–2022' over those years,
    // else why there is none (before the version's start; across the row when no start is recorded)
    const why = !g.bt ? 'nb' : g.cover ? '' : 'nr';
    const note = g.cover ? {t0: Date.UTC(g.cover[0], 0, 1), t1: Date.UTC(g.cover[1] + 1, 0, 1),
                            txt: tr8('analysed {0}–{1}', g.cover[0], g.cover[1])}
               : {t0: NA0, t1: st != null ? st : NA1,
                  txt: why === 'nb' ? tr8('no backtest recorded') : tr8('analysed period not recorded')};
    out.push({h: 26, lcls: 'tlver', bg: '#F2F2F2',
      lab: `<span class='tln' title='${tlEsc(tip)}'><b>${tlEsc(vl)}</b> <span class='tlst${dev ? ' dev' : ''}'>${tlEsc(stat)}</span></span>`,
      spans: [Object.assign({y: 5, hh: 16, cls: 'tlcovt', tip}, note)].concat(st != null ? [{t0: st, t1: Math.max(en, st + DAY), y: 5, hh: 16, tip,
        cls: 'tlband' + (g.old ? ' old' : dev ? ' dev' : '') + (g.end ? '' : ' open'),
        txt: tlFmt(g.start) + ' → ' + (g.end ? tlFmt(g.end) : tr8('no end recorded'))}] : [])});
    const cov = g.cover ? {t0: Date.UTC(g.cover[0], 0, 1), t1: Date.UTC(g.cover[1] + 1, 0, 1), y: 3, hh: 20, cls: 'tlcov',
      tip: tr8('{0}: years its backtest analysed, {1}–{2} (no mark: would not have activated)', vl, g.cover[0], g.cover[1])} : null;
    // the version in use (the grid's rule): from 1 January of the year it took effect — its
    // backtest's start year, so only with a backtest — to its end; cream, not hatched
    const use = g.bt && g.vf_y ? {y: g.vf_y, t1: g.end ? tlParse(g.end)[0] : NA1} : null;
    const utip = use ? tr8('{0}: in use from {1} — real activations only', vl, g.vf_y) : '';
    const na = tlNa(g.cover, why, vl, 3, 20, use);
    // the years not assessed (the grid's rule), hatched over the analysed span: the version's gap
    // years on every lane, a window's years with an event it could not test on its own lane
    const nxSp = (yr, tip) => ({t0: Date.UTC(yr, 0, 1), t1: Date.UTC(yr + 1, 0, 1), y: 3, hh: 20, cls: 'tlna', tip});
    const gapSp = (g.gap || []).map(yr => nxSp(yr, tr8('{0}, {1} · not assessed: the backtest has no data for this year', vl, yr)));
    if(!g.lanes.length)
      out.push({h: 22, lab: `<span class='tlw muted'>${tlEsc(tr8(g.bt ? 'no window recorded' : 'no backtest and no real activation recorded'))}</span>`,
                spans: tlNa(g.cover, why, vl, 3, 16, use).concat(tlUse(use, 3, 16, utip)), lines: st != null ? [st] : []});
    g.lanes.forEach(l => out.push({h: 26, lab: `<span class='tlw' title='${tlEsc(tlWin(l.w))}'>${tlEsc(tlWin(l.w))}</span>`,
      spans: (cov ? [cov] : []).concat(gapSp, (l.nx || []).map(yr => nxSp(yr,
        tr8('{0}, {1}, {2} · not assessed: an event this year could not be tested', vl, tlWin(l.w), yr))),
        na, tlUse(use, 3, 20, utip)), lines: st != null ? [st] : [],
      marks: l.sims.map(s => tlSimMark(s, g, l, r)).concat(l.reals.map(e => tlEvMark(e, r, true)))}));
  });
  if(!out.length) out.push({h: 26, lab: `<span class='tlw muted'>${tlEsc(tr8('no version, backtest or real activation recorded'))}</span>`});
  return out;
}
function tlFRange(k){
  let lo = Infinity, hi = tlEnd;
  (TL.fw[k] || []).forEach(g => {
    if(g.cover) lo = Math.min(lo, Date.UTC(g.cover[0], 0, 1));
    if(g.start) lo = Math.min(lo, tlParse(g.start)[0]);
    if(g.end) hi = Math.max(hi, tlParse(g.end)[0]);
    g.lanes.forEach(l => l.sims.concat(l.reals).forEach(x => { const p = tlParse(x.t || x.d); if(p) lo = Math.min(lo, p[0]); }));
  });
  if(!isFinite(lo)) lo = Date.UTC(TL.start, 0, 1);
  const y0 = new Date(lo).getUTCFullYear(), y1 = new Date(Math.min(hi, tlEnd + 3 * 366 * DAY) - 1).getUTCFullYear();
  return [Date.UTC(y0, 0, 1), Date.UTC(y1 + 1, 0, 1)];
}
function tlFw(k, scroll, init){
  const v = tlV.f; if(!TL.fw[k]) return;
  v.k = k; tlq('tlfw').value = k; v.rows = tlFRows(k);
  const [a, b] = tlFRange(k); tlSetFull(v, a, b); tlRender(v);
  // the counts are the framework's own: an earlier framework a distinct new one replaced (old
  // groups) is counted apart, never as the current framework's versions or activations
  const r = TL.rows.find(x => x.k === k), all = TL.fw[k], gs = all.filter(g => !g.old), go = all.filter(g => g.old);
  const reals = G => G.reduce((s, g) => s + g.lanes.reduce((t, l) => t + l.reals.length, 0), 0);
  const nr = reals(gs), nb = gs.filter(g => g.bt).length;
  const ns = gs.reduce((s, g) => s + g.lanes.reduce((t, l) => t + l.sims.length, 0), 0);
  const na = gs.reduce((s, g) => s + (g.n_after || 0), 0);
  tlq('tl-f-head').innerHTML = `<a href='${tlEsc(r.slug)}'><b>${tlEsc(tr8(r.name))}</b></a> · ${tlEsc(tr8(TL.life[r.life] || r.life))} · `
    + tlEsc(tr8('{0} version(s), {1} with a backtest ({2} simulated activation(s) shown)', gs.filter(g => g.v).length, nb, ns)) + ' · '
    + tlEsc(tr8('{0} real activation(s)', nr)) + (na ? ' · ' + tlEsc(tr8("{0} simulated row(s) dated after their version's start not shown", na)) : '')
    + (go.length ? ' · ' + tlEsc(tr8('earlier framework, replaced by the {0} framework: {1} version(s), {2} real activation(s)', (TL.by || {})[k], go.filter(g => g.v).length, reals(go))) : '');
  if(!init) try { history.replaceState(null, '', '#fw=' + k); } catch(e) {}
  if(scroll) tlq('tl-f-sec').scrollIntoView({block: 'start',
    behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
}
function tlInit(){
  tlInitView(tlV.p); tlInitView(tlV.f);
  let lo = Date.UTC(TL.start, 0, 1);
  TL.rows.forEach(r => r.ev.forEach(e => { const p = tlParse(e.d); if(p && p[0] < lo) lo = Date.UTC(new Date(p[0]).getUTCFullYear(), 0, 1); }));
  tlSetFull(tlV.p, lo, tlEnd);
  tlV.p.lab.addEventListener('click', ev => { const bt = ev.target.closest('.tlb'); if(bt) tlFw(bt.dataset.k, true); });
  const sel = tlq('tlfw');
  tlFwOptions();
  sel.addEventListener('change', () => tlFw(sel.value));
  const hk = (location.hash.match(/fw=([A-Z]{3}-[a-z_]+)/) || [])[1];
  const score = k => TL.fw[k].some(g => g.bt) * 1000 + TL.rows.find(r => r.k === k).ev.filter(e => !e.ah).length;
  const def = hk && TL.fw[hk] ? hk : Object.keys(TL.fw).sort((p, q) => score(q) - score(p))[0];
  tlDraw(); if(def) tlFw(def, false, true);
  let rt; addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(() => { tlRender(tlV.p); tlRender(tlV.f); }, 150); });
  document.addEventListener('aalang', tlLang);
}
function tlFwOptions(){   // the framework picker, grouped by status (its names follow the language)
  const sel = tlq('tlfw'), by = {}, k = sel.value;
  TL.rows.filter(r => TL.fw[r.k]).forEach(r => (by[r.life] = by[r.life] || []).push(r));
  sel.innerHTML = ['active', 'updating', 'development', 'retired'].filter(l => by[l])
    .map(l => `<optgroup label='${tlEsc(tr8(TL.life[l] || l))}'>`
      + by[l].map(r => `<option value='${r.k}'>${tlEsc(tr8(r.name))}</option>`).join('') + '</optgroup>').join('');
  if(k) sel.value = k;
}
// texts the script writes once: data-t8 (text) and data-t8-aria (aria-label), in the page's language
function tlTexts(root){
  root.querySelectorAll('[data-t8]').forEach(el => { el.textContent = tr8(el.dataset.t8); });
  root.querySelectorAll('[data-t8-aria]').forEach(el => { el.setAttribute('aria-label', tr8(el.dataset.t8Aria)); });
}
const tlWin = w => w === 'window not recorded' ? tr8(w) : w;   // window names are the record's own
function tlLang(){   // a language switch: month names, the controls, both views
  MON = MON_EN.map(m => tr8(m));
  ['tl-p-r', 'tl-f-r'].forEach(id => tlTexts(tlq(id)));
  const P = tlV.p, pa = P.a, pb = P.b; tlSetFull(P, P.full[0], P.full[1]); P.a = pa; P.b = pb;   // its year list
  tlFwOptions(); tlDraw();
  const v = tlV.f; if(v.k){ const a = v.a, b = v.b; tlFw(v.k, false, true); tlZoom(v, a, b); }
}
tlInit();
"""


# ---------------- which frameworks would have activated in the same years (D273)
COR_MIN = 15               # shared years a pair needs for its figure to be shown
COR_REGIONS = ["Latin America & Caribbean", "West & Central Africa", "Eastern & Southern Africa",
               "Asia", "Pacific"]    # the matrix's order; then by hazard, then by country
# frameworks whose backtest years are a season's, which runs over two calendar years: southern-hemisphere
# storms, by the year the season ends (D216), and Niger flood, whose Guinean flood window is November-February
COR_SEASON = {("FJI", "storm"), ("MDG", "storm"), ("MOZ", "storm"), ("VUT", "storm"), ("NER", "flood")}
# three national frameworks with the same two forecast windows (Primera, Postrera): one finding, three pairs
COR_DRY = {("SLV", "drought"), ("GTM", "drought"), ("HND", "drought")}


def _assessed(d, f):
    """(the years f's backtest could judge, those left out because an event of the year could not
    be tested): the analysed period less its gap years (dashboards.backtest_gaps) and less the years
    with an untested event (aa.backtest_event.met NULL) and no simulated activation — Vanuatu
    storm's years with no forecast on record. Empty with no backtest or no recorded period."""
    cov, _ = _cover(f)
    if not cov:
        return set(), set()
    def of(df):
        return df[(df["country_iso3"] == f["c"]) & (df["hazard"] == f["h"])
                  & (df["version"].astype(str) == str(f["shown"]))]
    yrs = set(range(cov[0], cov[1] + 1)) - (backtest_gaps(of(d["windows"])) - set(f["hit"]))
    ev = d.get("bt_events")
    ev = of(ev) if ev is not None and len(ev) else None
    untested = ({int(y) for y in ev.loc[ev["met"].isna(), "event_year"]} - set(f["hit"])) & yrs if ev is not None else set()
    return yrs - untested, untested


def _phi(n, a, b, k):
    """Correlation of two yes/no series over n years: a and b years yes, k of them in both. None when
    either is yes in every year or in none."""
    den = a * (n - a) * b * (n - b)
    return (n * k - a * b) / math.sqrt(den) if den else None


def _chance(n, a, b, k):
    """Fisher's exact test, two-sided, of the same table: (its p-value; how often a pair with these
    counts and no link would have one under 0.05; the lowest positive coefficient these counts need
    for one under 0.05, None when none reaches it)."""
    ps = {x: math.comb(a, x) * math.comb(n - a, b - x) / math.comb(n, b)
          for x in range(max(0, a + b - n), min(a, b) + 1)}
    def p(x):
        return sum(v for v in ps.values() if v <= ps[x] * (1 + 1e-9))
    under = [x for x in ps if p(x) < 0.05]
    return p(k), sum(ps[x] for x in under), min((r for x in under if (r := _phi(n, a, b, x)) > 0), default=None)


def _short_windows(d, f):
    """[(window, first, last year)] of f's windows backtested over fewer years than the framework as a
    whole: outside them the any-window series rests on the other windows."""
    cov, _ = _cover(f)
    if not cov:
        return []
    w = d["windows"]
    w = w[(w["country_iso3"] == f["c"]) & (w["hazard"] == f["h"]) & (w["version"].astype(str) == str(f["shown"]))]
    return [(_nofire(r.window_name), int(r.analysis_start), min(int(r.analysis_end), cov[1])) for r in w.itertuples()
            if pd.notna(r.analysis_start) and pd.notna(r.analysis_end)
            and (r.analysis_start > cov[0] or r.analysis_end < cov[1])]


def _correlations(d, fws):
    """The matrix's data. fw: the frameworks in its order; p: one [r, shared years, both, only the row's,
    only the column's] per pair, row i against column j < i, row after row (r None: undefined, or
    under COR_MIN shared years). And for the text, over the pairs with a figure: their number (n); the
    pairs that pass a 5% test once the number of pairs is allowed for (Holm: clear); of the others, how
    many pass it one by one (sig) and how many chance alone would give (chance); the coefficient a
    typical pair needs to pass it (need); the range of shared years; and the untested years left out."""
    cur = d["current"]
    reg = {(r.country_iso3, r.hazard): r.region for r in cur.itertuples()}
    def rank(x, order):
        return order.index(x) if x in order else len(order)
    fs = sorted(fws, key=lambda f: (rank(reg.get((f["c"], f["h"])), COR_REGIONS), rank(f["h"], HAZARDS), f["name"]))
    yrs, left = [], []
    for f in fs:
        y, u = _assessed(d, f)
        yrs.append(y)
        if u:
            left.append((f["name"], sorted(u)))
    pairs, stat = [], []
    for i, f in enumerate(fs):
        for j, g in enumerate(fs[:i]):
            both = yrs[i] & yrs[j]
            a, b = set(f["hit"]) & both, set(g["hit"]) & both
            n, k = len(both), len(a & b)
            r = _phi(n, len(a), len(b), k) if n >= COR_MIN else None
            pairs.append([None if r is None else round(r, 2), n, k, len(a) - k, len(b) - k])
            if r is not None:
                stat.append((*_chance(n, len(a), len(b), k), r, n, g, f))
    stat.sort(key=lambda x: x[0])
    k = next((i for i, x in enumerate(stat) if x[0] * (len(stat) - i) >= 0.05), len(stat))
    clear, rest = stat[:k], stat[k:]
    need = sorted(x[2] for x in stat if x[2] is not None)
    return dict(
        fw=[dict(n=f["name"], s=f["slug"], l=f["life"], h=f["h"], g=rank(reg.get((f["c"], f["h"])), COR_REGIONS),
                 y=int((f["c"], f["h"]) in COR_SEASON),
                 w={"nb": "no backtest recorded", "nr": "analysed period not recorded"}.get(_cover(f)[1], ""))
            for f in fs], p=pairs, min=COR_MIN), dict(
        n=len(stat), clear=[(g["name"], f["name"], r) for *_, r, _n, g, f in clear],
        dry=bool(clear) and all({(x["c"], x["h"]) for x in c[-2:]} <= COR_DRY for c in clear),
        rest=len(rest), sig=sum(x[0] < 0.05 for x in rest), chance=sum(x[1] for x in rest),
        need=need[len(need) // 2] if need else None,
        years=[min((x[4] for x in stat), default=0), max((x[4] for x in stat), default=0)], left=left,
        short=[(f["name"], *w) for f in fs for w in _short_windows(d, f)])


def _r2(r):
    """A correlation as written on the page: 0.87, −0.43."""
    return f"{r:.2f}".replace("-", "−")


COR_JS = """
// ---- the matrix of frameworks that would have activated in the same years (D273)
function corDraw(){
  const {on, hz} = hstate(), C = D.cor, F = C.fw, box = tlq('cor');
  const esc = t => String(t).replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
  const ix = F.map((f, i) => i).filter(i => on.has(F[i].l) && (!hz || F[i].h === hz));
  if(ix.length < 2){ box.innerHTML = `<p class='empty'>${esc(tr8('Fewer than two frameworks are shown: change the filters at the top of the page.'))}</p>`; return; }
  const nm = i => tr8(F[i].n), lab = i => esc(nm(i)) + (F[i].y ? ' *' : '');
  const num = r => { const t = Math.abs(r).toFixed(2); return (r < 0 && t !== '0.00' ? '−' : '') + t; };
  const mix = r => { const p = r < 0 ? [0,83,146] : [167,31,54], a = Math.abs(r);      // OCHA's dark blue, dark red
    return 'rgb(' + p.map(v => Math.round(247 + (v - 247)*a)).join(',') + ')'; };
  const edge = (k, at) => at > 0 && F[ix[at]].g !== F[ix[at - 1]].g ? ' ' + k : '';    // a line between regions
  const cell = (i, j, cls) => { const [r, n, k, a, b] = C.p[i*(i - 1)/2 + j], miss = [j, i].filter(x => F[x].w);
    const tip = miss.length ? miss.map(x => nm(x) + ': ' + tr8(F[x].w)).join(' · ')
      : n < C.min ? tr8('{0} and {1}: {2} shared years, fewer than {3}', nm(i), nm(j), n, C.min)
      : r === null ? tr8('{0} and {1}: over their {2} shared years, one of them would have activated every year or never, so there is no figure', nm(i), nm(j), n)
      : tr8('{0} and {1}: {2} over {3} shared years. Years with both: {4}. Only {0}: {5}. Only {1}: {6}. Neither: {7}.', nm(i), nm(j), num(r), n, k, a, b, n - k - a - b);
    return r === null ? `<td class='no${cls}' title="${esc(tip)}">·</td>`
      : `<td class='${cls.trim()}' style='background:${mix(r)}${Math.abs(r) >= .77 ? ';color:#FFFFFF' : ''}' title="${esc(tip)}">${num(r)}</td>`; };
  box.innerHTML = `<table class='cgrid'><tbody>${ix.map((i, y) => `<tr><th scope='row'><a href='${F[i].s}'>${lab(i)}</a></th>`
      + ix.slice(0, y).map((j, x) => cell(i, j, edge('rt', y) + edge('cl', x))).join('')
      + `<td class='me${edge('cl', y)}${edge('rt', y)}'></td></tr>`).join('')}</tbody><tfoot><tr><td></td>${
      ix.map(i => `<th scope='col'><span>${lab(i)}</span></th>`).join('')}</tr></tfoot></table>`;
}
"""


def build_history(page, d):
    fws = _frameworks(d)
    this_year = date.today().year
    umap = {(r.country_iso3, r.hazard, str(r.event_date), r.window_name): r.url
            for r in d["act_url"].itertuples()}
    # the grid shows framework activations only (ad hoc allocations have no trigger to simulate)
    act_all = d["act_all"]
    n_adhoc = int((act_all["event_type"] != "framework_aa").sum())

    for f in fws:
        # an earlier framework a distinct new one replaced (Somalia drought's 2019 / 2020-06-23):
        # never this framework's backtest, and its activations (2020, 2021) are a retired
        # framework's — not on this row, in its summary or its CSV rows (2026-10-27 ruling), but
        # on a retired row of the timeline and in the version view
        f["olds"], f["by"] = _old_line(d, f["c"], f["h"])
        (f["shown"], f["ss"], f["y0"], f["y1"], f["n_years"], f["vf_y"],
         f["n_after"]) = _backtest(d, f["c"], f["h"], f["version"], f["olds"])
        f["ref"] = f["shown"] or f["version"]
        f["events"], f["events_old"] = _split_old(f, _events(d, f["c"], f["h"], f["ref"], umap, f["slug"]))
        f["hit"] = {}   # year -> windows (and labels, dates) that would have activated
        for r in f["ss"].itertuples():
            lab, when = _str(r.event_label), sim_when(r)
            extra = ", ".join(x for x in (lab, when if when != str(r.sim_year) else "") if x)
            f["hit"].setdefault(int(r.sim_year), []).append(
                _str(r.window_name) + (f" ({extra})" if extra else ""))
        f["n_hit"] = len(f["hit"])
        # the years the backtest could judge (_assessed, as the matrix): the analysed period less
        # the years no window could assess (DRC cholera's 2020 and 2021) and less those with an
        # event that could not be tested (Vanuatu storm's); the count and the grid leave both out
        f["assessed"], f["untested"] = _assessed(d, f)
        cov = _cover(f)[0]
        f["gap"] = (set(range(cov[0], cov[1] + 1)) - f["assessed"] - f["untested"]) if cov else set()
        f["n_sim"] = len(f["assessed"])
    # the first year shown: a recorded span's start, else (span not recorded) the first simulated
    # activation — never a start backtest_span only inferred
    y_min = min([(_cover(f)[0] or [min(f["hit"])])[0] for f in fws if _cover(f)[0] or f["hit"]]
                or [SPLIT_YEAR])
    old = y_min < SPLIT_YEAR
    years = list(range(SPLIT_YEAR if old else y_min, this_year + 1))

    # ---- the timeline's data: one portfolio row per framework (current, then retired), each
    # with its real activations and ad hoc allocations; rows for the ad hoc allocations of
    # country-hazards with no such framework; and per framework the versions / window lanes
    ret = _frameworks(d, TL_RETIRED)
    for f in ret:
        # a retired pair is a retired framework whichever of its frameworks activated: its row
        # keeps them all (the map counts it once); the version view still heads them apart
        f["olds"], f["by"] = _old_line(d, f["c"], f["h"])
        f["events"], f["events_old"] = _split_old(f, _events(d, f["c"], f["h"], f["version"], umap, f["slug"]))
        f["events"] += f["events_old"]
        f["events_old"] = []
        (f["shown"], _, f["y0"], f["y1"], f["n_years"], f["vf_y"], _) = _backtest(d, f["c"], f["h"], f["version"], f["olds"])
    tl_rows, tl_fw, tl_by, tl_old = [], {}, {}, []
    for f in fws + ret:
        k = f"{f['c']}-{f['h']}"
        ah = _events(d, f["c"], f["h"], None, umap, f["slug"], adhoc=True)
        cov, why = _cover(f)   # its reference period (the years its backtest analysed), hatched outside
        tl_fw[k] = _tl_detail(d, f)
        tl_rows.append(dict(k=k, name=f["name"], h=f["h"], life=f["life"], slug=f["slug"], cov=cov, why=why,
                            **_in_use(f, tl_fw[k], closed=f["life"] == "retired"),
                            ev=[_tl_ev(ev) for ev in f["events"]] + [_tl_ev(ev, True) for ev in ah]))
        if not f["by"]:
            continue
        tl_by[k] = f["by"]
        if f["life"] == "retired":
            continue
        # the earlier framework a distinct new one replaced, on a current pair: a retired row of its
        # own (as the map's retired layer), opening the pair's version view (fk). Its backtest: the
        # latest of its versions that has one, else none (never the new framework's)
        fvm = d["fv_meta"][(d["fv_meta"]["country_iso3"] == f["c"]) & (d["fv_meta"]["hazard"] == f["h"])]
        fo = dict(f, version=[v for v in fvm.assign(_vf=version_start(fvm)).sort_values("_vf")["version"].astype(str)
                              if v in f["olds"]][-1])
        (fo["shown"], _, fo["y0"], fo["y1"], fo["n_years"], fo["vf_y"], _) = _backtest(d, f["c"], f["h"], fo["version"])
        if fo["shown"] not in f["olds"]:
            fo["shown"] = fo["y0"] = None
        cov_o, why_o = _cover(fo)
        tl_old.append(dict(k=f"{k}-old", fk=k, h=f["h"], life="retired", slug=f["slug"], cov=cov_o, why=why_o,
                           name=i18n.add(f"{f['name']} (earlier framework, replaced by the {f['by']} framework)",
                                         "{name} (earlier framework, replaced by the {by} framework)",
                                         name=f["name"], by={l: f["by"] for l in i18n.LANGS}),
                           **_in_use(fo, tl_fw[k], closed=True, old=True),
                           ev=[_tl_ev(ev) for ev in f["events_old"]]))
    tl_rows += tl_old       # after the retired frameworks
    cur = d["current"]
    on_row = {(f["c"], f["h"]) for f in fws + ret}
    ah_rows = []
    for (c, h), g in act_all[act_all["event_type"] != "framework_aa"].groupby(["country_iso3", "hazard"]):
        if (c, h) in on_row:
            continue
        cr = cur[(cur["country_iso3"] == c) & (cur["hazard"] == h)]
        slug = f"fw-{c.lower()}-{h}.html" if len(cr) else None   # a framework page exists for every d['current'] row
        cn = next((x for x in list(g["country_name"]) + list(cur.loc[cur["country_iso3"] == c, "country_name"])
                   if isinstance(x, str) and x), c)
        ah = _events(d, c, h, None, umap, slug, adhoc=True)
        ah_rows.append(dict(k=f"{c}-{h}", name=_fwname(c, cn, hazard_word(h)), h=h, life="", slug=slug or "",
                          ev=[_tl_ev(ev, True) for ev in ah]))
    tl_rows += sorted(ah_rows, key=lambda r: r["name"])
    tl = dict(rows=tl_rows, fw=tl_fw, by=tl_by, today=date.today().isoformat(), start=TL_START,
              hz={h: PAL[HAZARDS.index(h)] for h in HAZARDS}, other="#737373", sim=SIM_COL,
              red=ACT_RED, life=dict(LIFE_LABEL, retired="retired"))

    def rate(f, w=lambda x: x):
        """The row's summary (w: one language's words)."""
        cov, why = _cover(f)
        if why == "nb":
            return w("no backtest recorded")
        # the reference period first ('analysed 2001–2025'); never a span the record does not give
        s = (w("analysed {a}–{b}: activated in {n} of {m} simulated years").format(
                 a=cov[0], b=cov[1], n=f["n_hit"], m=f["n_sim"]) if cov else
             w("analysed period not recorded: would have activated in {n} simulated years").format(n=f["n_hit"]))
        nx = sorted(f["gap"] | f["untested"])
        if cov and nx:
            s += w(" · year not assessed: {list}" if len(nx) == 1 else
                   " · years not assessed: {list}").format(list=", ".join(map(str, nx)))
        if f["version"] is None:
            s += w(" · backtest of version {v}").format(v=f["shown"])
        elif str(f["shown"]) != str(f["version"]):
            s += w(" · backtest of version {v} (the current version has none)").format(v=f["shown"])
        if f["n_after"]:
            s += w(" · {n} simulated row dated after the version's start not shown" if f["n_after"] == 1 else
                   " · {n} simulated rows dated after the version's start not shown").format(n=f["n_after"])
        return s

    def n_real(f, w=lambda x: x):
        n = len(f["events"])
        return (w("{n} real activation" if n == 1 else "{n} real activations").format(n=n) if n
                else w("no real activation"))

    def rate_html(f):
        return TC(lambda w: _nofire(rate(f, w) + " · " + n_real(f, w)))

    def life_tag(lc):
        return f"<span class='lf lf-{lc}'>{T(LIFE_LABEL.get(lc, lc))}</span>"

    def ev_tip(ev, w=lambda x: x):
        return (w("activated {d}").format(d=ev["date"]) + (f" · {ev['win']}" if ev["win"] else "")
                + (f" · {ev['label']}" if ev["label"] else "")
                + f" · {ev['funds'] or w('amount not recorded')}"
                + ("" if ev["same"] else w(" · under version {v}").format(v=ev["version"] or "?")))

    def markers(evs):
        """Real activations as links to their most relevant page (announcement, else CERF
        allocation, else the framework page): solid under the version simulated, hollow under
        another version; activations sharing a page share one marker, with a count."""
        out, groups = "", {}
        for ev in evs:
            groups.setdefault((not ev["same"], ev["href"] or ""), []).append(ev)
        for (other, href), g in sorted(groups.items(), key=lambda kv: kv[0][0]):
            tip = ATTRC("title", lambda w, g=g, href=href: _nofire(
                " | ".join(ev_tip(ev, w) for ev in g)
                + (w(" — opens {page}").format(page=w(g[0]["goes"])) if href else "")))
            cnt = f"<sup>{len(g)}</sup>" if len(g) > 1 else ""
            cls = "old" if other else "real"
            ext = "" if href.endswith(".html") and "://" not in href else " target='_blank' rel='noopener'"
            out += (f"<a class='mk' href='{html.escape(href)}'{ext} {tip}><span class='dot {cls}'></span>{cnt}</a>"
                    if href else f"<span class='mk' {tip}><span class='dot {cls}'></span>{cnt}</span>")
        return out

    # ---- the overview grid
    head = ((f"<th class='old' {ATTR('title', '{a}–{b}: simulated years summarised', a=y_min, b=SPLIT_YEAR - 1)}>"
             f"{y_min}–<br>{SPLIT_YEAR - 1}</th>") if old else "")
    head += "".join(f"<th class='y{' dec' if y % 10 == 0 else ''}'>{y}</th>" for y in years)
    trs = []
    for f in fws:
        # the years the backtest analysed (its reference period); a year outside them shows no
        # simulation, so it is hatched (td.na) rather than left blank like an analysed year in
        # which the trigger would not have activated. No recorded span: only the years with a
        # simulated activation are known to be analysed.
        cov, _why = _cover(f)
        sim_yrs = f["assessed"] if cov else set(f["hit"])   # less the years not assessed, hatched too
        cells = ""
        if old:
            pre_ev = [ev for ev in f["events"] if ev["year"] < SPLIT_YEAR]
            if cov and cov[0] < SPLIT_YEAR:
                a, b = cov[0], min(cov[1], SPLIT_YEAR - 1)
                n_h = sum(1 for y in f["hit"] if y < SPLIT_YEAR)
                m = sum(1 for y in f["assessed"] if a <= y <= b)
                tip = ATTR("title", "{a}–{b}: would have activated in {n} of {m} simulated years",
                           a=a, b=b, n=n_h, m=m)
                cells += (f"<td class='old' {tip}><b>{n_h}</b><span class='of'>/{m}</span>"
                          f"{markers(pre_ev)}</td>")
            else:
                n_h = sum(1 for y in f["hit"] if y < SPLIT_YEAR)   # only where the span is not recorded
                tip = ATTRC("title", lambda w, f=f, n_h=n_h: f"{y_min}–{SPLIT_YEAR - 1}: " + (
                    w("analysed period not recorded: would have activated in {n} simulated years").format(n=n_h)
                    if n_h else _na_why(f, w)))
                cnt = f"<b>{n_h}</b><span class='of'>/?</span>" if n_h else ""
                cells += f"<td class='old na' {tip}>{cnt}{markers(pre_ev)}</td>"
        for y in years:
            evs = [ev for ev in f["events"] if ev["year"] == y]
            hit = f["hit"].get(y)
            in_use = f["vf_y"] is not None and f["shown"] and y >= f["vf_y"]
            def tips(w, y=y, evs=evs, hit=hit, in_use=in_use, sim_yrs=sim_yrs, f=f):
                t = [f"{y}"]
                if in_use:   # never simulation from the version's start year on
                    t.append(w("version {v} in use (took effect {y}): real activations only"
                               if str(f["shown"]) == str(f["version"]) else
                               "from {y}, version {v} (took effect {y}) and later versions in use: real "
                               "activations only").format(v=f["shown"], y=f["vf_y"]))
                elif hit:
                    t.append(w("simulation: would have activated — {list}").format(list=", ".join(sorted(set(hit)))))
                elif y in sim_yrs:
                    t.append(w("simulation: would not have activated"))
                elif y in f["gap"]:
                    t.append(w("not assessed: the backtest has no data for this year"))
                elif y in f["untested"]:
                    t.append(w("not assessed: an event this year could not be tested"))
                else:
                    t.append(_na_why(f, w))
                return _nofire(" · ".join(t + [ev_tip(ev, w) for ev in evs]))
            mk = ("<span class='dot sim'></span>" if hit and not in_use else "") + markers(evs)
            cls = "use" if in_use else "" if y in sim_yrs else "na"   # na: hatched, outside the analysed period or not assessed
            cells += (f"<td class='{cls}' {ATTRC('title', tips)}>{mk}</td>")
        trs.append(
            f"<tr class='hrow' data-life='{f['life']}' data-haz='{_esc(f['h'])}'>"
            f"<th class='fw'><a href='{f['slug']}'>{T(f['name'])}</a> {life_tag(f['life'])}"
            f"<span class='rate'>{rate_html(f)}</span></th>{cells}</tr>")
    grid = (f"<div class='scroll hscroll'><table class='hgrid'><thead><tr><th class='fw'>{T('framework')}</th>"
            f"{head}</tr></thead><tbody>{''.join(trs)}</tbody></table></div>")

    # ---- the rows behind the grid (CSV download, filtered client-side)
    rows = []
    for f in fws:
        base = dict(framework=f["name"], country_iso3=f["c"], hazard=f["h"],
                    status=LIFE_LABEL.get(f["life"], f["life"]), lifecycle=f["life"])
        for r in f["ss"].sort_values(["sim_year", "window_name"]).itertuples():
            when = sim_when(r)   # the day / hour when recorded (event_date, event_time)
            rows.append(dict(base, kind="simulated", version=f["shown"],
                             window=_nofire(r.window_name), year=int(r.sim_year),
                             event_date=when if when != str(r.sim_year) else "",
                             event_label=_str(r.event_label), amount_usd=None, funding="",
                             same_version_as_simulated="", source_note=_str(r.source_note)))
        for ev in f["events"]:
            rows.append(dict(base, kind="real", version=ev["version"], window=_nofire(ev["win"]),
                             year=ev["year"], event_date=ev["date"], event_label=ev["label"],
                             amount_usd=ev["amount"], funding=ev["funds_csv"],
                             # vs the version simulated; vs the current one without a backtest
                             same_version_as_simulated="yes" if ev["same"] else "no",
                             source_note=""))

    no_bt = [f for f in fws if not f["shown"]]
    aft = [f for f in fws if f["n_after"]]
    after_note = (" " + TBC(lambda w: w(
        "{n} simulated rows dated after their version's start are not shown ({list}).").format(
            n=sum(f["n_after"] for f in aft),
            list=_esc(", ".join(w(f["name"]) + " " + str(f["shown"]) for f in aft)))) if aft else "")
    # ---- the matrix of frameworks that would have activated in the same years
    cor, cs = _correlations(d, fws)
    def cor_clear(w):
        pairs = "; ".join(w("{a} and {b} ({r})").format(a=_esc(w(a)), b=_esc(w(b)), r=_r2(r)) for a, b, r in cs["clear"])
        return " ".join(x for x in (
            w("Across all current frameworks, {n} pairs have at least {m} shared years.").format(n=cs["n"], m=COR_MIN),
            w("Clearly beyond chance: {list}.").format(list=pairs) if pairs else w("None of their figures is clearly beyond chance."),
            w("These are neighbouring countries whose frameworks have the same two forecast windows, so the three figures are close to one finding.")
            if cs["dry"] else "") if x)
    cor_text = cor_chance = ""
    if cs["n"]:
        need = _r2(cs["need"]) if cs["need"] else None
        cor_text = f"<p>{TBC(cor_clear)}</p>" + (f"""<p>{TBF("The other figures are mostly within what chance alone gives. That does not rule out a link: with so few years, a typical pair needs a figure of about {r} to pass the usual 5% test.", r=need)}</p>""" if need else "")
        cor_chance = " " + TBF(
            "The test is Fisher's exact test. The pairs named above still pass it once the number of pairs is allowed for (Holm's method); of the other {n}, {s} pass it, where about {e} would with no link between any two frameworks."
            if cs["clear"] else
            "The test is Fisher's exact test: {s} of the {n} pairs pass it, where about {e} would with no link between any two frameworks.",
            n=cs["rest"], s=cs["sig"], e=f"{cs['chance']:.0f}")
    cor_left = ((" " + TBC(lambda w: w("A year with an event that could not be tested is left out: {list}.").format(
        list="; ".join(f"{_esc(w(n))} {', '.join(map(str, y))}" for n, y in cs["left"])))) if cs["left"] else "")
    cor_short = ((" " + TBC(lambda w: w("A window backtested over fewer years than its framework counts as not activated in the others: {list}.").format(
        list="; ".join(f"{_esc(w(n))}, {_esc(x)} ({a}–{b})" for n, x, a, b in cs["short"])))) if cs["short"] else "")
    cor_html = f"""
<h2 id='cor-sec'>{T("Frameworks that would have activated in the same years")}</h2>
<p class='meta'>{TB("Each square compares two frameworks over the years both backtests analysed. <b>Red</b>: they tend to activate in the same years. <b>Blue</b>: they tend to activate in different years. Near 0: no pattern. Hover over a square to see how many years are behind it.")}</p>
<div class='corbox'>
<div class='corkey'>
 {cor_text}
 <div class='corbar' aria-hidden='true'></div>
 <div class='corax'><span>−1<br>{T("different years")}</span><span>0<br>{T("no pattern")}</span><span>+1<br>{T("same years")}</span></div>
 <p>{TBF("<span class='tlk sq' style='background:#E6E6E6'></span> no figure: no backtest recorded, fewer than {m} shared years, or a framework that would have activated every year or never. Lines separate the regions.", m=COR_MIN)}</p>
 <p>{TB("* The backtest's years are seasons that run over two calendar years, so they can be one year off another framework's.")}</p>
</div>
<div class='corsc' id='cor' role='group' {ATTR("aria-label", "Correlation between frameworks, pair by pair")}></div>
</div>
<details class='note' style='font-size:12px;margin:4px 0 10px'><summary style='cursor:pointer'>{T("How this is counted")}</summary>
{TBF("The backtest is the one the grid above shows. A year counts as activated when any window of the framework would have activated in it, so a year in which only readiness money would go out counts like one in which all of it would. The figure is the correlation coefficient of the two yes-or-no series over the years both backtests could assess, {a} to {b} years for the pairs with a figure: +1 when the two always activate in the same years, −1 when each activates exactly in the years the other does not.", a=cs["years"][0], b=cs["years"][1])}{cor_left}{cor_short}{cor_chance}
{TB("* Storms in the southern hemisphere count in the year their season ends (December 2012 counts in 2013), and one of Niger flood's windows runs from November to February.")}</details>"""
    life_boxes = "".join(
        f"<label><input type='checkbox' value='{lc}'{' checked' if LIFE_ON[lc] else ''} "
        f"onchange='hfilt()'> {T(LIFE_LABEL[lc])} ({sum(f['life'] == lc for f in fws)})</label>"
        for lc in LIVE)
    hz_opts = "".join(OPT(h, h) for h in sorted({f["h"] for f in fws}, key=lambda h: (haz(h) == "other", h)))
    # ---- the timeline (portfolio view, then the framework view); drawn by TL_JS from D.tl
    hz_on = sorted({r["h"] for r in tl_rows}, key=lambda h: (haz(h) == "other", h))
    hz_key = " ".join(f"<span class='tlk' style='background:{tl['hz'].get(h, tl['other'])}'></span>{T(h)}"
                      for h in hz_on if h in HAZARDS) + (f" <span class='tlk' style='background:{tl['other']}'></span>{T('other')}"
                                                        if any(h not in HAZARDS for h in hz_on) else "")
    n_ret = len(ret) + len(tl_old)   # with the replaced frameworks, as the map's retired layer
    n_ah = sum(e["ah"] for r in tl_rows for e in r["ev"])
    tl_html = f"""
<h2 id='tl-p-sec'>{T("When the frameworks activated")}</h2>
<p class='meta'>{TB("Each mark is a real activation (the trigger was met and the pre-arranged money released), placed at its month, or its day when recorded, sized by the money released and coloured by hazard; hover or tab to a mark for the details, click it for its announcement (else its CERF allocation page, else the framework page), and click a framework's name to see it version by version below.")}</p>
<div class='tlbar'>
 <label><input type='checkbox' id='tlret' onchange='tlDraw()'> {TF("retired frameworks ({n})", n=n_ret)}</label>
 <label {ATTR("title", "money released without a pre-agreed trigger")}><input type='checkbox' id='tladh' onchange='tlDraw()'>
  {TF("non-framework allocations ({n}), which are not framework activations", n=n_ah)}</label>
 <span class='tlr' id='tl-p-r'></span><span class='cnt' id='tl-p-n'></span></div>
<div class='tl' id='tl-p'><div class='tll'></div><div class='tlsc'><svg role='group'
 {ATTR("aria-label", "Real activations by date, one row per framework")}></svg></div></div>
<p class='legend'>{hz_key} · {TB("size: money released (<span class='tlk ring'></span> amount not recorded) · <span class='tlk dia' style='background:#999999'></span> non-framework allocation · faint bar behind a mark: the month, or the whole year, its date is known to · <span class='tlk sq na'></span> outside the years the framework's backtest analysed, or no backtest recorded (hover a row for its years) · <span class='tlk sq use'></span> the version in use, from the year it took effect: real activations only, as in the grid below · dashed red line: today. Drag along the dates (top or bottom) to zoom.")}</p>
<h2 id='tl-f-sec'>{T("One framework, version by version")}</h2>
<p class='meta'>{TBF("Each version is a band from the day it took effect, with one lane per window under it: <span class='tlk sq' style='background:{sim}'></span> the years its trigger would have activated in its backtest, which is fixed before the version is endorsed and so drawn only before the version's start (dotted line), and <span class='tlk' style='background:{red}'></span> its real activations, which can only come after; the backtests give years today, and the day (for storms the hour) appears as the trigger analyses provide it.", sim=SIM_COL, red=ACT_RED)}</p>
<div class='tlbar'><label>{T("framework")} <select id='tlfw'></select></label><span class='tlr' id='tl-f-r'></span></div>
<p class='meta' id='tl-f-head'></p>
<div class='tl' id='tl-f'><div class='tll'></div><div class='tlsc'><svg role='group'
 {ATTR("aria-label", "One framework: its versions, simulated and real activations by date")}></svg></div></div>
<p class='legend'>{TBF("<span class='tlk sq' style='background:#C5DFEF;box-shadow:inset 0 0 0 1px #64BDEA'></span> version endorsed · <span class='tlk sq' style='background:#FAF0BB;box-shadow:inset 0 0 0 1px #FFC800'></span> version in development · <span class='tlk sq' style='background:#F2F2F2;box-shadow:inset 0 0 0 1px #BFBFBF'></span> version of an earlier framework, replaced by a new one · <span class='tlk sq' style='background:#E3EDF6'></span> years its backtest analysed, written in the version's row (no mark: would not have activated) · <span class='tlk sq na'></span> not in the analysed period, year not assessed, or no backtest recorded: no simulation result there · <span class='tlk sq use'></span> the version in use, from the year it took effect to its end: real activations only · <span class='tlk sq' style='background:{sim}'></span> would have activated: a block for the year, a square on the day or hour · <span class='tlk' style='background:{red}'></span> real activation, sized by the money released.", sim=SIM_COL, red=ACT_RED)}</p>"""
    grid_note = TB(
        "The version simulated is the current one; where the current version has no recorded backtest, the "
        "latest version that has one, as the row says. A solid red marker is an activation under the version "
        "simulated in that row (under the current version where there is no backtest); a hollow one, under "
        "another version, whose triggers may differ. Each real-activation marker links to its announcement, "
        "else its CERF allocation page, else the framework page (hover for which). A version's backtest is "
        "fixed before it is endorsed, and real activations can only come after: from the year the version "
        "took effect, a row shows real activations only.")
    # a current framework that replaced an earlier, distinct one (Somalia drought): where that
    # framework's activations are now
    repl = [f for f in fws if f["olds"]]
    repl_note = (" " + TBC(lambda w: w(
        "The activations of an earlier framework that a distinct new one replaced, on the same country "
        "and hazard, are a retired framework's, not the new one's: they are not on its row here but on a "
        "row of their own in the timeline above, with the retired frameworks ({list}).").format(
            list=_esc(", ".join(w(f["name"]) for f in repl)))) if repl else "")
    no_bt_note = TBC(lambda w: w(
        "Real activations are framework activations only: the {n} non-framework allocations on record (money released "
        "without a pre-agreed trigger) are left out, as there is no trigger to simulate them against. No "
        "backtest recorded yet for {m} of the {t} frameworks: {list}.").format(
            n=n_adhoc, m=len(no_bt), t=len(fws),
            list=_esc(", ".join(w(f["name"]) for f in no_bt)) or w("none")))
    panels = f"""
<style>
.lf {{ display:inline-block; padding:0 8px; border-radius:9px; font-size:11px; font-weight:600; white-space:nowrap; }}
.lf-active {{ background:#C5DFEF; color:#004987; }} .lf-updating {{ background:#E3EDF6; color:#005392; }}
.lf-development {{ background:#FAF0BB; color:#815017; }}
.muted {{ color:#737373; }}
.fbar input[type=checkbox] {{ vertical-align:-2px; }}
.fbar .cnt {{ font-size:12px; color:#737373; margin-left:auto; }}
.hscroll {{ max-height:none; background:#FFFFFF; }}
table.hgrid {{ border-collapse:separate; border-spacing:0; font-size:12px; }}
table.hgrid th, table.hgrid td {{ border-bottom:1px solid #F2F2F2; }}
table.hgrid thead th {{ background:#E3EDF6; font-size:10px; font-weight:600; color:#4D4D4D; padding:4px 0;
  text-align:center; border-bottom:2px solid #C5DFEF; position:sticky; top:0; z-index:2; }}
table.hgrid thead th.dec {{ color:#262626; }}
table.hgrid th.fw {{ position:sticky; left:0; z-index:1; background:#FFFFFF; text-align:left; font-weight:400;
  padding:5px 10px; min-width:340px; max-width:360px; border-right:1px solid #C5DFEF; }}
table.hgrid thead th.fw {{ background:#E3EDF6; z-index:3; font-size:12px; }}
table.hgrid th.fw a {{ font-weight:600; }}
.rate {{ display:block; font-size:11px; color:#737373; margin-top:1px; }}
table.hgrid td {{ width:34px; min-width:34px; max-width:34px; height:34px; padding:0; text-align:center; line-height:1.1; }}
table.hgrid td sup {{ font-size:9px; color:#A71F36; margin-left:-2px; }}
table.hgrid td + td {{ border-left:1px solid #F2F2F2; }}
table.hgrid td.na, p.legend .sw.na {{ background:repeating-linear-gradient(135deg, #F2F2F2 0 3px, #C5DFEF 3px 4.5px); }}
table.hgrid td.use {{ background:#FAF0BB; }}
table.hgrid a.mk {{ text-decoration:none; }} table.hgrid a.mk:hover .dot {{ transform:scale(1.25); }}
table.hgrid td.old, table.hgrid th.old {{ min-width:52px; width:52px; border-right:2px solid #C5DFEF; font-size:11px; }}
table.hgrid td.old .of {{ color:#737373; }}
table.hgrid tr.hrow:hover th.fw, table.hgrid tr.hrow:hover td:not(.na) {{ background:#E3EDF6; }}
table.hgrid .dot {{ margin:0 1px; }}
.dot.sim {{ background:{SIM_COL}; width:11px; height:11px; }}
table.hgrid .dot.real {{ width:10px; height:10px; box-shadow:0 0 0 1.5px #FFFFFF, 0 0 0 3px {ACT_RED}; margin:0 3px; }}
table.hgrid .dot.old {{ width:8px; height:8px; margin:0 2px; }}
p.legend .sw {{ display:inline-block; width:14px; height:12px; background:#FFFFFF; border:1px solid #C5DFEF; vertical-align:middle; margin:0 2px; }}
@media (max-width:700px) {{ table.hgrid th.fw {{ min-width:170px; max-width:200px; }} }}
/* the interactive timeline */
#tl-p-sec, #tl-f-sec, #cor-sec {{ scroll-margin-top:84px; }}   /* clear of the sticky filter bar */
.tl {{ display:flex; background:#FFFFFF; border:1px solid #E6E6E6; border-radius:6px; margin:6px 0 4px; }}
.tl .tll {{ flex:0 0 250px; width:250px; border-right:1px solid #C5DFEF; font-size:12px; min-width:0; }}
.tl .tlrow {{ display:flex; align-items:center; gap:6px; padding:0 8px; overflow:hidden; white-space:nowrap; box-sizing:border-box; }}
.tl .tlb, .tl .tln, .tl .tlw {{ overflow:hidden; text-overflow:ellipsis; min-width:0; flex:1 1 auto; text-align:left; }}
.tl .tlb {{ background:none; border:0; padding:0; font:inherit; font-weight:600; color:#004987; cursor:pointer; }}
.tl .tlb:hover {{ text-decoration:underline; }}
.tl .tlb:focus-visible, .tlbar button:focus-visible {{ outline:2px solid #004987; outline-offset:1px; }}
.tl .lf {{ flex:0 0 auto; font-size:10px; padding:0 6px; }}
.lf-retired {{ background:#F2F2F2; color:#4D4D4D; }} .lf-ah {{ background:#E4D7E8; color:#5B2C86; }}
.tl .tlrow.tlver {{ background:#F2F2F2; }} .tl .tlw {{ padding-left:14px; color:#262626; }}
.tl .tlst {{ font-size:10.5px; color:#004987; }} .tl .tlst.dev {{ color:#815017; }}
.tl .tlsc {{ flex:1 1 auto; min-width:0; overflow-x:auto; overflow-y:hidden; }}
.tl svg {{ display:block; font-family:inherit; }}
.tl .tlg {{ stroke:#F2F2F2; }} .tl .tlg.maj {{ stroke:#C5DFEF; }}
.tl .tlt {{ font-size:10.5px; fill:#4D4D4D; }}
.tl .tltoday {{ stroke:{ACT_RED}; stroke-dasharray:3 3; opacity:.55; }}
.tl .tlbr {{ fill:#000000; fill-opacity:0; cursor:col-resize; touch-action:none; }}
.tl .tlbr:hover {{ fill:#0074B7; fill-opacity:.06; }}
.tl .tlsel {{ fill:#0074B7; fill-opacity:.12; pointer-events:none; }}
.tl .tlext {{ opacity:.22; pointer-events:none; }}
.tl .tlamt, .tl .tlbt {{ font-size:10px; fill:#262626; pointer-events:none; }}
.tl .tlband {{ fill:#C5DFEF; stroke:#64BDEA; }} .tl .tlband.open {{ fill-opacity:.55; }}
.tl .tlband.dev {{ fill:#FAF0BB; stroke:#FFC800; stroke-dasharray:4 3; }}
.tl .tlband.old {{ fill:#F2F2F2; stroke:#BFBFBF; }}   /* an earlier framework, replaced by a new one */
.tl .tluse {{ fill:#FAF0BB; }}   /* the version in use: the grid's cream (td.use), a shade deeper on the white rows */
.tl .tlrow.tlsec {{ background:#E3EDF6; white-space:normal; line-height:1.25; }}   /* a heading may wrap: two lines */
.tl .tlsect {{ padding-left:0; font-weight:600; color:#262626; max-height:100%; }}
.tl .tlcov {{ fill:#E3EDF6; }}
.tl .tlna {{ fill:url(#tlhatch); }}   /* outside the analysed period: the pattern in the page's hidden svg */
.tl .tlcovt {{ fill:#000000; fill-opacity:0; }} .tl .tlnote {{ fill:#737373; }}
.tl .tlvs {{ stroke:#999999; stroke-dasharray:2 3; }}
.tl .tlm {{ cursor:pointer; outline:none; }} .tl g.tlm {{ cursor:default; }}
.tl .tlm .mk {{ transform-box:fill-box; transform-origin:center; }}
.tl .tlm:hover .mk, .tl .tlm:focus .mk {{ transform:scale(1.35); }}
.tl .tlm:focus-visible .mk {{ stroke:#262626; stroke-width:2; }}
@media (prefers-reduced-motion: no-preference) {{ .tl .tlm .mk {{ transition:transform .12s ease-out; }} }}
.tlbar {{ display:flex; gap:8px 14px; flex-wrap:wrap; align-items:center; font-size:12.5px; margin:6px 0; }}
.tlbar .tlr {{ display:flex; gap:6px 10px; flex-wrap:wrap; align-items:center; }}
.tlbar input[type=date], .tlbar select, .tlbar button {{ font:inherit; font-size:12px; }}
.tlbar .rhint {{ color:#737373; font-size:11.5px; }} .tlbar .cnt {{ font-size:12px; color:#737373; margin-left:auto; }}
.tlk {{ display:inline-block; width:10px; height:10px; border-radius:50%; vertical-align:-1px; margin:0 2px; }}
.tlk.sq {{ border-radius:2px; }} .tlk.dia {{ transform:rotate(45deg) scale(.85); border-radius:1px; }}
.tlk.ring {{ background:#FFFFFF !important; box-shadow:inset 0 0 0 1.5px #737373; }}
.tlk.na {{ background:repeating-linear-gradient(135deg, #F2F2F2 0 3px, #C5DFEF 3px 4.5px); box-shadow:inset 0 0 0 1px #C5DFEF; }}
.tlk.use {{ background:#FAF0BB; box-shadow:inset 0 0 0 1px #E6E6E6; }}
#tltip {{ position:fixed; z-index:60; display:none; max-width:340px; background:#262626; color:#FFFFFF; font-size:12px;
  line-height:1.45; padding:7px 10px; border-radius:5px; white-space:pre-line; pointer-events:none;
  box-shadow:0 2px 8px rgba(0,0,0,.2); }}
@media (max-width:700px) {{ .tl .tll {{ flex-basis:128px; width:128px; font-size:11px; }} .tl .lf {{ display:none; }}
  .tlbar .rhint {{ display:none; }} }}
/* the matrix of frameworks that would have activated in the same years: its text sits in the empty corner
   where there is room, above the matrix otherwise */
.corbox {{ display:grid; background:#FFFFFF; border:1px solid #E6E6E6; border-radius:6px; padding:14px; margin:6px 0; }}
.corsc {{ overflow-x:auto; min-width:0; }}
.corkey {{ max-width:500px; font-size:12.5px; color:#4D4D4D; }} .corkey p {{ margin:0 0 10px; }}
.corbar {{ height:12px; border-radius:2px; background:linear-gradient(90deg, rgb(0,83,146), rgb(247,247,247), rgb(167,31,54)); }}
.corax {{ display:flex; justify-content:space-between; font-size:11.5px; line-height:1.3; margin:3px 0 10px; text-align:center; }}
.corax span:first-child {{ text-align:left; }} .corax span:last-child {{ text-align:right; }}
@media (min-width:1200px) {{ .corkey, .corsc {{ grid-area:1 / 1; }} .corkey {{ justify-self:end; align-self:start; width:470px; z-index:2; }} }}
table.cgrid {{ border-collapse:separate; border-spacing:0; font-size:10.5px; color:#000000; }}
table.cgrid tbody th {{ position:sticky; left:0; z-index:1; background:#FFFFFF; text-align:right; font-weight:400; font-size:12px;
  padding:0 8px 0 0; white-space:nowrap; }}
table.cgrid td {{ width:32px; min-width:32px; height:26px; padding:0; text-align:center; box-sizing:border-box;
  border:solid #FFFFFF; border-width:1px 0 0 1px; }}
table.cgrid td.no {{ background:#E6E6E6; color:#737373; }} table.cgrid td.me {{ background:#F7F7F7; }}
table.cgrid td.rt {{ border-top-color:#4D4D4D; }} table.cgrid td.cl {{ border-left-color:#4D4D4D; }}
table.cgrid tbody td:hover {{ outline:2px solid #262626; outline-offset:-1px; }}
table.cgrid tfoot td {{ background:#FFFFFF; position:sticky; left:0; z-index:1; }}
table.cgrid tfoot th {{ font-weight:400; font-size:12px; vertical-align:top; padding:6px 0 0; }}
table.cgrid tfoot th span {{ writing-mode:vertical-rl; transform:rotate(180deg); white-space:nowrap; }}
@media (max-width:700px) {{ table.cgrid tbody th {{ white-space:normal; width:104px; min-width:104px; font-size:11px; line-height:1.1; }} }}
</style>
<div class='fbar' id='hbar'>{life_boxes}
 <label>{T("hazard")} <select id='hhaz' onchange='hfilt()'>{OPT("", "all")}{hz_opts}</select></label>
 <button class='dl' onclick='histCsv()' {ATTR("title", "the simulated and real activations of the frameworks shown")}>⬇ CSV</button>
 <span class='cnt' id='hn'></span></div>
<svg width='0' height='0' style='position:absolute' aria-hidden='true' focusable='false'><defs>
 <pattern id='tlhatch' width='4.5' height='4.5' patternUnits='userSpaceOnUse' patternTransform='rotate(45)'>
  <rect width='4.5' height='4.5' fill='#F2F2F2'/><rect width='1.5' height='4.5' fill='#C5DFEF'/></pattern></defs></svg>
{tl_html}
<h2>{T("Every current framework, year by year")}</h2>
<p class='meta'>{TBF("One row per framework: its current trigger run over the past years (the backtest), and its real activations. Each row gives the years its backtest analysed; years outside them, and the years the backtest could not assess, are hatched, as there is no simulation result for them. Years before {y} are summarised in the first column (years the trigger would have activated / years simulated). Hover a cell for the windows and the money; the framework's page has its window-by-window grid.", y=SPLIT_YEAR)}</p>
{grid}
<p class='legend'>{TB("<span class='dot sim'></span> would have activated (simulation, any window) · <span class='dot real'></span> activated, money released · <span class='dot old'></span> activated under a different version (hover for which) · <sup style='color:#A71F36'>2</sup> several activations that year · <span class='sw'></span> analysed year, would not have activated · <span class='sw na'></span> not in the analysed period, year not assessed, or no backtest recorded · <span class='sw use'></span> the version in use: real activations only")}</p>
<p class='meta'>{grid_note}{after_note}{repl_note} {no_bt_note}</p>
{cor_html}"""
    js = TL_JS + COR_JS + """
function hstate(){
  const on = new Set([...document.querySelectorAll('#hbar input[type=checkbox]:checked')].map(b=>b.value));
  return {on, hz: document.getElementById('hhaz').value};
}
function hfilt(){
  const {on, hz} = hstate(); let n = 0;
  document.querySelectorAll('tr.hrow').forEach(el=>{
    const ok = on.has(el.dataset.life) && (!hz || el.dataset.haz === hz);
    el.style.display = ok ? '' : 'none';
    if(ok) n++; });
  document.getElementById('hn').textContent = tr8(n === 1 ? '{0} framework shown' : '{0} frameworks shown', n);
  if(typeof tlDraw === 'function') tlDraw();   // the timeline follows the same filters
  corDraw();                                   // and so does the matrix under the grid
}
function histCsv(){
  const {on, hz} = hstate();
  const cols = ['framework','country_iso3','hazard','status','kind','version','window','year',
                'event_date','event_label','amount_usd','funding','same_version_as_simulated',
                'source_note'];
  const q = v => { if(v == null) return ''; const s = String(v);
    return /[",\\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; };
  const rows = D.rows.filter(r => on.has(r.lifecycle) && (!hz || r.hazard === hz));
  const csv = [cols.join(',')].concat(rows.map(r => cols.map(c => q(r[c])).join(','))).join('\\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([csv], {type: 'text/csv;charset=utf-8'}));
  a.download = 'historical-activations.csv'; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
hfilt();
document.addEventListener('aalang', hfilt);
// after the browser's Back button the controls come back as the reader left them, once the page has
// drawn its opening view: draw again when they differ from what was drawn
const hctl = () => [...document.querySelectorAll('#hbar input, #hbar select, #tlret, #tladh')].map(el=>el.type==='checkbox' ? el.checked : el.value).join('|');
const hdrawn = hctl();
window.addEventListener('pageshow', ()=>{ if(hctl() !== hdrawn) hfilt(); }, {once:true});"""
    intro = TB("A <b>simulated activation</b> means today's trigger would have activated in a past "
               "year, given the historical data for that year. A <b>real activation</b> means the trigger was actually met and the "
               "pre-arranged money was released.")
    import figure_check
    figure_check.KEY["history"] = tl         # the cross-page figure check (build_site)
    _dash_page(page, "pillar-history.html", "Historical activations", intro, panels,
               json.dumps({"rows": rows, "tl": tl, "cor": cor}, default=str).replace("</", "<\\/"), js)
