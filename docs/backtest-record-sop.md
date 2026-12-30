# Backtest record: from an analysis repository into the tracker

**Status: proposed (D277).** This page and the file format depend on the window event record
(D252 to D254). Do not merge this change before that one is merged and its one-off fill has
run on the database.

This page says how a framework version's backtest is produced, checked, kept and written to
the tracker's record. It puts into this repository a proposal the team discussed in November
2026, and updates it for the event record. The last section lists where it differs from that
proposal.

## What this covers

A **backtest** is the simulated record of a framework version: what its triggers would have
done on past data. A **real activation** is something that happened. The two are kept apart
(D51, D254):

| | Simulated | Real |
|---|---|---|
| What it is | What a trigger would have done, from the data, at any date | An activation that happened |
| Tables | `simulated_window_event`, `trigger_event` | `window_activation` |
| Who writes it | The analyst, through the file on this page | The tracker's editor, from the allocation records |

This page covers the simulated side only. A backtest file never holds a real activation.

## The steps

| # | Step | Who | Built? |
|---|---|---|---|
| 1 | Produce the file from the analysis, one per framework version | The analyst | Yes, in this change |
| 2 | Check the file | The analyst, with the command below | Yes, in this change |
| 3 | Commit the file in the analysis repository, beside the code | The analyst | Nothing to build |
| 4 | Write the file to the record, on an explicit request | The analyst, through the record skill | No |
| 5 | Record where the backtest came from (repository, branch, file, commit) | Done by step 4 | No |
| 6 | Flag any difference between the committed file and the record, every night | The nightly job | No |
| 7 | At endorsement, write the final file and seal the record | The framework's owner | No |

### 1. Produce the file

One file per framework version, in the repository that holds the analysis:

    backtest/<ISO3>-<hazard>-<version>.json

for example `backtest/ZZZ-drought-2026-01-15.json`. The version is the label the tracker
gives it. The window codes are the ones in the tracker's registry, so the version and its
windows are registered in the tracker first.

When to write it:

- **While exploring** (many indicators, many thresholds), nothing is written. Exploration
  stays in the analysis repository.
- **Once a candidate is registered as a version in development**, the file is written. It
  can be rewritten freely while the version is in development. Git history on that one file
  is the trail.
- **When the tracker gives the version a new label** (a version in development carries the
  date it was reported, and takes its endorsement date once that is known), the file is
  renamed with `git mv` and its `framework.version` changed in the same commit, so the
  history follows the file.
- **At endorsement**, the final file is written from the endorsed document's table (step 7).
- **After endorsement**, a changed analysis is a new version with a new file.

The file lists every window of the version. The version's overall return period is worked
out across all of them, so a file with a window left out prints a different figure from the
record's.

In Python, the analyst maps the analysis output into rows and calls one function:

```python
from backtest_file import add_events, source_from_git, write

doc = {
    "schema_version": 1,
    "framework": {"country_iso3": "ZZZ", "hazard": "drought", "version": "2026-01-15"},
    "source": source_from_git(__file__, variant="Forecast below the 1-in-4 level, twice in a row"),
    "windows": [{
        "window_code": "action",
        "analysis": {"start": 2014, "end": 2024, "gap_years": [2017]},
        "chance_unit": "year",
        "events": [],
        "triggers": [{"trigger_code": "forecast", "name": "Seasonal forecast, July issue",
                      "consecutive": 2, "cadence": "monthly", "events": []}],
    }],
}
add_events(doc, rows)     # one row per tested event: window_code, year, met, [trigger_code], ...
path, to_check = write(doc, "backtest")   # checks it, then writes backtest/ZZZ-drought-2026-01-15.json
print("\n".join(to_check))                # what a person has to judge (step 2): read it
```

`scripts/backtest_file.py` is one file with no dependency beyond Python 3.9. An analysis
repository can copy it or import it from a checkout of this one. A missing value in a data
frame (NaN) is left out by `add_events`.

`source_from_git` fills in the repository, the script's path and the commit of the code:

- It refuses when the repository has tracked changes that are not committed, in the script
  or in anything beside it, since the file would then name a commit that does not hold the
  code that made it.
- The commit is the last one that changed anything other than the backtest files, so
  committing the file and writing it again changes no line. Give it the same `folder` as
  `write` when that is not `backtest`.
- A file that git does not track is not seen, so new helper code is added to git first.
- The repository is read from a github.com `origin`. Give `repository="owner/name"` for any
  other host, or when `origin` is a personal fork.

In R, or anywhere else, write the JSON directly. `reference/backtest_file/schema-v1.json`
checks its shape with a validator that reads JSON Schema draft 2020-12. An older one reads
the schema without complaint and skips some of its rules. In R, the `jsonvalidate` package's
default engine is an older one, and its other engine has not been tried on this schema. The
schema also cannot state every rule (something listed twice, a day that does not exist, a
gap year outside the analysis). So the check that counts is the command in step 2, which
needs only Python. The schema file is printed
from the Python module, and the pull request check fails if the two differ.

Whole numbers are written with no decimal point: `2015.0` is refused.

A backtest copied from a framework document, with no code behind it, uses
`"source": {"kind": "document", "document": "<the document and page>"}`.

### 2. Check the file

    python scripts/backtest_file.py validate backtest/ZZZ-drought-2026-01-15.json

The check does three things.

**It refuses a file that breaks a rule.** Nothing is written, and each message says where
the problem is.

- A missing field, an unknown field or a wrong type. A number that is not finite (NaN).
- A file not named `<ISO3>-<hazard>-<version>.json`.
- A source with no repository, file and full commit hash (code), or no document reference
  (document). A branch name is refused, and so is a path with no file extension.
- A window, a trigger or an event (year and label) listed twice. A label with a space or
  tab at either end, or a line break in it.
- An analysis that ends before it starts, or a gap year outside it.
- A date or a time whose day does not exist, or that is more than a year from the event's
  year.
- A time written any other way than `2011-07-05T06:00:00+00:00` or `2011-07-05T06:00Z`:
  seconds are optional, and `Z` or a UTC offset is always there. Every Python version and R
  then read a file the same way.

**It reports what a person has to judge.** These do not stop the file.

- A year where the window's record and its triggers, combined by their rule, disagree. The
  comparison is by year, as in the record's own check.
- A reported return period more than a tenth from the one the events give.
- A met event in a year recorded as not assessed.
- A window whose chance to activate is per event, with an event that has no name, or with
  no event listed. The record can hold such rows, so the file can carry them. Where the
  source names no event, the events of a year are entered as `unnamed 1`, `unnamed 2`
  (D214).
- A value with no unit, a trigger with no events, no note on which analysis this is (asked
  for in every file).

**It prints what the record will compute**: for each window and for the version, the
reference years, the years counted and the return period. This is the arithmetic of the
record's own views (`v_simulated_window_performance`, `v_simulated_framework_performance`),
rounded the same way.

What no check can see stays with review at endorsement, for example whether an analysis that
starts in 2010 should have started in 1990.

### 3. Commit the file

The file is committed in the analysis repository with the code that produced it. Every
backtest file goes there, whether its framework document is public or not. A backtest is not
sensitive: an endorsed version's is public, and a development version's is stored the same
way and left off the open site. One exception: Myanmar's framework document is confidential,
so its backtest file is produced from the public repository's code and never copied from the
document.

### 4. Write the file to the record (not built)

The record is written only on an explicit request, by the record skill
(`record-simulated-activations`, in the team's knowledge base). It looks the version up in
the tracker's registry, checks the file, shows the version and the return periods the record
will compute, and writes on a yes. A development version is rewritten freely. An endorsed one
needs its version named. A sealed one needs an erratum.

This needs a write path the tracker does not have yet (the sealing change brings it). Until
then a backtest reaches the record as it does today, through an entries file applied by the
nightly job (D252), and the committed file is the copy to check it against.

### 5. Record where it came from (not built)

`aa.framework_version` gets four columns: the repository, the branch to watch, the file's
path, and the commit the rows were written from. That makes it the registry of every
framework's backtest. A trigger whose analysis lives elsewhere gets its own entry on
`aa.window_trigger`, from the trigger's own `source` in the file (a framework can mix a
forecast trigger from one repository and an observational one from another). Links to
private repositories stay off the open site.

### 6. Flag differences every night (not built)

The nightly job compares each registered file on its branch with the commit last written. It
only flags a difference, for a version of any status, in the tracker's check list. It never
writes the record and never runs an analysis repository's code. It also flags a version in
development with no committed file.

Before this goes on, the backtests entered through entries files need a one-off export to
files in their repositories. Without it the check flags all of them.

### 7. Endorsement (not built)

At endorsement the owner writes the final file from the endorsed document's table, the
write names the version, and the record is sealed in the same request. A version with no
file is not sealed.

## The file

Two made-up examples are in `reference/backtest_file/examples/`: a drought window with two
triggers, counted by year, and two storm windows copied from a document, counted by event.

| Field | Meaning | Column in the record |
|---|---|---|
| `schema_version` | The format's version: 1 | |
| `framework.country_iso3`, `.hazard`, `.version` | The version, as the tracker labels it | key of every row |
| `source.kind` | `code` or `document` | |
| `source.repository`, `.path`, `.commit` | The code that produced the events, for `code` | the registry (step 5) |
| `source.document` | The document and page, for `document` | |
| `source.variant` | Which analysis this is, where there are several | |
| `reported.overall_return_period`, `.overall_probability` | The version's figures as published | `version_performance_reported` |
| `windows[].window_code` | The window's code in the registry | `window.window_code` |
| `windows[].analysis.start`, `.end`, `.gap_years` | The reference years, and the years inside them that were not assessed | `window.analysis_start`, `analysis_end`, `analysis_gap_years` |
| `windows[].chance_unit` | `year`: a year with no event did not activate. `event`: only the listed events were assessed | `window.chance_unit` |
| `windows[].reported.return_period`, `.probability` | The window's figures as published | `window.rp_reported`, `prob_reported` |
| `windows[].events[]` | Every event the window was assessed on, at any date | `simulated_window_event` |
| `…events[].year`, `.label`, `.sid` | The year, the event's name (a storm), its IBTrACS id | `event_year`, `event_label`, `sid` |
| `…events[].date`, `.time`, `.time_precision` | When, as precisely as known | `event_date`, `event_time`, `time_precision` |
| `…events[].met` | `true`, `false`, or `null` for not assessed | `met` |
| `…events[].value`, `.unit`, `.note` | The indicator's value for the event | `value`, `unit`, `source_note` |
| `windows[].triggers[]` | The window's triggers, where it has more than one or their events are known | `window_trigger` |
| `…triggers[].trigger_code`, `.name`, `.basis`, `.indicator`, `.threshold`, `.lead_time`, `.note` | The trigger as the document states it | same names |
| `…triggers[].required`, `.consecutive`, `.cadence` | How the triggers combine and how often they are checked (D253) | same names |
| `…triggers[].analysis` | The trigger's own analysis years, where they differ | `analysis_start`, `analysis_end`, `analysis_gap_years` |
| `…triggers[].source` | Where this trigger's events came from, when not the file's source | the registry (step 5) |
| `…triggers[].events[]` | Every event the trigger was tested on: `year`, `label`, `date`, `time`, `met`, `value`, `unit`, `note` | `trigger_event` |

Points that follow from the event record:

- **The window's own record is in the file.** Whether the window would have activated
  (`met`) is entered for each event. It is never worked out from the triggers (D252). The
  triggers' events sit below it as detail, where known.
- **The file holds no list of simulated years.** The record works them out from the events:
  a met event in the reference years counts, by year. A storm window with two met storms in
  one year counts that year once.
- **Events at any date are kept**: before the reference years, in them, between them and
  the version taking effect, or after it (D254). Only the reference years are counted.
- **The field names are the file's own.** `FIELDS` in `scripts/backtest_file.py` maps each
  to its column, and a test checks every column against the schema. The tables renamed later
  (D254: `trigger_event` to `simulated_trigger_event`, `version_performance_reported` to
  `simulated_reported`) change that map and no committed file.
- **A new format version** is a new `schema_version` and a new schema file. Version 1 files
  stay valid for as long as the record reads them. Version 1 has no field for anything
  outside this table, so a new field of any kind is a new version, and a copy of the checker
  made before it refuses the newer files.

## Open for the owner

Two points decide what the loader does, and are cheaper to settle before files exist.

1. **Who owns the fields the registry also holds.** The file states each trigger's name,
   indicator, threshold and rule, each window's reference years and unit, and the reported
   figures. The tracker's editor also enters these from the framework document. Either the
   file overwrites the registry's values, or the loader refuses a file that differs from
   them. If the registry stays the owner, `triggers[].name` need not be required.
2. **Windows with no reference years.** The file requires `analysis` on every window,
   because the return period divides by it. The record allows a window with events and no
   reference years, and a few exist. Those cannot be exported to a file until their
   reference years are entered.

## What this change builds, and what comes after

Built here:

- this page;
- the format: `reference/backtest_file/schema-v1.json`;
- the check and the function that writes the file: `scripts/backtest_file.py`;
- two made-up example files and the tests (`python -m unittest discover tests`), which the
  pull request check now runs.

Not built, in the order they depend on each other:

1. The window event record merged and filled (D252 to D254). Everything here waits for it.
2. A loader that turns a checked file into the record's rows. It needs the registry (a
   window's code to its row), so it comes with the write path.
3. Sealing reworked onto the current tables, with the write path (`GET /versions`,
   `POST /entries`). The earlier sealing change predates the trigger tables and the event
   record, so it is a rebuild.
4. The record skill changed to read the committed file and refuse one that fails the check.
5. The four registry columns, the one-off export of existing backtests to files, then the
   nightly check.
6. The admin page and the entries files closed for the backtest tables, once step 4 works,
   so the skill is the only writer.
7. A trial on two existing repositories, one counted by year and one by event, before every
   repository is asked to adopt it.

## Differences from the November proposal

The proposal was last revised on 17 November 2026, before the event record (D252 to D254).
Each line below is a change for the owner to confirm.

| # | The proposal said | This page says | Why |
|---|---|---|---|
| 1 | The file carries each trigger's events | The file carries the window's own record, with the triggers' events below it where known | D252: the window's record is kept, and `met` is entered |
| 2 | The exporter computes the simulated years and writes them in the file (D214) | The file holds no years; the record works them out | The yearly table is now regenerated from the event record every night |
| 3 | A file whose years do not match its events is refused | A disagreement between the window's record and its triggers is reported for a person to judge | D252, D253: the triggers' rule is descriptive |
| 4 | Triggers with their indicator and threshold | Also how they combine, how many forecasts in a row, how often they are checked, the unit of a chance to activate, and a storm's IBTrACS id | D252, D253 |
| 5 | Events of the analysis years | Events at any date; only the reference years are counted | D254 |
| 6 | The file is in the entries format, which names tables | The file has its own field names, mapped to columns in this repository | The tables are renamed later (D254); files should not change with them |
| 7 | Backtests copied from a non-public document go to the private store (the owner's change to this was recorded as pending) | Every file goes in the analysis repository | The owner's ruling of 17 November 2026: a backtest is not sensitive |
| 8 | Open question: where the format lives | In this repository, next to the tables it mirrors | The tracker owns the record |
| 9 | Open question: a shared exporter or a copy per repository | One file with no dependency, copied or imported; every backtest file records its format version; R users write the JSON and use the schema | A copy can go stale, so the format version in each file is what the record checks |
| 10 | Trial on two named development versions | No version named yet | One of the two was not on the database when checked on 17 November; to re-check before choosing |
| 11 | One source for the file, and a separate entry for a trigger analysed elsewhere | The same, with the trigger's own `source` carried in the file | So the file is complete without the registry |
