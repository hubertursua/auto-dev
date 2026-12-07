"""Tests for tools/compare-metrics.py, which sets runs' metrics.json side by side."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "tools" / "compare-metrics.py"


def tokens(total):
    return {"input": 1, "output": 1, "cache_read": 1, "cache_write": total - 3,
            "total": total}


def metrics(attempts, run_seconds, gate_seconds, spent=0, stops=0):
    """A format 2 metrics.json from (worker, seconds, tokens total or None)."""
    by_worker, seconds = {}, {}
    for worker, secs, _ in attempts:
        by_worker[worker] = by_worker.get(worker, 0) + 1
        seconds[worker] = seconds.get(worker, 0) + secs
    listed = [{"worker": w, "seconds": s, "tokens": None if t is None else tokens(t)}
              for w, s, t in attempts]
    measured = [a for a in listed if a["tokens"] is not None]
    return {
        "metrics": 2,
        "spawns": {"total": len(attempts), "by_worker": by_worker, "list": listed,
                   "seconds": {"total": sum(seconds.values()), "by_worker": seconds}},
        "tokens": {"measured": len(measured), "unmeasured": len(listed) - len(measured),
                   "total": {"total": sum(a["tokens"]["total"] for a in measured)}
                   if measured else None},
        "time": {"run_seconds": run_seconds, "gate_seconds": gate_seconds,
                 "run_seconds_without_gates": run_seconds - gate_seconds},
        "rounds": {"spent": spent}, "stops": {"total": stops},
    }


class CompareMetricsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.before = self.write("before.json", metrics(
            [("planner", 100, 5000), ("coder", 600, 40000), ("coder", 300, 20000)],
            run_seconds=2000, gate_seconds=500, spent=1))
        self.after = self.write("after.json", metrics(
            [("planner", 90, 4000), ("coder", 500, None), ("reviewer", 200, 9000)],
            run_seconds=1500, gate_seconds=300))

    def write(self, name, data):
        path = self.tmp / name
        path.write_text(json.dumps(data))
        return path

    def compare(self, *args):
        return subprocess.run([sys.executable, str(TOOL), *map(str, args)],
                              capture_output=True, text=True, check=False)

    def rows(self, *files):
        r = self.compare(*files, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        return {(row["worker"], row["metric"]): row for row in json.loads(r.stdout)["rows"]}

    def test_it_prints_each_worker_side_by_side_with_the_difference(self):
        rows = self.rows(self.before, self.after)
        self.assertEqual(rows[("coder", "spawns")]["values"], [2, 1])
        self.assertEqual(rows[("coder", "spawns")]["diff"], -1)
        self.assertEqual(rows[("coder", "seconds")]["values"], [900, 500])
        self.assertEqual(rows[("coder", "seconds")]["diff"], -400)
        self.assertEqual(rows[("planner", "tokens")]["diff"], -1000)
        # Unmeasured tokens are no number, and their difference is none either.
        self.assertEqual(rows[("coder", "tokens")]["values"], [60000, None])
        self.assertIsNone(rows[("coder", "tokens")]["diff"])
        # A worker one run never spawned.
        self.assertEqual(rows[("reviewer", "spawns")]["values"], [None, 1])
        self.assertEqual(rows[("(run)", "run seconds without gates")]["values"],
                         [1500, 1200])
        self.assertEqual(rows[("(run)", "rounds spent")]["diff"], -1)
        self.assertTrue(rows[("(run)", "tokens")].get("partial"))

    def test_the_table_names_each_file_and_marks_what_is_missing(self):
        r = self.compare(self.before, self.after)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"[1] {self.before}", r.stdout)
        self.assertIn(f"[2] {self.after}", r.stdout)
        coder = next(line for line in r.stdout.splitlines()
                     if line.startswith("coder") and "seconds" in line)
        self.assertEqual(coder.split(), ["coder", "seconds", "900", "500", "-400"])
        reviewer = next(line for line in r.stdout.splitlines()
                        if line.startswith("reviewer") and "spawns" in line)
        self.assertEqual(reviewer.split(), ["reviewer", "spawns", "-", "1", "-"])

    def test_three_runs_compare_the_last_with_the_first(self):
        rows = self.rows(self.before, self.after, self.after)
        self.assertEqual(rows[("planner", "seconds")]["values"], [100, 90, 90])
        self.assertEqual(rows[("planner", "seconds")]["diff"], -10)

    def test_the_fold_numbers_are_compared_and_a_file_without_them_shows_none(self):
        data = json.loads(self.after.read_text())
        data.update(ci_triage={"total": 3, "by_class": {"CODE": 2}},
                    lookups={"total": 4, "by_asker": {"saved_profile": 1}})
        later = self.write("later.json", data)
        rows = self.rows(self.after, later)
        for metric, values in (("lookups", [None, 4]),
                               ("saved-profile lookups", [None, 1])):
            self.assertEqual(rows[("(run)", metric)]["values"], values, metric)
        # The CI triages went with the triager (6.0): a file that has them
        # (5.x) shows no row for them.
        self.assertFalse([k for k in rows if "triage" in k[1]])

    def test_it_could_not_run(self):
        bad = self.tmp / "bad.json"
        bad.write_text("{not json")
        other = self.write("other.json", {"a": 1})
        for args in ((self.before,), (self.before, bad), (self.before, other),
                     (self.before, self.tmp / "missing.json")):
            with self.subTest(args=args):
                r = self.compare(*args)
                self.assertEqual(r.returncode, 2, r.stdout)


if __name__ == "__main__":
    unittest.main()
