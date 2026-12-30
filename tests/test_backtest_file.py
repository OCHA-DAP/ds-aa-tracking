"""The backtest file's format and checks (scripts/backtest_file.py).

    python -m unittest discover tests

Made-up data only (country ZZZ): no framework's backtest is in this repository.
"""

import copy
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import backtest_file as bf

EXAMPLES = os.path.join(ROOT, "reference", "backtest_file", "examples")


def example(name):
    with open(os.path.join(EXAMPLES, name), encoding="utf-8") as f:
        return json.load(f)


class Examples(unittest.TestCase):
    def test_examples_pass_with_nothing_to_check(self):
        names = sorted(os.listdir(EXAMPLES))
        self.assertEqual(names, ["ZZZ-drought-2026-01-15.json", "ZZZ-storm-2026-01-15.json"])
        for name in names:
            errors, warnings = bf.check(example(name), name)
            self.assertEqual((errors, warnings), ([], []), name)

    def test_published_schema_is_the_module_s(self):
        with open(os.path.join(ROOT, "reference", "backtest_file", "schema-v1.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), bf.SCHEMA)

    def test_command(self):
        run = subprocess.run(
            [sys.executable, os.path.join(ROOT, "scripts", "backtest_file.py"), "validate",
             os.path.join(EXAMPLES, "ZZZ-storm-2026-01-15.json")], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("readiness: 24 reference years, 4 counted (2004, 2008, 2016, 2021), return period 6.25",
                      run.stdout)


class Numbers(unittest.TestCase):
    """The same arithmetic as aa.v_simulated_window_performance and
    aa.v_simulated_framework_performance: met events of the reference years, by year."""

    def test_drought(self):
        s = bf.summary(example("ZZZ-drought-2026-01-15.json"))
        w = s["windows"][0]
        self.assertEqual(w["analysis_years"], 10)            # 2014-2024 less the gap year 2017
        self.assertEqual(w["counted_years"], [2015, 2019, 2022])   # 2011 is before the span
        self.assertEqual(w["return_period"], 3.67)           # (10 + 1) / 3
        self.assertEqual(w["probability"], 0.3)
        self.assertEqual(s["overall_return_period"], 3.67)

    def test_storm_counts_years_not_storms(self):
        s = bf.summary(example("ZZZ-storm-2026-01-15.json"))
        self.assertEqual(s["windows"][0]["counted_years"], [2004, 2008, 2016, 2021])
        self.assertEqual(s["windows"][1]["counted_years"], [2004, 2008, 2016])
        self.assertEqual(s["windows"][1]["return_period"], 8.33)
        self.assertEqual(s["counted_years"], [2004, 2008, 2016, 2021])   # any window, once a year
        self.assertEqual(s["overall_return_period"], 6.25)

    def test_halves_round_up_as_in_the_views(self):
        self.assertEqual(bf._rp(20, 8), (2.63, 0.4))             # 21 / 8 = 2.625
        self.assertEqual(bf._rp(16, 1), (17.0, 0.063))           # 1 / 16 = 0.0625
        self.assertEqual(bf._rp(10, 0), (None, 0.0))
        import decimal                                           # an analysis script's setting
        with decimal.localcontext() as ctx:
            ctx.prec = 3
            self.assertEqual(bf._rp(20, 8), (2.63, 0.4))
            self.assertEqual(bf._rp(16, 1), (17.0, 0.063))
        for n in range(1, 60):                                   # against exact fractions
            for k in range(1, n + 1):
                from fractions import Fraction
                want = Fraction(n + 1, k) * 100
                self.assertEqual(bf._rp(n, k)[0], (want.numerator * 2 + want.denominator)
                                 // (2 * want.denominator) / 100, (n, k))

    def test_windows_with_different_spans(self):
        doc = example("ZZZ-storm-2026-01-15.json")
        doc["windows"][1]["analysis"] = {"start": 2010, "end": 2027, "gap_years": [2026]}
        s = bf.summary(doc)
        self.assertEqual(s["windows"][1]["analysis_years"], 17)
        self.assertEqual(s["windows"][1]["counted_years"], [2016])
        self.assertEqual(s["analysis_years"], 27)       # 2000-2027, less 2026 that no window covers
        self.assertEqual(s["counted_years"], [2004, 2008, 2016, 2021])
        self.assertEqual(s["overall_return_period"], 7.0)

    def test_gap_year_is_not_counted(self):
        doc = example("ZZZ-drought-2026-01-15.json")
        doc["windows"][0]["events"].append({"year": 2017, "met": True})
        errors, warnings = bf.check(doc)
        self.assertEqual(errors, [])
        self.assertTrue(any("recorded as not assessed" in w for w in warnings), warnings)
        self.assertEqual(bf.summary(doc)["windows"][0]["counted_years"], [2015, 2019, 2022])


class Refused(unittest.TestCase):
    def refused(self, change, expect, name=None, base="ZZZ-drought-2026-01-15.json"):
        doc = example(base)
        change(doc)
        errors, _ = bf.check(doc, name)
        self.assertTrue(any(expect in e for e in errors), f"{expect!r} not in {errors!r}")

    def test_shape(self):
        w = lambda d: d["windows"][0]
        self.refused(lambda d: d.pop("source"), "source is missing")
        self.refused(lambda d: d.update(schema_version=2), "schema_version: must be 1")
        self.refused(lambda d: d.update(schema_version=True), "schema_version: must be 1")
        self.refused(lambda d: w(d)["triggers"][0].update(trigger_code="forecast\n"), "does not match")
        self.refused(lambda d: w(d)["triggers"][0].update(consecutive=100000), "must be 32767 or less")
        for label in ("Alba ", " Alba", "Alba\t", "Al\nba", "Al\rba", "\n"):
            self.refused(lambda d: w(d)["events"][0].update(label=label), "does not match")
        self.refused(lambda d: w(d)["events"][1].update(time="2015-07-01T06:00:00+15:00"), "does not match")
        self.refused(lambda d: w(d)["events"][1].update(value=math.nan, unit="mm"), "must be number")
        self.refused(lambda d: w(d)["events"][1].update(value=math.inf, unit="mm"), "must be number")
        self.refused(lambda d: w(d)["events"][1].update(year=10 ** 400), "must be 2200 or less")
        self.refused(lambda d: w(d)["reported"].update(return_period=math.nan), "must be number")
        self.refused(lambda d: w(d)["triggers"][0].update(source={"kind": "code"}),
                     "repository is missing (source of kind code)")
        self.refused(lambda d: d.update(simulated_years=[2015]), "is not a field of the format")
        self.refused(lambda d: d["framework"].update(version="v2"), "does not match")
        self.refused(lambda d: d["framework"].update(country_iso3="zzz"), "does not match")
        self.refused(lambda d: w(d).update(window_code="Action 1"), "does not match")
        self.refused(lambda d: w(d).pop("analysis"), "analysis is missing")
        self.refused(lambda d: w(d).update(chance_unit="season"), "must be one of year, event")
        self.refused(lambda d: w(d)["events"][0].pop("met"), "met is missing")
        self.refused(lambda d: w(d)["events"][0].update(met="yes"), "must be boolean or null")
        self.refused(lambda d: w(d)["events"][0].update(year="2011"), "must be integer")
        self.refused(lambda d: w(d)["events"][0].update(year=True), "must be integer")
        self.refused(lambda d: w(d)["triggers"][0]["events"][0].update(met=None), "must be boolean")
        self.refused(lambda d: w(d)["triggers"][0].update(consecutive=0), "must be 1 or more")
        self.refused(lambda d: w(d)["triggers"][0].pop("name"), "name is missing")
        self.refused(lambda d: d.update(windows=[]), "needs at least 1")
        self.refused(lambda d: d["reported"].update(overall_probability=30), "must be 1 or less")

    def test_source(self):
        s = lambda d: d["source"]
        self.refused(lambda d: s(d).pop("commit"), "commit is missing (source of kind code)")
        self.refused(lambda d: s(d).update(commit="main"), "does not match")
        self.refused(lambda d: s(d).update(commit="0123abc"), "does not match")
        self.refused(lambda d: s(d).update(path="analysis/"), "does not match")
        self.refused(lambda d: s(d).update(path="analysis"), "does not match")
        self.refused(lambda d: s(d).update(repository="ds-aa-zzz-drought"), "does not match")
        self.refused(lambda d: s(d).update(kind="document"), "document is missing (source of kind document)")
        self.refused(lambda d: s(d).update(kind="excel"), "must be one of code, document")

    def test_rules(self):
        w = lambda d: d["windows"][0]
        self.refused(lambda d: d["windows"].append(copy.deepcopy(w(d))), "the window is listed twice")
        self.refused(lambda d: w(d)["events"].append({"year": 2015, "met": False}),
                     "the event is listed twice")
        self.refused(lambda d: w(d)["triggers"].append(copy.deepcopy(w(d)["triggers"][0])),
                     "the trigger is listed twice")
        self.refused(lambda d: w(d)["triggers"][0]["events"].append({"year": 2015, "met": False}),
                     "the event is listed twice")
        self.refused(lambda d: w(d)["analysis"].update(start=2030), "before it starts")
        self.refused(lambda d: w(d)["analysis"].update(gap_years=[2001]), "gap year 2001 is outside")
        self.refused(lambda d: w(d)["triggers"][0]["analysis"].update(gap_years=[2001]), "gap year 2001 is outside")
        self.refused(lambda d: w(d)["triggers"][0]["analysis"].update(end=1990), "before it starts")
        self.refused(lambda d: w(d)["triggers"][0]["events"][0].update(time="2011-07-01 06:00"), "does not match")
        self.refused(lambda d: w(d)["events"][1].update(date="2015-02-30"), "is no date")
        self.refused(lambda d: w(d)["events"][1].update(date="2019-07-01"), "more than a year from")
        self.refused(lambda d: w(d)["events"][1].update(time="2015-02-30T06:00:00Z"), "is no date")
        self.refused(lambda d: w(d)["events"][1].update(time="1999-07-01T06:00:00Z"), "more than a year from")

    def test_one_written_form_for_a_time(self):
        # the forms a newer Python reads and an older one does not are all refused
        for bad in ("2015-07-01T06:00:00", "noon", "2015-07-01T06:00:00.5+00:00",
                    "2015-07-01T06:00:00+0000", "20150701T060000+00:00", "2015-W27-2T06:00+00:00",
                    "2015-07-01T24:00:00+00:00", "2015-07-01T06:00:00+00:00\n"):
            self.refused(lambda d: d["windows"][0]["events"][1].update(time=bad), "does not match")
        for good in ("2015-07-01T06:00:00+00:00", "2015-07-01T06:00Z", "2015-07-01T06:00:00-05:30"):
            doc = example("ZZZ-drought-2026-01-15.json")
            doc["windows"][0]["events"][1]["time"] = good
            self.assertEqual(bf.check(doc)[0], [], good)

    def test_name(self):
        self.refused(lambda d: None, "the file must be named ZZZ-drought-2026-01-15.json",
                     name="backtest/drought.json")

    def test_a_season_labelled_by_either_year_is_accepted(self):
        doc = example("ZZZ-drought-2026-01-15.json")
        doc["windows"][0]["events"][1]["date"] = "2016-01-20"    # the 2015 season, ending in 2016
        self.assertEqual(bf.check(doc)[0], [])


class ToCheck(unittest.TestCase):
    """Reported, never refused: `met` is entered (D252), the triggers' rule is descriptive (D253)."""

    def warned(self, change, expect, base="ZZZ-drought-2026-01-15.json"):
        doc = example(base)
        change(doc)
        errors, warnings = bf.check(doc)
        self.assertEqual(errors, [])
        self.assertTrue(any(expect in w for w in warnings), f"{expect!r} not in {warnings!r}")

    def test_window_and_triggers_disagree(self):
        t = lambda d: d["windows"][0]["triggers"]
        # any (both optional): the observational trigger alone met 2019, and the window says met
        self.warned(lambda d: [e.update(met=False) for e in t(d)[1]["events"] if e["year"] == 2019],
                    "2019: the window's record says met; its triggers, by their rule, did not")
        # all (both required): 2015 had only the forecast
        self.warned(lambda d: [x.update(required=True) for x in t(d)],
                    "2015: the window's record says met; its triggers, by their rule, did not")
        # one required, one optional: 2019 had the optional one only
        self.warned(lambda d: t(d)[0].update(required=True),
                    "2019: the window's record says met; its triggers, by their rule, did not")
        self.warned(lambda d: [e.update(met=True) for e in t(d)[0]["events"] if e["year"] == 2020],
                    "2020: the triggers, by their rule, met it; the window's record says not met")

    def test_required_and_optional(self):
        doc = example("ZZZ-drought-2026-01-15.json")
        doc["windows"][0]["triggers"][1]["required"] = True     # observational required, forecast optional
        self.assertEqual(bf._trigger_years(doc["windows"][0]),
                         {2011: False, 2014: False, 2015: False, 2016: False, 2018: False,
                          2019: False, 2020: False, 2021: False, 2022: True, 2023: False,
                          2024: False, 2025: False})

    def test_reported_figures(self):
        self.warned(lambda d: d["windows"][0]["reported"].update(return_period=5),
                    "action: return period 3.67 from the events, 5 reported")
        self.warned(lambda d: d["reported"].update(overall_return_period=2),
                    "version: overall return period 3.67 from the events, 2 reported")

    def test_small_things(self):
        self.warned(lambda d: d["source"].pop("variant"), "no note on which analysis this is")
        self.warned(lambda d: d["windows"][0]["events"][1].update(value=3), "a value with no unit")
        self.warned(lambda d: d["windows"][0]["triggers"][1].update(events=[]), "no event entered for this trigger")

    def test_a_window_counted_by_event(self):
        storm = "ZZZ-storm-2026-01-15.json"
        # the record keeps a storm window's year-only rows, so the file does too
        self.warned(lambda d: d["windows"][0]["events"].append({"year": 2010, "met": True}),
                    "per event, and this event has no name", base=storm)
        self.warned(lambda d: d["windows"][1].update(events=[]), "per event, with no event listed",
                    base=storm)

        def one_trigger(d):       # a trigger met a storm the window record has as not assessed
            d["windows"][0]["triggers"] = [{"trigger_code": "wind", "name": "Wind speed", "events": [
                {"year": 2012, "label": "Dalia", "met": True}]}]
        self.warned(one_trigger, "2012: the triggers, by their rule, met it", base=storm)


class Writing(unittest.TestCase):
    def test_write_is_stable_and_named(self):
        doc = example("ZZZ-storm-2026-01-15.json")
        doc["windows"][0]["events"].reverse()
        with tempfile.TemporaryDirectory() as tmp:
            path, warnings = bf.write(doc, os.path.join(tmp, "backtest"))
            self.assertEqual(os.path.basename(path), "ZZZ-storm-2026-01-15.json")
            self.assertEqual(warnings, [])
            with open(path, encoding="utf-8") as f:
                first = f.read()
            written = json.loads(first)
            self.assertEqual(written, example("ZZZ-storm-2026-01-15.json"))   # same content, events in order
            with open(os.path.join(EXAMPLES, "ZZZ-storm-2026-01-15.json"), encoding="utf-8") as f:
                self.assertEqual(json.dumps(written), json.dumps(json.load(f)))   # and the fields
            self.assertEqual(bf.check(written, path), ([], []))
            bf.write(written, os.path.join(tmp, "backtest"))
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), first)

    def test_write_refuses_and_writes_nothing(self):
        doc = example("ZZZ-storm-2026-01-15.json")
        doc["windows"][0]["events"][0].pop("met")
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(bf.BacktestFileError) as raised:
                bf.write(doc, os.path.join(tmp, "backtest"))
            self.assertIn("met is missing", str(raised.exception))
            self.assertFalse(os.path.exists(os.path.join(tmp, "backtest")))

    def test_add_events(self):
        doc = example("ZZZ-drought-2026-01-15.json")
        want = copy.deepcopy(doc)
        rows = []
        for w in doc["windows"]:
            for e in w["events"]:
                rows.append(dict(e, window_code=w["window_code"], sid=None))
            w["events"] = []
            for t in w["triggers"]:
                for e in t["events"]:
                    rows.append(dict(e, window_code=w["window_code"], trigger_code=t["trigger_code"], note=None))
                t["events"] = []
        self.assertEqual(bf.add_events(doc, rows), want)
        with self.assertRaises(bf.BacktestFileError) as raised:
            bf.add_events(doc, [{"window_code": "nope", "year": 2020, "met": True}])
        self.assertIn("no window 'nope' in the file", str(raised.exception))
        with self.assertRaises(bf.BacktestFileError):
            bf.add_events(doc, [{"window_code": "action", "trigger_code": "nope", "year": 2020, "met": True}])

    def test_not_assessed_is_kept(self):
        doc = example("ZZZ-storm-2026-01-15.json")
        bf.add_events(doc, [{"window_code": "action", "year": 2012, "label": "Dalia", "met": None}])
        self.assertIn({"year": 2012, "label": "Dalia", "met": None}, doc["windows"][1]["events"])
        self.assertEqual(bf.check(doc)[0], [])

    def test_a_missing_value_from_a_data_frame_is_left_out(self):
        doc = example("ZZZ-storm-2026-01-15.json")
        bf.add_events(doc, [{"window_code": "action", "year": 2018, "label": "Hera", "met": False,
                             "value": math.nan, "unit": math.nan}])
        self.assertIn({"year": 2018, "label": "Hera", "met": False}, doc["windows"][1]["events"])
        doc["windows"][1]["events"][-1]["value"] = math.nan     # put in by hand: refused, not written
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(bf.BacktestFileError):
                bf.write(doc, os.path.join(tmp, "backtest"))
            self.assertFalse(os.path.exists(os.path.join(tmp, "backtest")))

    def test_nan_in_a_file_is_refused(self):
        with open(os.path.join(EXAMPLES, "ZZZ-storm-2026-01-15.json"), encoding="utf-8") as f:
            text = f.read()
        for bad in ("NaN", "1e999"):
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "ZZZ-storm-2026-01-15.json")
                with open(path, "w", encoding="utf-8") as f:
                    f.write(text.replace('"value": 105', '"value": ' + bad, 1))
                run = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "backtest_file.py"),
                                      "validate", path], capture_output=True, text=True)
                self.assertEqual(run.returncode, 1, bad)
                self.assertIn("REFUSED", run.stdout)

    def test_a_missing_met_is_not_read_as_not_assessed(self):
        doc = example("ZZZ-storm-2026-01-15.json")
        bf.add_events(doc, [{"window_code": "action", "year": 2018, "label": "Hera", "met": math.nan}])
        self.assertTrue(any("must be boolean or null" in e for e in bf.check(doc)[0]))

    def test_a_field_given_twice_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ZZZ-storm-2026-01-15.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write('{"schema_version": 1, "schema_version": 1}')
            run = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "backtest_file.py"),
                                  "validate", path], capture_output=True, text=True)
            self.assertEqual(run.returncode, 1)
            self.assertIn("a field is given twice: schema_version", run.stdout)


class SourceFromGit(unittest.TestCase):
    def git(self, *args):
        subprocess.run(("git", "-C", self.repo) + args, check=True, capture_output=True)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.realpath(self.tmp.name)
        self.git("init", "-q")
        self.git("config", "user.email", "test@example.org")
        self.git("config", "user.name", "Test")
        self.git("remote", "add", "origin", "git@github.com:OCHA-DAP/ds-aa-zzz-drought.git")
        os.mkdir(os.path.join(self.repo, "analysis"))
        self.script = os.path.join(self.repo, "analysis", "backtest.py")
        with open(self.script, "w") as f:
            f.write("# made up\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_committed_script(self):
        self.git("add", "analysis/backtest.py")
        self.git("commit", "-q", "-m", "backtest")
        source = bf.source_from_git(self.script, variant="The only analysis.")
        self.assertEqual(source["repository"], "OCHA-DAP/ds-aa-zzz-drought")
        self.assertEqual(source["path"], "analysis/backtest.py")
        self.assertRegex(source["commit"], "^[0-9a-f]{40}$")
        doc = example("ZZZ-drought-2026-01-15.json")
        doc["source"] = source
        self.assertEqual(bf.check(doc), ([], []))

    def test_uncommitted_script_is_refused(self):
        with self.assertRaises(bf.BacktestFileError):
            bf.source_from_git(self.script)                    # never added
        self.git("add", "analysis/backtest.py")
        self.git("commit", "-q", "-m", "backtest")
        with open(self.script, "a") as f:
            f.write("# changed\n")
        with self.assertRaises(bf.BacktestFileError) as raised:
            bf.source_from_git(self.script)
        self.assertIn("changes that are not committed", str(raised.exception))

    def test_a_changed_helper_is_refused(self):
        helper = os.path.join(self.repo, "analysis", "helper.py")
        with open(helper, "w") as f:
            f.write("# made up\n")
        self.git("add", "analysis")
        self.git("commit", "-q", "-m", "backtest")
        with open(helper, "a") as f:
            f.write("# changed\n")
        with self.assertRaises(bf.BacktestFileError) as raised:
            bf.source_from_git(self.script)
        self.assertIn("analysis/helper.py", str(raised.exception))

    def test_committing_the_file_changes_no_line(self):
        self.git("add", "analysis/backtest.py")
        self.git("commit", "-q", "-m", "backtest")
        first = bf.source_from_git(self.script)
        os.mkdir(os.path.join(self.repo, "backtest"))
        out = os.path.join(self.repo, "backtest", "ZZZ-drought-2026-01-15.json")
        with open(out, "w") as f:
            f.write("{}\n")
        self.git("add", "backtest")
        self.git("commit", "-q", "-m", "the file")
        self.assertEqual(bf.source_from_git(self.script), first)       # the code's commit, not HEAD
        with open(out, "a") as f:
            f.write("\n")                                              # written again, not committed
        self.assertEqual(bf.source_from_git(self.script), first)

    def test_a_script_kept_in_the_backtest_folder(self):
        os.mkdir(os.path.join(self.repo, "backtest"))
        script = os.path.join(self.repo, "backtest", "export.py")
        with open(script, "w") as f:
            f.write("# made up\n")
        self.git("add", "analysis/backtest.py")
        self.git("commit", "-q", "-m", "an older commit")
        self.git("add", "backtest/export.py")
        self.git("commit", "-q", "-m", "the script")
        source = bf.source_from_git(script)
        self.assertEqual(source["path"], "backtest/export.py")
        head = subprocess.run(("git", "-C", self.repo, "rev-parse", "HEAD"), check=True,
                              capture_output=True, text=True).stdout.strip()
        self.assertEqual(source["commit"], head)                # the commit that holds it
        with open(script, "a") as f:
            f.write("# changed\n")
        with self.assertRaises(bf.BacktestFileError):
            bf.source_from_git(script)

    def test_a_json_the_analysis_reads_is_code(self):
        os.mkdir(os.path.join(self.repo, "backtest"))
        script = os.path.join(self.repo, "backtest", "export.py")
        inputs = os.path.join(self.repo, "backtest", "thresholds.json")
        for path in (script, inputs):
            with open(path, "w") as f:
                f.write("{}\n")
        self.git("add", "backtest")
        self.git("commit", "-q", "-m", "the script and its thresholds")
        first = bf.source_from_git(script)
        with open(inputs, "a") as f:
            f.write("\n")
        with self.assertRaises(bf.BacktestFileError) as raised:      # changed, not committed
            bf.source_from_git(script)
        self.assertIn("backtest/thresholds.json", str(raised.exception))
        self.git("commit", "-q", "-a", "-m", "new thresholds")
        self.assertNotEqual(bf.source_from_git(script)["commit"], first["commit"])

    def test_other_origins_need_the_repository_named(self):
        self.git("add", "analysis/backtest.py")
        self.git("commit", "-q", "-m", "backtest")
        for origin in ("https://dev.azure.com/org/project/_git/repo", "https://gitlab.com/group/sub/repo.git",
                       "/some/folder/ds-aa-zzz", "https://notgithub.com/OCHA-DAP/ds-aa-zzz.git"):
            self.git("remote", "set-url", "origin", origin)
            with self.assertRaises(bf.BacktestFileError, msg=origin):
                bf.source_from_git(self.script)
        self.assertEqual(bf.source_from_git(self.script, repository="OCHA-DAP/ds-aa-zzz")["repository"],
                         "OCHA-DAP/ds-aa-zzz")

    def test_https_origin(self):
        self.git("remote", "set-url", "origin", "https://github.com/OCHA-DAP/ds-aa-zzz-drought")
        self.git("add", "analysis/backtest.py")
        self.git("commit", "-q", "-m", "backtest")
        self.assertEqual(bf.source_from_git(self.script)["repository"], "OCHA-DAP/ds-aa-zzz-drought")


class RecordColumns(unittest.TestCase):
    """Every field of the file has a column in the record (src/ds_aa_tracking/schema.py), and
    every column of the two event tables and the trigger table has a field: a column added
    or dropped fails here. Names only: types and CHECK rules are not compared."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "src", "ds_aa_tracking", "schema.py"), encoding="utf-8") as f:
            cls.sql = f.read()

    def columns(self, table):
        m = re.search(rf"CREATE TABLE IF NOT EXISTS aa\.{table} \((.*?)\n        \)", self.sql, re.DOTALL)
        self.assertIsNotNone(m, table)
        body = re.sub(r"--[^\n]*", "", m.group(1))
        cols = set(re.findall(r"^\s{12}([a-z_0-9]+) ", body, re.MULTILINE)) - {"PRIMARY", "CHECK"}
        cols |= set(re.findall(rf"ALTER TABLE IF EXISTS aa\.{table} ADD COLUMN IF NOT EXISTS ([a-z_0-9]+) ",
                               self.sql))
        return cols

    def test_every_field_has_its_column(self):
        for field, target in bf.FIELDS.items():
            table, column = target.split(".")
            self.assertIn(column, self.columns(table), f"{field} -> {target}")

    def test_every_field_of_the_format_is_mapped(self):
        def walk(schema, at):
            if "$ref" in schema:
                schema = bf.SCHEMA["$defs"][schema["$ref"].rsplit("/", 1)[1]]
            if schema.get("type") == "array" and ("$ref" in schema["items"] or "properties" in schema["items"]):
                yield from walk(schema["items"], at + "[]")
            elif "properties" in schema:
                for name, sub in schema["properties"].items():
                    yield from walk(sub, (at + "." if at else "") + name)
            else:
                yield at
        fields = set(walk(bf.SCHEMA, "")) - {"schema_version"}
        fields = {f for f in fields if ".source." not in "." + f}       # the registry's, a later change
        self.assertEqual(fields, set(bf.FIELDS))

    def test_the_event_tables_have_no_column_the_file_cannot_give(self):
        # window_trigger.source is written by whoever loads the file, from the file's source
        key = {"country_iso3", "hazard", "version", "window_code", "trigger_code", "updated_at", "source"}
        for table in ("simulated_window_event", "trigger_event", "window_trigger"):
            mapped = {t.split(".")[1] for t in bf.FIELDS.values() if t.startswith(table + ".")}
            self.assertEqual(self.columns(table) - key, mapped - key, table)


if __name__ == "__main__":
    unittest.main()
