"""The backtest file: one file per framework version, committed in the repo that produced it.

    backtest/<ISO3>-<hazard>-<version>.json

It holds what a version's triggers would have done, from the data (the simulated record
only, D254; a real activation is never in it): for each window, every event it was assessed on, met or not, and below it
the same per trigger where known. docs/backtest-record-sop.md says how the file is produced,
checked and written to the record; this module is the format (version 1), the check, and the
function that writes the file.

ONE file, standard library only, Python 3.9 or later, so it can be copied into an analysis
repo as it is, or imported from a checkout of this one. An analyst working in R writes the
JSON directly. reference/backtest_file/schema-v1.json (printed from SCHEMA below) checks its
shape with a draft 2020-12 validator; the rules a schema cannot state (something listed twice,
impossible dates, a gap year outside the analysis) are checked only by this module's
`validate` command, which needs nothing but Python.

What is refused (the file is not written, nothing is sent on):
- the shape: a missing or unknown field, a wrong type, a code that is not lower_snake_case,
  a version label that is not YYYY[-MM[-DD]], a source with no repository, file and commit
  (code) or no document reference (document);
- a file not named <ISO3>-<hazard>-<version>.json;
- a window, a trigger, or an event (year + label) listed twice;
- an analysis span that ends before it starts, or a gap year outside it;
- a date or time that is no date, or more than a year from the event's year; a time with
  no UTC offset; a number that is not finite (NaN).

What is only reported (a human call, as in the database, where `met` is entered):
- a year where the window's record and its triggers, combined by their rule, disagree;
- a reported return period more than a tenth from the one the events give;
- a window whose chance to activate is per event, with an event that has no name or with
  no event at all;
- a met event in a year recorded as not assessed, a value with no unit, a trigger with no
  event, no note on which analysis this is.

Usage:
    python scripts/backtest_file.py validate backtest/XXX-storm-2026-01-15.json [...]
    python scripts/backtest_file.py schema > reference/backtest_file/schema-v1.json

    from backtest_file import add_events, source_from_git, write
    doc = {"schema_version": 1, "framework": {...}, "source": source_from_git(__file__),
           "windows": [{"window_code": "action", "analysis": {...}, "chance_unit": "year",
                        "events": [], "triggers": [...]}]}
    add_events(doc, rows)          # rows: one dict per tested event, per window or per trigger
    path, to_check = write(doc, "backtest")   # checks it, then writes the file
    print("\n".join(to_check))     # what a person has to judge: read it
"""

import datetime
import json
import math
import os
import re
import subprocess
import sys

SCHEMA_VERSION = 1

CODE = "^[a-z][a-z0-9_]*$"            # aa.window.window_code, aa.window_trigger.trigger_code
DATE = "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
# One written form for a time, so a file is read the same by every Python and by R: date, T,
# hours and minutes, optional seconds, then Z or an offset.
TIME = ("^[0-9]{4}-[0-9]{2}-[0-9]{2}T([01][0-9]|2[0-3]):[0-5][0-9](:[0-5][0-9])?"
        "(Z|[+-](0[0-9]|1[0-4]):[0-5][0-9])$")
# No space or tab at either end ('Alba' and 'Alba ' are one event) and no line break. Plain
# character classes, which Python and JavaScript read the same way.
LABEL = "^([^ \\t\\r\\n]([^\\r\\n]*[^ \\t\\r\\n])?)?$"


def _obj(required, properties, **more):
    return dict({"type": "object", "additionalProperties": False, "required": required,
                 "properties": properties}, **more)


_YEAR = {"type": "integer", "minimum": 1800, "maximum": 2200}
_NUM_POS = {"type": "number", "exclusiveMinimum": 0}
_PROB = {"type": "number", "minimum": 0, "maximum": 1}

# The format, as JSON Schema (draft 2020-12, the subset `_shape` below reads). The field
# names are the file's own. FIELDS maps each to its column, so a table renamed later (D254)
# changes the map and no committed file.
SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://raw.githubusercontent.com/OCHA-DAP/ds-aa-tracking/main/reference/backtest_file/schema-v1.json",
    "title": "Backtest file, version 1",
    "description": "One framework version's simulated record: what its triggers would have "
                   "done, from the data. Never a real activation.",
    "type": "object",
    "additionalProperties": False,
    "required": ["schema_version", "framework", "source", "windows"],
    "properties": {
        "schema_version": {"const": SCHEMA_VERSION},
        "framework": {"$ref": "#/$defs/framework"},
        "source": {"$ref": "#/$defs/source"},
        "reported": _obj([], {
            "overall_return_period": _NUM_POS,
            "overall_probability": _PROB,
        }, description="The version's headline figures as published. The record "
                       "computes its own from the events."),
        "windows": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/window"}},
    },
    "$defs": {
        "framework": _obj(["country_iso3", "hazard", "version"], {
            "country_iso3": {"type": "string", "pattern": "^[A-Z]{3}$"},
            "hazard": {"type": "string", "pattern": CODE},
            "version": {"type": "string", "pattern": "^[0-9]{4}(-[0-9]{2}(-[0-9]{2})?)?$",
                        "description": "The version's label in the tracker: YYYY[-MM[-DD]]."},
        }),
        "source": _obj(["kind"], {
            "kind": {"enum": ["code", "document"]},
            "repository": {"type": "string", "pattern": "^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$",
                           "description": "owner/name of the repository the code is in."},
            "path": {"type": "string", "pattern": "^[^/].*\\.[A-Za-z0-9]+$",
                     "description": "The script or notebook, from the repository's root. "
                                    "It names a file, with its extension."},
            "commit": {"type": "string", "pattern": "^[0-9a-f]{40}$",
                       "description": "The commit of the code that produced the events: "
                                      "the full hash. A branch name is refused."},
            "document": {"type": "string", "minLength": 1,
                         "description": "kind 'document': the document and the page the "
                                        "backtest was copied from."},
            "variant": {"type": "string", "minLength": 1,
                        "description": "Which analysis this is, where there are several: "
                                       "the one the framework team designated."},
        }, **{
            "if": {"properties": {"kind": {"const": "code"}}},
            "then": {"required": ["repository", "path", "commit"]},
            "else": {"required": ["document"]},
        }),
        "analysis": _obj(["start", "end"], {
            "start": _YEAR,
            "end": _YEAR,
            "gap_years": {"type": "array", "items": _YEAR,
                          "description": "Years inside the span that were not assessed."},
        }, description="The years analysed. A window's are its reference years: what the "
                       "return periods count. A trigger's own, where they differ from "
                       "its window's."),
        "window": _obj(["window_code", "analysis", "chance_unit", "events"], {
            "window_code": {"type": "string", "pattern": CODE,
                            "description": "The window's code in the tracker's registry."},
            "analysis": {"$ref": "#/$defs/analysis"},
            "chance_unit": {"enum": ["year", "event"],
                            "description": "One chance to activate per year or season (a "
                                           "year with no event did not activate), or per "
                                           "event (only the listed events were assessed)."},
            "reported": _obj([], {"return_period": _NUM_POS, "probability": _PROB},
                             description="The window's figures as published. The record "
                                         "computes its own from the events."),
            "events": {"type": "array", "items": {"$ref": "#/$defs/window_event"},
                       "description": "Every event the window was assessed on, met or not, "
                                      "at any date."},
            "triggers": {"type": "array", "items": {"$ref": "#/$defs/trigger"}},
        }),
        "window_event": _obj(["year", "met"], {
            "year": _YEAR,
            "label": {"type": "string", "pattern": LABEL,
                      "description": "The event's name (a storm). Left out or '' for the "
                                     "year or season itself."},
            "sid": {"type": "string", "pattern": "^[0-9]{7}[NS][0-9]{5}$",
                    "description": "A storm's IBTrACS id."},
            "date": {"type": "string", "pattern": DATE},
            "time": {"type": "string", "pattern": TIME,
                     "description": "Where the hour is known: as 2011-07-05T06:00:00+00:00 or "
                                    "2011-07-05T06:00Z, always with Z or a UTC offset."},
            "time_precision": {"enum": ["year", "month", "day", "hour"]},
            "met": {"type": ["boolean", "null"],
                    "description": "The window would have activated. null: it could not be "
                                   "assessed."},
            "value": {"type": "number"},
            "unit": {"type": "string", "minLength": 1},
            "note": {"type": "string", "minLength": 1},
        }),
        "trigger": _obj(["trigger_code", "name", "events"], {
            "trigger_code": {"type": "string", "pattern": CODE},
            "name": {"type": "string", "minLength": 1},
            "basis": {"enum": ["forecast", "observational", "mixed"]},
            "indicator": {"type": "string", "minLength": 1},
            "threshold": {"type": "string", "minLength": 1},
            "lead_time": {"type": "string", "minLength": 1},
            "required": {"type": "boolean",
                         "description": "A window activates when every required trigger is "
                                        "met and, if it has optional ones, at least one of "
                                        "them. Left out: optional."},
            "consecutive": {"type": "integer", "minimum": 1, "maximum": 32767,
                            "description": "Forecasts in a row that must meet the "
                                           "threshold. Left out: 1."},
            "cadence": {"type": "string", "minLength": 1,
                        "description": "How often it is checked: monthly, dekadal, daily …"},
            "analysis": {"$ref": "#/$defs/analysis"},
            "source": {"$ref": "#/$defs/source",
                       "description": "Where this trigger's events came from, when that is "
                                      "not the file's source (an analysis kept elsewhere)."},
            "note": {"type": "string", "minLength": 1},
            "events": {"type": "array", "items": {"$ref": "#/$defs/trigger_event"}},
        }),
        "trigger_event": _obj(["year", "met"], {
            "year": _YEAR,
            "label": {"type": "string", "pattern": LABEL},
            "date": {"type": "string", "pattern": DATE},
            "time": {"type": "string", "pattern": TIME,
                     "description": "Where the hour is known: as 2011-07-05T06:00:00+00:00 or "
                                    "2011-07-05T06:00Z, always with Z or a UTC offset."},
            "met": {"type": "boolean"},
            "value": {"type": "number"},
            "unit": {"type": "string", "minLength": 1},
            "note": {"type": "string", "minLength": 1},
        }),
    },
}

# Where each field goes in the record (aa schema). tests/test_backtest_file.py checks every
# column's name against src/ds_aa_tracking/schema.py (the pull request check runs it), so a
# column added to or dropped from the tables fails there. triggers[].source is where a
# trigger's events came from (the registry, later); aa.window_trigger.source is another
# thing, free text on where the trigger's definition came from.
# D254 renames trigger_event and version_performance_reported later; only this map changes.
FIELDS = {
    "framework.country_iso3": "framework_version.country_iso3",
    "framework.hazard": "framework_version.hazard",
    "framework.version": "framework_version.version",
    "reported.overall_return_period": "version_performance_reported.overall_rp_reported",
    "reported.overall_probability": "version_performance_reported.overall_prob_reported",
    "windows[].window_code": "window.window_code",
    "windows[].analysis.start": "window.analysis_start",
    "windows[].analysis.end": "window.analysis_end",
    "windows[].analysis.gap_years": "window.analysis_gap_years",
    "windows[].chance_unit": "window.chance_unit",
    "windows[].reported.return_period": "window.rp_reported",
    "windows[].reported.probability": "window.prob_reported",
    "windows[].events[].year": "simulated_window_event.event_year",
    "windows[].events[].label": "simulated_window_event.event_label",
    "windows[].events[].sid": "simulated_window_event.sid",
    "windows[].events[].date": "simulated_window_event.event_date",
    "windows[].events[].time": "simulated_window_event.event_time",
    "windows[].events[].time_precision": "simulated_window_event.time_precision",
    "windows[].events[].met": "simulated_window_event.met",
    "windows[].events[].value": "simulated_window_event.value",
    "windows[].events[].unit": "simulated_window_event.unit",
    "windows[].events[].note": "simulated_window_event.source_note",
    "windows[].triggers[].trigger_code": "window_trigger.trigger_code",
    "windows[].triggers[].name": "window_trigger.name",
    "windows[].triggers[].basis": "window_trigger.basis",
    "windows[].triggers[].indicator": "window_trigger.indicator",
    "windows[].triggers[].threshold": "window_trigger.threshold",
    "windows[].triggers[].lead_time": "window_trigger.lead_time",
    "windows[].triggers[].required": "window_trigger.required",
    "windows[].triggers[].consecutive": "window_trigger.consecutive",
    "windows[].triggers[].cadence": "window_trigger.cadence",
    "windows[].triggers[].analysis.start": "window_trigger.analysis_start",
    "windows[].triggers[].analysis.end": "window_trigger.analysis_end",
    "windows[].triggers[].analysis.gap_years": "window_trigger.analysis_gap_years",
    "windows[].triggers[].note": "window_trigger.note",
    "windows[].triggers[].events[].year": "trigger_event.event_year",
    "windows[].triggers[].events[].label": "trigger_event.event_label",
    "windows[].triggers[].events[].date": "trigger_event.event_date",
    "windows[].triggers[].events[].time": "trigger_event.event_time",
    "windows[].triggers[].events[].met": "trigger_event.met",
    "windows[].triggers[].events[].value": "trigger_event.value",
    "windows[].triggers[].events[].unit": "trigger_event.unit",
    "windows[].triggers[].events[].note": "trigger_event.source_note",
}


class BacktestFileError(ValueError):
    """The file breaks a rule; .problems lists every one, each with where it is."""

    def __init__(self, problems):
        super().__init__("\n".join(problems))
        self.problems = problems


# ------------------------------------------------------------------ the shape (JSON Schema)
def _is(value, name):
    if name == "object":
        return isinstance(value, dict)
    if name == "array":
        return isinstance(value, list)
    if name == "string":
        return isinstance(value, str)
    if name == "boolean":
        return isinstance(value, bool)
    if name == "null":
        return value is None
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":                     # NaN and infinity are no JSON numbers
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        return isinstance(value, int) or math.isfinite(value)
    raise ValueError(f"type {name!r} is not one this module reads")


def _matches(pattern, value):
    """As JSON Schema reads a pattern: `$` is the end of the text, where Python's also matches
    before a last line break."""
    if pattern.endswith("$") and not pattern.endswith("\\$"):
        pattern = pattern[:-1] + "\\Z"
    return re.search(pattern, value) is not None


def _shape(value, schema, at, out):
    """Check `value` against the subset of JSON Schema that SCHEMA uses; problems go to `out`."""
    if "$ref" in schema:
        schema = SCHEMA["$defs"][schema["$ref"].rsplit("/", 1)[1]]
    here = at or "the file"
    if "const" in schema and (value != schema["const"]
                              or type(value) is not type(schema["const"])):   # True == 1
        out.append("{}: must be {}".format(here, json.dumps(schema["const"])))
        return
    if "enum" in schema and value not in schema["enum"]:
        out.append("{}: must be one of {}".format(here, ", ".join(map(str, schema["enum"]))))
        return
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is(value, n) for n in names):
            out.append("{}: must be {}".format(here, " or ".join(names)))
            return
    if isinstance(value, str):
        if "pattern" in schema and not _matches(schema["pattern"], value):
            out.append("{}: {!r} does not match {}{}".format(
                here, value, schema["pattern"],
                " ({})".format(schema["description"]) if "description" in schema else ""))
        if len(value) < schema.get("minLength", 0):
            out.append(f"{here}: must not be empty")
    if _is(value, "number"):
        if "minimum" in schema and value < schema["minimum"]:
            out.append("{}: must be {} or more".format(here, schema["minimum"]))
        if "maximum" in schema and value > schema["maximum"]:
            out.append("{}: must be {} or less".format(here, schema["maximum"]))
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            out.append("{}: must be more than {}".format(here, schema["exclusiveMinimum"]))
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            out.append("{}: needs at least {}".format(here, schema["minItems"]))
        for i, item in enumerate(value):
            _shape(item, schema.get("items", {}), "%s[%d]" % (at, i), out)
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                out.append(f"{here}: {name} is missing")
        for name, item in value.items():
            if name in props:
                _shape(item, props[name], f"{at}.{name}" if at else name, out)
            elif schema.get("additionalProperties") is False:
                out.append(f"{here}: {name} is not a field of the format")
        if "if" in schema:
            probe = []
            cond = schema["if"]
            for name, sub in cond.get("properties", {}).items():
                if name in value:
                    _shape(value[name], sub, name, probe)
            branch = schema.get("then" if not probe else "else", {})
            for name in branch.get("required", []):
                if name not in value:
                    out.append("{}: {} is missing (source of kind {})".format(here, name, value.get("kind")))


# ------------------------------------------------------------- what the shape cannot say
def file_name(doc):
    f = doc["framework"]
    return "{}-{}-{}.json".format(f["country_iso3"], f["hazard"], f["version"])


def _span(window):
    """The window's reference years: every year of its span that is not a gap year."""
    a = window["analysis"]
    gaps = set(a.get("gap_years", []))
    return [y for y in range(a["start"], a["end"] + 1) if y not in gaps]


def _counted(window):
    """The years the return periods count: a met event in the reference years (as
    aa.v_window_history.counted does)."""
    span = set(_span(window))
    return sorted({e["year"] for e in window["events"] if e["met"] is True and e["year"] in span})


def _trigger_years(window):
    """Each year the window's triggers, combined by their rule (D253), say: met or not. Only
    for a window whose triggers have events; a trigger with no event in a year was not met
    (as aa.v_trk_simulated_event_check reads it)."""
    triggers = window.get("triggers", [])
    if not any(t["events"] for t in triggers):
        return {}
    years = {e["year"] for t in triggers for e in t["events"]}
    years |= {e["year"] for e in window["events"] if e["met"] is True}
    out = {}
    for y in years:
        met = {t["trigger_code"]: any(e["met"] for e in t["events"] if e["year"] == y)
               for t in triggers}
        required = [met[t["trigger_code"]] for t in triggers if t.get("required", False)]
        optional = [met[t["trigger_code"]] for t in triggers if not t.get("required", False)]
        out[y] = all(required) and (not optional or any(optional))
    return out


def _rules(doc, errors, warnings):
    seen_w = set()
    for i, w in enumerate(doc["windows"]):
        at = "windows[%d] (%s)" % (i, w["window_code"])
        if w["window_code"] in seen_w:
            errors.append(f"{at}: the window is listed twice")
        seen_w.add(w["window_code"])
        a = w["analysis"]
        _analysis(a, at, errors)
        gaps = set(a.get("gap_years", []))
        seen_e = set()
        for j, e in enumerate(w["events"]):
            eat = "%s.events[%d] (%s%s)" % (at, j, e["year"], " " + e["label"] if e.get("label") else "")
            key = (e["year"], e.get("label", ""))
            if key in seen_e:
                errors.append(f"{eat}: the event is listed twice (same year and label)")
            seen_e.add(key)
            if w["chance_unit"] == "event" and not e.get("label"):
                warnings.append(f"{eat}: the window's chance to activate is per event, and "
                                "this event has no name (where the source gives none: "
                                "'unnamed 1', 'unnamed 2' of that year)")
            _dates(e, eat, errors, warnings)
            if e["met"] is True and e["year"] in gaps:
                warnings.append(f"{eat}: met, in a year recorded as not assessed (it is kept, "
                                "and the return periods do not count it)")
        if w["chance_unit"] == "event" and not w["events"]:
            warnings.append(f"{at}: per event, with no event listed")
        seen_t = set()
        for k, t in enumerate(w.get("triggers", [])):
            tat = "%s.triggers[%d] (%s)" % (at, k, t["trigger_code"])
            if t["trigger_code"] in seen_t:
                errors.append(f"{tat}: the trigger is listed twice")
            seen_t.add(t["trigger_code"])
            if "analysis" in t:
                _analysis(t["analysis"], tat, errors)
            if not t["events"]:
                warnings.append(f"{tat}: no event entered for this trigger")
            seen_te = set()
            for j, e in enumerate(t["events"]):
                eat = "%s.events[%d] (%s%s)" % (tat, j, e["year"], " " + e["label"] if e.get("label") else "")
                key = (e["year"], e.get("label", ""))
                if key in seen_te:
                    errors.append(f"{eat}: the event is listed twice (same year and label)")
                seen_te.add(key)
                _dates(e, eat, errors, warnings)
        if a["end"] >= a["start"]:
            by_window = {}
            for e in w["events"]:
                if e["met"] is not None:
                    by_window[e["year"]] = by_window.get(e["year"], False) or e["met"]
            for y, met in sorted(_trigger_years(w).items()):
                if met != by_window.get(y, False):
                    warnings.append(
                        "{}: {}: {}".format(at, y, "the triggers, by their rule, met it; the "
                                        "window's record says not met" if met else
                                        "the window's record says met; its triggers, by their "
                                        "rule, did not"))
    if "variant" not in doc["source"]:
        warnings.append("source: no note on which analysis this is (variant)")


def _analysis(a, at, errors):
    if a["end"] < a["start"]:
        errors.append("{}: the analysis ends ({}) before it starts ({})".format(at, a["end"], a["start"]))
    for y in a.get("gap_years", []):
        if not a["start"] <= y <= a["end"]:
            errors.append("{}: gap year {} is outside the analysis {}-{}".format(at, y, a["start"], a["end"]))


def _dates(e, at, errors, warnings):
    for field in ("date", "time"):           # the shape fixed their form; the day must exist
        if field in e:
            try:
                d = datetime.date.fromisoformat(e[field][:10])
            except ValueError:
                errors.append(f"{at}: {field} {e[field]!r} is no date")
            else:
                if abs(d.year - e["year"]) > 1:
                    errors.append(f"{at}: {field} {e[field]} is more than a year from the "
                                  "event's year")
    if "value" in e and "unit" not in e:
        warnings.append(f"{at}: a value with no unit")


def check(doc, name=None):
    """(errors, warnings) for a backtest file's content; `name` is its file name, when it has one."""
    errors, warnings = [], []
    _shape(doc, SCHEMA, "", errors)
    if errors:
        return errors, warnings        # the rules below read a file of the right shape
    _rules(doc, errors, warnings)
    if name is not None and os.path.basename(name) != file_name(doc):
        errors.append(f"the file must be named {file_name(doc)} (it is {os.path.basename(name)})")
    if not errors:
        for line in summary(doc)["lines"]:
            if line.startswith("!"):
                warnings.append(line[2:])
    return errors, warnings


def _rp(n_years, n_met):
    """Return period (Weibull plotting position) and yearly probability, as the views compute them."""
    def rounded(top, bottom, places):       # halves round up, as Postgres numeric does
        scale = 10 ** places                # whole numbers only: no rounding setting applies
        return ((2 * top * scale + bottom) // (2 * bottom)) / scale

    return (rounded(n_years + 1, n_met, 2) if n_met else None,
            rounded(n_met, n_years, 3) if n_years else None)


def summary(doc):
    """What the record's views will compute from this file: per window and for the version,
    the reference years, the years counted, the return period. The version's figure is the
    record's only if the file lists every window of the version. Lines starting '! ' are a
    reported figure more than a tenth from the computed one."""
    lines, windows, covered, counted_all = [], [], set(), set()
    for w in doc["windows"]:
        span, counted = _span(w), _counted(w)
        rp, prob = _rp(len(span), len(counted))
        windows.append({"window_code": w["window_code"], "analysis_years": len(span),
                        "counted_years": counted, "return_period": rp, "probability": prob})
        covered |= set(span)
        counted_all |= set(counted)
        lines.append("%s: %d reference years, %d counted (%s), return period %s"
                     % (w["window_code"], len(span), len(counted),
                        ", ".join(map(str, counted)) or "none", rp if rp is not None else "none"))
        told = w.get("reported", {}).get("return_period")
        if told is not None and rp is not None and abs(rp - told) > 0.1 * told:
            lines.append("! {}: return period {} from the events, {} reported".format(w["window_code"], rp, told))
    rp, prob = _rp(len(covered), len(counted_all))
    lines.append("version: %d reference years, %d with an activation, overall return period %s"
                 % (len(covered), len(counted_all), rp if rp is not None else "none"))
    told = doc.get("reported", {}).get("overall_return_period")
    if told is not None and rp is not None and abs(rp - told) > 0.1 * told:
        lines.append(f"! version: overall return period {rp} from the events, {told} reported")
    return {"windows": windows, "analysis_years": len(covered),
            "counted_years": sorted(counted_all), "overall_return_period": rp,
            "overall_probability": prob, "lines": lines}


# --------------------------------------------------------------------- writing the file
def add_events(doc, rows):
    """Put flat rows, one per tested event, into the file's windows and triggers.

    Each row is a dict with window_code, year and met, optionally trigger_code (the row is
    then that trigger's; without it, the window's own) and any other field of an event
    (label, date, time, value, unit, note; sid and time_precision for a window's). A value
    of None or NaN (a missing value in a data frame) is left out, except met on a window's
    event, where None is "not assessed"."""
    windows = {w["window_code"]: w for w in doc["windows"]}
    for n, row in enumerate(rows):
        row = {k: None if k != "met" and isinstance(v, float) and math.isnan(v) else v
               for k, v in row.items()}          # a missing `met` is refused, never guessed
        name = row.pop("window_code", None)
        if name not in windows:
            raise BacktestFileError(["row %d: no window %r in the file" % (n, name)])
        window = windows[name]
        code = row.pop("trigger_code", None)
        if code is None:
            target = window["events"]
        else:
            found = [t for t in window.get("triggers", []) if t["trigger_code"] == code]
            if not found:
                raise BacktestFileError(["row %d: window %s has no trigger %r"
                                         % (n, window["window_code"], code)])
            target = found[0]["events"]
        target.append({k: v for k, v in row.items()
                       if v is not None or (k == "met" and code is None)})
    return doc


def _ordered(value, schema):
    """The file's fields in the format's order, events by year and label: a stable file, so a
    re-run that changes nothing changes no line."""
    if "$ref" in schema:
        schema = SCHEMA["$defs"][schema["$ref"].rsplit("/", 1)[1]]
    if isinstance(value, dict):
        return {k: _ordered(value[k], p) for k, p in schema["properties"].items() if k in value}
    if isinstance(value, list):
        items = [_ordered(v, schema.get("items", {})) for v in value]
        if items and isinstance(items[0], dict) and "year" in items[0]:
            items.sort(key=lambda e: (e["year"], e.get("label", "")))
        elif items and not isinstance(items[0], dict):
            items.sort()
        return items
    return value


def write(doc, folder="backtest"):
    """Check the file and write it as <folder>/<ISO3>-<hazard>-<version>.json. Refuses
    (BacktestFileError, nothing written) if it breaks a rule; returns (path, warnings)."""
    errors, warnings = check(doc)
    if errors:
        raise BacktestFileError(errors)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, file_name(doc))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(_ordered(doc, SCHEMA), f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write("\n")
    return path, warnings


def source_from_git(script, variant=None, repository=None, folder="backtest"):
    """The file's `source` for a backtest produced by `script`: its repository, its path and
    the commit of the code. Refuses when a tracked file of the repository has changes that
    are not committed, since the file would then name a commit that does not hold the code
    that made it. A file that git does not track is not seen. The backtest files in `folder`
    (named <ISO3>-….json) are left out of both: the commit is the last one that changed
    anything else, so writing the file again after committing it changes no line. Give
    `folder` the folder `write` is given, as a path from the repository's root or its last
    part.

    The repository is read from a github.com `origin`; give `repository="owner/name"` for
    any other, or when origin is a personal fork."""
    script = os.path.abspath(script)
    here = os.path.dirname(script)
    # everything but the backtest files themselves: a .json the analysis reads is code
    code = (".", f":(exclude,glob)**/{folder}/[A-Z][A-Z][A-Z]-*.json")

    def git(*args, at=None):
        return subprocess.run(("git", "-C", at or here) + args, check=True, capture_output=True,
                              text=True).stdout.strip()

    try:
        root = git("rev-parse", "--show-toplevel")
        path = git("ls-files", "--full-name", "--error-unmatch", script)
        dirty = git("status", "--porcelain", "--untracked-files=no", "--", *code, at=root)
        commit = git("log", "-1", "--format=%H", "--", *code, at=root)
        if not commit or subprocess.run(("git", "-C", root, "diff", "--quiet", commit, "HEAD",
                                         "--") + code).returncode:
            commit = git("rev-parse", "HEAD")
        remote = repository or git("remote", "get-url", "origin")
    except (subprocess.CalledProcessError, OSError) as e:
        raise BacktestFileError(["{} is not a committed file of a git repository with an "
                                 "origin ({})".format(script, getattr(e, "stderr", "") or e)])
    if dirty:
        raise BacktestFileError(["the repository has changes that are not committed: commit "
                                 "them, then write the file\n" + dirty])
    if not _matches(SCHEMA["$defs"]["source"]["properties"]["path"]["pattern"], path):
        raise BacktestFileError([f"{path} does not name a file with an extension"])
    m = re.search(r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)$" if repository else
                  r"(?:^|[/@])github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(\.git)?/?$",
                  str(remote))
    if not m:
        raise BacktestFileError([f"{remote!r} does not name a github.com owner/repository: "
                                 'give repository="owner/name"'])
    source = {"kind": "code", "repository": m.group(1), "path": path, "commit": commit}
    if variant:
        source["variant"] = variant
    return source


# ------------------------------------------------------------------------------- command
def _load(path):
    def no_repeat(pairs):
        keys = [k for k, _ in pairs]
        twice = sorted({k for k in keys if keys.count(k) > 1})
        if twice:
            raise BacktestFileError(["a field is given twice: {}".format(", ".join(twice))])
        return dict(pairs)

    def no_constant(name):
        raise BacktestFileError([f"{name} is not a JSON number"])

    with open(path, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=no_repeat, parse_constant=no_constant)


def main(argv):
    if len(argv) == 1 and argv[0] == "schema":
        print(json.dumps(SCHEMA, indent=2, ensure_ascii=False))
        return 0
    if len(argv) < 2 or argv[0] != "validate":
        print(__doc__.split("Usage:")[1].split("\n\n")[0].rstrip(), file=sys.stderr)
        return 2
    bad = 0
    for path in argv[1:]:
        try:
            doc = _load(path)
            errors, warnings = check(doc, path)
        except (OSError, ValueError) as e:      # unreadable, not JSON, a field given twice
            errors, warnings, doc = [str(e)], [], None
        print("{}: {}".format(path, "REFUSED" if errors else "ok"))
        for p in errors:
            print("  refused: " + p)
        for p in warnings:
            print("  to check: " + p)
        if not errors:
            for line in summary(doc)["lines"]:
                if not line.startswith("!"):
                    print("  " + line)
        bad += bool(errors)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
