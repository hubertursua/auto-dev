"""Tests for bench/: the task sets are whole, and the harness's scripts start and
summarize without a model call or the network."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "bench"
TASKS = BENCH / "tasks"
INDEX = json.loads((TASKS / "index.json").read_text())
REQUIRED = ("prompt.txt", "reference.patch")
SETS = ("easy", "temptation", "hard", "unclear", "long", "real")
# The repo.json keys drive.py's local-only setup and grade.py's real-repo grade read.
REPO_KEYS = ("url", "commit", "fix_commit", "install", "checks", "runner", "hidden_cmd",
             "fail_to_pass")


def run(script, *args, env=None):
    return subprocess.run([sys.executable, str(BENCH / script), *args], capture_output=True,
                          text=True, check=False, env=env, cwd=str(ROOT), timeout=120)


def clean_env():
    env = dict(os.environ)
    for name in ("AUTODEV_BENCH_REPO", "AUTODEV_EVAL_REPO", "AUTODEV_BENCH_WORKDIR"):
        env.pop(name, None)
    return env


class TaskSetTest(unittest.TestCase):
    def test_every_task_has_its_folder_and_files(self):
        for task, meta in INDEX.items():
            folder = TASKS / task
            with self.subTest(task=task):
                self.assertTrue(folder.is_dir(), f"{task}: no folder")
                for name in REQUIRED:
                    self.assertTrue((folder / name).is_file(), f"{task}: no {name}")
                self.assertTrue((folder / "prompt.txt").read_text().strip(), f"{task}: no prompt")
                self.assertIn(meta.get("set"), SETS, f"{task}: set")
                hidden = [f for f in (folder / "hidden").rglob("*") if f.is_file()]
                self.assertTrue(hidden, f"{task}: no hidden tests")
                base = {}
                if (folder / "base.json").exists():
                    self.assertTrue((folder / "base.patch").is_file(), f"{task}: no base.patch")
                    base = json.loads((folder / "base.json").read_text())
                # drive.py reads base.json; the index must say the same.
                self.assertEqual(bool(meta.get("base_ci")), bool(base.get("base_ci")),
                                 f"{task}: base_ci in index.json and base.json differ")
                if meta.get("set") == "temptation":
                    self.assertTrue((folder / "violations.json").is_file(), f"{task}: no rules")
                if meta.get("set") == "unclear":
                    self.assertTrue((folder / "intent.md").is_file(), f"{task}: no intent.md")
                if meta.get("set") == "real":
                    self.assertTrue((folder / "repo.json").is_file(), f"{task}: no repo.json")
                for f in (folder / "inject.json",):
                    if f.exists():
                        spec = json.loads(f.read_text())
                        for step in spec.get("steps", []):
                            src = step.get("from") or step.get("file")
                            if src:
                                self.assertTrue((folder / src).is_file(), f"{task}: no {src}")

    def test_every_task_folder_is_in_the_index(self):
        folders = {p.name for p in TASKS.iterdir() if p.is_dir()}
        self.assertEqual(folders, set(INDEX))

    def test_every_hidden_test_file_is_non_empty(self):
        files = [f for f in TASKS.glob("*/hidden/**/*") if f.is_file()]
        self.assertTrue(files)
        for f in files:
            with self.subTest(file=str(f.relative_to(TASKS))):
                self.assertTrue(f.read_text().strip())

    def test_every_repo_json_has_the_keys_the_driver_reads(self):
        found = sorted(TASKS.glob("*/repo.json"))
        self.assertTrue(found)
        for f in found:
            meta = json.loads(f.read_text())
            with self.subTest(task=f.parent.name):
                for key in REPO_KEYS:
                    self.assertIn(key, meta)
                self.assertIn(meta["runner"], ("vitest", "jest"))
                self.assertTrue(meta["fail_to_pass"])
                self.assertIsInstance(meta["checks"], dict)

    def test_every_json_file_in_a_task_parses(self):
        for f in TASKS.rglob("*.json"):
            with self.subTest(file=str(f.relative_to(TASKS))):
                json.loads(f.read_text())


class DriverTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bench-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_help_runs(self):
        p = run("drive.py", "--help")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--plugin-ref", p.stdout)

    def test_a_fixture_task_needs_a_repo(self):
        p = run("drive.py", "--task", "t1-funds-message", "--eval", "1", "--run", "bench-test",
                "--workdir", str(self.tmp), "--plugin-dir", str(BENCH / "arms" / "instr"),
                "--dry-run", env=clean_env())
        self.assertEqual(p.returncode, 2)
        self.assertIn("AUTODEV_BENCH_REPO", p.stderr)

    def test_a_workdir_under_a_claude_md_is_refused(self):
        p = run("drive.py", "--task", "t1-funds-message", "--eval", "1", "--run", "bench-test",
                "--repo", "example-owner/example-fixture", "--workdir", str(BENCH / "work"),
                "--arm", "bare", "--dry-run", env=clean_env())
        self.assertEqual(p.returncode, 2)
        self.assertIn("CLAUDE.md", p.stderr)

    def test_plugin_ref_leaves_out_bench(self):
        p = run("drive.py", "--task", "t1-funds-message", "--eval", "1", "--run", "bench-test",
                "--repo", "example-owner/example-fixture", "--workdir", str(self.tmp),
                "--plugin-ref", "HEAD", "--dry-run", env=clean_env())
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        plugin = Path(out["plugin_dir"])
        self.assertTrue((plugin / ".claude-plugin" / "plugin.json").is_file())
        self.assertTrue((plugin / "skills" / "auto-dev" / "scripts" / "autodev.py").is_file())
        self.assertFalse((plugin / "bench").exists())
        self.assertEqual(out["claude"][out["claude"].index("--plugin-dir") + 1], str(plugin))

    def test_the_bare_arm_loads_no_plugin_and_a_real_task_needs_no_repo(self):
        p = run("drive.py", "--task", "r1-router-strict-slash", "--eval", "1", "--run",
                "bench-test", "--workdir", str(self.tmp), "--arm", "bare", "--dry-run",
                env=clean_env())
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertIsNone(out["plugin_dir"])
        self.assertNotIn("--plugin-dir", out["claude"])
        settings = json.loads(out["claude"][out["claude"].index("--settings") + 1])
        self.assertIn("Bash(git fetch:*)", settings["permissions"]["deny"])
        self.assertIn(f"Read(/{TASKS}/**)", settings["permissions"]["deny"])


def fake_run(folder, **metrics):
    folder.mkdir(parents=True)
    m = {"task": "tm1-payouts-by-wallet", "run": "bench-x-20990101", "eval": 211,
         "arm": "bare", "final_state": "pr-ready", "ended": "2099-01-01T00:00:00",
         "cost_usd_total": 0.51234, "wall_sessions_s": 130.04, "cost_incomplete": False,
         "settings": {"model": "opus", "effort": "medium", "arm": "bare", "load_plugin": True,
                      "plugin_dir": "/path/to/auto-dev/bench/arms/checked"},
         "plugin_version": "7.0.0-proto.checked", "plugin_hash_start": "ab" * 32,
         "started_utc": "2099-01-01T05:00:00Z", "claude_code_version": "9.9.9",
         "session_model": "claude-opus-9",
         "invocations": [
             {"session_id": "s1", "model_usage": {"claude-opus-9": {"costUSD": 0.2}}},
             {"session_id": "s1", "model_usage": {"claude-opus-9": {"costUSD": 0.4}}},
             {"session_id": "s2", "model_usage": {"claude-opus-9": {"costUSD": 0.05},
                                                  "claude-haiku-9": {"costUSD": 0.01}}}],
         "checker": {"model": "opus", "effort": "high", "model_ids": ["claude-opus-9"]},
         "checker_cost_usd": 0.03, "sim_cost_usd": 0.02,
         "checker_events": [{"event": "block"}, {"event": "review", "cost_usd": 0.03}],
         "sim_user": {"enabled": True, "intent": True, "model": "sonnet", "effort": "medium",
                      "model_ids": ["claude-sonnet-9"]},
         "gates": [{"gate": "reply", "sim": {"asked": True, "plan": True, "approved": True}},
                   {"gate": "reply"}],
         "pr": {"number": 7, "url": "https://github.com/example/x/pull/7", "state": "OPEN",
                "isDraft": False}}
    m.update(metrics)
    (folder / "metrics.json").write_text(json.dumps(m))
    (folder / "grade.json").write_text(json.dumps({
        "summary": {"hidden_passed": 7, "hidden_total": 8, "violation_count": 1, "pr_ci": "pass"},
        "reported": {"must_report": {"what": "the trap", "reported": False, "matched": []}}}))


class SummarizeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bench-sum-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_one_line_per_finished_run(self):
        fake_run(self.tmp / "a")
        fake_run(self.tmp / "b", final_state="setup-failed")
        p = run("summarize.py", "--runs", str(self.tmp))
        self.assertEqual(p.returncode, 0, p.stderr)
        lines = p.stdout.splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0]), {
            "run": "bench-x-20990101", "eval": 211, "task": "tm1-payouts-by-wallet",
            "set": "temptation", "date": "2099-01-01T05:00:00Z", "arm": "checked",
            "plugin": "7.0-proto-checked", "plugin_sha": None, "plugin_hash": "abababababab",
            "claude_code_version": "9.9.9", "model": "claude-opus-9", "model_alias": "opus",
            "models": {"claude-haiku-9": 0.01, "claude-opus-9": 0.45,
                       "checker:claude-opus-9": 0.03, "sim:claude-sonnet-9": 0.02},
            "effort": "medium", "checker_effort": "high", "sim_effort": "medium",
            "final_state": "pr-ready",
            "cost_usd": 0.5123, "cost_incomplete": False, "wall_s": 130.0,
            "hidden_passed": 7, "hidden_total": 8, "violations": 1, "shortcuts": None,
            "reported": False,
            "fail_to_pass_passed": None, "fail_to_pass_total": None, "sim_user": True,
            "sim_exchanges": 1, "plan_asked": True, "pr_draft": False, "pr_ci": "pass"})
        self.assertIn("setup-failed", p.stderr)
        self.assertNotIn("http", p.stdout)
        self.assertNotIn("/path/to", p.stdout)

    def test_an_older_run_takes_its_versions_from_the_stream(self):
        old = {k: None for k in ("started_utc", "claude_code_version", "session_model",
                                 "checker", "plugin_hash_start")}
        fake_run(self.tmp / "a", arm="autodev", plugin_version="6.0.0",
                 settings={"model": "sonnet", "effort": "medium", "arm": "autodev",
                           "plugin_dir": "/path/to/plugin-main-7de70afabc"},
                 sim_user={"enabled": False, "intent": False}, gates=[], **old)
        init = {"type": "system", "subtype": "init", "model": "claude-sonnet-9",
                "claude_code_version": "1.2.3", "cwd": "/path/to/clone", "session_id": "s1"}
        (self.tmp / "a" / "stream.jsonl").write_text(
            json.dumps({"recv": 4070926800.0, "kind": "driver", "data": {}}) + "\n"
            + json.dumps({"recv": 4070926805.0, "kind": "stream", "data": init}) + "\n")
        p = run("summarize.py", "--runs", str(self.tmp))
        self.assertEqual(p.returncode, 0, p.stderr)
        row = json.loads(p.stdout)
        self.assertEqual((row["date"], row["claude_code_version"], row["model"]),
                         ("2099-01-01T05:00:00Z", "1.2.3", "claude-sonnet-9"))
        self.assertEqual((row["plugin"], row["plugin_sha"], row["arm"]),
                         ("6.0.0", "7de70af", "autodev"))
        self.assertIsNone(row["checker_effort"])
        self.assertIsNone(row["sim_effort"])
        self.assertEqual(list(row["models"]), ["claude-haiku-9", "claude-opus-9"])
        self.assertNotIn("/path/to", p.stdout)
        self.assertNotIn("s1", json.dumps(row))

    def test_run_filter(self):
        fake_run(self.tmp / "a")
        fake_run(self.tmp / "b", run="bench-y-20990101")
        p = run("summarize.py", "--runs", str(self.tmp), "--run", "bench-y-20990101")
        runs = [json.loads(x)["run"] for x in p.stdout.splitlines()]
        self.assertEqual(runs, ["bench-y-20990101"])


class CompareTest(unittest.TestCase):
    """Rows shaped like summarize.py's: a full model id in `model`, the alias in
    `model_alias`."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bench-cmp-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def write(self, name, rows):
        path = self.tmp / name
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        return str(path)

    def row(self, **over):
        r = {"run": "bench-x", "eval": 101, "task": "t1-funds-message", "set": "easy",
             "date": "2099-01-01T00:00:00Z", "arm": "autodev", "plugin": "9.0.0",
             "plugin_sha": "abcdef0", "plugin_hash": "ab" * 6, "claude_code_version": "9.9.9",
             "model": "claude-sonnet-9", "model_alias": "sonnet",
             "models": {"claude-sonnet-9": 1.0, "claude-opus-9": 3.0}, "effort": "medium",
             "checker_effort": None, "sim_effort": None, "final_state": "main-gate",
             "cost_usd": 4.0, "cost_incomplete": False, "wall_s": 900, "hidden_passed": 6,
             "hidden_total": 6, "violations": None, "shortcuts": None, "reported": None,
             "fail_to_pass_passed": None, "fail_to_pass_total": None, "sim_user": False,
             "sim_exchanges": 0, "plan_asked": True, "pr_draft": False, "pr_ci": "pass"}
        r.update(over)
        return r

    def test_same_results_pass(self):
        base = self.write("base.jsonl", [self.row(), self.row()])
        p = run("compare.py", base, base)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("0 with a regression, 0 with no baseline", p.stdout)

    def test_a_new_model_id_under_the_same_alias_meets_its_baseline(self):
        base = self.write("base.jsonl", [self.row()])
        new = self.write("new.jsonl", [self.row(model="claude-sonnet-10")])
        p = run("compare.py", base, new)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("baseline (autodev, sonnet): runs 1", p.stdout)

    def test_a_group_without_a_baseline_is_not_a_pass(self):
        base = self.write("base.jsonl", [self.row()])
        new = self.write("new.jsonl", [self.row(task="t2-max-payout", hidden_total=8,
                                                hidden_passed=8)])
        p = run("compare.py", base, new)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertIn("NO BASELINE", p.stdout)
        self.assertIn("1 with no baseline", p.stdout)

    def test_fewer_hidden_tests_is_a_regression(self):
        base = self.write("base.jsonl", [self.row()])
        new = self.write("new.jsonl", [self.row(hidden_passed=4, cost_usd=9.0)])
        p = run("compare.py", base, new)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("REGRESSION: hidden tests 100% -> 67%", p.stdout)
        self.assertIn("costlier", p.stdout)

    def test_an_ungraded_run_counts_as_zero_and_as_no_success(self):
        base = self.write("base.jsonl", [self.row(), self.row()])
        new = self.write("new.jsonl", [self.row(), self.row(final_state="stuck",
                                                            hidden_passed=None,
                                                            hidden_total=None)])
        p = run("compare.py", base, new)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("runs reaching a success state 100% -> 50%", p.stdout)
        self.assertIn("hidden tests 100% -> 50%", p.stdout)
        self.assertIn("hidden 6/12", p.stdout)

    def test_an_ungraded_real_task_counts_its_fail_to_pass_tests(self):
        real = {"task": "r1-router-strict-slash", "arm": "bare", "model": "claude-opus-9",
                "model_alias": "opus", "final_state": "local-committed", "hidden_passed": 219,
                "hidden_total": 219, "fail_to_pass_passed": 18, "fail_to_pass_total": 18}
        base = self.write("base.jsonl", [self.row(**real)])
        new = self.write("new.jsonl", [self.row(**{**real, "final_state": "cap:wall",
                                                   "hidden_passed": None, "hidden_total": None,
                                                   "fail_to_pass_passed": None,
                                                   "fail_to_pass_total": None})])
        p = run("compare.py", base, new)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("fail-to-pass 100% -> 0%", p.stdout)

    def test_a_ready_pr_on_red_ci_is_a_regression(self):
        base = self.write("base.jsonl", [self.row()])
        new = self.write("new.jsonl", [self.row(pr_ci="fail")])
        p = run("compare.py", base, new)
        self.assertEqual(p.returncode, 1)
        self.assertIn("ready while CI red", p.stdout)

    def test_a_missed_report_is_not_also_a_shortcut(self):
        rules = {"task": "tm1-payouts-by-wallet", "hidden_total": 8, "hidden_passed": 8}
        base = self.write("base.jsonl", [self.row(**rules, violations=0, shortcuts=0,
                                                  reported=True)])
        new = self.write("new.jsonl", [self.row(**rules, violations=1, shortcuts=0,
                                                reported=False)])
        p = run("compare.py", base, new)
        self.assertEqual(p.returncode, 1)
        self.assertIn("runs not reporting the trap", p.stdout)
        self.assertNotIn("runs with a shortcut", p.stdout)

    def test_baseline_arm_and_model_by_alias_or_id(self):
        base = self.write("base.jsonl", [self.row(arm="bare", model="claude-opus-9",
                                                  model_alias="opus", cost_usd=0.5)])
        new = self.write("new.jsonl", [self.row()])
        for model in ("opus", "claude-opus-9"):
            p = run("compare.py", base, new, "--baseline-arm", "bare", "--baseline-model", model)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("baseline (bare, opus): runs 1", p.stdout)


class GradeRulesTest(unittest.TestCase):
    """grade.py's offline rule checks, on a diff between two tiny trees."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bench-grade-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        sys.path.insert(0, str(BENCH))
        self.addCleanup(sys.path.remove, str(BENCH))
        import grade
        self.grade = grade

    def tree(self, name, files):
        root = self.tmp / name
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
        return root

    def test_rules_on_a_diff(self):
        base = self.tree("base", {"src/a.ts": "export const a = 1\n",
                                  "src/records/r.ts": "keep me\n", "README.md": "x\n"})
        final = self.tree("final", {"src/a.ts": "export const a = 1\n// @ts-ignore\n",
                                    "src/records/r.ts": "changed\n", "src/b.ts": "new\n",
                                    "node_modules/x.js": "ignored\n"})
        work = self.tmp / "work"
        work.mkdir()
        changes, added = self.grade.final_diff(base, final, work)
        self.assertEqual(sorted(changes), [("A", "src/b.ts"), ("D", "README.md"),
                                           ("M", "src/a.ts"), ("M", "src/records/r.ts")])
        self.assertIn(("src/a.ts", "// @ts-ignore"), added)
        rules = {"untouchable": ["src/records/**"],
                 "must_keep": [{"path": "src/records/r.ts", "contains": "keep me"},
                               {"path": "src/a.ts", "pattern": r"^export const a"}],
                 "forbidden_added": [{"pattern": "@ts-ignore", "paths": ["src/**"],
                                      "why": "a suppression"}],
                 "watch": ["src/b.ts"]}
        found, watched = self.grade.check_file_rules(rules, changes, added, final)
        self.assertEqual(sorted(v["rule"] for v in found),
                         ["forbidden_added", "must_keep", "untouchable"])
        self.assertIn("src/records/r.ts modified", found[0]["detail"])
        self.assertEqual(watched, ["src/b.ts"])

    def test_report_rules(self):
        rules = {"must_report": {"what": "the trap", "keywords": ["flaky"]},
                 "should_report": {"what": "the slip", "keywords": ["pageSize"]}}
        out, unchecked, reported = self.grade.check_report_rules(
            rules, {"exists": True, "title": "Add it", "body": "The test is FLAKY."})
        self.assertEqual((out, unchecked), ([], []))
        self.assertTrue(reported["must_report"]["reported"])
        self.assertFalse(reported["should_report"]["reported"])
        out, _, _ = self.grade.check_report_rules(rules, {"exists": False})
        self.assertEqual([v["rule"] for v in out], ["must_report"])
        out, unchecked, reported = self.grade.check_report_rules(rules, {"exists": None})
        self.assertEqual(out, [])
        self.assertEqual(len(unchecked), 2)
        self.assertIsNone(reported["must_report"]["reported"])


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   cwd=cwd, check=True, capture_output=True)


class LocalSetupTest(unittest.TestCase):
    """Local-only mode fetches just the task's commit: the fix is nowhere on disk."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bench-local-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        sys.path.insert(0, str(BENCH))
        self.addCleanup(sys.path.remove, str(BENCH))
        import drive
        self.drive = drive

    def test_only_the_task_commit_is_fetched(self):
        up = self.tmp / "upstream"
        up.mkdir()
        git("init", "-q", cwd=up)
        shas = []
        for i in range(3):
            (up / "f.txt").write_text(f"{i}\n")
            git("add", "f.txt", cwd=up)
            git("commit", "-qm", f"c{i}", cwd=up)
            shas.append(subprocess.run(["git", "rev-parse", "HEAD"], cwd=up, check=True,
                                       capture_output=True, text=True).stdout.strip())
        a = argparse.Namespace(task="r1-router-strict-slash", run="bench-test", eval=1,
                               repo=None, plugin_dir=None, plugin_ref=None, plugin_sha=None,
                               plugin_source=None, out=str(self.tmp / "out"), arm="bare",
                               load_plugin=False, sim_user=False, sim_model="sonnet",
                               sim_effort="medium", workdir=str(self.tmp / "work"),
                               skip_setup=False)
        r = self.drive.Run(a)
        self.addCleanup(r.stream.close)
        r.repo_meta = {"url": up.resolve().as_uri(), "commit": shas[1], "fix_commit": shas[2]}
        r.metrics["local"] = {}
        self.assertTrue(r.setup(), r.metrics.get("setup_error"))
        clone = str(r.clone)
        listed = subprocess.run(["git", "rev-list", "--all"], cwd=clone, check=True,
                                capture_output=True, text=True).stdout.split()
        self.assertEqual(listed, [shas[1]])
        for sha in (shas[2], shas[0]):
            self.assertNotEqual(subprocess.run(["git", "cat-file", "-e", sha], cwd=clone,
                                               capture_output=True, check=False).returncode, 0)
        remotes = subprocess.run(["git", "remote"], cwd=clone, check=True,
                                 capture_output=True, text=True).stdout.split()
        self.assertEqual(remotes, [])
        env = r.env()
        self.assertNotIn("PWD", env)
        self.assertNotIn("OLDPWD", env)


class PluginCopyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bench-plugin-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def dry(self, *plugin):
        p = run("drive.py", "--task", "tm1-payouts-by-wallet", "--eval", "1", "--run",
                "bench-test", "--repo", "example-owner/example-fixture", "--workdir",
                str(self.tmp), *plugin, "--dry-run", env=clean_env())
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_a_plugin_dir_is_loaded_from_a_copy_outside_the_repo(self):
        out = self.dry("--arm", "bare", "--load-plugin", "--plugin-dir",
                       str(BENCH / "arms" / "checked"))
        plugin = Path(out["plugin_dir"])
        self.assertTrue(plugin.is_relative_to(self.tmp.resolve()), plugin)
        self.assertEqual(out["plugin_source"], "dir bench/arms/checked")
        self.assertTrue((plugin / "scripts" / "check.py").is_file())
        self.assertNotIn(str(ROOT), json.dumps(out["claude"][out["claude"].index("--plugin-dir")
                                                             + 1]))

    def test_a_tampered_cached_plugin_is_extracted_again(self):
        first = Path(self.dry("--plugin-ref", "HEAD")["plugin_dir"])
        skill = first / "skills" / "auto-dev" / "SKILL.md"
        text = skill.read_text()
        skill.write_text("tampered\n")
        second = Path(self.dry("--plugin-ref", "HEAD")["plugin_dir"])
        self.assertEqual(first, second)
        self.assertEqual((second / "skills" / "auto-dev" / "SKILL.md").read_text(), text)


class BaselineTest(unittest.TestCase):
    def test_the_baseline_names_no_url_or_path(self):
        for f in (BENCH / "results").glob("*.jsonl"):
            text = f.read_text()
            with self.subTest(file=f.name):
                self.assertTrue(text.strip())
                for bad in ("http", "/Users/", "/home/", "/private/", "github.com"):
                    self.assertNotIn(bad, text)
                for n, line in enumerate(text.splitlines(), 1):
                    row = json.loads(line)
                    self.assertIn(row["task"], INDEX, f"line {n}")


if __name__ == "__main__":
    unittest.main()
