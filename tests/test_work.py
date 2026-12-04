"""Tests for autodev.py brief / record / check-artifact.

Run: python3 -m unittest discover -s tests -v   (from the repo root)
"""

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import unittest
from datetime import datetime
from importlib import import_module
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_autodev import ROOT, SCRIPTS, RunCase
from test_autodev import RunCase as InitCase
from test_parsers import (
    FIXTURES,
    MANIFEST,
    PLAN,
    SECURITY_REVIEW,
    SPEC_EVAL,
)


def print_tree(worktree):
    """The worktree's tree hash, as check-fresh.py prints it (and `record` reads it)."""
    return subprocess.run([sys.executable, str(SCRIPTS / "check-fresh.py"), "--print-tree",
                           str(worktree)], capture_output=True, text=True,
                          check=True).stdout.strip()


# The fixture plan at standard risk: no Security/Compliance criteria.
PLAN_NO_SECURITY = PLAN.replace("Risk: high", "Risk: standard").split(
    "## Security/Compliance criteria")[0] + "## Size check" + PLAN.split("## Size check")[1]
PLANNED = {"risk": "high", "reading": "none", "entry_points_changed": "no"}


# The result keys most tests leave at their default: nothing found.
DEFAULT_KEYS = {"coder": {"deviations": "0"}}
CORRECTION = ("# Required changes\n1. Show the due date next to the title in src/list.ts\n"
              "   Where: `src/list.ts:12` — the row renderer\n")


# The parts of a worker's instructions only some spawns need
# (lib/instructions.py), and each worker's whole instructions, with every part
# in its place: the agent files as 5.3.0 shipped them, before the parts moved
# out. A deliberate change to a rule edits the fixture the same way, in the
# same PR.
PARTS_DIR = SCRIPTS.parent / "templates" / "instructions"
AGENTS_WHOLE = Path(__file__).resolve().parent / "fixtures" / "agents-whole"
PART_LINE = re.compile(r"^[ \t]*\{\{(part_[a-z_]+)\}\}[ \t]*\n", re.MULTILINE)
PART_SLOT = re.compile(r"the brief's `(part_[a-z_]+)` line")
# The one paragraph the move added to each agent file: how a part reaches it.
PART_NOTE = ("A double-braced `part_…` name on a line of its own stands for more of these "
             "instructions, which only some spawns need: its line in the brief carries them "
             "in full when this spawn needs them, and reads `none` when it does not. Follow "
             "them where the name stands, as if they were written there.")


def part_files(worker):
    """{slot: [the text of each part that slot carries]}, from the part files."""
    found = {}
    for path in sorted((PARTS_DIR / worker).glob("*.md")):
        first, _, body = path.read_text().partition("\n")
        found.setdefault(PART_SLOT.search(first).group(1), []).append(body)
    return found


def put_together(text, values):
    """`text` with each part's slot line replaced by its value (a value that
    reads `none` leaves nothing), and the parts' own slot lines in turn."""
    def place(match):
        value = values.get(match.group(1), "none")
        return "" if value == "none" else put_together(value.rstrip("\n") + "\n", values)
    return PART_LINE.sub(place, text)


def words(text):
    return text.split()


def whole_instructions(worker):
    """agents/<worker>.md with every part that could go there in its place."""
    text = (SCRIPTS.parents[2] / "agents" / f"{worker}.md").read_text()
    return put_together(text, {slot: "\n".join(bodies)
                               for slot, bodies in part_files(worker).items()})


class WorkCase(RunCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.init().returncode, 0)
        (self.dir / "PLAN.md").write_text(PLAN)
        (self.dir / "acceptance").mkdir(exist_ok=True)
        (self.dir / "acceptance" / "MANIFEST.md").write_text(MANIFEST)

    def cmd(self, *args):
        return self.autodev(*args, "--dir", self.dir)

    def brief_values(self, path):
        values = {}
        for line in Path(path).read_text().splitlines()[1:]:
            if not line.startswith("  "):
                name, _, value = line.partition(": ")
                values[name] = value
        return values

    def job(self, worker, as_mode=None, **sets):
        args = [a for k, v in sets.items() for a in ("--set", f"{k}={v}")]
        r = self.cmd("brief", worker, *(("--mode", as_mode) if as_mode else ()), *args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return int(Path(r.stdout.split("BRIEF:")[1].split()[0]).stem.rsplit("-", 1)[1])

    def returned(self, worker, n, status="ok", evidence=True, **data):
        """Write job <worker>-<n>'s result file. A coder's BUILT carries its
        evidence: SPEC_EVAL.md on the tree as it is now, unless `evidence` is
        false (the test wrote its own)."""
        if worker == "coder" and status == "ok" and data.get("next") == "BUILT" and evidence:
            self.evidence()
        path = self.dir / "returns" / f"{worker}-{n}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"worker": worker, "status": status,
                                    **DEFAULT_KEYS.get(worker, {}), **data}))

    def write(self, rel, text):
        path = self.dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def state_size(self, size):
        state = self.state()
        state["size"] = size
        self.write_state(state)

    def spec_eval(self, v1="met", defective="None."):
        self.write("SPEC_EVAL.md", SPEC_EVAL.format(
            tree="0" * 40, v1=v1, v2="met", e2="x", judgment="Justified",
            defective=defective))

    def evidence(self, v1="met", defective="None.", tree=None):
        """The coder's SPEC_EVAL.md, on the code as it is now (or `tree`), and
        the tree `verify prep` noted (evidence/tree-start.txt)."""
        now = print_tree(self.worktree)
        self.write("evidence/tree-start.txt", now + "\n")
        self.write("SPEC_EVAL.md", SPEC_EVAL.format(
            tree=tree or now, v1=v1, v2="met", e2="x",
            judgment="Justified", defective=defective))


class BriefTest(WorkCase):
    def setUp(self):
        super().setUp()
        # A watched CI, as most runs have: who runs a test check whole depends
        # on it (test_with_ci_not_watched_… covers the rest).
        state = self.state()
        state["settings"]["ci"] = "github-actions"
        self.write_state(state)

    def test_a_follow_up_s_short_brief_lists_what_changed_beside_the_whole_one(self):
        # `next` offers a follow-up to the worker that did the job before it:
        # the whole brief is written as for any spawn (a fresh one reads it),
        # and the short one beside it holds only the lines that changed.
        sys.path.insert(0, str(SCRIPTS))
        try:
            from lib import briefs, cmd_work
        finally:
            sys.path.remove(str(SCRIPTS))
        self.job("planner", "write")
        self.job("planner", "revise", direction="store dates in UTC")
        whole = self.dir / "briefs" / "planner-2.md"
        before = whole.read_text()
        state = self.state()
        first, second = state["briefs"]
        since = cmd_work.write_since(self.dir, second, first)
        self.assertEqual(since, self.dir / "briefs" / "planner-2.continue.md")
        self.assertEqual(second["continues"], "planner-1")
        self.assertEqual(whole.read_text(), before)  # the fresh spawn's brief, unchanged
        # render's inverse: the whole brief reads back as written.
        self.assertEqual(briefs.parse(before), self.brief_values(whole))
        short = briefs.parse(since.read_text())
        self.assertEqual(short, {"mode": "revise", "direction": "store dates in UTC",
                                 "result_file": str(self.dir / "returns" / "planner-2.json")})
        self.assertIn(f"The whole brief is {whole}.", since.read_text())
        prompt = cmd_work.prompt_for(whole, since, first)
        self.assertTrue(prompt.startswith(f"Your brief is at {whole}. If you did planner "
                                          "#1 earlier in this conversation, read only "
                                          f"{since} instead"), prompt)
        # No brief file to compare with: no short brief, a fresh spawn only.
        (self.dir / "briefs" / "planner-1.md").unlink()
        self.assertIsNone(cmd_work.write_since(self.dir, {"worker": "planner", "n": 2},
                                               first))

    def test_planner_brief_fills_its_slots_from_state(self):
        r = self.cmd("brief", "planner", "--mode", "write")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("agent: auto-dev:planner", r.stdout)
        path = self.dir / "briefs" / "planner-1.md"
        self.assertIn(f"prompt: Your brief is at {path}. Read it first.", r.stdout)
        values = self.brief_values(path)
        self.assertEqual(values["mode"], "write")
        self.assertEqual(values["worktree"], str(self.worktree))
        self.assertEqual(values["task"], "Add due dates to todos")
        self.assertEqual(values["result_file"], str(self.dir / "returns" / "planner-1.json"))
        self.assertIn("CLAUDE.md", values["binding_rules"])
        self.cmd("brief", "planner", "--mode", "write")
        self.assertTrue((self.dir / "briefs" / "planner-2.md").exists())

    def test_the_planner_reads_its_self_review_once_its_draft_is_written(self):
        # The checklist is a file the write-mode section names, read once the
        # draft is written: neither the brief nor any other section carries it.
        r = self.cmd("brief", "planner", "--mode", "write")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        path = self.dir / "briefs" / "planner-1.md"
        values = self.brief_values(path)
        checklist = Path(values["skill_dir"]) / "templates" / "plan-self-review.md"
        text = checklist.read_text()
        self.assertTrue(text.startswith("<!-- auto-dev: "), text[:80])
        body = text.split("-->", 1)[1]
        self.assertTrue(body.lstrip().startswith("# Review your plan\n\nRe-read the task as "
                                                 "if you hadn't written this plan"), body[:200])
        for check in ("The ask, whole and no more", "Conditions a test can decide",
                      "Grounded in the code", "Covered both ways",
                      "Checked where it is seen", "Only what the condition states",
                      "Risk", "Size and order"):
            self.assertIn(f"**{check}.**", body)
        agent = (ROOT / "agents" / "planner.md").read_text()
        named = "{{skill_dir}}/templates/plan-self-review.md"
        sections = re.split(r"^## ", agent, flags=re.MULTILINE)
        holding = [sec.split("\n", 1)[0] for sec in sections if named in sec]
        self.assertEqual(holding, ["Mode: write", "Mode: revise"])
        write = next(sec for sec in sections if sec.startswith("Mode: write"))
        self.assertIn("Once PLAN.md is written, and not before", write)
        self.assertNotIn("critic", agent.lower())
        self.assertIn("Edit", agent.split("---")[1].split("tools:")[1].splitlines()[0])
        # In revise mode the revision that writes a kept OVERSIZED plan's steps
        # (the one `next` sends with FITS_DIRECTION) reviews the whole plan; the
        # one that reconsiders the approach after three review passes runs only
        # the checks on the steps, since the conditions and size stay.
        revise = next(sec for sec in sections if sec.startswith("Mode: revise"))
        self.assertIn("When it has you write the plan's steps (an OVERSIZED plan kept as "
                      "one PR),\nreview the whole plan once they are written", revise)
        self.assertIn("run only its checks 3 and 4 (grounded in the code, covered both "
                      "ways) on the steps you changed", " ".join(revise.split()))
        sys.path.insert(0, str(SCRIPTS))
        try:
            from lib import cmd_next
        finally:
            sys.path.remove(str(SCRIPTS))
        self.assertIn("the user kept this as one PR", cmd_next.FITS_DIRECTION)
        self.assertIn("write the steps", cmd_next.FITS_DIRECTION)
        self.assertIn("An OVERSIZED plan\nthat stops at its size check has no steps: skip "
                      "checks 3 and 4", body)

    def tester_brief(self):
        r = self.cmd("brief", "acceptance-tester", "--mode", "write", "--set",
                     "scope=ALL CONDITIONS")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        n = Path(r.stdout.split("BRIEF:")[1].split()[0]).stem.rsplit("-", 1)[1]
        return self.brief_values(self.dir / "briefs" / f"acceptance-tester-{n}.md")

    def test_the_tester_s_brief_names_the_profile_s_property_testing_library(self):
        profile = self.dir / "profile.md"
        line = "- **Property testing:** none — none in profile\n"
        self.assertIn(line, profile.read_text())
        fallback = self.tester_brief()["property_testing"]
        self.assertTrue(fallback.startswith("none"), fallback)
        self.assertIn("example-based checks only", fallback)
        profile.write_text(profile.read_text().replace(
            line, "- **Property testing:** `prop-lib`\n"))
        self.assertEqual(self.tester_brief()["property_testing"], "`prop-lib`")
        # Turned off in .auto-dev.yml: the fallback, not a library named none.
        profile.write_text(profile.read_text().replace(
            "- **Property testing:** `prop-lib`\n",
            "- **Property testing:** none — `property_testing: none`\n"))
        self.assertEqual(self.tester_brief()["property_testing"], fallback)
        profile.write_text(profile.read_text().replace(
            "- **Property testing:** none — `property_testing: none`\n",
            "- **Property testing:** `prop-lib`\n"))
        # A run started before profile.md had the line: the same fallback.
        profile.write_text(profile.read_text().replace(
            "- **Property testing:** `prop-lib`\n", ""))
        self.assertEqual(self.tester_brief()["property_testing"], fallback)

    def test_coder_correction_brief_names_the_acceptance_paths(self):
        r = self.cmd("brief", "coder", "--mode", "correction", "--set",
                     f"corrections_file={self.dir}/evidence/corrections.md")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "coder-1.md")
        # A file can hold the coder's tests too, so the brief names the checks.
        self.assertEqual(values["acceptance_paths"],
                         'src/due.acceptance.test.ts (tests: "shows the due date", '
                         '"rejects an invalid date", "owner only"); '
                         'src/sort.acceptance.test.ts (tests: "sorts earliest first")')

    def test_missing_caller_slots_are_refused(self):
        r = self.cmd("brief", "reviewer")
        self.assertEqual(r.returncode, 1)
        self.assertIn("--set scope=...", r.stderr)
        self.assertIn("--set tree=...", r.stderr)
        self.assertFalse((self.dir / "briefs").exists() and
                         list((self.dir / "briefs").glob("reviewer-*")))

    def test_mode_and_unknown_slots_are_checked(self):
        self.assertEqual(self.cmd("brief", "planner").returncode, 1)
        r = self.cmd("brief", "planner", "--mode", "write", "--set", "colour=blue")
        self.assertEqual(r.returncode, 1)
        self.assertIn("colour", r.stderr)

    def test_optional_slots_default_to_none(self):
        r = self.cmd("brief", "planner", "--mode", "revise", "--set", "direction=use UTC")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "planner-1.md")
        self.assertEqual(values["ambiguous"], "none")
        self.assertEqual(values["direction"], "use UTC")

    def test_a_standard_risk_coder_gets_the_small_mutation_cap(self):
        r = self.cmd("brief", "coder", "--mode", "build")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "coder-1.md")
        self.assertEqual(values["mutation_cap"], "3 (a standard-risk run)")
        self.assertNotIn("probes", values)
        # A state from before the setting existed allows runs on the old code.
        self.assertEqual(values["old_code_runs"], "allowed")
        state = json.loads((self.dir / "state.json").read_text())
        state["settings"]["old_code_runs"] = False
        (self.dir / "state.json").write_text(json.dumps(state))
        r = self.cmd("brief", "coder", "--mode", "build")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "coder-2.md")
        self.assertTrue(values["old_code_runs"].startswith(
            "not allowed (`old_code_runs: false`): run none"), values)

    def test_the_coder_s_brief_carries_the_run_recipe_or_why_there_is_none(self):
        def slot():
            r = self.cmd("brief", "coder", "--mode", "build")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            n = Path(r.stdout.split("BRIEF:")[1].split()[0]).stem.rsplit("-", 1)[1]
            text = (self.dir / "briefs" / f"coder-{n}.md").read_text()
            return text.split("\nrun_recipe: ", 1)[1].split("\nskill_dir:")[0]
        # A run started before the key existed: not run, with the reason.
        self.assertEqual(slot(), "none — the profile has no run recipe (`run_recipe`)")
        state = self.state()
        state["settings"]["run_recipe"] = {
            "start": "npm run dev", "ready": "node scripts/ready.js",
            "sign_in": ["node scripts/sign-in.js"],
            "exercise": {"address": "http://localhost:3000",
                         "request": "node scripts/request.js <args>"}}
        self.write_state(state)
        # Nothing records that the user confirmed the profile: still none.
        self.assertIn("none — the run does not record that its profile is one the user "
                      "confirmed", slot())
        self.write("profile-origin.json", json.dumps({"kind": "saved", "path": "x"}))
        self.assertEqual(slot().splitlines(), [
            "start `npm run dev`, ready when `node scripts/ready.js` exits 0",
            "  address: http://localhost:3000",
            "  way `request`: `node scripts/request.js <args>`",
            "  the recipe signs in once the app is ready: never sign in yourself"])
        state["settings"]["run_recipe"] = "None"
        self.write_state(state)
        self.assertEqual(slot(), "none — the run recipe is turned off (`run_recipe: none`)")

    def test_coder_brief_carries_the_last_survivors(self):
        state = json.loads((self.dir / "state.json").read_text())
        state["high_risk"] = True
        (self.dir / "state.json").write_text(json.dumps(state))
        (self.dir / "SPEC_EVAL.md").write_text(SPEC_EVAL.format(
            tree="0" * 40, v1="met", v2="met", e2="x", judgment="Justified",
            defective="None."))
        r = self.cmd("brief", "coder", "--mode", "verify",
                     "--set", "what_changed=a correction")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = (self.dir / "briefs" / "coder-1.md").read_text()
        self.assertIn("| M2 | `src/sort.ts:4` |", text)
        self.assertIn("mutation_cap: 20", text)
        self.assertEqual([ln for ln in text.splitlines() if ln.startswith("probes:")], [])
        modes = [ln for ln in text.splitlines() if ln.startswith("mode:")]
        self.assertEqual(modes, ["mode: verify"])

    def test_cut_is_the_literal_merge_base(self):
        # A worker's git commands use the sha itself: a headless run refuses
        # `$(git merge-base …)`, and the brief must stay put when origin moves.
        cut = self.sh("git", "-C", str(self.worktree), "merge-base", "origin/main",
                      "HEAD").strip()
        (self.worktree / "late.txt").write_text("x\n")
        self.sh("git", "-C", str(self.worktree), "add", "late.txt")
        self.sh("git", "-C", str(self.worktree), "commit", "-q", "-m", "late")
        r = self.cmd("brief", "coder", "--mode", "build")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "coder-1.md")
        self.assertEqual(values["cut"], cut)
        # origin/main moving on after a fetch leaves the cut where it was.
        seed = self.tmp / "seed"
        self.sh("git", "-C", str(seed), "pull", "-q", "origin", "main")
        (seed / "upstream.txt").write_text("y\n")
        self.sh("git", "-C", str(seed), "add", "upstream.txt")
        self.sh("git", "-C", str(seed), "commit", "-q", "-m", "upstream")
        self.sh("git", "-C", str(seed), "push", "-q", "origin", "main")
        self.sh("git", "-C", str(self.worktree), "fetch", "-q", "origin")
        r = self.cmd("brief", "coder", "--mode", "build")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "coder-2.md")
        self.assertEqual(values["cut"], cut)

    def test_coder_brief_gives_a_run_command_for_each_gate_check(self):
        # The coder runs each check through `autodev.py run`, never by typing
        # the profile's command (a permission check refuses `cd <wt> && …`).
        # Every check gets its whole run, a test check with no scoped form too.
        self.set_gate({"kind": "lint", "command": "true", "report": "LINT.md"},
                      {"kind": "test", "command": "true", "report": "TEST.md"})
        r = self.cmd("brief", "coder", "--mode", "build")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = (self.dir / "briefs" / "coder-1.md").read_text()
        runs = re.findall(r"run: `([^`]+)`", text)
        self.assertEqual(len(runs), 2, text)
        self.assertIn(" run gate 1 --dir ", runs[0])
        self.assertIn(" run gate 2 --dir ", runs[1])
        done = subprocess.run(runs[0], shell=True, cwd=self.tmp, env=self.env,
                              capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(done.stdout.startswith("PASSED: `true` exited 0"), done.stdout)

    def test_cut_without_the_base_cannot_run(self):
        self.sh("git", "-C", str(self.worktree), "update-ref", "-d",
                "refs/remotes/origin/main")
        r = self.cmd("brief", "coder", "--mode", "build")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("merge-base origin/main HEAD", r.stdout + r.stderr)

    def test_the_reviewer_s_tree_comes_from_the_caller(self):
        args = ("brief", "reviewer", "--set", "scope=first")
        r = self.cmd(*args)
        self.assertEqual(r.returncode, 1)
        self.assertIn("--set tree=...", r.stderr)
        r = self.cmd(*args, "--set", "tree=" + "a" * 40)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "reviewer-1.md")
        self.assertEqual(values["tree"], "a" * 40)

    def test_refused_issues_reach_only_that_jobs_retry(self):
        self.returned("planner", 1, next="DONE", **PLANNED)
        self.assertEqual(self.cmd("record", "planner", "1").returncode, 1)
        self.assertEqual(self.cmd("brief", "planner", "--mode", "write", "--retry", "1")
                         .returncode, 0)
        text = (self.dir / "briefs" / "planner-1.md").read_text()
        self.assertIn("\n  - next 'DONE' is not one of FITS, OVERSIZED", text)
        # A fix-up, not a redo: the refused return's files are kept.
        self.assertIn("previous_issues: `record` refused your last return for this job, "
                      "and the files you wrote for it are still in place.", text)
        self.assertIn("redo what your fix makes stale", text)
        self.assertIn("even where your instructions say to start clean", text)
        self.assertIn("If they are missing, partial or from an earlier pass", text)
        self.cmd("brief", "planner", "--mode", "write")
        values = self.brief_values(self.dir / "briefs" / "planner-2.md")
        self.assertEqual(values["previous_issues"], "none")
        self.returned("planner", 1, next="FITS", **PLANNED)
        self.assertEqual(self.cmd("record", "planner", "1").returncode, 0)
        r = self.cmd("brief", "planner", "--mode", "write", "--retry", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("refused no return for planner-1", r.stderr)

    def test_sibling_jobs_keep_their_own_issues(self):
        # Three jobs of one worker: #1 wrote nothing, #2 stopped on purpose (no
        # issues), #3 returned a verdict a reviewer never gives.
        self.returned("reviewer", 2, status="blocked", next="CLEAN")
        self.returned("reviewer", 3, next="APPROVED")
        self.assertEqual(self.cmd("record", "reviewer", "1").returncode, 1)
        self.assertEqual(self.cmd("record", "reviewer", "2").returncode, 0)
        self.assertEqual(self.cmd("record", "reviewer", "3").returncode, 1)

        def retry(n):
            r = self.cmd("brief", "reviewer", "--retry", str(n),
                         "--set", "scope=first", "--set", "tree=" + "0" * 40)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return Path(r.stdout.split("BRIEF: ", 1)[1].splitlines()[0]).read_text()
        self.assertIn("you wrote no result file", retry(1))
        self.assertNotIn("'APPROVED'", retry(1))
        self.assertIn("'APPROVED'", retry(3))
        # Only a return there is to fix up gets the fix-up line: #1 returned nothing.
        self.assertNotIn("still in place", retry(1))
        self.assertIn("refused your last return for this job, and the files", retry(3))
        self.assertEqual(self.cmd("brief", "reviewer", "--retry", "2", "--set", "scope=x",
                                  "--set", "tree=" + "0" * 40).returncode, 1)

    def test_profiler_brief_needs_no_run(self):
        out = self.tmp / "prof"
        r = self.autodev("brief", "profiler", "--out", out, "--set", f"repo={self.repo}",
                         "--set", "base=main", "--set", f"draft_path={out}/p.yml")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((out / "profiler-1.md").exists())
        # Its report goes to a file too, so `next` can show it to the user.
        self.assertEqual(self.brief_values(out / "profiler-1.md")["answer_file"],
                         str(out.resolve() / "profiler-1-answer.md"))

    def test_lookup_brief_before_the_run_needs_no_state(self):
        out = self.tmp / "look"
        r = self.autodev("brief", "lookup", "--out", out, "--set", f"worktree={self.repo}",
                         "--set", "question=is eslint adopted?")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(out / "lookup-1.md")
        self.assertEqual(values["answer_file"], str(out.resolve() / "lookup-1-answer.md"))
        self.assertEqual(values["result_file"], str(out.resolve() / "lookup-1.json"))
        self.assertEqual(values["worktree"], str(self.repo))

    def test_the_test_command_is_the_test_check_with_a_scoped_form(self):
        state = self.state()
        state["settings"]["gate"] = [
            {"kind": "test", "command": "repo-check", "report": "CHECKS.md"},
            {"kind": "test", "command": "unit-tests", "report": "TEST.md",
             "files": "unit-tests <files>"}]
        self.write_state(state)
        r = self.cmd("brief", "coder", "--mode", "build")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "coder-1.md")
        self.assertEqual(values["test_command"], "unit-tests")

    def test_the_test_command_of_a_single_unscoped_test_check_is_its_command(self):
        state = self.state()
        state["settings"]["gate"] = [
            {"kind": "test", "command": "npm test", "report": "TEST.md"}]
        self.write_state(state)
        r = self.cmd("brief", "coder", "--mode", "build")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "coder-1.md")
        self.assertEqual(values["test_command"], "npm test")

    def set_gate(self, *gate):
        state = self.state()
        state["settings"]["gate"] = list(gate)
        self.write_state(state)

    def runs_value(self, path):
        """The brief's `test_runs` value, with its continuation lines ('' when absent)."""
        lines = Path(path).read_text().splitlines()
        for i, line in enumerate(lines):
            if line.startswith("test_runs: "):
                value = [line[len("test_runs: "):]]
                for more in lines[i + 1:]:
                    if not more.startswith("  "):
                        break
                    value.append(more[2:])
                return "\n".join(value)
        return ""

    def coder_runs(self, n=1):
        r = self.cmd("brief", "coder", "--mode", "build")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return self.runs_value(self.dir / "briefs" / f"coder-{n}.md")

    def test_test_running_briefs_give_ready_to_copy_scoped_runs(self):
        self.set_gate({"kind": "test", "command": "true", "report": "TEST.md",
                       "files": "true <files>", "tests": "true <tests>",
                       "tests_example": "todos.deletes one"})
        script = shlex.quote(str(SCRIPTS / "autodev.py"))
        ad = shlex.quote(str(self.dir))
        value = self.coder_runs()
        self.assertIn(f"python3 {script} run test --dir {ad} --files <test file> …", value)
        self.assertIn(f" run test --dir {ad} --tests <test id> …", value)
        self.assertIn("todos.deletes one", value)
        self.assertIn(f"python3 {script} run test --dir {ad}` ", value)  # and whole
        for worker, args in (("fixer", ("--set", "instruction=fix the gate",
                                        "--set", "stopped=the quality gate failed")),
                             ("acceptance-tester", ("--mode", "write",
                                                    "--set", "scope=ALL CONDITIONS"))):
            r = self.cmd("brief", worker, *args)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(self.runs_value(self.dir / "briefs" / f"{worker}-1.md"), value,
                             worker)
        # The --tests line runs as written, from another folder, once an ID is filled in.
        line = next((x for x in value.splitlines() if "--tests <test id> …" in x), "")
        self.assertIn("python3 ", line)
        line = line[line.index("python3 "):line.index("<test id> …")] + "x"
        done = subprocess.run(line, shell=True, cwd=self.tmp, env=self.env,
                              capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, (line, done.stdout, done.stderr))
        self.assertTrue(done.stdout.startswith("PASSED:"), done.stdout)
        self.assertIn("  scope: tests", done.stdout.splitlines())

    def test_test_runs_says_when_the_test_check_has_no_test_id_form_or_no_scoped_form(self):
        whole = f" run test --dir {shlex.quote(str(self.dir))}`"
        self.set_gate({"kind": "test", "command": "true", "report": "TEST.md"})
        value = self.coder_runs(1)
        self.assertIn(whole, value)  # the coder runs any test, at any scope
        self.assertNotIn("--files", value)
        self.assertNotIn("--tests", value)
        self.assertNotIn("left to CI", value)
        self.set_gate({"kind": "test", "command": "true", "report": "TEST.md",
                       "files": "true <files>"})
        value = self.coder_runs(2)
        self.assertIn(f" run test --dir {shlex.quote(str(self.dir))} --files <test file> …",
                      value)
        self.assertIn("no test-ID form", value)
        self.assertNotIn("--tests", value)
        self.assertIn(whole, value)

    def test_test_runs_shows_a_one_id_test_form_as_one_test_id_per_run(self):
        self.set_gate({"kind": "test", "command": "true", "report": "TEST.md",
                       "files": "true <files>", "tests": "true -t <test>",
                       "tests_example": "deletes one"})
        value = self.coder_runs()
        self.assertIn(f" run test --dir {shlex.quote(str(self.dir))} --tests <test id>", value)
        self.assertNotIn("--tests <test id> …", value)
        self.assertIn("one test ID", value)
        self.assertIn("deletes one", value)

    def test_an_unscopable_test_check_gives_the_line_that_runs_it_whole(self):
        self.set_gate({"kind": "test", "command": "true", "report": "TEST.md"})
        whole = (f"python3 {shlex.quote(str(SCRIPTS / 'autodev.py'))} run test "
                 f"--dir {shlex.quote(str(self.dir))}")
        for worker, args in (("coder", ("--mode", "build")),
                             ("fixer", ("--set", "instruction=fix the gate",
                                        "--set", "stopped=the quality gate failed")),
                             ("acceptance-tester", ("--mode", "write",
                                                    "--set", "scope=ALL CONDITIONS"))):
            r = self.cmd("brief", worker, *args)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            value = self.runs_value(self.dir / "briefs" / f"{worker}-1.md")
            self.assertIn(f"`{whole}`", value, worker)
            self.assertNotIn("--files", value, worker)
            self.assertNotIn("--tests", value, worker)
        done = subprocess.run(whole, shell=True, cwd=self.tmp, env=self.env,
                              capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, (whole, done.stdout, done.stderr))
        self.assertIn("  scope: whole — the check has no scoped form",
                      done.stdout.splitlines())
        # A whole run is a run like any other: no warning steers it to a scope.
        self.set_gate({"kind": "test", "command": "true", "report": "TEST.md",
                       "files": "true <files>"})
        done = subprocess.run(whole, shell=True, cwd=self.tmp, env=self.env,
                              capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, (whole, done.stdout, done.stderr))
        self.assertNotIn("warning", done.stdout)
        self.assertNotIn("quality gate only", self.coder_runs(2))

    def test_a_tests_only_check_gives_only_the_tests_line(self):
        self.set_gate({"kind": "test", "command": "true", "report": "TEST.md",
                       "tests": "true <tests>"})
        value = self.coder_runs()
        self.assertIn(f" run test --dir {shlex.quote(str(self.dir))} --tests <test id> …",
                      value)
        self.assertNotIn("--files", value)
        self.assertNotIn("no test-ID form", value)

    BASH_TEXT = "` with that Bash call's timeout set to 300000 ms"
    FIXER_SETS = ("--set", "instruction=fix the gate",
                  "--set", "stopped=the quality gate failed")
    TESTER_SETS = ("--mode", "write", "--set", "scope=ALL CONDITIONS")

    def slot_text(self, path, name):
        """The brief's `name` value, its continuation lines included ('' when absent)."""
        lines = Path(path).read_text().splitlines()
        for i, line in enumerate(lines):
            if line.startswith(f"{name}: "):
                value = [line[len(name) + 2:]]
                for more in lines[i + 1:]:
                    if not more.startswith("  "):
                        break
                    value.append(more[2:])
                return "\n".join(value)
        return ""

    def brief_of(self, worker, *args):
        r = self.cmd("brief", worker, *args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        path = Path(r.stdout.split("BRIEF:")[1].split()[0])
        return self.slot_text(path, "gate_commands"), self.slot_text(path, "test_runs")

    def three_check_gate(self, third=None):
        self.set_gate({"kind": "lint", "command": "npx eslint .", "report": "LINT.md"},
                      {"kind": "test", "command": "npm test", "report": "TEST.md",
                       "files": "npx vitest run <files>"},
                      third or {"kind": "test", "command": "npm run e2e",
                                "report": "E2E.md"})

    def entry(self, gate, n):
        """Check `n`'s entry in a gate list: its numbered line and the lines under it."""
        lines = gate.splitlines()
        start = next(i for i, ln in enumerate(lines) if ln.startswith(f"{n}. "))
        end = next((i for i in range(start + 1, len(lines))
                    if re.match(r"\d+\. ", lines[i])), len(lines))
        return "\n".join(lines[start:end])

    def test_the_coder_s_gate_list_runs_every_check_whole_and_a_test_check_scoped_too(self):
        # Item E13: the coder runs any check at any scope; no line is held back.
        self.three_check_gate()
        ad = shlex.quote(str(self.dir))
        gate, _ = self.brief_of("coder", "--mode", "build")
        for n in (1, 2, 3):
            self.assertRegex(gate, re.escape(f" run gate {n} --dir {ad}") + "`", gate)
        self.assertIn(f" run gate 2 --dir {ad} --files <test file> …", gate)
        self.assertNotIn("run gate 1 --dir {ad} --files", gate)
        self.assertNotIn("left to CI", gate)
        self.assertNotIn("don't run it", gate)
        # A correction's gate list is the same, whatever the quality gate found.
        state = self.state()
        state["gate_runs"] = [{"seq": 1, "tree": "0" * 40, "result": "RED",
                               "failing": ["E2E.md"], "gate": "x",
                               "at": "2024-01-01T00:00:00Z"}]
        self.write_state(state)
        again, _ = self.brief_of("coder", "--mode", "correction",
                                 "--set", "corrections_file=x.md")
        self.assertEqual(again, gate)

    def test_the_fixer_s_gate_list_keeps_a_whole_run_line_for_every_check(self):
        self.three_check_gate()
        ad = shlex.quote(str(self.dir))
        gate, _ = self.brief_of("fixer", *self.FIXER_SETS)
        for n in (1, 2, 3):
            self.assertRegex(gate, re.escape(f" run gate {n} --dir {ad}") + "`", gate)

    def test_briefs_show_each_command_as_the_gate_runs_it_without_args(self):
        # A command's <args> is where `run … -- <arg>` puts a worker's
        # arguments; the gate runs it with none, so no brief shows it.
        lint = {"kind": "lint", "command": "npx eslint <args> .", "report": "LINT.md"}
        unscoped = {"kind": "test", "command": "npm test -- <args>", "report": "TEST.md"}
        self.three_check_gate({"kind": "test", "command": "npm run e2e -- <args>",
                               "report": "E2E.md"})
        state = self.state()
        state["settings"]["gate"][0] = lint
        state["settings"]["gate"][1]["command"] = "npm test -- <args>"
        self.write_state(state)
        for worker, args in (("coder", ("--mode", "build")), ("fixer", self.FIXER_SETS)):
            gate, runs = self.brief_of(worker, *args)
            self.assertNotIn("<args>", gate + runs, worker)
            self.assertIn("`npx eslint .`", gate, worker)
            self.assertIn("`npm test --`", gate, worker)
            self.assertIn("`npm run e2e --`", gate, worker)
        self.set_gate(lint, unscoped)
        r = self.cmd("brief", "coder", "--mode", "build")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        path = Path(r.stdout.split("BRIEF:")[1].split()[0])
        self.assertEqual(self.brief_values(path)["test_command"], "npm test --")
        runs = self.slot_text(path, "test_runs")
        self.assertIn("`npm test --`", self.slot_text(path, "gate_commands"))
        self.assertNotIn("<args>", runs + self.slot_text(path, "gate_commands"))

    def test_the_coder_s_test_runs_give_an_unscopable_test_check_its_whole_line(self):
        self.set_gate({"kind": "test", "command": "npm test", "report": "TEST.md"})
        _, coder = self.brief_of("coder", "--mode", "build")
        _, tester = self.brief_of("acceptance-tester", *self.TESTER_SETS)
        whole = (f"python3 {shlex.quote(str(SCRIPTS / 'autodev.py'))} run test "
                 f"--dir {shlex.quote(str(self.dir))}")
        self.assertIn(whole, coder)
        self.assertNotIn("left to CI", coder)
        self.assertEqual(coder, tester)

    def test_a_scopable_test_check_gives_every_worker_the_same_test_runs(self):
        self.set_gate({"kind": "test", "command": "npm test", "report": "TEST.md",
                       "files": "npx vitest run <files>"})
        ad = shlex.quote(str(self.dir))
        _, coder = self.brief_of("coder", "--mode", "build")
        _, fixer = self.brief_of("fixer", *self.FIXER_SETS)
        _, tester = self.brief_of("acceptance-tester", *self.TESTER_SETS)
        self.assertEqual(coder, fixer)
        self.assertEqual(coder, tester)
        self.assertIn(f" run test --dir {ad} --files <test file> …", coder)
        self.assertIsNone(re.match(r"(?i)none\b", coder), coder)

    def assert_run_lines_set_the_bash_timeout(self, value, who):
        found = 0
        for line in value.splitlines():
            for m in re.finditer(r"autodev\.py run [^`]*`", line):
                found += 1
                self.assertTrue(line[m.end() - 1:].startswith(self.BASH_TEXT), (who, line))
        return found

    def test_every_run_line_in_a_brief_sets_the_bash_call_s_timeout(self):
        self.set_gate({"kind": "lint", "command": "npx eslint .", "report": "LINT.md"},
                      {"kind": "test", "command": "npm test", "report": "TEST.md",
                       "files": "npx vitest run <files>", "tests": "npx vitest run <tests>"})
        for worker, args in (("coder", ("--mode", "build")), ("fixer", self.FIXER_SETS),
                             ("acceptance-tester", self.TESTER_SETS)):
            gate, runs = self.brief_of(worker, *args)
            self.assertGreater(self.assert_run_lines_set_the_bash_timeout(runs, worker), 0,
                               (worker, runs))
            self.assert_run_lines_set_the_bash_timeout(gate, worker)
        gate, _ = self.brief_of("coder", "--mode", "build")
        self.assertGreater(self.assert_run_lines_set_the_bash_timeout(gate, "coder"), 0, gate)

    def test_the_tester_s_whole_test_run_line_sets_the_bash_call_s_timeout_too(self):
        self.set_gate({"kind": "test", "command": "npm test", "report": "TEST.md"})
        whole = (f"python3 {shlex.quote(str(SCRIPTS / 'autodev.py'))} run test "
                 f"--dir {shlex.quote(str(self.dir))}")
        _, tester = self.brief_of("acceptance-tester", *self.TESTER_SETS)
        self.assertIn(f"`{whole}{self.BASH_TEXT}", tester)
        self.assert_run_lines_set_the_bash_timeout(tester, "tester")
        _, coder = self.brief_of("coder", "--mode", "build")
        self.assertIn(f"`{whole}{self.BASH_TEXT}", coder)
        self.assertEqual(self.assert_run_lines_set_the_bash_timeout(coder, "coder"), 1)

    SECURITY_REVIEWING = ("reviewer",)

    def agent_flat(self, worker):
        """The worker's agent file, whitespace collapsed to single spaces."""
        text = (SCRIPTS.parents[2] / "agents" / f"{worker}.md").read_text()
        return " ".join(text.split())

    def security_review_step(self, worker):
        """From the agent file's '/security-review skill' to its 'starting point'."""
        flat = self.agent_flat(worker)
        start = flat.index("/security-review skill")
        return flat[start:flat.index("starting point", start)]

    def test_each_security_review_step_names_the_change_since_the_cut_from_origin(self):
        for worker in self.SECURITY_REVIEWING:
            with self.subTest(worker=worker):
                step = self.security_review_step(worker)
                self.assertRegex(step, r"everything since commit `?\{\{cut\}\}`?")
                self.assertRegex(step, r"where the branch left `?origin/\{\{base\}\}")
                self.assertEqual(re.findall(r"(?<!origin/)\{\{base\}\}", step), [], step)
                if worker != "reviewer":
                    self.assertIn("uncommitted changes are part of the change", step)

    def test_no_reviewer_is_told_the_base_branch_by_name_even_across_a_line_break(self):
        for worker in self.SECURITY_REVIEWING:
            with self.subTest(worker=worker):
                old = re.search(r"base branch is `?\{\{base\}\}", self.agent_flat(worker))
                self.assertIsNone(old, f"{worker} still says {old and old.group(0)!r}")

    CUT_DIFF_FILE = r"\{\{artifact_dir\}\}/tmp/[\w.-]*\w"

    def whole_security_review_step(self, worker):
        """From the agent file's '/security-review skill' to its step 2."""
        flat = self.agent_flat(worker)
        start = flat.index("/security-review skill")
        return flat[start:flat.index("Then go further yourself", start)]

    def test_each_security_review_step_hands_the_skill_the_spilled_cut_diff(self):
        for worker in self.SECURITY_REVIEWING:
            with self.subTest(worker=worker):
                step = self.whole_security_review_step(worker)
                self.assertIn("git -C {{worktree}} diff {{cut}}", step)
                files = set(re.findall(self.CUT_DIFF_FILE, step))
                self.assertEqual(len(files), 1, f"one cut-diff file in tmp/: {files}")
                self.assertIn("whole change to review", step)
                self.assertRegex(step, r"set aside the diff and (the )?log it computes itself")
                self.assertIn("origin/HEAD", step)
                self.assertIn("only against the cut diff", step)
                self.assertIn("not this change's", step)
                self.assertIn("neither changes nor reaches", step)
                self.assertIn("every other finding by its origin", step)
                self.assertIn("listed for the user", step)
                self.assertIn("not dropped for that reason alone", step)
                self.assertNotIn("drop one outside it", step.lower())
                self.assertEqual(re.findall(r"(?<!origin/)\{\{base\}\}", step), [], step)

    def test_each_reviewer_brief_fills_the_cut_diff_file_s_path_under_tmp(self):
        for worker, sets in (("reviewer", {"scope": "first", "tree": "0" * 40}),):
            with self.subTest(worker=worker):
                named = re.search(self.CUT_DIFF_FILE, self.whole_security_review_step(worker))
                self.assertIsNotNone(named, f"{worker} names no cut-diff file in tmp/")
                n = self.job(worker, **sets)
                values = self.brief_values(self.dir / "briefs" / f"{worker}-{n}.md")
                path = named.group(0)
                for slot in re.findall(r"\{\{(\w+)\}\}", path):
                    self.assertNotIn(values.get(slot, "none"), ("", "none"), slot)
                    path = path.replace("{{" + slot + "}}", values[slot])
                tmp = Path(values["artifact_dir"]) / "tmp"
                self.assertTrue(Path(path).is_absolute(), path)
                self.assertEqual(Path(path).parent, tmp)
                self.assertTrue(tmp.is_dir(), tmp)

    # The cut-diff command, whole: no second revision or `..` after {{cut}}, so
    # uncommitted work is in the file, and one path under the artifact dir's tmp/.
    CUT_DIFF_COMMAND = (r"`git -C \{\{worktree\}\} diff \{\{cut\}\} "
                        r"--output=(\{\{artifact_dir\}\}/tmp/[\w.-]*\w)`")

    def cut_diff_command(self, step):
        """The step's one `git -C {{worktree}} diff {{cut}}…` command, backticks included."""
        commands = re.findall(r"`git -C \{\{worktree\}\} diff [^`]*\{\{cut\}\}[^`]*`", step)
        self.assertEqual(len(commands), 1, commands)
        return commands[0]

    def fill(self, template, values):
        """The backticked command's words with every {{slot}} filled from the brief."""
        words = []
        for word in shlex.split(template.strip("`")):
            for slot in re.findall(r"\{\{(\w+)\}\}", word):
                word = word.replace("{{" + slot + "}}", values[slot])
            words.append(word)
        return words

    def test_each_security_review_step_writes_the_whole_change_where_the_skill_reads_it(self):
        for worker in self.SECURITY_REVIEWING:
            with self.subTest(worker=worker):
                step = self.whole_security_review_step(worker)
                command = self.cut_diff_command(step)
                exact = re.fullmatch(self.CUT_DIFF_COMMAND, command)
                self.assertIsNotNone(exact, f"{worker}: {command}")
                path = exact.group(1)
                tell = f"Tell the skill that this file, {path}, is the whole change to review"
                self.assertIn(tell, step)
                self.assertIsNone(re.search(r"(?i)\b(not|never)\s+tell the skill", step), step)
                write_at = step.index("first write this change's diff")
                self.assertLess(write_at, step.index(command))
                self.assertLess(step.index(command), step.index(tell))
                self.assertNotIn("after the skill runs", step)

    def test_each_security_review_step_tells_the_skill_the_change_starts_at_the_cut(self):
        since = ("Tell it the change is everything since commit {{cut}}, "
                 "where the branch left origin/{{base}}")
        aside = "and to set aside the diff and log it computes itself"
        for worker in self.SECURITY_REVIEWING:
            with self.subTest(worker=worker):
                step = self.whole_security_review_step(worker)
                self.assertIn(since, step)
                self.assertIsNone(re.search(r"(?i)\b(not|never)\s+" + re.escape(since), step))
                self.assertIn(aside, step)
                self.assertIsNone(re.search(r"(?i)\b(not|never) to set aside", step), step)
                self.assertRegex(step, r"(?i)never give it the local base branch by name")
                for m in re.finditer(r"(?i)give it the local base branch", step):
                    self.assertRegex(step[:m.start()], r"(?i)\bnever $", step[m.start() - 40:])

    def test_each_security_review_step_drops_only_findings_the_cut_diff_never_reaches(self):
        for worker in self.SECURITY_REVIEWING:
            with self.subTest(worker=worker):
                step = self.whole_security_review_step(worker)
                self.assertIn("judge every security finding only against the cut diff", step)
                self.assertIn("Drop one as not this change's only when it is in code the cut "
                              "diff neither changes nor reaches", step)
                self.assertIn("Classify every other finding by its origin", step)
                self.assertIn("introduced when the change adds or modifies the line or exposes "
                              "old code to new untrusted input, else pre-existing", step)
                self.assertIn("a pre-existing High or Medium one is listed for the user", step)
                self.assertNotIn("drop one outside it", step.lower())
                self.assertNotIn("keep one outside it", step.lower())

    def test_no_drop_example_names_a_commit_merged_before_the_run_as_unreached(self):
        for worker in self.SECURITY_REVIEWING:
            with self.subTest(worker=worker):
                step = self.whole_security_review_step(worker)
                start = step.index("Drop one as not this change's")
                drop = step[start:step.index(". ", start)]
                self.assertIn("calls into", drop)
                self.assertIn("another checkout's change", drop)
                self.assertNotIn("merged before", drop)
                self.assertIn("Code from a commit merged before this run is not dropped for "
                              "that reason alone: when the change calls into it, the cut diff "
                              "reaches it", step)

    def test_the_filled_cut_diff_command_writes_committed_and_uncommitted_work(self):
        wt = str(self.worktree)
        cut = self.sh("git", "-C", wt, "merge-base", "origin/main", "HEAD").strip()
        (self.worktree / "committed.txt").write_text("one\n")
        self.sh("git", "-C", wt, "add", "committed.txt")
        self.sh("git", "-C", wt, "commit", "-q", "-m", "committed")
        (self.worktree / "committed.txt").write_text("one\nuncommitted\n")
        for worker, sets in (("reviewer", {"scope": "first", "tree": "0" * 40}),):
            with self.subTest(worker=worker):
                n = self.job(worker, **sets)
                values = self.brief_values(self.dir / "briefs" / f"{worker}-{n}.md")
                self.assertEqual(values["cut"], cut)
                step = self.whole_security_review_step(worker)
                argv = self.fill(self.cut_diff_command(step), values)
                out = Path(argv[-1].split("=", 1)[1])
                out.unlink(missing_ok=True)
                self.sh(*argv)
                written = out.read_text()
                self.assertEqual(written, self.sh("git", "-C", wt, "diff", cut))
                self.assertIn("+one", written)
                self.assertIn("+uncommitted", written)

# A run recipe, as a confirmed profile gives it (an example in TypeScript).
RECIPE = {"start": "npm run dev", "ready": "node scripts/ready.js",
          "exercise": {"address": "http://localhost:3000",
                       "request": "node scripts/request.js <args>"}}


class InstructionsOnDemandTest(WorkCase):
    """A brief carries the parts of the worker's instructions its spawn needs,
    and `none` for the rest (lib/instructions.py); put together, the agent file
    and those parts say exactly what the whole instructions
    (tests/fixtures/agents-whole/) say for that spawn. The comparison is word
    for word, not line for line: a line rewrapped or split at a sentence still
    matches, a word added, dropped or changed does not. A deliberate change to
    a rule edits the fixture the same way, in the same PR."""

    def brief(self, worker, as_mode=None, **sets):
        """The brief's values in full (a long value's indented lines joined
        back), and its text."""
        n = self.job(worker, as_mode, **sets)
        text = (self.dir / "briefs" / f"{worker}-{n}.md").read_text()
        values, name = {}, None
        for line in text.splitlines()[1:]:
            if line.startswith("  ") and name:
                values[name] += "\n" + line[2:]
            else:
                name, _, value = line.partition(": ")
                values[name] = value
        return values, text

    def settings(self, **settings):
        state = self.state()
        state["settings"].update(settings)
        self.write_state(state)

    def recipe_on(self):
        self.settings(run_recipe=RECIPE)
        self.write("profile-origin.json", json.dumps({"kind": "saved", "path": "x"}))

    def applied(self, worker, values):
        """{part file: whether this brief carries it}."""
        return {(slot, i): words(body) == words(values[slot])
                for slot, bodies in part_files(worker).items()
                for i, body in enumerate(bodies)}

    def assert_as_whole(self, worker, values):
        """The agent file with this brief's parts in place is the whole
        instructions in the fixture, word for word, less each part this spawn doesn't get (with the
        parts inside it) and plus the one paragraph on how parts arrive."""
        agent = (SCRIPTS.parents[2] / "agents" / f"{worker}.md").read_text()
        self.assertEqual(" ".join(agent.split()).count(PART_NOTE), 1, worker)
        got = words(put_together(agent, values))
        note = words(PART_NOTE)
        at = next(i for i in range(len(got)) if got[i:i + len(note)] == note)
        got = got[:at] + got[at + len(note):]
        bodies = part_files(worker)
        every = {slot: "\n".join(b) for slot, b in bodies.items()}

        def dropped(text):
            out = []
            for slot in PART_LINE.findall(text):
                for body in bodies[slot]:
                    if words(body) == words(values[slot]):
                        out += dropped(body)
                    else:
                        out.append(words(put_together(body, every)))
            return out

        want = words((AGENTS_WHOLE / f"{worker}.md").read_text())
        for gone in dropped(agent):
            at = [i for i in range(len(want)) if want[i:i + len(gone)] == gone]
            self.assertEqual(len(at), 1, f"{worker}: a part not found once in the fixture "
                                         f"file: {' '.join(gone[:12])} …")
            want = want[:at[0]] + want[at[0] + len(gone):]
        if got != want:
            i = next((i for i, (a, b) in enumerate(zip(got, want)) if a != b),
                     min(len(got), len(want)))
            self.fail(f"{worker}: differs from the fixture at word {i}:\n now: "
                      f"{' '.join(got[i - 8:i + 12])}\n fixture: {' '.join(want[i - 8:i + 12])}")

    def test_the_tester_gets_its_own_mode_s_part_and_no_other(self):
        report = "the check for condition 1 asserts a time; the condition gives a date"
        for mode, sets, want in (
                ("write", {}, None),
                ("repair", {"report": report}, "## Mode: repair")):
            with self.subTest(mode=mode):
                values, text = self.brief("acceptance-tester", mode,
                                          scope="ALL CONDITIONS", **sets)
                parts = {k: v for k, v in values.items() if k.startswith("part_")}
                self.assertEqual(list(parts), ["part_mode"])
                if want is None:
                    self.assertEqual(parts["part_mode"], "none")
                else:
                    self.assertEqual(parts["part_mode"].splitlines()[0], want)
                self.assertEqual("## Mode: repair" in text, want is not None)
                self.assertNotIn("## Mode: fault", text)
                self.assertEqual(sum(self.applied("acceptance-tester", values).values()),
                                 0 if want is None else 1)
                self.assert_as_whole("acceptance-tester", values)

    def test_a_tester_in_any_mode_still_reads_the_write_mode_section(self):
        # The write section stays in the agent file, as one every mode reads.
        agent = (SCRIPTS.parents[2] / "agents" / "acceptance-tester.md").read_text()
        self.assertIn("## Mode: write", agent)
        self.assertIn("autodev.py check-manifest --dir {{artifact_dir}}", agent)

    def kept_mutant_set(self):
        """An earlier job of the coder chose the mutant set."""
        self.write("evidence/mutation-set.json", "[]")

    def test_a_coder_with_everything_on_gets_every_part_and_reads_as_whole(self):
        self.recipe_on()
        self.kept_mutant_set()
        values, _ = self.brief("coder", "correction", corrections_file="x.md",
                               failing="test: fail", comments="comments/round-1.md")
        self.assertTrue(all(self.applied("coder", values).values()),
                        self.applied("coder", values))
        self.assertEqual(sorted(k for k in values if k.startswith("part_")),
                         ["part_ci", "part_comments", "part_mutation",
                          "part_mutation_recheck", "part_old_code", "part_running_system"])
        self.assert_as_whole("coder", values)

    def test_each_coder_part_is_left_out_when_its_setting_turns_it_off(self):
        cases = (
            # (what changes, settings, a kept mutant set, mode and sets, the parts)
            # With mutation on, the kept set's part comes too: a set may be
            # there from an earlier job, or from this job's own run before a fix.
            ("a build with no run recipe", {}, False, ("build", {}),
             {"part_old_code", "part_mutation", "part_mutation_recheck"}),
            ("a build with a run recipe", {"recipe": True}, False, ("build", {}),
             {"part_old_code", "part_mutation", "part_mutation_recheck",
              "part_running_system"}),
            ("runs on the old code off", {"old_code_runs": False}, True,
             ("correction", {"corrections_file": "x.md"}),
             {"part_mutation", "part_mutation_recheck"}),
            ("mutation off", {"mutation_max": 0}, True,
             ("verify", {"what_changed": "x"}), {"part_old_code"}),
            ("mutation off on a standard-risk run", {"mutation_standard_max": 0}, False,
             ("build", {}), {"part_old_code"}),
        )
        clean = self.state()
        for what, settings, kept, (mode, sets), want in cases:
            with self.subTest(what):
                self.write_state(clean)
                (self.dir / "profile-origin.json").unlink(missing_ok=True)
                (self.dir / "evidence" / "mutation-set.json").unlink(missing_ok=True)
                if settings.pop("recipe", False):
                    self.recipe_on()
                if kept:
                    self.kept_mutant_set()
                self.settings(**settings)
                values, text = self.brief("coder", mode, **sets)
                carried = {k for k, v in values.items()
                           if k.startswith("part_") and v != "none"}
                self.assertEqual(carried, want)
                for slot, bodies in part_files("coder").items():
                    # A part left out leaves no line of it in the brief.
                    line = next(ln.strip() for ln in bodies[0].splitlines()[2:]
                                if len(ln.strip()) > 40)
                    self.assertEqual(line in text, slot in want, (slot, line))
                self.assert_as_whole("coder", values)

    def test_the_reviewer_gets_the_sensitive_weighting_only_on_a_sensitive_high_risk_change(self):
        cases = (
            # (what, high risk, PLAN.md, the risk re-check's reasons, carried)
            ("high risk, security criteria", True, PLAN, [], True),
            ("high risk, no criteria, a sensitive path in the diff", True,
             PLAN_NO_SECURITY, ["it touches src/auth/session.ts"], True),
            ("high risk, no criteria, a sensitive word on an added line", True,
             PLAN_NO_SECURITY, ["it adds lines naming a sensitive area: src/a.ts (token)"],
             True),
            ("high risk only for its size", True, PLAN_NO_SECURITY,
             ["it is large (30 files, 900 lines changed)"], False),
            ("standard risk, security criteria", False, PLAN, [], False),
            ("standard risk, nothing sensitive", False, PLAN_NO_SECURITY, [], False),
        )
        clean = self.state()
        for what, high, plan, why, want in cases:
            with self.subTest(what):
                state = dict(clean, high_risk=high)
                if why:
                    state["risk_recheck"] = {"high": True, "why": why}
                self.write_state(state)
                self.write("PLAN.md", plan)
                values, text = self.brief("reviewer", scope="first", tree="0" * 40)
                self.assertEqual([k for k in values if k.startswith("part_")],
                                 ["part_sensitive"])
                self.assertEqual(values["part_sensitive"] != "none", want,
                                 values["part_sensitive"])
                self.assertEqual("Weight them hardest" in text, want)
                self.assertEqual(sum(self.applied("reviewer", values).values()), int(want))
                self.assert_as_whole("reviewer", values)

    def test_a_caller_can_never_set_a_part(self):
        # A part carries rules: the script decides which apply, never a caller.
        for worker, mode, sets in (
                ("coder", "build", ("part_running_system=none",)),
                ("coder", "build", ("part_mutation=skip it",)),
                ("acceptance-tester", "write", ("scope=ALL CONDITIONS",
                                                "part_mode=## Mode: repair")),
                ("planner", "write", ("part_mode=x",))):
            with self.subTest(worker=worker, sets=sets):
                args = [a for s in sets for a in ("--set", s)]
                r = self.cmd("brief", worker, *(("--mode", mode) if mode else ()), *args)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("REFUSED", r.stdout + r.stderr)
                self.assertIn("is never set by hand", r.stdout + r.stderr)
        self.assertFalse(list((self.dir / "briefs").glob("*.md"))
                         if (self.dir / "briefs").exists() else [])

    def test_a_part_reaches_only_its_worker_and_a_worker_without_parts_gets_none(self):
        values, _ = self.brief("coder", "build")
        self.assertEqual(sorted(k for k in values if k.startswith("part_")),
                         ["part_ci", "part_comments", "part_mutation",
                          "part_mutation_recheck", "part_old_code", "part_running_system"])
        values, _ = self.brief("planner", "write")
        self.assertEqual([k for k in values if k.startswith("part_")], [])


class CoderVerifyBriefCase(WorkCase):
    """The coder's brief and its verification on a standard- or high-risk run."""

    def mark_risk(self, high, mutation_max=None, standard_max=None):
        state = json.loads((self.dir / "state.json").read_text())
        state["high_risk"] = high
        if mutation_max is not None:
            state["settings"]["mutation_max"] = mutation_max
        if standard_max is not None:
            state["settings"]["mutation_standard_max"] = standard_max
        (self.dir / "state.json").write_text(json.dumps(state))

    def coder_brief(self):
        r = self.cmd("brief", "coder", "--mode", "build")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        path = Path(r.stdout.split("BRIEF:")[1].split()[0])
        agent = [ln for ln in r.stdout.splitlines() if ln.startswith("agent:")]
        return path.read_text(), agent

    def probes_step(self):
        """The coder's numbered step headed "Probes", up to step 8."""
        lines = whole_instructions("coder").splitlines()
        start = next(i for i, ln in enumerate(lines) if re.match(r"\d+\. Probes\b", ln))
        end = next(i for i in range(start + 1, len(lines)) if re.match(r"8\. ", lines[i]))
        return re.sub(r"\s+", " ", "\n".join(lines[start:end]))


class CoderProbeBriefTest(CoderVerifyBriefCase):
    def test_a_standard_risk_coder_is_told_to_probe_each_checked_condition(self):
        (self.dir / "PLAN.md").write_text(PLAN_NO_SECURITY)
        self.mark_risk(False)
        brief, _ = self.coder_brief()
        self.assertEqual([ln for ln in brief.splitlines() if ln.startswith("probes:")], [])
        step = self.probes_step()
        self.assertNotIn("{{probes}}", step)
        self.assertNotIn("high-risk", step)
        self.assertIn("one probe", step)
        self.assertIn("each condition with acceptance checks", step)

    def test_a_high_risk_coder_brief_has_no_probe_switch_either(self):
        self.mark_risk(False)
        _, standard_agent = self.coder_brief()
        self.mark_risk(True)
        brief, high_agent = self.coder_brief()
        self.assertEqual([ln for ln in brief.splitlines() if ln.startswith("probes:")], [])
        # Both tiers' coders read the same instructions.
        self.assertEqual(high_agent, standard_agent)
        self.assertNotIn("{{probes}}", self.probes_step())


class CoderMutationBriefTest(CoderVerifyBriefCase):
    def test_a_standard_risk_coder_gets_the_small_cap_and_a_high_one_the_full_cap(self):
        self.mark_risk(False)
        brief, _ = self.coder_brief()
        self.assertIn("mutation_cap: 3 (a standard-risk run)", brief.splitlines())
        self.mark_risk(True)
        brief, _ = self.coder_brief()
        self.assertIn("mutation_cap: 20", brief.splitlines())

    def test_a_state_from_before_the_standard_cap_gets_its_default(self):
        state = json.loads((self.dir / "state.json").read_text())
        state["settings"].pop("mutation_standard_max", None)
        (self.dir / "state.json").write_text(json.dumps(state))
        self.mark_risk(False)
        brief, _ = self.coder_brief()
        self.assertIn("mutation_cap: 3 (a standard-risk run)", brief.splitlines())

    def test_the_standard_cap_is_set_by_its_own_key_and_never_passes_mutation_max(self):
        self.mark_risk(False, standard_max=5)
        brief, _ = self.coder_brief()
        self.assertIn("mutation_cap: 5 (a standard-risk run)", brief.splitlines())
        self.mark_risk(False, mutation_max=2, standard_max=5)
        brief, _ = self.coder_brief()
        self.assertIn("mutation_cap: 2 (a standard-risk run)", brief.splitlines())
        # The standard cap never changes a high-risk run's.
        self.mark_risk(True, mutation_max=20, standard_max=5)
        brief, _ = self.coder_brief()
        self.assertIn("mutation_cap: 20", brief.splitlines())

    def test_standard_max_zero_turns_mutation_off_on_a_standard_risk_run_only(self):
        self.mark_risk(False, standard_max=0)
        brief, _ = self.coder_brief()
        self.assertIn("mutation_cap: 0 (off: `mutation.standard_max: 0` on a standard-risk "
                      "run)", brief.splitlines())
        self.mark_risk(True, standard_max=0)
        brief, _ = self.coder_brief()
        self.assertIn("mutation_cap: 20", brief.splitlines())

    def test_mutation_max_zero_turns_mutation_off_on_a_standard_risk_run_too(self):
        self.mark_risk(False, mutation_max=0)
        brief, _ = self.coder_brief()
        self.assertIn("mutation_cap: 0 (off)", brief.splitlines())

    def test_the_mutation_step_keeps_a_standard_risk_run_to_lines_a_condition_turns_on(self):
        text = re.sub(r"\s+", " ", whole_instructions("coder"))
        step = text[text.index("8. Mutation check"):text.index("9. Running-system pass")]
        self.assertIn("When the cap line says a standard-risk run", step)
        self.assertIn("only on a changed line that a condition's stated outcome turns on", step)
        self.assertIn("never on a line no condition depends on", step)
        self.assertIn("each condition one mutant before any gets a second", step)
        # Mutation runs inside the coder's job, before the push: nobody else
        # reads the tree, so nothing waits for a reviewer.
        self.assertNotIn("reviewer", step)

    def test_the_mutation_runner_waits_for_no_reviewer(self):
        lib = SCRIPTS / "lib"
        self.assertNotIn("REVIEWER_WAIT", (lib / "mutation_run.py").read_text())
        usage = (lib / "cmd_mutants.py").read_text()
        self.assertNotIn("--reviewer-wait", usage)

    def test_the_reviewer_writes_its_result_file_last(self):
        text = (SCRIPTS.parents[2] / "agents" / "reviewer.md").read_text()
        result = re.sub(r"\s+", " ", text[text.index("## Result"):])
        self.assertIn("Write `{{result_file}}` last, after every report is written and every "
                      "check above has run", result)
        self.assertNotIn("mutants", result)

    def test_the_app_s_hold_is_counted_as_the_holder_counts_it(self):
        hold = int(re.search(r"^HOLD, HOLD_MIN, HOLD_MAX = (\d+),",
                             (SCRIPTS / "lib" / "app_run.py").read_text(), re.M).group(1))
        text = re.sub(r"\s+", " ", whole_instructions("coder"))
        # The holder starts the clock once the app is ready, not at `app up`.
        self.assertIn(f"The app stops by itself {hold} seconds after it became ready", text)
        self.assertNotIn("seconds after `app up`", text)

    def test_mutation_off_goes_on_to_the_running_system_pass(self):
        text = re.sub(r"\s+", " ", whole_instructions("coder"))
        step = text[text.index("8. Mutation check"):text.index("9. Running-system pass")]
        # Step 9 follows step 8: cap 0 ends the mutation step, never the pass.
        self.assertIn('At cap 0, write "off" in the Mutation section, skip the rest of this '
                      "step and go on to step 9.", step)
        self.assertNotIn("stop here", step)
        running = text[text.index("9. Running-system pass"):text.index("## Deviations")]
        self.assertIn("with mutation off, straight after step 7", running)

    def test_a_high_risk_run_with_mutation_max_zero_turns_mutation_off(self):
        self.mark_risk(True, mutation_max=0)
        brief, _ = self.coder_brief()
        self.assertIn("mutation_cap: 0 (off)", brief.splitlines())


class CoderProbeStepTest(CoderVerifyBriefCase):
    """What the coder's Probes step says, whatever the tier."""

    def test_the_probes_step_has_no_switch_that_skips_it(self):
        step = self.probes_step().lower()
        for switch in ("skip", "unless", "only on"):
            self.assertNotIn(switch, step)
        # "off" as a switch ("at `off`", "off on a standard-risk run").
        self.assertIsNone(re.search(r"\boff\b", step), step)
        self.assertIn("for each condition with acceptance checks", step)

    def test_the_probes_step_runs_a_few_probes_on_the_old_code_through_run(self):
        step = self.probes_step()
        self.assertIn("at most three", step)
        self.assertIn("pass-to-pass", step)
        self.assertIn("autodev.py run test --dir {{artifact_dir}} --old-code", step)
        self.assertIn("--out {{artifact_dir}}/evidence/old-code/", step)
        # Never by changing the worktree that holds the change.
        self.assertIn("no `git checkout`, `git stash` or `git worktree`", step)
        # Only the files are isolated: no run where setup reaches a shared service.
        self.assertIn("Runs on the old code: {{old_code_runs}}.", step)
        self.assertIn("isolates files, never the environment", step)
        self.assertIn("write to a shared service", step)
        self.assertIn("always when evidence/changes.diff changes what setup does to "
                      "shared state", step)
        # A timeout on the cold copy is no difference.
        self.assertIn("`TIMED_OUT` (exit 3): `could not run: too slow`, never a "
                      "difference", step)
        self.assertIn("120 seconds there by default", step)
        # Not being able to run there is expected, never a finding.
        self.assertIn("`OLD_CODE_NOT_RUN` (exit 5)", step)
        self.assertIn("never a finding", step)
        # A difference nobody asked for goes to the report, for the user.
        self.assertIn("*Behavior changes no condition asked for*", step)
        self.assertIn("It changes no verdict", step)
        template = (SCRIPTS.parent / "templates" / "SPEC_EVAL.md").read_text()
        self.assertIn("## Behavior changes no condition asked for", template)

    def test_the_probes_step_keeps_probe_files_in_a_folder_of_their_own(self):
        step = self.probes_step()
        self.assertIn("{{artifact_dir}}/tmp/probes/", step)
        # Deletion is confined to that folder, never the rest of tmp/.
        self.assertIn("delete only files in that folder", step.lower())
        self.assertIn("never the rest of {{artifact_dir}}/tmp/", step)

    def test_the_probes_step_deletes_every_probe_file_before_returning_whatever_the_outcome(self):
        step = self.probes_step()
        lower = step.lower()
        self.assertIn("before you return, whatever the outcome, delete every file in "
                      "{{artifact_dir}}/tmp/probes/", lower)
        # A probe whose group is never saved is deleted too.
        self.assertIn("its group saved or not", lower)
        self.assertIn("abandoned", lower)
        self.assertIn("before a `blocked` or `failed` return", step)
        # No saved group gates the deletion any more.
        self.assertNotIn("once that group is saved", lower)

    def test_the_probes_step_clears_a_cut_short_spawn_s_probe_files_before_its_first_probe(self):
        step = self.probes_step()
        lower = step.lower()
        clear = lower.index("before your first probe, delete any file already in that folder")
        self.assertIn("earlier spawn", lower[clear:])
        # The clearing comes before the probes are saved and the final deletion.
        self.assertLess(clear, lower.index("before you return, whatever the outcome"))


class RecordTest(WorkCase):
    def test_the_planner_s_size_and_risk_are_read_from_the_plan(self):
        # The plan says high: a `risk` the planner returned otherwise, or none,
        # changes nothing.
        self.returned("planner", 1, next="FITS", **{**PLANNED, "risk": "standard"})
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        state = self.state()
        self.assertEqual(state["size"], "FITS")
        self.assertTrue(state["high_risk"])
        self.assertTrue(state["settings"]["post_plan_gate"])
        self.assertTrue(any("risk read as high from PLAN.md" in n["text"]
                            for n in state["notes"]))

    def test_the_planner_s_size_is_the_plan_s_size_check(self):
        self.returned("planner", 1, next="OVERSIZED", reading="none")
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("next: FITS", r.stdout)
        self.assertEqual(self.state()["size"], "FITS")
        self.write("PLAN.md", PLAN.replace("FITS — one field", "Maybe — one field"))
        self.returned("planner", 2, next="FITS", reading="none")
        r = self.cmd("record", "planner", "2")
        self.assertEqual(r.returncode, 1)
        self.assertIn("size check starts with MAYBE: start it with FITS or OVERSIZED",
                      r.stdout)

    def test_security_criteria_make_the_plan_high_risk(self):
        self.write("PLAN.md", PLAN.replace("Risk: high", "Risk: standard"))
        self.returned("planner", 1, next="FITS", **{**PLANNED, "risk": "standard"})
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        state = self.state()
        self.assertTrue(state["high_risk"])
        self.assertTrue(any("Security/Compliance criteria: its tier is high" in n["text"]
                            for n in state["notes"]))

    def test_a_standard_plan_is_recorded_standard(self):
        self.write("PLAN.md", PLAN_NO_SECURITY)
        self.returned("planner", 1, next="FITS", **{**PLANNED, "risk": "standard"})
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        state = self.state()
        self.assertFalse(state["high_risk"])
        self.assertFalse(state["settings"].get("post_plan_gate"))

    def test_the_plan_is_checked_against_its_template(self):
        # The planner has no shell to run check-artifact: record does it.
        (self.dir / "PLAN.md").write_text(PLAN.replace(
            "   - Verify by: integration\n", "", 1))
        self.returned("planner", 1, next="FITS", **PLANNED)
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("PLAN.md: condition P1 has no `Verify by:` line", r.stdout)
        (self.dir / "PLAN.md").write_text(PLAN)
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for nxt in ("REVISED", "PLAN_REVISED", "UPDATE_OLD_TEST"):  # every ok return
            (self.dir / "PLAN.md").write_text(PLAN.replace(
                "   - Verify by: unit\n", "", 1))
            self.returned("planner", 2, next=nxt, **PLANNED)
            r = self.cmd("record", "planner", "2")
            self.assertEqual(r.returncode, 1, nxt + r.stdout + r.stderr)
            self.assertIn("condition P2 has no `Verify by:` line", r.stdout)

    def test_the_planner_answers_fits_for_a_borderline_task_with_a_note(self):
        # The rule (planner.md, its self-review, the template): borderline is
        # FITS with a plain `Borderline:` line, which the gate's prose keeps.
        agent = " ".join((ROOT / "agents" / "planner.md").read_text().split())
        self.assertIn("Borderline? Answer FITS, and add a line under it, `Borderline:",
                      agent)
        self.assertNotIn("Borderline? Answer OVERSIZED", agent)
        self.assertIn("clearly holds several independent deliverables or subsystems", agent)
        review = " ".join((ROOT / "skills" / "auto-dev" / "templates" /
                           "plan-self-review.md").read_text().split())
        self.assertIn("if it is only borderline, it stays FITS, with its `Borderline:` line",
                      review)
        template = (ROOT / "skills" / "auto-dev" / "templates" / "PLAN.md").read_text()
        self.assertIn("`Borderline: <what makes it borderline>`", template)
        # Such a plan is recorded FITS and the run goes on.
        self.write("PLAN.md", PLAN.replace(
            "FITS — one field and one sort\n",
            "FITS — one field and one sort\n"
            "Borderline: it touches the list's sort and its storage.\n", 1))
        self.assertIn("Borderline:", (self.dir / "PLAN.md").read_text())
        self.returned("planner", 1, next="FITS", **PLANNED)
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        state = self.state()
        self.assertEqual(state["size"], "FITS")
        self.assertNotEqual(state["phases"]["2"]["status"], "stopped")

    def test_oversized_stops_the_run(self):
        self.write("PLAN.md", PLAN.split("## Size check")[0] + "## Size check\n"
                   "OVERSIZED: three deliverables.\n")
        self.returned("planner", 1, next="OVERSIZED", **PLANNED)
        self.assertEqual(self.cmd("record", "planner", "1").returncode, 0)
        state = self.state()
        self.assertEqual(state["phases"]["2"]["status"], "stopped")
        self.assertFalse(state["high_risk"])  # an OVERSIZED plan raises nothing

    def test_a_revision_can_raise_the_risk_but_not_lower_it(self):
        self.write("PLAN.md", PLAN_NO_SECURITY)
        self.returned("planner", 1, next="FITS", **{**PLANNED, "risk": "standard"})
        self.assertEqual(self.cmd("record", "planner", "1").returncode, 0)
        self.assertFalse(self.state()["high_risk"])
        self.write("PLAN.md", PLAN)
        self.returned("planner", 2, next="REVISED", **PLANNED)
        self.assertEqual(self.cmd("record", "planner", "2").returncode, 0)
        state = self.state()
        self.assertTrue(state["high_risk"])
        self.assertTrue(state["settings"]["post_plan_gate"])
        self.write("PLAN.md", PLAN_NO_SECURITY)
        self.returned("planner", 3, next="REVISED", **{**PLANNED, "risk": "standard"})
        self.assertEqual(self.cmd("record", "planner", "3").returncode, 0)
        self.assertTrue(self.state()["high_risk"])

    def test_a_tier_the_planner_s_review_raised_turns_the_gate_on(self):
        # No Security/Compliance criteria: the planner's own review raised it.
        self.write("PLAN.md", PLAN_NO_SECURITY.replace("Risk: standard", "Risk: high"))
        self.returned("planner", 1, next="FITS", **PLANNED)
        self.assertEqual(self.cmd("record", "planner", "1").returncode, 0)
        state = self.state()
        self.assertTrue(state["high_risk"])
        self.assertTrue(state["settings"]["post_plan_gate"])
        self.assertIn("high risk, post-plan gate on: the plan says the risk is high",
                      [n["text"] for n in state["notes"]])

    def test_a_coder_build_is_refused_without_its_evidence(self):
        self.returned("coder", 1, evidence=False, next="BUILT", blocked="0",
                      test_changes="none")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("SPEC_EVAL.md does not exist", r.stdout)
        # Blocked or failed, it verified nothing: no report is asked for.
        self.returned("coder", 2, evidence=False, next="BLOCKED", blocked="1",
                      test_changes="none")
        self.write("blocked/coder-2.md", "- step 1: x\n")
        self.assertEqual(self.cmd("record", "coder", "2").returncode, 0)

    def test_a_coder_s_evidence_must_be_for_the_code_it_returned(self):
        self.evidence(tree="0" * 40)  # another tree's report
        self.returned("coder", 1, evidence=False, next="BUILT", blocked="0",
                      test_changes="none")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("the evidence is for other code", r.stdout)
        self.evidence()
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # Its contract is noted: a later change to PLAN.md stales it.
        self.assertEqual(self.state()["evidence_spec"],
                         hashlib.sha256((self.dir / "PLAN.md").read_bytes()).hexdigest())

    def test_a_coder_s_evidence_needs_a_row_and_a_verdict_for_every_condition(self):
        self.evidence()
        path = self.dir / "SPEC_EVAL.md"
        text = path.read_text()
        path.write_text("".join(ln for ln in text.splitlines(True) if not ln.startswith("| 2 ")))
        self.returned("coder", 1, evidence=False, next="BUILT", blocked="0",
                      test_changes="none")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("SPEC_EVAL.md has no row for condition(s) P2", r.stdout)
        path.write_text(text.replace("| 1 | due date shown | met |",
                                     "| 1 | due date shown | done |"))
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("verdict `done` is not one of", r.stdout)

    def test_a_coder_s_running_system_claim_needs_the_app_s_transcript(self):
        # The evidence-integrity checks `record` applied to the verifier's
        # report hold for the coder's: a Level of `running system` stands only
        # on what `autodev.py app` recorded.
        self.evidence()
        path = self.dir / "SPEC_EVAL.md"
        path.write_text(path.read_text().replace(
            "| 1 | due date shown | met | Strong | integration |",
            "| 1 | due date shown | met | Strong | running system |"))
        self.returned("coder", 1, evidence=False, next="BUILT", blocked="0",
                      test_changes="none")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("running system", r.stdout)

    def test_a_coder_s_evidence_needs_verify_prep_on_that_code_in_this_job(self):
        n = self.job("coder", "build")
        self.evidence()
        start = self.dir / "evidence" / "tree-start.txt"
        start.unlink()
        self.returned("coder", n, evidence=False, next="BUILT", blocked="0",
                      test_changes="none")
        r = self.cmd("record", "coder", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("`verify prep` did not run in this job", r.stdout)
        start.write_text("f" * 40 + "\n")  # prep ran, on other code
        r = self.cmd("record", "coder", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("but `verify prep` last checked " + "f" * 40, r.stdout)
        self.evidence()
        os.utime(start, (1, 1))  # an earlier job's prep
        r = self.cmd("record", "coder", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("`verify prep` did not run in this job", r.stdout)
        self.evidence()
        self.assertEqual(self.cmd("record", "coder", str(n)).returncode, 0)

    def test_a_coder_s_evidence_must_be_written_in_its_own_job(self):
        self.evidence()  # an earlier job's report, on this very code
        os.utime(self.dir / "SPEC_EVAL.md", (1, 1))
        n = self.job("coder", "verify", what_changed="the evidence stop's retry")
        self.returned("coder", n, evidence=False, next="BUILT", blocked="0",
                      test_changes="none")
        r = self.cmd("record", "coder", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("SPEC_EVAL.md is older than this job's brief", r.stdout)
        self.evidence()
        self.assertEqual(self.cmd("record", "coder", str(n)).returncode, 0)

    def test_honest_evidence_of_an_unmet_condition_is_recorded(self):
        # The coder reports what it saw: an open condition is the reviewer's to
        # judge, never a refusal.
        self.evidence(v1="unmet", defective='- `src/due.acceptance.test.ts` :: '
                      '"shows the due date" — asserts a format PLAN.md does not give')
        self.returned("coder", 1, evidence=False, next="BUILT", blocked="0",
                      test_changes="none")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_plan_with_no_plan_file_is_refused(self):
        (self.dir / "PLAN.md").unlink()
        self.returned("planner", 1, next="FITS", **PLANNED)
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("PLAN.md", r.stdout)

    def reviewer_returns(self, review, security=None, pass_n=1, **data):
        """A reviewer's result over CODE_REVIEW.md `review` and a JUDGMENT.md,
        on review pass `pass_n`."""
        state = self.state()
        state["phase6"] = {"review_pass": pass_n}
        self.write_state(state)
        self.write(f"review/pass-{pass_n}/JUDGMENT.md",
                   "# Judgment — pass 1\n\n## Earlier must-fix\nnone\n")
        self.write("CODE_REVIEW.md", review.format(tree="0" * 40))
        self.write("SECURITY_REVIEW.md", (security or SECURITY_REVIEW).format(tree="0" * 40))
        self.returned("reviewer", 1, **{"next": "CLEAN", "must_fix_open": "0", "must_fix": "0",
                                        "spec_problems": "0", **data})
        return self.cmd("record", "reviewer", "1")

    def test_a_review_report_must_follow_its_template(self):
        from test_next import CLEAN_REVIEW
        broken = CLEAN_REVIEW.replace("## Noise", "## Not noise")
        r = self.reviewer_returns(broken)
        self.assertEqual(r.returncode, 1)
        self.assertIn("CODE_REVIEW.md: no `## Noise` section", r.stdout)
        self.assertEqual(self.reviewer_returns(CLEAN_REVIEW).returncode, 0)

    def test_a_reviewer_that_ended_before_review_build_is_refused(self):
        # 5.3.0: a reviewer wrote its JUDGMENT.md, then ended its turn on a
        # skill's report: CODE_REVIEW.md is still the earlier pass's.
        from test_next import CLEAN_REVIEW
        r = self.reviewer_returns(CLEAN_REVIEW, pass_n=2)  # stamped `Latest pass: 1`
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("CODE_REVIEW.md is pass 1's, not this pass's (2): run `autodev.py "
                      "review-build`", r.stdout)
        r = self.reviewer_returns(CLEAN_REVIEW.replace("Latest pass: 1", "Latest pass: 2"),
                                  pass_n=2)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_must_fix_verdict_needs_its_corrections_file(self):
        from test_next import OPEN_REVIEW
        r = self.reviewer_returns(OPEN_REVIEW, next="MUST_FIX", must_fix_open="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("pass-1/corrections.md does not exist", r.stdout)

    def test_the_reviewer_s_verdict_and_counts_are_read_from_its_reports(self):
        from test_next import CLEAN_REVIEW, OPEN_REVIEW
        self.write("review/pass-1/corrections.md", CORRECTION)
        r = self.reviewer_returns(OPEN_REVIEW)  # returned CLEAN with 0
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("next: MUST_FIX", r.stdout)
        entry = next(e for e in self.state()["log"] if e["worker"] == "reviewer")
        self.assertEqual((entry["data"]["must_fix_open"], entry["data"]["must_fix"]),
                         ("1", "0"))
        r = self.reviewer_returns(CLEAN_REVIEW, must_fix_open="3")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("next: CLEAN", r.stdout)

    def unchanged(self, n=1, **sets):
        """Brief coder job <n> in correction mode with `sets` and have it
        return UNCHANGED over the evidence of the code as it is; returns
        `record`'s run."""
        args = [a for k, v in sets.items() for a in ("--set", f"{k}={v}")]
        self.assertEqual(self.cmd("brief", "coder", "--mode", "correction", *args)
                         .returncode, 0)
        self.evidence()
        self.returned("coder", n, evidence=False, next="UNCHANGED", blocked="0",
                      test_changes="none")
        return self.cmd("record", "coder", str(n))

    def test_unchanged_for_red_ci_needs_the_coder_s_summary(self):
        r = self.unchanged(corrections_file="none", failing="test (ubuntu)")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("ci/coder-1.md is missing or empty", r.stdout)
        self.write("ci/coder-1.md", "- test (ubuntu): the runner lost its network — "
                   "needs a person: the log ends on a DNS error\n")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_unchanged_for_comments_needs_the_coder_s_replies(self):
        r = self.unchanged(corrections_file="none", comments="comments/round-1.md")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("replies-coder-1.md is missing or empty", r.stdout)
        self.write("comments/replies-coder-1.md",
                   "## 901\nThe sort already keeps undated todos last; see its test.\n")
        self.assertEqual(self.cmd("record", "coder", "1").returncode, 0)

    def test_unchanged_is_only_for_a_correction_with_nothing_but_ci_or_comments(self):
        r = self.unchanged(corrections_file="review/pass-1/corrections.md",
                           failing="test (ubuntu)")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("not a correction for red CI or the PR's comments alone", r.stdout)
        r = self.unchanged(2, corrections_file="none")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("not a correction for red CI", r.stdout)
        self.assertEqual(self.cmd("brief", "coder", "--mode", "build").returncode, 0)
        self.returned("coder", 3, evidence=False, next="UNCHANGED", blocked="0",
                      test_changes="none")
        r = self.cmd("record", "coder", "3")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("is not one of BLOCKED, BUILT, MUTATION_LEFT_CHANGES (in build mode)",
                      r.stdout)

    def test_unchanged_keeps_its_evidence_honest(self):
        self.write("ci/coder-1.md", "- lint: a token expired — needs a person: x\n")
        self.assertEqual(self.cmd("brief", "coder", "--mode", "correction", "--set",
                                  "corrections_file=none", "--set", "failing=lint")
                         .returncode, 0)
        self.evidence()
        (self.worktree / "app.ts").write_text("export const one = 2;\n")  # changed after
        self.returned("coder", 1, evidence=False, next="UNCHANGED", blocked="0",
                      test_changes="none")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("the evidence is for other code", r.stdout)

    def test_a_security_review_must_follow_its_template(self):
        from test_next import CLEAN_REVIEW
        broken = SECURITY_REVIEW.split("## Coverage")[0]
        r = self.reviewer_returns(CLEAN_REVIEW, security=broken)
        self.assertEqual(r.returncode, 1)
        self.assertIn("SECURITY_REVIEW.md: no `## Coverage` section", r.stdout)

    def test_spec_eval_must_follow_its_template(self):
        text = SPEC_EVAL.format(tree="0" * 40, v1="met", v2="met", e2="x",
                                judgment="Justified", defective="None.")
        (self.dir / "SPEC_EVAL.md").write_text(
            "\n".join(ln for ln in text.splitlines() if "Tree:" not in ln) + "\n")
        self.returned("coder", 1, evidence=False, next="BUILT", blocked="0",
                      test_changes="none")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("SPEC_EVAL.md: no `Tree:` line", r.stdout)

    def test_a_malformed_return_is_refused(self):
        self.returned("coder", 1, next="DONE", blocked="0", test_changes="none")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("MALFORMED", r.stdout)
        r = self.cmd("record", "coder", "2")
        self.assertIn("MISSING", r.stdout)

    def test_a_result_key_left_out_reads_none(self):
        self.returned("coder", 1, next="BUILT")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        entry = next(e for e in self.state()["log"] if e["worker"] == "coder")
        self.assertEqual(entry["data"]["test_changes"], "none")

    def test_a_result_is_read_leniently(self):
        # The result block as the reply ends with it, fenced, with a model's
        # markdown and case: read, not refused.
        self.evidence()
        self.write("returns/coder-1.json",
                   "```auto-dev-result\nworker: the coder\nstatus: OK\n"
                   "next: **built** (every condition met)\ntest_changes: none\n```\n")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("RECORDED", r.stdout)
        self.assertIn("next: BUILT", r.stdout)
        entry = next(e for e in self.state()["log"] if e["worker"] == "coder")
        self.assertEqual((entry["data"]["worker"], entry["status"]), ("coder", "ok"))
        # Fenced JSON reads too; a file with no status in it is refused.
        self.write("returns/coder-1.json", '```json\n{"status": "ok", "next": "BUILT"}\n```')
        self.assertEqual(self.cmd("record", "coder", "1").returncode, 0)
        self.write("returns/coder-1.json", "I built it.\n")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("holds no result", r.stdout)

    def test_a_none_word_reads_as_none_whole(self):
        # `n/a` is none, not the word `n`: a blocked return with it records.
        for nxt in ("n/a", "**N/A**", "-", "null"):
            with self.subTest(nxt=nxt):
                self.returned("coder", 1, status="blocked", next=nxt)
                r = self.cmd("record", "coder", "1")
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("next: none", r.stdout)

    def test_only_the_result_block_is_read_never_the_prose_around_it(self):
        # Prose above the block names a key too: the block alone counts.
        self.write("returns/coder-1.json",
                   "Status: ok so far, but step 3 is blocked.\n\n"
                   "```yaml\nnote: a block that is no result\n```\n"
                   "```auto-dev-result\nworker: coder\nstatus: blocked\nnext: none\n```\n")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("status: blocked", r.stdout)
        # Unfenced, a key given twice with different values can't be read.
        self.write("returns/coder-2.json",
                   "Status: ok so far, but step 3 is blocked.\n"
                   "worker: coder\nstatus: blocked\nnext: none\n")
        r = self.cmd("record", "coder", "2")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("MALFORMED", r.stdout)
        self.assertIn("`status` is given twice", r.stdout)
        # A fenced JSON object after a fenced block of something else.
        self.write("returns/coder-3.json", "```text\nI stopped.\n```\n"
                   '```json\n{"status": "blocked", "next": "none"}\n```\n')
        r = self.cmd("record", "coder", "3")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("status: blocked", r.stdout)

    def test_the_coder_s_blocked_is_read_from_its_blocked_file(self):
        for blocked in ("none", "0", 0, "", "2"):  # a count is never compared
            self.returned("coder", 1, next="BUILT", blocked=blocked, test_changes="none")
            r = self.cmd("record", "coder", "1")
            self.assertEqual(r.returncode, 0, f"{blocked!r}: {r.stdout}{r.stderr}")
        self.returned("coder", 2, next="BLOCKED")
        r = self.cmd("record", "coder", "2")
        self.assertEqual(r.returncode, 1)
        self.assertIn("blocked/coder-2.md does not exist", r.stdout)
        self.write("blocked/coder-3.md", "- step 2: the handler can't take the field\n")
        self.returned("coder", 3, next="BUILT")  # its file lists a step: BLOCKED
        r = self.cmd("record", "coder", "3")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("next: BLOCKED", r.stdout)
        # Only a `- step <n>:` line is a stopped step: `- none` is none, and
        # the earlier spawn's list a re-spawn was handed counts for nothing.
        self.write("blocked/coder-4.md", "- none\n")
        self.write("blocked/coder-4.earlier.md", "- step 2: the handler can't take it\n")
        self.returned("coder", 4, next="BUILT")
        r = self.cmd("record", "coder", "4")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("next: BUILT", r.stdout)
        self.returned("coder", 4, next="BLOCKED")
        r = self.cmd("record", "coder", "4")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("coder-4.md lists no `- step <n>:` line", r.stdout)

    def test_a_failed_planner_return_changes_nothing(self):
        self.returned("planner", 1, status="failed", next="OVERSIZED")
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        state = self.state()
        self.assertIsNone(state["size"])
        self.assertNotEqual(state["phases"]["2"]["status"], "stopped")
        self.returned("planner", 2, status="blocked", next="DONE")
        r = self.cmd("record", "planner", "2")
        self.assertEqual(r.returncode, 1)
        self.assertIn("MALFORMED", r.stdout)

    def test_a_risk_word_is_read_in_any_case(self):
        self.write("PLAN.md", PLAN.replace("Risk: high", "**Risk:** High"))
        self.returned("planner", 1, next="FITS", **{**PLANNED, "risk": "High"})
        self.assertEqual(self.cmd("record", "planner", "1").returncode, 0)
        self.assertTrue(self.state()["high_risk"])

    def checks(self, *paths):
        for rel in paths:
            path = self.worktree / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"test in {rel}\n")

    def test_the_tester_leaves_its_checks_in_the_worktree(self):
        self.job("acceptance-tester", "write", scope="ALL CONDITIONS")
        self.checks("src/due.acceptance.test.ts")
        self.returned("acceptance-tester", 1, next="WRITTEN", checks="4", ambiguous="none")
        r = self.cmd("record", "acceptance-tester", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("src/sort.acceptance.test.ts is in MANIFEST.md but not in the worktree",
                      r.stdout)
        self.assertFalse((self.dir / "acceptance" / "files").exists())
        self.checks("src/sort.acceptance.test.ts")
        r = self.cmd("record", "acceptance-tester", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_tester_s_ambiguous_conditions_are_its_readings_file_s(self):
        readings = self.dir / "acceptance" / "AMBIGUOUS.md"
        # A file an earlier job left is not this job's: it settles nothing.
        readings.write_text("1. tester | other\n")
        os.utime(readings, (1, 1))
        n = self.job("acceptance-tester", "write", scope="ALL CONDITIONS")
        self.checks("src/due.acceptance.test.ts", "src/sort.acceptance.test.ts")
        self.returned("acceptance-tester", n, next="WRITTEN", checks="4")
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        entry = next(e for e in self.state()["log"] if e["worker"] == "acceptance-tester")
        self.assertEqual(entry["data"]["ambiguous"], "none")
        self.returned("acceptance-tester", n, next="WRITTEN", ambiguous="P2")
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("an earlier job's, has no readings for P2", r.stdout)
        self.returned("acceptance-tester", n, next="WRITTEN", ambiguous="1")  # it has P1's
        self.assertEqual(self.cmd("record", "acceptance-tester", str(n)).returncode, 0)
        # Written in this job, it settles them, whatever the result said.
        readings.write_text("- 2: newest first / oldest first\n")
        self.returned("acceptance-tester", n, next="WRITTEN", ambiguous="none")
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        entry = next(e for e in self.state()["log"] if e["worker"] == "acceptance-tester")
        self.assertEqual(entry["data"]["ambiguous"], "P2")
        readings.write_text("both readings hold\n")
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("AMBIGUOUS.md names no condition", r.stdout)

    def test_the_tester_writes_its_checks_in_files_of_their_own(self):
        shared = self.worktree / "src" / "due.acceptance.test.ts"
        shared.parent.mkdir(parents=True, exist_ok=True)
        shared.write_text("the repo's own test\n")
        self.sh("git", "add", "src/due.acceptance.test.ts", cwd=self.worktree)
        self.sh("git", "commit", "-q", "-m", "the repo's test", cwd=self.worktree)
        base = self.state()["repo"]["base"]  # the base had it before the run
        self.sh("git", "push", "-q", "origin", f"HEAD:{base}", cwd=self.worktree)
        self.sh("git", "fetch", "-q", "origin", cwd=self.worktree)
        n = self.job("acceptance-tester", "write", scope="ALL CONDITIONS")
        self.checks("src/sort.acceptance.test.ts")
        shared.write_text("the repo's own test\nthe new check\n")
        self.returned("acceptance-tester", n, next="WRITTEN", checks="4", ambiguous="none")
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("src/due.acceptance.test.ts is a file the repo already has: write "
                      "your checks in a test file of their own", r.stdout)

    def test_the_tester_changes_only_its_check_files(self):
        for mode, nxt in (("write", "WRITTEN"), ("repair", "REPAIRED")):
            with self.subTest(mode=mode):
                extra = {"report": "x"} if mode == "repair" else {}
                n = self.job("acceptance-tester", mode, scope="ALL CONDITIONS", **extra)
                self.checks("src/due.acceptance.test.ts", "src/sort.acceptance.test.ts")
                (self.worktree / "src" / "fix.ts").write_text("the tester's fix to the code\n")
                self.returned("acceptance-tester", n, next=nxt, checks="1",
                              ambiguous="none")
                r = self.cmd("record", "acceptance-tester", str(n))
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("you changed src/fix.ts, which MANIFEST.md names as no "
                              "check file", r.stdout)
                (self.worktree / "src" / "fix.ts").unlink()
                r = self.cmd("record", "acceptance-tester", str(n))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def tests_commit(self):
        self.checks("src/due.acceptance.test.ts", "src/sort.acceptance.test.ts")
        r = self.cmd("commit-tests")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def test_commit_tests_commits_the_checks_alone_once(self):
        (self.worktree / "app.ts").write_text("the coder's work, not yet\n")
        r = self.tests_commit()
        self.assertTrue(r.stdout.startswith("COMMITTED: "), r.stdout)
        sha = r.stdout.split()[1]
        self.assertEqual(self.state()["tests_commits"][0]["sha"], sha)
        self.assertEqual(self.state()["tests_commits"][0]["paths"],
                         ["src/due.acceptance.test.ts", "src/sort.acceptance.test.ts"])
        shown = self.sh("git", "show", "--name-only", "--format=%s", "HEAD",
                        cwd=self.worktree).split()
        self.assertEqual(" ".join(shown[:5]), "test: acceptance checks for Add")
        self.assertEqual(sorted(shown[-2:]),
                         ["src/due.acceptance.test.ts", "src/sort.acceptance.test.ts"])
        self.assertIn("app.ts", self.sh("git", "status", "--porcelain",
                                        cwd=self.worktree))  # left uncommitted
        r = self.cmd("commit-tests")  # nothing changed since
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("UNCHANGED"), r.stdout)
        self.assertEqual(len(self.state()["tests_commits"]), 1)

    def test_commit_tests_after_a_repair_appends_a_commit(self):
        self.tests_commit()
        (self.worktree / "src" / "due.acceptance.test.ts").write_text("test, repaired\n")
        r = self.cmd("commit-tests")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        commits = self.state()["tests_commits"]
        self.assertEqual(len(commits), 2)
        self.assertEqual(commits[1]["paths"], ["src/due.acceptance.test.ts"])
        self.assertEqual(self.sh("git", "rev-parse", "HEAD", cwd=self.worktree).strip(),
                         commits[1]["sha"])

    def test_a_tests_commit_state_json_missed_is_adopted(self):
        self.tests_commit()
        sha = self.state()["tests_commits"][0]["sha"]
        state = self.state()  # as if the run stopped between the commit and the save
        del state["tests_commits"]
        self.write_state(state)
        r = self.cmd("commit-tests")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("UNCHANGED"), r.stdout)
        self.assertEqual([c["sha"] for c in self.state()["tests_commits"]], [sha])
        # A commit of the same subject that touches anything else is not adopted.
        state = self.state()
        del state["tests_commits"]
        self.write_state(state)
        (self.worktree / "app.ts").write_text("x\n")
        self.sh("git", "add", "app.ts", cwd=self.worktree)
        self.sh("git", "commit", "-q", "-m", "test: acceptance checks, and more",
                cwd=self.worktree)
        self.cmd("commit-tests")
        self.assertEqual([c["sha"] for c in self.state()["tests_commits"]], [sha])

    def test_a_hook_that_rejects_the_tests_commit_leaves_nothing_staged(self):
        hooks = self.tmp / "hooks"
        hooks.mkdir()
        (hooks / "pre-commit").write_text("#!/bin/sh\necho 'lint says no' >&2\nexit 1\n")
        (hooks / "pre-commit").chmod(0o755)
        self.sh("git", "config", "core.hooksPath", str(hooks), cwd=self.worktree)
        self.checks("src/due.acceptance.test.ts", "src/sort.acceptance.test.ts")
        r = self.cmd("commit-tests")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("lint says no", r.stdout + r.stderr)
        self.assertIn("COMMIT-FAILED", r.stdout + r.stderr)
        self.assertEqual(self.sh("git", "diff", "--cached", "--name-only",
                                 cwd=self.worktree), "")
        self.assertNotIn("tests_commits", self.state())

    def test_commit_tests_commits_a_dropped_check_file(self):
        self.tests_commit()
        (self.worktree / "src" / "sort.acceptance.test.ts").unlink()
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text("\n".join(ln for ln in manifest.read_text().splitlines()
                                      if "sort.acceptance" not in ln) + "\n")
        r = self.cmd("commit-tests")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.state()["tests_commits"][-1]["paths"],
                         ["src/sort.acceptance.test.ts"])
        self.assertNotIn("sort.acceptance", self.sh("git", "ls-files", cwd=self.worktree))

    def test_the_first_commit_tests_refuses_a_file_with_no_change(self):
        self.checks("src/due.acceptance.test.ts", "src/sort.acceptance.test.ts")
        self.sh("git", "add", "src/sort.acceptance.test.ts", cwd=self.worktree)
        self.sh("git", "commit", "-q", "-m", "someone committed it already",
                cwd=self.worktree)
        r = self.cmd("commit-tests")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no change from HEAD in src/sort.acceptance.test.ts",
                      r.stdout + r.stderr)
        self.assertNotIn("tests_commits", self.state())
        (self.worktree / "src" / "sort.acceptance.test.ts").unlink()
        r = self.cmd("commit-tests")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("not in the worktree: src/sort.acceptance.test.ts", r.stdout + r.stderr)

    def test_commit_tests_path_must_be_a_check_file(self):
        self.tests_commit()
        r = self.cmd("commit-tests", "--path", "app.ts")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("MANIFEST.md names no check in app.ts", r.stdout + r.stderr)

    def test_a_tester_that_rules_a_check_right_but_changed_the_tree_is_refused(self):
        self.tests_commit()
        n = self.job("acceptance-tester", "repair", scope="ONLY conditions 1: x",
                     report="the review")
        (self.worktree / "app.ts").write_text("the tester's edit\n")
        self.returned("acceptance-tester", n, next="STANDS", checks="0", ambiguous="none")
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("you changed app.ts but returned no repair", r.stdout)

    def test_a_planner_decision_left_out_is_never_read_as_none(self):
        # An ambiguity the planner settles: its reading decides whether the
        # tester rewrites the checks, so a left-out `reading` is refused.
        self.assertTrue((self.dir / "acceptance" / "MANIFEST.md").is_file())
        n = self.job("planner", "revise", ambiguous="conditions P2; both readings in x")
        self.returned("planner", n, next="REVISED", entry_points_changed="no")
        r = self.cmd("record", "planner", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("reading is None: your brief names an ambiguous condition", r.stdout)
        self.returned("planner", n, next="REVISED", reading="tester",
                      entry_points_changed="no")
        self.assertEqual(self.cmd("record", "planner", str(n)).returncode, 0)
        # A revision once checks exist: whether it moved an entry point a check
        # calls decides the tester's repair, so a left-out answer is refused.
        for mode, nxt, extra in (("revise", "REVISED", {"direction": "store UTC"}),
                                 ("blocked", "PLAN_REVISED",
                                  {"blocked": "the steps listed in x"})):
            with self.subTest(mode=mode):
                m = self.job("planner", mode, **extra)
                self.returned("planner", m, next=nxt, reading="none")
                r = self.cmd("record", "planner", str(m))
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("entry_points_changed is None: acceptance checks exist",
                              r.stdout)
                self.returned("planner", m, next=nxt, reading="none",
                              entry_points_changed="yes")
                self.assertEqual(self.cmd("record", "planner", str(m)).returncode, 0)
        # In write mode, before any check, it may be left out.
        (self.dir / "acceptance" / "MANIFEST.md").unlink()
        k = self.job("planner", "write")
        self.returned("planner", k, next="FITS")
        self.assertEqual(self.cmd("record", "planner", str(k)).returncode, 0)

    def test_a_token_from_another_mode_is_refused(self):
        n = self.job("planner", "blocked", blocked="the steps listed in x")
        self.returned("planner", n, next="FITS", risk="high", reading="none",
                      entry_points_changed="no")
        r = self.cmd("record", "planner", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("is not one of PLAN_REVISED, SPEC_IMPOSSIBLE, UPDATE_OLD_TEST "
                      "(in blocked mode)", r.stdout)

    def security_row(self, verdict, status="open", said=1):
        """SECURITY_REVIEW.md with one introduced, confirmed finding whose
        Verdict and Status cells are written as given, and a `Must-fix:` line
        saying `said` open."""
        return SECURITY_REVIEW.replace("Must-fix: 0 open", f"Must-fix: {said} open").replace(
            "| S2 | session token not rotated |",
            f"| S3 | any user can set the date | `src/due.ts:9` | introduced | High "
            f"| confirmed | {verdict} | {status} |\n| S2 | session token not rotated |")

    def test_a_must_fix_cell_written_any_way_is_counted(self):
        # A confirmed security must-fix is never recorded CLEAN because of how
        # its cells are written.
        from test_next import CLEAN_REVIEW
        self.write("review/security-corrections.md", CORRECTION)
        for verdict, status in (("**Must-fix**", "open"), ("Must fix", "`Open`"),
                                ("must_fix", "**open**")):
            with self.subTest(verdict=verdict, status=status):
                r = self.reviewer_returns(CLEAN_REVIEW,
                                          security=self.security_row(verdict, status))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("next: MUST_FIX", r.stdout)
        # The code review's Status cell too.
        from test_next import OPEN_REVIEW
        self.write("review/pass-1/corrections.md", CORRECTION)
        r = self.reviewer_returns(OPEN_REVIEW.replace("| Medium | open |", "| Medium | **Open** |"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("next: MUST_FIX", r.stdout)

    def test_a_security_row_whose_verdict_or_status_can_t_be_read_is_refused(self):
        from test_next import CLEAN_REVIEW
        for verdict, status, issue in (
                ("blocker", "open", "row S3: Verdict `blocker` is not one of"),
                ("must-fix", "pending", "row S3: Status `pending` is not open")):
            with self.subTest(verdict=verdict):
                r = self.reviewer_returns(CLEAN_REVIEW,
                                          security=self.security_row(verdict, status, 0))
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(issue, r.stdout)

    def test_a_must_fix_line_that_disagrees_with_its_table_is_refused(self):
        from test_next import CLEAN_REVIEW, OPEN_REVIEW
        self.write("review/security-corrections.md", CORRECTION)
        r = self.reviewer_returns(CLEAN_REVIEW, security=self.security_row("must-fix", said=0))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("`Must-fix:` line says 0 open, but the table has 1", r.stdout)
        self.write("review/pass-1/corrections.md", CORRECTION)
        r = self.reviewer_returns(OPEN_REVIEW.replace("1 open", "0 open", 1))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("`Must-fix:` line says 0 open, but the table has 1", r.stdout)

    def test_a_must_fix_verdict_the_reports_don_t_hold_is_refused(self):
        # The stricter word is the worker's: never read down to CLEAN.
        from test_next import CLEAN_REVIEW
        r = self.reviewer_returns(CLEAN_REVIEW, next="MUST_FIX")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("next is MUST_FIX, but CODE_REVIEW.md and SECURITY_REVIEW.md hold no "
                      "open must-fix finding", r.stdout)

    def test_a_reviewer_whose_security_counts_disagree_is_refused(self):
        from test_next import CLEAN_REVIEW
        security = SECURITY_REVIEW.replace("Must-fix: 0 open", "Must-fix: 1 open").replace(
            "| S2 | session token not rotated |",
            "| S3 | any user can set the date | `src/due.ts:9` | introduced | High "
            "| confirmed | must-fix | open |\n| S2 | session token not rotated |")
        # Read as MUST_FIX from SECURITY_REVIEW.md, which then needs its corrections.
        r = self.reviewer_returns(CLEAN_REVIEW, security=security)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("review/security-corrections.md does not exist", r.stdout)
        self.write("review/security-corrections.md", CORRECTION)
        r = self.reviewer_returns(CLEAN_REVIEW, security=security)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("next: MUST_FIX", r.stdout)

    def app_left(self, *paths):
        """Files the running app left, recorded as `app down` records them."""
        entries = []
        for rel in paths:
            full = self.worktree / rel
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_text(f"{rel} as the app wrote it\n")
            blob = subprocess.run(["git", "-C", str(self.worktree), "hash-object",
                                   "--no-filters", "--", rel], capture_output=True,
                                  text=True, check=True).stdout.strip()
            entries.append({"path": rel, "session": "s1", "content": blob})
        (self.dir / "app-appeared.json").write_text(json.dumps({"files": entries}))

    def recorded_app_files(self):
        path = self.dir / "app-appeared.json"
        return [e["path"] for e in json.loads(path.read_text())["files"]] \
            if path.exists() else []

    def test_a_coder_whose_run_rewrites_a_file_the_running_app_left_takes_nothing_in(self):
        self.app_left("data/dev.db", "logs/app.log")
        n = self.job("coder", "correction", corrections_file="the review's corrections")
        # The coder's own test run appends to the dev database.
        (self.worktree / "data" / "dev.db").write_text("rows the tests wrote\n")
        self.returned("coder", n, next="BUILT", blocked="0", test_changes="none")
        r = self.cmd("record", "coder", str(n))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # Both stay recorded, the database with its new content: only a name
        # takes a file into the change.
        self.assertEqual(self.recorded_app_files(), ["data/dev.db", "logs/app.log"])
        entry = json.loads((self.dir / "app-appeared.json").read_text())["files"][0]
        blob = subprocess.run(["git", "-C", str(self.worktree), "hash-object", "--",
                               "data/dev.db"], capture_output=True, text=True,
                              check=True).stdout.strip()
        self.assertEqual(entry["content"], blob)
        self.assertNotIn("took data/dev.db", json.dumps(self.state()["notes"]))

    def test_a_fixer_that_names_a_file_the_running_app_left_takes_it_into_the_change(self):
        self.checks("src/due.acceptance.test.ts", "src/sort.acceptance.test.ts")
        self.app_left("data/seed.json", "logs/app.log")
        n = self.job("fixer", stopped="files the running app left",
                     instruction="keep data/seed.json in the change")
        self.write(f"override/fixer-{n}.md", "# Fix\n\n## Changed\n- `data/seed.json` — "
                   "kept: the change needs it\n\n## Beyond the instruction\nnone\n")
        self.returned("fixer", n, next="FIXED", fix_report="x", changed="1")
        r = self.cmd("record", "fixer", str(n))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.recorded_app_files(), ["logs/app.log"])

    def test_each_documented_result_block_is_accepted(self):
        agents = Path(__file__).resolve().parents[1] / "agents"
        for agent in sorted(agents.glob("*.md")):
            block = re.search(r"```auto-dev-result\n(.*?)```", agent.read_text(),
                              re.DOTALL).group(1)
            keys = dict(line.split(": ", 1) for line in block.strip().splitlines())
            for token in keys["next"].split(" | "):
                data = {k: "none" for k in keys}
                data.update(worker=keys["worker"], status="ok", next=token)
                path = self.write(f"returns/{keys['worker']}-1.json", json.dumps(data))
                r = self.cmd("check-artifact", path)
                self.assertEqual(r.returncode, 0, f"{agent.name} {token}: {r.stdout}")
            # A key left out reads `none`; a `next` the worker never returns is refused.
            extra = [k for k in keys if k not in ("worker", "status", "next")]
            if extra:
                del data[extra[0]]
                path.write_text(json.dumps(data))
                self.assertEqual(self.cmd("check-artifact", path).returncode, 0, agent.name)
            path.write_text(json.dumps({**data, "next": "DONE"}))
            self.assertEqual(self.cmd("check-artifact", path).returncode, 1, agent.name)

    def test_check_artifact_reads_a_result_file_as_record_does(self):
        # Each file: does check-artifact accept it, and does record?
        n = self.job("planner", "blocked", blocked="the steps listed in x")
        cases = (
            (("```auto-dev-result\nworker: someone\nstatus: OK\nnext: **plan_revised**\n"
             "reading: none\nentry_points_changed: no\n```\n"), True),
            ("Status: ok so far\nstatus: blocked\nnext: none\n", False),  # twice
            ('{"status": "ok", "next": "FITS"}', False),  # not in blocked mode
            ("I revised the plan.\n", False),
        )
        for text, ok in cases:
            with self.subTest(text=text):
                path = self.write(f"returns/planner-{n}.json", text)
                r = self.cmd("check-artifact", path)
                self.assertEqual(r.returncode, 0 if ok else 1, r.stdout + r.stderr)
                r = self.cmd("record", "planner", str(n))
                if not ok:
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertIn("MALFORMED", r.stdout)
                else:
                    self.assertNotIn("MALFORMED", r.stdout)

    def test_lookup_answer_must_be_written(self):
        self.returned("lookup", 1, next="ANSWERED", answer_file="")
        r = self.cmd("record", "lookup", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("holds no answer", r.stdout)
        self.write("lookups/1.md", "`dueDate` is set in src/todo.ts:12\n")
        self.assertEqual(self.cmd("record", "lookup", "1").returncode, 0)

    def test_a_lookup_that_declines_writes_only_the_out_of_scope_line(self):
        # The orchestrator acts on a lookup's answer unchecked, so a verdict
        # must not slip through under either token.
        cases = [
            ("ANSWERED", "OUT_OF_SCOPE: a verdict\nBut it is wrong at src/refunds.ts:14\n",
             "holds more than the `OUT_OF_SCOPE:` line"),
            ("OUT_OF_SCOPE", None, "holds no `OUT_OF_SCOPE: <why>` line"),
            ("OUT_OF_SCOPE", "No: `refund()` misses a refund at src/refunds.ts:14\n",
             "holds no `OUT_OF_SCOPE: <why>` line"),
            ("OUT_OF_SCOPE", "OUT_OF_SCOPE: a verdict\nBut it is wrong at src/refunds.ts:14\n",
             "holds more than the `OUT_OF_SCOPE:` line"),
            ("OUT_OF_SCOPE", ("OUT_OF_SCOPE: a verdict, but `refund()` misses it at "
                             "src/refunds.ts:14\n"), "cites a `file:line`"),
        ]
        for n, (token, answer, issue) in enumerate(cases, start=1):
            self.returned("lookup", n, next=token, answer_file="")
            if answer is not None:
                self.write(f"lookups/{n}.md", answer)
            r = self.cmd("record", "lookup", str(n))
            self.assertEqual(r.returncode, 1, (token, answer, r.stdout))
            self.assertIn(issue, r.stdout, (token, answer))
        # A decline as models write it, and a real answer naming an
        # OUT_OF_SCOPE_… symbol, both record.
        recorded = [
            ("OUT_OF_SCOPE", ("OUT_OF_SCOPE: asks for a verdict; ask instead: "
                             "what does `refundedSoFar` return?\n")),
            ("OUT_OF_SCOPE", ("```\n**OUT_OF_SCOPE**: asks for a verdict\n\n"
                             "Ask instead: what does `refundedSoFar` return?\n```\n")),
            ("OUT_OF_SCOPE", "> OUT_OF_SCOPE: asks whether `src/refunds.ts` is safe\n"),
            ("ANSWERED", "`OUT_OF_SCOPE_ERROR` is defined at src/errors.ts:3\n"),
            # The file decides: a decline returned as ANSWERED is recorded a decline.
            ("ANSWERED", "OUT_OF_SCOPE: asks whether the code is correct\n"),
        ]
        for n, (token, answer) in enumerate(recorded, start=len(cases) + 1):
            self.returned("lookup", n, next=token, answer_file="")
            self.write(f"lookups/{n}.md", answer)
            r = self.cmd("record", "lookup", str(n))
            self.assertEqual(r.returncode, 0, (answer, r.stdout))
            want = "ANSWERED" if answer.startswith("`OUT_OF_SCOPE_ERROR`") else "OUT_OF_SCOPE"
            self.assertIn(f"next: {want}", r.stdout, answer)

    def test_a_refused_return_recorded_twice_by_hand_counts_once_in_metrics(self):
        self.env["AUTO_DEV_METRICS_DIR"] = str(self.tmp / "metrics")
        n = self.job("planner", "write")
        self.returned("planner", n, next="DONE", reading="none", entry_points_changed="no")
        for _ in range(2):
            r = self.cmd("record", "planner", str(n))
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("MALFORMED", r.stdout)
        # Send the retry out until `next` stops the run: a stop writes metrics.json.
        codes = []
        for _ in range(6):
            r = self.autodev("next", "--reissue", "--dir", self.dir, "--json")
            codes.append(r.returncode)
            if r.returncode != 0:
                break
        self.assertEqual(codes[-1], 4, f"{codes}\n{r.stdout}{r.stderr}")
        path = self.dir / "metrics.json"
        self.assertTrue(path.is_file(), f"no {path} after the stop")
        metrics = json.loads(path.read_text())
        self.assertEqual(metrics["refused"]["total"], 1)
        self.assertEqual(metrics["refused"]["by_worker"], {"planner": 1})

    def lose_the_tests_commits(self):
        """Drop tests_commits from state.json, as a run cut off before its save."""
        state = self.state()
        del state["tests_commits"]
        self.write_state(state)

    def test_a_lost_tests_commit_is_adopted_from_the_local_base_without_origin(self):
        self.tests_commit()
        sha = self.state()["tests_commits"][0]["sha"]
        self.lose_the_tests_commits()
        self.sh("git", "-C", str(self.worktree), "update-ref", "-d",
                "refs/remotes/origin/main")
        r = self.cmd("commit-tests")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(r.stdout.startswith("UNCHANGED"), r.stdout)
        self.assertEqual([c["sha"] for c in self.state()["tests_commits"]], [sha])

    def test_with_neither_base_ref_commit_tests_refuses_and_adopts_nothing(self):
        self.tests_commit()
        self.lose_the_tests_commits()
        self.sh("git", "-C", str(self.worktree), "update-ref", "-d",
                "refs/remotes/origin/main")
        self.sh("git", "-C", str(self.worktree), "update-ref", "-d", "refs/heads/main")
        r = self.cmd("commit-tests")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no change from HEAD in", r.stdout + r.stderr)
        self.assertNotIn("tests_commits", self.state())


class FixerConsentRulesTest(unittest.TestCase):
    """The fixer's brief says which changes need the user's consent: no
    script can tell a runner exclude or a helper a check imports from other
    tooling, so its instructions name them as acceptance-check changes."""

    def test_a_change_that_silences_a_check_counts_as_a_check_change(self):
        sys.path.insert(0, str(SCRIPTS))
        from lib import briefs
        text = " ".join(briefs.full_text("fixer").split())
        self.assertIn("A change that stops an acceptance check from running (a runner "
                      "exclude or ignore entry, a skip) or changes what it asserts (a "
                      "helper it imports) counts as a change to that acceptance check.",
                      text)
        step = text.split("2. Decide whether the instruction covers the whole fix.")[1]
        self.assertIn("counts as a change to that acceptance check", step.split("3. ")[0])


class FixerChangedSectionDocsTest(unittest.TestCase):
    """The fixer's paths are read from the tree, never from its Changed
    section, with one exception every place that says so names: a file the
    running app left stays in the change only when the fixer names it there
    (lib/appeared.py adopts only what fixer_changed reads; stop 14)."""

    def test_each_place_names_the_app_left_file_exception(self):
        sys.path.insert(0, str(SCRIPTS))
        from lib import briefs, cmd_work
        fixer = " ".join(briefs.full_text("fixer").split())
        self.assertIn("A file the running app left is the exception: it stays in the "
                      "change only when you name it there.", fixer)
        tables = " ".join((ROOT / "skills" / "auto-dev" / "references" / "tables.md")
                          .read_text().split())
        self.assertIn("never from its report's Changed section, except a file the running "
                      "app left, which it keeps only by naming it under Changed (#14)",
                      tables)
        doc = " ".join(cmd_work.fixer_issues.__doc__.split())
        self.assertIn("except a file the running app left, which it keeps only by naming "
                      "it under Changed", doc)


class FixerBeyondRecordTest(WorkCase):
    """The fixer makes a change to the repo's tooling or another module that
    the user's instruction did not name, and lists it under `## Beyond the
    instruction`; `record` reads that section strictly (a missing or
    malformed one is refused, never read as nothing) and refuses a change
    there that needs the user's consent: the run's files, an acceptance
    check, CI's configuration, a dependency lock file."""

    checks = RecordTest.checks

    def fixed(self, files, beyond, changed=None, plan=False):
        """A fixer job that changed `files` ({path: text}) (and PLAN.md, with
        `plan`) and lists `beyond` (the section's body); its record's result."""
        self.checks("src/due.acceptance.test.ts", "src/sort.acceptance.test.ts")
        n = self.job("fixer", stopped="the gate is red", instruction="make the date sort stable")
        if plan:
            path = self.dir / "PLAN.md"
            path.write_text(path.read_text() + "\n")
        for rel, text in files.items():
            path = self.worktree / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        listed = "\n".join(f"- `{rel}` — what and why" for rel in (changed or files))
        report = f"# Fix report\n\n## Instruction\nx\n\n## Changed\n{listed}\n\n"
        if beyond is not None:
            report += f"## Beyond the instruction\n{beyond}\n\n"
        self.write(f"override/fixer-{n}.md", report + "## Proposal\nnone\n\n## Why not\nnone\n")
        self.returned("fixer", n, next="FIXED", fix_report="x", changed=str(len(files)))
        return self.cmd("record", "fixer", str(n))

    def test_a_tooling_change_listed_beyond_the_instruction_is_recorded(self):
        r = self.fixed({"due.ts": "export const due = 2;\n", "tools/lint-ignore.txt": "dist/\n"},
                       "- `tools/lint-ignore.txt` — ignore the build output the fix writes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_none_and_a_wrapped_reason_and_a_dotted_path_read_as_written(self):
        for body in ("- none", "None.", "**none**"):
            r = self.fixed({"due.ts": "export const due = 2;\n"}, body)
            self.assertEqual(r.returncode, 0, (body, r.stdout + r.stderr))
        r = self.fixed({"tools/lint-ignore.txt": "dist/\n"},
                       "- `./tools/lint-ignore.txt` — ignore the build output\n"
                       "  the fix writes")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        sys.path.insert(0, str(SCRIPTS))
        from lib import overrides
        self.assertEqual(overrides.beyond(
            "## Beyond the instruction\n- `./tools/a.txt` — one\n  two\n- `b.ts`: three\n"),
            [{"path": "tools/a.txt", "why": "one two"}, {"path": "b.ts", "why": "three"}])

    def test_another_module_named_lock_is_no_lock_file(self):
        # Only a package manager's lock file names a dependency change: a
        # source file with `lock` in its name is another module.
        r = self.fixed({"src/lock.ts": "x\n", "src/utils/file-lock.ts": "x\n"},
                       "- `src/lock.ts` — the guard takes the lock\n"
                       "- `src/utils/file-lock.ts` — the lock helper")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        sys.path.insert(0, str(SCRIPTS))
        from lib import overrides
        for name in ("yarn.lock", "Cargo.lock", "package-lock.json", "pnpm-lock.yaml",
                     "go.sum", "bun.lockb", "gradle.lockfile", "sub/poetry.lock",
                     "requirements.txt", "requirements-dev.txt", "constraints.txt",
                     ".terraform.lock.hcl", "Cartfile.resolved"):
            self.assertTrue(overrides.lock_file(name), name)
            self.assertIn("lock file", overrides.needs_consent(name))
        for name in ("src/lock.ts", "lock/index.ts", "src/utils/file-lock.go", "locks.md",
                     "docs/requirements.md", "my-requirements.txt"):
            self.assertFalse(overrides.lock_file(name), name)

    def test_ci_configuration_is_known_by_path_across_ci_systems(self):
        sys.path.insert(0, str(SCRIPTS))
        from lib import overrides
        ci = [".github/workflows/ci.yml", ".github/actions/setup/action.yaml",
              ".gitlab/ci/test.yml", ".circleci/config.yml", ".buildkite/pipeline.yml",
              ".woodpecker/test.yaml", ".semaphore/semaphore.yml", ".tekton/run.yaml",
              ".gitea/workflows/ci.yml", ".forgejo/workflows/ci.yml",
              ".azure-pipelines/build.yml", ".travis/deploy.sh", "Jenkinsfile",
              "ci/Jenkinsfile", "Jenkinsfile.release", "./Jenkinsfile"]
        for stem in overrides.CI_FILES:
            ci += [f"{stem}.yml", f"{stem}.yaml"]
        for path in ci:
            self.assertTrue(overrides.ci_file(path), path)
            self.assertEqual(overrides.needs_consent(path), "it is the repo's CI configuration")
        for path in (".github/CODEOWNERS", ".github/dependabot.yml", "docs/appveyor.yml",
                     "src/cloudbuild.ts", "appveyor.md", "MyJenkinsfileNotes.md",
                     ".gitlab-ci.yml.bak"):
            self.assertFalse(overrides.ci_file(path), path)
        for name in ("npm-shrinkwrap.json", "packages.lock.json", "Package.resolved"):
            self.assertTrue(overrides.lock_file(name), name)

    def test_a_dependency_manifest_is_one_by_name_across_stacks(self):
        sys.path.insert(0, str(SCRIPTS))
        from lib import overrides
        for name in ("package.json", "deno.json", "pyproject.toml", "setup.py", "setup.cfg",
                     "Pipfile", "environment.yml", "go.mod", "Cargo.toml", "pom.xml",
                     "build.gradle", "build.gradle.kts", "build.sbt",
                     "Directory.Packages.props", "packages.config", "app/App.csproj",
                     "Lib.fsproj", "Gemfile", "x.gemspec", "mix.exs", "rebar.config",
                     "composer.json", "Package.swift", "Podfile", "Cartfile",
                     "pubspec.yaml", "deps.edn", "project.clj", "stack.yaml", "x.cabal",
                     "cpanfile", "Project.toml", "vcpkg.json", "conanfile.txt", "elm.json",
                     "shard.yml", "x.opam", "dune-project", "sub/package.json"):
            self.assertTrue(overrides.manifest_file(name), name)
            self.assertIsNone(overrides.needs_consent(name), name)  # shown, not refused
        for name in ("src/package.ts", "docs/pom.md", "tsconfig.json", "Makefile"):
            self.assertFalse(overrides.manifest_file(name), name)

    def test_a_report_with_no_beyond_section_is_refused(self):
        r = self.fixed({"due.ts": "export const due = 2;\n"}, None)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("no `## Beyond the instruction` section", r.stdout)

    def test_a_malformed_beyond_line_is_refused_not_dropped(self):
        for body in ("tools/lint-ignore.txt changed", "- `tools/lint-ignore.txt`", ""):
            r = self.fixed({"tools/lint-ignore.txt": "dist/\n"}, body)
            self.assertEqual(r.returncode, 1, (body, r.stdout))
            self.assertIn("## Beyond the instruction", r.stdout)

    def test_a_path_listed_beyond_that_the_fixer_did_not_change_is_refused(self):
        r = self.fixed({"due.ts": "export const due = 2;\n"},
                       "- `tools/lint-ignore.txt` — ignore the build output")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("you did not change it", r.stdout)

    def test_a_change_that_needs_consent_is_refused_beyond_the_instruction(self):
        cases = {".github/workflows/ci.yml": "CI configuration",
                 ".gitlab-ci.yml": "CI configuration",
                 "package-lock.json": "dependency lock file",
                 ".auto-dev.yml": "auto-dev configuration",
                 "src/due.acceptance.test.ts": "acceptance check file"}
        for rel, why in cases.items():
            r = self.fixed({rel: "changed\n"}, f"- `{rel}` — the fix needs it")
            self.assertEqual(r.returncode, 1, (rel, r.stdout))
            self.assertIn(why, r.stdout)
            self.assertIn("return NEEDS_CONSENT", r.stdout)
        r = self.fixed({}, "- `.auto-dev/PLAN.md` — the fix needs it",
                       changed=[".auto-dev/PLAN.md"], plan=True)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("one of the run's own files", r.stdout)


class TreeGuardTest(WorkCase):
    """A worker that never changes the repo (the planner) is held to the
    tree it was briefed on: `record` refuses a
    change outside .auto-dev/ and puts it back, but only a change the worker
    could have made."""

    def git(self, *args):
        return self.sh("git", "-C", str(self.worktree), *args)

    def reviewer(self):
        return self.job("planner", "write")

    def answered(self, n):
        self.returned("planner", n, status="blocked")

    def record(self, n):
        return self.cmd("record", "planner", str(n))

    def test_record_refuses_a_change_and_puts_the_files_back(self):
        wt = self.worktree
        (wt / "app.ts").write_text("export const one = 2;\n")  # dirty before the brief
        (wt / "notes.txt").write_text("the user's\n")           # untracked before it
        (wt / '"quoted').write_text("a name git would unquote\n")
        (wt / "tool.sh").write_text("#!/bin/sh\n")
        self.git("add", "tool.sh")
        self.git("update-index", "--chmod=+x", "tool.sh")
        self.git("commit", "-q", "-m", "tool")
        os.chmod(wt / "tool.sh", 0o755)
        env = (wt / ".env").read_text()
        n = self.reviewer()
        # The worker edits a dirty file, deletes an untracked one, changes a
        # clean one's mode and text, adds a file, un-ignores .env, and writes
        # its own file where it should.
        (wt / "app.ts").write_text("export const one = 3;\n")
        (wt / "notes.txt").unlink()
        (wt / "tool.sh").write_text("#!/bin/sh\necho hi\n")
        os.chmod(wt / "tool.sh", 0o644)
        (wt / "new.ts").write_text("export {};\n")
        (wt / ".gitignore").write_text("setup-ran.txt\n")
        self.write("tmp/notes.md", "none\n")
        self.answered(n)
        r = self.record(n)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn(f"planner-{n} changed 6 repo file(s)", r.stdout)  # with .env
        for path in (".gitignore", "app.ts", "new.ts", "notes.txt", "tool.sh"):
            self.assertIn(path, r.stdout)
        self.assertEqual((wt / "app.ts").read_text(), "export const one = 2;\n")
        self.assertEqual((wt / "notes.txt").read_text(), "the user's\n")
        self.assertEqual((wt / "tool.sh").read_text(), "#!/bin/sh\n")
        self.assertTrue(os.access(wt / "tool.sh", os.X_OK))
        self.assertFalse((wt / "new.ts").exists())
        self.assertEqual((wt / ".env").read_text(), env)  # ignored again, so kept
        backup = self.dir / "tree" / f"planner-{n}"
        self.assertEqual((backup / "app.ts").read_text(), "export const one = 3;\n")
        self.assertEqual((backup / "new.ts").read_text(), "export {};\n")
        self.assertEqual(self.git("status", "--porcelain", "--", "app.ts", "tool.sh"),
                         " M app.ts\n")
        # Put back, the same return records when recorded again.
        self.assertEqual(self.record(n).returncode, 0)

    def test_each_worker_that_never_changes_the_repo_is_checked(self):
        guarded = [("planner", "write", {})]
        for worker, as_mode, sets in guarded:
            n = self.job(worker, as_mode, **sets)
            (self.worktree / "app.ts").write_text(f"// {worker}\n")
            self.returned(worker, n, status="blocked")
            r = self.cmd("record", worker, str(n))
            self.assertEqual(r.returncode, 1, (worker, r.stdout))
            self.assertIn(f"{worker}-{n} changed 1 repo file(s)", r.stdout)
            self.assertEqual((self.worktree / "app.ts").read_text(),
                             "export const one = 1;\n", worker)
        # A worker that writes code, and a lookup (sent while the user may be
        # editing), are not.
        for worker, as_mode, sets in [("coder", "build", {}),
                                      ("lookup", None, {"question": "Where is `one`?"})]:
            n = self.job(worker, as_mode, **sets)
            (self.worktree / "app.ts").write_text(f"// {worker}\n")
            self.returned(worker, n, status="blocked")
            self.assertNotIn("repo file(s)", self.cmd("record", worker, str(n)).stdout)

    def test_only_a_change_the_worker_could_have_made_is_refused(self):
        wt = self.worktree
        # Recorded, then the coder works: recording it again undoes nothing.
        n = self.reviewer()
        self.answered(n)
        self.assertEqual(self.record(n).returncode, 0)
        (wt / "app.ts").write_text("// the coder's\n")
        (wt / "feature.ts").write_text("// the coder's\n")
        self.assertEqual(self.record(n).returncode, 0)
        self.assertEqual((wt / "feature.ts").read_text(), "// the coder's\n")
        # A coder briefed while the reviewer is out: the reviewer is not blamed.
        n = self.reviewer()
        self.job("coder", "build")
        (wt / "feature.ts").write_text("// the coder's, later\n")
        self.answered(n)
        self.assertEqual(self.record(n).returncode, 0)
        self.assertEqual((wt / "feature.ts").read_text(), "// the coder's, later\n")
        # No result file yet: it may still be running, so nothing is put back.
        n = self.reviewer()
        (wt / "feature.ts").write_text("// mid-run\n")
        self.assertNotIn("repo file(s)", self.record(n).stdout)
        self.assertEqual((wt / "feature.ts").read_text(), "// mid-run\n")

    def test_a_commit_since_the_brief_is_left_to_phase_6(self):
        n = self.reviewer()
        (self.worktree / "app.ts").write_text("// committed\n")
        self.git("commit", "-q", "-am", "an outside commit")
        self.answered(n)
        self.assertEqual(self.record(n).returncode, 0)
        self.assertEqual((self.worktree / "app.ts").read_text(), "// committed\n")

    def test_a_file_written_after_the_result_is_not_the_workers(self):
        wt = self.worktree
        n = self.reviewer()
        (wt / "mine.ts").write_text("// the reviewer's\n")
        self.answered(n)
        result = self.dir / "returns" / f"planner-{n}.json"
        os.utime(wt / "mine.ts", (result.stat().st_mtime - 5,) * 2)
        (wt / "app.ts").write_text("// the user's, after the reviewer returned\n")
        os.utime(wt / "app.ts", (result.stat().st_mtime + 5,) * 2)
        r = self.record(n)
        self.assertEqual(r.returncode, 1)
        self.assertIn("changed 1 repo file(s)", r.stdout)
        self.assertIn("mine.ts", r.stdout)
        self.assertFalse((wt / "mine.ts").exists())
        self.assertEqual((wt / "app.ts").read_text(),
                         "// the user's, after the reviewer returned\n")

    def test_put_back_keeps_a_files_mode_and_undoes_a_folder_or_file_swap(self):
        wt = self.worktree
        (wt / "secret.txt").write_text("key\n")
        os.chmod(wt / "secret.txt", 0o600)
        (wt / "d").mkdir()
        (wt / "d" / "x.txt").write_text("the user's\n")
        n = self.reviewer()
        (wt / "secret.txt").write_text("changed\n")
        os.chmod(wt / "secret.txt", 0o644)
        (wt / "d" / "x.txt").unlink()
        (wt / "d").rmdir()
        (wt / "d").write_text("a file now\n")  # a folder turned into a file
        (wt / "app.ts").unlink()
        (wt / "app.ts").mkdir()
        (wt / "app.ts" / "y.ts").write_text("// a file turned into a folder\n")
        self.answered(n)
        r = self.record(n)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertNotIn("could not put back", r.stdout)
        self.assertEqual((wt / "secret.txt").read_text(), "key\n")
        self.assertEqual((wt / "secret.txt").stat().st_mode & 0o777, 0o600)
        self.assertEqual((wt / "d" / "x.txt").read_text(), "the user's\n")
        self.assertEqual((wt / "app.ts").read_text(), "export const one = 1;\n")

    def test_a_retry_or_a_re_sent_brief_takes_a_fresh_snapshot(self):
        n = self.reviewer()
        (self.worktree / "app.ts").write_text("// the reviewer's\n")
        self.answered(n)
        self.assertEqual(self.record(n).returncode, 1)
        r = self.cmd("brief", "planner", "--mode", "write", "--retry", str(n))
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(self.state()["briefs"][-1]["tree"]["files"], {})
        # The user edits while no worker is out; `next` sends the brief again.
        (self.worktree / "app.ts").write_text("// the user's\n")
        state = self.state()
        sys.path.insert(0, str(SCRIPTS))
        from lib import cmd_work
        cmd_work.fresh_tree(state, state["briefs"][-1])
        self.assertIn("app.ts", state["briefs"][-1]["tree"]["files"])

    def test_no_check_while_setup_still_runs(self):
        state = self.state()
        state["init"]["setup_pid"] = 4242
        self.write_state(state)
        (self.dir / "setup.json").unlink(missing_ok=True)
        n = self.reviewer()
        (self.worktree / "app.ts").write_text("// written by setup\n")
        self.answered(n)
        self.assertEqual(self.record(n).returncode, 0)

    def briefed_around_setup(self, setup_ns, brief_ns):
        """Brief a planner in a run whose setup commands ran in the
        background and wrote setup.json, then date setup.json and the brief
        file `setup_ns` and `brief_ns` nanoseconds after the whole second the
        brief's state entry records."""
        state = self.state()
        state["init"]["setup_pid"] = 4242
        self.write_state(state)
        setup = self.write("setup.json", json.dumps(
            {"status": "done", "failed_command": None, "exit_code": 0}))
        n = self.reviewer()
        issued = next(b for b in self.state()["briefs"]
                      if b["worker"] == "planner" and b["n"] == n)
        second = int(datetime.fromisoformat(issued["at"]).timestamp()) * 10**9
        brief = self.dir / "briefs" / f"planner-{n}.md"
        self.assertTrue(brief.is_file(), brief)
        os.utime(setup, ns=(second + setup_ns,) * 2)
        os.utime(brief, ns=(second + brief_ns,) * 2)
        return n

    def test_a_change_is_refused_when_setup_ended_earlier_in_the_briefs_second(self):
        before = (self.worktree / "app.ts").read_text()
        n = self.briefed_around_setup(300_000_000, 600_000_000)
        (self.worktree / "app.ts").write_text("// the planner's\n")
        self.answered(n)
        r = self.record(n)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(f"planner-{n} changed 1 repo file(s)", r.stdout)
        self.assertIn("app.ts", r.stdout)
        self.assertEqual((self.worktree / "app.ts").read_text(), before)

    def test_with_the_brief_file_gone_setup_from_an_earlier_second_is_still_checked(self):
        before = (self.worktree / "app.ts").read_text()
        n = self.briefed_around_setup(-5 * 10**9, 600_000_000)
        (self.dir / "briefs" / f"planner-{n}.md").unlink()
        (self.worktree / "app.ts").write_text("// the planner's\n")
        self.answered(n)
        r = self.record(n)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(f"planner-{n} changed 1 repo file(s)", r.stdout)
        self.assertIn("app.ts", r.stdout)
        self.assertEqual((self.worktree / "app.ts").read_text(), before)

    def test_with_the_brief_file_gone_setup_in_the_recorded_second_skips_the_check(self):
        n = self.briefed_around_setup(300_000_000, 600_000_000)
        (self.dir / "briefs" / f"planner-{n}.md").unlink()
        (self.worktree / "app.ts").write_text("// the planner's\n")
        self.answered(n)
        r = self.record(n)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.worktree / "app.ts").read_text(), "// the planner's\n")

    def test_setup_that_ended_after_the_brief_in_its_second_is_not_blamed(self):
        n = self.briefed_around_setup(900_000_000, 600_000_000)
        (self.worktree / "app.ts").write_text("// written by setup\n")
        self.answered(n)
        r = self.record(n)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.worktree / "app.ts").read_text(), "// written by setup\n")
        self.assertFalse((self.dir / "tree" / f"planner-{n}").exists())

    def test_setup_and_brief_with_the_same_file_time_skip_the_check(self):
        n = self.briefed_around_setup(0, 0)  # a filesystem with whole-second times
        (self.worktree / "app.ts").write_text("// written by setup\n")
        self.answered(n)
        r = self.record(n)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.worktree / "app.ts").read_text(), "// written by setup\n")

    def test_a_re_sent_brief_is_dated_now_before_its_tree_is_snapshotted_again(self):
        n = self.reviewer()
        brief = self.dir / "briefs" / f"planner-{n}.md"
        old = brief.stat().st_mtime - 3600  # sent out an hour ago
        os.utime(brief, (old, old))
        (self.worktree / "app.ts").write_text("// the user's, before the re-send\n")
        state = self.state()
        issued = next(b for b in state["briefs"]
                      if b["worker"] == "planner" and b["n"] == n)
        sys.path.insert(0, str(SCRIPTS))
        from lib import cmd_work
        snapshot = cmd_work.tree_guard.snapshot
        dated = []

        def watched(*args, **kwargs):
            dated.append(brief.stat().st_mtime)
            return snapshot(*args, **kwargs)

        cmd_work.tree_guard.snapshot = watched
        try:
            cmd_work.fresh_tree(state, issued)
        finally:
            cmd_work.tree_guard.snapshot = snapshot
        self.assertTrue(dated, "the re-send took no new snapshot")
        self.assertGreaterEqual(dated[0], old + 3600)
        self.assertIn("app.ts", issued["tree"]["files"])

    def test_a_re_sent_brief_whose_file_is_gone_still_takes_a_fresh_snapshot(self):
        n = self.reviewer()
        (self.dir / "briefs" / f"planner-{n}.md").unlink()
        (self.worktree / "app.ts").write_text("// the user's, before the re-send\n")
        state = self.state()
        issued = next(b for b in state["briefs"]
                      if b["worker"] == "planner" and b["n"] == n)
        sys.path.insert(0, str(SCRIPTS))
        from lib import cmd_work
        cmd_work.fresh_tree(state, issued)
        self.assertIn("app.ts", issued["tree"]["files"])


class TicketTextTest(InitCase):
    def test_the_planner_gets_the_ticket_text_verbatim(self):
        ticket = self.tmp / "ticket.txt"
        ticket.write_text("TODO-7 Due dates\nUsers can set a due date.\n"
                          "AC: overdue todos show in red.\n")
        r = self.init("--ticket", "TODO-7", "--ticket-text-file", ticket)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.autodev("brief", "planner", "--mode", "write", "--dir", self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = (self.dir / "briefs" / "planner-1.md").read_text()
        self.assertIn("task: TODO-7 Due dates\n  Users can set a due date.\n"
                      "  AC: overdue todos show in red.\n", text)

    def test_without_ticket_text_the_planner_gets_the_restated_ask(self):
        r = self.init("--ticket", "TODO-7", "--ask", "Let users set a due date on a todo",
                      task="TODO-7")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.autodev("brief", "planner", "--mode", "write", "--dir", self.dir)
        text = (self.dir / "briefs" / "planner-1.md").read_text()
        self.assertIn("task: Let users set a due date on a todo\n", text)

    def test_an_empty_or_missing_ticket_file_stops_before_the_worktree(self):
        empty = self.tmp / "empty.txt"
        empty.write_text("\n")
        for path, why in ((empty, "is empty"), (self.tmp / "missing.txt", "cannot read")):
            r = self.init("--ticket-text-file", path)
            self.assertEqual(r.returncode, 2)
            self.assertIn(why, r.stderr)
            self.assertFalse(self.worktree.exists())


class SpecProblemAndDeviationRecordTest(WorkCase):
    """record reads a judge's spec problems from its file, never from the count
    it returned, takes the coder's deviations as its file holds them, and
    holds a worker that judges against PLAN.md to the spec as it was at its
    brief."""

    def judge(self, problems=None, **data):
        """The reviewer, briefed on a first pass, returns `data` with the
        spec problems file `problems` (none when None)."""
        from test_next import CLEAN_REVIEW
        self.assertEqual(self.cmd("brief", "reviewer", "--set", "scope=first", "--set",
                                  "tree=" + "0" * 40, "--set", "files=src/sort.ts")
                         .returncode, 0)
        if problems is not None:
            self.write("spec-problems/reviewer-1.md", problems)
        state = self.state()
        state["phase6"] = {"review_pass": 1}
        self.write_state(state)
        self.write("review/pass-1/JUDGMENT.md",
                   "# Judgment — pass 1\n\n## Earlier must-fix\nnone\n")
        self.write("CODE_REVIEW.md", CLEAN_REVIEW.format(tree="0" * 40))
        self.write("SECURITY_REVIEW.md", SECURITY_REVIEW.format(tree="0" * 40))
        self.returned("reviewer", 1, **{"next": "CLEAN", **data})
        return self.cmd("record", "reviewer", "1")

    def recorded(self, worker, key):
        entry = next(e for e in self.state()["log"] if e["worker"] == worker)
        return entry["data"].get(key)

    def test_a_spec_problem_is_recorded_with_its_file(self):
        r = self.judge("- condition 2: the ticket asks for newest first\n"
                       "- missing: a todo with no date sorts last\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.recorded("reviewer", "spec_problems"), "2")

    def test_a_blocking_spec_problem_is_recorded_and_read_as_blocking(self):
        # `- condition <id> (blocking):` is a spec problem like any other for
        # `record`; `next` stops only on those (stop 20).
        text = ("- condition 2 (blocking): it can't sort both ways, as condition 1 asks\n"
                "- condition 1: the ticket asks for newest first\n")
        r = self.judge(text)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.recorded("reviewer", "spec_problems"), "2")
        sys.path.insert(0, str(SCRIPTS))
        cmd_work = import_module("lib.cmd_work")
        self.assertEqual(cmd_work.spec_problem_entries(
            self.dir / "spec-problems" / "reviewer-1.md"),
            [("P2", "it can't sort both ways, as condition 1 asks", True),
             ("P1", "the ticket asks for newest first", False)])

    def test_blocking_is_read_wherever_the_head_says_it(self):
        sys.path.insert(0, str(SCRIPTS))
        cmd_work = import_module("lib.cmd_work")
        path = self.dir / "spec-problems" / "reviewer-9.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        for line, blocking in (
                ("- condition 2 (blocking): it can't meet P1 too", True),
                ("- condition 2 (blocking, contradicts P1): it can't meet P1 too", True),
                ("- condition 2 **(blocking)**: it can't meet P1 too", True),
                ("- **condition 2 (blocking)**: it can't meet P1 too", True),
                ("- condition 2 — blocking: it can't meet P1 too", True),
                ("- condition 2: (blocking) it can't meet P1 too", True),
                ("- condition 2 (non-blocking): it can't meet P1 too", False),
                ("- condition 2: it can't meet P1 too", False)):
            with self.subTest(line=line):
                path.write_text(line + "\n")
                self.assertEqual(cmd_work.spec_problem_entries(path),
                                 [("P2", "it can't meet P1 too", blocking)])

    def test_a_spec_problem_line_that_can_t_be_read_is_refused_not_dropped(self):
        for text in ("- condition 2 is wrong: it asks for newest first\n",
                     "- condition: it asks for newest first\n",
                     "- condition 2 it asks for newest first\n",
                     "- missing (blocking): a todo with no date sorts last\n",
                     "- condition 1: fine\n- condition two (blocking): it can't\n"):
            with self.subTest(text=text):
                r = self.judge(text, spec_problems="1")
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("a line that can't be read", r.stdout)

    def test_the_spec_problem_count_is_read_from_its_file(self):
        r = self.judge(None, spec_problems="1")  # no file: none
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.recorded("reviewer", "spec_problems"), "0")
        self.assertTrue(any("spec_problems read as 0" in n["text"]
                            for n in self.state()["notes"]))
        r = self.judge("- condition 2: it asks for newest first\n", spec_problems="0")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.recorded("reviewer", "spec_problems"), "1")

    def test_a_spec_problem_on_a_condition_the_spec_lacks_is_refused(self):
        r = self.judge("- condition 9: it asks for something else\n", spec_problems="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("condition P9 is not in PLAN.md", r.stdout)
        r = self.judge("- condition 2:\n", spec_problems="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("2: say what is wrong", r.stdout)

    def test_a_spec_problems_file_that_says_none_holds_none(self):
        for text in ("none\n", "None.\n", "- none\n", "`None`\n"):
            with self.subTest(text=text):
                r = self.judge(text)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(self.recorded("reviewer", "spec_problems"), "0")
                path = self.dir / "spec-problems" / "reviewer-1.md"
                self.assertEqual(self.cmd("check-artifact", path).returncode, 0)

    def test_only_the_reviewer_reports_a_spec_problem(self):
        self.assertEqual(self.cmd("brief", "coder", "--mode", "build").returncode, 0)
        self.write("spec-problems/coder-1.md", "- condition 2: the log says so\n")
        self.returned("coder", 1, next="BUILT", test_changes="none", spec_problems="1")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIsNone(self.recorded("coder", "spec_problems"))  # never a stop

    def test_a_worker_that_edits_spec_md_is_refused_whatever_it_returns(self):
        self.assertEqual(self.cmd("brief", "reviewer", "--set", "scope=first", "--set",
                                  "tree=" + "0" * 40, "--set", "files=src/sort.ts")
                         .returncode, 0)
        (self.dir / "PLAN.md").write_text(PLAN.replace("earliest first", "latest first"))
        self.returned("reviewer", 1, status="failed")
        r = self.cmd("record", "reviewer", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("PLAN.md changed since your brief", r.stdout)

    def coder(self, deviations, text=None):
        self.assertEqual(self.cmd("brief", "coder", "--mode", "build").returncode, 0)
        if text is not None:
            self.write("deviations/coder-1.md", text)
        self.returned("coder", 1, next="BUILT", test_changes="none",
                      deviations=deviations)
        return self.cmd("record", "coder", "1")

    def test_the_coder_s_deviations_are_its_file_whatever_it_counts(self):
        # No count is held to the file: the file is what the gates show.
        self.assertEqual(self.coder("1").returncode, 0)
        r = self.coder("0", "- step 1: the field goes on the Todo type instead\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.coder("two (both small)",
                       "- step 1: the field goes on the Todo type instead\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_record_refuses_a_plan_with_a_wrong_heading(self):
        self.assertEqual(self.cmd("brief", "planner", "--mode", "write").returncode, 0)
        self.write("PLAN.md", PLAN.replace("## Build sequence", "## Steps"))
        self.returned("planner", 1, next="FITS", **PLANNED)
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("PLAN.md: no `## Build sequence` heading", r.stdout)

    def test_check_artifact_reads_both_files(self):
        good = self.write("spec-problems/reviewer-1.md", "- condition 1: x is wrong\n")
        self.assertEqual(self.cmd("check-artifact", good).returncode, 0)
        bad = self.write("spec-problems/reviewer-2.md", "the spec is wrong\n")
        r = self.cmd("check-artifact", bad)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no `- condition <id>: <why>`", r.stdout + r.stderr)
        empty = self.write("deviations/coder-2.md", "nothing\n")
        self.assertEqual(self.cmd("check-artifact", empty).returncode, 1)


ADDED_CONDITION = (
    "3. A todo past its due date is marked overdue in the list\n"
    "   - Example: Given a todo due yesterday, when the list is shown, then it is marked "
    "overdue.\n"
    "   - Edge: a todo due today → not marked\n"
    "   - Verify by: unit\n\n")
OVERDUE = "src/overdue.acceptance.test.ts"
ADDED_ROWS = (
    f'| P3 | overdue | `{OVERDUE}` :: "marks an overdue todo" | Example '
    '| unit | fail-to-pass | not run (added during the build) |\n'
    f'| P3 | overdue | `{OVERDUE}` :: "leaves today unmarked" | Edge '
    '| unit | pass-to-pass | not run (added during the build) |\n')
# A check file as a tester writes it (example in TypeScript).
NAMED_CHECKS = ('import { show } from "./due";\n\n'
                'test("shows the due date", () => {\n  expect(show(7)).toBe("2026-01-02");\n'
                '});\n\n'
                'test("rejects an invalid date", () => {\n  expect(show(-1)).toBe(400);\n'
                '});\n\n'
                'test("owner only", () => {\n  expect(show(8)).toBe(404);\n});\n')
DUE = "src/due.acceptance.test.ts"


class ContractChangeRecordTest(WorkCase):
    """Visibility first (lib/contract.py): the first tests commit seals a copy
    of the contract that never changes; every difference from it is a
    contract change, shown with every reason given, and none is refused. What
    `record` refuses is substance: an approved condition left with no check,
    an added condition with a check-manifest gap."""

    checks = RecordTest.checks

    def seal(self, named=True):
        """The checks committed: the seal keeps the contract as it is."""
        self.checks(DUE, "src/sort.acceptance.test.ts")
        if named:
            (self.worktree / DUE).write_text(NAMED_CHECKS)
        r = self.cmd("commit-tests")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        copy = self.state()["contract"]
        self.assertIn("P2", copy["conditions"])
        self.assertEqual(copy["files"][DUE]["text"], (self.worktree / DUE).read_text())

    def deviations(self, n, text):
        self.write(f"deviations/coder-{n}.md", text)

    def record(self, n, lines=0, added=False):
        """Record coder #n's BUILT; with `added`, its evidence has a row for the
        condition it added."""
        self.evidence()
        if added:
            path = self.dir / "SPEC_EVAL.md"
            path.write_text(path.read_text().replace(
                "| S1 | owner only |", "| 3 | overdue | met | Adequate | unit | ran the "
                "list |\n| S1 | owner only |", 1))
        self.returned("coder", n, evidence=False, next="BUILT", blocked="0",
                      test_changes="none", deviations=str(lines))
        return self.cmd("record", "coder", str(n))

    def edit(self, old, new, rel=DUE):
        path = self.worktree / rel
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1))

    def plan_with(self, old, new):
        plan = self.dir / "PLAN.md"
        text = plan.read_text()
        self.assertIn(old, text)
        plan.write_text(text.replace(old, new, 1))

    def items(self):
        sys.path.insert(0, str(SCRIPTS))
        from lib import contract
        return contract.with_reasons(self.state(), self.dir)

    def kinds(self):
        return [(i["kind"], i.get("id") or i.get("path"), [r["reason"] for r in i["reasons"]])
                for i in self.items()]

    def test_a_change_with_no_reason_is_shown_never_refused(self):
        self.seal()
        n = self.job("coder", "build")
        self.edit("toBe(400)", "toBe(422)")
        self.plan_with("with the earliest first", "with the latest first")
        r = self.record(n)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.kinds(), [("condition changed", "P2", []),
                                        ("check file changed", DUE, [])])
        (item,) = [i for i in self.items() if i["kind"] == "check file changed"]
        self.assertEqual(item["hunks"], ["-  expect(show(-1)).toBe(400);",
                                         "+  expect(show(-1)).toBe(422);"])
        # The reviewer's brief carries each one, "no reason given" included.
        m = self.job("reviewer", scope="first", tree="x")
        brief = (self.dir / "briefs" / f"reviewer-{m}.md").read_text()
        self.assertIn(f"Acceptance check file changed: `{DUE}`", brief)
        self.assertIn("— no reason given", brief)
        self.assertIn("    +  expect(show(-1)).toBe(422);", brief)

    def test_a_reason_line_is_read_in_each_lenient_form(self):
        self.seal()
        for line, reason in ((f'- check changed: `{DUE}` :: "rejects — a date" — says 422',
                              "says 422"),
                             (f"- check changed: {DUE} - says 422", "says 422"),
                             (f"- check changed — `{DUE}`: says 422", "says 422"),
                             (f"* Check Changed: `{DUE}` -- says 422", "says 422")):
            with self.subTest(line=line):
                sys.path.insert(0, str(SCRIPTS))
                from lib import contract
                found = contract.parse_line(line)
                self.assertEqual((found["path"], found["reason"]), (DUE, reason), found)
        for line in ("- condition changed: P2 — the latest first", ("- condition changed P2: "
                     "the latest first"), "- condition changed: `2` - the latest first"):
            with self.subTest(line=line):
                found = contract.parse_line(line)
                self.assertEqual((found["id"], found["reason"]), ("P2", "the latest first"))

    def test_reasons_from_every_job_are_shown(self):
        self.seal()
        n = self.job("coder", "build")
        self.edit("toBe(400)", "toBe(422)")
        self.deviations(n, f"- check changed: `{DUE}` — the condition says 422\n")
        self.assertEqual(self.record(n, 1).returncode, 0)
        n = self.job("coder", "correction", corrections_file="the review's")
        self.edit("toBe(404)", "toBe(403)")
        self.deviations(n, f"- check changed: `{DUE}` — the owner check wants 403\n")
        self.assertEqual(self.record(n, 1).returncode, 0)
        # Each reason is bound to the change it explains: the latest is the
        # current one, the first is history.
        (item,) = self.items()
        self.assertEqual([r["reason"] for r in item["reasons"]], ["the owner check wants 403"])
        self.assertEqual([r["reason"] for r in item["history"]], ["the condition says 422"])

    def test_a_later_tests_commit_never_moves_the_sealed_copy(self):
        self.seal()
        n = self.job("coder", "build")
        self.edit("toBe(400)", "toBe(422)")
        self.assertEqual(self.record(n).returncode, 0)
        self.sh("git", "add", "-A", "src", cwd=self.worktree)
        self.sh("git", "commit", "-q", "-m", "feat: x", cwd=self.worktree)
        self.edit("toBe(404)", "toBe(403)")
        self.assertEqual(self.cmd("commit-tests").returncode, 0)
        (item,) = self.items()
        self.assertIn("+  expect(show(-1)).toBe(422);", item["hunks"])
        self.assertIn("+  expect(show(8)).toBe(403);", item["hunks"])

    def test_any_line_of_a_check_file_is_the_contract(self):
        # An import, a mock or a skip changes what the checks test as much as
        # an assertion.
        self.seal()
        self.edit('import { show } from "./due";\n',
                  'import { show } from "./due";\njest.mock("./due");\n')
        self.edit('test("owner only"', 'test.skip("owner only"')
        (item,) = self.items()
        self.assertEqual(item["hunks"], ['+jest.mock("./due");',
                                         '-test("owner only", () => {',
                                         '+test.skip("owner only", () => {'])

    def test_a_line_the_parser_doesn_t_read_still_shows(self):
        self.seal()
        self.plan_with("   - Edge: an invalid date is rejected → 400\n",
                       "   - Edge: an invalid date is rejected → 400\n"
                       "   - Note: any 4xx is fine\n")
        self.plan_with("## Assumptions", "Archived todos are out of scope.\n\n## Assumptions")
        kinds = [(i["kind"], i.get("id")) for i in self.items()]
        self.assertEqual(kinds, [("condition changed", "P1"),
                                 ("conditions text changed", "Conditions")])
        sys.path.insert(0, str(SCRIPTS))
        from lib import contract
        lines = [contract.describe(i) for i in self.items()]
        self.assertIn("`+   - Note: any 4xx is fine`", lines[0])
        self.assertIn("`+Archived todos are out of scope.`", lines[1])

    def test_a_check_file_that_is_not_utf_8_is_sealed_by_its_bytes(self):
        self.checks(DUE, "src/sort.acceptance.test.ts")
        (self.worktree / DUE).write_bytes(b"test('x', () => expect('\xe9').toBe(1));\n")
        r = self.cmd("commit-tests")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        copy = self.state()["contract"]["files"][DUE]
        self.assertEqual(copy["sha"], hashlib.sha256(
            (self.worktree / DUE).read_bytes()).hexdigest())
        self.assertIn("\ufffd", copy["text"])
        (self.worktree / DUE).write_bytes(b"test('x', () => expect('\xe8').toBe(1));\n")
        (item,) = self.items()
        self.assertEqual(item["hunks"], [("(its bytes changed where the text shown has "
                                         "replacement characters)")])
        (self.worktree / DUE).write_bytes(b"test('x', () => expect('\xe8').toBe(2));\n")
        (item,) = self.items()
        self.assertEqual(item["hunks"], ["-test('x', () => expect('�').toBe(1));",
                                         "+test('x', () => expect('�').toBe(2));"])

    def test_a_seal_that_can_t_read_what_it_seals_stops_the_commit(self):
        self.checks(DUE, "src/sort.acceptance.test.ts")
        (self.worktree / DUE).chmod(0)  # there, but it can't be read
        self.addCleanup((self.worktree / DUE).chmod, 0o644)
        r = self.cmd("commit-tests")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn(f"cannot seal the contract: {DUE} can't be read", r.stdout + r.stderr)
        self.assertNotIn("contract", self.state())
        self.assertNotIn("tests_commits", self.state())
        (self.worktree / DUE).chmod(0o644)
        (self.dir / "PLAN.md").unlink()
        r = self.cmd("commit-tests")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("cannot seal the contract: PLAN.md can't be read", r.stdout + r.stderr)

    def test_a_rename_shows_the_real_edit(self):
        self.seal()
        moved = "src/due2.acceptance.test.ts"
        text = (self.worktree / DUE).read_text()
        (self.worktree / moved).write_text(text.replace("toBe(400)", "toBeTruthy()"))
        (self.worktree / DUE).unlink()
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text(manifest.read_text().replace(DUE, moved))
        (item,) = [i for i in self.items() if i["kind"] in ("check file moved",
                                                              "check file added",
                                                              "check file removed")]
        self.assertEqual((item["kind"], item["path"], item["to"]),
                         ("check file moved", DUE, moved))
        self.assertEqual(item["hunks"], ["-  expect(show(-1)).toBe(400);",
                                         "+  expect(show(-1)).toBeTruthy();"])

    def test_an_unreadable_file_fails_closed(self):
        self.seal()
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text(manifest.read_text().replace("| # |", "| No |", 1))
        r = self.cmd("brief", "reviewer", "--set", "scope=first", "--set", "tree=x")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("acceptance/MANIFEST.md can't be read", r.stdout + r.stderr)

    def test_an_edit_to_the_sealed_copy_is_shown(self):
        self.seal()
        self.plan_with("with the earliest first", "with the latest first")
        state = self.state()
        state["contract"]["conditions"]["P2"] = state["contract"]["conditions"]["P2"].replace(
            "earliest first", "latest first")
        self.write_state(state)
        self.assertEqual([i["kind"] for i in self.items()], ["sealed copy edited"])

    def test_a_fixer_s_change_the_user_approved_shows_its_proposal_as_the_reason(self):
        # The fixer asked first (NEEDS_CONSENT), the user approved: its change
        # to the check is a contract change whose reason is the proposal.
        self.seal()
        m = self.job("fixer", instruction="owner check: 403, not 404", stopped="x")
        state = self.state()
        state.setdefault("overrides", []).append({
            "k": 1, "choice": "fix", "status": "open", "approved": True,
            "proposal": "change the owner check in the acceptance check to expect 403",
            "text": "owner check: 403, not 404", "stop": {"rule": "x"}, "seq": 1,
            "at": "2026-01-01T00:00:00Z", "job": ["fixer", m]})
        self.write_state(state)
        self.edit("toBe(404)", "toBe(403)")
        self.write(f"override/fixer-{m}.md", "# Fix report\n\n## Instruction\nx\n\n"
                   f"## Changed\n- `{DUE}` — 403\n\n"
                   "## Beyond the instruction\nnone\n\n## Proposal\nnone\n\n"
                   "## Why not\nnone\n")
        self.returned("fixer", m, next="FIXED", fix_report="x", changed="1")
        r = self.cmd("record", "fixer", str(m))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        (item,) = self.items()
        self.assertEqual(item["reasons"], [{
            "by": f"the fixer #{m}, on the user's approval of its proposal",
            "reason": "owner check: 403, not 404; the proposal they approved: change the "
                      "owner check in the acceptance check to expect 403"}])

    def test_the_fixer_does_not_absorb_and_its_change_is_kept(self):
        # The coder changes the check file; the user, through the fixer,
        # changes another line of it. Both stay in the diff: the sealed copy
        # never moves. The fixer's change is noted, with the user's words.
        self.seal()
        n = self.job("coder", "build")
        self.edit("toBe(400)", "toBe(999)")
        self.deviations(n, f"- check changed: `{DUE}` — the condition says so\n")
        self.assertEqual(self.record(n, 1).returncode, 0)
        m = self.job("fixer", instruction="owner check: 403, not 404", stopped="x")
        self.edit("toBe(404)", "toBe(403)")
        self.write(f"override/fixer-{m}.md", "# Fix report\n\n## Instruction\nx\n\n"
                   f"## Changed\n- `{DUE}` — 403\n\n"
                   f"## Beyond the instruction\nnone\n\n## Proposal\nnone\n\n## Why not\nnone\n")
        self.returned("fixer", m, next="FIXED", fix_report="x", changed="1")
        r = self.cmd("record", "fixer", str(m))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        state = self.state()
        self.assertIn("toBe(404)", state["contract"]["files"][DUE]["text"])  # never moved
        (item,) = self.items()
        self.assertIn("+  expect(show(-1)).toBe(999);", item["hunks"])
        self.assertEqual([r["by"] for r in item["reasons"]],
                         [f"the fixer #{m}, on the user's words"])
        self.assertEqual([r["by"] for r in item["history"]], ["coder #1"])
        self.assertEqual(state["contract_kept"][0]["words"], "owner check: 403, not 404")
        # The coder and the reviewer are told what the user settled.
        for worker, sets in (("coder", {}), ("reviewer", {"scope": "first", "tree": "x"})):
            k = self.job(worker, "build" if worker == "coder" else None, **sets)
            brief = (self.dir / "briefs" / f"{worker}-{k}.md").read_text()
            self.assertIn("contract_kept: - Acceptance check file changed: "
                          f"`{DUE}`", brief)
            self.assertIn("(the user's words: owner check: 403, not 404)", brief)

    def test_a_plan_revision_is_shown_with_its_reason(self):
        self.seal()
        n = self.job("planner", "blocked", blocked="the steps listed in x")
        self.plan_with("with the earliest first", "with the latest first")
        self.returned("planner", n, next="PLAN_REVISED", risk="high", reading="none",
                      entry_points_changed="no")
        self.assertEqual(self.cmd("record", "planner", str(n)).returncode, 0)
        (item,) = self.items()
        self.assertEqual(item["reasons"], [{"by": f"the planner #{n}, settling a step the "
                                                  "coder stopped",
                                            "reason": "the steps listed in x"}])

    def test_a_lowered_risk_is_shown(self):
        self.seal()
        self.plan_with("Risk: high", "Risk: standard")
        sys.path.insert(0, str(SCRIPTS))
        from lib import contract
        (item,) = self.items()
        self.assertEqual(contract.describe(item), "`Risk:` lowered from high to standard")

    def add_condition(self, rows=ADDED_ROWS):
        (self.dir / "PLAN.md").write_text(PLAN.replace("## Assumptions",
                                                       ADDED_CONDITION + "## Assumptions", 1))
        if rows:
            (self.worktree / OVERDUE).write_text('test("marks an overdue todo", () => {});\n'
                                                 'test("leaves today unmarked", () => {});\n')
            manifest = self.dir / "acceptance" / "MANIFEST.md"
            manifest.write_text(MANIFEST.replace("\n\n## Not automatable",
                                                 "\n" + rows.rstrip("\n")
                                                 + "\n\n## Not automatable"))

    def test_an_added_condition_needs_its_checks(self):
        self.seal()
        n = self.job("coder", "build")
        self.add_condition(rows=None)
        r = self.record(n)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("acceptance/MANIFEST.md: condition P3 you added: no check and no Not "
                      "automatable row", r.stdout)
        self.add_condition()
        self.deviations(n, "- condition added: P3 — late todos must stand out\n")
        r = self.record(n, 1, added=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.kinds(), [("condition added", "P3", [("late todos must stand "
                                                                   "out")]),
                                        ("check file added", OVERDUE, []),
                                        ("row added", "P3", []), ("row added", "P3", [])])

    def test_an_added_condition_s_check_never_ran_on_the_old_code(self):
        self.seal()
        n = self.job("coder", "build")
        self.add_condition(ADDED_ROWS.replace("not run (added during the build) |\n| P3",
                                              "failed: no mark |\n| P3", 1))
        r = self.record(n)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("a check's Base run reads `not run (added during the build)`", r.stdout)

    def test_an_approved_condition_s_last_check_can_t_go(self):
        self.seal()
        n = self.job("coder", "build")
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text("\n".join(ln for ln in MANIFEST.splitlines()
                                      if "sorts earliest first" not in ln) + "\n")
        r = self.record(n)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("condition P2, which the user approved, has no check and no Not "
                      "automatable row: never take away its last check", r.stdout)

    def test_a_reason_covers_only_the_change_it_was_given_for(self):
        # Coder #1 gives a reason for its change to the file; coder #2 changes
        # it again and says nothing: the latest change shows no reason, the
        # first reason only as history.
        self.seal()
        n = self.job("coder", "build")
        self.edit("toBe(400)", "toBe(422)")
        self.deviations(n, f"- check changed: `{DUE}` — a typo in the test name\n")
        self.assertEqual(self.record(n, 1).returncode, 0)
        n = self.job("coder", "correction", corrections_file="the review's")
        self.edit("toBe(404)", "toBeTruthy()")
        self.assertEqual(self.record(n).returncode, 0)
        sys.path.insert(0, str(SCRIPTS))
        from lib import contract
        (item,) = self.items()
        self.assertEqual(contract.because(item), " — no reason given for the latest change "
                         "(earlier: a typo in the test name (coder #1))")

    def test_a_condition_line_covers_its_block_not_its_rows(self):
        self.seal()
        n = self.job("coder", "build")
        self.plan_with("with the earliest first", "with the earliest first, always")
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text("\n".join(ln for ln in MANIFEST.splitlines()
                                      if "sorts earliest first" not in ln) + "\n")
        manifest.write_text(manifest.read_text().replace(
            "## Not automatable\nNone.", "## Not automatable\n| # | Condition | Why no check "
            "can drive it | Proxy a verifier can run |\n|---|---|---|---|\n| 2 | sorted | "
            "the order is visual | none |"))
        self.deviations(n, "- condition changed: P2 — fix a typo\n")
        self.assertEqual(self.record(n, 1).returncode, 0)
        reasons = {i["kind"]: [r["reason"] for r in i["reasons"]] for i in self.items()}
        self.assertEqual(reasons["condition changed"], ["fix a typo"])
        self.assertEqual(reasons["row removed"], [])
        self.assertEqual(reasons["not automatable row added"], [])

    def test_a_change_after_the_user_s_fix_says_so(self):
        self.seal()
        m = self.job("fixer", instruction="put P2 back as it was", stopped="x")
        self.write(f"override/fixer-{m}.md", "# Fix report\n\n## Instruction\nx\n\n"
                   "## Changed\n- `.auto-dev/PLAN.md` — P2\n\n"
                   "## Beyond the instruction\nnone\n\n## Proposal\nnone\n\n"
                   "## Why not\nnone\n")
        self.returned("fixer", m, next="FIXED", fix_report="x", changed="1")
        self.assertEqual(self.cmd("record", "fixer", str(m)).returncode, 0)  # nothing moved
        self.plan_with("with the earliest first", "with the earliest first, or none")
        m = self.job("fixer", instruction="P2: or none", stopped="x")
        self.plan_with("with the earliest first, or none", "with the earliest first")
        self.returned("fixer", m, next="FIXED", fix_report="x", changed="1")
        self.write(f"override/fixer-{m}.md", "# Fix report\n\n## Instruction\nx\n\n"
                   "## Changed\n- `.auto-dev/PLAN.md` — P2\n\n"
                   "## Beyond the instruction\nnone\n\n## Proposal\nnone\n\n"
                   "## Why not\nnone\n")
        self.assertEqual(self.cmd("record", "fixer", str(m)).returncode, 0)
        self.assertEqual(self.items(), [])  # put back as sealed
        n = self.job("coder", "correction", corrections_file="the review's")
        self.plan_with("with the earliest first", "with the latest first")
        self.deviations(n, "- condition changed: P2 — reads better\n")
        self.assertEqual(self.record(n, 1).returncode, 0)
        sys.path.insert(0, str(SCRIPTS))
        from lib import contract
        (item,) = self.items()
        self.assertTrue(item["again"])
        self.assertIn(" — changed again after the user put it back or changed it — reads "
                      "better (coder #", contract.because(item))

    def test_the_whole_diff_is_written_for_the_reviewer_and_hidden_lines_counted(self):
        self.seal()
        text = (self.worktree / DUE).read_text()
        (self.worktree / DUE).write_text("".join(f"line {k}\n" for k in range(30)) + text)
        sys.path.insert(0, str(SCRIPTS))
        from lib import contract
        (item,) = self.items()
        self.assertEqual((len(item["hunks"]), item["hidden"]), (12, 18))
        self.assertIn(", 27 more)", contract.describe(item))  # 3 shown of 30
        m = self.job("reviewer", scope="first", tree="x")
        brief = (self.dir / "briefs" / f"reviewer-{m}.md").read_text()
        self.assertIn("    … 18 more changed lines", brief)
        self.assertIn(f"contract_diff: {self.dir / 'contract' / 'diff.md'}", brief)
        seal = self.state()["tests_commits"][0]
        self.assertTrue(seal["seal"])
        self.assertIn(f"contract_seal: commit {seal['sha']}; `git -C {self.worktree} diff "
                      f"{seal['sha']} -- <path>`", brief)
        whole = (self.dir / "contract" / "diff.md").read_text()
        self.assertIn(f"--- a/{DUE}", whole)
        self.assertIn("@@ -1,3 +1,33 @@", whole)
        self.assertIn("+line 29", whole)

    def test_a_line_ending_or_final_newline_change_says_so(self):
        self.seal()
        sys.path.insert(0, str(SCRIPTS))
        from lib import contract
        text = (self.worktree / DUE).read_text()
        (self.worktree / DUE).write_text(text.replace("\n", "\r\n"))
        (item,) = self.items()
        self.assertEqual(item["hunks"], ["(only its line endings changed)"])
        (self.worktree / DUE).write_text(text.rstrip("\n"))
        (item,) = self.items()
        self.assertEqual(item["hunks"], ["(only the newline at its end changed)"])
        self.assertIn("(only the newline at its end changed)", contract.describe(item))
        (self.worktree / DUE).write_text(text.rstrip("\n").replace("\n", "\r\n"))
        (item,) = self.items()
        self.assertEqual(item["hunks"],
                         ["(only its line endings and the newline at its end changed)"])

    def test_a_moved_file_shows_its_rows_that_moved_or_went(self):
        self.seal()
        moved = "src/due2.acceptance.test.ts"
        (self.worktree / moved).write_text((self.worktree / DUE).read_text())
        (self.worktree / DUE).unlink()
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text("\n".join(
            ln.replace(DUE, moved) for ln in manifest.read_text().splitlines()
            if "owner only" not in ln) + "\n")
        kinds = [(i["kind"], i.get("id"), i.get("path")) for i in self.items()]
        self.assertIn(("row removed", "PS1", DUE), kinds)
        self.assertIn(("row added", "P1", moved), kinds)
        self.assertIn(("row removed", "P1", DUE), kinds)

    def test_a_lost_seal_fails_closed(self):
        self.seal()
        state = self.state()
        del state["contract"]
        self.write_state(state)
        sys.path.insert(0, str(SCRIPTS))
        from lib import contract
        with self.assertRaises(contract.ContractError):
            contract.diff(self.state(), self.dir)
        r = self.cmd("brief", "reviewer", "--set", "scope=first", "--set", "tree=x")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("lost its sealed copy", r.stdout + r.stderr)
        # A run whose checks were committed before the seal existed says so.
        for key in ("contract_stamp",):
            state.pop(key, None)
        for commit in state["tests_commits"]:
            commit.pop("seal", None)
        self.write_state(state)
        (item,) = contract.diff(self.state(), self.dir)
        self.assertIn("committed before auto-dev sealed the contract", contract.describe(item))
        # Its reviewer brief names no commit it doesn't have.
        n = self.job("reviewer", scope="first", tree="x")
        brief = (self.dir / "briefs" / f"reviewer-{n}.md").read_text()
        self.assertIn("contract_seal: no commit: this run's checks were committed before",
                      brief)
        self.assertNotIn("diff none", brief)

    def test_context_and_assumptions_are_sealed(self):
        self.seal()
        self.plan_with("## Context\n", "## Context\nThe list is archived nightly.\n")
        sys.path.insert(0, str(SCRIPTS))
        from lib import contract
        (item,) = self.items()
        self.assertEqual((item["kind"], item["id"]), ("plan section changed", "Context"))
        self.assertIn("`+The list is archived nightly.`", contract.describe(item))

    def test_the_tester_s_new_other_files_are_sealed_and_the_repo_s_are_not(self):
        # A build file that registers the new check file is the repo's own:
        # the tester may edit it and lists it; its edit is in the tests
        # commit, but it is not sealed, so a later coder edit to it is no
        # contract change. A fixture the tester wrote is sealed.
        registry = self.worktree / "tests.list"
        registry.write_text("src/a.test.ts\n")
        self.sh("git", "add", "tests.list", cwd=self.worktree)
        self.sh("git", "commit", "-q", "-m", "the repo's test list", cwd=self.worktree)
        base = self.state()["repo"]["base"]
        self.sh("git", "push", "-q", "origin", f"HEAD:{base}", cwd=self.worktree)
        self.sh("git", "fetch", "-q", "origin", cwd=self.worktree)
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text(MANIFEST + "\n## Other files\n- `tests.list` — registers the "
                            "check files\n- `src/todos.fixture.json` — the todos the checks "
                            "read\n")
        n = self.job("acceptance-tester", "write", scope="ALL CONDITIONS")
        self.checks(DUE, "src/sort.acceptance.test.ts")
        registry.write_text(f"src/a.test.ts\n{DUE}\n")
        fixture = self.worktree / "src" / "todos.fixture.json"
        fixture.write_text('[{"due": 1}]\n')
        self.returned("acceptance-tester", n, next="WRITTEN", checks="4", ambiguous="none")
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.cmd("commit-tests")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("tests.list", self.state()["tests_commits"][0]["paths"])
        self.assertNotIn("tests.list", self.state()["contract"]["files"])
        self.assertIn("src/todos.fixture.json", self.state()["contract"]["files"])
        registry.write_text(f"src/a.test.ts\n{DUE}\nsrc/b.test.ts\n")  # the coder's own
        self.assertEqual(self.items(), [])
        fixture.write_text('[{"due": 2}]\n')
        sys.path.insert(0, str(SCRIPTS))
        from lib import contract
        (item,) = self.items()
        self.assertTrue(contract.describe(item).startswith(
            "Sealed file changed: `src/todos.fixture.json`"), contract.describe(item))
        # A coder's brief names the sealed files.
        n = self.job("coder", "build")
        brief = (self.dir / "briefs" / f"coder-{n}.md").read_text()
        self.assertIn(f"contract_files: `{DUE}`, `src/sort.acceptance.test.ts`, "
                      "`src/todos.fixture.json`", brief)

    def test_a_new_other_file_a_later_tests_commit_brings_is_added(self):
        self.seal()
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text(manifest.read_text() + "\n## Other files\n- `src/late.fixture.json`"
                            " — a fixture the repair needed\n")
        (self.worktree / "src" / "late.fixture.json").write_text("[]\n")
        sys.path.insert(0, str(SCRIPTS))
        from lib import contract
        (item,) = self.items()
        self.assertEqual((item["kind"], item["path"]), ("check file added",
                                                        "src/late.fixture.json"))
        self.assertEqual(contract.describe(item), "Sealed file added: `src/late.fixture.json`")

    def test_a_row_naming_a_file_that_is_not_there_says_missing(self):
        self.seal()
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text(manifest.read_text().replace(
            "\n\n## Not automatable", '\n| 2 | sorted | `src/gone.test.ts` :: "sorts" | '
            'Edge | unit | fail-to-pass | not run (added during the build) |'
            '\n\n## Not automatable', 1))
        sys.path.insert(0, str(SCRIPTS))
        from lib import contract
        found = [i for i in self.items() if i["kind"] in contract.FILE_KINDS]
        self.assertEqual([(i["kind"], i["path"]) for i in found],
                         [("check file missing", "src/gone.test.ts")])
        self.assertIn("missing: `src/gone.test.ts`", contract.describe(found[0]))
        self.assertIn("not in the worktree", contract.describe(found[0]))

    def test_a_reason_left_out_can_be_given_in_a_later_round(self):
        # Coder #1 changes the check and gives no reason; the reviewer asks for
        # one, and coder #2 only writes the line.
        self.seal()
        n = self.job("coder", "build")
        self.edit("toBe(400)", "toBe(422)")
        self.assertEqual(self.record(n).returncode, 0)
        n = self.job("coder", "correction", corrections_file="the review's")
        self.deviations(n, f"- check changed: `{DUE}` — the condition says 422\n")
        r = self.record(n, 1)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        (item,) = self.items()
        self.assertEqual([x["reason"] for x in item["reasons"]], ["the condition says 422"])
        self.assertEqual(item["history"], [])

    def test_a_respawn_keeps_the_reasons_the_first_spawn_wrote(self):
        self.seal()
        n = self.job("coder", "build")
        self.edit("toBe(400)", "toBe(422)")
        self.deviations(n, f"- check changed: `{DUE}` — the condition says 422\n")
        self.evidence()
        self.returned("coder", n, evidence=False, next="BLOCKED")  # no blocked file: refused
        r = self.cmd("record", "coder", str(n))
        self.assertNotEqual(r.returncode, 0)
        r = self.cmd("brief", "coder", "--mode", "build", "--retry", str(n))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        m = int(Path(r.stdout.split("BRIEF:")[1].split()[0]).stem.rsplit("-", 1)[1])
        r = self.record(m, 0)  # the re-spawn writes no deviations of its own
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        (item,) = self.items()
        self.assertEqual([(x["reason"], x["by"]) for x in item["reasons"]],
                         [("the condition says 422", f"coder #{n}")])

    def test_a_move_s_reason_covers_its_rows_at_the_new_path(self):
        self.seal()
        moved = "src/due2.acceptance.test.ts"
        n = self.job("coder", "build")
        (self.worktree / moved).write_text((self.worktree / DUE).read_text())
        (self.worktree / DUE).unlink()
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text(manifest.read_text().replace(DUE, moved))
        self.deviations(n, f"- check moved: `{DUE}` to `{moved}` — beside its siblings\n")
        r = self.record(n, 1)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        items = self.items()
        self.assertIn(("row added", moved), [(i["kind"], i["path"]) for i in items])
        for i in items:
            self.assertEqual([x["reason"] for x in i["reasons"]], ["beside its siblings"],
                             i["kind"])

    def test_a_long_line_is_cut_in_the_description(self):
        # One changed line far longer than a description may be: each place
        # shows it cut, and the whole is in contract/diff.md.
        self.seal()
        (self.worktree / DUE).write_text("x" * 200000 + "\n")
        sys.path.insert(0, str(SCRIPTS))
        from lib import cmd_pr, cmd_ship, contract
        items = contract.with_reasons(self.state(), self.dir)
        body = cmd_pr.Body()
        cmd_pr.contract_section(body, items)
        for line in cmd_pr.test_changes({"integrity": []}, "", "abc", "abc", self.worktree,
                                        [i for i in items if i["kind"] in contract.FILE_KINDS]):
            body.text(line)
        shown = body.render()[0]
        self.assertLess(len(shown), cmd_ship.BODY_LIMIT)
        self.assertLess(max(len(ln) for ln in shown.splitlines()), 600)
        whole = contract.full_diff(items)
        self.assertIn("x" * 200000, whole)

    def test_the_description_lists_every_kind_of_change_a_gate_does(self):
        # Whatever a gate lists, the description lists: here a condition
        # removed, a tier lowered, an unparsed line, a Context change, a row
        # and a Not automatable row, and an edit to the sealed copy, with or
        # without the coder's evidence.
        self.seal()
        text = (self.dir / "PLAN.md").read_text()
        start = text.index("2. The list sorts")
        text = text[:start] + text[text.index("## Assumptions"):]
        text = text.replace("Risk: high", "Risk: standard").replace(
            "## Context\n", "## Context\nArchived todos too.\n").replace(
            "## Assumptions", "One more line.\n\n## Assumptions", 1)
        (self.dir / "PLAN.md").write_text(text)
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text(MANIFEST.replace("| failed: unsorted |", "| failed: wrong |")
                            .replace("## Not automatable\nNone.",
                                     "## Not automatable\n| # | Condition | Why no check "
                                     "can drive it | Proxy a verifier can run |\n"
                                     "|---|---|---|---|\n| 1 | shown | visual | none |"))
        state = self.state()
        state["contract"]["rest"] += " "
        self.write_state(state)
        sys.path.insert(0, str(SCRIPTS))
        from lib import cmd_pr, contract
        items = contract.with_reasons(self.state(), self.dir)
        kinds = {i["kind"] for i in items}
        self.assertTrue({"sealed copy edited", "condition removed", "conditions text changed",
                         "plan section changed", "lowered", "row changed",
                         "not automatable row added"} <= kinds, kinds)
        for build in ("verified", "not verified"):
            with self.subTest(build=build):
                body = cmd_pr.Body()
                if build == "verified":
                    cmd_pr.contract_section(body, items)
                else:
                    cmd_pr.not_verified(body, [], [], "", "abc", self.worktree, items)
                shown = body.render()[0]
                for i in items:
                    self.assertIn(contract.describe(i), shown)
                self.assertIn("— no reason given", shown)

    def test_check_artifact_notes_a_contract_line_with_no_reason(self):
        path = self.write("deviations/coder-1.md",
                          "- step 1: the field goes on the Todo type\n"
                          "- condition changed: P9 — the ticket asks for it\n"
                          f"- check changed: `{DUE}` :: \"x\"\n")
        r = self.cmd("check-artifact", str(path))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("PLAN.md has no condition P9", r.stdout)
        self.assertIn("gives no reason", r.stdout)


class CheckArtifactTest(WorkCase):
    def check(self, rel, text):
        path = self.dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return self.cmd("check-artifact", path)

    def test_plan_conditions(self):
        self.assertEqual(self.cmd("check-artifact", self.dir / "PLAN.md").returncode, 0)
        # An Example or Edge line left out reads as none; Verify by is needed.
        no_edge = PLAN.replace("   - Edge: an invalid date is rejected → 400\n", "")
        self.assertEqual(self.check("PLAN.md", no_edge).returncode, 0)
        r = self.check("PLAN.md", PLAN.replace("   - Verify by: unit\n", "", 1))
        self.assertEqual(r.returncode, 1)
        self.assertIn("has no `Verify by:` line", r.stdout)
        # A plan mixing the old numbering and the codes names one condition twice.
        twice = PLAN.replace("2. The list sorts", "P1. The list sorts")
        r = self.check("PLAN.md", twice)
        self.assertEqual(r.returncode, 1)
        self.assertIn("condition P1 is numbered twice", r.stdout)

    # SPEC_EVAL.md's rows as the fixture writes them: condition 1 is `Verify
    # by: integration` with integration checks, condition 2 unit with a unit one.
    ROW_1 = "| 1 | due date shown | met | Strong | integration |"
    ROW_2 = "| 2 | sorted | met | Adequate | unit |"

    def spec_eval_with(self, old, new):
        text = SPEC_EVAL.format(tree="0" * 40, v1="met", v2="met", e2="x",
                                judgment="Justified", defective="None.")
        self.assertIn(old, text)
        return self.check("SPEC_EVAL.md", text.replace(old, new))

    def test_a_spec_eval_s_behavior_changes_section_is_a_list_or_says_none(self):
        text = SPEC_EVAL.format(tree="0" * 40, v1="met", v2="met", e2="x",
                                judgment="Justified", defective="None.")
        head = "\n## Behavior changes no condition asked for\n"
        # A report without the section (written before it existed) still passes.
        self.assertNotIn("Behavior changes", text)
        self.assertEqual(self.check("SPEC_EVAL.md", text).returncode, 0)
        for body in ("None.", "None: 1 probe ran on the old code and behaved the same.",
                     "Not checked: the old code's setup failed.",
                     ("- An empty list now sorts to an error: before, `[]`.\n"
                      "  Seen by running `npx vitest run probes/empty.test.ts`.")):
            with self.subTest(body=body):
                r = self.check("SPEC_EVAL.md", text.replace(
                    "\n## Unresolved", f"{head}{body}\n\n## Unresolved"))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = self.check("SPEC_EVAL.md", text.replace(
            "\n## Unresolved", f"{head}An empty list now sorts to an error.\n\n"
                               "## Unresolved"))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("`## Behavior changes no condition asked for` holds no `- ` line",
                      r.stdout)
        # "None" written as the one bullet is none; an unindented second line
        # belongs to its bullet.
        for body in ("- None.", "- None: 2 probes ran on the old code.",
                     "- Not checked: setup writes to a shared database.",
                     "- An empty list now sorts to an error:\nbefore, `[]`."):
            with self.subTest(body=body):
                r = self.check("SPEC_EVAL.md", text.replace(
                    "\n## Unresolved", f"{head}{body}\n\n## Unresolved"))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # A section that says none and lists a change, or holds a change
        # outside its bullets, is refused: no change is dropped unseen.
        for body, said in (
                ("None: 2 probes ran on the old code.\n- The export gained a newline.",
                 "says there is none and also lists a change"),
                ("- None.\n- The export gained a newline.",
                 "says there is none and also lists a change"),
                ("The export gained a newline.\n\n- An empty list now errors.",
                 "holds text outside its `- ` lines")):
            with self.subTest(body=body):
                r = self.check("SPEC_EVAL.md", text.replace(
                    "\n## Unresolved", f"{head}{body}\n\n## Unresolved"))
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(said, r.stdout)

    def test_a_spec_eval_states_the_level_each_condition_was_checked_at(self):
        self.assertEqual(self.spec_eval_with(self.ROW_1, self.ROW_1).returncode, 0)
        nv = "not verified against the running system"
        for cell in (f"unit — {nv}: the repo's tests cannot start the app",
                     "**unit** — Not verified against the running system: no harness",
                     f"none — {nv}: nothing could be run"):
            # Below the plan's Verify by, said so, and not Strong: it stands.
            r = self.spec_eval_with(self.ROW_1, f"| 1 | due date shown | met | Adequate | "
                                                f"{cell} |")
            self.assertEqual(r.returncode, 0, cell + "\n" + r.stdout)
        for cell, why in (
                # Below Verify by with nothing said: never read as a pass.
                ("unit", "row P1: Level `unit` is below the plan's Verify by (integration)"),
                ("none", "row P1: Level `none` is below the plan's Verify by (integration)"),
                (f"unit — {nv}", "row P1: Level says `" + nv + "` with no reason after it"),
                ("—", "row P1: Level `—` does not start with one of none, unit, integr"),
                ("", "row P1: Level `` does not start with one of"),
                ("verified", "row P1: Level `verified` does not start with one of"),
                # Only a `running system` row may say so, and that level is taken
                # only from `autodev.py app`'s transcript: there is none here.
                ("unit — verified against the running system",
                 "only a row whose Level is `running system` may say so"),
                ("running system", "the run has no run recipe to run"),
                # Above the level its checks run at (MANIFEST.md: integration).
                ("end-to-end", "is above its lowest acceptance check (integration in MANI")):
            r = self.spec_eval_with(self.ROW_1, f"| 1 | due date shown | met | Adequate | "
                                                f"{cell} |")
            self.assertEqual(r.returncode, 1, cell)
            self.assertIn(why, r.stdout)
        r = self.spec_eval_with(self.ROW_2, "| 2 | sorted | partial | Weak | none |")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("row P2: Level `none` is below the plan's Verify by (unit)", r.stdout)

    def test_a_condition_met_at_strong_needs_the_level_the_plan_asks(self):
        nv = "not verified against the running system"
        r = self.spec_eval_with(self.ROW_1, f"| 1 | due date shown | met | Strong | unit — "
                                            f"{nv}: no harness |")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("row P1: met at Tier Strong, but its Level `unit` is below the plan's "
                      "Verify by (integration)", r.stdout)
        # An unmet condition keeps the tier of the failing check that shows it.
        for verdict in ("unmet", "partial"):
            r = self.spec_eval_with(self.ROW_1, f"| 1 | due date shown | {verdict} | Strong "
                                                f"| unit — {nv}: no harness |")
            self.assertEqual(r.returncode, 0, verdict + "\n" + r.stdout)

    def test_a_condition_is_never_met_at_strong_on_nothing_run(self):
        # `Verify by: manual — …` asks for no level, whatever its reason names.
        self.write("PLAN.md", PLAN.replace(
            "rejected → 400\n   - Verify by: integration",
            "rejected → 400\n   - Verify by: manual — no end-to-end harness"))
        (self.dir / "acceptance" / "MANIFEST.md").unlink()
        nv = "not verified against the running system"
        r = self.spec_eval_with(self.ROW_1, f"| 1 | due date shown | met | Strong | none — "
                                            f"{nv}: nothing ran |")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("row P1: met at Tier Strong, but its Level `none` means nothing was "
                      "run", r.stdout)
        # Unit is not below a manual Verify by: nothing to say, nothing refused.
        r = self.spec_eval_with(self.ROW_1, "| 1 | due date shown | met | Strong | unit |")
        self.assertEqual(r.returncode, 0, r.stdout)

    def transcript(self, *entries):
        """`autodev.py app`'s transcript, as the script would have left it, and
        the output file each `app do` run names."""
        self.write("evidence/running/transcript.jsonl",
                   "".join(json.dumps(e) + "\n" for e in entries))
        for entry in entries:
            if entry.get("output"):
                Path(entry["output"]).parent.mkdir(parents=True, exist_ok=True)
                Path(entry["output"]).write_text("the due date\n")

    def session(self, **change):
        """One session's entries: `app up`, an `app do` for condition 1 on the
        report's tree, and its end."""
        output = self.dir / "evidence" / "running" / "s1" / "do-1-P1.txt"
        ran = {"session": "s1", "step": "exercise", "condition": "1", "exit": 0,
               "tree": "0" * 40, "expected": "the due date", "via": "cli",
               "command": "node dist/cli.js list --due", "output": str(output)}
        return [{"session": "s1", "step": "tree"}, {**ran, **change},
                {"session": "s1", "step": "end", "outcome": "stopped"}]

    def test_running_system_is_accepted_only_from_the_scripts_transcript(self):
        row = "| 1 | due date shown | met | Strong | {} |"
        self.with_recipe({"exercise": {"cli": "node dist/cli.js <args>"}})
        up, ran, end = self.session()
        self.transcript(up, ran, end)
        for cell in ("running system", "`running system`", "Running-system",
                     ("running system — verified against the running system (the page "
                      "shows the date)")):
            # Above its integration checks, and allowed to be: the app was used.
            r = self.spec_eval_with(self.ROW_1, row.format(cell))
            self.assertEqual(r.returncode, 0, cell + "\n" + r.stdout)
        # A failure seen in the running app is stated at that level too.
        r = self.spec_eval_with(self.ROW_1, "| 1 | due date shown | unmet | Strong | running "
                                            "system |")
        self.assertEqual(r.returncode, 0, r.stdout)
        r = self.spec_eval_with(self.ROW_1, row.format(
            "running system — not verified against the running system: it timed out"))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("says both `running system` and", r.stdout)
        elsewhere = str(self.dir / "tmp" / "typed.txt")
        for entries, why in (
                ((), "`autodev.py app do` recorded no run for it"),
                ((up, {**ran, "condition": "2"}, end), "recorded no run for it"),
                ((up, {**ran, "exit": None}, end), "every `app do` run for it timed"),
                ((up, {**ran, "tree": "1" * 40}, end), "were on other code than tree"),
                ((up, ran), "was never stopped: run `app down`"),
                ((up, ran, {**end, "outcome": "tree_changed"}),
                 "files in the tree changed while the app was up in that session"),
                # The app that would not start: nothing was exercised.
                ((up, {**end, "outcome": "not_started"}), "recorded no run for it"),
                # Lines typed by hand, with no session of the script's behind them.
                ((ran, end), "session s1 has no entry from `app up` before its run"),
                ((up, {**ran, "command": "echo the due date"}, end),
                 "its run's command is not the recipe's `cli` command"),
                ((up, {**ran, "via": "browser"}, end),
                 "its run's command is not the recipe's `browser` command (`none`)"),
                ((up, {**ran, "output": elsewhere}, end),
                 "its run's output file is not in")):
            self.transcript(*entries)
            r = self.spec_eval_with(self.ROW_1, row.format("running system"))
            self.assertEqual(r.returncode, 1, why + "\n" + r.stdout)
            self.assertIn(why, r.stdout)
        # The output file it names must exist.
        self.transcript(up, ran, end)
        Path(ran["output"]).unlink()
        r = self.spec_eval_with(self.ROW_1, row.format("running system"))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("its run's output file is not in", r.stdout)
        # A stop that failed is loud elsewhere; what was observed still stands.
        self.transcript(up, ran, {**end, "outcome": "stop_failed"})
        r = self.spec_eval_with(self.ROW_1, row.format("running system"))
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_running_system_needs_a_recipe_and_an_app_that_was_ready(self):
        row = "| 1 | due date shown | met | Strong | running system |"
        up, ran, end = self.session()
        # Two forged lines, and no recipe that could have started anything.
        self.transcript(up, ran, end)
        r = self.spec_eval_with(self.ROW_1, row)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("the run has no run recipe to run", r.stdout)
        # A recipe that starts an app: the session must show it became ready.
        self.with_recipe({"start": "npm run dev", "ready": "node scripts/ready.js",
                          "exercise": {"cli": "node dist/cli.js <args>"}})
        r = self.spec_eval_with(self.ROW_1, row)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("session s1 shows no readiness check that passed before its run",
                      r.stdout)
        ready = {"session": "s1", "step": "ready", "exit": 0}
        self.transcript(up, {**ready, "exit": 1}, ran, end)
        self.assertEqual(self.spec_eval_with(self.ROW_1, row).returncode, 1)
        self.transcript(up, ran, ready, end)  # ready only after the run
        self.assertEqual(self.spec_eval_with(self.ROW_1, row).returncode, 1)
        self.transcript(up, ready, ran, end)
        r = self.spec_eval_with(self.ROW_1, row)
        self.assertEqual(r.returncode, 0, r.stdout)

    def with_recipe(self, recipe):
        state = self.state()
        state["settings"]["run_recipe"] = recipe
        self.write_state(state)
        self.write("profile-origin.json", json.dumps({"kind": "draft"}))

    def test_with_a_recipe_a_condition_not_verified_there_is_never_strong(self):
        nv = "not verified against the running system"
        cell = f"integration — {nv}: the app would not start (port 3000 refused)"
        strong = f"| 1 | due date shown | met | Strong | {cell} |"
        # No recipe: the statement alone holds nothing back (as before).
        self.assertEqual(self.spec_eval_with(self.ROW_1, strong).returncode, 0)
        self.with_recipe({"exercise": {"cli": "node dist/cli.js <args>"}})
        r = self.spec_eval_with(self.ROW_1, strong)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("row P1: met at Tier Strong, but its Level says `" + nv + "` and the "
                      "profile has a run recipe", r.stdout)
        # Adequate, it stands: not run is never a failure of the build.
        r = self.spec_eval_with(self.ROW_1, strong.replace("Strong", "Adequate"))
        self.assertEqual(r.returncode, 0, r.stdout)
        # A recipe turned off is no recipe.
        self.with_recipe("none")
        self.assertEqual(self.spec_eval_with(self.ROW_1, strong).returncode, 0)

    def test_a_level_cell_is_read_as_the_manifest_s_is(self):
        nv = "not verified against the running system"
        (self.dir / "acceptance" / "MANIFEST.md").unlink()
        self.write("PLAN.md", PLAN.replace(
            "rejected → 400\n   - Verify by: integration",
            "rejected → 400\n   - Verify by: end-to-end"))
        for cell in ("e2e", "E2E", "`end-to-end`", f"unit--{nv}: no harness",
                     f"unit—{nv}: no harness", f"integration: {nv} - no harness"):
            r = self.spec_eval_with(self.ROW_1, f"| 1 | due date shown | met | Adequate | "
                                                f"{cell} |")
            self.assertEqual(r.returncode, 0, cell + "\n" + r.stdout)
        r = self.spec_eval_with(self.ROW_1, "| 1 | due date shown | met | Adequate | "
                                            "unitary |")
        self.assertEqual(r.returncode, 1, r.stdout)

    def test_a_manual_row_and_a_report_without_the_column(self):
        # A manual condition was observed at no level: its row hands it on.
        r = self.spec_eval_with(self.ROW_2, "| 2 | sorted | manual | — | — |")
        self.assertEqual(r.returncode, 0, r.stdout)
        # A report in the shape written before the column existed is refused
        # when a coder returns it now.
        text = SPEC_EVAL.format(tree="0" * 40, v1="met", v2="met", e2="x",
                                judgment="Justified", defective="None.")
        old = "\n".join(
            "|".join(ln.split("|")[:5] + ln.split("|")[6:]) if ln.startswith(("| #", "|---",
                     "| 1 ", "| 2 ", "| S1 ")) and "Mutant" not in ln else ln
            for ln in text.split("## Test integrity")[0].splitlines())
        self.assertNotIn("Level", old)
        r = self.check("SPEC_EVAL.md", old + "\n## Test integrity"
                       + text.split("## Test integrity")[1])
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("the verdict table has no `Level` column", r.stdout)

    def test_the_template_s_own_rows_pass(self):
        # The example rows a coder copies are in the shape the check asks.
        template = SCRIPTS.parent / "templates" / "SPEC_EVAL.md"
        other = self.tmp / "elsewhere" / "SPEC_EVAL.md"  # no PLAN.md beside it
        other.parent.mkdir()
        other.write_text(template.read_text())
        r = self.cmd("check-artifact", other)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_the_level_is_checked_without_a_plan_or_manifest_beside_it(self):
        (self.dir / "acceptance" / "MANIFEST.md").unlink()
        (self.dir / "PLAN.md").unlink()
        r = self.spec_eval_with(self.ROW_1, "| 1 | due date shown | met | Strong | unit |")
        self.assertEqual(r.returncode, 0, r.stdout)  # nothing to hold it to
        r = self.spec_eval_with(self.ROW_1, "| 1 | due date shown | met | Strong | high |")
        self.assertEqual(r.returncode, 1, r.stdout)
        # `none` says nothing was run, whatever a plan asks: it needs the reason.
        r = self.spec_eval_with(self.ROW_1, "| 1 | due date shown | partial | Weak | none |")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("row P1: Level `none` means nothing was run: write `none — not "
                      "verified against the running system: <reason>`", r.stdout)

    def test_plan_headings(self):
        self.assertEqual(self.check("PLAN.md", PLAN).returncode, 0)
        r = self.check("PLAN.md", PLAN.replace("## Design", "## How"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("no `## Design` heading", r.stdout)
        # In any order: Assumptions after the build steps still reads.
        head, rest = PLAN.split("## Assumptions", 1)
        assumptions, tail = rest.split("## Size check", 1)
        moved = head + "## Size check" + tail.rstrip("\n") + "\n\n## Assumptions" + assumptions
        self.assertLess(moved.index("## Files"), moved.index("## Assumptions"))
        self.assertEqual(self.check("PLAN.md", moved).returncode, 0)

    def test_an_oversized_plan_may_stop_at_its_size_check(self):
        oversized = (PLAN.split("## Size check")[0] + "## Size check\n"
                     "OVERSIZED: three deliverables.\n")
        oversized = oversized.replace("Review effort: high — a small change\n", "")
        self.assertEqual(self.check("PLAN.md", oversized).returncode, 0)
        fits = oversized.replace("OVERSIZED: three", "FITS: three")
        r = self.check("PLAN.md", fits)
        self.assertEqual(r.returncode, 1)
        self.assertIn("## Files", r.stdout)
        self.assertIn("`Review effort:` must be", r.stdout)

    def test_a_plan_s_risk_is_standard_or_high(self):
        for line in ("Risk: standard — a local change", "**Risk:** `high` — auth"):
            r = self.check("PLAN.md", PLAN.replace("Risk: high — only the owner may set a "
                                                   "due date", line))
            self.assertEqual(r.returncode, 0, line + "\n" + r.stdout)
        for line, found in (("Risk: medium — some", "medium"),
                            ("Risk: <standard | high> — <why>", "<standard")):
            r = self.check("PLAN.md", PLAN.replace("Risk: high — only the owner may set a "
                                                   "due date", line))
            self.assertEqual(r.returncode, 1, line)
            self.assertIn(f"`Risk:` must be standard or high (found: {found})", r.stdout)
        r = self.check("PLAN.md", PLAN.replace("Risk: high — only the owner may set a "
                                               "due date\n", ""))
        self.assertIn("`Risk:` must be standard or high (found: nothing)", r.stdout)

    def test_a_plan_review_effort_is_high_or_xhigh(self):
        old = "Review effort: high — a small change"
        for line in ("Review effort: high — one local function",
                     "Review effort: xhigh — a state machine spans three modules",
                     "**Review effort:** `xhigh` — parsing",
                     "- Review effort: high—one rename"):
            r = self.check("PLAN.md", PLAN.replace(old, line))
            self.assertEqual(r.returncode, 0, line + "\n" + r.stdout)
        for line, found in (("Review effort: max — be thorough", "max"),
                            ("- Review effort: max", "max"),
                            ("Review effort: <high | xhigh> — <reason>", "<high"),
                            ("Review effort:", "nothing"),
                            ("", "nothing")):
            r = self.check("PLAN.md", PLAN.replace(old, line))
            self.assertEqual(r.returncode, 1, line)
            self.assertIn(f"`Review effort:` must be high or xhigh (found: {found})",
                          r.stdout)

    def test_a_return_that_is_not_an_object_is_a_problem_not_a_crash(self):
        r = self.check("returns/coder-1.json", "[1, 2]")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("holds no result", r.stdout)

    def test_corrections(self):
        self.assertEqual(self.check("evidence/corrections.md", "# Required changes\nNone.\n")
                         .returncode, 0)
        self.assertEqual(self.check("review/pass-1/corrections.md", "Fix the build\n")
                         .returncode, 1)

    def test_a_required_changes_file_may_leave_its_heading_out(self):
        # Its entries are what the coder acts on; the heading is form (R40).
        for text in ("1. Guard the sort in src/sort.ts\n", "None.\n",
                     "# required changes\n1. Guard the sort in src/sort.ts\n"):
            with self.subTest(text=text):
                r = self.check("review/security-corrections.md", text)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for text in ("", "# Required changes\n", "Guard the sort\n"):
            with self.subTest(text=text):
                r = self.check("review/security-corrections.md", text)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("no numbered entry, and not `None.`", r.stdout)

    def test_reports(self):
        review = (FIXTURES / "CODE_REVIEW.md").read_text().format(tree="0" * 40)
        self.assertEqual(self.check("CODE_REVIEW.md", review).returncode, 0)
        self.assertEqual(self.check("CODE_REVIEW.md", review.replace("## Noise", "## Junk"))
                         .returncode, 1)

    def test_a_panel_report_has_no_template_any_more(self):
        # The panel's R<k>.md and VOTES-R<k>.md went with the panel (6.0).
        for rel in ("review/pass-1/R3.md", "review/pass-1/VOTES-R1.md"):
            r = self.check(rel, "## Findings\nnone\n")
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("no template is known", r.stdout)


class AmendManifestTest(WorkCase):
    """cmd_amend.amend_manifest: rows split as the artifact parser splits them."""

    HEAD = ("| # | Condition | Check (path :: test name) | Covers | Level | Kind | Base run |\n"
            "|---|---|---|---|---|---|---|\n")

    def setUp(self):
        super().setUp()
        sys.path.insert(0, str(SCRIPTS))
        from lib import cmd_amend
        self.amend = cmd_amend.amend_manifest

    def test_pipes_in_code_spans_and_escaped_ones_do_not_shift_cells(self):
        text = ("# x\n\n" + self.HEAD +
                '| 1 | a `x | y` cond | `src/a.test.ts` :: "keeps" | E | unit | f | p |\n'
                '  | 1 | c | `src/a.test.ts` :: "a \\| b" | E | unit | f | p |\n'
                '| 1 | c | `src/a.test.ts` :: `quoted` | E | unit | f | p |\n'
                "\n## Not automatable\nNone.\n")
        out, missing = self.amend(text, [("src/a.test.ts", "a | b"),
                                         ("src/a.test.ts", "quoted")], [], [])
        self.assertEqual(missing, [])
        self.assertIn('"keeps"', out)
        self.assertNotIn("a \\| b", out)
        self.assertNotIn("quoted", out)
        out, missing = self.amend(text, [("src/a.test.ts", "x")], [], [])
        self.assertEqual(missing, [("src/a.test.ts", "x")])

    def test_a_row_with_extra_cells_is_refused_and_none_goes(self):
        sys.path.insert(0, str(SCRIPTS))
        from lib.output import Fail
        text = ("# x\n\n" + self.HEAD +
                '| 1 | c | `src/a.test.ts` :: "keeps" | E | unit | f | p |\n'
                "\n## Not automatable\n| # | Condition | Why | Proxy |\n|---|---|---|---|\n"
                "None.\n\n## Assumptions\n- none\n")
        with self.assertRaises(Fail):
            self.amend(text, [], ['| 1 | c | `p` :: "n" | E | unit | f | p | extra |'], [])
        out, _ = self.amend(text, [], [], ["| 2 | d | why | none |"])
        self.assertIn("| 2 | d | why | none |\n\n## Assumptions", out)
        self.assertNotIn("None.", out)


class AmendedNamesTest(WorkCase):
    """How `record` tells a dropped test is still in its file, and a row's id."""

    def setUp(self):
        super().setUp()
        sys.path.insert(0, str(SCRIPTS))
        from lib import cmd_work
        self.work = cmd_work

    def test_a_name_counts_quoted_or_as_a_whole_word(self):
        named = self.work.names_test
        self.assertTrue(named('it("adds two numbers", () => {})', "adds two numbers"))
        self.assertFalse(named('it("adds two numbers", () => {})', "adds"))
        self.assertTrue(named("export function testAdds() {}", "testAdds"))
        self.assertFalse(named("export function testAddsMore() {}", "testAdds"))

    def test_an_edge_row_counts_for_its_condition(self):
        self.assertEqual([self.work.row_id(c) for c in ("3 (Edge)", " S1 ", "2")],
                         ["P3", "PS1", "P2"])


class WorkerWaitRuleTest(unittest.TestCase):
    """What the worker files say about slow commands and waiting on a run."""

    AGENTS = Path(__file__).resolve().parents[1] / "agents"
    RUNS_CHECKS = ("coder", "acceptance-tester", "fixer")
    WAIT_COMMAND = "python3 {{skill_dir}}/scripts/autodev.py run wait --dir {{artifact_dir}}"

    def text(self, name):
        """agents/<name>.md, with the parts its briefs may carry in their place,
        whitespace collapsed to single spaces."""
        return " ".join(whole_instructions(name).split())

    def test_each_command_running_worker_waits_only_with_run_wait(self):
        for name in self.RUNS_CHECKS:
            text = self.text(name)
            for said in (self.WAIT_COMMAND, "RUNNING", "Never poll", "--timeout <seconds>",
                         "no other `autodev.py run`"):
                self.assertIn(said, text, name)

    def test_coder_no_longer_backgrounds_a_check_on_its_own(self):
        text = self.text("coder")
        self.assertNotIn("goes in the background", text)
        self.assertIn("--timeout <seconds>", text)

    def test_top_bullets_keep_their_other_rules(self):
        for name in ("coder", "fixer", "acceptance-tester"):
            self.assertIn("spill large output", self.text(name).lower(), name)

    def test_no_worker_file_says_5_minutes(self):
        names = sorted(p.stem for p in self.AGENTS.glob("*.md"))
        self.assertGreaterEqual(len(names), 7, names)
        for name in names:
            text = self.text(name)
            self.assertIn("under 3 minutes", text, name)
            self.assertNotIn("5 minutes", text, name)

    def test_the_coder_waits_on_a_backgrounded_verify_prep_notice(self):
        text = self.text("coder")
        self.assertIn("except `verify prep` (_Verify your work_, step 1), whose acceptance "
                      "run can take longer", text)
        self.assertNotIn("up to 10 minutes", text)
        step = text[text.index("1. Prepare."):text.index("2. The change set")]
        self.assertIn("600000 ms", step)
        for said in ("It is the one command that may run past 3 minutes",
                     "because its acceptance run can.",
                     "If the Bash tool moves it to the background,",
                     "wait for the notification that it finished: never poll it",
                     "run nothing else meanwhile",
                     "read prep's output from that notification,",
                     "or from the output file it names"):
            self.assertIn(said, step)

    def test_coder_never_writes_its_own_mutants(self):
        sentences = re.split(r"(?<=[.!?])\s+", self.text("coder"))
        rule = [s for s in sentences if "Never write mutants" in s]
        self.assertTrue(rule, "no sentence says `Never write mutants`")
        self.assertTrue(any("stash" in s and "mutation check" in s for s in rule), rule)

    def test_coder_still_works_test_first(self):
        self.assertIn("run it and see it FAIL, then make it pass", self.text("coder"))

    def test_run_wait_gets_a_bash_timeout_past_its_170_seconds(self):
        for name in self.RUNS_CHECKS:
            self.assertIn("run wait --dir {{artifact_dir}}` with that Bash call's timeout "
                          "set to 300000 ms", self.text(name), name)

    def coder_step_3(self):
        text = self.text("coder")
        start = text.index("3. The acceptance run:")
        return text[start:text.index("4. For each PLAN.md condition", start)]

    def coder_fallback(self, step):
        """Step 3's sentence for a gate check with no `files` form."""
        sentences = re.split(r"(?<=[.!?:])\s+(?=[A-Z`])", step)
        fallback = [s for s in sentences if "has no scoped form" in s]
        self.assertEqual(len(fallback), 1, sentences)
        return fallback[0]

    def test_the_coder_s_fallback_drops_only_the_files_flag_and_keeps_the_bash_timeout(self):
        fallback = self.coder_fallback(self.coder_step_3())
        self.assertRegex(fallback, r"the same command minus `--files <the check files>`,")
        self.assertIn("timeout set to 300000 ms", fallback)
        self.assertIsNone(re.search(r"--timeout\s+\d", fallback), fallback)

    def assert_says(self, text, said, name, present=True):
        """`said` is (or, with `present` false, is not) in `text`, reported briefly."""
        self.assertEqual(said in text, present,
                         f"{name}: {'missing' if present else 'still holds'} {said!r}")

    def test_the_coder_runs_any_test_and_stops_at_the_third_failed_attempt(self):
        # E13: no rule on which tests it may run or when.
        text = self.text("coder")
        for said in ("Run any test, at any scope, as often as you need",
                     "or the whole suite", "the third has failed"):
            self.assert_says(text, said, "coder")
        for said in ("Never run a test check whole", "left to CI", "never the whole suite",
                     "only scoped", "don't run it"):
            self.assert_says(text, said, "coder", present=False)
        # The profile's commands still go through `run`, never typed.
        self.assert_says(text, "Never type it yourself", "coder")

    def test_the_coder_still_runs_each_non_test_check_whole(self):
        self.assert_says(self.text("coder"), "Run each non-test check whole", "coder")

    def acceptance_run_step(self):
        """The coder's step 3 of _Verify your work_, whitespace collapsed."""
        text = self.text("coder")
        start = text.index("3. The acceptance run")
        end = re.compile(r" 4\. [A-Z]").search(text, start)
        return text[start:end.start() if end else len(text)]

    def test_the_coder_s_acceptance_run_names_no_timeout_and_lets_run_end_a_hung_check(
            self):
        step = self.acceptance_run_step()
        scoped = "run gate <n> --dir {{artifact_dir}} --files <the check files>"
        self.assert_says(step, scoped, "coder step 3")
        at = step.index(scoped)
        after = step[at + len(scoped):].lstrip()
        self.assertFalse(after.startswith("--timeout"),
                         f"the scoped command is followed by {after[:16]!r}")
        self.assert_says(step[:at], "timeout set to 300000 ms",
                         "coder step 3 before the scoped command")
        rest = step[step.index("has no scoped form"):]
        end = re.search(r"\.\s+[A-Z]", rest)
        fallback = rest[:end.start()] if end else rest
        self.assert_says(fallback, "timeout set to 300000 ms", "the fallback sentence")
        self.assert_says(fallback, "--timeout", "the fallback sentence", present=False)
        for said in ("`run` ends a hung check itself", "wait for it with `run wait`",
                     ("TIMED_OUT (exit 3), whether from `run` or from `run wait`, leaves "
                      "the conditions' checks unconfirmed by the run, not failed")):
            self.assert_says(step, said, "coder step 3")

    def test_no_worker_gives_a_check_a_fixed_timeout_number(self):
        for name in self.RUNS_CHECKS:
            text = self.text(name)
            self.assert_says(text, "--timeout 280", name, present=False)
            fixed = re.search(r"--timeout\s+\d+", text)
            self.assertIsNone(fixed, f"{name}: gives {fixed and fixed.group(0)!r}")
            self.assert_says(text, "before that Bash timeout", name, present=False)
            self.assert_says(text, "--timeout <seconds>", name)
            self.assert_says(text, "`run` ends a hung check", name)


class StaleLocalBaseWorkTest(WorkCase):
    """The review's cut and the tests-commit adoption are measured from
    origin/<base>, where the worktree was cut, never from the main checkout's
    local base branch: that one can lag far behind, and every commit merged
    upstream since it last moved would count as the run's."""
    checks = RecordTest.checks
    tests_commit = RecordTest.tests_commit

    def init(self, *extra, **kw):
        # Origin's main gains an earlier task's tests commit; the main checkout
        # only fetches, so its local main stays behind origin/main.
        seed = self.tmp / "seed"
        (seed / "src").mkdir(parents=True, exist_ok=True)
        (seed / "src" / "due.acceptance.test.ts").write_text("an earlier task's check\n")
        self.sh("git", "add", "-A", cwd=seed)
        self.sh("git", "commit", "-q", "-m", "test: acceptance checks for an earlier task",
                cwd=seed)
        self.sh("git", "push", "-q", "origin", "main", cwd=seed)
        self.sh("git", "fetch", "-q", "origin", cwd=self.repo)
        return super().init(*extra, **kw)

    def base_shas(self):
        """(local main, origin/main) in the main checkout, asserted different."""
        local = self.sh("git", "rev-parse", "main", cwd=self.repo).strip()
        upstream = self.sh("git", "rev-parse", "origin/main", cwd=self.repo).strip()
        self.assertNotEqual(local, upstream)  # the local base branch is behind
        return local, upstream

    def test_every_reviewer_brief_cuts_where_the_branch_left_origin_not_the_local_base(
            self):
        local, upstream = self.base_shas()
        for worker, sets in (("reviewer", {"scope": "first", "tree": "0" * 40}),):
            with self.subTest(worker=worker):
                n = self.job(worker, **sets)
                values = self.brief_values(self.dir / "briefs" / f"{worker}-{n}.md")
                self.assertEqual(values["cut"], upstream)
                self.assertNotEqual(values["cut"], local)

    def test_an_upstream_tests_titled_commit_before_the_cut_is_never_adopted(self):
        _, upstream = self.base_shas()
        r = self.tests_commit()
        self.assertTrue(r.stdout.startswith("COMMITTED: "), r.stdout)
        sha = r.stdout.split()[1]
        shas = [c["sha"] for c in self.state()["tests_commits"]]
        self.assertEqual(shas, [sha])
        self.assertNotIn(upstream, shas)
        notes = [n["text"] for n in self.state().get("notes") or []]
        self.assertEqual([t for t in notes if "adopted the tests commit" in t], [], notes)
