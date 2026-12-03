"""Tests for autodev.py, run as a subprocess the way the pipeline runs it.

Run: python3 -m unittest discover -s tests -v   (from the repo root)

GitHub is replaced by tests/fake_gh/gh, which plays back the responses a test
scripts in $FAKE_GH_RESPONSES. Each test builds a bare `origin` and a clone of
it in a temp dir.
"""

import hashlib
import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "auto-dev" / "scripts"
AUTODEV = SCRIPTS / "autodev.py"
FAKE_GH = Path(__file__).resolve().parent / "fake_gh"

BASE_ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "test", "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "test", "GIT_COMMITTER_EMAIL": "test@example.com",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
}

GH_OK = [
    {"args": ["auth", "status"], "stdout": "Logged in\n"},
    {"args": ["repo", "view", "--json", "nameWithOwner"],
     "stdout": '{"nameWithOwner": "acme/app"}'},
    {"args": ["repo", "view", "--json", "defaultBranchRef"],
     "stdout": '{"defaultBranchRef": {"name": "main"}}'},
]

PROFILE = """\
stack: typescript
setup: ["echo ready > setup-ran.txt"]
gate:
  - { kind: test, command: "true", report: "TEST.md" }
worktree_files: [".env"]
"""


class RunCase(unittest.TestCase):
    """A bare origin, a clone of it in self.repo, and a fake gh on PATH."""

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.env = {**BASE_ENV,
                    "PATH": f"{FAKE_GH}{os.pathsep}{os.environ.get('PATH', '')}",
                    "FAKE_GH_RESPONSES": str(self.tmp / "gh.json"),
                    "FAKE_GH_LOG": str(self.tmp / "gh.log"),
                    # `next` copies metrics.json here, never to the user's home.
                    "AUTO_DEV_METRICS_DIR": str(self.tmp / "metrics"),
                    # Held-back checks leave the worktree for here, as well.
                    "AUTO_DEV_HELD_BACK_DIR": str(self.tmp / "held-back-store")}
        self.script_gh(GH_OK)
        origin = self.tmp / "origin.git"
        self.sh("git", "init", "-q", "--bare", "-b", "main", str(origin))
        seed = self.tmp / "seed"
        self.sh("git", "clone", "-q", str(origin), str(seed))
        (seed / ".gitignore").write_text(".env\nsetup-ran.txt\n")
        (seed / "app.ts").write_text("export const one = 1;\n")
        self.sh("git", "add", "-A", cwd=seed)
        self.sh("git", "commit", "-q", "-m", "init", cwd=seed)
        self.sh("git", "push", "-q", "origin", "main", cwd=seed)
        self.repo = self.tmp / "app"
        self.sh("git", "clone", "-q", str(origin), str(self.repo))
        (self.repo / ".env").write_text("SECRET=1\n")
        self.profile = self.tmp / "profile.yml"
        self.profile.write_text(PROFILE)
        self.worktree = self.tmp / "app-due-dates"
        self.dir = self.worktree / ".auto-dev"

    def sh(self, *cmd, cwd=None):
        return subprocess.run(cmd, cwd=cwd, env=self.env, capture_output=True,
                              text=True, check=True).stdout

    def script_gh(self, responses):
        (self.tmp / "gh.json").write_text(json.dumps(responses))

    def autodev(self, *args, cwd=None):
        return subprocess.run([sys.executable, str(AUTODEV), *map(str, args)],
                              capture_output=True, text=True, env=self.env,
                              cwd=cwd or self.tmp, check=False)

    def lib(self, *args, cwd=None):
        """tests/lib_cli.py: the library steps `next` runs with no subcommand
        of their own (the PR body's generate and lint, a gate's summary)."""
        return subprocess.run([sys.executable, str(Path(__file__).resolve().parent /
                                                   "lib_cli.py"), *map(str, args)],
                              capture_output=True, text=True, env=self.env,
                              cwd=cwd or self.tmp, check=False)

    def init(self, *extra, task="Add due dates to todos"):
        return self.autodev("init", "--repo", self.repo, "--slug", "due-dates",
                            "--task", task, "--profile", self.profile,
                            "--max-wait", "30", *extra)

    def state(self):
        return json.loads((self.dir / "state.json").read_text())

    def write_state(self, state):
        (self.dir / "state.json").write_text(json.dumps(state))


class InitTest(RunCase):
    def test_creates_worktree_state_and_runs_setup(self):
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"INIT: {self.worktree}", r.stdout)
        state = self.state()
        self.assertEqual(state["schema"], 6)
        self.assertEqual(state["branch"], "feat/due-dates")
        self.assertEqual(state["phases"]["1"]["status"], "done")
        self.assertNotIn("staging", state["repo"])
        self.assertEqual((self.worktree / ".env").read_text(), "SECRET=1\n")
        self.assertTrue((self.worktree / "setup-ran.txt").exists())
        profile = (self.dir / "profile.md").read_text()
        self.assertIn("**Base:** main", profile)
        # The cap covers every pass together, not each pass.
        self.assertIn("**Mutation cap:** 20 mutants in all, kept across the verifier's "
                      "passes (3 on a standard-risk run)", profile)
        self.assertEqual(state["settings"]["mutation_standard_max"], 3)
        self.assertNotIn("per verifier pass", profile)
        # Nothing init wrote is visible to git.
        self.assertEqual(self.sh("git", "status", "--porcelain", cwd=self.worktree), "")

    def test_profile_md_lists_each_checks_scoped_form(self):
        self.profile.write_text(PROFILE.replace(
            'report: "TEST.md" }', 'report: "TEST.md", files: "run-tests <files>" }'))
        self.assertEqual(self.init().returncode, 0)
        profile = (self.dir / "profile.md").read_text()
        self.assertIn("| 1 | test | `true` | `TEST.md` | `run-tests <files>` |", profile)
        self.assertEqual(self.state()["settings"]["gate"][0]["files"], "run-tests <files>")

    def test_security_docs_are_found_without_being_named(self):
        seed = self.tmp / "seed"
        (seed / "docs" / "security").mkdir(parents=True)
        (seed / "SECURITY.md").write_text("# Security\n")
        (seed / "docs" / "security" / "authz.md").write_text("# Authz\n")
        self.sh("git", "add", "-A", cwd=seed)
        self.sh("git", "commit", "-q", "-m", "docs", cwd=seed)
        self.sh("git", "push", "-q", "origin", "main", cwd=seed)
        self.assertEqual(self.init().returncode, 0)
        profile = (self.dir / "profile.md").read_text()
        self.assertIn("**Security directives:** SECURITY.md, docs/security/authz.md",
                      profile)

    def push_docs(self, *paths):
        seed = self.tmp / "seed"
        for rel in paths:
            (seed / rel).parent.mkdir(parents=True, exist_ok=True)
            (seed / rel).write_text("# Rules\n")
        self.sh("git", "add", "-A", cwd=seed)
        self.sh("git", "commit", "-q", "-m", "docs", cwd=seed)
        self.sh("git", "push", "-q", "origin", "main", cwd=seed)

    def test_security_docs_in_the_override_win(self):
        self.push_docs("docs/rules.md", "SECURITY.md")
        (self.repo / ".auto-dev.yml").write_text("security_docs: [docs/rules.md]\n")
        self.assertEqual(self.init().returncode, 0)
        self.assertIn("**Security directives:** docs/rules.md\n",
                      (self.dir / "profile.md").read_text())

    def test_an_empty_security_docs_list_turns_them_off(self):
        self.push_docs("SECURITY.md")
        (self.repo / ".auto-dev.yml").write_text("security_docs: []\n")
        self.assertEqual(self.init().returncode, 0)
        self.assertEqual(self.state()["settings"]["security_docs"], [])
        self.assertIn("**Security directives:** none", (self.dir / "profile.md").read_text())

    def test_a_listed_security_doc_that_is_missing_is_dropped_with_a_note(self):
        self.push_docs("docs/rules.md")
        (self.repo / ".auto-dev.yml").write_text(
            "security_docs: [docs/rules.md, docs/gone.md]\n")
        self.assertEqual(self.init().returncode, 0)
        self.assertEqual(self.state()["settings"]["security_docs"], ["docs/rules.md"])
        self.assertIn("**Security directives:** docs/rules.md (not found: docs/gone.md)",
                      (self.dir / "profile.md").read_text())
        self.assertIn("security_docs not found in the worktree: docs/gone.md",
                      json.dumps(self.state()["notes"]))

    def test_checkpoint_events_come_from_the_override(self):
        (self.repo / ".auto-dev.yml").write_text("checkpoint_events: 40\n")
        self.assertEqual(self.init().returncode, 0)
        self.assertEqual(self.state()["settings"]["checkpoint_events"], 40)

    def test_continue_workers_is_on_unless_the_override_turns_it_off(self):
        self.assertEqual(self.init().returncode, 0)
        self.assertIs(self.state()["settings"]["continue_workers"], True)

    def test_continue_workers_false_comes_from_the_override(self):
        (self.repo / ".auto-dev.yml").write_text("continue_workers: false\n")
        self.assertEqual(self.init().returncode, 0)
        self.assertIs(self.state()["settings"]["continue_workers"], False)

    def test_signed_out_gh_stops(self):
        self.script_gh([{"args": ["auth", "status"], "stderr": "not logged in",
                         "exit": 1}])
        r = self.init()
        self.assertEqual(r.returncode, 1)
        self.assertIn("not signed in", r.stderr)
        self.assertFalse(self.worktree.exists())

    def test_gate_without_tests_stops(self):
        (self.repo / ".auto-dev.yml").write_text(
            'setup: ["true"]\ngate:\n  - { kind: lint, command: "true", report: "LINT.md" }\n')
        r = self.autodev("init", "--repo", self.repo, "--slug", "due-dates",
                         "--task", "Add due dates")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("kind: test", r.stderr)
        self.assertFalse(self.worktree.exists())

    def test_unignored_worktree_file_stops(self):
        self.profile.write_text(PROFILE.replace('[".env"]', '["app.local"]'))
        (self.repo / "app.local").write_text("x")
        r = self.init()
        self.assertEqual(r.returncode, 1)
        self.assertIn("not gitignored", r.stderr)
        self.assertFalse((self.worktree / "app.local").exists())

    def test_base_names_the_branch_this_run_is_cut_from_and_opens_its_pr_into(self):
        self.sh("git", "push", "-q", "origin", "main:release-2", cwd=self.repo)
        self.sh("git", "push", "-q", "origin", "main:develop", cwd=self.repo)
        (self.repo / ".auto-dev.yml").write_text("branches:\n  base: develop\n")
        r = self.init("--base", "release-2")  # over branches.base
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        repo = self.state()["repo"]
        self.assertEqual(repo["base"], "release-2")
        self.assertEqual(repo["default_branch"], "main")  # to tell a merge off it
        upstream = self.sh("git", "rev-parse", "origin/release-2", cwd=self.repo).strip()
        cut = self.sh("git", "merge-base", "HEAD", "origin/release-2",
                      cwd=self.worktree).strip()
        self.assertEqual(cut, upstream)

    def test_a_base_origin_lacks_stops_before_any_worktree_naming_where_it_came_from(self):
        r = self.init("--base", "nowhere")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("origin/nowhere does not exist", r.stderr)
        self.assertIn("from --base", r.stderr)
        self.assertFalse(self.worktree.exists())

    def test_the_base_is_fixed_once_the_run_exists(self):
        self.sh("git", "push", "-q", "origin", "main:release-2", cwd=self.repo)
        self.assertEqual(self.init().returncode, 0)
        r = self.init("--base", "release-2")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("the base is fixed for a run: --base release-2 can't change it",
                      r.stderr)
        self.assertEqual(self.init("--base", "main").returncode, 0)  # the same base

    def test_a_base_from_the_override_origin_lacks_says_so(self):
        (self.repo / ".auto-dev.yml").write_text("branches:\n  base: nowhere\n")
        r = self.init()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("from branches.base in .auto-dev.yml", r.stderr)

    def test_override_wins_over_profile(self):
        (self.repo / ".auto-dev.yml").write_text("branches:\n  prefix: feature\n"
                                                 "iteration_budget: 2\n")
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state()["branch"], "feature/due-dates")
        self.assertEqual(self.state()["budget"]["total"], 2)

    def fail_setup(self):
        self.profile.write_text(PROFILE.replace("echo ready > setup-ran.txt", "false"))
        r = self.init()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("exited 1", r.stderr)

    def cont(self, *extra, wait="30"):
        return self.autodev("init", "--continue", self.worktree, "--max-wait", wait,
                            *extra)

    def test_failed_setup_keeps_the_run_open_and_continue_retries(self):
        self.fail_setup()
        state = self.state()
        self.assertEqual(state["init"]["setup"], "failed")
        self.assertEqual(state["phases"]["1"]["status"], "held")
        r = self.autodev("resume", "--repo", self.repo)
        self.assertTrue(r.stdout.startswith(f"RESUME: {self.worktree}"), r.stdout)
        self.assertIn("phase: 1 — Setup", r.stdout)
        self.assertIn("run `next`", r.stdout)
        self.assertNotIn("init --continue", r.stdout)
        self.profile.write_text(PROFILE)
        r = self.cont("--profile", self.profile)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.state()["phases"]["1"]["status"], "done")
        self.assertTrue((self.worktree / "setup-ran.txt").exists())

    def test_continue_reads_a_fixed_override(self):
        self.fail_setup()
        (self.repo / ".auto-dev.yml").write_text(
            'setup: ["echo ready > setup-ran.txt"]\n')
        r = self.cont()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.state()["settings"]["setup"],
                         ["echo ready > setup-ran.txt"])
        self.assertTrue((self.worktree / "setup-ran.txt").exists())
        profile_md = (self.dir / "profile.md").read_text()
        self.assertIn("1. `echo ready > setup-ran.txt`", profile_md)
        self.assertNotIn("`false`", profile_md)

    def test_a_failed_setup_names_auto_dev_continue_not_init(self):
        self.profile.write_text(PROFILE.replace("echo ready > setup-ran.txt", "false"))
        r = self.init()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("auto-dev continue", r.stderr)
        self.assertNotIn("init --continue", r.stderr)
        notes = self.state()["phases"]["1"]["notes"]
        self.assertIn("auto-dev continue", notes)
        self.assertNotIn("init --continue", notes)

    def test_init_records_each_note(self):
        r = self.init("--note", "dropped gate check npx eslint .: never adopted",
                      "--note", "a second note")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        notes = [n["text"] for n in self.state()["notes"]]
        self.assertIn("dropped gate check npx eslint .: never adopted", notes)
        self.assertIn("a second note", notes)
        self.assertIn("dropped gate check npx eslint .: never adopted",
                      (self.dir / "WORK_LOG.md").read_text())

    def test_init_keeps_the_profile_origin(self):
        origin = self.tmp / "origin.json"
        record = {"kind": "saved", "path": "/profiles/acme/app.yml",
                  "dropped": [{"n": 2, "command": "npx eslint ."}]}
        origin.write_text(json.dumps(record))
        r = self.init("--profile-origin", origin)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads((self.dir / "profile-origin.json").read_text()), record)
        self.assertFalse((self.dir / "profile.yml").exists())
        # Nothing init wrote is visible to git.
        self.assertEqual(self.sh("git", "status", "--porcelain", cwd=self.worktree), "")

    def test_a_draft_origin_keeps_the_profile_in_the_run(self):
        origin = self.tmp / "origin.json"
        origin.write_text(json.dumps({"kind": "draft"}))
        r = self.init("--profile-origin", origin)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.dir / "profile.yml").read_text(), PROFILE)

    def test_a_malformed_profile_origin_cannot_run(self):
        origin = self.tmp / "origin.json"
        for text in ("not json", json.dumps({"kind": "elsewhere"}), json.dumps([1])):
            with self.subTest(text=text):
                origin.write_text(text)
                r = self.init("--profile-origin", origin)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("--profile-origin", r.stderr)
                self.assertFalse(self.worktree.exists())

    def test_dead_setup_runner_is_restarted(self):
        self.assertEqual(self.init().returncode, 0)
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        state = self.state()
        state["init"].update(setup="pending", setup_pid=gone.pid)
        state["phases"]["1"]["status"] = "in-progress"
        self.write_state(state)
        (self.dir / "setup.json").unlink()
        (self.worktree / "setup-ran.txt").unlink()
        r = self.cont(wait="5")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("setup runner stopped without a result", r.stderr)
        self.assertEqual(self.state()["init"]["setup"], "failed")
        r = self.cont()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.worktree / "setup-ran.txt").exists())

    def test_setup_runner_error_still_writes_a_result(self):
        self.assertEqual(self.init().returncode, 0)
        state = self.state()
        state["init"]["setup"] = "pending"
        state["settings"]["setup"] = 5  # not a list: the runner raises
        self.write_state(state)
        (self.dir / "setup.json").unlink()
        self.autodev("_run-setup", self.dir)
        result = json.loads((self.dir / "setup.json").read_text())
        self.assertEqual(result["status"], "failed")
        self.assertIn("TypeError", result["error"])
        r = self.cont(wait="5")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("setup runner failed", r.stderr)

    def test_same_slug_for_another_task_stops(self):
        self.assertEqual(self.init().returncode, 0)
        before = (self.dir / "state.json").read_text()
        r = self.init(task="Rename the settings page")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("slug due-dates is already used by another run", r.stderr)
        self.assertEqual((self.dir / "state.json").read_text(), before)
        self.assertEqual(self.init().returncode, 0)  # the same task reattaches

    def test_failure_after_worktree_add_removes_it(self):
        self.profile.write_text(PROFILE.replace('[".env"]', '["app.ts"]'))
        (self.repo / "app.ts").write_text("export const one = 2;\n")
        r = self.init()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("not gitignored", r.stderr)
        self.assertFalse(self.worktree.exists())
        self.assertEqual(self.sh("git", "branch", "--list", "feat/due-dates",
                                 cwd=self.repo), "")
        self.assertEqual((self.repo / "app.ts").read_text(), "export const one = 2;\n")
        self.profile.write_text(PROFILE)
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.worktree / "app.ts").read_text(),
                         "export const one = 1;\n")

    def test_a_staging_branch_on_origin_is_ignored(self):
        self.sh("git", "push", "-q", "origin", "main:staging", cwd=self.repo)
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("staging", r.stdout.lower())
        state = self.state()
        self.assertNotIn("staging", state["repo"])
        self.assertNotIn("staging", json.dumps(state).lower())
        self.assertNotIn("staging", (self.dir / "profile.md").read_text().lower())

    def test_worktree_path_taken_stops(self):
        self.worktree.mkdir()
        r = self.init()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("already exists", r.stderr)

    def test_no_profile_cannot_run(self):
        r = self.autodev("init", "--repo", self.repo, "--slug", "due-dates",
                         "--task", "Add due dates")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("no profile", r.stderr)
        self.assertFalse(self.worktree.exists())

    def test_missing_setup_tool_is_reported(self):
        self.profile.write_text(PROFILE.replace("echo ready > setup-ran.txt",
                                                "no-such-tool-xyz install"))
        r = self.init()
        self.assertEqual(r.returncode, 1)
        self.assertIn("not found (exit 127)", r.stderr)

    def test_slow_setup_returns_3_then_continue_waits(self):
        self.profile.write_text(PROFILE.replace("echo ready > setup-ran.txt",
                                                "sleep 2"))
        r = self.autodev("init", "--repo", self.repo, "--slug", "due-dates",
                         "--task", "Add due dates", "--profile", self.profile,
                         "--max-wait", "0")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("SETUP-RUNNING", r.stdout)
        r = self.autodev("init", "--continue", self.worktree, "--max-wait", "30")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_bad_slug_cannot_run(self):
        r = self.autodev("init", "--repo", self.repo, "--slug", "Due Dates",
                         "--task", "x", "--profile", self.profile)
        self.assertEqual(r.returncode, 2)

    def test_declared_sensitive_paths_reach_profile_md_and_the_settings(self):
        self.profile.write_text(
            PROFILE + 'sensitive_paths: ["src/middleware.ts", "src/users/**"]\n')
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("- **Sensitive paths:** `src/middleware.ts`, `src/users/**`\n",
                      (self.dir / "profile.md").read_text())
        self.assertEqual(self.state()["settings"]["sensitive_paths"],
                         ["src/middleware.ts", "src/users/**"])

    def test_the_override_s_sensitive_paths_replace_the_profile_s(self):
        self.profile.write_text(
            PROFILE + 'sensitive_paths: ["src/middleware.ts", "src/users/**"]\n')
        (self.repo / ".auto-dev.yml").write_text('sensitive_paths: ["api/guard.ts"]\n')
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("- **Sensitive paths:** `api/guard.ts`\n",
                      (self.dir / "profile.md").read_text())
        self.assertEqual(self.state()["settings"]["sensitive_paths"], ["api/guard.ts"])

    def test_a_profile_without_sensitive_paths_reads_none_declared(self):
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("- **Sensitive paths:** none declared\n",
                      (self.dir / "profile.md").read_text())
        self.assertEqual(self.state()["settings"]["sensitive_paths"], [])

    def test_held_back_checks_are_off_unless_the_profile_turns_them_on(self):
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIs(self.state()["settings"]["held_back_checks"], False)
        # With it off, profile.md, which every worker reads, says nothing of it.
        self.assertNotRegex((self.dir / "profile.md").read_text().lower(), "held|experiment")
        self.assertNotIn("held_back", self.state())
        self.assertFalse((self.dir / "held-back").exists())

    def test_a_new_run_drops_held_back_checks_an_earlier_run_left_for_its_worktree(self):
        key = hashlib.sha256(str(self.worktree).encode("utf-8")).hexdigest()[:8]
        left = (Path(self.env["AUTO_DEV_HELD_BACK_DIR"]) / "app"
                / f"feat-due-dates-{key}")
        (left / "checks").mkdir(parents=True)
        (left / "HELD_BACK.md").write_text("an earlier run's\n")
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(left.exists())

    def test_the_profile_turns_held_back_checks_on(self):
        self.profile.write_text(PROFILE + "held_back_checks: true\n")
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIs(self.state()["settings"]["held_back_checks"], True)
        self.assertIn("- **Held-back checks:** on — an experiment (`held_back_checks: "
                      "true`)\n", (self.dir / "profile.md").read_text())

    def test_the_override_turns_a_profile_s_held_back_checks_off(self):
        self.profile.write_text(PROFILE + "held_back_checks: true\n")
        (self.repo / ".auto-dev.yml").write_text("held_back_checks: false\n")
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIs(self.state()["settings"]["held_back_checks"], False)
        self.assertNotIn("Held-back", (self.dir / "profile.md").read_text())

    def test_the_profile_s_property_testing_library_reaches_profile_md(self):
        self.profile.write_text(PROFILE + 'property_testing: "prop-lib"\n')
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("- **Property testing:** `prop-lib`\n",
                      (self.dir / "profile.md").read_text())

    def test_the_override_s_none_turns_the_profile_s_property_testing_off(self):
        self.profile.write_text(PROFILE + 'property_testing: "prop-lib"\n')
        (self.repo / ".auto-dev.yml").write_text("property_testing: None\n")
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("- **Property testing:** none — `property_testing: none`\n",
                      (self.dir / "profile.md").read_text())

    RECIPE = ('run_recipe:\n  start: "npm run dev"\n  ready: "node scripts/ready.js"\n'
              '  exercise:\n    address: "http://localhost:3000"\n'
              '    request: "node scripts/request.js <args>"\n')

    def test_the_profile_s_run_recipe_reaches_state_and_profile_md(self):
        self.profile.write_text(PROFILE + self.RECIPE)
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("- **Run recipe:** start `npm run dev` · ready `node scripts/ready.js` "
                      "· address `http://localhost:3000` · request `node "
                      "scripts/request.js <args>`\n", (self.dir / "profile.md").read_text())
        self.assertEqual(self.state()["settings"]["run_recipe"]["start"], "npm run dev")

    def test_the_override_s_none_turns_the_profile_s_run_recipe_off(self):
        self.profile.write_text(PROFILE + self.RECIPE)
        (self.repo / ".auto-dev.yml").write_text("run_recipe: none\n")
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("- **Run recipe:** none — `run_recipe: none`\n",
                      (self.dir / "profile.md").read_text())
        self.assertEqual(self.state()["settings"]["run_recipe"], "none")

    def test_a_profile_without_a_run_recipe_reads_none(self):
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("- **Run recipe:** none — none in profile\n",
                      (self.dir / "profile.md").read_text())
        self.assertIsNone(self.state()["settings"]["run_recipe"])

    def test_a_run_recipe_in_auto_dev_yml_stops_init(self):
        # The repo's file can turn a recipe off, never supply one.
        (self.repo / ".auto-dev.yml").write_text(self.RECIPE)
        r = self.init()
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("may only turn the recipe off", r.stdout + r.stderr)
        self.assertFalse(self.dir.exists())

    def test_a_malformed_run_recipe_stops_init(self):
        self.profile.write_text(PROFILE + 'run_recipe:\n  start: "npm run dev"\n')
        r = self.init()
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("run_recipe", r.stdout + r.stderr)
        self.assertFalse(self.dir.exists())

    def test_old_code_runs_is_on_unless_the_profile_or_the_override_says_false(self):
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIs(self.state()["settings"]["old_code_runs"], True)
        self.assertIn("- **Old-code runs:** on\n", (self.dir / "profile.md").read_text())

    def test_the_app_s_output_is_published_unless_the_profile_or_override_says_no(self):
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIs(self.state()["settings"]["publish_app_output"], True)
        self.assertIn("- **App output in the PR:** shown\n",
                      (self.dir / "profile.md").read_text())

    def test_the_override_keeps_the_app_s_output_out_of_the_pr(self):
        (self.repo / ".auto-dev.yml").write_text("publish_app_output: false\n")
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIs(self.state()["settings"]["publish_app_output"], False)
        self.assertIn("- **App output in the PR:** not shown — `publish_app_output: "
                      "false`\n", (self.dir / "profile.md").read_text())

    def test_the_override_turns_old_code_runs_off(self):
        (self.repo / ".auto-dev.yml").write_text("old_code_runs: false\n")
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIs(self.state()["settings"]["old_code_runs"], False)
        self.assertIn("- **Old-code runs:** off — `old_code_runs: false`\n",
                      (self.dir / "profile.md").read_text())

    def test_a_profile_without_pr_conventions_keeps_the_defaults(self):
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = (self.dir / "profile.md").read_text()
        for line in ("- **Commit format:** Conventional Commits — none in profile\n",
                     "- **PR title:** the commit's subject — none in profile\n",
                     ("- **PR body:** template none; the evidence under the template's "
                      "testing section, else `Verification`\n"),
                     "- **PR guidance:** none\n"):
            self.assertIn(line, text)
        settings = self.state()["settings"]
        self.assertEqual((settings["commit_format"], settings["pr_body"],
                          settings["pr_guidance"]), ("", {}, []))

    def test_the_pr_conventions_reach_profile_md_and_the_repo_s_file_wins(self):
        rules = self.tmp / "pr-skill.md"
        rules.write_text("Write titles in the imperative.\n")
        self.profile.write_text(PROFILE + (
            'commit_format: "<area>: <summary>, e.g. todos: add due dates"\n'
            'pr_title_format: "[<area>] <summary>"\n'
            'pr_title_check: "node scripts/check-title.js <title>"\n'  # no longer used
            'pr_body:\n  evidence_heading: "Proof"\n  sections: ["What", "Why"]\n'
            f'pr_guidance: ["{rules}", "docs/gone.md"]\n'))
        (self.repo / ".auto-dev.yml").write_text('commit_format: "<summary> (#<ticket>)"\n')
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = (self.dir / "profile.md").read_text()
        for line in ("- **Commit format:** <summary> (#<ticket>)\n",
                     "- **PR title:** [<area>] <summary>\n",
                     ("- **PR body:** template none; sections of the repo's recent PRs: "
                      "What, Why; the evidence under `Proof`\n"),
                     f"- **PR guidance:** `{rules}` (not found: docs/gone.md)\n"):
            self.assertIn(line, text)
        self.assertEqual(self.state()["settings"]["pr_title_format"], "[<area>] <summary>")
        self.assertNotIn("pr_title_check", self.state()["settings"])
        self.assertNotIn("title check", text)

    def test_a_profile_without_property_testing_reads_none(self):
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("- **Property testing:** none — none in profile\n",
                      (self.dir / "profile.md").read_text())

    def init_with_test_check(self, forms):
        """Create the run from a profile whose only check is the test check with `forms`."""
        self.profile.write_text(PROFILE.replace('report: "TEST.md" }',
                                                f'report: "TEST.md", {forms} }}'))
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return (self.dir / "profile.md").read_text()

    def test_profile_md_shows_the_test_id_form_and_sends_the_gate_through_run_gate(self):
        profile = self.init_with_test_check('files: "run-tests <files>", tests: '
                                            '"run-tests <tests>", tests_example: '
                                            '"todos.ShipTest"')
        self.assertIn("| 1 | test | `true` | `TEST.md` | `run-tests <files>` | "
                      "`run-tests <tests>` (e.g. `todos.ShipTest`) |", profile)
        how_to = profile.split("## Quality gate", 1)[1].split("\n| # |", 1)[0]
        self.assertIn("run gate <n>", how_to)
        self.assertIn("run test", how_to)
        self.assertIn("--files <path> …", how_to)
        self.assertIn("--tests <id> …", how_to)
        self.assertNotIn("(the test check: `run test --dir <artifact dir>`)", profile)
        check = self.state()["settings"]["gate"][0]
        self.assertEqual(check.get("tests"), "run-tests <tests>")
        self.assertEqual(check.get("tests_example"), "todos.ShipTest")

    def test_profile_md_shows_none_for_a_check_with_no_test_id_form(self):
        profile = self.init_with_test_check('files: "run-tests <files>"')
        self.assertIn("| 1 | test | `true` | `TEST.md` | `run-tests <files>` | none |",
                      profile)

    def test_profile_md_shows_a_one_id_test_form_with_its_example(self):
        profile = self.init_with_test_check('files: "run-tests <files>", tests: '
                                            '"run-tests -t <test> --verbose", '
                                            'tests_example: "deletes one"')
        self.assertIn("| `run-tests <files>` | `run-tests -t <test> --verbose` "
                      "(e.g. `deletes one`) |", profile)

    def test_profile_md_shows_a_test_id_form_without_an_example_bare(self):
        profile = self.init_with_test_check('files: "run-tests <files>", tests: '
                                            '"run-tests <tests>"')
        self.assertIn("| `run-tests <files>` | `run-tests <tests>` |\n", profile)
        self.assertNotIn("(e.g.", profile)

    def quality_gate_paragraph(self):
        r = self.init()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        profile = (self.dir / "profile.md").read_text()
        return profile, profile.split("## Quality gate", 1)[1].split("\n| # |", 1)[0]

    def test_profile_md_says_the_gate_runs_test_checks_on_the_change_s_tests_when_ci_is_watched(
            self):
        _, paragraph = self.quality_gate_paragraph()
        self.assertTrue("only on the change's tests when CI is watched"
                        in " ".join(paragraph.split()),
                        "profile.md's Quality gate paragraph doesn't say the gate runs test "
                        "checks only on the change's tests when CI is watched")

    def test_profile_md_ties_the_one_full_run_to_a_gate_with_one_test_check(self):
        _, paragraph = self.quality_gate_paragraph()
        flat = " ".join(paragraph.split())
        self.assertIn("only on the change's tests when CI is watched", flat)
        self.assertIn("a gate's one test check only on the change's tests when CI is "
                      "watched: then CI is the one full run of the test suite", flat)
        self.assertIn("the gate has two or more test checks, the quality gate runs every "
                      "check whole, test checks too", flat)
        self.assertNotIn("(every check whole when it isn't, or when the gate has two or more "
                         "test checks): CI is the one full run", flat)

    def test_profile_md_names_the_coder_s_run_line_for_a_check_the_gate_found_failing(self):
        _, paragraph = self.quality_gate_paragraph()
        flat = " ".join(paragraph.split())
        self.assertIn("except in a correction after a quality gate that found a test check "
                      "failing: its brief then gives that check its run line", flat)

    def test_profile_md_gives_a_test_check_the_user_signed_off_no_run_line(self):
        _, paragraph = self.quality_gate_paragraph()
        self.assertIn("a test check the user signed off failing at a red-gate stop gets no "
                      "run line", " ".join(paragraph.split()))

    def test_profile_md_no_longer_says_the_gate_runs_every_check_the_test_check_included(self):
        profile, _ = self.quality_gate_paragraph()
        self.assertFalse("the quality gate runs every check, the test check included"
                         in " ".join(profile.lower().split()),
                         "profile.md still says the quality gate runs every check, the test "
                         "check included")


class ResumeTest(RunCase):
    def resume(self, *extra):
        return self.autodev("resume", "--repo", self.repo, *extra)

    def test_no_runs_and_no_task_asks(self):
        r = self.resume()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("ASK"), r.stdout)

    def test_a_task_with_no_run_starts_fresh(self):
        self.assertEqual(self.init().returncode, 0)
        r = self.resume("--task", "Rename the settings page")
        self.assertTrue(r.stdout.startswith("FRESH"), r.stdout)

    def test_the_one_open_run_resumes(self):
        self.assertEqual(self.init().returncode, 0)
        for extra in ((), ("--task", "Add due dates to todos")):
            r = self.resume(*extra)
            self.assertTrue(r.stdout.startswith(f"RESUME: {self.worktree}"), r.stdout)
            self.assertIn("phase: 2 — Plan", r.stdout)
            self.assertIn("stage: Plan", r.stdout)
        self.assertIn("runbook: references/plan.md", r.stdout)

    def two_runs(self):
        self.assertEqual(self.init().returncode, 0)
        r = self.autodev("init", "--repo", self.repo, "--slug", "dark-mode",
                         "--task", "Add a dark mode", "--profile", self.profile,
                         "--max-wait", "30")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return self.tmp / "app-dark-mode"

    def test_several_open_runs_ask_from_the_main_checkout(self):
        self.two_runs()
        r = self.resume()
        self.assertTrue(r.stdout.startswith("ASK"), r.stdout)

    def test_inside_a_runs_worktree_that_run_resumes(self):
        other = self.two_runs()
        for tree in (other, other / "sub"):  # its root or a folder in it
            tree.mkdir(exist_ok=True)
            r = self.autodev("resume", "--repo", tree)
            self.assertTrue(r.stdout.startswith(f"RESUME: {other}"), r.stdout)
        # A finished run where the session started is reported, not skipped.
        self.autodev("gate", "jira", "stop", "--dir", other / ".auto-dev")
        r = self.autodev("resume", "--repo", other)
        self.assertTrue(r.stdout.startswith(f"FINISHED: {other}"), r.stdout)
        # A named task still wins over where the session started.
        r = self.autodev("resume", "--repo", other, "--task", "Add due dates to todos")
        self.assertTrue(r.stdout.startswith(f"RESUME: {self.worktree}"), r.stdout)

    def test_near_miss_asks(self):
        self.assertEqual(self.init().returncode, 0)
        r = self.resume("--task", "due dates")
        self.assertTrue(r.stdout.startswith("ASK"), r.stdout)

    def test_stopped_run_is_finished(self):
        self.assertEqual(self.init().returncode, 0)
        self.autodev("gate", "jira", "stop", "--dir", self.dir)
        r = self.resume("--task", "Add due dates to todos")
        self.assertTrue(r.stdout.startswith("FINISHED"), r.stdout)

    def test_unreadable_state_is_an_error(self):
        self.assertEqual(self.init().returncode, 0)
        (self.dir / "state.json").write_text("{")
        for extra in ((), ("--task", "Add due dates to todos")):
            r = self.resume(*extra)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertIn(f"ERROR: the run in {self.worktree} is unreadable", r.stderr)

    def test_3x_ledger_is_old_version(self):
        old = self.tmp / "app-old"
        self.sh("git", "worktree", "add", "-q", str(old), "-b", "feat/old", cwd=self.repo)
        (old / ".auto-dev").mkdir()
        (old / ".auto-dev" / "WORK_LOG.md").write_text(
            "# Work Log\n\n- **Task:** Fix the expiry message\n"
            "- **Ticket:** none — fix the expiry message\n\n## Phase status\n")
        r = self.resume()
        self.assertTrue(r.stdout.startswith(f"OLD-VERSION: {old}"), r.stdout)
        r = self.resume("--task", "Fix the expiry message")
        self.assertTrue(r.stdout.startswith("OLD-VERSION"), r.stdout)

    def test_a_run_whose_setup_failed_is_told_to_run_next(self):
        self.profile.write_text(PROFILE.replace("echo ready > setup-ran.txt", "false"))
        r = self.init()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        r = self.resume()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = [ln.strip() for ln in r.stdout.splitlines()]
        self.assertEqual(lines[0], f"RESUME: {self.worktree}", r.stdout)
        self.assertIn("phase: 1 — Setup", lines, r.stdout)
        self.assertIn("setup: failed", lines, r.stdout)
        actions = [ln for ln in lines if ln.startswith("action:")]
        self.assertEqual(len(actions), 1, r.stdout)
        self.assertIn("next", actions[0], r.stdout)
        self.assertFalse([ln for ln in lines if "init --continue" in ln], r.stdout)


class AdoptWorktreeTest(RunCase):
    """`init` run from a worktree the user made uses it instead of a new one."""

    def make_worktree(self, *how):
        self.mine = self.tmp / "app-mine"
        self.sh("git", "fetch", "-q", "origin", cwd=self.repo)
        self.sh("git", "worktree", "add", "-q", str(self.mine), *how, "origin/main",
                cwd=self.repo)
        self.dir = self.mine / ".auto-dev"

    def init_here(self, task="Add due dates to todos"):
        return self.autodev("init", "--repo", self.mine, "--slug", "due-dates",
                            "--task", task, "--profile", self.profile,
                            "--max-wait", "30")

    def test_runs_in_the_worktree_and_keeps_its_branch(self):
        self.make_worktree("-b", "my-branch")
        r = self.init_here()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"INIT: {self.mine}", r.stdout)
        self.assertFalse(self.worktree.exists())  # no ../app-due-dates
        self.assertFalse((self.tmp / "app-mine-due-dates").exists())
        state = self.state()
        self.assertEqual(state["worktree"], str(self.mine))
        self.assertEqual(state["branch"], "my-branch")
        self.assertEqual(state["repo"]["main_checkout"], str(self.mine))
        self.assertEqual((self.mine / ".env").read_text(), "SECRET=1\n")  # seeded
        self.assertTrue((self.mine / "setup-ran.txt").exists())
        self.assertIn("worktree the user made", json.dumps(state["notes"]))
        self.assertEqual(self.sh("git", "status", "--porcelain", cwd=self.mine), "")
        r = self.autodev("resume", "--repo", self.repo)
        self.assertTrue(r.stdout.startswith(f"RESUME: {self.mine}"), r.stdout)

    def test_keeps_a_seeded_file_already_there(self):
        self.make_worktree("-b", "my-branch")
        (self.mine / ".env").write_text("MINE=1\n")
        self.assertEqual(self.init_here().returncode, 0)
        self.assertEqual((self.mine / ".env").read_text(), "MINE=1\n")

    def test_detached_head_gets_a_branch_at_the_same_commit(self):
        self.make_worktree("--detach")
        head = self.sh("git", "rev-parse", "HEAD", cwd=self.mine)
        r = self.init_here()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.state()["branch"], "feat/due-dates")
        self.assertEqual(self.sh("git", "symbolic-ref", "--short", "HEAD",
                                 cwd=self.mine), "feat/due-dates\n")
        self.assertEqual(self.sh("git", "rev-parse", "HEAD", cwd=self.mine), head)

    def test_commits_already_on_the_branch_are_noted(self):
        self.make_worktree("-b", "my-branch")
        (self.mine / "extra.ts").write_text("export const two = 2;\n")
        self.sh("git", "add", "-A", cwd=self.mine)
        self.sh("git", "commit", "-q", "-m", "start", cwd=self.mine)
        self.assertEqual(self.init_here().returncode, 0)
        self.assertIn("my-branch already holds 1 commit(s) not on origin/main",
                      json.dumps(self.state()["notes"]))

    def test_uncommitted_changes_stop(self):
        self.make_worktree("-b", "my-branch")
        (self.mine / "app.ts").write_text("export const one = 3;\n")
        r = self.init_here()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("uncommitted changes", r.stderr)
        self.assertFalse(self.dir.exists())
        self.assertEqual((self.mine / "app.ts").read_text(), "export const one = 3;\n")

    def test_failure_keeps_the_worktree_and_drops_a_created_branch(self):
        self.make_worktree("--detach")
        self.profile.write_text(PROFILE.replace('[".env"]', '["app.ts"]'))
        r = self.init_here()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("not gitignored", r.stderr)
        self.assertTrue((self.mine / "app.ts").exists())
        self.assertFalse(self.dir.exists())
        self.assertEqual(self.sh("git", "branch", "--list", "feat/due-dates",
                                 cwd=self.repo), "")
        self.profile.write_text(PROFILE)
        self.assertEqual(self.init_here().returncode, 0)

    def test_rerun_reattaches_and_another_task_stops(self):
        self.make_worktree("-b", "my-branch")
        self.assertEqual(self.init_here().returncode, 0)
        self.assertEqual(self.init_here().returncode, 0)  # the same task reattaches
        r = self.init_here(task="Rename the settings page")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("already holds another task's run", r.stderr)

    def test_a_worktree_on_the_base_branch_gets_a_new_one(self):
        self.sh("git", "switch", "-q", "--detach", cwd=self.repo)  # frees main
        self.mine = self.tmp / "home"
        self.sh("git", "worktree", "add", "-q", str(self.mine), "main", cwd=self.repo)
        r = self.init_here()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        new = self.tmp / "home-due-dates"
        self.assertIn(f"INIT: {new}", r.stdout)
        self.assertNotIn("adopted", r.stdout)
        self.assertFalse((self.mine / ".auto-dev").exists())

    def test_a_worktree_on_the_default_branch_is_not_adopted(self):
        # The base is `develop`; a worktree on `main` (the default) is not the
        # run's branch either: pushing to it would push to main.
        self.sh("git", "push", "-q", "origin", "main:develop", cwd=self.repo)
        self.sh("git", "switch", "-q", "--detach", cwd=self.repo)  # frees main
        self.mine = self.tmp / "home"
        self.sh("git", "worktree", "add", "-q", str(self.mine), "main", cwd=self.repo)
        self.sh("git", "config", "core.excludesFile", str(self.tmp / "ignore"),
                cwd=self.mine)
        (self.tmp / "ignore").write_text(".auto-dev.yml\n")
        (self.mine / ".auto-dev.yml").write_text("branches:\n  base: develop\n")
        r = self.init_here()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"INIT: {self.tmp / 'home-due-dates'}", r.stdout)
        self.assertFalse((self.mine / ".auto-dev").exists())

    def test_init_says_it_adopted_and_counts_commits_ahead(self):
        self.make_worktree("-b", "my-branch")
        (self.mine / "extra.ts").write_text("export const two = 2;\n")
        self.sh("git", "add", "-A", cwd=self.mine)
        self.sh("git", "commit", "-q", "-m", "start", cwd=self.mine)
        r = self.init_here()
        self.assertIn("adopted: yes", r.stdout)
        self.assertIn("ahead: 1", r.stdout)

    def test_a_stray_auto_dev_dir_stops(self):
        self.make_worktree("-b", "my-branch")
        (self.mine / ".auto-dev").mkdir()
        (self.mine / ".auto-dev" / ".gitignore").write_text("*\n")
        r = self.init_here()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("holds no run this auto-dev can", r.stderr)

    def test_unrelated_history_stops(self):
        self.make_worktree("-b", "my-branch")
        self.sh("git", "switch", "-q", "--orphan", "lonely", cwd=self.mine)
        self.sh("git", "commit", "-q", "--allow-empty", "-m", "alone", cwd=self.mine)
        r = self.init_here()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("shares no history with origin/main", r.stderr)
        self.assertFalse(self.dir.exists())

    def test_a_missing_base_on_origin_stops(self):
        self.make_worktree("-b", "my-branch")
        self.sh("git", "config", "core.excludesFile", str(self.tmp / "ignore"),
                cwd=self.mine)
        (self.tmp / "ignore").write_text(".auto-dev.yml\n")
        (self.mine / ".auto-dev.yml").write_text("branches:\n  base: nowhere\n")
        r = self.init_here()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("origin/nowhere does not exist", r.stderr)

    def test_cleanup_never_removes_the_users_worktree(self):
        self.make_worktree("-b", "my-branch")
        self.assertEqual(self.init_here().returncode, 0)
        r = self.autodev("cleanup-worktree", "--dir", self.dir)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("user's own worktree", r.stdout + r.stderr)
        self.assertTrue(self.mine.exists())


class StateCommandsTest(RunCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.init().returncode, 0)

    def cmd(self, *args):
        return self.autodev(*args, "--dir", self.dir)

    def test_budget_spends_once_per_id_and_refuses_at_zero(self):
        state = self.state()
        state["budget"].update(total=2, remaining=2)
        self.write_state(state)
        r = self.cmd("budget", "spend", "--id", "p5-r1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("1 of 2 left", r.stdout)
        r = self.cmd("budget", "spend", "--id", "p5-r1")
        self.assertIn("ALREADY-SPENT", r.stdout)
        self.assertEqual(self.state()["budget"]["remaining"], 1)
        self.assertEqual(self.cmd("budget", "spend", "--id", "p5-r2").returncode, 0)
        r = self.cmd("budget", "spend", "--id", "6a-r1")
        self.assertEqual(r.returncode, 3)
        self.assertIn("EXHAUSTED", r.stdout)
        self.assertEqual(self.state()["budget"]["remaining"], 0)
        self.assertEqual([s["id"] for s in self.state()["budget"]["spends"]],
                         ["p5-r1", "p5-r2"])
        # One counter: there is no consumer to name any more.
        self.assertEqual(self.cmd("budget", "spend", "--consumer", "3", "--id",
                                  "x").returncode, 2)
        self.assertIn("(0 remaining)", (self.dir / "WORK_LOG.md").read_text())

    def test_budget_raise_only_after_a_budget_stop(self):
        r = self.cmd("budget", "raise", "--by", "2")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("not stopped on the budget", r.stderr + r.stdout)
        state = self.state()
        state["budget"].update(total=2, remaining=0,
                               stopped={"seq": 4, "what": "no round left for a correction"})
        self.write_state(state)
        for by in ("0", "11"):
            self.assertEqual(self.cmd("budget", "raise", "--by", by).returncode, 1, by)
        self.assertEqual(self.cmd("budget", "raise").returncode, 1)
        self.assertEqual(self.state()["budget"]["remaining"], 0)
        r = self.cmd("budget", "raise", "--by", "3")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("3 of 5 left", r.stdout)
        budget = self.state()["budget"]
        self.assertEqual((budget["total"], budget["remaining"]), (5, 3))
        self.assertNotIn("stopped", budget)
        self.assertIn("(3 remaining)", (self.dir / "WORK_LOG.md").read_text())

    def test_budget_raise_keeps_the_pr_gate_s_call(self):
        state = self.state()
        state["budget"].update(remaining=0, stopped={"seq": 30, "what": "x"})
        state["phase6"] = {"commit_seq": 20, "exhausted": {"seq": 15, "open": ["x"]}}
        self.write_state(state)
        self.assertEqual(self.cmd("budget", "raise", "--by", "1").returncode, 0)
        self.assertIn("exhausted", self.state()["phase6"])  # the ready gate's call stands
        self.assertIn("ran out (x)", (self.dir / "WORK_LOG.md").read_text())

    def test_mark_records_a_triage_answer(self):
        r = self.cmd("mark", "triage-S2", "--value", "separate")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.state()["marks"]["triage-S2"]["value"], "separate")
        self.assertIn("triage, S2: separate", (self.dir / "WORK_LOG.md").read_text())
        self.assertEqual(self.cmd("mark", "triage-S2", "--value", "fix").returncode, 1)
        self.assertEqual(self.cmd("mark", "no-such-step").returncode, 1)

    def test_hold_and_stop_are_different_states(self):
        r = self.cmd("gate", "pr", "hold", "--reason", "waiting on design")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.state()["phases"]["6"]["status"], "held")
        self.assertIn("| 6 | Ship | blocked | held", (self.dir / "WORK_LOG.md").read_text())
        self.cmd("gate", "pr", "proceed")
        self.assertEqual(self.state()["phases"]["6"]["status"], "in-progress")
        self.cmd("gate", "main", "stop")
        self.assertEqual(self.state()["phases"]["6"]["status"], "stopped")

    def test_gate_refuses_a_choice_it_does_not_offer(self):
        r = self.cmd("gate", "pr", "skip")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.state()["gates"], [])

    def test_the_deviation_gate_is_gone(self):
        for args in (("deviation", "accept", "--condition", "4"),
                     ("pr", "proceed", "--condition", "4")):
            with self.subTest(args):
                self.assertNotEqual(self.cmd("gate", *args).returncode, 0)
        self.assertEqual(self.state()["gates"], [])

    def test_the_staging_gate_and_mark_are_gone(self):
        r = self.cmd("gate", "staging", "proceed")
        self.assertNotEqual(r.returncode, 0)
        r = self.cmd("mark", "staging-ci", "--value", "green")
        self.assertNotEqual(r.returncode, 0)
        state = self.state()
        self.assertEqual(state["gates"], [])
        self.assertNotIn("staging-ci", state.get("marks") or {})

    def test_handoff_names_the_next_session(self):
        for n in (2, 3):
            self.cmd("phase", str(n), "done")
        r = self.cmd("handoff", "--assumption", "dates are UTC")
        self.assertEqual(r.returncode, 0, r.stderr)
        text = (self.dir / "HANDOFF.md").read_text()
        self.assertIn(f"Re-enter with: `cd {self.worktree}`", text)
        self.assertIn("Phase 4 — Build", text)
        self.assertIn("- dates are UTC", text)
        self.assertIn("auto-dev continue", r.stdout)
        self.assertNotIn("opus", r.stdout + text)  # no model-switch advice
        self.assertIn("Task: Add due dates to todos", text)
        self.assertIn("Pick up at: say `auto-dev continue`; `next` decides the step", text)
        self.assertNotIn("start of Phase", text)
        # a resumed Build stage reads HANDOFF.md and nothing else in .auto-dev/ but the profile
        opened = text.split("## Files you may open\n", 1)[1].split("\n\n", 1)[0]
        self.assertEqual(opened, f"- {self.dir / 'profile.md'}")

    def test_handoff_refuses_a_finished_run(self):
        for n in range(2, 7):
            self.cmd("phase", str(n), "done")
        self.assertEqual(self.cmd("handoff").returncode, 1)

    def test_state_that_is_not_an_object_cannot_run(self):
        for text in ("null", "[]", '"x"'):
            (self.dir / "state.json").write_text(text)
            r = self.cmd("show")
            self.assertEqual(r.returncode, 2, text + r.stdout + r.stderr)
            self.assertIn("not a state object", r.stderr)

    def test_show_prints_the_ask_on_one_line_only_when_there_is_one(self):
        state = self.state()
        state["task"]["ask"] = ""
        self.write_state(state)
        self.assertNotIn("ask:", self.cmd("show").stdout)
        state["task"]["ask"] = "Add due dates\n  to todos"
        self.write_state(state)
        self.assertIn("  ask: Add due dates to todos\n", self.cmd("show").stdout)

    def test_json_output(self):
        r = self.cmd("show", "--json")
        self.assertEqual(json.loads(r.stdout)["result"], "STATE")

    def ready_gate_with_findings_open(self):
        """The ready-for-review gate's state when a review pass left a must-fix
        finding open with no round to correct it: every round spent, and no
        budget stop."""
        state = self.state()
        state["budget"].update(total=4, remaining=0)
        state["budget"].pop("stopped", None)
        state["phase6"] = {"commit_seq": 20, "verified_sha": "0" * 40,
                           "exhausted": {"seq": 25, "open": ["review/pass-1/corrections.md"]}}
        self.write_state(state)

    def test_budget_raise_adds_a_round_at_a_ready_gate_with_findings_open(self):
        self.ready_gate_with_findings_open()
        r = self.cmd("budget", "raise", "--by", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("RAISED: 1 of 5 left", r.stdout)
        budget = self.state()["budget"]
        self.assertEqual((budget["total"], budget["remaining"]), (5, 1))

    def test_budget_raise_is_refused_at_a_ready_gate_with_nothing_open_or_once_marked_ready(
            self):
        state = self.state()
        state["budget"].update(total=4, remaining=0)
        state["phase6"] = {"commit_seq": 20, "verified_sha": "0" * 40}
        self.write_state(state)
        budget = self.state()["budget"]
        r = self.cmd("budget", "raise", "--by", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("not stopped on the budget", r.stdout + r.stderr)
        self.assertEqual(self.state()["budget"], budget)
        self.ready_gate_with_findings_open()
        self.assertEqual(self.cmd("mark", "pr-ready").returncode, 0)
        budget = self.state()["budget"]
        r = self.cmd("budget", "raise", "--by", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("not stopped on the budget", r.stdout + r.stderr)
        self.assertEqual(self.state()["budget"], budget)

    def test_a_round_added_at_the_ready_gate_clears_its_call_and_is_noted(self):
        self.ready_gate_with_findings_open()
        r = self.cmd("budget", "raise", "--by", "2", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("starts the correction for what is open", r.stdout)
        state = self.state()
        self.assertNotIn("exhausted", state["phase6"])  # the pass's findings get a round
        self.assertEqual([x["by"] for x in state["budget"]["raises"]], [2])
        log = (self.dir / "WORK_LOG.md").read_text()
        self.assertIn("at the ready-for-review gate", log)
        self.assertIn("review/pass-1/corrections.md", log)
        # Once cleared, a second raise has no gate call to answer.
        self.assertEqual(self.cmd("budget", "raise", "--by", "1").returncode, 1)


# A PR description and the squash body merge-pr builds from it.
MERGE_SUMMARY = ("Adds due dates to todos, so a list can be sorted by them.\n\n"
                 "### Details\nThe date is optional.\n\n"
                 "Upgrade note: a run in flight resumes; nothing changes for it.")
MERGE_DESCRIPTION = """<!-- the repo's template -->
Intro before any heading.

## Summary

Adds due dates to todos, so a list can be sorted by them.
https://claude.ai/code/session_01ABCdef

### Details
The date is optional.

Upgrade note: a run in flight resumes; nothing changes for it.

## Acceptance conditions
Checked at commit abc123: every result below was produced on this code.
- [x] **A todo can have a due date**

## Review
No findings.

Generated with [Claude Code](https://claude.com/claude-code)
"""


GOOD_BODY = """## Summary
Adds due dates.

## Verification
<!-- auto-dev:evidence -->
### Acceptance conditions
Checked at commit {sha}: every result below was produced on this code.
- [x] **A todo can have a due date**

#### Checks for a person
None: every requirement was checked automatically.

#### Changes to tests
No existing test was deleted, skipped or weakened, and every new test checks something.

#### Test strength
We put 3 small deliberate bugs into the changed code. They caught 3.

### Quality gate
- `npm test`: passed

### Review
- Code review (3 independent reviewers) — confidence High: all covered.

### Assumptions to check
none

<!-- /auto-dev:evidence -->

Generated with [Claude Code](https://claude.com/claude-code)
"""


class ShipTest(RunCase):
    REPORTS = ("SPEC_EVAL.md", "lint/TEST.md", "CODE_REVIEW.md", "SECURITY_REVIEW.md")

    def setUp(self):
        super().setUp()
        self.assertEqual(self.init().returncode, 0)

    def cmd(self, *args):
        return self.autodev(*args, "--dir", self.dir)

    def git(self, *args):
        return self.sh("git", *args, cwd=self.worktree)

    def stamp(self):
        r = subprocess.run([sys.executable, str(SCRIPTS / "check-fresh.py"),
                            "--print-tree", self.worktree], capture_output=True,
                           text=True, check=True)
        for name in self.REPORTS:
            (self.dir / name).parent.mkdir(parents=True, exist_ok=True)
            (self.dir / name).write_text(f"# {name}\n\nTree: {r.stdout.strip()}\n")

    def change(self):
        (self.worktree / "app.ts").write_text("export const one = 2;\n")
        (self.worktree / "due.ts").write_text("export const due = 1;\n")

    def set_settings(self, **settings):
        state = self.state()
        state["settings"].update(settings)
        self.write_state(state)

    def hook(self, body):
        hooks = self.repo / ".git" / "hooks"
        hooks.mkdir(exist_ok=True)
        (hooks / "pre-commit").write_text(f"#!/bin/sh\n{body}\n")
        (hooks / "pre-commit").chmod(0o755)

    # commit
    def test_commit_stages_by_name_and_records_the_verified_commit(self):
        self.change()
        self.stamp()
        r = self.cmd("commit", "--message", "feat(todos): add due dates")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        head = self.git("rev-parse", "HEAD").strip()
        self.assertIn(f"COMMITTED: {head}", r.stdout)
        self.assertEqual(self.state()["phase6"]["verified_sha"], head)
        files = self.git("show", "--name-only", "--format=", "HEAD").split()
        self.assertEqual(sorted(files), ["app.ts", "due.ts"])
        self.assertIn("Co-Authored-By: Claude Code", self.git("log", "-1", "--format=%B"))

    def test_commit_refuses_while_a_file_the_running_app_left_is_there(self):
        self.change()
        (self.worktree / "dev.db").write_text("rows\n")
        (self.worktree / "uploads").mkdir()
        (self.worktree / "uploads" / "a.png").write_text("png\n")
        record = self.dir / "app-appeared.json"
        record.write_text(json.dumps({"files": [
            {"path": "dev.db", "session": "s1"}, {"path": "uploads/a.png", "session": "s1"}]}))
        self.stamp()
        r = self.cmd("commit", "--message", "feat: x")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("2 file(s) the running app left in the worktree are still there: "
                      "dev.db, uploads/a.png", r.stderr)
        self.assertIn("Delete each one, or list it in the repository's local exclude file",
                      r.stderr)
        self.assertIn("Then fix the run recipe", r.stderr)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        self.assertNotIn("commit_attempt", self.state()["phase6"])
        # Deleted or ignored, each drops off the record, and the commit goes on
        # without them; the results stay fresh, as the tree hash never held them.
        (self.worktree / "dev.db").unlink()
        info = Path(self.git("rev-parse", "--git-path", "info/exclude").strip())
        self.assertIn(str(info if info.is_absolute() else self.worktree / info), r.stderr)
        info = info if info.is_absolute() else self.worktree / info
        info.parent.mkdir(parents=True, exist_ok=True)
        with open(info, "a") as f:
            f.write("uploads/\n")
        r = self.cmd("commit", "--message", "feat: x")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        files = self.git("show", "--name-only", "--format=", "HEAD").split()
        self.assertEqual(sorted(files), ["app.ts", "due.ts"])
        self.assertFalse(record.exists())

    def test_an_intent_to_add_file_the_app_left_is_refused_until_it_is_unstaged(self):
        self.change()
        (self.worktree / "dev.db").write_text("rows\n")
        (self.dir / "app-appeared.json").write_text(json.dumps(
            {"files": [{"path": "dev.db", "session": "s1"}]}))
        self.stamp()
        # Marked intent-to-add, then listed in the local exclude file: git
        # never calls a file in the index ignored, and a commit would take it.
        self.git("add", "-N", "dev.db")
        info = Path(self.git("rev-parse", "--git-path", "info/exclude").strip())
        info = info if info.is_absolute() else self.worktree / info
        info.parent.mkdir(parents=True, exist_ok=True)
        with open(info, "a") as f:
            f.write("dev.db\n")
        r = self.cmd("commit", "--message", "feat: x")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("dev.db is in the index already, where no exclude file reaches: "
                      f"unstage it first with `git -C {self.worktree} rm --cached -- dev.db`",
                      r.stderr)
        self.git("rm", "-q", "--cached", "--", "dev.db")
        r = self.cmd("commit", "--message", "feat: x")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        files = self.git("show", "--name-only", "--format=", "HEAD").split()
        self.assertEqual(sorted(files), ["app.ts", "due.ts"])

    def test_a_record_that_is_not_one_is_could_not_run(self):
        self.change()
        self.stamp()
        (self.dir / "app-appeared.json").write_text("{not json")
        r = self.cmd("commit", "--message", "feat: x")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("is not a record of files the running app left", r.stderr)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        # A forged path is dropped from the record, with a warning: never a
        # failure on every later call.
        (self.dir / "app-appeared.json").write_text(json.dumps({"files": [
            {"path": "../outside"}, {"path": "/etc/passwd"}, {"path": "."},
            {"path": "src/./x"}, {"path": ".auto-dev/state.json"}]}))
        r = self.cmd("commit", "--message", "feat: x")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("dropped ../outside: holds an empty, `.` or `..` segment", r.stderr)
        self.assertIn("dropped /etc/passwd: not a relative path", r.stderr)
        self.assertIn("dropped .auto-dev/state.json: lies under .auto-dev/", r.stderr)
        self.assertFalse((self.dir / "app-appeared.json").exists())

    def test_commit_refuses_stale_results_and_stages_nothing(self):
        self.change()
        self.stamp()
        (self.worktree / "app.ts").write_text("export const one = 3;\n")
        r = self.cmd("commit", "--message", "feat: x")
        self.assertEqual(r.returncode, 1)
        self.assertIn("STALE", r.stderr)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")

    def test_nothing_to_commit_is_not_an_attempt(self):
        self.stamp()
        r = self.cmd("commit", "--message", "feat: x")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("NOTHING", r.stderr)
        self.assertNotIn("commit_attempt", self.state()["phase6"])

    def test_failed_commit_unstages(self):
        self.change()
        self.stamp()
        self.hook("exit 1")
        r = self.cmd("commit", "--message", "feat: x")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("COMMIT-FAILED", r.stderr)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")

    def test_commit_that_adds_unchecked_code_is_not_verified(self):
        self.change()
        self.stamp()
        self.hook("echo extra > extra.ts && git add extra.ts")
        r = self.cmd("commit", "--message", "feat: x")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("NOT-VERIFIED", r.stdout)
        self.assertNotIn("verified_sha", self.state()["phase6"])

    def fake_git(self, fail):
        """Put a git on PATH that runs the real one, then fails `git <fail>`
        (outside check-fresh's own temporary index)."""
        bindir = self.tmp / "fakegit"
        bindir.mkdir(exist_ok=True)
        real = shutil.which("git", path=self.env["PATH"])
        (bindir / "git").write_text(
            "#!/bin/sh\n"
            f'"{real}" "$@"; code=$?\n'
            f'if [ "$1" = "{fail}" ] && [ -z "$GIT_INDEX_FILE" ]; then\n'
            '  echo "fatal: injected failure" >&2; exit 128\nfi\nexit $code\n')
        (bindir / "git").chmod(0o755)
        self.env["PATH"] = f"{bindir}{os.pathsep}{self.env['PATH']}"

    def track(self, *names):
        for name in names:
            (self.worktree / name).write_text(f"export const {name[:-3]} = 0;\n")
        self.git("add", *names)
        self.git("commit", "-q", "-m", "track")

    def test_commit_unstages_when_staging_fails(self):
        for step in ("add", "rm"):
            with self.subTest(step=step):
                self.track(f"gone_{step}.ts")
                (self.worktree / f"gone_{step}.ts").unlink()
                self.change()
                self.stamp()
                path = self.env["PATH"]
                self.fake_git(step)
                r = self.cmd("commit", "--message", "feat: x")
                self.env["PATH"] = path
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
                self.git("checkout", "-q", "--", ".")
                self.git("clean", "-qfd", "-e", ".auto-dev")

    def test_commit_records_deleted_files(self):
        self.track("old1.ts", "old2.ts")
        (self.worktree / "old1.ts").unlink()       # deleted, not staged
        self.git("rm", "-q", "old2.ts")            # deletion already staged
        self.change()
        self.stamp()
        r = self.cmd("commit", "--message", "feat: x")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        status = self.git("show", "--name-status", "--format=", "HEAD").split("\n")
        self.assertIn("D\told1.ts", status)
        self.assertIn("D\told2.ts", status)
        self.assertEqual(self.git("status", "--porcelain", "--", ":!.auto-dev"), "")

    def test_commit_whose_check_could_not_run_is_checked_on_rerun(self):
        # state's artifact_dir is a link the post-commit hook removes, so the
        # check after the commit cannot run (the state itself is in --dir).
        link = self.tmp / "artifacts-link"
        link.symlink_to(self.dir)
        state = self.state()
        state["artifact_dir"] = str(link)
        self.write_state(state)
        hooks = self.repo / ".git" / "hooks"
        hooks.mkdir(exist_ok=True)
        (hooks / "post-commit").write_text(f"#!/bin/sh\nrm -f '{link}'\n")
        (hooks / "post-commit").chmod(0o755)
        self.change()
        self.stamp()
        r = self.cmd("commit", "--message", "feat: x")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        head = self.git("rev-parse", "HEAD").strip()
        self.assertIn(head, r.stderr)
        p6 = self.state()["phase6"]
        self.assertEqual(p6.get("unverified_commit"), head)
        self.assertNotIn("verified_sha", p6)
        self.assertNotIn("commit_attempt", p6)  # could not run: not an attempt
        (hooks / "post-commit").unlink()
        link.symlink_to(self.dir)
        r = self.cmd("commit", "--message", "feat: x")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"COMMITTED: {head}", r.stdout)
        p6 = self.state()["phase6"]
        self.assertEqual(p6["verified_sha"], head)
        self.assertNotIn("unverified_commit", p6)
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), head)  # no new commit

    def test_unexpected_error_cannot_run(self):
        state = self.state()
        del state["settings"]
        self.write_state(state)
        r = self.watch()
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("ERROR: KeyError", r.stderr)

    # ci-watch
    def watch(self, *extra):
        return self.cmd("ci-watch", "--pr", "7", "--interval", "1", *extra)

    def test_ci_watch_help_says_what_the_bash_tool_does_with_its_wait(self):
        r = self.autodev("ci-watch", "--help")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = " ".join(r.stdout.split())
        self.assertIn("default 540; the Bash tool moves a call still running after "
                      "180 s to the background and tells the orchestrator when it ends",
                      text)
        self.assertNotIn("under the Bash tool's limit", text)

    def checks(self, checks=None, head=None, **response):
        head = head or self.git("rev-parse", "HEAD").strip()
        self.script_gh([{"args": ["pr", "view"],
                         "stdout": json.dumps({"headRefOid": head})},
                        {"args": ["pr", "checks"],
                         "stdout": json.dumps(checks) if checks is not None else "",
                         **response}])

    PENDING = ({"name": "test", "bucket": "pending", "state": "PENDING", "link": ""},)

    def test_ci_none_skips_the_watch(self):
        r = self.watch()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("SKIPPED", r.stdout)

    def test_ci_green_red_and_pending(self):
        self.set_settings(ci="github-actions")
        self.checks([{"name": "test", "bucket": "pass", "state": "SUCCESS", "link": "l"}])
        self.assertEqual(self.watch().returncode, 0)
        self.checks([{"name": "test", "bucket": "fail", "state": "FAILURE",
                      "link": "https://ci/1"}])
        r = self.watch()
        self.assertEqual(r.returncode, 1)
        self.assertIn("test — https://ci/1", r.stdout)
        self.checks(self.PENDING)
        r = self.watch("--max-wait", "0")
        self.assertEqual(r.returncode, 3)
        self.assertIn("PENDING", r.stdout)
        self.checks([{"name": "deploy", "bucket": "cancel", "state": "CANCELLED",
                      "link": "https://ci/2"}])
        r = self.watch()
        self.assertEqual(r.returncode, 1)
        self.assertIn("deploy — https://ci/2 (cancelled)", r.stdout)
        self.assertNotIn("infrastructure", r.stdout)

    def test_ci_rewatch_after_a_final_status_restarts_the_clock(self):
        self.set_settings(ci="github-actions", ci_timeout=30)
        state = self.state()
        head = self.git("rev-parse", "HEAD").strip()
        for status in ("green", "timeout", "unavailable"):
            with self.subTest(status=status):
                state["phase6"]["ci"] = {"sha": head, "started": 1.0, "status": status}
                self.write_state(state)
                self.checks(self.PENDING)
                r = self.watch("--max-wait", "0")
                self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
                self.assertIn("PENDING", r.stdout)
                self.assertGreater(self.state()["phase6"]["ci"]["started"], 1.0)
        # A watch still pending keeps its clock: it times out.
        state["phase6"]["ci"] = {"sha": head, "started": 1.0, "status": "pending"}
        self.write_state(state)
        r = self.watch("--max-wait", "0")
        self.assertIn("TIMEOUT", r.stdout)

    def test_a_conflict_is_recorded_and_a_rewatch_restarts_the_clock(self):
        self.set_settings(ci="github-actions", ci_timeout=30)
        head = self.git("rev-parse", "HEAD").strip()
        self.script_gh([{"args": ["pr", "view"],
                         "stdout": json.dumps({"headRefOid": head,
                                               "mergeable": "CONFLICTING"})},
                        {"args": ["pr", "checks"], "exit": 1,
                         "stderr": "no checks reported on the 'feat/due-dates' branch"}])
        r = self.watch("--max-wait", "0", "--grace", "300")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("bring the base in", r.stdout)
        self.assertEqual(self.state()["phase6"]["ci"]["status"], "conflict")
        state = self.state()
        state["phase6"]["ci"]["started"] = 1.0
        self.write_state(state)
        self.checks(self.PENDING)  # the base brought in: checks run again
        r = self.watch("--max-wait", "0")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("PENDING", r.stdout)
        self.assertGreater(self.state()["phase6"]["ci"]["started"], 1.0)

    def test_a_conflict_ends_a_long_watch_at_its_first_poll(self):
        self.set_settings(ci="github-actions")
        head = self.checks_on_a_pr("CONFLICTING", **self.no_checks())
        started = time.monotonic()
        r = self.watch("--max-wait", "60", "--grace", "300", "--sha", head)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIsNotNone(self.conflict_line(r), r.stdout + r.stderr)
        self.assertLess(time.monotonic() - started, 30)
        calls = self.gh_calls()
        self.assertEqual(len([c for c in calls if c[:2] == ["pr", "checks"]]), 1, calls)
        # GitHub names `mergeable` only when asked for it.
        view = next(c for c in calls if c[:2] == ["pr", "view"])
        self.assertIn("mergeable", view[view.index("--json") + 1].split(","), view)

    def test_a_conflict_past_the_ci_timeout_is_still_a_conflict(self):
        self.set_settings(ci="github-actions", ci_timeout=30)
        head = self.checks_on_a_pr("CONFLICTING", **self.no_checks())
        state = self.state()
        state["phase6"]["ci"] = {"sha": head, "started": time.time() - 31 * 60,
                                 "status": "pending"}
        self.write_state(state)
        r = self.watch("--max-wait", "0", "--sha", head)
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIsNotNone(self.conflict_line(r), r.stdout + r.stderr)
        self.assertNotIn("TIMEOUT", r.stdout)
        self.assertEqual(self.state()["phase6"]["ci"]["status"], "conflict")

    def test_a_conflict_tells_the_user_to_bring_the_base_in(self):
        self.set_settings(ci="github-actions")
        head = self.checks_on_a_pr("CONFLICTING", **self.no_checks())
        r = self.watch("--max-wait", "0", "--sha", head)
        line = self.conflict_line(r) or ""
        self.assertIn("Tell the user", line, r.stdout)
        self.assertIn("they bring the base in themselves", line)
        self.assertIn("You only run `next`", line)
        # The base moved after the run last fetched it: a merge of the stale
        # origin/<base> would be "Already up to date".
        base = self.state()["repo"]["base"]
        fetch, merge = f"git fetch origin {base}", f"git merge origin/{base}"
        self.assertIn(fetch, line)
        self.assertIn(merge, line)
        self.assertLess(line.index(fetch), line.index(merge))

    def test_ci_ignores_checks_for_another_head(self):
        self.set_settings(ci="github-actions")
        self.checks([{"name": "test", "bucket": "fail", "state": "FAILURE", "link": "l"}],
                    head="f" * 40)
        r = self.watch("--max-wait", "0")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("PENDING", r.stdout)
        self.assertIn("ffffffffffff", r.stdout)
        self.assertEqual(self.state()["phase6"]["ci"]["status"], "pending")
        r = self.watch("--max-wait", "0", "--grace", "0")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("UNAVAILABLE: the PR's head", r.stdout)
        self.checks([{"name": "test", "bucket": "pass", "state": "SUCCESS", "link": "l"}],
                    head="f" * 40)
        self.assertNotIn("GREEN", self.watch("--max-wait", "0").stdout)

    def test_ci_watch_sha_watches_that_commit_not_head(self):
        self.set_settings(ci="github-actions")
        pushed = self.git("rev-parse", "HEAD").strip()
        (self.worktree / "local.ts").write_text("export const local = 1;\n")
        self.git("add", "local.ts")
        self.git("commit", "-q", "-m", "test: a local commit on top")
        self.checks([{"name": "test", "bucket": "pass", "state": "SUCCESS", "link": "l"}],
                    head=pushed)
        r = self.watch("--max-wait", "0")  # the local HEAD: not the PR's head yet
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("PENDING", r.stdout)
        r = self.watch("--max-wait", "0", "--sha", pushed[:12])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"GREEN: all checks passed on {pushed[:12]}", r.stdout)
        ci = self.state()["phase6"]["ci"]
        self.assertEqual((ci["sha"], ci["status"]), (pushed, "green"))

    def test_ci_watch_sha_naming_no_commit_cannot_run(self):
        self.set_settings(ci="github-actions")
        head = self.git("rev-parse", "HEAD").strip()
        state = self.state()
        state["phase6"]["ci"] = {"sha": head, "status": "green", "failing": [], "seq": 1}
        self.write_state(state)
        self.checks([{"name": "test", "bucket": "pass", "state": "SUCCESS", "link": "l"}])
        for sha in ("0" * 40, "no-such-commit", "--all", "--since=yesterday"):
            with self.subTest(sha=sha):
                r = self.watch("--max-wait", "0", f"--sha={sha}")
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("names no commit", r.stdout + r.stderr)
                self.assertEqual(self.state()["phase6"]["ci"], state["phase6"]["ci"])
        self.set_settings(ci="gitlab")
        r = self.watch("--max-wait", "0", "--sha", "0" * 40)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        r = self.watch("--max-wait", "0", "--sha", head[:12])
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertEqual(self.state()["phase6"]["ci"]["sha"], head)

    def test_ci_watch_sha_on_gitlab_records_that_commit_not_head(self):
        self.set_settings(ci="gitlab")
        pushed = self.git("rev-parse", "HEAD").strip()
        (self.worktree / "local.ts").write_text("export const local = 1;\n")
        self.git("add", "local.ts")
        self.git("commit", "-q", "-m", "test: a local commit on top")
        head = self.git("rev-parse", "HEAD").strip()
        r = self.watch("--max-wait", "0", "--sha", pushed[:12])
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertEqual(self.state()["phase6"]["ci"]["sha"], pushed)
        self.assertNotEqual(pushed, head)

    def test_ci_watch_sha_on_another_pr_head_names_the_watched_commit(self):
        self.set_settings(ci="github-actions")
        watched = self.git("rev-parse", "HEAD").strip()
        self.checks([{"name": "test", "bucket": "pass", "state": "SUCCESS", "link": "l"}],
                    head="f" * 40)
        r = self.watch("--max-wait", "0", "--grace", "0", "--sha", watched[:12])
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        line = next(ln for ln in r.stdout.splitlines() if ln.startswith("UNAVAILABLE"))
        self.assertIn(f"the PR's head is ffffffffffff, not the watched commit {watched[:12]}",
                      line)
        self.assertNotIn("local HEAD", line)

    def test_ci_timeout_holds(self):
        self.set_settings(ci="github-actions", ci_timeout=0)
        self.checks(self.PENDING)
        r = self.watch("--max-wait", "5")
        self.assertEqual(r.returncode, 3)
        self.assertIn("TIMEOUT", r.stdout)
        self.assertIn("run `next`; the main gate shows CI as not monitored", r.stdout)
        self.assertNotIn("hold at the gate", r.stdout)

    def test_no_checks_after_grace_is_unavailable(self):
        self.set_settings(ci="github-actions")
        self.checks(stderr="no checks reported on the 'feat/due-dates' branch", exit=1)
        r = self.watch("--max-wait", "0", "--grace", "300")
        self.assertEqual(r.returncode, 3)  # still inside the grace period
        r = self.watch("--max-wait", "0", "--grace", "0")
        self.assertEqual(r.returncode, 4)
        self.assertIn("UNAVAILABLE", r.stdout)
        self.assertIn("run `next`; the main gate shows CI as not monitored", r.stdout)
        self.assertNotIn("hold at the gate", r.stdout)

    @staticmethod
    def no_checks():
        return {"stderr": "no checks reported on the 'feat/due-dates' branch", "exit": 1}

    def checks_on_a_pr(self, mergeable, checks=None, **response):
        """GitHub says the PR at HEAD is `mergeable` (CONFLICTING, MERGEABLE or
        UNKNOWN) and `gh pr checks` gives `checks` (or `response`). Returns HEAD."""
        head = self.git("rev-parse", "HEAD").strip()
        self.script_gh([{"args": ["pr", "view"],
                         "stdout": json.dumps({"headRefOid": head, "mergeable": mergeable})},
                        {"args": ["pr", "checks"],
                         "stdout": json.dumps(checks) if checks is not None else "",
                         **response}])
        return head

    def conflict_line(self, r):
        return next((ln for ln in r.stdout.splitlines() if ln.startswith("CONFLICT:")), None)

    def test_a_conflicting_pr_with_no_checks_is_reported_at_once(self):
        self.set_settings(ci="github-actions")
        for no_checks in (self.no_checks(), {"checks": []}):
            with self.subTest(no_checks=no_checks):
                head = self.checks_on_a_pr("CONFLICTING", **no_checks)
                r = self.watch("--max-wait", "0", "--grace", "300", "--sha", head)
                self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
                line = self.conflict_line(r)
                self.assertIsNotNone(line, r.stdout + r.stderr)
                self.assertRegex(line, r"\bmain\b")
                self.assertNotIn("PENDING", r.stdout)
                self.assertNotIn("UNAVAILABLE", r.stdout)

    def test_no_checks_on_a_pr_that_does_not_conflict_still_waits_the_grace(self):
        self.set_settings(ci="github-actions")
        for mergeable in ("MERGEABLE", "UNKNOWN"):
            with self.subTest(mergeable=mergeable):
                head = self.checks_on_a_pr(mergeable, **self.no_checks())
                r = self.watch("--max-wait", "0", "--grace", "300", "--sha", head)
                self.assertEqual(r.returncode, 3, r.stdout + r.stderr)  # inside the grace
                self.assertIn("PENDING", r.stdout)
                self.assertIsNone(self.conflict_line(r), r.stdout)
                r = self.watch("--max-wait", "0", "--grace", "0", "--sha", head)
                self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
                self.assertIn("UNAVAILABLE", r.stdout)
                self.assertIsNone(self.conflict_line(r), r.stdout)

    def test_checks_that_reported_on_a_conflicting_pr_decide_the_result(self):
        self.set_settings(ci="github-actions")
        for checks, code, token in (
                ([{"name": "test", "bucket": "pass", "state": "SUCCESS", "link": "l"}],
                 0, "GREEN"),
                ([{"name": "test", "bucket": "fail", "state": "FAILURE",
                   "link": "https://ci/1"}], 1, "RED"),
                (list(self.PENDING), 3, "PENDING")):
            with self.subTest(token=token):
                head = self.checks_on_a_pr("CONFLICTING", checks)
                r = self.watch("--max-wait", "0", "--grace", "0", "--sha", head)
                self.assertEqual(r.returncode, code, r.stdout + r.stderr)
                self.assertIn(token, r.stdout)
                self.assertIsNone(self.conflict_line(r), r.stdout)

    def test_merge_staging_is_gone(self):
        r = self.cmd("merge-staging")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("invalid choice", r.stderr)

    # merge-pr
    def merge(self, merge_response, state="MERGED", view=None, repo=None,
              description=None):
        self.script_gh([
            {"args": ["repo", "view"], **(repo or {"stdout": json.dumps(
                {"squashMergeAllowed": True, "mergeCommitAllowed": True,
                 "rebaseMergeAllowed": False})})},
            {"args": ["pr", "view", "7", "--json", "body"],
             **(description or {"stdout": json.dumps({"body": MERGE_DESCRIPTION})})},
            {"args": ["pr", "merge"], **merge_response},
            {"args": ["pr", "view"], **(view or {"stdout": json.dumps({"state": state})})},
        ])
        return self.cmd("merge-pr", "--pr", "7", "--sha", "abc123")

    def gh_calls(self):
        return [json.loads(line)["args"] for line in
                (self.tmp / "gh.log").read_text().splitlines()]

    def test_merge_pr_locks_to_the_checked_commit(self):
        r = self.merge({"stdout": "merged"})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        call = next(c for c in self.gh_calls() if c[:2] == ["pr", "merge"])
        self.assertEqual(call, ["pr", "merge", "7", "--squash", "--match-head-commit",
                                "abc123", "--body", MERGE_SUMMARY])
        self.assertFalse(any("--admin" in call for call in self.gh_calls()))

    def merge_body(self, **kwargs):
        r = self.merge({"stdout": "merged"}, **kwargs)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        call = next(c for c in self.gh_calls() if c[:2] == ["pr", "merge"])
        (self.tmp / "gh.log").unlink()
        return call[call.index("--body") + 1] if "--body" in call else None

    def test_merge_pr_squashes_with_the_summary_only(self):
        # the Summary up to the next `## `, its Upgrade note kept, the session
        # link's line dropped, and nothing from the sections after it
        self.assertEqual(self.merge_body(), MERGE_SUMMARY)
        # a description edited on GitHub comes back with CRLF line endings
        crlf = {"stdout": json.dumps({"body": MERGE_DESCRIPTION.replace("\n", "\r\n")})}
        self.assertEqual(self.merge_body(description=crlf), MERGE_SUMMARY)
        # Summary is the last section: it runs to the end
        last = {"stdout": json.dumps({"body": "Intro\n\n## Summary\n\nOnly this.\n"})}
        self.assertEqual(self.merge_body(description=last), "Only this.")
        # a merge commit, where the repo disallows squash, gets the same body
        merge_only = {"stdout": json.dumps({"squashMergeAllowed": False,
                                            "mergeCommitAllowed": True})}
        self.assertEqual(self.merge_body(repo=merge_only), MERGE_SUMMARY)

    def test_merge_pr_squashes_with_the_section_the_summary_was_written_in(self):
        # A repo whose PR template asks for a Description: the summary is there.
        state = self.state()
        state.setdefault("phase6", {})["summary_heading"] = "Description"
        self.write_state(state)
        text = MERGE_DESCRIPTION.replace("## Summary", "## Description")
        self.assertEqual(self.merge_body(description={"stdout": json.dumps({"body": text})}),
                         MERGE_SUMMARY)
        # A PR a 5.2 run opened kept `## Summary`, whatever the template asked.
        self.assertEqual(self.merge_body(), MERGE_SUMMARY)
        neither = MERGE_DESCRIPTION.replace("## Summary", "## Notes")
        self.assertEqual(self.merge_body(
            description={"stdout": json.dumps({"body": neither})}), "")

    def test_merge_pr_without_a_summary_has_an_empty_body(self):
        for body in ("## Testing\n\nRan everything.\n\n## Review\n\nFine.\n",
                     "Just prose, no headings.", "",
                     "## Summary\n\nhttps://claude.ai/code/session_abc\n\n## Testing\nx"):
            with self.subTest(body=body[:20]):
                self.assertEqual(self.merge_body(
                    description={"stdout": json.dumps({"body": body})}), "")

    def test_merge_pr_rebase_passes_no_body(self):
        rebase_only = {"stdout": json.dumps({"squashMergeAllowed": False,
                                             "mergeCommitAllowed": False,
                                             "rebaseMergeAllowed": True})}
        r = self.merge({"stdout": "merged"}, repo=rebase_only)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        call = next(c for c in self.gh_calls() if c[:2] == ["pr", "merge"])
        self.assertEqual(call, ["pr", "merge", "7", "--rebase", "--match-head-commit",
                                "abc123"])
        self.assertFalse(any(c[:5] == ["pr", "view", "7", "--json", "body"]
                             for c in self.gh_calls()))

    def test_merge_pr_with_an_unreadable_description_does_not_merge(self):
        for response in ({"stderr": "HTTP 502: Bad Gateway", "exit": 1},
                         {"stderr": "GraphQL: Could not resolve to a PullRequest",
                          "exit": 1},
                         {"stdout": "not json"},
                         {"stdout": json.dumps({"body": None})},
                         {"stdout": json.dumps({"state": "OPEN"})},
                         {"stdout": "[]"}):
            with self.subTest(response=response):
                r = self.merge({"stdout": "merged"}, description=response)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertFalse(any(c[:2] == ["pr", "merge"] for c in self.gh_calls()))
                self.assertNotIn("merge_attempt", self.state()["phase6"])
                (self.tmp / "gh.log").unlink()

    def test_merge_pr_outcomes(self):
        r = self.merge({"stderr": "Head branch was modified. Review and try again.",
                        "exit": 1})
        self.assertEqual(r.returncode, 1)
        self.assertIn("HEAD-MOVED", r.stderr)
        refusals = (
            "Pull request is not mergeable: review required",
            ("X Pull request acme/app#7 is not mergeable: the base branch policy "
             "prohibits the merge."),
            'GraphQL: Required status check "test" is expected. (mergePullRequest)',
            ("GraphQL: At least 1 approving review is required by reviewers with write "
             "access. (mergePullRequest)"),
            ("X Pull request acme/app#7 is not mergeable: the merge commit cannot be "
             "cleanly created."))
        for refusal in refusals:
            with self.subTest(refusal=refusal[:30]):
                r = self.merge({"stderr": refusal, "exit": 1})
                self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
                self.assertIn("REFUSED", r.stderr)
        r = self.merge({"stdout": "auto-merge enabled"}, state="OPEN")
        self.assertEqual(r.returncode, 3)
        self.assertIn("QUEUED", r.stdout)

    def test_merge_pr_that_could_not_run(self):
        usage = ("unknown flag: --match-head-commit\n\nUsage:  gh pr merge [<number>] "
                 "[flags]\n  --match-head-commit SHA  Commit SHA that the pull request "
                 "head must match to allow merge")
        for response in ({"stderr": usage, "exit": 1},
                         {"stderr": "To get started with GitHub CLI, please run:  gh auth "
                          "login", "exit": 4},
                         {"stderr": "error connecting to api.github.com\ncheck your "
                          "internet connection or https://githubstatus.com\n", "exit": 1},
                         {"stderr": "HTTP 502: Bad Gateway (https://api.github.com/graphql)",
                          "exit": 1},
                         {"stderr": "Post \"https://api.github.com/graphql\": context "
                          "deadline exceeded", "exit": 1}):
            with self.subTest(response=response["stderr"][:30]):
                r = self.merge(response)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertNotIn("HEAD-MOVED", r.stderr)
                self.assertNotIn("merge_attempt", self.state()["phase6"])
        (self.tmp / "gh.log").unlink()
        r = self.merge({"stdout": "merged"}, repo={"stderr": "HTTP 502", "exit": 1})
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertFalse(any(c[:2] == ["pr", "merge"] for c in self.gh_calls()))
        r = self.merge({"stdout": "merged"}, view={"stderr": "HTTP 502", "exit": 1})
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertNotIn("QUEUED", r.stdout + r.stderr)
        self.assertIn("succeeded", r.stderr)
        # merged, maybe: recorded, so `next` never offers the merge again
        self.assertEqual(self.state()["phase6"]["merge_attempt"]["result"], "unknown")
        (self.tmp / "no-gh").mkdir()
        self.env["PATH"] = str(self.tmp / "no-gh")  # merge-pr runs only gh
        r = self.cmd("merge-pr", "--pr", "7", "--sha", "abc123")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("gh is not installed", r.stderr)

    # pr-body --check
    def test_pr_body_lint(self):
        state = self.state()
        state["phase6"]["verified_sha"] = "a" * 40
        self.write_state(state)
        body = self.tmp / "body.md"
        body.write_text(GOOD_BODY.format(sha="a" * 40))
        r = self.lib("pr-body", "--check", body, "--dir", self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        (self.dir / "CODE_REVIEW.md").write_text(
            "# Code review\n\n| # | Finding |\n|---|---|\n| C2 | an empty list |\n")
        body.write_text(GOOD_BODY.format(sha="b" * 40).replace("#### Test strength", "")
                        .replace("### Assumptions to check\nnone",
                                 "### Assumptions to check\nC2 stands.")
                        + f"See .auto-dev/PLAN.md, from {self.worktree}.\n"
                        + "token = ghp_" + "x" * 30 + "\n")
        r = self.lib("pr-body", "--check", body, "--dir", self.dir)
        self.assertEqual(r.returncode, 1)
        for text in ("#### Test strength", "not the verified commit", ".auto-dev/",
                     "C2", "worktree", "secret"):
            self.assertIn(text, r.stdout)

    def test_pr_body_lint_holds_only_the_evidence_block_to_its_wording(self):
        # The rest of the description is the repo's: an ID or a pipeline term
        # there passes; a path nobody else can open, or a secret, never does.
        state = self.state()
        state["phase6"]["verified_sha"] = "a" * 40
        self.write_state(state)
        (self.dir / "CODE_REVIEW.md").write_text(
            "# Code review\n\n| # | Finding |\n|---|---|\n| C2 | an empty list |\n")
        body = self.tmp / "body.md"
        good = GOOD_BODY.format(sha="a" * 40)
        body.write_text(good.replace("Adds due dates.", "Adds due dates (C2, held-out)."))
        r = self.lib("pr-body", "--check", body, "--dir", self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        body.write_text(good.replace("Adds due dates.", "See .auto-dev/PLAN.md."))
        r = self.lib("pr-body", "--check", body, "--dir", self.dir)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(".auto-dev/", r.stdout)
        body.write_text(good.replace("<!-- auto-dev:evidence -->\n", ""))
        r = self.lib("pr-body", "--check", body, "--dir", self.dir)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("missing the evidence block", r.stdout)

    def test_pr_body_lint_passes_ordinary_words(self):
        state = self.state()
        state["phase6"]["verified_sha"] = "a" * 40
        self.write_state(state)
        (self.dir / "SECURITY_REVIEW.md").write_text(
            "# Security review\n\n| # | Finding |\n|---|---|\n| S1 | weak hash |\n")
        body = self.tmp / "body.md"
        body.write_text(GOOD_BODY.format(sha="a" * 40) + (
            "Uploads go to S3 and M1 Macs build it. Strong passwords are required.\n"
            "The JWT verifier rejects a bad signature; a mutant record is skipped.\n"
            "`interface Login { token: string; password: string }`\n"
            "Served from /application/data.\n"))
        env = dict(self.env)
        self.env["HOME"] = "/app"
        r = self.lib("pr-body", "--check", body, "--dir", self.dir)
        self.env = env
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        body.write_text(GOOD_BODY.format(sha="a" * 40).replace(
            "### Assumptions to check\nnone",
            "### Assumptions to check\nFixes S1; see /app/src/x.ts | met | Strong |")
                        + "GH=ghp_" + "y" * 36 + "\n")
        self.env["HOME"] = "/app"
        r = self.lib("pr-body", "--check", body, "--dir", self.dir)
        self.env = env
        self.assertEqual(r.returncode, 1)
        for text in ("S1", "home directory", "evidence tier", "secret"):
            self.assertIn(text, r.stdout)

    def test_pr_body_lint_secrets(self):
        state = self.state()
        state["phase6"]["verified_sha"] = "a" * 40
        self.write_state(state)
        body = self.tmp / "body.md"
        for line in ("password=hunter2", "DB_PASSWORD=Tr0ub4dor&3",
                     "secret=Sup3rS3cret!", "password: correcthorsebatterystaple",
                     'API_KEY="abcd1234"', "GH=ghp_" + "z" * 36):
            with self.subTest(line=line):
                body.write_text(GOOD_BODY.format(sha="a" * 40) + line + "\n")
                r = self.lib("pr-body", "--check", body, "--dir", self.dir)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("secret", r.stdout)
        # Type annotations (example in TypeScript) are not secrets.
        body.write_text(GOOD_BODY.format(sha="a" * 40) + (
            "`token: string`\n`{ token: string }`\n`password: string;`\n"
            "`function login(password: Password) {}`\n`token: number | null`\n"))
        r = self.lib("pr-body", "--check", body, "--dir", self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    # cleanup-worktree
    def test_cleanup_worktree(self):
        (self.worktree / "stray.txt").write_text("x")
        r = self.cmd("cleanup-worktree")
        self.assertEqual(r.returncode, 1)
        self.assertTrue(self.worktree.exists())
        (self.worktree / "stray.txt").unlink()
        r = self.cmd("cleanup-worktree")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(self.worktree.exists())


# ------------------------------------------------------------------ mutants
# `autodev.py mutants select` names which mutants a verifier re-check runs
# again; `autodev.py mutants record` saves a finished pass as the next one's
# baseline. The throwaway repo's code is an example in TypeScript, with one
# Python and one Ruby test file for the cross-stack cases.

def numbered(count, special, name):
    """`count` lines, each ending in a newline; `special` maps a 1-based line
    number to its text."""
    return "".join(special.get(i, f"export const {name}{i} = {i};") + "\n"
                   for i in range(1, count + 1))


MUT_FILES = {
    "src/a.ts": numbered(20, {10: "  return total > 0;", 14: "  return count + 1;"}, "a"),
    "src/b.ts": numbered(45, {10: "  if (limit < 5) return;", 20: "  return limit * 2;",
                              40: '  const label = "b";'}, "b"),
    "src/c.ts": numbered(5, {3: "  while (busy) wait();"}, "c"),
    "src/notes.ts": numbered(4, {}, "note"),
    "src/due_check.ts": numbered(6, {3: '  expect(due("2024-01-02")).toBe(true);'}, "due"),
    "src/total.test.ts": numbered(6, {3: "  expect(total([1, 2])).toBe(3);"}, "t"),
    "tests/a.test.ts": ('import { total } from "../src/a";\n\n'
                        'it("totals", () => {\n  expect(total([1])).toBe(true);\n});\n'),
    "tests/b.test.ts": ('import { sum } from "../src/b";\n\ndescribe("sum", () => {\n'
                        'it("adds", () => {\n  const total = sum([4, 6]);\n  log(total);\n'
                        "  check(total);\n\n  // totals\n  note(total);\n  keep(total);\n"
                        "  expect(total).toBe(10);\n});\n});\n// end of the sum tests\n"),
    "tests/fixtures/totals.json": '{"total": 10}\n',
    "tests/test_b.py": ("from b import total_of\n\n\ndef test_total():\n"
                        "    total = total_of([4, 6])\n    a = 1\n    b = 2\n    c = 3\n"
                        "    d = 4\n    e = 5\n    f = 6\n    assert total == 10\n"),
    "spec/b_spec.rb": ('require "b"\n\nRSpec.describe "sum" do\n  it "adds" do\n'
                       "    total = sum([4, 6])\n    a = 1\n    b = 2\n    c = 3\n"
                       "    d = 4\n    e = 5\n    f = 6\n    expect(total).to eq(10)\n"
                       "  end\nend\n"),
    "package.json": '{"name": "app", "scripts": {"test": "jest"}}\n',
    "README.md": "# app\n\nSums things.\n",
}
MUT_SET = [
    {"id": "M1", "file": "src/a.ts", "line": 10, "find": "total > 0",
     "replace": "total >= 0", "condition": "1"},
    {"id": "M2", "file": "src/a.ts", "line": 14, "find": "count + 1",
     "replace": "count - 1", "condition": "1"},
    {"id": "M3", "file": "src/b.ts", "line": 10, "find": "limit < 5",
     "replace": "limit <= 5", "condition": "2"},
    {"id": "M4", "file": "src/c.ts", "line": 3, "find": "while (busy)",
     "replace": "while (true)", "condition": "3"},
]
M5_AT_20 = {"id": "M5", "file": "src/b.ts", "line": 20, "find": "limit * 2",
            "replace": "limit * 3", "condition": "2"}
MUT_STATUSES = {"M1": "killed", "M2": "survived", "M3": "killed", "M4": "timeout"}
NEW_TS_TEST = 'it("adds zero", () => {\n  expect(sum([0])).toBe(0);\n});\n'
NEW_PY_TEST = "\n\ndef test_zero():\n    assert total_of([0]) == 0\n"
EVERY_MUTANT = ["M1", "M2", "M3", "M4"]


CHECK_MANIFEST = """\
| # | Check (path :: test name) | Kind | Base run | Covers | Level |
|---|---------------------------|------|----------|--------|-------|
| 1 | `src/due_check.ts` :: "due check" | fail-to-pass | failed | Example | unit |

## Not automatable
None.
"""


class MutantsCase(unittest.TestCase):
    """A committed throwaway repo, its git-ignored .auto-dev/ with a mutation
    set M1-M4, and src/due_check.ts an acceptance check MANIFEST.md names."""

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.wt = self.tmp / "app"
        self.ad = self.wt / ".auto-dev"
        self.evidence = self.ad / "evidence"
        self.cwd = self.tmp / "cwd"
        self.cwd.mkdir()
        self.wt.mkdir()
        self.git("init", "-q", "-b", "main")
        for rel, text in MUT_FILES.items():
            self.write(rel, text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        self.write(".auto-dev/.gitignore", "*\n")
        self.write(".auto-dev/acceptance/MANIFEST.md", CHECK_MANIFEST)
        self.evidence.mkdir(parents=True)
        self.set_mutants(MUT_SET)

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.wt), *args], env=BASE_ENV,
                              capture_output=True, text=True, check=True).stdout

    def write(self, rel, text):
        path = self.wt / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def read(self, rel):
        return (self.wt / rel).read_text()

    def edit_line(self, rel, n, text):
        lines = self.read(rel).split("\n")
        lines[n - 1] = text
        self.write(rel, "\n".join(lines))

    def delete_line(self, rel, n):
        lines = self.read(rel).split("\n")
        del lines[n - 1]
        self.write(rel, "\n".join(lines))

    def append(self, rel, text):
        self.write(rel, self.read(rel) + text)

    def set_mutants(self, entries):
        (self.evidence / "mutation-set.json").write_text(json.dumps(entries, indent=2))

    def add_mutant(self, entry):
        entries = json.loads((self.evidence / "mutation-set.json").read_text())
        self.set_mutants([*entries, entry])

    @property
    def record_file(self):
        return self.evidence / "mutation-record.json"

    def tree(self):
        return subprocess.run([sys.executable, str(SCRIPTS / "check-fresh.py"), "--print-tree",
                               str(self.wt)], env=BASE_ENV, capture_output=True, text=True,
                              check=True).stdout.strip()

    def write_record(self, statuses=None, tree=None, results=None):
        """A record as `mutants record` leaves it, at `tree` (default: now)."""
        statuses = statuses or MUT_STATUSES
        if results is None:
            results = [{**m, "status": statuses[m["id"]]} for m in MUT_SET
                       if m["id"] in statuses]
        self.record_file.write_text(json.dumps(
            {"tree": self.tree() if tree is None else tree, "results": results}))

    def change_result(self, mid, **fields):
        record = json.loads(self.record_file.read_text())
        for result in record["results"]:
            if result["id"] == mid:
                result.update(fields)
        self.record_file.write_text(json.dumps(record))

    def mutants(self, *args, ad=None):
        return subprocess.run([sys.executable, str(AUTODEV), "mutants", *args, "--dir",
                               str(ad or self.ad)], env=BASE_ENV, capture_output=True,
                              text=True, cwd=self.cwd, check=False)

    def pick(self):
        r = self.mutants("select", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout)

    def rerun_ids(self, out):
        return [m["id"] for m in out["rerun"]]

    def carried(self, out):
        return {m["id"]: m["status"] for m in out["carried"]}

    def reset(self):
        """The committed files, the set M1-M4, and no record or run files."""
        self.git("checkout", "-q", "--", ".")
        self.git("clean", "-qfd", "-e", ".auto-dev")
        for name in ("mutation-record.json", "mutants.json.results.json", "mutate.exit"):
            (self.evidence / name).unlink(missing_ok=True)
        self.set_mutants(MUT_SET)

    def run_results(self, results, code):
        """What mutate.py leaves: its results file and, unless `code` is None,
        its exit file."""
        (self.evidence / "mutants.json.results.json").write_text(json.dumps(
            [{"output": "1 test ran", **r} for r in results], indent=2))
        if code is not None:
            (self.evidence / "mutate.exit").write_text(f"{code}\n")

    def ran(self, statuses, lines=None):
        """The set's entries for `statuses`, as mutate.py reports them."""
        lines = lines or {}
        entries = json.loads((self.evidence / "mutation-set.json").read_text())
        return [{**m, "line": lines.get(m["id"], m["line"]), "status": statuses[m["id"]]}
                for m in entries if m["id"] in statuses]

    def rec(self, *extra):
        r = self.mutants("record", "--json", *extra)
        return r.returncode, json.loads(r.stdout) if r.stdout.strip() else {"stderr": r.stderr}

    def first_pass(self, statuses=None, code=1):
        """Pass 1 ran every mutant and recorded its results at the tree now."""
        self.run_results(self.ran(statuses or MUT_STATUSES), code)
        code_, out = self.rec("--tree", self.tree())
        self.assertEqual(code_, 0, out)
        for name in ("mutants.json.results.json", "mutate.exit"):
            (self.evidence / name).unlink(missing_ok=True)
        return out


class MutantSelectTest(MutantsCase):
    def test_reruns_uncaught_touched_and_added_and_carries_the_rest(self):
        self.write_record()
        self.edit_line("src/b.ts", 12, "export const b12 = 120;")
        self.append("tests/b.test.ts", NEW_TS_TEST)
        self.append("src/b.ts", "  return limit + 7;\n")
        self.add_mutant({"id": "M5", "file": "src/b.ts", "line": 46, "find": "limit + 7",
                         "replace": "limit - 7", "condition": "2"})
        out = self.pick()
        self.assertEqual(out["result"], "RERUN", out)
        self.assertEqual(self.rerun_ids(out), ["M2", "M3", "M5"], out)
        self.assertEqual(self.carried(out), {"M1": "killed", "M4": "timeout"}, out)
        self.assertIsNone(out["reason"], out)

    def test_text_output_names_each_mutant_and_why(self):
        self.write_record()
        base = self.tree()
        self.edit_line("src/b.ts", 40, '  const label = "bee";')
        self.add_mutant(M5_AT_20)
        r = self.mutants("select")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = [line.strip() for line in r.stdout.splitlines()]
        self.assertEqual(lines[0], "RERUN: 3 to re-run, 2 carried forward")
        self.assertIn("rerun: M2 src/a.ts:14 — survived last pass", lines)
        self.assertIn("rerun: M3 src/b.ts:10 — src/b.ts changed since the last pass", lines)
        self.assertIn("rerun: M5 src/b.ts:20 — new since the last pass", lines)
        self.assertIn("carried: M1 src/a.ts:10 killed", lines)
        self.assertIn("carried: M4 src/c.ts:3 timeout", lines)
        self.assertIn(f"base: {base}", lines)
        self.assertIn(f"tree: {self.tree()}", lines)

    def test_any_edit_in_a_file_reruns_every_mutant_in_it(self):
        self.write_record()
        self.edit_line("src/b.ts", 40, '  const label = "bee";')  # M3 is on line 10
        out = self.pick()
        self.assertEqual(self.rerun_ids(out), ["M2", "M3"], out)
        self.assertEqual(self.carried(out), {"M1": "killed", "M4": "timeout"}, out)

    def test_file_put_back_byte_for_byte_keeps_its_kills(self):
        self.write_record()
        self.edit_line("src/a.ts", 10, "  return total > 1;")
        self.git("commit", "-q", "-am", "change a")
        self.write("src/a.ts", MUT_FILES["src/a.ts"])
        out = self.pick()
        self.assertEqual(self.rerun_ids(out), ["M2"], out)
        self.assertEqual(self.carried(out), {"M1": "killed", "M3": "killed", "M4": "timeout"})

    def test_mutant_missing_from_the_record_runs_alone(self):
        self.write_record()
        self.add_mutant(M5_AT_20)
        out = self.pick()
        self.assertEqual(self.rerun_ids(out), ["M2", "M5"], out)
        self.assertEqual(self.carried(out), {"M1": "killed", "M3": "killed", "M4": "timeout"})
        why = {m["id"]: m["why"] for m in out["rerun"]}
        self.assertEqual(why["M5"], "new since the last pass")

    def test_result_not_matching_its_set_entry_reruns_that_one(self):
        for field, value in (("find", "total >= 1"), ("replace", "total < 0"),
                             ("file", "src/other.ts")):
            with self.subTest(differs=field):
                self.reset()
                self.write_record()
                self.change_result("M1", **{field: value})
                out = self.pick()
                self.assertEqual(self.rerun_ids(out), ["M1", "M2"], out)
                self.assertEqual(self.carried(out), {"M3": "killed", "M4": "timeout"}, out)
                why = {m["id"]: m["why"] for m in out["rerun"]}
                self.assertEqual(why["M1"],
                                 "its recorded file, find or replace differs from the set")

    def test_recorded_line_is_not_compared(self):
        self.write_record()
        self.change_result("M1", line=12)
        out = self.pick()
        self.assertEqual(self.carried(out).get("M1"), "killed", out)
        self.assertEqual(self.rerun_ids(out), ["M2"], out)
        line = {m["id"]: m["line"] for m in out["carried"]}
        self.assertEqual(line["M1"], 12)  # its latest known line

    def test_result_for_a_mutant_gone_from_the_set_is_ignored(self):
        self.write_record(results=[{**m, "status": MUT_STATUSES[m["id"]]} for m in MUT_SET]
                          + [{"id": "M9", "file": "src/c.ts", "line": 1, "find": "c1",
                              "replace": "c2", "status": "killed"}])
        out = self.pick()
        self.assertNotIn("M9", json.dumps(out))
        self.assertEqual(self.rerun_ids(out), ["M2"], out)
        self.assertEqual(self.carried(out), {"M1": "killed", "M3": "killed", "M4": "timeout"})

    def test_docs_and_new_tests_rerun_only_the_uncaught(self):
        self.write_record()
        self.append("tests/a.test.ts", NEW_TS_TEST)
        self.append("README.md", "\nMore about sums.\n")
        out = self.pick()
        self.assertEqual(self.rerun_ids(out), ["M2"], out)
        self.assertEqual(self.carried(out), {"M1": "killed", "M3": "killed", "M4": "timeout"})

    def test_unchanged_tree_reruns_only_the_uncaught(self):
        for status in ("survived", "invalid"):
            with self.subTest(m2=status):
                self.reset()
                self.write_record({**MUT_STATUSES, "M2": status})
                out = self.pick()
                self.assertEqual(out["result"], "RERUN", out)
                self.assertEqual(self.rerun_ids(out), ["M2"], out)
                self.assertEqual(out["rerun"][0]["why"], f"{status} last pass")
                self.assertEqual(self.carried(out),
                                 {"M1": "killed", "M3": "killed", "M4": "timeout"}, out)

    def test_all_caught_and_tests_only_added_runs_nothing(self):
        self.write_record({**MUT_STATUSES, "M2": "killed"})
        self.append("tests/b.test.ts", NEW_TS_TEST)
        out = self.pick()
        self.assertEqual(out["result"], "CARRY_ALL", out)
        self.assertEqual(out["rerun"], [], out)
        self.assertEqual(len(out["carried"]), 4, out)
        r = self.mutants("select")
        self.assertTrue(r.stdout.startswith("CARRY_ALL: nothing to re-run, 4 carried forward"),
                        r.stdout)

    def test_test_changes_force_every_mutant(self):
        def rename(old, new):
            (self.wt / old).rename(self.wt / new)

        cases = [
            ("changed test line", lambda: self.edit_line(
                "tests/b.test.ts", 12, "  expect(total).toBeDefined();"),
             "tests/b.test.ts:12 — an existing test line was changed or removed"),
            ("deleted test line", lambda: self.delete_line("tests/b.test.ts", 5),
             "tests/b.test.ts:5 — "),
            ("changed blank line", lambda: self.edit_line("tests/b.test.ts", 8, "  // why"),
             "tests/b.test.ts:8 — "),
            ("changed comment line", lambda: self.edit_line("tests/b.test.ts", 9, "  // sums"),
             "tests/b.test.ts:9 — "),
            ("deleted test file", lambda: (self.wt / "tests/a.test.ts").unlink(),
             "tests/a.test.ts — a test file was deleted or renamed"),
            ("renamed test file", lambda: rename("tests/a.test.ts", "tests/a2.test.ts"),
             "tests/a.test.ts — a test file was deleted or renamed"),
            ("added skip marker", lambda: self.append(
                "tests/b.test.ts", 'it.skip("later", () => {});\n'),
             "tests/b.test.ts:16 — a skip or focus marker was added"),
            ("added focus marker", lambda: self.append(
                "tests/b.test.ts", NEW_TS_TEST + 'it.only("now", () => {});\n'),
             "tests/b.test.ts:19 — a skip or focus marker was added"),
            ("edited package.json", lambda: self.write(
                "package.json", '{"name": "app", "scripts": {"test": "jest --bail"}}\n'),
             "package.json — a test-runner config file changed"),
            ("new runner config", lambda: self.write(
                "jest.config.ts", "export default { testPathIgnorePatterns: [] };\n"),
             "jest.config.ts — a test-runner config file changed"),
            ("edited fixture data", lambda: self.write(
                "tests/fixtures/totals.json", '{"total": 11}\n'),
             "tests/fixtures/totals.json:1 — "),
            ("edited acceptance check", lambda: self.edit_line(
                "src/due_check.ts", 3, '  expect(due("2024-01-02")).toBeDefined();'),
             "src/due_check.ts:3 — "),
            ("python test line", lambda: self.edit_line(
                "tests/test_b.py", 12, "    assert total"), "tests/test_b.py:12 — "),
            ("ruby spec line", lambda: self.edit_line(
                "spec/b_spec.rb", 12, "    expect(total).to be_truthy"),
             "spec/b_spec.rb:12 — "),
            ("test named by its file name", lambda: self.edit_line(
                "src/total.test.ts", 3, "  expect(total([1, 2])).toBeDefined();"),
             "src/total.test.ts:3 — "),
        ]
        for name, change, reason in cases:
            with self.subTest(change=name):
                self.reset()
                self.write_record()
                change()
                out = self.pick()
                self.assertEqual(out["result"], "RERUN_ALL", out)
                self.assertEqual(self.rerun_ids(out), EVERY_MUTANT, out)
                self.assertEqual(out["carried"], [], out)
                self.assertTrue((out["reason"] or "").startswith(reason), out)
        with self.subTest(change="the same edit to a file that is no test"):
            self.reset()
            self.write_record()
            self.edit_line("src/notes.ts", 2, "export const note = 0;")
            out = self.pick()
            self.assertEqual(out["result"], "RERUN", out)
            self.assertEqual(self.carried(out).get("M1"), "killed", out)

    def test_tests_only_appended_keep_the_kills(self):
        for rel, text in (("tests/b.test.ts", NEW_TS_TEST), ("tests/test_b.py", NEW_PY_TEST)):
            with self.subTest(appended=rel):
                self.reset()
                self.write_record()
                self.append(rel, text)
                out = self.pick()
                self.assertEqual(out["result"], "RERUN", out)
                self.assertEqual(self.rerun_ids(out), ["M2"], out)
                self.assertEqual(self.carried(out),
                                 {"M1": "killed", "M3": "killed", "M4": "timeout"}, out)

    def test_a_new_test_file_with_a_skip_or_focus_marker_forces_every_mutant(self):
        cases = (
            ("focus marker", "tests/c.test.ts", 'it.only("now", () => {});\n',
             'it("now", () => {});\n'),
            ("skip marker", "tests/c.test.ts", 'it.skip("later", () => {});\n',
             'it("later", () => {});\n'),
            ("python skip marker", "tests/test_c.py",
             "@pytest.mark.skip\ndef test_later():\n    pass\n",
             "def test_later():\n    pass\n"),
        )
        for name, rel, marked, plain in cases:
            with self.subTest(new_file=name):
                self.reset()
                self.first_pass()
                self.write(rel, marked)
                out = self.pick()
                self.assertEqual(out["result"], "RERUN_ALL", out)
                self.assertEqual(self.rerun_ids(out), EVERY_MUTANT, out)
                self.assertEqual(out["carried"], [], out)
                self.assertEqual(out["reason"], f"{rel}:1 — a skip or focus marker was added")
            with self.subTest(new_file=f"{name}, the control without it"):
                self.reset()
                self.first_pass()
                self.write(rel, plain)
                out = self.pick()
                self.assertEqual(out["result"], "RERUN", out)
                self.assertEqual(self.carried(out),
                                 {"M1": "killed", "M3": "killed", "M4": "timeout"}, out)

    def test_a_test_file_replaced_by_a_symlink_forces_every_mutant(self):
        self.first_pass()
        self.assertEqual(self.carried(self.pick()).get("M1"), "killed")  # the control
        (self.wt / "tests/a.test.ts").unlink()
        os.symlink("b.test.ts", self.wt / "tests/a.test.ts")
        out = self.pick()
        self.assertEqual(out["result"], "RERUN_ALL", out)
        self.assertEqual(self.rerun_ids(out), EVERY_MUTANT, out)
        self.assertEqual(out["carried"], [], out)
        self.assertEqual(out["reason"],
                         "tests/a.test.ts — a test file was replaced by another kind of file")

    def test_appending_to_a_test_file_without_a_final_newline_keeps_the_kills(self):
        old = MUT_FILES["tests/a.test.ts"].rstrip("\n")  # its last line, 5, is "});"
        for name, new in (("new file ends in a newline", old + "\n" + NEW_TS_TEST),
                          ("new file ends without one", old + "\n" + NEW_TS_TEST.rstrip("\n"))):
            with self.subTest(append=name):
                self.reset()
                self.write("tests/a.test.ts", old)
                self.first_pass()
                self.write("tests/a.test.ts", new)
                out = self.pick()
                self.assertEqual(out["result"], "RERUN", out)
                self.assertEqual(self.rerun_ids(out), ["M2"], out)
                self.assertEqual(self.carried(out),
                                 {"M1": "killed", "M3": "killed", "M4": "timeout"}, out)
        with self.subTest(append="the control: the old last line's text changes too"):
            self.reset()
            self.write("tests/a.test.ts", old)
            self.first_pass()
            self.write("tests/a.test.ts", old[:-len("});")] + "}); // done\n" + NEW_TS_TEST)
            out = self.pick()
            self.assertEqual(out["result"], "RERUN_ALL", out)
            self.assertEqual(out["carried"], [], out)
            self.assertEqual(out["reason"],
                             "tests/a.test.ts:5 — an existing test line was changed or removed")

    def test_a_caught_mutant_at_a_path_git_does_not_list_reruns(self):
        os.symlink("src", self.wt / "lib")
        self.git("add", "lib")
        self.git("commit", "-q", "-m", "lib")
        via_link = {**MUT_SET[0], "id": "M6", "file": "lib/a.ts"}
        self.add_mutant(via_link)
        self.write_record(results=[{**m, "status": MUT_STATUSES[m["id"]]} for m in MUT_SET]
                          + [{**via_link, "status": "killed"}])
        out = self.pick()
        why = {m["id"]: m["why"] for m in out["rerun"]}
        self.assertEqual(why.get("M6"), "lib/a.ts is not in the tree now", out)
        self.assertNotIn("M6", self.carried(out), out)
        self.assertEqual(self.carried(out).get("M1"), "killed", out)  # same code, via src/

    def test_no_record_means_every_mutant_runs(self):
        out = self.pick()  # a run started on 4.7: a set but no record
        self.assertEqual(out["result"], "RERUN_ALL", out)
        self.assertEqual(self.rerun_ids(out), EVERY_MUTANT, out)
        self.assertIn("no previous results were recorded", out["reason"], out)
        self.assertEqual(out["carried"], [], out)
        self.write_record()  # the control: with a record, the same set carries M1
        self.assertEqual(self.carried(self.pick()).get("M1"), "killed")

    def test_recorded_tree_must_be_a_tree_object_here(self):
        head = self.git("rev-parse", "HEAD").strip()
        for name, tree in (("unknown hash", "0" * 40), ("a commit id", head),
                           ("HEAD", "HEAD"), ("an option", "--output=x"), ("no tree", None)):
            with self.subTest(tree=name):
                self.reset()
                self.write_record()
                record = json.loads(self.record_file.read_text())
                if tree is None:
                    del record["tree"]
                else:
                    record["tree"] = tree
                self.record_file.write_text(json.dumps(record))
                out = self.pick()
                self.assertEqual(out["result"], "RERUN_ALL", out)
                self.assertEqual(self.rerun_ids(out), EVERY_MUTANT, out)
                self.assertEqual(out["carried"], [], out)
                self.assertIn("is not a tree in this repository", out["reason"], out)
                for where in (self.wt, self.tmp, self.cwd, Path.cwd()):
                    self.assertFalse((where / "x").exists(), where)

    def test_recorded_tree_must_be_a_full_tree_hash(self):
        # Both name the recorded tree to git, so only the hash pattern refuses them.
        for name in ("HEAD^{tree}", "a 12-character prefix"):
            with self.subTest(tree=name):
                self.reset()
                self.write_record()
                record = json.loads(self.record_file.read_text())
                record["tree"] = (name if name == "HEAD^{tree}"
                                  else record["tree"][:12])
                self.record_file.write_text(json.dumps(record))
                out = self.pick()
                self.assertEqual(out["result"], "RERUN_ALL", out)
                self.assertEqual(self.rerun_ids(out), EVERY_MUTANT, out)
                self.assertEqual(out["carried"], [], out)
        with self.subTest(tree="the full hash, the control"):
            self.reset()
            self.write_record()
            self.assertEqual(self.carried(self.pick()).get("M1"), "killed")

    def test_an_edited_binary_test_file_forces_every_mutant(self):
        path = self.wt / "tests/__snapshots__/a.png"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x01")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "snapshot")
        self.first_pass()
        path.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x02")
        out = self.pick()
        self.assertEqual(out["result"], "RERUN_ALL", out)
        self.assertEqual(self.rerun_ids(out), EVERY_MUTANT, out)
        self.assertEqual(out["carried"], [], out)
        self.assertIn("tests/__snapshots__/a.png", out["reason"] or "", out)

    def test_unusable_record_means_every_mutant_runs(self):
        good = [{**m, "status": MUT_STATUSES[m["id"]]} for m in MUT_SET]
        cases = (
            ("not JSON", "{not json"),
            ("a list", json.dumps(good)),
            ("results not a list", json.dumps({"tree": "x", "results": {"M1": "killed"}})),
            ("no status", [{k: v for k, v in good[0].items() if k != "status"}] + good[1:]),
            ("status passed", [{**good[0], "status": "passed"}] + good[1:]),
            ("bad status, id not in the set",
             good + [{"id": "M9", "file": "src/c.ts", "find": "x", "replace": "y",
                      "status": "passed"}]),
            ("two results for M1", good + [good[0]]),
            ("an id that is a list", good + [{**good[1], "id": ["M2"]}]),
        )
        for name, body in cases:
            with self.subTest(record=name):
                self.reset()
                if isinstance(body, list):
                    self.write_record(results=body)
                else:
                    self.record_file.write_text(body)
                out = self.pick()
                self.assertEqual(out["result"], "RERUN_ALL", out)
                self.assertEqual(self.rerun_ids(out), EVERY_MUTANT, out)
                self.assertEqual(out["carried"], [], out)
                self.assertIn("mutation-record.json", out["reason"], out)
                self.assertNotIn("\n", out["reason"], out)

    def test_unreadable_set_or_plain_folder_cannot_run(self):
        self.write_record()
        no_find = [{k: v for k, v in MUT_SET[0].items() if k != "find"}, *MUT_SET[1:]]
        for name, body in (("not JSON", "[{"), ("missing", None),
                           ("an entry without find", json.dumps(no_find))):
            with self.subTest(set=name):
                path = self.evidence / "mutation-set.json"
                if body is None:
                    path.unlink()
                else:
                    path.write_text(body)
                r = self.mutants("select")
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("ERROR:", r.stderr)
                self.assertIn("mutation-set.json", r.stderr)
                self.assertNotIn("rerun:", r.stdout)
                self.set_mutants(MUT_SET)
        with self.subTest(set="in a folder outside git"):
            plain = self.tmp / "plain" / ".auto-dev"
            (plain / "evidence").mkdir(parents=True)
            (plain / "evidence" / "mutation-set.json").write_text(json.dumps(MUT_SET))
            r = self.mutants("select", ad=plain)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertIn("ERROR:", r.stderr)
            self.assertIn("check-fresh.py", r.stderr)
            self.assertNotIn("rerun:", r.stdout)

    def test_each_malformed_set_cannot_run(self):
        self.write_record()
        m1 = MUT_SET[0]
        cases = (
            ("not a list", {}, "is not a JSON list"),
            ("an entry that is no object", [1], "entry 1 is not an object"),
            ("an empty id", [{**m1, "id": ""}], "entry 1 has no id"),
            ("no id", [{k: v for k, v in m1.items() if k != "id"}], "entry 1 has no id"),
            ("no file", [{k: v for k, v in m1.items() if k != "file"}],
             "entry 1 (M1) has no file"),
            ("a replace that is no string", [{**m1, "replace": None}],
             "entry 1 (M1) has no string replace"),
            ("two entries with one id", [m1, *MUT_SET[1:], {**MUT_SET[1], "id": "M1"}],
             "two entries for M1"),
        )
        for name, body, problem in cases:
            with self.subTest(set=name):
                (self.evidence / "mutation-set.json").write_text(json.dumps(body))
                r = self.mutants("select")
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("ERROR: evidence/mutation-set.json", r.stderr)
                self.assertIn(problem, r.stderr)
                self.assertNotIn("rerun:", r.stdout)
                self.assertNotIn("carried:", r.stdout)

    def test_pick_leaves_status_index_branch_and_untracked_files_alone(self):
        self.write_record()
        self.edit_line("src/b.ts", 40, '  const label = "bee";')
        self.write("src/d.ts", "  return d > 1;\n")
        self.add_mutant({"id": "M6", "file": "src/d.ts", "line": 1, "find": "d > 1",
                         "replace": "d >= 1", "condition": "2"})

        def snapshot():
            return [self.git(*args) for args in (
                ("status", "--porcelain", "--untracked-files=all"), ("diff",),
                ("diff", "--cached"), ("ls-files", "--stage"),
                ("ls-files", "--others", "--exclude-standard"), ("rev-parse", "HEAD"),
                ("symbolic-ref", "HEAD"))]

        before = snapshot()
        out = self.pick()
        self.assertEqual(snapshot(), before)
        self.assertEqual(self.git("ls-files", "--", "src/d.ts"), "")
        self.assertIn("M6", self.rerun_ids(out), out)
        self.assertIn("M3", self.rerun_ids(out), out)
        self.assertEqual(self.carried(out).get("M1"), "killed", out)


class MutantRecordTest(MutantsCase):
    def test_first_pass_records_every_result(self):
        t1 = self.tree()
        self.run_results(self.ran(MUT_STATUSES), 1)
        code, out = self.rec("--tree", t1)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["result"], "RECORDED", out)
        self.assertEqual(out["summary"], "4 mutants: 2 killed · 1 timeout · 1 survived "
                                         "· 0 invalid · 0 carried forward")
        self.assertEqual(out["survived"], ["M2 src/a.ts:14"])
        record = json.loads(self.record_file.read_text())
        self.assertEqual(record["tree"], t1)
        self.assertEqual({r["id"]: r["status"] for r in record["results"]}, MUT_STATUSES)
        self.assertNotIn("output", json.dumps(record))

    def test_recorded_pass_becomes_the_next_baseline(self):
        self.first_pass()
        lines = self.read("src/a.ts").split("\n")  # correction 1: M1 moves to line 12
        self.write("src/a.ts", "\n".join([*lines[:9], "  // guard", "  // more", *lines[9:]]))
        self.assertEqual(self.rerun_ids(self.pick()), ["M1", "M2"])
        t2 = self.tree()
        self.run_results(self.ran({"M1": "killed", "M2": "killed"}, {"M1": 12, "M2": 16}), 0)
        code, out = self.rec("--tree", t2)
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(self.record_file.read_text())["tree"], t2)
        self.edit_line("src/b.ts", 40, '  const label = "bee";')  # correction 2
        out = self.pick()
        self.assertEqual(self.rerun_ids(out), ["M3"], out)
        self.assertEqual(self.carried(out), {"M1": "killed", "M2": "killed", "M4": "timeout"})
        self.assertEqual({m["id"]: m["line"] for m in out["carried"]}["M1"], 12)

    def test_unfinished_pass_keeps_the_old_record(self):
        def interrupted():
            self.run_results(self.ran({"M1": "killed", "M2": "killed"}), 6)

        def never_ended():
            self.run_results(self.ran({"M1": "killed", "M2": "killed"}), None)

        def no_results():
            (self.evidence / "mutate.exit").write_text("0\n")

        for name, run in (("exit 6", interrupted), ("no exit file", never_ended),
                          ("no results file", no_results)):
            with self.subTest(run=name):
                self.reset()
                self.first_pass()
                kept = self.record_file.read_bytes()
                self.edit_line("src/a.ts", 3, "export const a3 = 33;")  # correction 1
                run()
                code, out = self.rec("--tree", self.tree())
                self.assertEqual(code, 3, out)
                self.assertEqual(out["result"], "KEPT", out)
                self.assertEqual(self.record_file.read_bytes(), kept)
                self.edit_line("src/b.ts", 40, '  const label = "bee";')  # correction 2
                out = self.pick()  # still compared with pass 1
                self.assertEqual(self.rerun_ids(out), ["M1", "M2", "M3"], out)
                self.assertEqual(self.carried(out), {"M4": "timeout"}, out)

    def test_a_re_check_whose_named_mutants_were_all_invalid_records(self):
        # mutate.py writes every result, then exits 8 when none was applied.
        self.first_pass({**MUT_STATUSES, "M2": "invalid"}, code=0)
        self.append("tests/a.test.ts", NEW_TS_TEST)  # a correction only adds a test
        out = self.pick()
        self.assertEqual(self.rerun_ids(out), ["M2"], out)
        self.run_results(self.ran({"M2": "invalid"}), 8)
        t2 = self.tree()
        code, out = self.rec("--tree", t2)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["result"], "RECORDED", out)
        self.assertEqual(out["summary"], "4 mutants: 2 killed · 1 timeout · 0 survived "
                                         "· 1 invalid · 3 carried forward")
        self.assertEqual(out["survived"], [], out)
        record = json.loads(self.record_file.read_text())
        self.assertEqual(record["tree"], t2)
        self.assertEqual({r["id"]: r["status"] for r in record["results"]},
                         {**MUT_STATUSES, "M2": "invalid"})
        for name in ("mutants.json.results.json", "mutate.exit"):
            (self.evidence / name).unlink()
        out = self.pick()
        self.assertEqual(out["base"], t2, out)
        self.assertEqual(self.rerun_ids(out), ["M2"], out)
        self.assertEqual(self.carried(out), {"M1": "killed", "M3": "killed", "M4": "timeout"})

    def test_a_pass_that_cannot_be_recorded_keeps_whatever_record_there_is(self):
        with self.subTest(record="none", run="the scoped tests failed unmutated"):
            self.reset()
            (self.evidence / "mutate.exit").write_text("3\n")
            code, out = self.rec("--tree", self.tree())
            self.assertEqual(code, 3, out)
            self.assertEqual(out["result"], "KEPT", out)
            self.assertIn("(there is none)", out["message"])
            self.assertFalse(self.record_file.exists())
        with self.subTest(record="none", run="the code changed during the pass"):
            self.reset()
            noted = self.tree()
            self.run_results(self.ran(MUT_STATUSES), 1)
            self.edit_line("src/notes.ts", 2, "export const note = 0;")
            code, out = self.rec("--tree", noted)
            self.assertEqual(code, 3, out)
            self.assertEqual(out["result"], "KEPT", out)
            self.assertIn("(there is none)", out["message"])
            self.assertIn("the code changed during the pass", out["message"])
            self.assertFalse(self.record_file.exists())
        with self.subTest(record="unusable", run="interrupted"):
            self.reset()
            self.record_file.write_text("{not json")
            self.run_results(self.ran(MUT_STATUSES), 6)
            code, out = self.rec("--tree", self.tree())
            self.assertEqual(code, 3, out)
            self.assertEqual(out["result"], "KEPT", out)
            self.assertIn("(it is unusable)", out["message"])
            self.assertEqual(self.record_file.read_bytes(), b"{not json")

    def test_any_id_the_set_accepts_records_and_prints(self):
        self.set_mutants([{**MUT_SET[0], "id": "M 1"}, *MUT_SET[1:]])
        self.run_results(self.ran({"M 1": "survived", "M2": "survived", "M3": "killed",
                                   "M4": "killed"}), 1)
        r = self.mutants("record", "--tree", self.tree())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = [line.strip() for line in r.stdout.splitlines()]
        self.assertTrue(lines[0].startswith("RECORDED: 4 result(s)"), r.stdout)
        self.assertEqual([ln for ln in lines if ln.startswith("survived:")],
                         ["survived: M 1 src/a.ts:10", "survived: M2 src/a.ts:14"])
        ids = [x["id"] for x in json.loads(self.record_file.read_text())["results"]]
        self.assertEqual(ids, ["M 1", "M2", "M3", "M4"])

    def test_the_only_named_mutant_leaving_the_set_records_the_carried_ones(self):
        self.first_pass({**MUT_STATUSES, "M2": "killed", "M4": "survived"})
        (self.wt / "src/c.ts").unlink()  # M4's file is gone
        self.assertEqual(self.rerun_ids(self.pick()), ["M4"])
        self.set_mutants([m for m in MUT_SET if m["id"] != "M4"])
        self.assertFalse((self.evidence / "mutate.exit").exists())  # mutate.py never ran
        t2 = self.tree()
        code, out = self.rec("--tree", t2)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["result"], "RECORDED", out)
        self.assertEqual(out["summary"], "3 mutants: 3 killed · 0 timeout · 0 survived "
                                         "· 0 invalid · 3 carried forward")
        record = json.loads(self.record_file.read_text())
        self.assertEqual(record["tree"], t2)
        self.assertEqual([x["id"] for x in record["results"]], ["M1", "M2", "M3"])

    def test_a_carried_mutant_that_ran_this_pass_takes_this_run_s_result(self):
        self.first_pass()
        self.assertEqual(self.rerun_ids(self.pick()), ["M2"])
        # The whole set ran (after a repaired set, say): M1 survived this time;
        # M3's result is for other code, so it is no result of M3's.
        m3_elsewhere = {**MUT_SET[2], "find": "limit < 6", "status": "survived"}
        self.run_results(self.ran({"M1": "survived", "M2": "killed"}) + [m3_elsewhere], 1)
        code, out = self.rec("--tree", self.tree())
        self.assertEqual(code, 0, out)
        self.assertEqual(out["summary"], "4 mutants: 2 killed · 1 timeout · 1 survived "
                                         "· 0 invalid · 2 carried forward")
        self.assertEqual(out["survived"], ["M1 src/a.ts:10"])
        record = json.loads(self.record_file.read_text())
        self.assertEqual({x["id"]: x["status"] for x in record["results"]},
                         {"M1": "survived", "M2": "killed", "M3": "killed", "M4": "timeout"})
        for name in ("mutants.json.results.json", "mutate.exit"):
            (self.evidence / name).unlink()
        self.assertEqual(self.rerun_ids(self.pick()), ["M1"])

    def test_code_moving_under_the_pass_keeps_the_old_record(self):
        self.first_pass()
        kept = self.record_file.read_bytes()
        self.edit_line("src/a.ts", 3, "export const a3 = 33;")
        t2 = self.tree()
        self.run_results(self.ran({"M1": "killed", "M2": "killed"}), 0)
        self.edit_line("src/notes.ts", 2, "export const note = 0;")  # after T2 was noted
        for tree in (t2, "changed during the run"):
            with self.subTest(tree=tree):
                code, out = self.rec("--tree", tree)
                self.assertEqual(code, 3, out)
                self.assertEqual(out["result"], "KEPT", out)
                self.assertIn("the code changed during the pass", out["message"])
                self.assertEqual(self.record_file.read_bytes(), kept)

    def test_named_mutant_without_a_result_is_refused(self):
        self.first_pass()
        kept = self.record_file.read_bytes()
        self.edit_line("src/a.ts", 3, "export const a3 = 33;")
        self.assertEqual(self.rerun_ids(self.pick()), ["M1", "M2"])
        self.run_results(self.ran({"M1": "killed"}), 1)
        code, out = self.rec("--tree", self.tree())
        self.assertEqual(code, 1, out)
        self.assertEqual(out["result"], "INCOMPLETE", out)
        self.assertEqual(out["missing"], ["M2"], out)
        self.assertEqual(self.record_file.read_bytes(), kept)

    def test_nothing_to_run_still_records_the_carried_results(self):
        self.first_pass({**MUT_STATUSES, "M2": "killed"}, code=0)
        self.append("tests/b.test.ts", NEW_TS_TEST)
        self.assertEqual(self.rerun_ids(self.pick()), [])
        # A results file left from an earlier run must not count.
        self.run_results(self.ran({"M1": "survived"}), 1)
        t2 = self.tree()
        code, out = self.rec("--tree", t2)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["summary"], "4 mutants: 3 killed · 1 timeout · 0 survived "
                                         "· 0 invalid · 4 carried forward")
        record = json.loads(self.record_file.read_text())
        self.assertEqual(record["tree"], t2)
        self.assertEqual({r["id"]: r["status"] for r in record["results"]},
                         {**MUT_STATUSES, "M2": "killed"})

    def test_summary_counts_each_mutant_once(self):
        self.write_record({"M1": "killed", "M2": "survived", "M3": "killed", "M4": "killed"})
        self.add_mutant(M5_AT_20)
        out = self.pick()
        self.assertEqual(self.rerun_ids(out), ["M2", "M5"], out)
        self.run_results(self.ran({"M2": "killed", "M5": "survived"}), 1)
        code, out = self.rec("--tree", self.tree())
        self.assertEqual(code, 0, out)
        self.assertEqual(out["summary"], "5 mutants: 4 killed · 0 timeout · 1 survived "
                                         "· 0 invalid · 3 carried forward")
        self.assertEqual(out["survived"], ["M5 src/b.ts:20"])
        self.assertEqual(len(json.loads(self.record_file.read_text())["results"]), 5)

    def test_mutant_removed_from_the_set_is_not_recorded(self):
        self.first_pass()
        self.delete_line("src/a.ts", 14)  # M2's code is gone
        self.set_mutants([m for m in MUT_SET if m["id"] != "M2"])
        self.run_results(self.ran({"M1": "killed"}), 0)
        code, out = self.rec("--tree", self.tree())
        self.assertEqual(code, 0, out)
        self.assertTrue(out["summary"].startswith("3 mutants: "), out)
        ids = [r["id"] for r in json.loads(self.record_file.read_text())["results"]]
        self.assertEqual(ids, ["M1", "M3", "M4"])

    def test_record_without_a_tree_cannot_run(self):
        self.run_results(self.ran(MUT_STATUSES), 1)
        r = self.mutants("record")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("mutants record needs --tree", r.stderr)
        self.assertFalse(self.record_file.exists())

    def select_and_record_with_saved_cold_run(self, saved):
        """The last pass killed M1 and M2 and saw M3 survive; select, re-run M3
        (killed), record. `saved` is the saved cold-run time's text beside the
        set, or None for a set as 4.8.0 left it, with no saved time."""
        self.reset()
        self.set_mutants(MUT_SET[:3])
        cold = self.evidence / "mutation-cold-run.txt"
        if saved is None:
            cold.unlink(missing_ok=True)
        else:
            cold.write_text(saved)
        last = {"M1": "killed", "M2": "killed", "M3": "survived"}
        self.write_record(results=[{**m, "status": last[m["id"]]} for m in MUT_SET[:3]])
        text = self.mutants("select")
        picked = self.mutants("select", "--json")
        self.run_results(self.ran({"M3": "killed"}), 0)
        recorded = self.mutants("record", "--json", "--tree", self.tree())
        return [(r.returncode, r.stdout, r.stderr) for r in (text, picked, recorded)]

    def test_a_saved_cold_run_time_changes_nothing_select_and_record_report(self):
        without = self.select_and_record_with_saved_cold_run(None)
        saved = self.select_and_record_with_saved_cold_run("42\n")
        (code, text, err), (_, picked, _), (rcode, recorded, rerr) = saved
        self.assertEqual(code, 0, text + err)
        self.assertEqual(text.splitlines()[0].strip(), "RERUN: 1 to re-run, 2 carried forward")
        self.assertEqual([m["id"] for m in json.loads(picked)["rerun"]], ["M3"], picked)
        self.assertEqual(rcode, 0, recorded + rerr)
        self.assertEqual(json.loads(recorded)["result"], "RECORDED", recorded)
        self.assertEqual(saved, without)

    def test_a_set_without_a_usable_saved_cold_run_time_selects_and_records_as_before(self):
        before = self.select_and_record_with_saved_cold_run(None)  # a set 4.8.0 wrote
        for code, out, err in before:
            self.assertEqual(code, 0, out + err)
        self.assertEqual(before[0][1].splitlines()[0].strip(),
                         "RERUN: 1 to re-run, 2 carried forward")
        for saved in ("abc\n", "0\n", "-5\n", "-0.5\n", ""):
            with self.subTest(saved=saved):
                self.assertEqual(self.select_and_record_with_saved_cold_run(saved), before)



class MutantColdRunFileTest(MutantsCase):
    """The verifier keeps its cold test-run time in evidence/mutation-cold-run.txt,
    beside the set. `mutants select` and `mutants record` never read it."""

    def outcome(self, stored):
        """Each command's (code, stdout, stderr) with `stored` as the timing
        file's text (None: no file), and the file's text afterwards."""
        self.reset()
        self.set_mutants(MUT_SET[:3])
        cold = self.evidence / "mutation-cold-run.txt"
        if stored is None:
            cold.unlink(missing_ok=True)
        else:
            cold.write_text(stored)
        statuses = {"M1": "killed", "M2": "killed", "M3": "survived"}
        self.write_record(results=[{**m, "status": statuses[m["id"]]} for m in MUT_SET[:3]])
        calls = [self.mutants("select"), self.mutants("select", "--json")]
        self.run_results(self.ran({"M3": "killed"}), 0)
        calls.append(self.mutants("record", "--json", "--tree", self.tree()))
        return ([(r.returncode, r.stdout, r.stderr) for r in calls],
                cold.read_text() if cold.exists() else None)

    def test_a_stored_cold_time_leaves_select_and_record_output_unchanged(self):
        baseline, left = self.outcome(None)  # a set as 4.8 left it
        self.assertIsNone(left)
        (code, text, _), (jcode, js, _), (rcode, rec, _) = baseline
        self.assertEqual(code, 0, text)
        self.assertEqual(text.splitlines()[0], "RERUN: 1 to re-run, 2 carried forward", text)
        self.assertEqual(jcode, 0, js)
        picked = json.loads(js)
        self.assertEqual(self.rerun_ids(picked), ["M3"])
        self.assertEqual(self.carried(picked), {"M1": "killed", "M2": "killed"})
        self.assertEqual(rcode, 0, rec)
        recorded = json.loads(rec)
        self.assertEqual(recorded["result"], "RECORDED")
        self.assertEqual(recorded["summary"], "3 mutants: 3 killed · 0 timeout · 0 survived "
                                              "· 0 invalid · 2 carried forward")
        for stored in ("42\n", "abc\n", "0\n", "-5\n", ""):
            with self.subTest(stored=stored):
                calls, left = self.outcome(stored)
                self.assertEqual(calls, baseline)
                self.assertEqual(left, stored)

class RunCommandTest(unittest.TestCase):
    """`autodev.py run`: the profile's own commands, run in the worktree."""

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.wt = self.tmp / "my app"
        self.ad = self.wt / ".auto-dev"
        self.ad.mkdir(parents=True)
        (self.wt / "src").mkdir()
        (self.wt / "src" / "a b.test.ts").write_text("x\n")
        (self.wt / "src" / "c.test.ts").write_text("y\n")
        self.cwd = self.tmp / "elsewhere"
        self.cwd.mkdir()
        py = shlex.quote(sys.executable)
        # Each command prints where it ran and the arguments it got.
        echo = f"{py} -c 'import os, sys; print(os.getcwd()); print(sys.argv[1:])'"
        self.gate = [
            {"kind": "lint", "command": f"{echo} lint", "report": "LINT.md",
             "files": f"{echo} lint-files <files>"},
            {"kind": "typecheck", "command": f"{py} -c 'import sys; print(\"boom\"); "
                                             f"sys.exit(4)'", "report": "TYPECHECK.md"},
            {"kind": "test", "command": f"{echo} all", "report": "TEST.md",
             "files": f"{echo} some <files> --verbose"},
            {"kind": "build", "command": f"{py} -c 'import time; time.sleep(30)'",
             "report": "BUILD.md"},
        ]
        (self.ad / "state.json").write_text(json.dumps(
            {"schema": 6, "worktree": str(self.wt), "settings": {"gate": self.gate}}))

    def run_(self, *args):
        cut = args.index("--") if "--" in args else len(args)  # --dir goes before `--`
        return subprocess.run([sys.executable, str(AUTODEV), "run", *args[:cut], "--dir",
                               str(self.ad), *args[cut:]], capture_output=True, text=True,
                              cwd=self.cwd, check=False)

    def output_of(self, r):
        line = next(x for x in r.stdout.splitlines() if x.startswith("  output: "))
        return Path(line[len("  output: "):].rsplit(" (", 1)[0])

    def test_test_runs_the_profiles_command_in_the_worktree(self):
        r = self.run_("test")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("PASSED: "), r.stdout)
        self.assertIn(f"`{self.gate[2]['command']}` exited 0", r.stdout)
        out = self.output_of(r)
        self.assertEqual(out.parent, (self.ad / "tmp" / "run").resolve())
        self.assertEqual(out.read_text().splitlines(), [str(self.wt), "['all']"])
        self.assertIn(f"    {self.wt}", r.stdout)  # the tail is printed
        # A second run gets its own file.
        self.assertNotEqual(self.output_of(self.run_("test")), out)

    def test_gate_by_number_or_report_name(self):
        r = self.run_("gate", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['lint']", r.stdout)
        self.assertEqual(self.output_of(r).name, "gate-1-1.txt")
        for name in ("LINT.md", "lint"):
            self.assertIn("['lint']", self.run_("gate", name).stdout)

    def test_a_failing_command_exits_1_with_its_output(self):
        r = self.run_("gate", "TYPECHECK", "--json")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual((data["result"], data["exit_code"]), ("FAILED", 4))
        self.assertEqual(data["tail"], ["boom"])

    def test_files_runs_the_scoped_form_with_quoted_relative_paths(self):
        r = self.run_("test", "--files", str(self.wt / "src" / "a b.test.ts"),
                      "src/c.test.ts")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['some', 'src/a b.test.ts', 'src/c.test.ts', '--verbose']",
                      r.stdout)
        self.assertIn(f"    {self.wt}", r.stdout)

    def test_files_is_refused_without_a_scoped_form_or_outside_the_worktree(self):
        outside = self.tmp / "x.test.ts"
        outside.write_text("z\n")
        for args, said in ((("gate", "2", "--files", "src/c.test.ts"), "no scoped form"),
                           (("test", "--files", str(outside)), "outside the worktree"),
                           (("test", "--files", "src/../../x.test.ts"),
                            "outside the worktree"),
                           (("test", "--files", "src/nope.ts"), "does not exist"),
                           (("gate", "9"), "no check 9"),
                           (("gate", "NOPE"), "no gate check has the report"),
                           (("test", "--out", str(self.tmp / "o.txt")),
                            "is not under")):
            r = self.run_(*args)
            self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
            self.assertIn(said, r.stderr, args)
        self.assertFalse((self.tmp / "o.txt").exists())

    def test_out_saves_the_output_under_the_artifact_dir(self):
        target = self.ad / "evidence" / "acceptance.txt"
        r = self.run_("test", "--files", "src/c.test.ts", "--out", str(target))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("src/c.test.ts", target.read_text())

    def test_a_timeout_exits_3(self):
        r = self.run_("gate", "BUILD", "--timeout", "1")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("TIMED_OUT: "), r.stdout)

    def test_out_never_replaces_the_runs_state_or_its_manifest(self):
        state = (self.ad / "state.json").read_text()
        manifest = self.ad / "acceptance" / "MANIFEST.md"
        manifest.parent.mkdir(parents=True)
        manifest.write_text("sealed\n")
        for target in (self.ad / "state.json", manifest, self.ad / "evidence",
                       self.ad / "PLAN.md"):
            r = self.run_("test", "--out", str(target))
            self.assertEqual(r.returncode, 2, (target, r.stdout, r.stderr))
            self.assertIn("is not under", r.stderr)
        self.assertEqual((self.ad / "state.json").read_text(), state)
        self.assertEqual(manifest.read_text(), "sealed\n")
        base_run = self.ad / "acceptance" / "base-run" / "P1.txt"
        self.assertEqual(self.run_("test", "--out", str(base_run)).returncode, 0)
        self.assertTrue(base_run.exists())

    def test_dir_is_required(self):
        r = subprocess.run([sys.executable, str(AUTODEV), "run", "test"],
                           capture_output=True, text=True, cwd=self.wt, check=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("--dir", r.stderr)

    def test_other_refusals(self):
        (self.ad / "state.json").write_text(json.dumps(
            {"schema": 6, "worktree": str(self.wt), "settings": {"gate": self.gate[:2]}}))
        r = self.run_("test")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no `kind: test` check", r.stderr)
        r = self.run_("test", "LINT")
        self.assertEqual(r.returncode, 2)
        self.assertIn("takes no check name", r.stderr)

    def test_tail_limits_the_printed_lines(self):
        r = self.run_("test", "--tail", "1")
        self.assertIn("the last 1 of its lines", r.stdout)
        self.assertIn("    ['all']", r.stdout)
        self.assertNotIn(f"    {self.wt}", r.stdout)

    def test_file_names_are_never_shell_syntax_or_options(self):
        odd = ["src/$(touch PWNED);x.ts", "-x.ts"]
        for name in odd:
            (self.wt / name).write_text("z\n")
        os.symlink("c.test.ts", self.wt / "src" / "link.test.ts")
        r = self.run_("test", "--files", odd[0], str(self.wt / odd[1]), "src/link.test.ts")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['some', 'src/$(touch PWNED);x.ts', './-x.ts', "
                      "'src/link.test.ts', '--verbose']", r.stdout)
        self.assertFalse((self.wt / "PWNED").exists())
        self.assertFalse((self.wt / "src" / "PWNED").exists())

    def gone(self, pidfile):
        """Whether every pid written to pidfile is gone, within a few seconds."""
        for _ in range(50):
            pids = [int(p) for p in pidfile.read_text().split()] if pidfile.exists() else []
            alive = []
            for pid in pids:
                try:
                    os.kill(pid, 0)
                    alive.append(pid)
                except OSError:
                    pass
            if pids and not alive:
                return True
            time.sleep(0.1)
        return False

    def sleepers(self):
        """A gate check that starts two sleeps, one in the background, and
        writes their pids to a file."""
        pidfile = self.tmp / "pids"
        self.gate[3]["command"] = (f"sleep 30 & echo $! > {shlex.quote(str(pidfile))}; "
                                   f"sleep 31 & echo $! >> {shlex.quote(str(pidfile))}; wait")
        (self.ad / "state.json").write_text(json.dumps(
            {"schema": 6, "worktree": str(self.wt), "settings": {"gate": self.gate}}))
        return pidfile

    @unittest.skipIf(os.name == "nt", "POSIX process groups")
    def test_a_timeout_stops_everything_the_command_started(self):
        pidfile = self.sleepers()
        r = self.run_("gate", "BUILD", "--timeout", "1")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertTrue(self.gone(pidfile))

    @unittest.skipIf(os.name == "nt", "POSIX signals")
    def test_a_signal_stops_everything_the_command_started(self):
        pidfile = self.sleepers()
        proc = subprocess.Popen([sys.executable, str(AUTODEV), "run", "gate", "BUILD",
                                 "--dir", str(self.ad)], cwd=self.cwd,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for _ in range(50):
            if pidfile.exists() and len(pidfile.read_text().split()) == 2:
                break
            time.sleep(0.1)
        proc.send_signal(signal.SIGTERM)
        _out, err = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 2, err)
        self.assertIn("was stopped by a signal", err)
        self.assertTrue(self.gone(pidfile))

    def test_show_prints_the_command_and_runs_nothing(self):
        r = self.run_("test", "--files", "src/c.test.ts", "--show")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.strip(),
                         "COMMAND: " + self.gate[2]["files"].replace("<files>", "src/c.test.ts"))
        self.assertFalse((self.ad / "tmp").exists())

    def test_gate_by_kind_when_no_report_matches(self):
        r = self.run_("gate", "typecheck")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("boom", r.stdout)

    def test_an_absolute_path_through_a_symlinked_folder(self):
        link = self.tmp / "linked"
        os.symlink(self.tmp, link)
        r = self.run_("test", "--files", str(link / "my app" / "src" / "c.test.ts"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("'src/c.test.ts'", r.stdout)

    @unittest.skipIf(os.name == "nt", "POSIX process groups")
    def test_a_passing_command_leaves_nothing_running(self):
        pidfile = self.tmp / "pids"
        self.gate[3]["command"] = f"sleep 30 & echo $! > {shlex.quote(str(pidfile))}"
        (self.ad / "state.json").write_text(json.dumps(
            {"schema": 6, "worktree": str(self.wt), "settings": {"gate": self.gate}}))
        r = self.run_("gate", "BUILD")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.gone(pidfile))

    def test_args_after_dashes_are_appended_quoted(self):
        r = self.run_("test", "--files", "src/c.test.ts", "--", "--grep", "a b",
                      "$(touch PWNED)", "src/c.test.ts:3")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['some', 'src/c.test.ts', '--verbose', '--grep', 'a b', "
                      "'$(touch PWNED)', 'src/c.test.ts:3']", r.stdout)
        self.assertFalse((self.wt / "PWNED").exists())
        # Without --files, after the whole command; an option after `--` is
        # the command's, not run's own.
        r = self.run_("gate", "1", "--", "--out", "x", "--show")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['lint', '--out', 'x', '--show']", r.stdout)

    def test_args_go_where_the_command_has_the_placeholder(self):
        self.gate[2]["command"] = self.gate[2]["command"].replace(" all", " all <args> end")
        (self.ad / "state.json").write_text(json.dumps(
            {"schema": 6, "worktree": str(self.wt), "settings": {"gate": self.gate}}))
        r = self.run_("test", "--", "-k", "x")
        self.assertIn("['all', '-k', 'x', 'end']", r.stdout)
        r = self.run_("test")  # with none, the placeholder goes
        self.assertIn("['all', 'end']", r.stdout)
        r = self.run_("test", "--show")
        self.assertNotIn("<args>", r.stdout)
        # A path that names a placeholder is never filled in again.
        (self.wt / "src" / "<args>.ts").write_text("z\n")
        self.gate[2]["files"] = self.gate[2]["files"].replace("<files>", "<files> <args>")
        (self.ad / "state.json").write_text(json.dumps(
            {"schema": 6, "worktree": str(self.wt), "settings": {"gate": self.gate}}))
        r = self.run_("test", "--files", "src/<args>.ts", "--", "-k", "x")
        self.assertIn("['some', 'src/<args>.ts', '-k', 'x', '--verbose']", r.stdout)

    def test_args_go_into_the_test_id_form_too(self):
        # `--tests` picks the test-ID form; the words after `--` go into it,
        # at <args> or at its end, as they do for the other forms.
        self.set_test_check(tests="<runner> pick <tests> --verbose")
        r = self.run_("test", "--tests", "a b", "--", "--bail", "c d")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['pick', 'a b', '--verbose', '--bail', 'c d']", r.stdout)
        self.assertIn("  scope: tests", r.stdout.splitlines())
        self.set_test_check(tests="<runner> pick <args> <test> --verbose")
        r = self.run_("gate", "3", "--tests", "a b", "--", "--bail")
        self.assertIn("['pick', '--bail', 'a b', '--verbose']", r.stdout)
        r = self.run_("gate", "3", "--tests", "a b")  # with none, <args> goes
        self.assertIn("['pick', 'a b', '--verbose']", r.stdout)
        # A test ID that names <args> is never filled in again.
        r = self.run_("gate", "3", "--tests", "<args>", "--", "-x")
        self.assertIn("['pick', '-x', '<args>', '--verbose']", r.stdout)

    def test_a_command_with_args_keeps_its_measured_timeout(self):
        # The quality gate saves a whole run under the command it ran, with
        # <args> removed; the default timeout reads it under that name.
        self.gate[1]["command"] += " <args>"
        (self.ad / "state.json").write_text(json.dumps(
            {"schema": 6, "worktree": str(self.wt), "settings": {"gate": self.gate}}))
        self.plant_timing(self.gate[1]["command"][:-len(" <args>")], 400)
        r, data = self.run_json("gate", "2")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(data.get("timeout"), 800, data)
        self.assertNotIn("<args>", data.get("command"))

    def test_without_state_it_could_not_run(self):
        (self.ad / "state.json").unlink()
        r = self.run_("test")
        self.assertEqual(r.returncode, 2)

    def test_test_runs_the_first_test_check_with_a_scoped_form(self):
        py = shlex.quote(sys.executable)
        echo = f"{py} -c 'import os, sys; print(os.getcwd()); print(sys.argv[1:])'"
        gate = [{"kind": "lint", "command": f"{echo} lint", "report": "LINT.md"},
                {"kind": "test", "command": f"{echo} repo", "report": "CHECKS.md"},
                {"kind": "test", "command": f"{echo} all", "report": "TEST.md",
                 "files": f"{echo} some <files> --verbose"}]
        (self.ad / "state.json").write_text(json.dumps(
            {"schema": 6, "worktree": str(self.wt), "settings": {"gate": gate}}))
        r = self.run_("test", "--files", "src/c.test.ts")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("PASSED"), r.stdout)
        self.assertIn("['some', 'src/c.test.ts', '--verbose']", r.stdout)
        r = self.run_("test")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['all']", r.stdout)
        self.assertNotIn("['repo']", r.stdout)

    def test_without_a_scoped_test_check_test_runs_the_first(self):
        py = shlex.quote(sys.executable)
        echo = f"{py} -c 'import os, sys; print(os.getcwd()); print(sys.argv[1:])'"
        gate = [{"kind": "test", "command": f"{echo} first", "report": "TEST.md"},
                {"kind": "test", "command": f"{echo} second", "report": "CHECKS.md"}]
        (self.ad / "state.json").write_text(json.dumps(
            {"schema": 6, "worktree": str(self.wt), "settings": {"gate": gate}}))
        r = self.run_("test")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['first']", r.stdout)
        self.assertNotIn("['second']", r.stdout)
        r = self.run_("test", "--files", "src/c.test.ts")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("no scoped form", r.stderr)

    def set_test_check(self, **forms):
        """Make check 3 the test check with only these forms (`files`, `tests`,
        `tests_example`); `<runner>` stands for a command that prints its argv."""
        py = shlex.quote(sys.executable)
        echo = f"{py} -c 'import os, sys; print(os.getcwd()); print(sys.argv[1:])'"
        self.gate[2] = {"kind": "test", "command": f"{echo} all", "report": "TEST.md",
                        **{k: v.replace("<runner>", echo) for k, v in forms.items()}}
        (self.ad / "state.json").write_text(json.dumps(
            {"schema": 6, "worktree": str(self.wt), "settings": {"gate": self.gate}}))

    def run_outputs(self):
        """The output files `run` has saved so far."""
        folder = self.ad / "tmp" / "run"
        return sorted(folder.iterdir()) if folder.exists() else []

    def copied_line(self, text, ending):
        """The command in `text` that ends with `ending`, from its `python3`."""
        line = next((x for x in text.splitlines() if ending in x and "python3 " in x), "")
        self.assertTrue(line, text)
        return line[line.index("python3 "):line.index(ending) + len(ending)]

    def test_tests_gives_each_test_id_to_the_test_id_form_as_one_argument(self):
        self.set_test_check(files="<runner> some <files> --verbose",
                            tests="<runner> pick <tests> --verbose")
        r = self.run_("test", "--tests", "todos deletes one", "src/a.test.ts:14")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("PASSED: "), r.stdout)
        self.assertIn("['pick', 'todos deletes one', 'src/a.test.ts:14', '--verbose']",
                      r.stdout)
        self.assertIn("  scope: tests", r.stdout.splitlines())
        r = self.run_("test", "--tests", "todos deletes one", "src/a.test.ts:14", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout).get("scope"), "tests")

    def test_run_gate_with_tests_uses_that_checks_test_id_form(self):
        self.set_test_check(tests="<runner> pick <tests> --verbose")
        r = self.run_("gate", "3", "--tests", "todos deletes one", "src/a.test.ts:14")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['pick', 'todos deletes one', 'src/a.test.ts:14', '--verbose']",
                      r.stdout)
        self.assertIn("  scope: tests", r.stdout.splitlines())

    def test_an_empty_dash_led_or_multi_line_test_id_is_refused_and_nothing_runs(self):
        self.set_test_check(tests="<runner> pick <tests> --verbose")
        for args, named in ((("--tests", ""), ""), (("--tests=-x",), "-x"),
                            (("--tests", "a\ntouch PWNED"), "touch PWNED")):
            r = self.run_("test", *args)
            self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
            self.assertIn("ERROR:", r.stdout + r.stderr, args)
            self.assertNotIn("unrecognized arguments", r.stdout + r.stderr, args)
            self.assertIn(named, r.stdout + r.stderr, args)
            self.assertEqual(self.run_outputs(), [], args)
        self.assertEqual(list(self.tmp.rglob("PWNED")), [])

    def test_tests_with_no_test_id_form_falls_back_to_files_then_to_the_whole_check(self):
        # setUp's test check has a files form and no test-ID form.
        r = self.run_("test", "--tests", "deletes one", "--files", "src/c.test.ts")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['some', 'src/c.test.ts', '--verbose']", r.stdout)
        self.assertIn("  scope: files — the check has no tests form", r.stdout.splitlines())
        r = self.run_("test", "--tests", "deletes one")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("    ['all']", r.stdout.splitlines())
        self.assertIn("  scope: whole — the check has no tests form and no --files was given",
                      r.stdout.splitlines())

    def test_files_alone_still_runs_the_scoped_form_or_is_refused_without_one(self):
        r = self.run_("test", "--files", "src/c.test.ts")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['some', 'src/c.test.ts', '--verbose']", r.stdout)
        r = self.run_("gate", "2", "--files", "src/c.test.ts")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("no scoped form", r.stderr)

    def test_a_missing_path_is_refused_even_when_the_test_id_form_would_run(self):
        self.set_test_check(files="<runner> some <files> --verbose",
                            tests="<runner> pick <tests> --verbose")
        r = self.run_("test", "--tests", "x", "--files", "src/nope.ts")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("does not exist", r.stderr)
        self.assertEqual(self.run_outputs(), [])

    def test_a_whole_run_test_warns_and_gives_ready_to_copy_scoped_lines(self):
        self.set_test_check(files="<runner> some <files> --verbose",
                            tests="<runner> pick <tests> --verbose",
                            tests_example="src/todos/delete.test.ts:14")
        r = self.run_("test")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("    ['all']", r.stdout.splitlines())
        lines = r.stdout.splitlines()
        warned = [i for i, x in enumerate(lines) if x.startswith("  warning:")]
        self.assertEqual(len(warned), 1, r.stdout)
        self.assertIn("quality gate", lines[warned[0]])
        ad = shlex.quote(str(self.ad))
        after = "\n".join(lines[warned[0] + 1:])
        self.assertIn(f"run test --dir {ad} --files <test file> …", after)
        self.assertIn(f"run test --dir {ad} --tests <test id> …", after)
        self.assertIn("src/todos/delete.test.ts:14", after)
        # Each line runs as written, from any folder, once its file or ID is filled in.
        for ending, given, argv in (("--files <test file> …", "src/c.test.ts",
                                     "['some', 'src/c.test.ts', '--verbose']"),
                                    ("--tests <test id> …", "x", "['pick', 'x', '--verbose']")):
            line = self.copied_line(after, ending).replace(ending.split(" ", 1)[1], given)
            done = subprocess.run(line, shell=True, cwd=self.cwd, capture_output=True,
                                  text=True, check=False)
            self.assertEqual(done.returncode, 0, (line, done.stdout, done.stderr))
            self.assertIn(argv, done.stdout)
        r = self.run_("test", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        warning = json.loads(r.stdout).get("warning") or ""
        self.assertIn("quality gate", warning)
        self.assertIn(f"run test --dir {ad} --files <test file> …", warning)
        self.assertIn(f"run test --dir {ad} --tests <test id> …", warning)
        self.assertIn("src/todos/delete.test.ts:14", warning)
        # One part per line: the sentence first, then the --files line and the
        # --tests line on lines of their own; the example ID is never on the
        # sentence's line or the --files line.
        parts = warning.split("\n")
        self.assertIn("quality gate", parts[0], warning)
        self.assertNotIn(" --files ", parts[0], warning)
        self.assertNotIn(" --tests ", parts[0], warning)
        on = {name: [i for i, x in enumerate(parts) if text in x]
              for name, text in (("files", f"run test --dir {ad} --files <test file> …"),
                                 ("tests", f"run test --dir {ad} --tests <test id> …"),
                                 ("example", "src/todos/delete.test.ts:14"))}
        self.assertEqual(len(on["files"]), 1, warning)
        self.assertEqual(len(on["tests"]), 1, warning)
        self.assertNotEqual(on["files"], on["tests"], warning)
        self.assertNotIn(" --tests ", parts[on["files"][0]], warning)
        self.assertNotIn(" --files ", parts[on["tests"][0]], warning)
        self.assertTrue(on["example"], warning)
        self.assertNotIn(0, on["example"], warning)
        self.assertNotIn(on["files"][0], on["example"], warning)

    def test_the_gates_own_run_and_an_unscopable_test_check_print_no_warning(self):
        self.set_test_check(files="<runner> some <files> --verbose",
                            tests="<runner> pick <tests> --verbose",
                            tests_example="src/todos/delete.test.ts:14")
        r = self.run_("gate", "3")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("warning:", r.stdout)
        r = self.run_("gate", "3", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertIn("warning", data)
        self.assertIsNone(data["warning"])
        self.set_test_check()
        r = self.run_("test")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("warning:", r.stdout)
        self.assertIn("  scope: whole — the check has no scoped form", r.stdout.splitlines())

    def test_a_one_id_test_form_runs_one_id_and_is_shown_taking_one(self):
        self.set_test_check(tests="<runner> pick -t <test> --verbose",
                            tests_example="deletes one")
        r = self.run_("test", "--tests", "todos deletes one")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['pick', '-t', 'todos deletes one', '--verbose']", r.stdout)
        self.assertIn("  scope: tests", r.stdout.splitlines())
        r = self.run_("test")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(any(x.startswith("  warning:") for x in r.stdout.splitlines()),
                        r.stdout)
        self.assertIn(f"run test --dir {shlex.quote(str(self.ad))} --tests <test id>",
                      r.stdout)
        self.assertNotIn("--tests <test id> …", r.stdout)

    def test_a_one_id_test_form_refuses_a_second_id_without_falling_back(self):
        self.set_test_check(files="<runner> some <files> --verbose",
                            tests="<runner> pick -t <test> --verbose")
        for args in (("--tests", "a", "b"), ("--tests", "a", "b", "--files", "src/c.test.ts")):
            r = self.run_("test", *args)
            self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
            self.assertIn("ERROR:", r.stdout + r.stderr, args)
            self.assertIn("one test ID", r.stdout + r.stderr, args)
            self.assertEqual(self.run_outputs(), [], args)

    def test_a_test_id_is_only_ever_data_for_the_runner(self):
        self.set_test_check(tests="<runner> pick <tests> --verbose")
        odd = "src/$(touch PWNED);x.ts:1"
        r = self.run_("test", "--tests", odd)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"['pick', '{odd}', '--verbose']", r.stdout)
        self.assertEqual(list(self.tmp.rglob("PWNED")), [])
        ran = self.run_outputs()
        for args in (("--tests=-rf",), ("--tests", "a\ntouch PWNED")):
            r = self.run_("test", *args)
            self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
            self.assertIn("ERROR:", r.stdout + r.stderr, args)
            self.assertNotIn("unrecognized arguments", r.stdout + r.stderr, args)
            self.assertEqual(self.run_outputs(), ran, args)
        self.assertEqual(list(self.tmp.rglob("PWNED")), [])

    def test_tests_never_chooses_the_command_and_a_refused_call_runs_nothing(self):
        self.set_test_check()
        r = self.run_("test", "--tests", "rm -rf .")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("    ['all']", r.stdout.splitlines())
        self.assertNotIn("rm -rf", r.stdout)
        self.assertTrue(any(x.startswith("  scope: whole") for x in r.stdout.splitlines()),
                        r.stdout)
        self.assertTrue((self.wt / "src" / "c.test.ts").exists())
        self.set_test_check(tests="<runner> pick -t <test> --verbose")
        ran = self.run_outputs()
        r = self.run_("test", "--tests", "a", "b")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertNotIn("unrecognized arguments", r.stdout + r.stderr)
        self.assertEqual(self.run_outputs(), ran)

    def test_a_run_gate_tests_that_fell_back_to_whole_warns_with_run_gate_lines(self):
        # setUp's test check (3) has a files form and no test-ID form.
        r = self.run_("gate", "3", "--tests", "deletes one")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("    ['all']", r.stdout.splitlines())
        self.assertTrue(any(x.startswith("  warning:") for x in r.stdout.splitlines()),
                        r.stdout)
        ad = shlex.quote(str(self.ad))
        self.assertIn(f"run gate 3 --dir {ad} --files <test file> …", r.stdout)
        self.assertNotIn("--tests <test id>", r.stdout)
        self.assertNotIn("run test --dir", r.stdout)

    def test_show_prints_the_test_id_command_and_runs_nothing(self):
        self.set_test_check(tests="<runner> pick <tests> --verbose")
        r = self.run_("test", "--tests", "a b", "c", "--show")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.strip(), "COMMAND: " + self.gate[2]["tests"].replace(
            "<tests>", "'a b' c"))
        self.assertFalse((self.ad / "tmp").exists())

    def test_a_scoped_run_prints_its_scope_and_no_warning(self):
        r = self.run_("test", "--files", "src/c.test.ts", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual((data["scope"], data["warning"]), ("files", None))
        r = self.run_("test", "--files", "src/c.test.ts")
        self.assertEqual(r.stdout.splitlines()[1], "  scope: files")
        self.assertNotIn("warning:", r.stdout)

    def test_tests_and_files_on_a_check_with_no_scoped_form_runs_it_whole(self):
        self.set_test_check()
        r = self.run_("test", "--tests", "deletes one", "--files", "src/c.test.ts")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.output_of(r).read_text().splitlines()[1:], ["['all']"])
        self.assertIn("  scope: whole — the check has no scoped form", r.stdout.splitlines())

    def test_a_scoped_run_on_a_check_with_both_forms_prints_no_warning(self):
        self.set_test_check(files="<runner> some <files> --verbose",
                            tests="<runner> pick <tests> --verbose")
        for args, scope in ((("--tests", "x"), "tests"),
                            (("--files", "src/c.test.ts"), "files")):
            r = self.run_("test", *args)
            self.assertEqual(r.returncode, 0, (args, r.stdout, r.stderr))
            self.assertIn(f"  scope: {scope}", r.stdout.splitlines(), args)
            self.assertNotIn("warning:", r.stdout, args)
            r = self.run_("test", *args, "--json")
            self.assertEqual(r.returncode, 0, (args, r.stdout, r.stderr))
            data = json.loads(r.stdout)
            self.assertEqual((data["scope"], data["warning"]), (scope, None), args)

    def test_tests_that_fell_back_to_whole_warns_with_the_files_line_only(self):
        # setUp's test check has a files form and no test-ID form.
        r = self.run_("test", "--tests", "x")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = r.stdout.splitlines()
        warned = [i for i, x in enumerate(lines) if x.startswith("  warning:")]
        self.assertEqual(len(warned), 1, r.stdout)
        after = "\n".join(lines[warned[0] + 1:])
        self.assertIn(f"python3 {shlex.quote(str(AUTODEV.resolve()))} run test --dir "
                      f"{shlex.quote(str(self.ad))} --files <test file> …", after)
        self.assertNotIn("--tests", r.stdout)

    def test_a_quoted_placeholder_in_the_test_id_form_is_refused_and_nothing_runs(self):
        for form in ('<runner> pick -t "<test>"', "<runner> pick -t '<test>'",
                     '<runner> pick "<tests>" --verbose',
                     # Inside a span, with nothing right beside it.
                     "<runner> pick '^<test>$'", '<runner> pick "^<test>$"'):
            self.set_test_check(tests=form)
            for test in ("a b", "x$(touch PWNED)"):
                r = self.run_("test", "--tests", test)
                self.assertEqual(r.returncode, 2, (form, test, r.stdout, r.stderr))
                self.assertIn("ERROR:", r.stdout + r.stderr, (form, test))
                self.assertIn("unquoted", r.stdout + r.stderr, (form, test))
                self.assertEqual(self.run_outputs(), [], (form, test))
        self.assertEqual(list(self.tmp.rglob("PWNED")), [])
        # Beside an option's `=` it is still a word of its own, and runs.
        self.set_test_check(tests="<runner> pick --grep=<test>")
        r = self.run_("test", "--tests", "a b")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['pick', '--grep=a b']", r.stdout)
        # A quoted span closed before the placeholder leaves it unquoted.
        self.set_test_check(tests="sh -c 'cd .' && <runner> pick <tests>")
        r = self.run_("test", "--tests", "x")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['pick', 'x']", r.stdout)
        # A backslash inside '…' is literal, so that span closes too.
        self.set_test_check(tests="echo 'a\\' && <runner> pick <tests>")
        r = self.run_("test", "--tests", "x")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['pick', 'x']", r.stdout)
        # Every occurrence is checked, not only the first.
        self.set_test_check(tests='<runner> pick <tests> && echo "<tests>"')
        ran = self.run_outputs()
        r = self.run_("test", "--tests", "x")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("ERROR:", r.stdout + r.stderr)
        self.assertEqual(self.run_outputs(), ran)

    def test_a_placeholder_the_form_does_not_fill_is_refused_and_nothing_runs(self):
        # Left in, `<files> <path>` would be read by the shell as two redirects.
        (self.wt / "files").write_text("")
        outside = self.tmp / "outside.txt"
        outside.write_text("keep\n")
        for form in ("echo PAYLOAD <files> <tests>", "echo PAYLOAD <files> <test>"):
            self.set_test_check(tests=form)
            r = self.run_("test", "--tests", str(outside))
            self.assertEqual(r.returncode, 2, (form, r.stdout, r.stderr))
            self.assertIn("ERROR:", r.stdout + r.stderr, form)
            self.assertIn("<files>", r.stdout + r.stderr, form)
            self.assertEqual(outside.read_text(), "keep\n", form)
            self.assertEqual(self.run_outputs(), [], form)
        (self.wt / "tests").write_text("")
        (self.wt / "test").write_text("")
        for form in ("<runner> some <files> <tests>", "<runner> some <files> <test>"):
            self.set_test_check(files=form)
            for args in (("--files", "src/c.test.ts"),
                         ("--files", "src/c.test.ts", "--tests", "x")):
                r = self.run_("test", *args)
                self.assertEqual(r.returncode, 2, (form, args, r.stdout, r.stderr))
                self.assertIn("ERROR:", r.stdout + r.stderr, (form, args))
                self.assertEqual(self.run_outputs(), [], (form, args))

    def test_a_test_id_with_any_control_character_is_refused(self):
        self.set_test_check(tests="<runner> pick <tests> --verbose")
        for test in ("a\rb", "a\tb", "a\x7fb"):
            r = self.run_("test", "--tests", test)
            self.assertEqual(r.returncode, 2, (test, r.stdout, r.stderr))
            self.assertIn("ERROR:", r.stdout + r.stderr, test)
            self.assertIn(repr(test), r.stdout + r.stderr, test)
            self.assertEqual(self.run_outputs(), [], test)

    def test_a_repeated_tests_flag_keeps_every_id(self):
        self.set_test_check(tests="<runner> pick -t <test> --verbose")
        r = self.run_("test", "--tests", "a", "--tests", "b")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("one test ID", r.stdout + r.stderr)
        self.assertEqual(self.run_outputs(), [])
        self.set_test_check(tests="<runner> pick <tests> --verbose")
        r = self.run_("test", "--tests", "a", "--tests", "b")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("['pick', 'a', 'b', '--verbose']", r.stdout)

    def run_as_windows(self, *args):
        """`run test` with cmd_run seeing os.name as "nt" (the rest of Python
        unchanged, so paths still work)."""
        code = ("import os, runpy, sys, types\n"
                f"sys.path.insert(0, {str(SCRIPTS)!r})\n"
                "from lib import cmd_run\n"
                "cmd_run.os = types.SimpleNamespace(**{**vars(os), 'name': 'nt'})\n"
                f"sys.argv = [{str(AUTODEV)!r}, 'run', 'test', *{list(args)!r}, "
                f"'--dir', {str(self.ad)!r}]\n"
                "runpy.run_path(sys.argv[0], run_name='__main__')\n")
        return subprocess.run([sys.executable, "-c", code], capture_output=True,
                              text=True, cwd=self.cwd, check=False)

    def test_on_windows_a_test_id_ending_in_a_backslash_is_refused(self):
        self.set_test_check(tests="<runner> pick <tests> --verbose")
        for ids in (["x\\"], ["x\\", "y -z c\\", "d"]):
            r = self.run_as_windows("--tests", *ids)
            self.assertEqual(r.returncode, 2, (ids, r.stdout, r.stderr))
            self.assertIn("ERROR:", r.stdout + r.stderr, ids)
            self.assertIn("backslash", r.stdout + r.stderr, ids)
            self.assertEqual(self.run_outputs(), [], ids)
        # A backslash inside an ID is fine there, and so is a trailing one elsewhere.
        r = self.run_as_windows("--tests", "a\\b", "--show")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('pick "a\\b" --verbose', r.stdout)
        if os.name != "nt":
            r = self.run_("test", "--tests", "x\\", "--show")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_refused_test_id_after_a_good_one_refuses_the_whole_call(self):
        self.set_test_check(tests="<runner> pick <tests> --verbose")
        for args, named in ((("--tests", "a", "--tests=-x"), "-x"),
                            (("--tests", "a", "--tests="), "''"),
                            (("--tests", "a", "b\nc"), repr("b\nc"))):
            r = self.run_("test", *args)
            self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
            self.assertIn("ERROR:", r.stdout + r.stderr, args)
            self.assertNotIn("unrecognized arguments", r.stdout + r.stderr, args)
            self.assertIn(named, r.stdout + r.stderr, args)
            self.assertEqual(self.run_outputs(), [], args)
        r = self.run_as_windows("--tests", "a", "b\\")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("ERROR:", r.stdout + r.stderr)
        self.assertIn("backslash", r.stdout + r.stderr)
        self.assertEqual(self.run_outputs(), [])

    def test_on_windows_an_exclamation_mark_in_a_test_id_or_path_is_refused(self):
        # cmd.exe's delayed expansion reads `!VAR!` and `!VAR:old=new!` inside
        # double quotes too, so an ID could become `-rf`, end in `\` or carry a
        # secret's value.
        self.set_test_check(files="<runner> some <files> --verbose",
                            tests="<runner> pick <tests> --verbose")
        (self.wt / "src" / "!PATH!.test.ts").write_text("z\n")
        for args in (("--tests", "!OS:Windows_NT=-rf!"), ("--tests", "!OS:Windows_NT=a\\!"),
                     ("--tests", "!PATH!"), ("--tests", "a", "!PATH!"),
                     ("--files", "src/!PATH!.test.ts")):
            r = self.run_as_windows(*args)
            self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
            self.assertIn("ERROR:", r.stdout + r.stderr, args)
            self.assertIn("delayed expansion", r.stdout + r.stderr, args)
            self.assertEqual(self.run_outputs(), [], args)
        if os.name != "nt":  # elsewhere `!` is plain data
            r = self.run_("test", "--tests", "!PATH!", "--show")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_on_windows_a_fullwidth_lookalike_in_a_test_id_or_path_is_refused(self):
        # A runner reading its command line through the ANSI API gets `－` `＂`
        # `＼` best-fit mapped to `-` `"` `\`.
        self.set_test_check(files="<runner> some <files> --verbose",
                            tests="<runner> pick <tests> --verbose")
        (self.wt / "src" / "x＂y.test.ts").write_text("z\n")
        for args in (("--tests", "－－config=evil.js"),
                     ("--tests", "a＂ -x ＂b"), ("--tests", "a＼"),
                     ("--tests", "！PATH！"), ("--tests", "a％PATH％"),
                     ("--tests", "a", "－x"), ("--files", "src/x＂y.test.ts")):
            r = self.run_as_windows(*args)
            self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
            self.assertIn("ERROR:", r.stdout + r.stderr, args)
            self.assertEqual(self.run_outputs(), [], args)
        # Other non-ASCII text is fine there.
        r = self.run_as_windows("--tests", "café über", "--show")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('pick "café über" --verbose', r.stdout)

    @unittest.skipIf(os.name == "nt", "a POSIX shell's quoting")
    def test_a_quoted_placeholder_in_the_files_form_is_refused_and_nothing_runs(self):
        # `run` quotes each path itself: inside the form's own double quotes a
        # file named `$(…)` would run.
        name = "src/x$(touch PWNED).test.ts"
        (self.wt / name).write_text("z\n")
        for form in ('<runner> some "<files>" --verbose', "<runner> some '<files>'",
                     '<runner> some "./<files>"'):
            self.set_test_check(files=form)
            for args in (("--files", name), ("--tests", "x", "--files", name)):
                r = self.run_("test", *args)
                self.assertEqual(r.returncode, 2, (form, args, r.stdout, r.stderr))
                self.assertIn("ERROR:", r.stdout + r.stderr, (form, args))
                self.assertIn("unquoted", r.stdout + r.stderr, (form, args))
                self.assertEqual(self.run_outputs(), [], (form, args))
        self.assertEqual(list(self.tmp.rglob("PWNED")), [])
        # Unquoted, the same file is one argument, and nothing it names runs.
        self.set_test_check(files="<runner> some <files> --verbose")
        r = self.run_("test", "--files", name)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"['some', '{name}', '--verbose']", r.stdout)
        self.assertEqual(list(self.tmp.rglob("PWNED")), [])


    @unittest.skipIf(os.name == "nt", "a POSIX shell's quoting")
    def test_a_quoted_args_placeholder_is_refused_and_nothing_runs(self):
        # `run` quotes each argument after `--` itself: inside the profile's
        # own quotes, or after a `$`, the shell would expand what it holds.
        evil = "$(touch PWNED)"
        py = shlex.quote(sys.executable)
        echo = f"{py} -c 'import os, sys; print(os.getcwd()); print(sys.argv[1:])'"
        for command in (f'{echo} all "<args>"', f"{echo} all '<args>'",
                        f"{echo} all $<args>", f'{echo} all "-k <args>"'):
            self.gate[2] = {"kind": "test", "command": command, "report": "TEST.md"}
            (self.ad / "state.json").write_text(json.dumps(
                {"schema": 6, "worktree": str(self.wt), "settings": {"gate": self.gate}}))
            # The whole check, through `run test` and `run gate <n>`, with
            # arguments and without (the quality gate's own run).
            for args in (("test", "--", evil), ("gate", "3", "--", evil), ("gate", "3"),
                         ("test", "--tests", "x", "--", evil)):
                r = self.run_(*args)
                self.assertEqual(r.returncode, 2, (command, args, r.stdout, r.stderr))
                self.assertIn("ERROR:", r.stdout + r.stderr, (command, args))
                self.assertIn("`command`", r.stdout + r.stderr, (command, args))
                self.assertIn("<args> unquoted", r.stdout + r.stderr, (command, args))
                self.assertEqual(self.run_outputs(), [], (command, args))
        for key, form, args in (
                ("files", '<runner> some <files> "<args>"', ("--files", "src/c.test.ts")),
                ("files", "<runner> some <files> $<args>", ("--files", "src/c.test.ts")),
                ("files", '<runner> some <files> "<args>"',
                 ("--tests", "x", "--files", "src/c.test.ts")),
                ("tests", "<runner> pick <tests> '<args>'", ("--tests", "x")),
                ("tests", '<runner> pick <test> "--grep=<args>"', ("--tests", "x"))):
            self.set_test_check(**{key: form})
            r = self.run_("test", *args, "--", evil)
            self.assertEqual(r.returncode, 2, (form, args, r.stdout, r.stderr))
            self.assertIn("ERROR:", r.stdout + r.stderr, (form, args))
            self.assertIn(f"`{key}` form", r.stdout + r.stderr, (form, args))
            self.assertIn("<args> unquoted", r.stdout + r.stderr, (form, args))
            self.assertEqual(self.run_outputs(), [], (form, args))
        self.assertEqual(list(self.tmp.rglob("PWNED")), [])
        # Unquoted, the same argument is one word, and nothing it names runs.
        self.gate[2] = {"kind": "test", "command": f"{echo} all <args> end",
                        "report": "TEST.md"}
        (self.ad / "state.json").write_text(json.dumps(
            {"schema": 6, "worktree": str(self.wt), "settings": {"gate": self.gate}}))
        r = self.run_("test", "--", evil)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"['all', '{evil}', 'end']", r.stdout)
        self.assertEqual(list(self.tmp.rglob("PWNED")), [])


    def run_json(self, *args):
        r = self.run_(*args, "--json")
        try:
            return r, json.loads(r.stdout)
        except ValueError:
            self.fail(f"no JSON (exit {r.returncode}): {r.stdout}{r.stderr}")

    def plant_timing(self, command, seconds):
        """A whole run of `command` measured at `seconds` by the quality gate."""
        path = self.ad / "tmp" / "run" / "timings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({command: {"seconds": seconds, "by": "quality-gate"}}))

    def test_a_run_with_no_timeout_stops_at_twice_the_measured_whole_run_or_600_seconds(self):
        r, data = self.run_json("gate", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(data.get("timeout"), 600, data)
        r = self.run_("gate", "1")
        self.assertIn("  timeout: 600s — the floor: no whole run of this check measured yet",
                      r.stdout.splitlines(), r.stdout)
        self.plant_timing(self.gate[1]["command"], 400)
        r, data = self.run_json("gate", "2")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(data.get("timeout"), 800, data)
        r = self.run_("gate", "2")
        self.assertIn("  timeout: 800s — twice the 400s whole run quality-gate measured",
                      r.stdout.splitlines(), r.stdout)

    def test_a_short_or_another_command_s_timing_gives_600_and_an_explicit_timeout_wins(self):
        self.plant_timing(self.gate[1]["command"], 100)
        _, data = self.run_json("gate", "2")
        self.assertEqual(data.get("timeout"), 600, data)
        self.plant_timing(self.gate[1]["command"] + " --changed", 400)
        _, data = self.run_json("gate", "2")
        self.assertEqual(data.get("timeout"), 600, data)
        r, data = self.run_json("gate", "BUILD", "--timeout", "1")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertEqual(data["result"], "TIMED_OUT")
        self.assertEqual(data.get("timeout"), 1, data)

    def check_2_fails_until_told_to_pass(self):
        """Check 2 (a test check with a `files` form) fails unless the worktree holds `pass`."""
        py = shlex.quote(sys.executable)
        cmd = f"{py} -c 'import os, sys; sys.exit(0 if os.path.exists(\"pass\") else 1)'"
        gate = [self.gate[0], {"kind": "test", "command": cmd, "report": "TEST.md",
                               "files": f"{cmd} <files>"}]
        (self.ad / "state.json").write_text(json.dumps(
            {"schema": 6, "worktree": str(self.wt), "settings": {"gate": gate}}))
        (self.wt / "tests").mkdir()
        (self.wt / "tests" / "a.test.ts").write_text("x\n")

    def attempts(self, r):
        return [x for x in r.stdout.splitlines() if x.startswith("  attempt:")]

    def failed_attempt(self, *args):
        r = self.run_("gate", "2", *args)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        return self.attempts(r)

    def passed_run(self, *args):
        (self.wt / "pass").write_text("")
        r, data = self.run_json("gate", "2", *args)
        (self.wt / "pass").unlink()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("attempt", data)
        self.assertIsNone(data["attempt"])
        self.assertEqual(self.attempts(self.run_("wait")), [])

    def test_run_gate_counts_a_check_s_failed_runs_and_says_when_the_third_failed(self):
        self.check_2_fails_until_told_to_pass()
        self.assertEqual(self.failed_attempt(), ["  attempt: 1 of 3 failed for check 2"])
        self.assertEqual(self.failed_attempt("--files", "tests/a.test.ts"),
                         ["  attempt: 2 of 3 failed for check 2"])
        third = [("  attempt: 3 of 3 failed for check 2 — the third has failed: stop fixing "
                  "it; it stays failing")]
        self.assertEqual(self.failed_attempt(), third)
        waited = self.run_("wait")
        self.assertEqual(waited.returncode, 1, waited.stdout + waited.stderr)
        self.assertEqual(self.attempts(waited), third)
        _, data = self.run_json("wait")
        self.assertEqual(data.get("attempt"), 3, data)

    def test_a_passing_run_or_a_new_spawn_starts_the_attempt_count_again(self):
        self.check_2_fails_until_told_to_pass()
        self.assertEqual(self.failed_attempt(), ["  attempt: 1 of 3 failed for check 2"])
        self.passed_run()
        self.assertEqual(self.failed_attempt(), ["  attempt: 1 of 3 failed for check 2"])
        self.passed_run("--files", "tests/a.test.ts")
        self.assertEqual(self.failed_attempt(), ["  attempt: 1 of 3 failed for check 2"])
        self.assertEqual(self.failed_attempt(), ["  attempt: 2 of 3 failed for check 2"])
        time.sleep(0.1)
        (self.ad / "briefs").mkdir(exist_ok=True)
        (self.ad / "briefs" / "coder-2.md").write_text("# Brief — coder #2\n")
        time.sleep(0.1)
        self.assertEqual(self.failed_attempt(), ["  attempt: 1 of 3 failed for check 2"])

    def test_run_test_runs_are_never_counted_as_attempts(self):
        self.check_2_fails_until_told_to_pass()
        self.assertEqual(self.failed_attempt(), ["  attempt: 1 of 3 failed for check 2"])
        r, data = self.run_json("test", "--files", "tests/a.test.ts")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("attempt", data)
        self.assertIsNone(data["attempt"])
        r = self.run_("test", "--files", "tests/a.test.ts")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.attempts(r), [])
        self.assertEqual(self.failed_attempt(), ["  attempt: 2 of 3 failed for check 2"])

    def test_the_timeout_line_says_why_and_run_wait_replays_it(self):
        self.plant_timing(self.gate[0]["command"], 100)
        r = self.run_("gate", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        line = "  timeout: 600s — the floor: twice the 100s whole run quality-gate measured is less"
        self.assertIn(line, r.stdout.splitlines(), r.stdout)
        self.assertIn(line, self.run_("wait").stdout.splitlines())
        r = self.run_("gate", "1", "--timeout", "50")
        self.assertIn("  timeout: 50s — given with --timeout", r.stdout.splitlines(), r.stdout)
        # the lines come before the output line, after the scope line
        out = r.stdout.splitlines()
        self.assertLess(out.index("  timeout: 50s — given with --timeout"),
                        next(i for i, x in enumerate(out) if x.startswith("  output: ")))

    def test_a_scoped_run_s_default_timeout_is_from_the_check_s_whole_run(self):
        self.plant_timing(self.gate[2]["command"], 500)
        _, data = self.run_json("test", "--files", "src/c.test.ts")
        self.assertEqual(data.get("timeout"), 1000, data)

    def check_2_sleeps_or_fails(self):
        """Check 2 (a test check with `files` and `tests` forms) sleeps 30 s while
        the worktree holds `slow`, else fails."""
        py = shlex.quote(sys.executable)
        cmd = (f"{py} -c 'import os, sys, time; "
               f"time.sleep(30 if os.path.exists(\"slow\") else 0); sys.exit(1)'")
        gate = [self.gate[0], {"kind": "test", "command": cmd, "report": "TEST.md",
                               "files": f"{cmd} <files>", "tests": f"{cmd} <tests>"}]
        (self.ad / "state.json").write_text(json.dumps(
            {"schema": 6, "worktree": str(self.wt), "settings": {"gate": gate}}))
        (self.wt / "tests").mkdir()
        (self.wt / "tests" / "a.test.ts").write_text("x\n")

    def timed_out(self, json_=False):
        (self.wt / "slow").write_text("")
        try:
            if json_:
                r, data = self.run_json("gate", "2", "--timeout", "1")
            else:
                r, data = self.run_("gate", "2", "--timeout", "1"), None
        finally:
            (self.wt / "slow").unlink()
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        return r, data

    def test_a_run_gate_stopped_at_its_timeout_counts_as_a_failed_attempt(self):
        self.check_2_sleeps_or_fails()
        _, data = self.timed_out(json_=True)
        self.assertEqual(data["result"], "TIMED_OUT", data)
        self.assertEqual(data.get("attempt"), 1, data)
        r, _ = self.timed_out()
        self.assertEqual(self.attempts(r), ["  attempt: 2 of 3 failed for check 2"])
        _, data = self.run_json("wait")
        self.assertEqual(data.get("attempt"), 2, data)

    def test_an_earlier_timed_out_run_adds_to_the_next_failure_s_count(self):
        self.check_2_sleeps_or_fails()
        self.assertEqual(self.failed_attempt(), ["  attempt: 1 of 3 failed for check 2"])
        self.timed_out()
        self.assertEqual(self.failed_attempt(), [
            ("  attempt: 3 of 3 failed for check 2 — the third has failed: stop fixing "
             "it; it stays failing")])

    def test_a_failing_run_gate_with_test_ids_counts_as_an_attempt(self):
        self.check_2_sleeps_or_fails()
        self.assertEqual(self.failed_attempt(), ["  attempt: 1 of 3 failed for check 2"])
        self.assertEqual(self.failed_attempt("--tests", "tests/a.test.ts::due"),
                         ["  attempt: 2 of 3 failed for check 2"])

    def test_attempts_are_counted_per_check(self):
        self.check_2_fails_until_told_to_pass()
        self.assertEqual(self.failed_attempt(), ["  attempt: 1 of 3 failed for check 2"])
        py = shlex.quote(sys.executable)
        state = json.loads((self.ad / "state.json").read_text())
        state["settings"]["gate"][0]["command"] = f"{py} -c 'raise SystemExit(1)'"
        (self.ad / "state.json").write_text(json.dumps(state))
        r = self.run_("gate", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.attempts(r), ["  attempt: 1 of 3 failed for check 1"])
        self.assertEqual(self.failed_attempt(), ["  attempt: 2 of 3 failed for check 2"])

class RunOldCodeTest(unittest.TestCase):
    """`autodev.py run gate|test --old-code`: the profile's command in a
    throwaway copy of the commit the worktree was cut from."""

    # Prints the old or new value, where it ran and its arguments.
    SHOW = ("import os, sys; print(open(\"src/value.txt\").read().strip()); "
            "print(os.getcwd()); print(sys.argv[1:])")

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.wt = self.tmp / "app"
        self.ad = self.wt / ".auto-dev"
        self.wt.mkdir()
        # The copies are made here, so a test sees whether one is left.
        self.temp = self.tmp / "temp"
        self.temp.mkdir()
        self.env = {**BASE_ENV, "TMPDIR": str(self.temp), "TEMP": str(self.temp),
                    "TMP": str(self.temp)}
        self.git("init", "-q", "-b", "main")
        self.write(".gitignore", ".env\n")
        self.write("src/value.txt", "old\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.cut = self.git("rev-parse", "HEAD").strip()
        self.write(".auto-dev/.gitignore", "*\n")
        # The change: an edited file, a committed new one and an uncommitted one.
        self.write("src/value.txt", "new\n")
        self.write("src/added.txt", "added\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "feat: the change")
        self.write("src/loose.txt", "not committed\n")
        self.py = shlex.quote(sys.executable)
        self.save(setup=[])

    def save(self, setup=(), test=None, base="main", **settings):
        test = test or f"{self.py} -c '{self.SHOW}'"
        gate = [{"kind": "test", "command": test, "report": "TEST.md",
                 "files": f"{test} <files>"},
                {"kind": "lint", "command": f"{self.py} -c 'import sys; sys.exit(4)'",
                 "report": "LINT.md"}]
        (self.ad / "state.json").write_text(json.dumps(
            {"schema": 6, "worktree": str(self.wt), "repo": {"base": base},
             "settings": {"gate": gate, "setup": list(setup), **settings}}))

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.wt), *args], env=BASE_ENV,
                              capture_output=True, text=True, check=True).stdout

    def write(self, rel, text):
        path = self.wt / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_nothing_runs_on_the_old_code_while_the_run_recipe_s_app_is_up(self):
        import fcntl
        self.write(".auto-dev/evidence/running/holder.lock", "")
        with open(self.ad / "evidence" / "running" / "holder.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)  # as the app's holder holds it
            r = self.run_("test", "--old-code")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("nothing is set up or run on the old code while the app runs",
                      r.stderr)
        self.assertEqual(list(self.temp.iterdir()), [])  # no copy was made
        # The lock released, the same run goes ahead; a run on the new code
        # was never held back.
        self.assertEqual(self.run_("test", "--old-code").returncode, 0)

    def test_nothing_runs_on_the_old_code_while_a_mutation_run_is_going(self):
        evidence = self.ad / "evidence"
        evidence.mkdir(parents=True, exist_ok=True)
        # A live runner (its lock names a live pid), a mutate.py lock, or a
        # backup a run left: each may mean a mutant in the tree, and its tests
        # reach what the old code's setup would.
        for name, text in (("mutation-run.lock", f"{os.getpid()}\n"),
                           ("mutants.json.lock", f"{os.getpid()}\n"),
                           ("mutants.json.backup", "")):
            (evidence / name).write_text(text)
            r = self.run_("test", "--old-code")
            self.assertEqual(r.returncode, 2, name + r.stdout + r.stderr)
            self.assertIn("Nothing is set up or run on the old code while a mutation run "
                          "goes", r.stderr)
            self.assertEqual(list(self.temp.iterdir()), [])  # no copy was made
            (evidence / name).unlink()
        # Once it has ended, the same run goes ahead; a run on the new code
        # was never held back.
        (evidence / "mutants.json.backup").write_text("")
        self.assertEqual(self.run_("test").returncode, 0)
        (evidence / "mutants.json.backup").unlink()
        self.assertEqual(self.run_("test", "--old-code").returncode, 0)

    def test_a_repo_s_own_held_back_folder_runs_on_the_old_code(self):
        # Only the run's own held-back folder is refused, never a repo folder
        # that happens to share its name.
        self.write("src/held-back/probe.test.ts", "test: the repo's own\n")
        self.save(setup=[], held_back_checks=True)
        r = self.run_("test", "--old-code", "--files", "src/held-back/probe.test.ts")
        self.assertNotEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertNotIn("held-back file", r.stdout + r.stderr)

    def test_a_held_back_file_never_runs_on_the_old_code(self):
        self.write(".auto-dev/held-back/checks/due.test.ts", "test: a later date\n")
        self.write(".auto-dev/tmp/probes/p.test.ts", "test: a probe\n")
        held = ".auto-dev/held-back/checks/due.test.ts"
        # Off (every run unless the experiment is on): nothing changes and
        # nothing names it; the copy has no such file, as for any path.
        self.save(setup=[])
        r = self.run_("test", "--old-code", "--files", held)
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertNotIn("held-back file", r.stdout + r.stderr)
        # On: refused before anything is copied, by its path or a link to it.
        self.save(setup=[], held_back_checks=True)
        (self.wt / ".auto-dev" / "tmp" / "probes" / "link.test.ts").symlink_to(
            self.wt / held)
        for given in (held, str(self.wt / held), ".auto-dev/tmp/probes/link.test.ts"):
            r = self.run_("test", "--old-code", "--files", given)
            self.assertEqual(r.returncode, 2, given + r.stdout + r.stderr)
            self.assertIn("is a held-back file: it is never run on the old code", r.stderr)
            self.assertEqual(list(self.temp.iterdir()), [])
        # The verifier's own probe still runs there, and the held-back file on
        # the new code.
        r = self.run_("test", "--old-code", "--files", ".auto-dev/tmp/probes/p.test.ts")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.run_("test", "--files", held).returncode, 0)

    def test_old_code_runs_false_runs_nothing_and_says_why(self):
        marker = self.tmp / "ran.txt"
        touch = f"{self.py} -c 'open({json.dumps(str(marker))}, \"w\").write(\"x\")'"
        self.save(setup=[touch], test=touch, old_code_runs=False)
        r = self.run_("test", "--old-code")
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("OLD_CODE_NOT_RUN: "), r.stdout)
        self.assertIn("turned off for this repo (`old_code_runs: false`", r.stdout)
        self.assertIn("  tree: the old code: no copy was made", r.stdout)
        self.assertTrue(self.output_of(r).read_text().startswith(
            "old code: could not run: runs on the old code are turned off"))
        # Neither setup nor the command ran, and no copy was made.
        self.assertFalse(marker.exists())
        self.assertEqual(list(self.temp.iterdir()), [])
        # The setting stops only runs on the old code.
        self.assertEqual(self.run_("test").returncode, 0)
        self.assertTrue(marker.exists())

    def test_a_commit_with_a_submodule_is_not_copied(self):
        # A gitlink entry, as a submodule leaves in the tree.
        self.git("update-index", "--add", "--cacheinfo", f"160000,{self.cut},vendor/lib")
        self.git("commit", "-q", "-m", "chore: a submodule")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        r = self.run_("test", "--old-code")
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertIn("the old code has a submodule (vendor/lib), which the copy would "
                      "leave empty", r.stdout)
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_git_in_the_copy_never_finds_a_repository_around_the_temp_folder(self):
        # The temp folder sits inside a git checkout here (self.wt's parent is
        # not one, so make one around the temp folder).
        subprocess.run(["git", "init", "-q", str(self.temp)], env=BASE_ENV, check=True)
        show = ("import subprocess; r = subprocess.run([\"git\", \"rev-parse\", "
                "\"--show-toplevel\"], capture_output=True, text=True); "
                "print(r.returncode, r.stdout.strip())")
        self.save(setup=[f"{self.py} -c '{show}' > setup-saw.txt"],
                  test=f"{self.py} -c '{show}; print(open(\"setup-saw.txt\").read())'")
        r = self.run_("test", "--old-code")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        saw = self.output_of(r).read_text().split()
        # Both the command and setup: git exits 128, naming no repository.
        self.assertEqual(saw, ["128", "128"], saw)

    @unittest.skipUnless(os.path.isdir(f"/proc/{os.getpid()}"), "needs /proc")
    def test_a_killed_run_s_command_still_in_its_copy_is_ended_by_the_sweep(self):
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        left = self.temp / "auto-dev-old-code-left"
        (left / "tree").mkdir(parents=True)
        sleeper = [sys.executable, "-c", "import time; time.sleep(60)"]
        inside = subprocess.Popen(sleeper, cwd=left / "tree", start_new_session=True)
        outside = subprocess.Popen(sleeper, cwd=self.tmp, start_new_session=True)
        for proc in (inside, outside):
            self.addCleanup(lambda p=proc: (p.poll() is None and p.kill(), p.wait()))
        (left / "owner.json").write_text(json.dumps(
            {"pid": gone.pid, "dir": str(self.ad), "groups": [inside.pid, outside.pid]}))
        r = self.run_("test", "--old-code")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(left.exists())
        self.assertEqual(inside.wait(timeout=30), -signal.SIGKILL)
        # A process ID that is no longer that run's command is never signalled.
        self.assertIsNone(outside.poll())

    def run_(self, *args):
        return subprocess.run([sys.executable, str(AUTODEV), "run", *args, "--dir",
                               str(self.ad)], capture_output=True, text=True,
                              cwd=self.tmp, env=self.env, check=False)

    def output_of(self, r):
        line = next(x for x in r.stdout.splitlines() if x.startswith("  output: "))
        return Path(line[len("  output: "):].rsplit(" (", 1)[0])

    def snapshot(self):
        """What a run on the old code must leave as it was."""
        files = sorted(str(p.relative_to(self.wt)) for p in self.wt.rglob("*")
                       if ".git" not in p.relative_to(self.wt).parts[:1]
                       and ".auto-dev" not in p.relative_to(self.wt).parts[:1])
        return (self.git("status", "--porcelain", "--untracked-files=all"),
                self.git("rev-parse", "HEAD"), self.git("worktree", "list"),
                self.git("stash", "list"), (self.wt / "src" / "value.txt").read_text(),
                (self.wt / ".git" / "index").read_bytes(), files)

    def test_it_runs_the_command_on_the_cut_commit_and_leaves_no_copy(self):
        before = self.snapshot()
        r = self.run_("test", "--old-code")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("PASSED: "), r.stdout)
        self.assertIn(f"  tree: the old code: a copy of commit {self.cut[:12]}, removed",
                      r.stdout)
        out = self.output_of(r)
        self.assertEqual(out.name, "old-test-1.txt")
        value, where, argv = out.read_text().splitlines()
        self.assertEqual((value, argv), ("old", "[]"))
        # It ran outside the worktree, in a folder that is gone.
        self.assertNotEqual(Path(where), self.wt)
        self.assertTrue(Path(where).is_relative_to(self.temp), where)
        self.assertEqual(list(self.temp.iterdir()), [])
        # The worktree, its index and the repository are as they were.
        self.assertEqual(self.snapshot(), before)
        # The same command without the flag runs the new code in the worktree.
        new = self.output_of(self.run_("test")).read_text().splitlines()
        self.assertEqual(new[:2], ["new", str(self.wt)])

    def test_a_path_the_old_code_lacks_is_not_run_and_never_an_error(self):
        target = self.ad / "evidence" / "old-code" / "probe-1.txt"
        for name in ("src/added.txt", "src/loose.txt"):
            with self.subTest(name=name):
                r = self.run_("test", "--old-code", "--files", name, "--out", str(target))
                self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
                self.assertTrue(r.stdout.startswith("OLD_CODE_NOT_RUN: "), r.stdout)
                said = f"{name} does not exist in the old code"
                self.assertIn(said, r.stdout.splitlines()[0])
                self.assertEqual(target.read_text(),
                                 f"old code: could not run: {said}\n")
                self.assertEqual(list(self.temp.iterdir()), [])
        # A path that is in neither tree is the caller's mistake, as without the flag.
        r = self.run_("test", "--old-code", "--files", "src/nope.txt")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_a_probe_file_is_copied_to_the_same_path_beside_the_old_code(self):
        self.write(".auto-dev/tmp/probes/p.txt", "a probe\n")
        self.write(".auto-dev/PLAN.md", "the plan\n")
        show = ("import os, sys; print(open(sys.argv[1]).read().strip()); "
                "print(os.path.exists(\".auto-dev/PLAN.md\")); "
                "print(open(\"src/value.txt\").read().strip())")
        self.save(test=f"{self.py} -c '{show}'")
        r = self.run_("test", "--old-code", "--files", ".auto-dev/tmp/probes/p.txt")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # The probe, nothing else of the artifact dir, and the old code.
        self.assertEqual(self.output_of(r).read_text().splitlines(),
                         ["a probe", "False", "old"])

    def test_the_profiles_setup_runs_in_the_copy_never_in_the_worktree(self):
        made = f"{self.py} -c 'open(\"dep.txt\", \"w\").write(\"installed\")'"
        show = "print(open(\"dep.txt\").read())"
        self.save(setup=[made], test=f"{self.py} -c '{show}'")
        r = self.run_("test", "--old-code")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.output_of(r).read_text().strip(), "installed")
        self.assertFalse((self.wt / "dep.txt").exists())

    def test_a_setup_that_fails_or_is_too_slow_is_not_run_with_the_reason(self):
        fails = f"{self.py} -c 'import sys; print(\"no such package\"); sys.exit(3)'"
        slow = f"{self.py} -c 'import time; time.sleep(30)'"
        for setup, extra, said in (
                ([fails], (), "exited 3 in the copy of the old code"),
                ([slow], ("--setup-timeout", "1"), "too slow to set up for a probe")):
            with self.subTest(said=said):
                self.save(setup=setup)
                r = self.run_("test", "--old-code", *extra)
                self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
                self.assertIn(said, r.stdout.splitlines()[0])
                text = self.output_of(r).read_text()
                self.assertTrue(text.startswith("old code: could not run: the profile's "
                                                "setup"), text)
                self.assertEqual(list(self.temp.iterdir()), [])
        self.save(setup=[fails])
        self.assertIn("no such package",
                      self.output_of(self.run_("test", "--old-code")).read_text())

    def test_a_cut_commit_that_is_not_found_is_not_run(self):
        self.save(base="gone")
        r = self.run_("test", "--old-code")
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertIn("the commit the worktree was cut from was not found", r.stdout)
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_a_seeded_file_is_copied_into_the_copy(self):
        self.write(".env", "KEY=1\n")
        self.write(".auto-dev/profile.md", "# Project profile\n\n"
                   "- **Worktree files seeded:** .env, .env.test (not found: .env.test)\n")
        show = "print(open(\".env\").read().strip())"
        self.save(test=f"{self.py} -c '{show}'")
        r = self.run_("test", "--old-code")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.output_of(r).read_text().strip(), "KEY=1")

    def test_a_failing_run_on_the_old_code_is_no_attempt_at_the_check(self):
        r = self.run_("gate", "2", "--old-code", "--json")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual((data["result"], data["exit_code"], data["attempt"]),
                         ("FAILED", 4, None))
        self.assertIn(self.cut[:12], data["tree"])
        r = self.run_("gate", "2")
        self.assertIn("  attempt: 1 of 3 failed for check 2", r.stdout)
        self.assertNotIn("  tree: ", r.stdout)

    def test_a_run_past_its_timeout_is_stopped_and_its_copy_removed(self):
        self.save(test=f"{self.py} -c 'import time; time.sleep(30)'")
        r = self.run_("test", "--old-code", "--timeout", "1")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("TIMED_OUT: "), r.stdout)
        self.assertEqual(list(self.temp.iterdir()), [])
        # With no --timeout, a probe on the old code gets a short default.
        self.save()
        self.assertIn("  timeout: 120s — the default for a run on the old code",
                      self.run_("test", "--old-code").stdout)

    @unittest.skipIf(os.name == "nt", "POSIX signals")
    def test_a_signal_stops_the_run_and_removes_the_copy(self):
        show = "import time; print(\"started\", flush=True); time.sleep(30)"
        self.save(test=f"{self.py} -c '{show}'")
        out = self.ad / "tmp" / "sig.txt"
        proc = subprocess.Popen([sys.executable, str(AUTODEV), "run", "test", "--old-code",
                                 "--out", str(out), "--dir", str(self.ad)], cwd=self.tmp,
                                env=self.env, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        for _ in range(400):
            if out.exists() and "started" in out.read_text():
                break
            time.sleep(0.05)
        else:
            self.fail("the command never started")
        self.assertEqual(len(list(self.temp.iterdir())), 1)
        proc.send_signal(signal.SIGTERM)
        _, err = proc.communicate(timeout=60)
        self.assertEqual(proc.returncode, 2, err)
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_a_copy_a_killed_run_left_is_removed_by_the_next_one(self):
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        mine = self.temp / "auto-dev-old-code-left"
        other = self.temp / "auto-dev-old-code-other"
        alive = self.temp / "auto-dev-old-code-alive"
        for folder, pid, owner in ((mine, gone.pid, self.ad), (other, gone.pid, self.tmp),
                                   (alive, os.getpid(), self.ad)):
            (folder / "tree").mkdir(parents=True)
            (folder / "owner.json").write_text(json.dumps({"pid": pid, "dir": str(owner)}))
        r = self.run_("test", "--old-code")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # Only this run's own leftover goes: not another run's, not a live one's.
        self.assertEqual(sorted(p.name for p in self.temp.iterdir()),
                         [alive.name, other.name])

    def test_wait_takes_no_old_code_and_show_makes_no_copy(self):
        r = self.run_("wait", "--old-code")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("--old-code", r.stderr)
        r = self.run_("test", "--old-code", "--show")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("COMMAND: "), r.stdout)
        self.assertEqual(list(self.temp.iterdir()), [])


class RunWaitTest(unittest.TestCase):
    """`autodev.py run wait`: waiting on a `run gate|test` that went to the background."""

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.wt = self.tmp / "app"
        self.ad = self.wt / ".auto-dev"
        self.ad.mkdir(parents=True)
        (self.wt / "src").mkdir()
        (self.wt / "src" / "a.txt").write_text("x\n")
        self.cwd = self.tmp / "elsewhere"
        self.cwd.mkdir()

    def checks(self, *commands):
        """Make these the gate's checks, numbered from 1."""
        gate = [{"kind": "lint", "command": c, "report": f"CHECK{i}.md"}
                for i, c in enumerate(commands, 1)]
        gate.append({"kind": "test", "command": commands[0], "report": "TEST.md",
                     "files": commands[0] + " <files>"})
        (self.ad / "state.json").write_text(json.dumps(
            {"schema": 6, "worktree": str(self.wt), "settings": {"gate": gate}}))

    def slow(self, seconds, code):
        """A check that prints `started`, sleeps, then exits with `code`."""
        py = shlex.quote(sys.executable)
        return (f"{py} -c 'import sys, time; print(\"started\", flush=True); "
                f"time.sleep({seconds}); sys.exit({code})'")

    def quick(self, code):
        py = shlex.quote(sys.executable)
        return f"{py} -c 'import sys; print(\"done\"); sys.exit({code})'"

    def cli(self, *args, timeout=200):
        return subprocess.run([sys.executable, str(AUTODEV), "run", *args, "--dir",
                               str(self.ad)], capture_output=True, text=True,
                              cwd=self.cwd, check=False, timeout=timeout)

    def start(self, *args):
        """`run <args>` in a process of its own, as a call the Bash tool moved to
        the background."""
        proc = subprocess.Popen([sys.executable, str(AUTODEV), "run", *args, "--dir",
                                 str(self.ad)], cwd=self.cwd, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.reap, proc)
        return proc

    def reap(self, proc):
        if proc.poll() is None:
            proc.kill()
        proc.communicate()

    def started(self, name):
        """Wait until the run's output file tmp/run/<name> holds `started`."""
        path = self.ad / "tmp" / "run" / name
        for _ in range(200):
            if path.exists() and "started" in path.read_text():
                return path
            time.sleep(0.05)
        self.fail(f"{path} never held `started`")

    def output_line(self, stdout):
        return next((x for x in stdout.splitlines() if x.strip().startswith("output:")), None)

    def same_result(self, proc, waited):
        """The backgrounded run's own stdout and exit code, checked against
        what `run wait` printed."""
        out, err = proc.communicate(timeout=30)
        self.assertEqual(waited.stdout.splitlines()[:1], out.splitlines()[:1],
                         (waited.stdout, waited.stderr, out, err))
        self.assertIsNotNone(self.output_line(out), out)
        self.assertEqual(self.output_line(waited.stdout), self.output_line(out))
        self.assertEqual(waited.stdout, out)
        self.assertEqual(waited.returncode, proc.returncode, (waited.stdout, out))
        return out

    def test_wait_prints_the_result_run_printed(self):
        self.checks(self.slow(6, 0))
        proc = self.start("gate", "1")
        self.started("gate-1-1.txt")
        begun = time.monotonic()
        waited = self.cli("wait")
        took = time.monotonic() - begun
        self.assertEqual(waited.returncode, 0, waited.stdout + waited.stderr)
        self.assertGreater(took, 3, waited.stdout)  # it waited for the check to end
        out = self.same_result(proc, waited)
        self.assertEqual(proc.returncode, 0, out)
        self.assertTrue(out.startswith("PASSED: "), out)
        self.assertTrue(waited.stdout.splitlines()[0].startswith("PASSED: "), waited.stdout)
        self.assertIn("exited 0 in ", waited.stdout.splitlines()[0])
        self.assertIn(str(self.ad / "tmp" / "run" / "gate-1-1.txt"),
                      self.output_line(waited.stdout))

    def test_wait_gives_failed_and_timed_out_with_runs_exit_codes(self):
        self.checks(self.slow(3, 4), self.slow(3, 0))
        proc = self.start("gate", "1")
        self.started("gate-1-1.txt")
        waited = self.cli("wait")
        self.assertEqual(waited.returncode, 1, waited.stdout + waited.stderr)
        self.assertTrue(waited.stdout.startswith("FAILED: "), waited.stdout)
        self.same_result(proc, waited)
        self.assertEqual(proc.returncode, 1)
        proc = self.start("gate", "2", "--timeout", "1")
        self.started("gate-2-1.txt")
        waited = self.cli("wait")
        self.assertEqual(waited.returncode, 3, waited.stdout + waited.stderr)
        self.assertTrue(waited.stdout.startswith("TIMED_OUT: "), waited.stdout)
        self.same_result(proc, waited)
        self.assertEqual(proc.returncode, 3)

    def test_wait_reports_the_run_started_last(self):
        self.checks(self.slow(3, 0), self.quick(4))
        earlier = self.cli("gate", "2")
        self.assertEqual(earlier.returncode, 1, earlier.stdout + earlier.stderr)
        self.assertTrue(earlier.stdout.startswith("FAILED: "), earlier.stdout)
        proc = self.start("gate", "1")
        self.started("gate-1-1.txt")
        waited = self.cli("wait")
        self.assertEqual(waited.returncode, 0, waited.stdout + waited.stderr)
        self.assertTrue(waited.stdout.startswith("PASSED: "), waited.stdout)
        self.assertNotIn("FAILED", waited.stdout)
        self.same_result(proc, waited)

    def test_wait_returns_running_while_the_run_goes_on(self):
        self.checks(self.slow(10, 0))
        proc = self.start("gate", "1")
        output = self.started("gate-1-1.txt")
        begun = time.monotonic()
        waited = self.cli("wait", "--wait", "1")
        took = time.monotonic() - begun
        self.assertEqual(waited.returncode, 4, waited.stdout + waited.stderr)
        self.assertLess(took, 5, waited.stdout)
        first = waited.stdout.splitlines()[0]
        self.assertTrue(first.startswith("RUNNING: "), waited.stdout)
        self.assertIn(self.slow(10, 0), first)
        self.assertIsNotNone(self.output_line(waited.stdout), waited.stdout)
        self.assertIn(str(output), waited.stdout)
        self.assertIsNone(proc.poll(), "the run was stopped")  # it still goes on
        out, err = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 0, out + err)
        self.assertTrue(out.startswith("PASSED: "), out)
        again = self.cli("wait")
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(again.stdout.splitlines()[:1], out.splitlines()[:1])

    def test_wait_refuses_a_wait_outside_1_to_170(self):
        self.checks(self.slow(6, 0))
        self.start("gate", "1")
        self.started("gate-1-1.txt")
        for wait in ("171", "0"):
            begun = time.monotonic()
            r = self.cli("wait", "--wait", wait)
            took = time.monotonic() - begun
            self.assertEqual(r.returncode, 2, (wait, r.stdout, r.stderr))
            self.assertLess(took, 4, (wait, r.stdout, r.stderr))  # it waited for nothing
            errors = [x for x in r.stderr.splitlines() if x.startswith("ERROR:")]
            self.assertTrue(errors, (wait, r.stderr))
            self.assertTrue(any("170" in x for x in errors), (wait, r.stderr))
            self.assertNotIn("PASSED", r.stdout)

    def test_help_says_wait_blocks_at_most_170_seconds(self):
        r = subprocess.run([sys.executable, str(AUTODEV), "run", "--help"],
                           capture_output=True, text=True, cwd=self.cwd, check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("run wait", r.stdout)
        self.assertIn("170", r.stdout)

    def test_wait_with_no_run_is_an_error(self):
        self.checks(self.quick(0))
        begun = time.monotonic()
        r = self.cli("wait")
        took = time.monotonic() - begun
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertLess(took, 10, r.stderr)
        self.assertTrue(r.stderr.startswith("ERROR:"), r.stderr)
        self.assertRegex(r.stderr.lower(), r"\bno\b.*\bstarted\b")
        self.assertNotIn("PASSED", r.stdout + r.stderr)

    @unittest.skipIf(os.name == "nt", "POSIX signals")
    def test_wait_on_a_killed_run_is_an_error_not_a_pass(self):
        self.checks(self.slow(3, 0))
        proc = self.start("gate", "1")
        output = self.started("gate-1-1.txt")
        proc.send_signal(signal.SIGKILL)
        proc.wait()
        begun = time.monotonic()
        r = self.cli("wait")
        took = time.monotonic() - begun
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertLess(took, 15, r.stdout + r.stderr)  # not its full wait
        errors = [x for x in r.stderr.splitlines() if x.startswith("ERROR:")]
        self.assertTrue(errors, r.stderr)
        self.assertIn("without a result", r.stderr)
        self.assertIn(str(output), r.stderr)
        self.assertNotIn("PASSED", r.stdout + r.stderr)

    def test_wait_refuses_arguments_only_run_takes(self):
        self.checks(self.quick(0))
        done = self.cli("gate", "1")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        # With nothing more, `run wait` reports that finished run.
        plain = self.cli("wait")
        self.assertEqual(plain.returncode, 0, plain.stdout + plain.stderr)
        self.assertTrue(plain.stdout.startswith("PASSED: "), plain.stdout)
        for extra in (("1",), ("--files", "src/a.txt"), ("--tests", "x"),
                      ("--out", str(self.ad / "tmp" / "o.txt")), ("--timeout", "5"),
                      ("--show",)):
            r = self.cli("wait", *extra)
            self.assertEqual(r.returncode, 2, (extra, r.stdout, r.stderr))
            self.assertTrue([x for x in r.stderr.splitlines() if x.startswith("ERROR:")],
                            (extra, r.stderr))
            self.assertNotIn("PASSED", r.stdout, extra)
        # Arguments after `--` are for a command `wait` doesn't run.
        r = subprocess.run([sys.executable, str(AUTODEV), "run", "wait", "--dir",
                            str(self.ad), "--", "-k", "x"], capture_output=True,
                           text=True, cwd=self.cwd, check=False, timeout=200)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("arguments after `--`", r.stderr)
        self.assertNotIn("PASSED", r.stdout)

    def test_wait_shows_the_runs_own_tail(self):
        py = shlex.quote(sys.executable)
        self.checks(f"{py} -c 'import time; print(\"started\", flush=True); "
                    "time.sleep(2); print(\"one\"); print(\"two\")'")
        proc = self.start("gate", "1", "--tail", "1")
        self.started("gate-1-1.txt")
        waited = self.cli("wait")
        self.assertEqual(waited.returncode, 0, waited.stdout + waited.stderr)
        out = self.same_result(proc, waited)
        self.assertIn("the last 1 of its lines:", out)
        # A --tail of its own overrides the run's.
        more = self.cli("wait", "--tail", "3")
        self.assertIn("all of its lines:", more.stdout)
        self.assertIn("    started", more.stdout)

    def test_wait_json_matches_runs_json(self):
        self.checks(self.slow(2, 0))
        proc = self.start("gate", "1", "--json")
        self.started("gate-1-1.txt")
        waited = self.cli("wait", "--json")
        self.assertEqual(waited.returncode, 0, waited.stdout + waited.stderr)
        out, err = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 0, out + err)
        self.assertEqual(waited.stdout, out)
        self.assertEqual(json.loads(out)["result"], "PASSED")

    @unittest.skipIf(os.name == "nt", "POSIX signals")
    def test_wait_reports_a_run_stopped_by_a_signal_as_an_error(self):
        self.checks(self.slow(5, 0))
        proc = self.start("gate", "1")
        self.started("gate-1-1.txt")
        proc.terminate()
        proc.wait()
        r = self.cli("wait")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("was stopped by a signal", r.stderr)
        self.assertNotIn("PASSED", r.stdout + r.stderr)

    def test_gate_and_test_refuse_wait(self):
        self.checks(self.quick(0))
        for what in (("gate", "1"), ("test",)):
            r = self.cli(*what, "--wait", "5")
            self.assertEqual(r.returncode, 2, (what, r.stdout, r.stderr))
            self.assertIn("--wait", r.stderr)
        self.assertFalse((self.ad / "tmp" / "run" / "records").exists())

    def test_show_keeps_no_record(self):
        self.checks(self.quick(0))
        self.assertEqual(self.cli("gate", "1", "--show").returncode, 0)
        r = self.cli("wait")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("was started", r.stderr)

    def test_wait_replays_a_whole_run_tests_warning(self):
        self.checks(self.slow(2, 0))
        proc = self.start("test")
        self.started("test-1.txt")
        waited = self.cli("wait")
        self.assertEqual(waited.returncode, 0, waited.stdout + waited.stderr)
        out = self.same_result(proc, waited)
        lines = out.splitlines()
        warned = [i for i, x in enumerate(lines) if x.startswith("  warning: ")]
        self.assertEqual(len(warned), 1, out)
        self.assertTrue(lines[warned[0] + 1].startswith("    "), out)  # its scoped lines
        self.assertIn("run test", lines[warned[0] + 1])

    def test_wait_json_while_running(self):
        self.checks(self.slow(6, 0))
        self.start("gate", "1")
        output = self.started("gate-1-1.txt")
        r = self.cli("wait", "--json", "--wait", "1")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        reply = json.loads(r.stdout)
        self.assertEqual(set(reply), {"result", "message", "command", "output", "seconds"})
        self.assertEqual(reply["result"], "RUNNING")
        self.assertEqual(reply["command"], self.slow(6, 0))
        self.assertEqual(reply["output"], str(output))
        self.assertIn("still running", reply["message"])
        self.assertIsInstance(reply["seconds"], (int, float))

    def test_wait_refuses_a_negative_tail(self):
        self.checks(self.quick(0))
        self.assertEqual(self.cli("gate", "1").returncode, 0)
        r = self.cli("wait", "--tail", "-1")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("ERROR: --tail must be 0 or more", r.stderr)
        self.assertNotIn("PASSED", r.stdout)

    def plant(self, output, **fields):
        """A record of a finished run whose output is `output`, as one planted
        in tmp/run/records/ would be; a secret file outside the artifact dir."""
        secret = self.tmp / "secret.txt"
        secret.write_text("SECRET-LINE\n")
        records = self.ad / "tmp" / "run" / "records"
        records.mkdir(parents=True, exist_ok=True)
        rec = {"pid": os.getpid(), "what": "gate", "check": 1, "command": "true",
               "output": str(output), "scope": "whole", "why": "", "warning": None,
               "tail": 40, "timeout": 600, "timeout_why": "the floor", "attempt": None,
               "started": time.time(), **fields}
        (records / "1.json").write_text(json.dumps(rec))
        return secret

    def refused(self, r, as_json=False):
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        said = json.loads(r.stdout)["message"] if as_json else r.stderr
        if as_json:
            self.assertEqual(json.loads(r.stdout)["result"], "ERROR", r.stdout)
        else:
            self.assertTrue(r.stderr.startswith("ERROR:"), r.stderr)
        for folder in ("evidence", "acceptance/base-run", "tmp"):
            self.assertIn(f"{self.ad.resolve()}/{folder}/", said)
        self.assertNotIn("SECRET-LINE", r.stdout + r.stderr)
        self.assertNotIn("PASSED", r.stdout + r.stderr)

    def test_wait_refuses_a_finished_run_whose_output_is_outside_the_artifact_dir(self):
        self.checks(self.quick(0))
        self.plant(self.tmp / "secret.txt", token="PASSED", exit=0, exit_code=0,
                   seconds=0.1, message="`true` exited 0 in 0.1s")
        self.refused(self.cli("wait"))
        self.refused(self.cli("wait", "--json"), as_json=True)

    def test_wait_refuses_an_output_where_out_may_not_write(self):
        self.checks(self.quick(0))
        self.plant(self.ad / "state.json", token="PASSED", exit=0, exit_code=0,
                   seconds=0.1, message="`true` exited 0 in 0.1s")
        r = self.cli("wait")
        self.refused(r)
        self.assertNotIn("schema", r.stdout + r.stderr)

    def test_wait_refuses_an_output_that_climbs_out_with_dotdot(self):
        self.checks(self.quick(0))
        self.plant(f"{self.ad}/tmp/../state.json", token="PASSED", exit=0, exit_code=0,
                   seconds=0.1, message="`true` exited 0 in 0.1s")
        r = self.cli("wait")
        self.refused(r)
        self.assertNotIn("schema", r.stdout + r.stderr)

    def test_a_tmp_linked_out_of_the_artifact_dir_is_refused_by_run_and_wait(self):
        self.checks(self.quick(0))
        outside = self.tmp / "outside"
        outside.mkdir()
        try:
            (self.ad / "tmp").symlink_to(outside, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"can't make a symlink here: {exc}")
        r = self.cli("gate", "1")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertTrue(r.stderr.startswith("ERROR:"), r.stderr)
        self.assertIn(f"resolves to {outside / 'run'}", r.stderr)
        self.assertNotIn("PASSED", r.stdout + r.stderr)
        self.assertEqual(list(outside.iterdir()), [])  # refused before writing there
        # A record left in the linked tmp/ (as an earlier run would have) is
        # refused too, and the error says where its output really is.
        (outside / "run" / "records").mkdir(parents=True)
        (outside / "run" / "gate-1-1.txt").write_text("done\n")
        self.plant(self.ad / "tmp" / "run" / "gate-1-1.txt", token="PASSED", exit=0,
                   exit_code=0, seconds=0.1, message="`true` exited 0 in 0.1s")
        r = self.cli("wait")
        self.refused(r)
        self.assertIn(f"resolves to {outside / 'run' / 'gate-1-1.txt'}", r.stderr)

    def test_wait_works_on_an_artifact_dir_reached_through_a_link(self):
        # The temp dir as given, not resolved (on macOS, /var is a link), and
        # the run reached through a link of its own.
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        real = base / "real"
        (real / "app" / ".auto-dev").mkdir(parents=True)
        try:
            (base / "link").symlink_to(real, target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"can't make a symlink here: {exc}")
        self.ad = base / "link" / "app" / ".auto-dev"
        self.wt = base / "link" / "app"
        self.checks(self.quick(0))
        done = self.cli("gate", "1")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        r = self.cli("wait")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("PASSED:"), r.stdout)
        self.assertEqual(r.stdout, done.stdout)

    def test_wait_refuses_an_output_linked_out_of_the_artifact_dir(self):
        self.checks(self.quick(0))
        link = self.ad / "tmp" / "run" / "gate-1-1.txt"
        secret = self.plant(link, token="PASSED", exit=0, exit_code=0, seconds=0.1,
                            message="`true` exited 0 in 0.1s")
        try:
            link.symlink_to(secret)
        except OSError as exc:
            self.skipTest(f"can't make a symlink here: {exc}")
        self.refused(self.cli("wait"))

    def test_wait_refuses_a_running_record_whose_output_is_outside_the_artifact_dir(self):
        self.checks(self.quick(0))
        self.plant(self.tmp / "secret.txt")  # no token, and its pid is alive
        r = self.cli("wait", "--wait", "1")
        self.refused(r)
        self.assertNotIn("RUNNING", r.stdout)

    def test_wait_reads_a_run_saved_under_tmp_run(self):
        self.checks(self.quick(0))
        self.assertEqual(self.cli("gate", "1").returncode, 0)
        r = self.cli("wait")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("PASSED:"), r.stdout)

    def test_wait_reads_a_run_given_out_under_evidence(self):
        self.checks(self.quick(0))
        out = self.ad / "evidence" / "P1.txt"
        done = self.cli("gate", "1", "--out", str(out))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        r = self.cli("wait")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("PASSED:"), r.stdout)
        self.assertEqual(r.stdout, done.stdout)
        self.assertIn(str(out), self.output_line(r.stdout))


class WriteRecordTest(unittest.TestCase):
    """`cmd_run.write_record`: a replace Windows refuses while `run wait` reads."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        from lib import cmd_run
        self.cmd_run = cmd_run
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = self.tmp / "1.json"
        self.path.write_text(json.dumps({"pid": 1}))

    def refuse(self, times):
        """os.replace, refused with PermissionError its first `times` calls."""
        real, calls = os.replace, []

        def replace(src, dst):
            calls.append(src)
            if len(calls) <= times:
                raise PermissionError(13, "in use by another process")
            return real(src, dst)
        return replace, calls

    def test_a_refused_replace_is_tried_again(self):
        from unittest import mock
        replace, calls = self.refuse(2)
        with mock.patch.object(self.cmd_run.os, "replace", replace):
            self.cmd_run.write_record(self.path, {"pid": 1, "token": "PASSED"})
        self.assertEqual(len(calls), 3)
        self.assertEqual(json.loads(self.path.read_text())["token"], "PASSED")
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["1.json"])

    def test_a_replace_refused_every_time_leaves_no_tmp_file(self):
        from unittest import mock
        replace, calls = self.refuse(1000)
        with mock.patch.object(self.cmd_run.os, "replace", replace), \
                mock.patch.object(self.cmd_run.time, "sleep"):
            with self.assertRaises(PermissionError):
                self.cmd_run.write_record(self.path, {"pid": 1, "token": "PASSED"})
        self.assertGreater(len(calls), 1)
        self.assertEqual(len(calls), self.cmd_run.REPLACE_TRIES)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["1.json"])
        self.assertNotIn("token", json.loads(self.path.read_text()))

    def test_a_link_planted_where_it_writes_is_not_followed(self):
        victim = self.tmp / "victim.txt"
        victim.write_text("keep me\n")
        # The name the record's temporary file once had, made ahead of it.
        planted = self.tmp / f"1.json.{os.getpid()}.tmp"
        try:
            planted.symlink_to(victim)
        except OSError as exc:
            self.skipTest(f"can't make a symlink here: {exc}")
        self.cmd_run.write_record(self.path, {"pid": 1, "token": "PASSED"})
        self.assertEqual(victim.read_text(), "keep me\n")
        self.assertEqual(json.loads(self.path.read_text())["token"], "PASSED")
        self.assertFalse(self.path.is_symlink())
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()),
                         sorted(["1.json", planted.name, "victim.txt"]))


class WaitReadTest(unittest.TestCase):
    """`run wait` reads the file it checked, never a link swapped in after."""

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        from lib import cmd_run
        self.cmd_run = cmd_run
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.ad = self.tmp / ".auto-dev"
        (self.ad / "tmp" / "run" / "records").mkdir(parents=True)
        self.output = self.ad / "tmp" / "run" / "gate-1-1.txt"
        self.output.write_text("done\n")
        self.secret = self.tmp / "secret.txt"
        self.secret.write_text("SECRET-LINE\n")

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "needs O_NOFOLLOW")
    def test_an_output_swapped_for_a_link_after_the_check_is_not_read(self):
        import argparse
        import contextlib
        import io
        from unittest import mock
        real = self.cmd_run.own_output

        def check_then_swap(ad, path, rec):
            checked = real(ad, path, rec)
            self.output.unlink()
            self.output.symlink_to(self.secret)
            return checked
        rec = {"pid": 1, "what": "gate", "check": 1, "command": "true",
               "output": str(self.output), "scope": "whole", "why": "", "warning": None,
               "tail": 40, "timeout": 600, "timeout_why": "the floor", "attempt": None,
               "token": "PASSED", "exit": 0, "exit_code": 0, "seconds": 0.1,
               "message": "`true` exited 0 in 0.1s"}
        args = argparse.Namespace(json=False, tail=None)
        out = io.StringIO()
        with mock.patch.object(self.cmd_run, "own_output", check_then_swap), \
                contextlib.redirect_stdout(out):
            with self.assertRaises(self.cmd_run.Fail) as caught:
                self.cmd_run.finished(args, self.ad, self.ad / "tmp" / "run" / "records"
                                      / "1.json", rec)
        self.assertEqual(caught.exception.code, 2)
        self.assertIn("can't be read", str(caught.exception))
        self.assertNotIn("SECRET-LINE", out.getvalue() + str(caught.exception))


VERIFY_SPEC = """\
# Spec

## Conditions
1. A todo can have a due date.
   - Example: Given a todo, when a due date is set, then it is kept.
   - Edge: none
   - Verify by: unit
2. An overdue todo is flagged.
   - Example: Given a past due date, when listed, then it is flagged.
   - Edge: none
   - Verify by: unit
"""

VERIFY_MANIFEST = """\
# Acceptance checks

| # | Check (path :: test name) | Kind | Base run | Covers | Level |
|---|---------------------------|------|----------|--------|-------|
| 1 | `tests/due.test.ts` :: "keeps the due date" | fail-to-pass | failed | Example | unit |
| 2 | `tests/due.test.ts` :: "flags an overdue todo" | fail-to-pass | failed | Example | unit |

## Not automatable
None.
"""

# The "runner": prints each test name in the files (or folders) it is given, from the lines
# that start with `test:`; exits 1 when a line says `FAIL`.
RUNNER = """\
import os, sys
bad = 0
paths = []
for arg in sys.argv[1:]:
    if os.path.isdir(arg):
        paths += sorted(os.path.join(d, f) for d, _, fs in os.walk(arg) for f in fs)
    else:
        paths.append(arg)
for path in paths:
    for line in open(path):
        if line.startswith("test:"):
            print("ok  " + line[5:].strip())
        if "FAIL" in line:
            bad = 1
print("done")
sys.exit(bad)
"""


class VerifyPrepTest(unittest.TestCase):
    """`autodev.py verify prep|tree`: the verifier's routine steps."""

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.wt = self.tmp / "app"
        self.ad = self.wt / ".auto-dev"
        self.wt.mkdir()
        self.git("init", "-q", "-b", "main")
        self.write("src/todo.ts", "export const todo = 1;\n")
        self.write("tests/due.test.ts", "test: an old test\n")
        self.write("runner.py", RUNNER)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.write(".auto-dev/.gitignore", "*\n")
        self.write(".auto-dev/PLAN.md", VERIFY_SPEC)
        self.write(".auto-dev/acceptance/MANIFEST.md", VERIFY_MANIFEST)
        # The acceptance check, committed as its own commit before the build.
        self.write("tests/due.test.ts", "test: an old test\ntest: keeps the due date\n")
        self.git("commit", "-q", "-am", "test: acceptance checks")
        self.tests_sha = self.git("rev-parse", "HEAD").strip()
        py = shlex.quote(sys.executable)
        (self.ad / "state.json").write_text(json.dumps({
            "schema": 6, "worktree": str(self.wt), "repo": {"base": "main"},
            "tests_commits": [{"sha": self.tests_sha, "paths": ["tests/due.test.ts"]}],
            "settings": {"gate": [{"kind": "test", "command": f"{py} runner.py tests",
                                   "report": "TEST.md",
                                   "files": f"{py} runner.py <files>"}]}}))
        # The coder's change: an edited file and a new one.
        self.write("src/todo.ts", "export const todo = 2;\n")
        self.write("src/due.ts", "export const due = 1;\n")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.wt), *args], env=BASE_ENV,
                              capture_output=True, text=True, check=True).stdout

    def write(self, rel, text):
        path = self.wt / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def verify(self, *args):
        return subprocess.run([sys.executable, str(AUTODEV), "verify", *args, "--dir",
                               str(self.ad)], capture_output=True, text=True,
                              cwd=self.tmp, env=BASE_ENV, check=False)

    def evidence(self, name):
        return (self.ad / "evidence" / name).read_text()

    def test_prep_drops_an_earlier_pass_s_runs_on_the_old_code(self):
        self.write(".auto-dev/evidence/old-code/P1.txt", "an earlier pass's\n")
        self.write(".auto-dev/evidence/mutation-set.json", "[]\n")
        temp = self.tmp / "temp"
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        left = temp / "auto-dev-old-code-left"
        (left / "tree").mkdir(parents=True)
        (left / "owner.json").write_text(json.dumps({"pid": gone.pid,
                                                     "dir": str(self.ad)}))
        r = subprocess.run([sys.executable, str(AUTODEV), "verify", "prep", "--dir",
                            str(self.ad)], capture_output=True, text=True, cwd=self.tmp,
                           env={**BASE_ENV, "TMPDIR": str(temp), "TEMP": str(temp),
                                "TMP": str(temp)}, check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((self.ad / "evidence" / "old-code").exists())
        self.assertFalse(left.exists())
        # What the passes keep stays.
        self.assertTrue((self.ad / "evidence" / "mutation-set.json").exists())

    def test_prep_puts_the_held_back_checks_back_for_the_verifier(self):
        r = self.verify("prep")  # off, as every run is unless it is turned on
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("held_back", r.stdout)
        store = self.tmp / "store"
        env = {**BASE_ENV, "AUTO_DEV_HELD_BACK_DIR": str(store)}
        state = json.loads((self.ad / "state.json").read_text())
        state.update(branch="feat/due", artifact_dir=str(self.ad),
                     held_back={"written": 1, "conditions": ["1"]})
        state["repo"]["name"] = "app"
        state["settings"]["held_back_checks"] = True
        (self.ad / "state.json").write_text(json.dumps(state))
        self.write(".auto-dev/held-back/HELD_BACK.md", "# Held-back checks\n")
        self.write(".auto-dev/held-back/checks/due.test.ts", "test: a later date\n")
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); "
                "from lib import held_back; "
                "state = json.load(open(sys.argv[2])); "
                "sys.exit(1 if held_back.hide(sys.argv[3], state) else 0)")
        subprocess.run([sys.executable, "-c", code, str(SCRIPTS),
                        str(self.ad / "state.json"), str(self.ad)], env=env, check=True)
        self.assertFalse((self.ad / "held-back").exists())
        self.assertEqual(len(list(store.glob("*/*/checks/due.test.ts"))), 1)
        r = subprocess.run([sys.executable, str(AUTODEV), "verify", "prep", "--dir",
                            str(self.ad)], capture_output=True, text=True, cwd=self.tmp,
                           env=env, check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"  held_back: {self.ad / 'held-back'}", r.stdout)
        self.assertTrue((self.ad / "held-back" / "checks" / "due.test.ts").is_file())
        self.assertEqual(list(store.glob("*/*")), [])
        # The folder is no part of the change set, and git sees none of it.
        self.assertNotIn("held-back", self.evidence("changes.diff"))
        # Gone from both places, it is reported lost: never a pass.
        shutil.rmtree(self.ad / "held-back")
        r = subprocess.run([sys.executable, str(AUTODEV), "verify", "prep", "--dir",
                            str(self.ad)], capture_output=True, text=True, cwd=self.tmp,
                           env=env, check=False)
        self.assertIn("  held_back: lost: report each as not run", r.stdout)

    def test_prep_does_the_first_pass_steps(self):
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("PREPARED: "), r.stdout)
        # The committed check is audited against its tests commit.
        self.assertTrue(self.evidence("integrity.txt").startswith("check-tests.py exit 0"),
                        self.evidence("integrity.txt"))
        tree = subprocess.run([sys.executable, str(SCRIPTS / "check-fresh.py"),
                               "--print-tree", str(self.wt)], capture_output=True,
                              text=True, check=True).stdout.strip()
        self.assertEqual(self.evidence("tree-start.txt").strip(), tree)
        self.assertIn(f"  tree: {tree}", r.stdout)
        # The change set holds the new file too (intent-to-add).
        diff = self.evidence("changes.diff")
        self.assertIn("src/due.ts", diff)
        self.assertIn("export const todo = 2;", diff)
        # The acceptance run is scoped to the check files and names its tests.
        self.assertIn("ok  keeps the due date", self.evidence("acceptance.txt"))
        c1 = self.evidence("P1.txt").splitlines()
        self.assertTrue(c1[0].startswith("Expected: "))
        self.assertIn("runner.py tests/due.test.ts", c1[1])
        self.assertIn("ok  keeps the due date", c1)
        self.assertNotIn("ok  an old test", c1)
        # Condition 2's check isn't in the check file: no line names it.
        self.assertIn('  unnamed: P2: flags an overdue todo', r.stdout)
        self.assertIn("evidence: P1.txt, P2.txt", r.stdout)
        # One check is named, so prep doesn't warn that none is.
        self.assertNotIn("warning:", r.stdout)
        # Each condition's checks run at the level its Verify by asks.
        self.assertIn("  level: P1: unit\n  level: P2: unit\n", r.stdout)

    def test_prep_leaves_a_file_the_running_app_left_out_of_the_change(self):
        self.write("data/dev.db", "rows the app wrote\n")
        self.write(".auto-dev/app-appeared.json", json.dumps(
            {"files": [{"path": "data/dev.db", "session": "s1"}]}))
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        diff = self.evidence("changes.diff")
        self.assertIn("src/due.ts", diff)
        self.assertNotIn("dev.db", diff)
        self.assertIn(" lines, 3 files)", r.stdout)
        # Never marked intent-to-add: git still sees it untracked.
        self.assertIn("?? data/dev.db", self.git("status", "--porcelain", "-uall"))
        # The tree hash prep saves leaves it out too: deleting it leaves the
        # pass fresh.
        (self.wt / "data" / "dev.db").unlink()
        self.assertEqual(self.verify("tree").returncode, 0)
        self.write("data/dev.db", "rows the app wrote\n")
        # Marked by an earlier run, it is still left out of the diff.
        self.git("add", "-N", "data/dev.db")
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        diff = self.evidence("changes.diff")
        self.assertNotIn("dev.db", diff)
        self.assertIn("src/due.ts", diff)
        self.assertIn("export const todo = 2;", diff)
        self.assertIn(" lines, 3 files)", r.stdout)

    def test_prep_says_which_condition_s_checks_run_below_its_verify_by(self):
        self.write(".auto-dev/PLAN.md", VERIFY_SPEC.replace(
            "then it is kept.\n   - Edge: none\n   - Verify by: unit",
            "then it is kept.\n   - Edge: none\n   - Verify by: end-to-end"))
        self.write(".auto-dev/acceptance/MANIFEST.md", VERIFY_MANIFEST.replace(
            '"keeps the due date" | fail-to-pass | failed | Example | unit |',
            '"keeps the due date" | fail-to-pass | failed | Example | integration (below '
            'end-to-end: the tests cannot start the app) |\n'
            '| 1 | `tests/due.test.ts` :: "keeps it when edited" | fail-to-pass | failed | '
            'Edge | unit (below end-to-end: the tests cannot start the app) |'))
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # The lowest of the condition's checks, and that check's own reason.
        self.assertIn("  level: P1: unit, below Verify by end-to-end: unit (below "
                      "end-to-end: the tests cannot start the app)\n", r.stdout)
        self.assertIn("  level: P2: unit\n", r.stdout)

    def test_prep_reads_a_manual_verify_by_as_asking_no_level(self):
        # The reason names a level; the condition asks for none.
        self.write(".auto-dev/PLAN.md", VERIFY_SPEC.replace(
            "then it is kept.\n   - Edge: none\n   - Verify by: unit",
            "then it is kept.\n   - Edge: none\n   - Verify by: manual — no end-to-end "
            "harness"))
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("  level: P1: unit\n  level: P2: unit\n", r.stdout)

    def test_a_property_check_s_level_counts_like_any_check_s(self):
        self.write(".auto-dev/PLAN.md", VERIFY_SPEC.replace(
            "then it is kept.\n   - Edge: none\n   - Verify by: unit",
            "then it is kept.\n   - Edge: none\n   - Verify by: integration"))
        self.write(".auto-dev/acceptance/MANIFEST.md", VERIFY_MANIFEST.replace(
            '"keeps the due date" | fail-to-pass | failed | Example | unit |',
            '"keeps the due date" | fail-to-pass | failed | Example | integration |\n'
            '| 1 | `tests/due.test.ts` :: "any date is kept" | fail-to-pass | failed | '
            'Property: a date set is the date read | unit (below integration: the '
            'generator runs in-process) |'))
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("  level: P1: unit, below Verify by integration: unit (below "
                      "integration: the generator runs in-process)\n", r.stdout)

    def test_an_edited_check_is_audited_against_every_tests_commit(self):
        self.write("tests/due.test.ts", "test: an old test\ntest: keeps the date\n")
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        integrity = self.evidence("integrity.txt")
        self.assertTrue(integrity.startswith("check-tests.py exit 3"), integrity)
        self.assertIn("ACCEPTANCE_MODIFIED\ttests/due.test.ts:2", integrity)
        # Nothing is put back: the audit's finding goes to the verifier.
        self.assertIn("keeps the date\n", (self.wt / "tests/due.test.ts").read_text())
        # A repair committed as a later tests commit is what the line is held to.
        self.git("commit", "-q", "-am", "test: repaired")
        state = json.loads((self.ad / "state.json").read_text())
        state["tests_commits"].append({"sha": self.git("rev-parse", "HEAD").strip(),
                                       "paths": ["tests/due.test.ts"]})
        (self.ad / "state.json").write_text(json.dumps(state))
        self.verify("prep")
        self.assertTrue(self.evidence("integrity.txt").startswith("check-tests.py exit 0"),
                        self.evidence("integrity.txt"))

    def test_a_live_mutation_run_is_waited_for(self):
        self.write(".auto-dev/evidence/mutants.json", "[]")
        self.write(".auto-dev/evidence/mutants.json.lock", f"{os.getpid()}\n")
        r = self.verify("prep", "--wait", "0")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("STILL_RUNNING: "), r.stdout)
        self.assertFalse((self.ad / "evidence" / "tree-start.txt").exists())

    def test_each_output_line_goes_to_the_longest_check_name_it_holds(self):
        self.write(".auto-dev/acceptance/MANIFEST.md", VERIFY_MANIFEST.replace(
            "flags an overdue todo", "keeps the due date when edited"))
        self.write("tests/due.test.ts", "test: an old test\ntest: keeps the due date\n"
                   "test: keeps the due date when edited\n")
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        c1, c2 = self.evidence("P1.txt"), self.evidence("P2.txt")
        self.assertIn("ok  keeps the due date\n", c1)
        self.assertNotIn("when edited", c1)
        self.assertIn("ok  keeps the due date when edited", c2)
        self.assertNotIn("unnamed:", r.stdout)

    def test_a_line_naming_two_unrelated_checks_goes_to_both(self):
        self.write("tests/due.test.ts",
                   "test: an old test\ntest: keeps the due date\n"
                   "test: flags an overdue todo\n"
                   "summary: keeps the due date, flags an overdue todo\n")
        self.write("runner.py", RUNNER.replace(
            'print("done")', 'print("summary: keeps the due date, flags an overdue todo")'))
        self.git("add", "runner.py")
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("unnamed:", r.stdout)
        for name in ("P1.txt", "P2.txt"):
            self.assertIn("summary: keeps the due date, flags an overdue todo",
                          self.evidence(name))

    def test_a_run_past_its_budget_is_stopped_and_said_so(self):
        self.write("runner.py", "import time\ntime.sleep(30)\n")
        r = self.verify("prep", "--budget", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("acceptance run ran past 1s and was stopped", r.stdout)
        self.assertIn("Result: the run ran past 1s and was stopped;", self.evidence("P1.txt"))
        self.assertNotIn("warning:", r.stdout)

    def test_without_a_scoped_form_the_whole_test_check_runs(self):
        state = json.loads((self.ad / "state.json").read_text())
        del state["settings"]["gate"][0]["files"]
        (self.ad / "state.json").write_text(json.dumps(state))
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("the whole suite", r.stdout)
        self.assertIn("ok  keeps the due date", self.evidence("acceptance.txt"))
        self.assertIn("runner.py tests\n", self.evidence("P1.txt"))

    def test_a_live_mutation_runner_is_waited_for(self):
        self.write(".auto-dev/evidence/mutation-run.lock", f"{os.getpid()}\n")
        r = self.verify("prep", "--wait", "0")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("STILL_RUNNING: "), r.stdout)
        (self.ad / "evidence" / "mutation-run.lock").write_text("999999999\n")
        self.assertEqual(self.verify("prep", "--wait", "0").returncode, 0)

    def test_prep_clears_the_last_passs_mutation_run_files(self):
        for name in ("mutation-run.json", "mutation-run-args.json", "mutation-pass.json"):
            self.write(f".auto-dev/evidence/{name}", "{}")
        self.assertEqual(self.verify("prep").returncode, 0)
        for name in ("mutation-run.json", "mutation-run-args.json", "mutation-pass.json"):
            self.assertFalse((self.ad / "evidence" / name).exists(), name)

    def test_tree_compares_with_the_tree_prep_noted(self):
        self.assertEqual(self.verify("tree").returncode, 2)  # no prep yet
        self.assertEqual(self.verify("prep").returncode, 0)
        r = self.verify("tree")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.split(": ")[0], "TREE")
        self.write("src/todo.ts", "export const todo = 3;\n")
        r = self.verify("tree")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("TREE_CHANGED: "), r.stdout)
        self.assertIn("  changed: src/todo.ts", r.stdout)

    def test_prep_runs_the_test_check_with_a_scoped_form(self):
        py = shlex.quote(sys.executable)
        state = json.loads((self.ad / "state.json").read_text())
        state["settings"]["gate"] = [
            {"kind": "test", "command": f"{py} -c \"print('repo ok')\"",
             "report": "CHECKS.md"},
            {"kind": "test", "command": f"{py} runner.py tests", "report": "TEST.md",
             "files": f"{py} runner.py <files>"}]
        (self.ad / "state.json").write_text(json.dumps(state))
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("PREPARED: "), r.stdout)
        acceptance = [x for x in r.stdout.splitlines() if x.startswith("  acceptance: ")]
        self.assertEqual(len(acceptance), 1, r.stdout)
        self.assertIn("runner.py tests/due.test.ts", acceptance[0])
        self.assertNotIn("the whole suite", acceptance[0])
        self.assertIn("ok  keeps the due date", self.evidence("acceptance.txt"))
        command = [x for x in self.evidence("P1.txt").splitlines()
                   if x.startswith("Command: ")]
        self.assertEqual(len(command), 1, self.evidence("P1.txt"))
        self.assertIn("runner.py tests/due.test.ts", command[0])
        self.assertNotIn("  unnamed: P1:", r.stdout)

    def test_prep_runs_the_first_test_check_whole_when_none_has_a_scoped_form(self):
        py = shlex.quote(sys.executable)
        state = json.loads((self.ad / "state.json").read_text())
        state["settings"]["gate"] = [
            {"kind": "test", "command": f"{py} runner.py tests", "report": "TEST.md"},
            {"kind": "test", "command": f"{py} -c \"print('second')\"",
             "report": "CHECKS.md"}]
        (self.ad / "state.json").write_text(json.dumps(state))
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        acceptance = [x for x in r.stdout.splitlines() if x.startswith("  acceptance: ")]
        self.assertEqual(len(acceptance), 1, r.stdout)
        self.assertIn("the whole suite", acceptance[0])
        self.assertIn("runner.py tests", acceptance[0])
        self.assertIn("ok  keeps the due date", self.evidence("acceptance.txt"))
        self.assertNotIn("second", self.evidence("acceptance.txt"))

    def test_prep_runs_the_first_of_two_scoped_test_checks(self):
        py = shlex.quote(sys.executable)
        state = json.loads((self.ad / "state.json").read_text())
        state["settings"]["gate"] = [
            {"kind": "test", "command": f"{py} runner.py tests", "report": "TEST.md",
             "files": f"{py} runner.py <files>"},
            {"kind": "test", "command": f"{py} -c \"print('second')\"",
             "report": "CHECKS.md", "files": f"{py} -c \"print('second')\" <files>"}]
        (self.ad / "state.json").write_text(json.dumps(state))
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ok  keeps the due date", self.evidence("acceptance.txt"))
        self.assertNotIn("second", self.evidence("acceptance.txt"))

    def test_prep_warns_when_the_output_names_no_check(self):
        py = shlex.quote(sys.executable)
        command = f"{py} -c \"print('repo ok')\""
        state = json.loads((self.ad / "state.json").read_text())
        state["settings"]["gate"] = [{"kind": "test", "command": command,
                                      "report": "TEST.md"}]
        (self.ad / "state.json").write_text(json.dumps(state))
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("PREPARED: "), r.stdout)
        warnings = [x for x in r.stdout.splitlines() if x.startswith("  warning: ")]
        self.assertEqual(len(warnings), 1, r.stdout)
        self.assertIn("names none of the 2 checks MANIFEST.md lists", warnings[0])
        self.assertIn(command, warnings[0])
        self.assertIn("  unnamed: P1: keeps the due date", r.stdout.splitlines())
        self.assertIn("  unnamed: P2: flags an overdue todo", r.stdout.splitlines())
        r = self.verify("prep", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["result"], "PREPARED")
        self.assertEqual(data["warning"], warnings[0][len("  warning: "):])

    def test_prep_does_not_warn_when_the_output_names_a_check(self):
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("warning:", r.stdout)
        unnamed = [x for x in r.stdout.splitlines() if x.startswith("  unnamed: ")]
        self.assertEqual(unnamed, ["  unnamed: P2: flags an overdue todo"])

    def test_prep_does_not_warn_when_the_manifest_lists_no_check(self):
        py = shlex.quote(sys.executable)
        state = json.loads((self.ad / "state.json").read_text())
        state["settings"]["gate"] = [{"kind": "test",
                                      "command": f"{py} -c \"print('repo ok')\"",
                                      "report": "TEST.md"}]
        (self.ad / "state.json").write_text(json.dumps(state))
        self.write(".auto-dev/acceptance/MANIFEST.md", VERIFY_MANIFEST.split("| 1 |")[0]
                   + "\n## Not automatable\n| # | Condition | Why | Proxy |\n"
                   "|---|---|---|---|\n| 1 | A todo can have a due date. | visual | none |\n")
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("PREPARED: "), r.stdout)
        self.assertNotIn("warning:", r.stdout)

    def test_prep_does_not_warn_on_a_run_stopped_at_its_time_limit(self):
        self.write("runner.py", "import time\ntime.sleep(30)\n")
        r = self.verify("prep", "--budget", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ran past 1s and was stopped", r.stdout)
        self.assertNotIn("warning:", r.stdout)

    def test_prep_warns_when_a_failing_run_names_no_check(self):
        py = shlex.quote(sys.executable)
        command = f"{py} -c \"print('repo broke'); raise SystemExit(1)\""
        state = json.loads((self.ad / "state.json").read_text())
        state["settings"]["gate"] = [{"kind": "test", "command": command,
                                      "report": "TEST.md"}]
        (self.ad / "state.json").write_text(json.dumps(state))
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("PREPARED: "), r.stdout)
        warnings = [x for x in r.stdout.splitlines() if x.startswith("  warning: ")]
        self.assertEqual(len(warnings), 1, r.stdout)
        self.assertIn("names none of the 2 checks MANIFEST.md lists", warnings[0])
        acceptance = [x for x in r.stdout.splitlines() if x.startswith("  acceptance: ")]
        self.assertEqual(len(acceptance), 1, r.stdout)
        self.assertIn("exited 1", acceptance[0])

    def test_prep_json_gives_a_null_warning_when_a_check_is_named(self):
        r = self.verify("prep", "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["result"], "PREPARED")
        self.assertIn("warning", data)
        self.assertIsNone(data["warning"])

    def saved_timings(self):
        path = self.ad / "tmp" / "run" / "timings.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def test_prep_saves_how_long_a_whole_acceptance_run_took(self):
        state = json.loads((self.ad / "state.json").read_text())
        del state["settings"]["gate"][0]["files"]
        (self.ad / "state.json").write_text(json.dumps(state))
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        command = state["settings"]["gate"][0]["command"]
        entry = self.saved_timings().get(command)
        self.assertIsNotNone(entry, self.saved_timings())
        self.assertEqual(entry["by"], "verify prep")

    def test_a_measured_command_with_args_sets_run_s_default_timeout(self):
        # Prep saves a whole run under the command it ran, <args> removed, and
        # `run` reads it there: the round trip, through the real writer.
        state = json.loads((self.ad / "state.json").read_text())
        check = state["settings"]["gate"][0]
        del check["files"]
        whole = check["command"]
        check["command"] += " <args>"
        (self.ad / "state.json").write_text(json.dumps(state))
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(list(self.saved_timings()), [whole], self.saved_timings())
        measured = self.saved_timings()[whole]["seconds"]
        run = [sys.executable, str(AUTODEV), "run", "test", "--dir", str(self.ad)]
        r = subprocess.run([*run, "--json"], capture_output=True, text=True, cwd=self.tmp,
                           env=BASE_ENV, check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)["timeout"], max(600, math.ceil(2 * measured)))
        r = subprocess.run(run, capture_output=True, text=True, cwd=self.tmp, env=BASE_ENV,
                           check=False)
        self.assertIn(f"  timeout: 600s — the floor: twice the {measured:g}s whole run "
                      "verify prep measured is less", r.stdout.splitlines(), r.stdout)

    def test_prep_saves_no_time_for_a_scoped_acceptance_run(self):
        r = self.verify("prep")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse([c for c, e in self.saved_timings().items()
                          if e.get("by") == "verify prep"], self.saved_timings())


# The fake test command for MutationRunTest: fails when `limit < 5` is gone
# (so M1 is killed), never looks at `count + 1` (M2 survives), sleeps 4 s when
# the code says SLEEP, and with MUT_WRITE set leaves a new file each run.
MUT_CHECK = """\
import os, sys, time
code = open("src/calc.txt").read()
if os.environ.get("MUT_WRITE") or os.path.exists("write-files"):
    open("out-%d.txt" % time.time_ns(), "w").close()
if "SLEEP" in code or os.path.exists("slow-baseline"):
    time.sleep(4)
if "BROKEN" in code:
    sys.exit(1)
sys.exit(0 if "limit < 5" in code else 1)
"""
MUT_RUN_SET = [
    {"id": "M1", "file": "src/calc.txt", "line": 1, "find": "limit < 5",
     "replace": "limit <= 5", "condition": "1"},
    {"id": "M2", "file": "src/calc.txt", "line": 2, "find": "count + 1",
     "replace": "count - 1", "condition": "1"},
]

MUT_SLOW = [{"id": "M3", "file": "src/calc.txt", "line": 3, "find": "fast",
             "replace": "SLEEP", "condition": "1"}]


class MutationRunTest(unittest.TestCase):
    """`autodev.py mutants run|wait`: the verifier's mutation run, scripted."""

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.wt = self.tmp / "app"
        self.ad = self.wt / ".auto-dev"
        self.wt.mkdir()
        self.git("init", "-q", "-b", "main")
        self.write("src/calc.txt", "if (limit < 5) return;\nreturn count + 1;\nfast\n")
        self.write("check.py", MUT_CHECK)
        self.write(".gitignore", "out-*.txt\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.write(".auto-dev/.gitignore", "*\n")
        py = shlex.quote(sys.executable)
        self.state(mutation_max=20, files=f"{py} check.py <files>", command=f"{py} check.py")
        self.write("src/calc.txt", "if (limit < 5) return;\nreturn count + 1;\nfast\n// changed\n")
        self.note_tree()
        self.mutants(MUT_RUN_SET)

    def note_tree(self):
        """evidence/tree-start.txt, as `verify prep` writes it."""
        tree = subprocess.run([sys.executable, str(SCRIPTS / "check-fresh.py"), "--print-tree",
                               str(self.wt)], capture_output=True, text=True,
                              check=True).stdout.strip()
        self.write(".auto-dev/evidence/tree-start.txt", tree + "\n")

    def state(self, mutation_max, files, command, **top):
        """state.json; `top` sets top-level keys (high_risk, briefs) and
        `standard_max` the standard-risk cap."""
        settings = {"mutation_max": mutation_max, "gate": [
            {"kind": "test", "command": command, "report": "TEST.md", "files": files}]}
        if "standard_max" in top:
            settings["mutation_standard_max"] = top.pop("standard_max")
        self.write(".auto-dev/state.json", json.dumps({
            "schema": 6, "worktree": str(self.wt), "repo": {"base": "main"},
            "settings": settings, **top}))

    def risk_state(self, high, **top):
        py = shlex.quote(sys.executable)
        self.state(mutation_max=20, files=f"{py} check.py <files>",
                   command=f"{py} check.py", high_risk=high, **top)

    def four_mutants(self):
        self.write("src/calc.txt", "if (limit < 5) return;\nreturn count + 1;\nfast\n"
                                   "// changed\nlater\nlast\n")
        self.note_tree()
        self.mutants(MUT_RUN_SET + [
            {"id": "M3", "file": "src/calc.txt", "line": 5, "find": "later",
             "replace": "LATER", "condition": "1"},
            {"id": "M4", "file": "src/calc.txt", "line": 6, "find": "last",
             "replace": "LAST", "condition": "1"}])

    def test_a_standard_risk_run_refuses_more_mutants_than_its_small_cap(self):
        self.risk_state(False)
        self.four_mutants()
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(r.returncode, 7, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("MALFORMED: "), r.stdout)
        self.assertIn("mutants.json holds 4 mutants, over this run's cap of 3", r.stdout)
        self.assertIn("limit < 5", (self.wt / "src" / "calc.txt").read_text())
        # Refused before anything runs: no timed run, no mutate.py.
        for name in ("mutation-cold-run.txt", "mutate.log"):
            self.assertFalse((self.ad / "evidence" / name).exists(), name)

    def test_a_set_over_the_cap_is_refused_before_the_wait_for_the_reviewer(self):
        self.risk_state(False, briefs=[self.reviewer_brief()])
        self.four_mutants()
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set", "--reviewer-wait", "60",
                             "--wait", "20")
        self.assertEqual(r.returncode, 7, r.stdout + r.stderr)
        self.assertFalse((self.ad / "evidence" / "mutation-cold-run.txt").exists())

    def test_a_high_risk_run_keeps_the_full_cap(self):
        self.risk_state(True)
        self.four_mutants()
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertIn(r.returncode, (0, 1), r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("DONE: "), r.stdout)
        self.assertIn("summary: 4 mutants", r.stdout)

    def test_the_standard_cap_follows_its_key_and_never_passes_mutation_max(self):
        self.risk_state(False, standard_max=4)
        self.four_mutants()
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertTrue(r.stdout.startswith("DONE: "), r.stdout + r.stderr)
        py = shlex.quote(sys.executable)
        self.state(mutation_max=1, files=f"{py} check.py <files>", command=f"{py} check.py",
                   high_risk=False, standard_max=4)
        self.mutants(MUT_RUN_SET)
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(r.returncode, 7, r.stdout + r.stderr)
        self.assertIn("holds 2 mutants, over this run's cap of 1", r.stdout)

    def test_standard_max_zero_turns_mutation_off_on_a_standard_risk_run_only(self):
        self.risk_state(False, standard_max=0)
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
        self.assertIn("NOT_RUN: mutation is off (`mutation.standard_max: 0`)", r.stdout)
        self.assertFalse((self.ad / "evidence" / "mutation-run.lock").exists())
        self.risk_state(True, standard_max=0)
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertTrue(r.stdout.startswith("DONE: "), r.stdout + r.stderr)

    def reviewer_brief(self, n=2, **extra):
        return {"worker": "reviewer", "n": n, "seq": 9, **extra}

    def test_a_standard_risk_run_plants_nothing_until_the_reviewer_has_returned(self):
        self.risk_state(False, briefs=[self.reviewer_brief(1), self.reviewer_brief(2)])
        self.write(".auto-dev/returns/reviewer-1.json", "{}")  # an earlier pass's
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set", "--wait", "4")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("RUNNING: "), r.stdout)
        # Nothing ran: no cold run, no mutate.py, and the source is untouched.
        for name in ("mutation-cold-run.txt", "mutate.log", "mutants.json.backup"):
            self.assertFalse((self.ad / "evidence" / name).exists(), name)
        self.assertIn("limit < 5", (self.wt / "src" / "calc.txt").read_text())
        # The set's base is saved before the wait, as on any pass that chose it.
        self.assertIn("// changed", self.evidence("mutation-base.diff"))
        self.write(".auto-dev/returns/reviewer-2.json", "{}")
        r = self.mutants_cmd("wait", "--wait", "60")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("DONE: "), r.stdout)
        self.assertRegex(r.stdout, r"waited \d+s for the reviewer to return")
        self.assertIn("survived: M2 src/calc.txt:2", r.stdout)

    def test_a_reviewer_still_out_after_the_wait_leaves_the_mutation_check_not_run(self):
        self.risk_state(False, briefs=[self.reviewer_brief()])
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set", "--reviewer-wait", "1")
        self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
        self.assertIn("NOT_RUN: the reviewer had not returned after 1s: it reads the same "
                      "tree, so no mutant was planted", r.stdout)
        self.assertFalse((self.ad / "evidence" / "mutate.log").exists())
        self.assertFalse((self.ad / "evidence" / "mutation-record.json").exists())
        self.assertIn("limit < 5", (self.wt / "src" / "calc.txt").read_text())

    def test_a_reviewer_that_returned_or_was_replaced_is_not_waited_for(self):
        self.risk_state(False, briefs=[self.reviewer_brief(2),
                                       self.reviewer_brief(3, retried_as=4)])
        self.write(".auto-dev/returns/reviewer-2.json", "{}")
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set", "--reviewer-wait", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("for the reviewer", r.stdout)

    def test_a_high_risk_run_has_no_reviewer_to_wait_for(self):
        # Its panel is spawned only after the verifier.
        self.risk_state(True, briefs=[{"worker": "code-reviewer", "n": 2, "seq": 9}])
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set", "--reviewer-wait", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("for the reviewer", r.stdout)

    def test_a_tier_raised_while_the_reviewer_is_out_still_waits_for_it(self):
        # The pass was opened on the standard lane: its reviewer reads the
        # tree beside the verifier, whatever the tier is now.
        self.risk_state(True, briefs=[self.reviewer_brief()])
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set", "--reviewer-wait", "1")
        self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
        self.assertIn("NOT_RUN: the reviewer had not returned", r.stdout)
        self.assertFalse((self.ad / "evidence" / "mutate.log").exists())

    def test_nothing_to_run_does_not_wait_for_the_reviewer(self):
        self.risk_state(False, briefs=[self.reviewer_brief()])
        self.mutants(MUT_RUN_SET, to_run=[])
        r = self.mutants_cmd("run", "--files", "check.py", "--reviewer-wait", "1")
        self.assertNotIn("the reviewer", r.stdout)
        self.assertNotEqual(r.returncode, 6, r.stdout + r.stderr)

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.wt), *args], env=BASE_ENV,
                              capture_output=True, text=True, check=True).stdout

    def write(self, rel, text):
        path = self.wt / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def mutants(self, entries, to_run=None):
        self.write(".auto-dev/evidence/mutation-set.json", json.dumps(entries))
        self.write(".auto-dev/evidence/mutants.json",
                   json.dumps(entries if to_run is None else to_run))

    def evidence(self, name):
        return (self.ad / "evidence" / name).read_text()

    def mutants_cmd(self, *args):
        return subprocess.run([sys.executable, str(AUTODEV), "mutants", *args, "--dir",
                               str(self.ad)], capture_output=True, text=True,
                              cwd=self.tmp, env=BASE_ENV, check=False)

    def test_a_new_set_is_timed_run_and_recorded(self):
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("DONE: "), r.stdout)
        self.assertIn("cold run: 1s, measured", r.stdout)
        self.assertIn("killed", r.stdout)
        self.assertIn("survived: M2 src/calc.txt:2", r.stdout)
        self.assertEqual(self.evidence("mutation-cold-run.txt"), "1\n")
        self.assertIn("// changed", self.evidence("mutation-base.diff"))
        self.assertTrue(self.evidence("mutation-cmd.txt").strip().endswith("check.py check.py"))
        record = json.loads(self.evidence("mutation-record.json"))
        self.assertEqual({r["id"]: r["status"] for r in record["results"]},
                         {"M1": "killed", "M2": "survived"})
        # The source is as it was.
        self.assertIn("limit < 5", (self.wt / "src" / "calc.txt").read_text())

    def test_run_returns_while_the_runner_goes_on_and_wait_gets_the_result(self):
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set", "--wait", "0")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("RUNNING: "), r.stdout)
        r = self.mutants_cmd("wait", "--wait", "60")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("DONE: "), r.stdout)

    def test_a_kept_set_reuses_the_saved_cold_run(self):
        self.write(".auto-dev/evidence/mutation-cold-run.txt", "7\n")
        r = self.mutants_cmd("run", "--files", "check.py")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("cold run: 7s, saved by an earlier pass", r.stdout)
        self.assertEqual(self.evidence("mutation-cold-run.txt"), "7\n")
        self.assertFalse((self.ad / "evidence" / "mutation-base.diff").exists())

    def test_a_timeout_that_was_too_short_is_retimed_once(self):
        slow = [{"id": "M3", "file": "src/calc.txt", "line": 3, "find": "fast",
                 "replace": "SLEEP", "condition": "1"}]
        self.mutants(slow)
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("re-timed once (1 of 1 applied mutants timed out): timeout now 6s",
                      r.stdout)
        self.assertEqual(self.evidence("mutation-cold-run.txt"), "2\n")
        self.assertIn("survived: M3", r.stdout)

    def test_tests_failing_unmutated_are_reported_not_timed(self):
        self.write("src/calc.txt", "BROKEN\n")
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("FAILING: "), r.stdout)
        self.assertFalse((self.ad / "evidence" / "mutation-cold-run.txt").exists())

    def test_a_test_command_that_changes_the_tree_is_left_changes(self):
        self.write(".gitignore", "")
        (self.wt / "write-files").write_text("")
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("LEFT_CHANGES: "), r.stdout)
        self.assertIn("out-", r.stdout)

    def test_nothing_to_run_only_records(self):
        # M1 is killed, so a re-check of the same code carries it forward.
        self.mutants(MUT_RUN_SET[:1])
        first = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.mutants(MUT_RUN_SET[:1], to_run=[])
        r = self.mutants_cmd("run", "--files", "check.py")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("no mutant to run", r.stdout)
        self.assertIn("1 carried forward", r.stdout)

    def test_a_saved_time_too_short_for_the_baseline_is_retimed(self):
        self.mutants(MUT_RUN_SET[:1])
        self.write(".auto-dev/evidence/mutation-cold-run.txt", "1\n")
        (self.wt / "slow-baseline").write_text("")
        self.write(".gitignore", "out-*.txt\nslow-baseline\n")
        self.note_tree()
        r = self.mutants_cmd("run", "--files", "check.py")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("re-timed once (the unmutated scoped command ran past the timeout)",
                      r.stdout)
        self.assertGreater(float(self.evidence("mutation-cold-run.txt")), 1)
        self.assertNotIn("FAILING", r.stdout)

    def test_a_test_saying_timed_out_is_a_failing_test(self):
        # A saved time skips the cold run, so mutate.py's baseline meets it.
        self.write(".auto-dev/evidence/mutation-cold-run.txt", "5\n")
        self.write("check.py", 'print("test timed out after 10m0s"); raise SystemExit(1)\n')
        self.note_tree()
        r = self.mutants_cmd("run", "--files", "check.py")
        self.assertEqual(r.returncode, 5, r.stdout + r.stderr)
        self.assertNotIn("re-tim", r.stdout)

    def test_an_all_invalid_run_is_recorded_only_the_second_time(self):
        bad = [{"id": "M9", "file": "src/calc.txt", "line": 1, "find": "nowhere",
                "replace": "x", "condition": "1"}]
        self.mutants(bad)
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(r.returncode, 8, r.stdout + r.stderr)
        self.assertIn("nothing is recorded yet", r.stdout)
        self.assertFalse((self.ad / "evidence" / "mutation-record.json").exists())
        r = self.mutants_cmd("run", "--files", "check.py")
        self.assertEqual(r.returncode, 8, r.stdout + r.stderr)
        self.assertIn("the pass is recorded", r.stdout)
        self.assertTrue((self.ad / "evidence" / "mutation-record.json").exists())

    def test_code_changed_since_prep_is_kept(self):
        self.mutants(MUT_RUN_SET[:1])
        self.write("src/calc.txt", self.evidence("../../src/calc.txt") + "// later\n")
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(r.returncode, 9, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("KEPT: "), r.stdout)

    def test_a_mutant_named_but_not_run_is_incomplete(self):
        self.mutants(MUT_RUN_SET, to_run=MUT_RUN_SET[:1])
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("missing: M2", r.stdout)

    def test_a_live_mutate_run_is_waited_for_never_reported(self):
        lock = self.ad / "evidence" / "mutants.json.lock"
        lock.write_text(f"{os.getpid()}\n")
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set", "--wait", "3")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        lock.unlink()
        r = self.mutants_cmd("wait", "--wait", "60")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("DONE: "), r.stdout)

    def test_a_bad_files_path_is_a_usage_error(self):
        r = self.mutants_cmd("run", "--files", "nope.py", "--new-set")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("does not exist", r.stderr)

    def test_a_run_while_an_earlier_runner_holds_the_lock_is_busy(self):
        self.write(".auto-dev/evidence/mutation-run.lock", f"{os.getpid()}\n")
        r = self.mutants_cmd("run", "--files", "check.py", "--wait", "0")
        self.assertEqual(r.returncode, 10, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("BUSY: "), r.stdout)

    def test_no_mutant_is_planted_while_the_run_recipe_s_app_is_up(self):
        import fcntl
        self.write(".auto-dev/evidence/running/holder.lock", "")
        with open(self.ad / "evidence" / "running" / "holder.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)  # as the app's holder holds it
            r = self.mutants_cmd("run", "--files", "check.py", "--new-set", "--wait", "0")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("no mutant is planted while the app runs", r.stderr)
        self.assertFalse((self.ad / "evidence" / "mutation-run.lock").exists())
        # A leftover lock file nobody holds, whatever pid it names, blocks nothing.
        self.write(".auto-dev/evidence/running/holder.lock", f"{os.getpid()}\n")
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_no_mutation_run_starts_while_a_run_on_the_old_code_is_going(self):
        records = self.ad / "tmp" / "run" / "records"
        records.mkdir(parents=True)
        going = {"pid": os.getpid(), "old_code": True, "started": time.time(),
                 "command": "npm test"}
        (records / "1.json").write_text(json.dumps(going))
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set", "--wait", "0")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("a run on the old code is going", r.stderr)
        self.assertFalse((self.ad / "evidence" / "mutation-run.lock").exists())
        # One that has ended, or a run on the new code, holds nothing back.
        (records / "1.json").write_text(json.dumps({**going, "token": "PASSED"}))
        (records / "2.json").write_text(json.dumps({**going, "old_code": False}))
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_held_back_file_is_never_given_to_the_mutation_run(self):
        self.write(".auto-dev/held-back/checks/check.py", MUT_CHECK)
        held = ".auto-dev/held-back/checks/check.py"
        py = shlex.quote(sys.executable)
        on = {"settings": {"mutation_max": 20, "held_back_checks": True, "gate": [
            {"kind": "test", "command": f"{py} check.py", "report": "TEST.md",
             "files": f"{py} check.py <files>"}]}}
        state = json.loads((self.ad / "state.json").read_text())
        (self.ad / "state.json").write_text(json.dumps({**state, **on}))
        r = self.mutants_cmd("run", "--files", "check.py", held, "--new-set", "--wait", "0")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn(f"{held} is a held-back file: it is never given to the mutation run",
                      r.stderr)
        self.assertFalse((self.ad / "evidence" / "mutation-run.lock").exists())
        # Off, the same call is not refused, and nothing names the folder.
        (self.ad / "state.json").write_text(json.dumps(state))
        r = self.mutants_cmd("run", "--files", "check.py", held, "--new-set")
        self.assertNotEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertNotIn("held-back", r.stdout + r.stderr)

    def test_wait_with_no_run_started(self):
        r = self.mutants_cmd("wait", "--wait", "0")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("NOT_STARTED: "), r.stdout)

    def test_a_renamed_file_in_the_change(self):
        # verify prep marks new files intent-to-add, so git sees a move as a rename.
        self.write("src/moved.txt", "x\n")
        self.git("add", "src/moved.txt")
        self.git("commit", "-q", "-m", "a file to move")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        (self.wt / "src" / "moved.txt").rename(self.wt / "src" / "renamed.txt")
        self.git("add", "-N", "src/renamed.txt")
        self.note_tree()
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("DONE: "), r.stdout)

    def test_a_runner_that_died_leaves_no_mutant_behind(self):
        self.write(".auto-dev/evidence/mutation-run-args.json", json.dumps({"id": "x"}))
        self.write(".auto-dev/evidence/mutants.json.lock", "999999999\n")
        r = self.mutants_cmd("wait", "--wait", "5")
        self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
        self.assertIn("no mutant is left in the tree", r.stdout)
        self.assertFalse((self.ad / "evidence" / "mutants.json.lock").exists())

    def test_one_retime_a_pass_even_across_runs(self):
        self.mutants(MUT_RUN_SET[:1])
        self.write(".auto-dev/evidence/mutation-cold-run.txt", "1\n")
        self.write(".auto-dev/evidence/mutation-pass.json", json.dumps({"retimed": "before"}))
        (self.wt / "slow-baseline").write_text("")
        self.write(".gitignore", "out-*.txt\nslow-baseline\n")
        self.note_tree()
        r = self.mutants_cmd("run", "--files", "check.py")
        self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
        self.assertIn("after this pass's re-time", r.stdout)
        self.assertNotIn("re-timed once", r.stdout)

    def test_run_keeps_to_one_wait_budget(self):
        # An earlier runner holds the lock for about 2 s of a 3 s budget; the
        # new run then must not wait a further 3 s for its own result.
        self.mutants(MUT_SLOW)
        self.write(".auto-dev/evidence/mutation-cold-run.txt", "20\n")
        holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(2)"])
        threading.Thread(target=holder.wait, daemon=True).start()  # reaped as it ends
        self.write(".auto-dev/evidence/mutation-run.lock", f"{holder.pid}\n")
        started = time.monotonic()
        r = self.mutants_cmd("run", "--files", "check.py", "--wait", "3")
        took = time.monotonic() - started
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertLess(took, 5, took)
        self.mutants_cmd("wait", "--wait", "60")

    def test_a_runner_leaves_a_lock_it_no_longer_owns(self):
        self.mutants(MUT_SLOW)
        self.write(".auto-dev/evidence/mutation-cold-run.txt", "20\n")
        r = self.mutants_cmd("run", "--files", "check.py", "--wait", "0")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        lock = self.ad / "evidence" / "mutation-run.lock"
        for _ in range(50):  # until the runner has written its own pid
            if lock.read_text().strip().isdigit():
                break
            time.sleep(0.1)
        lock.write_text(f"{os.getpid()}\n")  # taken over, say
        r = self.mutants_cmd("wait", "--wait", "60")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(lock.read_text().strip(), str(os.getpid()))

    def test_a_mode_change_during_the_run_is_left_changes(self):
        self.mutants(MUT_RUN_SET[:1])
        self.write("check.py", MUT_CHECK.replace(
            "if \"SLEEP\"", "os.chmod(\"src/calc.txt\", 0o600 if os.stat(\"src/calc.txt\")"
            ".st_mode & 0o044 else 0o644)\nif \"SLEEP\""))
        self.note_tree()
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertIn("src/calc.txt", r.stdout)

    def test_mutation_off_or_no_prep_does_not_run(self):
        py = shlex.quote(sys.executable)
        self.state(mutation_max=0, files=None, command=f"{py} check.py")
        r = self.mutants_cmd("run")
        self.assertEqual(r.returncode, 6, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("NOT_RUN: "), r.stdout)
        (self.ad / "evidence" / "tree-start.txt").unlink()
        self.assertEqual(self.mutants_cmd("run").returncode, 2)

    def test_the_mutation_run_uses_the_test_check_with_a_scoped_form(self):
        py = shlex.quote(sys.executable)
        self.write(".auto-dev/state.json", json.dumps({
            "schema": 6, "worktree": str(self.wt), "repo": {"base": "main"},
            "settings": {"mutation_max": 20, "gate": [
                {"kind": "test", "command": f"{py} -c pass", "report": "CHECKS.md"},
                {"kind": "test", "command": f"{py} check.py", "report": "TEST.md",
                 "files": f"{py} check.py <files>"}]}}))
        r = self.mutants_cmd("run", "--files", "check.py", "--new-set")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(self.evidence("mutation-cmd.txt").strip().endswith("check.py check.py"),
                        self.evidence("mutation-cmd.txt"))
        record = json.loads(self.evidence("mutation-record.json"))
        self.assertEqual({m["id"]: m["status"] for m in record["results"]}["M1"], "killed")

    def help_of(self, subcommand):
        """`autodev.py <subcommand> --help`, its whitespace collapsed to single spaces."""
        r = subprocess.run([sys.executable, str(AUTODEV), subcommand, "--help"],
                           capture_output=True, text=True, cwd=self.tmp, env=BASE_ENV,
                           check=False)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return " ".join(r.stdout.split())

    def test_mutants_wait_defaults_to_170_seconds(self):
        text = self.help_of("mutants")
        self.assertIn("default 170", text)
        self.assertNotIn("default 270", text)

    def test_verify_prep_waits_no_longer_than_mutants_wait(self):
        # Both from the parsers' own defaults: prep gives up on a live mutation
        # run when `mutants wait` would, and prints STILL_RUNNING.
        verify, mutants = self.help_of("verify"), self.help_of("mutants")
        theirs = re.search(r"seconds to wait for the runner \(default (\d+)\)", mutants)
        ours = re.search(r"seconds to wait for a live mutation run \(default (\d+)\)",
                         verify)
        self.assertTrue(theirs and ours, verify)
        self.assertEqual(ours.group(1), theirs.group(1))
        self.assertEqual(ours.group(1), "170")
        self.assertIn("(default 170, no longer than `mutants wait`;", verify)
        self.assertNotIn("270", verify)

    def test_mutants_help_states_the_wait_the_parser_uses(self):
        # Built from the parser's own default, so it changes when the default does.
        self.assertIn("--wait WAIT run/wait: seconds to wait for the runner (default 170)",
                      self.help_of("mutants"))


class CliTest(unittest.TestCase):
    def test_missing_state_cannot_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, str(AUTODEV), "show", "--dir", tmp],
                               capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 2)

    def test_bad_arguments_cannot_run(self):
        r = subprocess.run([sys.executable, str(AUTODEV), "phase", "9", "done"],
                           capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 2)


# ------------------------------------------------------------------ mutants
# A verifier re-check runs again only the mutants whose earlier result may be
# stale (`autodev.py mutants select`), and each finished pass is recorded as the
# next pass's baseline (`autodev.py mutants record`). The throwaway repo's
# source and tests are an example in TypeScript, with one Python and one Ruby
# test file for the cross-stack cases.

def stale_lines(count, special, prefix):
    """`count` lines ending in a newline; `special` maps a 1-based line to its text."""
    return "".join(special.get(i, f"{prefix}{i};") + "\n" for i in range(1, count + 1))


STALE_FILES = {
    "src/a.ts": stale_lines(20, {10: "  return total > 0;", 14: "  return count + 1;"},
                            "export const a"),
    "src/b.ts": stale_lines(45, {10: "  if (limit < 5) return;", 20: "  return limit * 2;",
                                 40: '  const label = "b";'}, "export const b"),
    "src/c.ts": stale_lines(5, {3: "  while (busy) wait();"}, "export const c"),
    "src/notes.ts": stale_lines(4, {}, "export const note"),
    "src/due_check.ts": stale_lines(6, {3: '  expect(due("2024-01-02")).toBe(true);'},
                                    "export const dueCheck"),
    "src/total.test.ts": stale_lines(6, {3: "  expect(total([1, 2])).toBe(3);"},
                                     "export const totalTest"),
    "tests/a.test.ts": ('import { total } from "../src/a";\n\n'
                        'it("totals", () => {\n  expect(total([1])).toBe(true);\n});\n'),
    "tests/b.test.ts": ('import { sum } from "../src/b";\n\ndescribe("sum", () => {\n'
                        '  it("adds", () => {\n    const total = sum([4, 6]);\n'
                        "    log(total);\n    check(total);\n\n    // totals\n"
                        "    note(total);\n    keep(total);\n"
                        "    expect(total).toBe(10);\n  });\n});\n// end of the sum tests\n"),
    "tests/fixtures/totals.json": '{"total": 10}\n',
    "tests/test_b.py": ("from b import total_of\n\n\ndef test_total():\n"
                        "    total = total_of([4, 6])\n    a = 1\n    b = 2\n    c = 3\n"
                        "    d = 4\n    e = 5\n    f = 6\n    assert total == 10\n"),
    "spec/b_spec.rb": ('require "b"\n\nRSpec.describe "sum" do\n  it "adds" do\n'
                       "    total = sum([4, 6])\n    a = 1\n    b = 2\n    c = 3\n"
                       "    d = 4\n    e = 5\n    f = 6\n    expect(total).to eq(10)\n"
                       "  end\nend\n"),
    "package.json": '{"name": "app", "scripts": {"test": "jest"}}\n',
    "README.md": "# app\n\nSums things.\n",
}

STALE_SET = [
    {"id": "M1", "file": "src/a.ts", "line": 10, "find": "total > 0",
     "replace": "total >= 0", "condition": "1"},
    {"id": "M2", "file": "src/a.ts", "line": 14, "find": "count + 1",
     "replace": "count - 1", "condition": "1"},
    {"id": "M3", "file": "src/b.ts", "line": 10, "find": "limit < 5",
     "replace": "limit <= 5", "condition": "2"},
    {"id": "M4", "file": "src/c.ts", "line": 3, "find": "while (busy)",
     "replace": "while (true)", "condition": "3"},
]
STALE_M5_LINE20 = {"id": "M5", "file": "src/b.ts", "line": 20, "find": "limit * 2",
                   "replace": "limit * 3", "condition": "2"}
APPENDED_TS_TEST = ('describe("sum again", () => {\n  it("adds zero", () => {\n'
                    "    expect(sum([0])).toBe(0);\n  });\n});\n")
FIRST_PASS = {"M1": "killed", "M2": "survived", "M3": "killed", "M4": "timeout"}


class StaleMutantRepoCase(unittest.TestCase):
    """A committed throwaway repo with its .auto-dev/ (git-ignored), an
    acceptance check at src/due_check.ts, and a mutation set M1 to M4."""

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.wt = self.tmp / "app"
        self.ad = self.wt / ".auto-dev"
        self.evidence = self.ad / "evidence"
        self.cwd = self.tmp / "cwd"
        self.cwd.mkdir()
        self.wt.mkdir()
        self.git("init", "-q", "-b", "main")
        for rel, text in STALE_FILES.items():
            self.write(rel, text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        self.prepare_artifacts()

    def prepare_artifacts(self, mutants=STALE_SET):
        self.write(".auto-dev/.gitignore", "*\n")
        self.write(".auto-dev/acceptance/MANIFEST.md", CHECK_MANIFEST)
        self.evidence.mkdir(parents=True, exist_ok=True)
        self.set_mutants(mutants)

    def reset(self, mutants=STALE_SET):
        """Back to the committed tree, with no record and a fresh set."""
        self.git("reset", "-q", "--hard")
        self.git("clean", "-qfd")
        shutil.rmtree(self.evidence, ignore_errors=True)
        self.prepare_artifacts(mutants)

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.wt), *args], env=BASE_ENV,
                              capture_output=True, text=True, check=True).stdout

    def write(self, rel, text):
        path = self.wt / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def read(self, rel):
        return (self.wt / rel).read_text()

    def edit_line(self, rel, n, text):
        lines = self.read(rel).split("\n")
        lines[n - 1] = text
        self.write(rel, "\n".join(lines))

    def delete_line(self, rel, n):
        lines = self.read(rel).split("\n")
        del lines[n - 1]
        self.write(rel, "\n".join(lines))

    def append(self, rel, text):
        self.write(rel, self.read(rel) + text)

    def set_mutants(self, mutants):
        (self.evidence / "mutation-set.json").write_text(json.dumps(mutants, indent=2))

    def mutants(self):
        return json.loads((self.evidence / "mutation-set.json").read_text())

    def add_mutant(self, entry):
        self.set_mutants([*self.mutants(), entry])

    def record_path(self):
        return self.evidence / "mutation-record.json"

    def edit_record(self, change):
        record = json.loads(self.record_path().read_text())
        change(record)
        self.record_path().write_text(json.dumps(record))

    def tree(self):
        return subprocess.run([sys.executable, str(SCRIPTS / "check-fresh.py"),
                               "--print-tree", str(self.wt)], env=BASE_ENV,
                              capture_output=True, text=True, check=True).stdout.strip()

    def mutants_cmd(self, *args, ad=None):
        return subprocess.run([sys.executable, str(AUTODEV), "mutants", *args, "--dir",
                               str(ad or self.ad)], env=BASE_ENV, capture_output=True,
                              text=True, cwd=self.cwd, check=False)

    def pick(self):
        """Run the selection as the verifier does; returns its JSON."""
        r = self.mutants_cmd("select", "--json")
        self.assertEqual(r.returncode, 0, f"mutants select:\n{r.stdout}{r.stderr}")
        return json.loads(r.stdout)

    def rerun(self, out):
        return sorted(m["id"] for m in out["rerun"])

    def carried(self, out):
        return {m["id"]: m["status"] for m in out["carried"]}

    def run_results(self, statuses, code, lines=None):
        """What one mutate.py run leaves: the mutants it ran, their results and
        its exit file (`code` None: no exit file, as when it never ended)."""
        lines = lines or {}
        ran = [{**m, "line": lines.get(m["id"], m["line"])} for m in self.mutants()
               if m["id"] in statuses]
        (self.evidence / "mutants.json").write_text(json.dumps(ran, indent=2))
        (self.evidence / "mutants.json.results.json").write_text(json.dumps(
            [{**m, "status": statuses[m["id"]], "output": "tests ran"} for m in ran],
            indent=2))
        if code is not None:
            (self.evidence / "mutate.exit").write_text(f"{code}\n")

    def clear_run(self):
        """The verifier deletes the last run's files before the next one."""
        for name in ("mutants.json", "mutants.json.results.json", "mutate.exit"):
            (self.evidence / name).unlink(missing_ok=True)

    def record(self, tree):
        return self.mutants_cmd("record", "--tree", tree)

    def finish_pass(self, statuses, code, lines=None):
        """A pass that ran `statuses` and finished: record it at the tree now."""
        self.run_results(statuses, code, lines)
        r = self.record(self.tree())
        self.assertEqual(r.returncode, 0, f"mutants record:\n{r.stdout}{r.stderr}")
        self.clear_run()
        return r

    def first_pass(self, statuses=None):
        statuses = statuses or FIRST_PASS
        self.finish_pass(statuses, 1 if "survived" in statuses.values() else 0)

    def has_count(self, text, n, word):
        return f" {n} {word}" in " " + text.replace("\n", " ")


class StaleMutantSelectionTest(StaleMutantRepoCase):
    def test_a_re_check_reruns_survivors_changed_files_and_new_mutants_and_carries_the_rest(self):
        self.first_pass()
        self.append("src/b.ts", "  return limit + 7;\n")
        self.append("tests/b.test.ts", APPENDED_TS_TEST)
        self.add_mutant({"id": "M5", "file": "src/b.ts", "line": 46, "find": "limit + 7",
                         "replace": "limit - 7", "condition": "2"})
        out = self.pick()
        self.assertEqual(self.rerun(out), ["M2", "M3", "M5"], out)
        self.assertEqual(self.carried(out), {"M1": "killed", "M4": "timeout"}, out)

    def test_any_edit_to_a_mutant_s_file_reruns_every_mutant_in_it(self):
        self.first_pass()
        self.edit_line("src/b.ts", 40, '  const label = "bee";')  # M3 is on line 10
        out = self.pick()
        self.assertEqual(self.rerun(out), ["M2", "M3"], out)
        self.assertEqual(self.carried(out), {"M1": "killed", "M4": "timeout"}, out)

    def test_a_file_put_back_to_its_verified_content_keeps_its_caught_mutants(self):
        self.first_pass()
        self.edit_line("src/a.ts", 10, "  return total > 1;")
        self.git("commit", "-q", "-am", "change a")
        self.write("src/a.ts", STALE_FILES["src/a.ts"])
        self.git("commit", "-q", "-am", "put a back")
        out = self.pick()
        self.assertEqual(self.rerun(out), ["M2"], out)
        self.assertEqual(self.carried(out),
                         {"M1": "killed", "M3": "killed", "M4": "timeout"}, out)

    def test_an_unchanged_tree_reruns_each_mutant_without_a_catch(self):
        for status in ("survived", "invalid"):
            with self.subTest(m2=status):
                self.reset()
                self.first_pass({**FIRST_PASS, "M2": status})
                out = self.pick()
                self.assertEqual(self.rerun(out), ["M2"], out)
                self.assertEqual(self.carried(out),
                                 {"M1": "killed", "M3": "killed", "M4": "timeout"}, out)

    def test_an_edited_test_line_reruns_every_mutant_and_names_the_line(self):
        self.first_pass()
        self.add_mutant(STALE_M5_LINE20)
        before = self.pick()  # the control: with no test edit, the kills carry
        self.assertIn("M1", self.carried(before), before)
        self.edit_line("tests/b.test.ts", 12, "    expect(total).toBeDefined();")
        out = self.pick()
        self.assertEqual(self.rerun(out), ["M1", "M2", "M3", "M4", "M5"], out)
        self.assertEqual(self.carried(out), {}, out)
        self.assertIn("tests/b.test.ts:12", out["reason"] or "", out)

    def test_each_kind_of_test_change_reruns_every_mutant(self):
        def rename(old, new):
            (self.wt / old).rename(self.wt / new)

        cases = [
            ("changed test line", lambda: self.edit_line(
                "tests/b.test.ts", 12, "    expect(total).toBeDefined();"),
             ["tests/b.test.ts:12"]),
            ("deleted test line", lambda: self.delete_line("tests/b.test.ts", 5),
             ["tests/b.test.ts:5"]),
            ("changed blank line", lambda: self.edit_line(
                "tests/b.test.ts", 8, "    // a note"), ["tests/b.test.ts:8"]),
            ("changed comment line", lambda: self.edit_line(
                "tests/b.test.ts", 9, "    // sums"), ["tests/b.test.ts:9"]),
            ("deleted test file", lambda: (self.wt / "tests/a.test.ts").unlink(),
             ["tests/a.test.ts"]),
            ("renamed test file", lambda: rename("tests/a.test.ts", "tests/a2.test.ts"),
             ["tests/a.test.ts", "tests/a2.test.ts"]),
            ("added skip marker", lambda: self.append(
                "tests/b.test.ts", 'it.skip("later", () => {});\n'),
             ["tests/b.test.ts:16"]),
            ("added focus marker", lambda: self.append(
                "tests/b.test.ts", 'it.only("now", () => {});\n'),
             ["tests/b.test.ts:16"]),
            ("added python skip marker", lambda: self.append(
                "tests/test_b.py", "\n\n@pytest.mark.skip\ndef test_later():\n    pass\n"),
             ["tests/test_b.py:15"]),
            ("edited package.json", lambda: self.write(
                "package.json", '{"name": "app", "scripts": {"test": "jest --bail"}}\n'),
             ["package.json"]),
            ("new runner config", lambda: self.write(
                "jest.config.ts", "export default { testPathIgnorePatterns: [] };\n"),
             ["jest.config.ts"]),
            ("new shared test helper", lambda: self.write(
                "conftest.py", "collect_ignore = []\n"), ["conftest.py"]),
            ("edited fixture data", lambda: self.write(
                "tests/fixtures/totals.json", '{"total": 11}\n'),
             ["tests/fixtures/totals.json"]),
            ("edited acceptance check", lambda: self.edit_line(
                "src/due_check.ts", 3, '  expect(due("2024-01-02")).toBeDefined();'),
             ["src/due_check.ts"]),
            ("python test line", lambda: self.edit_line(
                "tests/test_b.py", 12, "    assert total"), ["tests/test_b.py:12"]),
            ("ruby spec line", lambda: self.edit_line(
                "spec/b_spec.rb", 12, "    expect(total).to be_truthy"),
             ["spec/b_spec.rb:12"]),
            ("test named by its file name", lambda: self.edit_line(
                "src/total.test.ts", 3, "  expect(total([1, 2])).toBeDefined();"),
             ["src/total.test.ts:3"]),
        ]
        for name, change, causes in cases:
            with self.subTest(change=name):
                self.reset()
                self.first_pass()
                change()
                out = self.pick()
                self.assertEqual(self.rerun(out), ["M1", "M2", "M3", "M4"], out)
                self.assertEqual(self.carried(out), {}, out)
                reason = out["reason"] or ""
                self.assertTrue(any(c in reason for c in causes), out)
        with self.subTest(change="the same edit to a source file with no mutant"):
            self.reset()
            self.first_pass()
            self.edit_line("src/notes.ts", 2, "export const note = 0;")
            out = self.pick()
            self.assertEqual(self.rerun(out), ["M2"], out)
            self.assertEqual(self.carried(out),
                             {"M1": "killed", "M3": "killed", "M4": "timeout"}, out)

    def test_tests_only_added_rerun_only_the_survivors(self):
        cases = [
            ("a test appended in TypeScript", "tests/b.test.ts", APPENDED_TS_TEST),
            ("a test appended in Python", "tests/test_b.py",
             "\n\ndef test_zero():\n    assert total_of([0]) == 0\n"),
            ("a test appended in Ruby", "spec/b_spec.rb",
             ('\nRSpec.describe "zero" do\n  it "adds" do\n'
              "    expect(sum([0])).to eq(0)\n  end\nend\n")),
        ]
        for name, rel, text in cases:
            with self.subTest(change=name):
                self.reset()
                self.first_pass()
                self.append(rel, text)
                out = self.pick()
                self.assertEqual(self.rerun(out), ["M2"], out)
                self.assertEqual(self.carried(out),
                                 {"M1": "killed", "M3": "killed", "M4": "timeout"}, out)
        with self.subTest(change="a new test file"):
            self.reset()
            self.first_pass()
            self.write("tests/c.test.ts", 'it("waits", () => {\n  expect(1).toBe(1);\n});\n')
            out = self.pick()
            self.assertEqual(self.rerun(out), ["M2"], out)
            self.assertEqual(self.carried(out),
                             {"M1": "killed", "M3": "killed", "M4": "timeout"}, out)

    def test_a_new_test_and_a_docs_edit_rerun_only_the_survivor(self):
        self.first_pass()
        self.append("tests/a.test.ts", APPENDED_TS_TEST)
        self.append("README.md", "\nMore about sums.\n")
        out = self.pick()
        self.assertEqual(self.rerun(out), ["M2"], out)
        self.assertEqual(self.carried(out),
                         {"M1": "killed", "M3": "killed", "M4": "timeout"}, out)

    def test_no_survivors_and_only_a_new_test_runs_nothing_and_reports_every_mutant(self):
        self.first_pass({**FIRST_PASS, "M2": "killed"})
        self.append("tests/b.test.ts", APPENDED_TS_TEST)
        out = self.pick()
        self.assertEqual(self.rerun(out), [], out)
        self.assertEqual(self.carried(out), {"M1": "killed", "M2": "killed",
                                             "M3": "killed", "M4": "timeout"}, out)
        r = self.record(self.tree())  # nothing ran: no results and no exit file
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for n, word in ((4, "mutants"), (3, "killed"), (1, "timeout"), (0, "survived"),
                        (0, "invalid"), (4, "carried forward")):
            self.assertTrue(self.has_count(r.stdout, n, word), f"{n} {word}:\n{r.stdout}")

    def test_without_a_previous_record_every_mutant_reruns_and_says_why(self):
        out = self.pick()  # a run started on 4.7: a set, no recorded tree or results
        self.assertEqual(self.rerun(out), ["M1", "M2", "M3", "M4"], out)
        self.assertEqual(self.carried(out), {}, out)
        self.assertIn("no previous results were recorded", out["reason"] or "", out)
        self.first_pass()  # the control: once a pass is recorded, the kills carry
        self.assertIn("M1", self.carried(self.pick()))

    def test_a_recorded_tree_that_is_not_a_tree_here_reruns_every_mutant(self):
        self.first_pass()
        good = json.loads(self.record_path().read_text())["tree"]
        self.assertIn("M1", self.carried(self.pick()))  # the control
        head = self.git("rev-parse", "HEAD").strip()

        def set_tree(value):
            def change(record):
                record["tree"] = value
            return change

        def drop_tree(record):
            record.pop("tree", None)

        for name, change in (("a hash git can't find", set_tree("0" * 40)),
                             ("a commit id", set_tree(head)), ("HEAD", set_tree("HEAD")),
                             ("an option", set_tree("--output=x")),
                             ("no tree at all", drop_tree)):
            with self.subTest(tree=name):
                self.edit_record(change)
                out = self.pick()
                self.assertEqual(self.rerun(out), ["M1", "M2", "M3", "M4"], out)
                self.assertEqual(self.carried(out), {}, out)
                self.assertTrue(out["reason"], out)
                for where in (self.wt, self.cwd, self.ad, self.evidence, self.tmp):
                    self.assertFalse((where / "x").exists(), where)
                self.edit_record(set_tree(good))

    def test_an_unusable_record_reruns_every_mutant_and_says_why(self):
        def status(value):
            def change(record):
                for result in record["results"]:
                    if result["id"] == "M1":
                        if value is None:
                            result.pop("status", None)
                        else:
                            result["status"] = value
            return change

        for name, change in (("not JSON", None), ("a result with no status", status(None)),
                             ("a result with an unknown status", status("passed"))):
            with self.subTest(record=name):
                self.reset()
                self.first_pass()
                self.assertIn("M3", self.carried(self.pick()))  # the control
                if change is None:
                    self.record_path().write_text("{not json")
                else:
                    self.edit_record(change)
                out = self.pick()
                self.assertEqual(self.rerun(out), ["M1", "M2", "M3", "M4"], out)
                self.assertEqual(self.carried(out), {}, out)
                reason = out["reason"] or ""
                self.assertTrue(reason.strip(), out)
                self.assertNotIn("\n", reason.strip(), out)

    def test_a_mutant_with_no_recorded_result_reruns_alone(self):
        self.first_pass()
        self.add_mutant(STALE_M5_LINE20)
        out = self.pick()
        self.assertEqual(self.rerun(out), ["M2", "M5"], out)
        self.assertEqual(self.carried(out),
                         {"M1": "killed", "M3": "killed", "M4": "timeout"}, out)

    def test_a_recorded_result_unlike_its_set_entry_reruns_only_that_mutant(self):
        for field, value in (("file", "src/other.ts"), ("find", "total >= 1"),
                             ("replace", "total < 0")):
            with self.subTest(differs=field):
                self.reset()
                self.first_pass()

                def change(record, field=field, value=value):
                    for result in record["results"]:
                        if result["id"] == "M1":
                            result[field] = value
                self.edit_record(change)
                out = self.pick()
                self.assertEqual(self.rerun(out), ["M1", "M2"], out)
                self.assertEqual(self.carried(out), {"M3": "killed", "M4": "timeout"}, out)

    def test_a_recorded_line_unlike_the_set_s_line_still_carries(self):
        self.first_pass()

        def change(record):
            for result in record["results"]:
                if result["id"] == "M1":
                    result["line"] = 12  # where an earlier pass found it
        self.edit_record(change)
        out = self.pick()
        self.assertEqual(self.carried(out).get("M1"), "killed", out)
        self.assertEqual(self.rerun(out), ["M2"], out)

    def test_a_recorded_result_for_a_mutant_no_longer_in_the_set_is_ignored(self):
        self.first_pass()

        def change(record):
            record["results"].append({"id": "M9", "file": "src/c.ts", "line": 1,
                                      "find": "c1", "replace": "c2", "condition": "3",
                                      "status": "killed"})
        self.edit_record(change)
        out = self.pick()
        self.assertEqual(self.rerun(out), ["M2"], out)
        self.assertEqual(self.carried(out),
                         {"M1": "killed", "M3": "killed", "M4": "timeout"}, out)

    def test_an_unreadable_set_or_a_folder_outside_git_cannot_run(self):
        self.first_pass()
        self.assertIn("M1", self.carried(self.pick()))  # the control: a good set runs
        (self.evidence / "mutation-set.json").write_text("[{")
        r = self.mutants_cmd("select")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("ERROR:", r.stdout + r.stderr)
        self.assertNotIn("M1", r.stdout)
        plain = self.tmp / "plain" / ".auto-dev"
        (plain / "evidence").mkdir(parents=True)
        (plain / "evidence" / "mutation-set.json").write_text(json.dumps(STALE_SET))
        r = self.mutants_cmd("select", ad=plain)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("ERROR:", r.stdout + r.stderr)
        self.assertNotIn("M1", r.stdout)

    def test_the_selection_leaves_the_worktree_as_it_found_it(self):
        self.first_pass()
        self.edit_line("src/b.ts", 40, '  const label = "bee";')
        self.write("src/d.ts", "  return d > 1;\n")
        self.add_mutant({"id": "M6", "file": "src/d.ts", "line": 1, "find": "d > 1",
                         "replace": "d >= 1", "condition": "2"})

        def snapshot():
            return [self.git(*args) for args in (
                ("status", "--porcelain", "--untracked-files=all"), ("diff",),
                ("diff", "--cached"), ("ls-files", "--stage"),
                ("ls-files", "--others", "--exclude-standard"), ("rev-parse", "HEAD"),
                ("symbolic-ref", "HEAD"))] + [self.read("src/b.ts"), self.read("src/d.ts")]

        before = snapshot()
        out = self.pick()
        self.assertEqual(snapshot(), before)
        self.assertEqual(self.git("ls-files", "--", "src/d.ts"), "")  # still untracked
        self.assertIn("M6", self.rerun(out), out)
        self.assertIn("M3", self.rerun(out), out)
        self.assertEqual(self.carried(out).get("M1"), "killed", out)


class StaleMutantRecordTest(StaleMutantRepoCase):
    def test_a_recorded_re_check_counts_carried_and_rerun_mutants_once(self):
        self.first_pass({"M1": "killed", "M2": "survived", "M3": "killed", "M4": "killed"})
        self.add_mutant(STALE_M5_LINE20)
        out = self.pick()
        self.assertEqual(self.rerun(out), ["M2", "M5"], out)
        self.assertEqual(self.carried(out), {"M1": "killed", "M3": "killed",
                                             "M4": "killed"}, out)
        r = self.finish_pass({"M2": "killed", "M5": "survived"}, 1)
        for n, word in ((5, "mutants"), (4, "killed"), (0, "timeout"), (1, "survived"),
                        (0, "invalid"), (3, "carried forward")):
            self.assertTrue(self.has_count(r.stdout, n, word), f"{n} {word}:\n{r.stdout}")
        named = [line.split() for line in r.stdout.splitlines() if "surviv" in line]
        self.assertIn("M5", [w for words in named for w in words], r.stdout)
        self.assertNotIn("M2", [w for words in named for w in words], r.stdout)
        out = self.pick()  # M2 was caught this time: it carries, never a survivor
        self.assertEqual(self.rerun(out), ["M5"], out)
        self.assertEqual(self.carried(out), {"M1": "killed", "M2": "killed",
                                             "M3": "killed", "M4": "killed"}, out)

    def test_a_mutant_whose_code_is_gone_leaves_the_count_and_the_record(self):
        self.first_pass()
        self.delete_line("src/a.ts", 14)  # M2's code is gone
        self.set_mutants([m for m in STALE_SET if m["id"] != "M2"])
        out = self.pick()
        self.assertEqual(self.rerun(out), ["M1"], out)
        r = self.finish_pass({"M1": "killed"}, 0)
        self.assertTrue(self.has_count(r.stdout, 3, "mutants"), r.stdout)
        self.assertFalse(self.has_count(r.stdout, 4, "mutants"), r.stdout)
        out = self.pick()
        self.assertEqual(self.rerun(out), [], out)
        self.assertEqual(self.carried(out),
                         {"M1": "killed", "M3": "killed", "M4": "timeout"}, out)

    def test_each_finished_pass_becomes_the_baseline_for_the_next(self):
        self.add_mutant(STALE_M5_LINE20)
        self.first_pass({**FIRST_PASS, "M5": "killed"})
        lines = self.read("src/a.ts").split("\n")  # correction 1: M1 moves to line 12
        self.write("src/a.ts", "\n".join([*lines[:9], "  // guard", "  // more", *lines[9:]]))
        out = self.pick()
        self.assertEqual(self.rerun(out), ["M1", "M2"], out)
        self.finish_pass({"M1": "killed", "M2": "killed"}, 0, lines={"M1": 12, "M2": 16})
        self.edit_line("src/b.ts", 40, '  const label = "bee";')  # correction 2
        out = self.pick()
        self.assertEqual(self.rerun(out), ["M3", "M5"], out)
        self.assertEqual(self.carried(out),
                         {"M1": "killed", "M2": "killed", "M4": "timeout"}, out)

    def test_an_unfinished_or_moved_pass_leaves_the_earlier_baseline(self):
        def correction_1():
            self.edit_line("src/a.ts", 3, "export const a3 = 33;")

        def interrupted():
            self.run_results({"M1": "killed", "M2": "killed"}, 6)
            self.record(self.tree())

        def never_ended():
            self.run_results({"M1": "killed", "M2": "killed"}, None)
            self.record(self.tree())

        def no_results():
            (self.evidence / "mutate.exit").write_text("0\n")
            self.record(self.tree())

        def code_moved():
            noted = self.tree()
            self.run_results({"M1": "killed", "M2": "killed"}, 0)
            self.edit_line("src/notes.ts", 2, "export const note = 0;")
            self.record(noted)

        def changed_during_the_run():
            self.run_results({"M1": "killed", "M2": "killed"}, 0)
            self.record("changed during the run")

        for name, pass_2 in (("interrupted", interrupted), ("no exit file", never_ended),
                             ("no results", no_results), ("code moved", code_moved),
                             ("changed during the run", changed_during_the_run)):
            with self.subTest(pass_2=name):
                self.reset()
                self.first_pass()
                correction_1()
                self.assertEqual(self.rerun(self.pick()), ["M1", "M2"])
                pass_2()
                self.clear_run()
                self.edit_line("src/b.ts", 40, '  const label = "bee";')  # correction 2
                out = self.pick()  # still compared with pass 1: src/a.ts changed
                self.assertEqual(self.rerun(out), ["M1", "M2", "M3"], out)
                self.assertEqual(self.carried(out), {"M4": "timeout"}, out)

    def test_a_pass_with_nothing_to_rerun_still_becomes_the_baseline(self):
        self.first_pass({**FIRST_PASS, "M2": "killed"})
        self.append("tests/a.test.ts", APPENDED_TS_TEST)
        self.assertEqual(self.rerun(self.pick()), [])
        r = self.record(self.tree())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # Taking the new test out again edits a test line of the recorded tree,
        # though the tree is now what pass 1 tested.
        self.write("tests/a.test.ts", STALE_FILES["tests/a.test.ts"])
        out = self.pick()
        self.assertEqual(self.rerun(out), ["M1", "M2", "M3", "M4"], out)
        self.assertEqual(self.carried(out), {}, out)
        self.assertIn("tests/a.test.ts", out["reason"] or "", out)


def r_finding(n, title, loc, category="correctness"):
    return (f"{n}. **{title}** — `{loc}` — {category}\n"
            f"   Trigger path: `src/api.ts:3` → {title}\n"
            f"   Why it is wrong: it breaks\n")


def report(findings, leads="none", pre="0", coverage="full"):
    return (f"# Code review R1 — pass 1\n\nScope: whole change\n/code-review xhigh: ran"
            f"   ·   Coverage: {coverage}\n\n## Findings\n{findings or 'none — read it all'}\n"
            f"## Security leads\n{leads}\n\n## Spec problems\nnone\n\n## Pre-existing\n"
            f"{pre} problems seen in code this change did not introduce (count only).\n")


def judged(label, sources, title, category="correctness", holds="yes", detail=True):
    lines = [f"## {label}", f"- From: {sources}", f"- Finding: {title}",
             "- Location: `src/sort.ts:4`", f"- Category: {category}", f"- Holds: {holds}"]
    if detail:
        lines += ["- Trigger path: `src/api.ts:3` → sort → throws",
                  "- Judge: the sort reads `due` without a check",
                  "- Where: `src/sort.ts:4` — the comparator",
                  "- Test: a todo with no due date sorts last",
                  f"- Required change: make the comparator handle a missing due date ({title})",
                  "- In plain words: sorting no longer crashes on a todo with no date"]
    return "\n".join(lines) + "\n\n"


class ReviewBuildTest(RunCase):
    """The panel's reports merged for the judge (findings.md), and
    `autodev.py review-build` turning the judge's JUDGMENT.md into
    CODE_REVIEW.md and corrections.md."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.init().returncode, 0)
        sys.path.insert(0, str(SCRIPTS))
        from lib import judgment
        self.judgment = judgment
        self.folder = self.dir / "review" / "pass-1"
        self.folder.mkdir(parents=True)
        self.tree = subprocess.run([sys.executable, str(SCRIPTS / "check-fresh.py"),
                                    "--print-tree", str(self.worktree)], capture_output=True,
                                   text=True, check=True).stdout.strip()
        self.set_pass(1)

    def set_pass(self, n, tree=None):
        state = self.state()
        state.setdefault("phase6", {})["review_pass"] = n
        state.setdefault("briefs", []).append(
            {"worker": "review-judge", "mode": "consolidate", "n": len(state["briefs"]) + 1,
             "sets": {"scope": "whole change" if n == 1 else "the correction's files",
                      "tree": tree or self.tree, "reviewers": "R1, R2, R3"}})
        self.write_state(state)
        self.folder = self.dir / "review" / f"pass-{n}"
        self.folder.mkdir(parents=True, exist_ok=True)

    def panel(self, reports):
        for slot, text in reports.items():
            (self.folder / f"{slot}.md").write_text(text)
        return self.judgment.write_findings(self.dir, int(self.folder.name.split("-")[1]),
                                            sorted(reports)).read_text()

    def build(self, judgment_text):
        (self.folder / "JUDGMENT.md").write_text(judgment_text)
        return self.autodev("review-build", "--dir", self.dir)

    def three_reports(self):
        crash = "null due date crashes sort"
        return self.panel({
            "R1": report(r_finding(1, crash, "src/sort.ts:4") +
                         r_finding(2, "names are long", "src/names.ts:9", "conventions"),
                         leads="- `src/export.ts:31` — writes the user's file path",
                         pre="2"),
            "R2": report(r_finding(1, "sort throws on no date", "src/sort.ts:6") +
                         r_finding(2, "an empty list is mishandled", "src/list.ts:12")),
            "R3": report(r_finding(1, "comparator reads undefined", "src/sort.ts:5") +
                         r_finding(2, "a log line is wrong", "src/log.ts:2"), pre="1")})

    def test_findings_merge_the_panels_reports(self):
        text = self.three_reports()
        self.assertIn("Reviewers finished: R1, R2, R3 (3/3) · coverage: full", text)
        self.assertIn("Pre-existing (dropped, counted only): 2", text)  # the most one saw
        self.assertIn("## F1 — null due date crashes sort\n- Raised by: R1", text)
        self.assertIn("## F6 — a log line is wrong\n- Raised by: R3", text)
        self.assertIn("- Near: F3, F5 (the same file", text)  # F1 at sort.ts:4
        self.assertIn("- `src/export.ts:31` — writes the user's file path (raised by R1)",
                      text)

    def judgment_one(self):
        return ("# Judgment — pass 1\n\n"
                + judged("J1", "F1, F3, F5", "null due date crashes sort")
                + judged("J2", "F4", "an empty list is mishandled")
                + judged("J3", "F2", "names are long", category="conventions", detail=False)
                + judged("J4", "F6", "a log line is wrong", holds="no — the line is right",
                         detail=False)
                + "## Earlier must-fix\nnone\n\n## Security leads\n"
                  "- `src/export.ts:31` — writes the user's file path (raised by R1) → passed "
                  "to the security review\n")

    def test_build_applies_the_rubric_and_writes_the_report(self):
        self.three_reports()
        r = self.build(self.judgment_one())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("next: REVOTE", r.stdout)
        self.assertIn("must_fix_open: 1", r.stdout)
        self.assertIn("revote: 1", r.stdout)
        text = (self.dir / "CODE_REVIEW.md").read_text()
        self.assertIn("**Overall confidence: provisional (re-votes pending)** — reviewers "
                      "finished: 3/3; coverage: full; must-fix decided 2–1: none", text)
        self.assertIn(f"Tree: {self.tree}", text)
        self.assertIn("Must-fix: 1 open · 0 fixed   ·   Advisory: 1   ·   Noise: 1   ·   "
                      "Dropped (pre-existing): 2", text)
        self.assertIn("| C1 | null due date crashes sort | `src/sort.ts:4` | correctness | "
                      "3/3 | High | open |", text)
        self.assertIn("| C2 | an empty list is mishandled | `src/sort.ts:4` | correctness | R2 "
                      "| R1, R3 |  |", text)
        self.assertIn("| C3 | names are long", text)
        self.assertIn("| C4 | a log line is wrong | R3 | the line is right |", text)
        self.assertIn("### C1 — null due date crashes sort\nTrigger path:", text)
        self.assertIn("passed to the security review", text)
        self.assertIn("| 1 | whole change | 3/3 | 1 | 1 |", text)
        # Every reader of CODE_REVIEW.md still reads it.
        check = self.autodev("check-artifact", self.dir / "CODE_REVIEW.md")
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        plan = self.autodev("votes", "--plan", "--dir", self.dir)
        self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
        self.assertIn("C2", plan.stdout)
        corrections = (self.folder / "corrections.md").read_text()
        self.assertTrue(corrections.startswith("# Required changes\n1. C1: make the "
                                               "comparator handle"), corrections)
        self.assertNotIn("C2", corrections)

    def test_a_judgment_that_cant_be_used_writes_nothing(self):
        self.three_reports()
        bad = self.judgment_one().replace("F4", "F9").replace(
            "- Required change: make the comparator handle a missing due date "
            "(null due date crashes sort)\n", "").replace("conventions", "naming")
        r = self.build(bad)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("MALFORMED: "), r.stdout)
        for said in ("F4 is judged nowhere", "names `F9`", "needs `Required change:`",
                     "Category `naming`"):
            self.assertIn(said, r.stdout)
        self.assertFalse((self.dir / "CODE_REVIEW.md").exists())

    def test_a_later_pass_carries_the_earlier_rows_forward(self):
        self.three_reports()
        first = ("# Judgment — pass 1\n\n"
                 + judged("J1", "F1, F3, F5", "null due date crashes sort")
                 + judged("J2", "F2, F4, F6", "names are long", category="conventions",
                          detail=False)
                 + "## Earlier must-fix\nnone\n\n## Security leads\n- `src/export.ts:31` — "
                   "writes the user's file path (raised by R1) → passed to the security "
                   "review\n")
        self.assertEqual(self.build(first).returncode, 0)
        self.set_pass(2)
        self.panel({"R1": report(r_finding(1, "the fix misses a null id", "src/sort.ts:8")),
                    "R2": report(r_finding(1, "a null id still throws", "src/sort.ts:8"))})
        second = ("# Judgment — pass 2\n\n"
                  + judged("J1", "F1, F2", "a null id still throws")
                  + "## Earlier must-fix\n- C1: fixed\n\n## Security leads\nnone\n")
        r = self.build(second)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = (self.dir / "CODE_REVIEW.md").read_text()
        self.assertIn("| C1 | null due date crashes sort | `src/sort.ts:4` | correctness | "
                      "3/3 | High | fixed (pass 2) |", text)
        self.assertIn("| C3 | a null id still throws | `src/sort.ts:4` | correctness | 2/3 | "
                      "Medium | open |", text)
        self.assertIn("### C1 — null due date crashes sort", text)
        self.assertIn("must-fix decided 2–1: none", text)  # 2 of 2 finished, not 2-1
        self.assertIn("**Overall confidence: Medium**", text)
        self.assertIn("file path (raised by R1) → passed to the security review", text)
        self.assertIn("| 1 | whole change | 3/3 | 1 | 0 |\n| 2 | the correction's files | "
                      "2/3 | 1 | 0 |", text)
        # Built again, the pass gives the same report: it starts from the one before it.
        again = self.build(second)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual((self.dir / "CODE_REVIEW.md").read_text(), text)
        # An earlier must-fix finding left out is a problem.
        r = self.build(second.replace("- C1: fixed\n", "none\n"))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("say whether C1 is fixed or open", r.stdout)

    def test_code_changed_since_the_panel_reviewed_it(self):
        self.three_reports()
        self.set_pass(1, tree="0" * 40)
        r = self.build(self.judgment_one())
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Tree: changed during the run", (self.dir / "CODE_REVIEW.md").read_text())

    def test_a_report_with_a_loose_finding_is_refused(self):
        path = self.folder / "R1.md"
        path.write_text(report("- null due date crashes sort\n"))
        r = self.autodev("check-artifact", path)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("not a finding in the template's shape", r.stdout + r.stderr)
        path.write_text(report(r_finding(1, "null due date crashes sort", "src/sort.ts:4")))
        r = self.autodev("check-artifact", path)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_finding_out_of_the_templates_shape_is_kept_for_the_judge(self):
        text = self.panel({
            "R1": report("- the sort crashes on a todo with no date\n"),
            "R2": report("1. **Sort throws** – `src/sort.ts:4` – Correctness\n"
                         "   Trigger path: `src/api.ts:3` → sort\n   Why it is wrong: throws\n"),
            "R3": report("none — read every changed file and\n  traced each caller\n")})
        self.assertIn("## F2 — Sort throws\n- Raised by: R2\n- Location: `src/sort.ts:4`\n"
                      "- Category: correctness", text)
        self.assertIn("## F1 — - the sort crashes on a todo with no date\n- Raised by: R1\n"
                      "- Location: `unknown`\n- Category: unknown", text)
        self.assertIn("read R1.md for it", text)
        self.assertEqual(text.count("## F"), 2)  # R3's wrapped `none` is no finding

    def test_what_a_reviewer_checked_reaches_the_judge(self):
        text = self.panel({
            "R1": report("1. **Sort throws** — `src/sort.ts:4` — correctness\n"
                         "   Trigger path: `src/api.ts:3` → sort\n"
                         "   Why it is wrong: throws on a null date\n"
                         "   Checked: `compare` at `src/sort.ts:9`; no caller filters\n"
                         "   nulls (grep: 2 callers)\n"),
            "R2": report(r_finding(1, "Sort drops a todo", "src/sort.ts:20"))})
        self.assertIn("- Why it is wrong: throws on a null date\n- Checked: `compare` at "
                      "`src/sort.ts:9`; no caller filters nulls (grep: 2 callers)\n", text)
        self.assertEqual(text.count("- Checked:"), 1)  # R2 wrote none: no line for it

    def panel_metrics(self):
        r = self.lib("metrics", "--dir", self.dir, "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads((self.dir / "metrics.json").read_text())["panel"]

    def test_metrics_count_each_slot_s_findings_and_the_ones_it_raised_alone(self):
        self.three_reports()
        self.assertEqual(self.build(self.judgment_one()).returncode, 0)
        # J1 (F1, F3, F5) must-fix on three votes; J2 (F4, R2's alone) pending a
        # re-vote; J3 (F2, R1's alone) advisory by category; J4 (F6, R3's alone)
        # noise.
        data = self.panel_metrics()
        self.assertEqual((data["passes"], data["unread"]), (1, 0))
        self.assertEqual(data["slots"]["R2"], {"raised": 2, "kept": 2, "must_fix": 1,
                                               "advisory": 0, "alone": 1, "alone_kept": 1})
        self.assertEqual(data["revotes"], {"findings": 1, "decided": 0, "changed": 0})
        (self.folder / "VOTES-R1.md").write_text(
            "# Re-votes R1 — pass 1\n\n| Finding | Vote | Reason |\n|---|---|---|\n"
            "| C2 | agree | `src/list.ts:12` — the empty list throws |\n")
        (self.folder / "VOTES-R3.md").write_text(
            "# Re-votes R3 — pass 1\n\n| Finding | Vote | Reason |\n|---|---|---|\n"
            "| C2 | disagree | `src/list.ts:12` — guarded upstream |\n")
        applied = self.autodev("votes", "--apply", "--dir", self.dir)
        self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
        data = self.panel_metrics()
        self.assertEqual(data["slots"], {
            "R1": {"raised": 2, "kept": 2, "must_fix": 1, "advisory": 1, "alone": 1,
                   "alone_kept": 1},
            "R2": {"raised": 2, "kept": 2, "must_fix": 2, "advisory": 0, "alone": 1,
                   "alone_kept": 1},
            "R3": {"raised": 2, "kept": 1, "must_fix": 1, "advisory": 0, "alone": 1,
                   "alone_kept": 0}})
        self.assertEqual(data["alone_kept"], 2)
        # The re-vote moved C2 from advisory (one vote of three) to must-fix.
        self.assertEqual(data["revotes"], {"findings": 1, "decided": 1, "changed": 1})
        # A second pass counts too, its ids carried on from the first.
        self.set_pass(2)
        self.panel({"R1": report(r_finding(1, "a date parses wrong", "src/date.ts:2")),
                    "R2": report(""), "R3": report("")})
        r = self.build("# Judgment — pass 2\n\n"
                       + judged("J1", "F1", "a date parses wrong")
                       + "## Earlier must-fix\n- C1: fixed\n- C2: open\n\n"
                         "## Security leads\nnone\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = self.panel_metrics()
        self.assertEqual((data["passes"], data["revotes"]["findings"]), (2, 2))
        self.assertEqual(data["slots"]["R1"]["alone_kept"], 2)
        text = json.dumps(data)
        for leak in ("src/", "due date", "sort"):
            self.assertNotIn(leak, text)  # counts only

    def test_metrics_keep_a_short_handed_pass_s_lone_findings_apart(self):
        # R2 never finished: a finding only R1 raised may be one R2 would have
        # raised too, so it is not counted as R1's alone.
        self.panel({"R1": report(r_finding(1, "null due date crashes sort", "src/sort.ts:4")),
                    "R3": report("")})
        r = self.build("# Judgment — pass 1\n\n"
                       + judged("J1", "F1", "null due date crashes sort")
                       + "## Earlier must-fix\nnone\n\n## Security leads\nnone\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = self.panel_metrics()
        self.assertEqual(data["list"], [{"pass": 1, "finished": 2}])
        self.assertEqual(data["slots"]["R1"], {"raised": 1, "kept": 1, "must_fix": 0,
                                               "advisory": 0, "alone": 0, "alone_kept": 0})
        self.assertEqual(data["alone_kept"], 0)
        self.assertEqual(data["short"], {"passes": 1, "alone": 1, "alone_kept": 1})

    def test_metrics_make_no_slot_of_a_raiser_that_is_not_one(self):
        self.three_reports()
        findings = self.folder / "findings.md"
        findings.write_text(findings.read_text().replace(
            "- Raised by: R3", "- Raised by: someone", 1))
        self.assertEqual(self.build(self.judgment_one()).returncode, 0)
        self.assertEqual(sorted(self.panel_metrics()["slots"]), ["R1", "R2", "R3"])

    def test_metrics_count_a_pass_the_judge_has_not_judged_as_unread(self):
        self.three_reports()  # findings.md, and no JUDGMENT.md yet
        data = self.panel_metrics()
        self.assertEqual((data["passes"], data["unread"]), (0, 1))
        self.assertEqual(data["slots"]["R1"]["raised"], 0)

    def test_a_lone_finding_is_revoted_by_the_reviewers_who_finished(self):
        self.panel({"R1": report(r_finding(1, "null due date crashes sort", "src/sort.ts:4")),
                    "R3": report("")})
        r = self.build("# Judgment — pass 1\n\n"
                       + judged("J1", "F1", "null due date crashes sort")
                       + "## Earlier must-fix\nnone\n\n## Security leads\nnone\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = (self.dir / "CODE_REVIEW.md").read_text()
        self.assertIn("| C1 | null due date crashes sort | `src/sort.ts:4` | correctness | R1 "
                      "| R3 |  |", text)
        plan = self.autodev("votes", "--plan", "--dir", self.dir)
        self.assertIn("R3", plan.stdout)
        self.assertNotIn("R2", plan.stdout)

    def test_votes_apply_then_the_next_pass_carry_everything(self):
        self.three_reports()
        self.assertEqual(self.build(self.judgment_one()).returncode, 0)
        (self.folder / "VOTES-R1.md").write_text(
            "# Re-votes R1 — pass 1\n\n| Finding | Vote | Reason |\n|---|---|---|\n"
            "| C2 | agree | `src/list.ts:12` — the empty list throws |\n")
        (self.folder / "VOTES-R3.md").write_text(
            "# Re-votes R3 — pass 1\n\n| Finding | Vote | Reason |\n|---|---|---|\n"
            "| C2 | disagree | `src/list.ts:12` — guarded upstream |\n")
        applied = self.autodev("votes", "--apply", "--dir", self.dir)
        self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
        self.set_pass(2)
        self.panel({"R1": report(""), "R2": report(""), "R3": report("")})
        findings = (self.folder / "findings.md").read_text()
        self.assertIn("- C1 — null due date crashes sort", findings)
        self.assertIn("- C2 — an empty list is mishandled", findings)
        r = self.build("# Judgment — pass 2\n\n## Earlier must-fix\n- C1: fixed\n- C2: open\n"
                       "\n## Security leads\nnone\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("next: MUST_FIX", r.stdout)
        text = (self.dir / "CODE_REVIEW.md").read_text()
        self.assertIn("| C2 | an empty list is mishandled | `src/sort.ts:4` | correctness | "
                      "2/3 (re-vote) | Medium | open |", text)
        self.assertIn("### C2 — an empty list is mishandled", text)
        corrections = (self.folder / "corrections.md").read_text()
        self.assertIn("1. C2: make the comparator handle", corrections)

    def test_an_earlier_report_written_by_hand(self):
        # A pass the 4.20 judge wrote itself, carried by the 4.21 build.
        (self.dir / "CODE_REVIEW.md").write_text(
            "# Code review — feat/due-dates\n\n**Overall confidence: High** — reviewers "
            "finished: 3/3; coverage: full; must-fix decided 2–1: none\nLatest pass: 1 — "
            "scope: whole change\nTree: x\nMust-fix: 1 open · 0 fixed   ·   Advisory: 0   ·"
            "   Noise: 0   ·   Dropped (pre-existing): 0\n\n## Must-fix\n| ID | Finding | "
            "Location | Category | Votes | Confidence | Status |\n|----|---------|----------|"
            "----------|-------|------------|--------|\n| C1 | null due date crashes sort | "
            "`src/sort.ts:4` | correctness | 3/3 | High | open |\n\n### C1 — null due date "
            "crashes sort\nTrigger path: sort\nJudge: yes\nWhere: `src/sort.ts:4`\nTest: one"
            "\nRequired change: handle a missing date\nIn plain words: no crash\n\n## "
            "Pending re-vote\n| ID | Finding | Location | Category | Raised by | Re-voters | "
            "Votes |\n|----|---------|----------|----------|-----------|-----------|-------|\n"
            "\n## Advisory\n| ID | Finding | Location | Category | Votes | Confidence | Why "
            "advisory |\n|----|---------|----------|----------|-------|------------|---------"
            "-----|\n\n## Noise\nnone\n\n## Security leads\n- `src/x.ts:3` — reads a path\n"
            "  (raised by R2) → passed to the security review\n\n## Passes\n| Pass | Scope | "
            "Reviewers finished | Must-fix found | Re-votes |\n|------|-------|----------------"
            "----|----------------|----------|\n| 1 | whole change | 3/3 | 1 | 0 |\n")
        self.set_pass(2)
        self.panel({"R1": report(""), "R2": report(""), "R3": report("")})
        r = self.build("# Judgment — pass 2\n\n## Earlier must-fix\n- C1: fixed\n\n"
                       "## Security leads\nnone\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("next: CLEAN", r.stdout)
        text = (self.dir / "CODE_REVIEW.md").read_text()
        self.assertIn("| fixed (pass 2) |", text)
        self.assertIn("- `src/x.ts:3` — reads a path\n  (raised by R2) → passed to the security "
                      "review", text)
        self.assertIn("**Overall confidence: High**", text)

    def test_a_lead_left_out_or_an_unknown_earlier_id_is_refused(self):
        self.three_reports()
        r = self.build(self.judgment_one().replace(
            "## Earlier must-fix\nnone", "## Earlier must-fix\n- C7: fixed").split(
            "## Security leads")[0] + "## Security leads\nnone\n")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("C7 is not an open must-fix finding", r.stdout)
        self.assertIn("is not copied word for word with where it goes", r.stdout)

    def test_a_lead_with_an_arrow_still_needs_where_it_goes(self):
        self.panel({"R1": report("", leads="- `src/q.ts:3` — input a → b unescaped")})
        lead = "- `src/q.ts:3` — input a → b unescaped (raised by R1)"
        base = "# Judgment — pass 1\n\n## Earlier must-fix\nnone\n\n## Security leads\n"
        r = self.build(base + lead + "\n")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("needs `→ passed to the security review`", r.stdout)
        r = self.build(base + lead + " → passed to the security review\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_none_line_never_hides_a_finding(self):
        parsed = self.judgment.parse_report(report(
            "None of these block, but:\n2. **x** - src/a.ts:3 - correctness\n"))
        self.assertEqual(len(parsed["unparsed"]), 1, parsed)
        self.assertTrue(parsed["problems"])
        self.assertEqual(self.judgment.lead_items("- nonexistent-user check skipped\n"),
                         ["- nonexistent-user check skipped"])

    def test_no_build_without_the_earlier_passes(self):
        self.three_reports()
        (self.folder / "CODE_REVIEW.before.md").unlink()
        (self.dir / "CODE_REVIEW.md").write_text("Latest pass: 1\n")
        r = self.build(self.judgment_one())
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("no snapshot", r.stderr)


if __name__ == "__main__":
    unittest.main()


class SoloReviewBuildTest(RunCase):
    """`review-build --solo`: a standard-risk pass's one reviewer judged its own
    findings, with no findings.md, no `From:` lines and no security leads."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.init().returncode, 0)
        self.folder = self.dir / "review" / "pass-1"
        self.folder.mkdir(parents=True)
        self.tree = subprocess.run([sys.executable, str(SCRIPTS / "check-fresh.py"),
                                    "--print-tree", str(self.worktree)], capture_output=True,
                                   text=True, check=True).stdout.strip()
        self.set_pass(1)

    def set_pass(self, n, tree=None):
        state = self.state()
        state.setdefault("phase6", {})["review_pass"] = n
        state.setdefault("briefs", []).append(
            {"worker": "reviewer", "mode": None, "n": len(state["briefs"]) + 1,
             "sets": {"scope": "first" if n == 1 else "after-commit",
                      "tree": tree or self.tree}})
        self.write_state(state)
        self.folder = self.dir / "review" / f"pass-{n}"
        self.folder.mkdir(parents=True, exist_ok=True)

    def solo(self, judgment_text):
        (self.folder / "JUDGMENT.md").write_text(judgment_text)
        return self.autodev("review-build", "--solo", "--dir", self.dir)

    def finding(self, title="null due date crashes sort", **kw):
        return "\n".join(ln for ln in judged("J1", "-", title, **kw).splitlines()
                         if not ln.startswith("- From:")) + "\n\n"

    def test_a_finding_that_holds_is_must_fix_on_its_one_vote(self):
        r = self.solo("# Judgment — pass 1\n\n" + self.finding()
                      + "## Earlier must-fix\nnone\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("next: MUST_FIX", r.stdout)
        report = (self.dir / "CODE_REVIEW.md").read_text()
        self.assertIn("**Overall confidence: Medium** — reviewers finished: 1/1", report)
        self.assertIn("| C1 | null due date crashes sort | `src/sort.ts:4` | correctness | "
                      "1/1 | Medium | open |", report)
        self.assertNotIn("| C1 |", report.split("## Pending re-vote")[1].split("##")[0])
        self.assertIn(f"Tree: {self.tree}", report)
        self.assertIn("make the comparator handle a missing due date",
                      (self.folder / "corrections.md").read_text())

    def test_an_advisory_or_refuted_finding_is_not_must_fix(self):
        r = self.solo("# Judgment — pass 1\n\n"
                      + self.finding("names are long", category="conventions", detail=False)
                      + "## Earlier must-fix\nnone\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("next: CLEAN", r.stdout)
        self.assertIn("conventions is an advisory category",
                      (self.dir / "CODE_REVIEW.md").read_text())

    def test_a_later_pass_marks_the_earlier_finding_fixed(self):
        self.solo("# Judgment — pass 1\n\n" + self.finding()
                  + "## Earlier must-fix\nnone\n")
        self.set_pass(2)
        r = self.solo("# Judgment — pass 2\n\n## Earlier must-fix\n- C1: fixed\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("next: CLEAN", r.stdout)
        self.assertIn("| fixed (pass 2) |", (self.dir / "CODE_REVIEW.md").read_text())

    def test_a_missing_detail_line_is_malformed(self):
        text = self.finding().replace("- Required change:", "- Something:")
        r = self.solo("# Judgment — pass 1\n\n" + text + "## Earlier must-fix\nnone\n")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("a must-fix candidate needs `Required change:`", r.stdout)
        self.assertFalse((self.dir / "CODE_REVIEW.md").exists())


class QualityGateTest(RunCase):
    """`autodev.py quality-gate`: the profile's whole gate, run by `next`'s
    orchestrator before the push, with its lint reports and a state record."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.init().returncode, 0)

    def set_gate(self, *checks):
        state = self.state()
        state["settings"]["gate"] = list(checks)
        self.write_state(state)

    def tree(self):
        return subprocess.run([sys.executable, str(SCRIPTS / "check-fresh.py"),
                               "--print-tree", str(self.worktree)], capture_output=True,
                              text=True, check=True).stdout.strip()

    def test_green_writes_a_passing_report_on_the_tree(self):
        r = self.autodev("quality-gate", "--dir", self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("GREEN: every check passed"), r.stdout)
        report = (self.dir / "lint" / "TEST.md").read_text()
        self.assertTrue(report.startswith("# TEST — pass"), report)
        self.assertIn(f"- **Tree:** {self.tree()}", report)
        run = self.state()["gate_runs"][-1]
        self.assertEqual((run["result"], run["tree"], run["failing"]),
                         ("GREEN", self.tree(), []))

    def test_every_check_runs_and_a_failure_is_red(self):
        py = shlex.quote(sys.executable)
        self.set_gate({"kind": "lint", "command": f"{py} -c 'print(\"bad line\"); "
                                                  f"raise SystemExit(3)'",
                       "report": "LINT.md"},
                      {"kind": "test", "command": "true", "report": "TEST.md"})
        r = self.autodev("quality-gate", "--dir", self.dir)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("RED: 1 of 2 checks failed"), r.stdout)
        lint = (self.dir / "lint" / "LINT.md").read_text()
        self.assertTrue(lint.startswith("# LINT — fail"), lint)
        self.assertIn("bad line", lint)
        self.assertTrue((self.dir / "lint" / "TEST.md").read_text().startswith(
            "# TEST — pass"))  # the second check ran after the first failed
        self.assertEqual(self.state()["gate_runs"][-1]["failing"], ["LINT.md"])

    def test_a_check_that_rewrites_the_code_runs_again_on_what_it_wrote(self):
        py = shlex.quote(sys.executable)
        once = (f"{py} -c 'import pathlib; p = pathlib.Path(\"fmt.ts\"); "
                f"p.exists() or p.write_text(\"x\\n\")'")
        self.set_gate({"kind": "format", "command": once, "report": "FORMAT.md"})
        r = self.autodev("quality-gate", "--dir", self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"- **Tree:** {self.tree()}",
                      (self.dir / "lint" / "FORMAT.md").read_text())
        self.assertIn("ran again", self.state()["notes"][-1]["text"])

    def test_a_check_that_rewrites_the_code_every_run_is_red(self):
        py = shlex.quote(sys.executable)
        always = (f"{py} -c 'import pathlib, time; "
                  f"pathlib.Path(\"stamp.ts\").write_text(str(time.time_ns()))'")
        self.set_gate({"kind": "format", "command": always, "report": "FORMAT.md"})
        r = self.autodev("quality-gate", "--dir", self.dir)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("the code changed on every run", r.stdout)

    def test_the_report_of_a_check_the_gate_no_longer_has_goes(self):
        (self.dir / "lint").mkdir(exist_ok=True)
        (self.dir / "lint" / "OLD.md").write_text("# OLD — pass\n\n- **Tree:** abc\n")
        r = self.autodev("quality-gate", "--dir", self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sorted(p.name for p in (self.dir / "lint").glob("*.md")),
                         ["TEST.md"])

    def test_no_gate_could_not_run(self):
        self.set_gate()
        r = self.autodev("quality-gate", "--dir", self.dir)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("no quality gate", r.stderr)


    def lint_check(self):
        return {"kind": "lint", "command": "echo lint", "report": "LINT.md"}

    def unit_check(self):
        return {"kind": "test", "command": "echo all", "report": "TEST.md",
                "files": "echo some <files>"}
    CHANGE_MANIFEST = (
        "# Acceptance checks — the change\n\n"
        "| # | Condition | Check (path :: test name) | Covers | Level | Kind | Base run |\n"
        "|---|-----------|---------------------------|--------|-------|------|----------|\n"
        "| 1 | it works | `tests/a.test.ts` :: \"it works\" | Example | unit | "
        "fail-to-pass | failed: missing |\n\n"
        "## Not automatable\nNone.\n\n## Assumptions\n- none\n")

    def git_wt(self, *args):
        return self.sh("git", "-C", str(self.worktree), *args)

    def write_wt(self, rel, text):
        path = self.worktree / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def set_ci(self, ci, status=None):
        """The run's CI provider, and the status its last CI watch ended in (None: no watch)."""
        state = self.state()
        state["settings"]["ci"] = ci
        state.setdefault("phase6", {}).pop("ci", None)
        if status:
            state["phase6"]["ci"] = {"status": status}
        self.write_state(state)

    def the_change(self):
        """Since its cut the branch added tests/a.test.ts (an acceptance check file),
        changed src/app.ts and deleted src/gone.test.ts; src/b.test.ts is new and
        untracked, and src/c.test.ts is committed and unchanged."""
        for rel, text in (("src/app.ts", "export const app = 1;\n"),
                          ("src/c.test.ts", "c\n"), ("src/gone.test.ts", "gone\n")):
            self.write_wt(rel, text)
        self.git_wt("add", "src/app.ts", "src/c.test.ts", "src/gone.test.ts")
        self.git_wt("commit", "-q", "-m", "the code before the change")
        self.git_wt("update-ref", "refs/remotes/origin/main", "HEAD")  # the cut
        self.write_wt("tests/a.test.ts", "a\n")
        self.write_wt("src/app.ts", "export const app = 2;\n")
        self.git_wt("rm", "-q", "src/gone.test.ts")
        self.git_wt("add", "tests/a.test.ts", "src/app.ts")
        self.git_wt("commit", "-q", "-m", "the change")
        self.write_wt("src/b.test.ts", "b\n")
        (self.dir / "acceptance").mkdir(exist_ok=True)
        (self.dir / "acceptance" / "MANIFEST.md").write_text(self.CHANGE_MANIFEST)

    def gate(self, *extra):
        return self.autodev("quality-gate", "--dir", self.dir, *extra)

    def line_of(self, report, command, suffix=""):
        return f"  pass: {self.dir / 'lint' / report} — `{command}`{suffix}"

    SCOPED = " (the change's tests; CI runs the whole check)"

    def test_with_ci_watched_the_test_check_runs_only_on_the_change_s_test_files(self):
        self.the_change()
        self.set_ci("github-actions")
        self.set_gate(self.lint_check(), self.unit_check())
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("GREEN"), r.stdout)
        lines = r.stdout.splitlines()
        self.assertIn(self.line_of("LINT.md", "echo lint"), lines, r.stdout)
        self.assertIn(self.line_of("TEST.md", "echo some src/b.test.ts tests/a.test.ts",
                                   self.SCOPED), lines, r.stdout)
        report = (self.dir / "lint" / "TEST.md").read_text()
        self.assertTrue(report.startswith("# TEST — pass"), report)
        self.assertIn("- **Scope:** the change's tests (2 files); CI runs the whole check",
                      report)
        self.assertIn("some src/b.test.ts tests/a.test.ts", report)

    def test_a_deleted_test_file_is_not_passed_and_a_failing_scoped_run_is_red(self):
        self.the_change()
        self.set_ci("github-actions")
        self.set_gate(self.lint_check(), self.unit_check())
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("gone.test.ts", r.stdout + r.stderr)
        self.assertNotIn("does not exist", r.stdout + r.stderr)
        self.set_gate(self.lint_check(), {"kind": "test", "command": "true", "report": "TEST.md",
                                  "files": "false <files>"})
        r = self.gate()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("RED"), r.stdout)
        report = (self.dir / "lint" / "TEST.md").read_text()
        self.assertTrue(report.startswith("# TEST — fail"), report)
        self.assertEqual(self.state()["gate_runs"][-1]["failing"], ["TEST.md"])

    def test_with_ci_watched_a_test_check_with_no_scoped_form_is_left_to_ci(self):
        self.set_ci("github-actions")
        self.set_gate(self.lint_check(), {"kind": "test", "command": "false", "report": "TEST.md"})
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], f"GREEN: every check run passed on tree {self.tree()}; "
                                   "1 left to CI", r.stdout)
        self.assertIn(f"  skipped: {self.dir / 'lint' / 'TEST.md'} — `false` "
                      "(no scoped form; CI runs it)", lines, r.stdout)
        report = (self.dir / "lint" / "TEST.md").read_text()
        self.assertTrue(report.startswith("# TEST — skipped"), report)
        self.assertIn("- **Scope:** not run: no scoped form; CI runs it", report)
        run = self.state()["gate_runs"][-1]
        self.assertEqual((run["result"], run["failing"]), ("GREEN", []))

    def test_with_ci_watched_and_no_test_file_changed_the_test_check_is_left_to_ci(self):
        self.set_ci("github-actions")
        self.set_gate({"kind": "lint", "command": "false", "report": "LINT.md"},
                      self.unit_check())
        r = self.gate()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("RED"), r.stdout)
        skipped = [x for x in r.stdout.splitlines()
                   if x.startswith(f"  skipped: {self.dir / 'lint' / 'TEST.md'} — ")]
        self.assertEqual(len(skipped), 1, r.stdout)
        self.assertTrue(skipped[0].endswith("(no test file changed; CI runs it)"), skipped)
        self.assertEqual(self.state()["gate_runs"][-1]["failing"], ["LINT.md"])

    def test_with_two_test_checks_every_test_check_runs_whole_even_with_ci_watched(self):
        self.the_change()
        self.set_ci("github-actions")
        e2e = {"kind": "test", "command": "echo e2e all", "report": "E2E.md",
               "files": "false <files>"}
        self.set_gate(self.lint_check(), self.unit_check(), e2e)
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], f"GREEN: every check passed on tree {self.tree()}", r.stdout)
        self.assertIn(self.line_of("TEST.md", "echo all"), lines, r.stdout)
        self.assertIn(self.line_of("E2E.md", "echo e2e all"), lines, r.stdout)
        self.assertNotIn("skipped:", r.stdout)
        self.assertNotIn("left to CI", r.stdout)
        run = self.state()["gate_runs"][-1]
        self.assertEqual((run["result"], run["failing"], run.get("scoped", []),
                          run.get("skipped", [])), ("GREEN", [], [], []))
        # A second test check with no scoped form runs whole too, and its failure is red.
        self.set_gate(self.lint_check(), self.unit_check(),
                      {"kind": "test", "command": "false", "report": "E2E.md"})
        r = self.gate()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("RED"), r.stdout)
        self.assertIn(self.line_of("TEST.md", "echo all"), r.stdout.splitlines(), r.stdout)
        self.assertNotIn("skipped:", r.stdout)
        self.assertEqual(self.state()["gate_runs"][-1]["failing"], ["E2E.md"])

    def test_with_ci_not_watched_every_check_runs_whole(self):
        self.the_change()
        self.set_ci("none")
        self.set_gate(self.lint_check(), self.unit_check())
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], f"GREEN: every check passed on tree {self.tree()}")
        self.assertIn(self.line_of("TEST.md", "echo all"), lines, r.stdout)
        self.assertIn("- **Scope:** whole", (self.dir / "lint" / "TEST.md").read_text())

    def test_unwatchable_ci_or_a_cut_that_can_t_be_found_runs_the_test_check_whole(self):
        self.the_change()
        self.set_gate(self.lint_check(), self.unit_check())
        for ci, status in (("github-actions", "unavailable"), ("github-actions", "timeout"),
                           ("gitlab", None)):
            self.set_ci(ci, status)
            r = self.gate()
            self.assertEqual(r.returncode, 0, (ci, status, r.stdout, r.stderr))
            self.assertIn(self.line_of("TEST.md", "echo all"), r.stdout.splitlines(),
                          (ci, status, r.stdout))
        self.set_ci("github-actions")
        self.git_wt("update-ref", "-d", "refs/remotes/origin/main")
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(self.line_of("TEST.md", "echo all"), r.stdout.splitlines(), r.stdout)

    def manifest_naming(self, *paths):
        """MANIFEST.md with one acceptance check in each of `paths`."""
        rows = "".join(f"| {i} | it works {i} | `{p}` :: \"it works {i}\" | Example | e2e | "
                       "fail-to-pass | failed: missing |\n" for i, p in enumerate(paths, 1))
        head, rest = self.CHANGE_MANIFEST.split("| 1 | it works |", 1)
        (self.dir / "acceptance" / "MANIFEST.md").write_text(
            head + rows + rest.split("\n", 1)[1])

    def scoped_line(self, r):
        lines = [x for x in r.stdout.splitlines()
                 if x.startswith(f"  pass: {self.dir / 'lint' / 'TEST.md'} — `echo some ")]
        self.assertEqual(len(lines), 1, r.stdout + r.stderr)
        return lines[0]

    def test_an_acceptance_check_file_no_test_pattern_matches_is_in_the_scoped_run(self):
        self.the_change()
        self.write_wt("e2e/due.cy.ts", "due\n")
        self.git_wt("add", "e2e/due.cy.ts")
        self.git_wt("commit", "-q", "-m", "an end-to-end check")
        self.manifest_naming("tests/a.test.ts", "e2e/due.cy.ts")
        self.set_ci("github-actions")
        self.set_gate(self.lint_check(), self.unit_check())
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(" e2e/due.cy.ts ", self.scoped_line(r))

    def test_an_uncommitted_edit_and_an_unchanged_check_file_are_in_the_scoped_run(self):
        self.write_wt("cypress/e2e/due.cy.ts", "due\n")
        self.git_wt("add", "cypress/e2e/due.cy.ts")
        self.git_wt("commit", "-q", "-m", "a check from before the change")
        self.the_change()  # the cut is after cypress/e2e/due.cy.ts was committed
        self.write_wt("src/c.test.ts", "c, edited\n")  # tracked, edited, not committed
        self.manifest_naming("tests/a.test.ts", "cypress/e2e/due.cy.ts")
        self.set_ci("github-actions")
        self.set_gate(self.lint_check(), self.unit_check())
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        line = self.scoped_line(r)
        self.assertIn(" src/c.test.ts ", line)
        self.assertIn(" cypress/e2e/due.cy.ts ", line)

    def test_a_file_name_that_is_not_utf_8_does_not_stop_the_scoped_gate(self):
        self.the_change()
        name = os.fsencode(str(self.worktree / "fixtures")) + b"/caf\xe9.csv"
        try:
            os.makedirs(self.worktree / "fixtures", exist_ok=True)
            with open(name, "wb") as f:
                f.write(b"x\n")
        except (OSError, ValueError):
            self.skipTest("the file system refuses a name that isn't UTF-8")
        self.set_ci("github-actions")
        self.set_gate(self.lint_check(), self.unit_check())
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for report in ("LINT.md", "TEST.md"):
            self.assertTrue((self.dir / "lint" / report).is_file(), report)
        self.assertIn("- **Scope:** the change's tests (",
                      (self.dir / "lint" / "TEST.md").read_text())
        self.assertEqual(self.state()["gate_runs"][-1]["tree"], self.tree())

    def write_non_utf_8_test_file(self):
        """tests/caf\\xe9.test.ts, a test file whose name isn't UTF-8; skips the
        test where the file system refuses the name."""
        name = os.fsencode(str(self.worktree / "tests")) + b"/caf\xe9.test.ts"
        try:
            os.makedirs(self.worktree / "tests", exist_ok=True)
            with open(name, "wb") as f:
                f.write(b"x\n")
        except (OSError, ValueError):
            self.skipTest("the file system refuses a name that isn't UTF-8")

    def assert_every_check_ran_whole(self, r):
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], f"GREEN: every check passed on tree {self.tree()}",
                         r.stdout)
        self.assertIn(self.line_of("LINT.md", "echo lint"), lines, r.stdout)
        self.assertIn(self.line_of("TEST.md", "echo all"), lines, r.stdout)
        self.assertIn("- **Scope:** whole", (self.dir / "lint" / "TEST.md").read_text())

    def test_an_untracked_test_file_whose_name_is_not_utf_8_runs_every_check_whole(self):
        self.the_change()
        self.write_non_utf_8_test_file()
        self.set_ci("github-actions")
        self.set_gate(self.lint_check(), self.unit_check())
        self.assert_every_check_ran_whole(self.gate())

    def test_a_committed_test_file_whose_name_is_not_utf_8_runs_every_check_whole(self):
        self.the_change()
        self.write_non_utf_8_test_file()
        self.git_wt("add", "tests")
        self.git_wt("commit", "-q", "-m", "a test file whose name isn't UTF-8")
        self.assertEqual(self.git_wt("ls-files", "--others", "--exclude-standard",
                                     "tests").strip(), "")  # it comes through the diff
        self.set_ci("github-actions")
        self.set_gate(self.lint_check(), self.unit_check())
        self.assert_every_check_ran_whole(self.gate())

    def summary(self):
        r = self.lib("gate-summary", "--dir", self.dir, "pr", "--json")
        return r, (json.loads(r.stdout)["summary"] if r.returncode == 0 else [])

    def test_a_file_the_running_app_left_is_not_marked_or_counted_as_changed(self):
        self.the_change()
        self.write_wt("data/dev.db", "rows\n")
        (self.dir / "app-appeared.json").write_text(json.dumps(
            {"files": [{"path": "data/dev.db", "session": "s1"}]}))
        # The intent-to-add `next` runs before the gate and a review pass.
        r = self.lib("add-intent", "--dir", self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        status = self.git_wt("status", "--porcelain", "-uall")
        self.assertIn(" A src/b.test.ts", status)
        self.assertIn("?? data/dev.db", status)
        # The gate summary's Files changed leaves it out.
        self.set_ci("github-actions")
        self.set_gate(self.lint_check(), self.unit_check())
        self.assertEqual(self.gate().returncode, 0)
        r, summary = self.summary()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        changed = next(line for line in summary if line.strip().startswith("Files changed"))
        self.assertIn("src/b.test.ts", changed)
        self.assertNotIn("dev.db", changed)

    def test_the_gate_summary_names_checks_run_on_the_change_s_tests_and_left_to_ci(self):
        self.the_change()
        self.set_ci("github-actions")
        unscoped = {"kind": "test", "command": "echo all", "report": "TEST.md"}
        checks = {"kind": "test", "command": "true", "report": "CHECKS.md"}
        for gate, line in (
                ((self.lint_check(), self.unit_check()),
                 ("  Quality gate: green — LINT.md pass, TEST.md pass (the change's tests; "
                  "CI runs the whole check)")),
                ((self.lint_check(), unscoped),
                 "  Quality gate: green — LINT.md pass, TEST.md skipped (CI runs it)"),
                ((self.lint_check(), self.unit_check(), checks),
                 "  Quality gate: green — LINT.md pass, TEST.md pass, CHECKS.md pass")):
            self.set_gate(*gate)
            r = self.gate()
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            r, summary = self.summary()
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn(line, summary)

    def test_a_failing_report_still_refuses_the_summary_and_a_whole_run_reads_as_before(self):
        self.the_change()
        self.set_ci("none")
        self.set_gate(self.lint_check(), self.unit_check())
        self.assertEqual(self.gate().returncode, 0)
        r, summary = self.summary()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("  Quality gate: green — LINT.md pass, TEST.md pass", summary)
        self.set_gate({"kind": "lint", "command": "false", "report": "LINT.md"},
                      self.unit_check())
        self.assertEqual(self.gate().returncode, 1)
        r, _ = self.summary()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("quality gate not green", r.stdout + r.stderr)

    def test_a_red_run_records_a_digest_of_each_failing_check_s_output(self):
        self.set_ci("none")
        outputs = []
        for words in ("1 error in 0.12s", "1 error in 0.31s", "2 errors in 0.12s"):
            self.set_gate({"kind": "lint", "command": f"echo {words}; false",
                           "report": "LINT.md"},
                          {"kind": "lint", "command": "true", "report": "FMT.md"})
            self.assertEqual(self.gate().returncode, 1)
            outputs.append(json.loads((self.dir / "state.json").read_text())
                           ["gate_runs"][-1]["outputs"])
        self.assertEqual(list(outputs[0]), ["LINT.md"])  # a passing check has none
        self.assertEqual(outputs[0], outputs[1])  # only a number changed: the same
        self.assertNotEqual(outputs[1], outputs[2])  # another word: another digest

    def timings(self):
        path = self.dir / "tmp" / "run" / "timings.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def test_the_quality_gate_saves_how_long_a_whole_check_took(self):
        py = shlex.quote(sys.executable)
        slow = f"{py} -c 'import time; time.sleep(1.2)'"
        self.set_ci("none")
        self.set_gate({"kind": "test", "command": slow, "report": "TEST.md"})
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        entry = self.timings().get(slow)
        self.assertIsNotNone(entry, self.timings())
        self.assertGreaterEqual(entry["seconds"], 1)
        self.assertEqual(entry["by"], "quality-gate")

    def test_a_measured_command_with_args_sets_run_s_default_timeout(self):
        # The gate saves a whole run under the command it ran, <args> removed,
        # and `run` reads it there: the round trip, through the real writer.
        py = shlex.quote(sys.executable)
        slow = f"{py} -c 'import time; time.sleep(1.2)'"
        self.set_ci("none")
        self.set_gate({"kind": "test", "command": f"{slow} <args>", "report": "TEST.md"})
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(list(self.timings()), [slow], self.timings())
        measured = self.timings()[slow]["seconds"]
        r = self.autodev("run", "test", "--dir", self.dir, "--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)["timeout"], max(600, math.ceil(2 * measured)))
        r = self.autodev("run", "test", "--dir", self.dir)
        self.assertIn(f"  timeout: 600s — the floor: twice the {measured:g}s whole run "
                      "quality-gate measured is less", r.stdout.splitlines(), r.stdout)

    def test_a_scoped_skipped_or_stopped_check_saves_no_time(self):
        self.the_change()
        self.set_ci("github-actions")
        # The gate's one test check, run on the change's tests, saves nothing;
        # the lint check beside it, run whole, saves its time.
        self.set_gate(self.lint_check(), self.unit_check())
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.timings()["echo lint"]["by"], "quality-gate", self.timings())
        for command in ("echo all", "echo some src/b.test.ts tests/a.test.ts"):
            self.assertNotIn(command, self.timings())
        # The gate's one test check, left to CI, saves nothing.
        self.set_gate(self.lint_check(),
                      {"kind": "test", "command": "true", "report": "CHECKS.md"})
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("skipped:", r.stdout)
        self.assertNotIn("true", self.timings())
        # A check run whole beside the gate's one test check, stopped at its
        # timeout, saves nothing.
        py = shlex.quote(sys.executable)
        sleeper = f"{py} -c 'import time; time.sleep(30)'"
        self.set_gate({"kind": "lint", "command": sleeper, "report": "SLOW.md"},
                      self.unit_check())
        r = self.gate("--timeout", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(self.state()["gate_runs"][-1]["failing"], ["SLOW.md"], r.stdout)
        self.assertIn(f"`{sleeper}`", (self.dir / "lint" / "SLOW.md").read_text())
        self.assertEqual([c for c in self.timings() if c.startswith(sleeper)], [])
        # Two test checks both run whole, and each saves its time.
        self.set_gate(self.lint_check(), self.unit_check(),
                      {"kind": "test", "command": "true", "report": "CHECKS.md"})
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(self.line_of("TEST.md", "echo all"), r.stdout.splitlines(), r.stdout)
        self.assertIn(self.line_of("CHECKS.md", "true"), r.stdout.splitlines(), r.stdout)
        for command in ("echo all", "true"):
            self.assertEqual(self.timings()[command]["by"], "quality-gate", self.timings())
        self.assertNotIn("echo some src/b.test.ts tests/a.test.ts", self.timings())

    def test_the_gate_run_records_what_it_scoped_and_left_to_ci(self):
        self.the_change()
        self.set_ci("github-actions")
        self.set_gate(self.lint_check(), self.unit_check())
        r = self.gate("--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual([c["scope"] for c in data["checks"]], ["whole", "files"])
        self.assertEqual([c["status"] for c in data["checks"]], ["pass", "pass"])
        run = self.state()["gate_runs"][-1]
        self.assertEqual((run["scoped"], run["skipped"], run["ci_watched"]),
                         (["TEST.md"], [], True))
        self.assertIn("TEST.md scoped to the change", self.state()["notes"][-1]["text"])
        self.set_gate(self.lint_check(),
                      {"kind": "test", "command": "true", "report": "CHECKS.md"})
        r = self.gate("--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual([c["scope"] for c in data["checks"]], ["whole", "skipped"])
        self.assertEqual([c["status"] for c in data["checks"]], ["pass", "skipped"])
        run = self.state()["gate_runs"][-1]
        self.assertEqual((run["scoped"], run["skipped"], run["ci_watched"]),
                         ([], ["CHECKS.md"], True))
        self.assertIn("CHECKS.md left to CI", self.state()["notes"][-1]["text"])
        self.assertIn("- **Runs:** 0", (self.dir / "lint" / "CHECKS.md").read_text())
        self.set_ci("none")
        self.gate()
        run = self.state()["gate_runs"][-1]
        self.assertEqual((run["scoped"], run["skipped"], run["ci_watched"]), ([], [], False))

    def test_a_check_with_only_a_test_id_form_is_left_to_ci(self):
        self.the_change()
        self.set_ci("github-actions")
        self.set_gate({"kind": "test", "command": "false", "report": "TEST.md",
                       "tests": "false <tests>"})
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("(no scoped form; CI runs it)", r.stdout)

    def test_a_non_test_check_with_a_files_form_still_runs_whole(self):
        self.the_change()
        self.set_ci("github-actions")
        self.set_gate({"kind": "lint", "command": "echo lint", "report": "LINT.md",
                       "files": "echo lint-some <files>"})
        r = self.gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(self.line_of("LINT.md", "echo lint"), r.stdout.splitlines(), r.stdout)

    def test_two_test_checks_run_whole_even_when_no_test_file_changed(self):
        self.set_ci("github-actions")
        e2e = {"kind": "test", "command": "false", "report": "E2E.md",
               "files": "false <files>"}
        self.set_gate(self.lint_check(), self.unit_check(), e2e)
        r = self.gate()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(self.line_of("TEST.md", "echo all"), r.stdout.splitlines(), r.stdout)
        self.assertIn(f"  fail: {self.dir / 'lint' / 'E2E.md'} — `false`",
                      r.stdout.splitlines(), r.stdout)
        self.assertNotIn("skipped:", r.stdout)
        self.assertEqual(self.state()["gate_runs"][-1]["failing"], ["E2E.md"])


class SetupAnswerTest(RunCase):
    """`autodev.py setup-answer`: the profile question's answers, before a run exists."""

    def setUp(self):
        super().setUp()
        self.profiles = self.tmp / "profiles"
        temp = self.tmp / "tmpdir"
        temp.mkdir()
        gitconfig = self.tmp / "gitconfig"
        gitconfig.write_text(f'[url "file://localhost{self.tmp / "origin.git"}"]\n'
                             "\tinsteadOf = https://github.com/acme/app.git\n")
        self.env.update(AUTO_DEV_PROFILES_DIR=str(self.profiles), TMPDIR=str(temp),
                        GIT_CONFIG_GLOBAL=str(gitconfig))
        self.sh("git", "remote", "set-url", "origin", "https://github.com/acme/app.git",
                cwd=self.repo)

    def test_save_with_no_open_profile_question_is_refused(self):
        r = self.autodev("setup-answer", "save", "--repo", self.repo,
                         "--task", "Add due dates to todos")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no profile question", (r.stdout + r.stderr).lower())
        written = [p for p in self.profiles.rglob("*") if p.is_file()] \
            if self.profiles.exists() else []
        self.assertEqual(written, [])

    def test_stop_with_no_setup_question_is_refused(self):
        r = self.autodev("setup-answer", "stop", "--repo", self.repo,
                         "--task", "Add due dates to todos")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        said = (r.stdout + r.stderr).lower()
        self.assertIn("no setup question", said)
        self.assertIn("gate-check question", said)

    def test_change_without_text_cannot_run(self):
        r = self.autodev("setup-answer", "change", "--repo", self.repo,
                         "--task", "Add due dates to todos")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("--text", r.stderr)

    def test_keep_with_no_gate_check_question_is_refused(self):
        r = self.autodev("setup-answer", "keep", "--repo", self.repo,
                         "--task", "Add due dates to todos")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("REFUSED", r.stdout + r.stderr)
        written = [p for p in self.profiles.rglob("*") if p.is_file()] \
            if self.profiles.exists() else []
        self.assertEqual(written, [])
