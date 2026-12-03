"""Tests for autodev.py brief / record / check-artifact.

Run: python3 -m unittest discover -s tests -v   (from the repo root)
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_autodev import SCRIPTS, RunCase
from test_autodev import RunCase as InitCase
from test_parsers import (
    CODE_REVIEW,
    FIXTURES,
    HELD_BACK_NAMES,
    MANIFEST,
    PLAN,
    SECURITY_REVIEW,
    SPEC_EVAL,
    held_back_folder,
    held_back_section,
)

# The fixture plan at standard risk: no Security/Compliance criteria.
PLAN_NO_SECURITY = PLAN.replace("Risk: high", "Risk: standard").split(
    "## Security/Compliance criteria")[0] + "## Size check" + PLAN.split("## Size check")[1]
PLANNED = {"risk": "high", "reading": "none", "entry_points_changed": "no"}


def plan_review(verdict="APPROVE", risk="high", blockers=()):
    """A plan critic's review file; `blockers` are (evidence, change) pairs."""
    rows = "".join(f"### B{i}. the plan misses case {i}\n- Evidence: {ev}\n- Change: {ch}\n\n"
                   for i, (ev, ch) in enumerate(blockers, 1)) or "none\n\n"
    return (f"# Plan review — review\n\nVerdict: {verdict}\nRisk: {risk} — right\n\n"
            f"## Blockers\n{rows}## Notes\nnone\n")
# The result keys most tests leave at their default: nothing found.
DEFAULT_KEYS = {"coder": {"deviations": "0"}, "verifier": {"spec_problems": "0"},
                "review-judge": {"spec_problems": "0"},
                "security-reviewer": {"spec_problems": "0"},
                "triager": {"spec_problems": "0"}}
CORRECTION = ("# Required changes\n1. Show the due date next to the title in src/list.ts\n"
              "   Where: `src/list.ts:12` — the row renderer\n")


# A MANIFEST.md row for a check written after the build (fault mode).
FAULT_ROW = ('| 1 | due date shown | `src/due.acceptance.test.ts` :: "lists the due '
             'date" | Other: the list shows it | integration | fail-to-pass | failed '
             "on the built code: no due date in the list |\n")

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

    def returned(self, worker, n, status="ok", **data):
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
        review = self.dir / "plan-review" / "1.md"
        self.job("planner", "revise", review_file=review)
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
        self.assertEqual(short, {"mode": "revise", "review_file": str(review),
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

    def test_the_critic_s_review_file_is_filled_and_the_planner_s_is_optional(self):
        r = self.cmd("brief", "plan-critic", "--mode", "review")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "plan-critic-1.md")
        self.assertEqual(values["review_file"], str(self.dir / "plan-review" / "1.md"))
        self.assertEqual(values["task"], "Add due dates to todos")
        r = self.cmd("brief", "plan-critic", "--mode", "recheck", "--set",
                     f"earlier={self.dir}/plan-review/1.md")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "plan-critic-2.md")
        self.assertEqual(values["earlier"], f"{self.dir}/plan-review/1.md")
        self.assertEqual(values["review_file"], str(self.dir / "plan-review" / "2.md"))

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
        r = self.cmd("brief", "code-reviewer", "--mode", "review")
        self.assertEqual(r.returncode, 1)
        self.assertIn("--set reviewer=...", r.stderr)
        self.assertIn("--set scope=...", r.stderr)
        self.assertFalse((self.dir / "briefs").exists() and
                         list((self.dir / "briefs").glob("code-reviewer-*")))

    def test_mode_and_unknown_slots_are_checked(self):
        self.assertEqual(self.cmd("brief", "planner").returncode, 1)
        r = self.cmd("brief", "planner", "--mode", "write", "--set", "colour=blue")
        self.assertEqual(r.returncode, 1)
        self.assertIn("colour", r.stderr)

    def test_optional_slots_default_to_none(self):
        r = self.cmd("brief", "planner", "--mode", "revise", "--set", "direction=use UTC")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "planner-1.md")
        self.assertEqual(values["review_file"], "none")
        self.assertEqual(values["direction"], "use UTC")

    def test_a_standard_risk_verifier_probes_and_gets_the_small_mutation_cap(self):
        r = self.cmd("brief", "verifier", "--set", "mode=first pass")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "verifier-1.md")
        self.assertEqual(values["mutation_cap"], "3 (a standard-risk run)")
        self.assertNotIn("probes", values)
        # A state from before the setting existed allows runs on the old code.
        self.assertEqual(values["old_code_runs"], "allowed")
        state = json.loads((self.dir / "state.json").read_text())
        state["settings"]["old_code_runs"] = False
        (self.dir / "state.json").write_text(json.dumps(state))
        r = self.cmd("brief", "verifier", "--set", "mode=first pass")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "verifier-2.md")
        self.assertTrue(values["old_code_runs"].startswith(
            "not allowed (`old_code_runs: false`): run none"), values)

    def test_the_verifier_s_brief_carries_the_run_recipe_or_why_there_is_none(self):
        def slot():
            r = self.cmd("brief", "verifier", "--set", "mode=first pass")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            n = Path(r.stdout.split("BRIEF:")[1].split()[0]).stem.rsplit("-", 1)[1]
            text = (self.dir / "briefs" / f"verifier-{n}.md").read_text()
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

    def test_verifier_brief_carries_the_last_survivors(self):
        state = json.loads((self.dir / "state.json").read_text())
        state["high_risk"] = True
        (self.dir / "state.json").write_text(json.dumps(state))
        (self.dir / "SPEC_EVAL.md").write_text(SPEC_EVAL.format(
            tree="0" * 40, v1="met", v2="met", e2="x", judgment="Justified",
            defective="None."))
        r = self.cmd("brief", "verifier", "--set", "mode=re-check",
                     "--set", "what_changed=a correction")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = (self.dir / "briefs" / "verifier-1.md").read_text()
        self.assertIn("| M2 | `src/sort.ts:4` |", text)
        self.assertIn("mutation_cap: 20", text)
        self.assertEqual([ln for ln in text.splitlines() if ln.startswith("probes:")], [])
        modes = [ln for ln in text.splitlines() if ln.startswith("mode:")]
        self.assertEqual(modes, ["mode: re-check"])

    def test_cut_is_the_literal_merge_base(self):
        # A worker's git commands use the sha itself: a headless run refuses
        # `$(git merge-base …)`, and the brief must stay put when origin moves.
        cut = self.sh("git", "-C", str(self.worktree), "merge-base", "origin/main",
                      "HEAD").strip()
        (self.worktree / "late.txt").write_text("x\n")
        self.sh("git", "-C", str(self.worktree), "add", "late.txt")
        self.sh("git", "-C", str(self.worktree), "commit", "-q", "-m", "late")
        r = self.cmd("brief", "verifier", "--set", "mode=first pass")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "verifier-1.md")
        self.assertEqual(values["cut"], cut)
        # origin/main moving on after a fetch leaves the cut where it was.
        seed = self.tmp / "seed"
        self.sh("git", "-C", str(seed), "pull", "-q", "origin", "main")
        (seed / "upstream.txt").write_text("y\n")
        self.sh("git", "-C", str(seed), "add", "upstream.txt")
        self.sh("git", "-C", str(seed), "commit", "-q", "-m", "upstream")
        self.sh("git", "-C", str(seed), "push", "-q", "origin", "main")
        self.sh("git", "-C", str(self.worktree), "fetch", "-q", "origin")
        r = self.cmd("brief", "verifier", "--set", "mode=first pass")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "verifier-2.md")
        self.assertEqual(values["cut"], cut)

    def test_coder_brief_gives_a_run_command_for_each_gate_check(self):
        # The coder runs each check through `autodev.py run`, never by typing
        # the profile's command (a permission check refuses `cd <wt> && …`).
        # A non-test check gets its whole run; a test check with no scoped
        # form gets none (CI runs it).
        self.set_gate({"kind": "lint", "command": "true", "report": "LINT.md"},
                      {"kind": "test", "command": "true", "report": "TEST.md"})
        r = self.cmd("brief", "coder", "--mode", "build")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = (self.dir / "briefs" / "coder-1.md").read_text()
        runs = re.findall(r"run: `([^`]+)`", text)
        self.assertEqual(len(runs), 1, text)
        self.assertIn(" run gate 1 --dir ", runs[0])
        done = subprocess.run(runs[0], shell=True, cwd=self.tmp, env=self.env,
                              capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(done.stdout.startswith("PASSED: `true` exited 0"), done.stdout)

    def test_cut_without_the_base_cannot_run(self):
        self.sh("git", "-C", str(self.worktree), "update-ref", "-d",
                "refs/remotes/origin/main")
        r = self.cmd("brief", "verifier", "--set", "mode=first",
                     "--set", "what_changed=none")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("merge-base origin/main HEAD", r.stdout + r.stderr)

    def test_judge_tree_comes_from_the_caller(self):
        args = ("brief", "review-judge", "--mode", "consolidate",
                "--set", "reviewers=R1, R2, R3", "--set", "scope=whole change")
        r = self.cmd(*args)
        self.assertEqual(r.returncode, 1)
        self.assertIn("--set tree=...", r.stderr)
        r = self.cmd(*args, "--set", "tree=" + "a" * 40)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        values = self.brief_values(self.dir / "briefs" / "review-judge-1.md")
        self.assertEqual(values["tree"], "a" * 40)

    def test_refused_issues_reach_only_that_jobs_retry(self):
        self.returned("planner", 1, next="FITS", **{**PLANNED, "risk": "standard"})
        self.assertEqual(self.cmd("record", "planner", "1").returncode, 1)
        self.assertEqual(self.cmd("brief", "planner", "--mode", "write", "--retry", "1")
                         .returncode, 0)
        text = (self.dir / "briefs" / "planner-1.md").read_text()
        self.assertIn("\n  - risk is standard but PLAN.md's `Risk:` line says high", text)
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
        # Three reviewers in parallel: R1 wrote nothing, R2 is fine, R3 left a key out.
        self.returned("code-reviewer", 2, next="REVIEWED", findings="2", leads="0")
        self.returned("code-reviewer", 3, next="REVIEWED", findings="1")
        self.assertEqual(self.cmd("record", "code-reviewer", "1").returncode, 1)
        self.assertEqual(self.cmd("record", "code-reviewer", "2").returncode, 0)
        self.assertEqual(self.cmd("record", "code-reviewer", "3").returncode, 1)

        def retry(n, slot):
            r = self.cmd("brief", "code-reviewer", "--mode", "review", "--retry", str(n),
                         "--set", f"reviewer={slot}", "--set", "scope=whole change")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return Path(r.stdout.split("BRIEF: ", 1)[1].splitlines()[0]).read_text()
        self.assertIn("you wrote no result file", retry(1, "R1"))
        self.assertNotIn("`leads`", retry(1, "R1"))
        self.assertIn("`leads`", retry(3, "R3"))
        # Only a return there is to fix up gets the fix-up line: R1 returned nothing.
        self.assertNotIn("still in place", retry(1, "R1"))
        self.assertIn("refused your last return for this job, and the files", retry(3, "R3"))
        self.assertEqual(self.cmd("brief", "code-reviewer", "--mode", "review", "--retry",
                                  "2", "--set", "reviewer=R2", "--set", "scope=x")
                         .returncode, 1)
        # A judge's refused consolidate return never reaches a security-verify brief.
        self.returned("review-judge", 1, next="CLEAN", must_fix_open="0", revote="0")
        self.write("CODE_REVIEW.md", CODE_REVIEW.format(tree="0" * 40))
        self.assertEqual(self.cmd("record", "review-judge", "1").returncode, 1)
        self.cmd("brief", "review-judge", "--mode", "security-verify")
        values = self.brief_values(self.dir / "briefs" / "review-judge-1.md")
        self.assertEqual(values["previous_issues"], "none")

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
        self.assertIn("quality gate", value)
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
        self.set_gate({"kind": "test", "command": "true", "report": "TEST.md"})
        value = self.coder_runs(1)
        self.assertNotIn(value, ("", "none"))
        self.assertNotIn("run test", value)  # the coder never runs it whole: CI does
        self.assertIn("no scoped form", value)
        self.assertIn("whole", value)
        self.assertIn("left to CI", value)
        self.assertNotIn("--files", value)
        self.assertNotIn("--tests", value)
        self.set_gate({"kind": "test", "command": "true", "report": "TEST.md",
                       "files": "true <files>"})
        value = self.coder_runs(2)
        self.assertIn(f" run test --dir {shlex.quote(str(self.dir))} --files <test file> …",
                      value)
        self.assertIn("no test-ID form", value)
        self.assertNotIn("--tests", value)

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
        never = re.compile(r"never run (it|`run test`)[^.]*(whole|neither flag)", re.I)
        # Each line runs the check scoped only when it has a scoped form.
        always_scoped = re.compile(r"scoped\s+to\s+those\s+files\s+or\s+tests", re.I)
        qualified = re.compile(r"scoped\s+when\s+(the\s+check|it)\s+has\s+a\s+scoped\s+form",
                               re.I)
        for worker, args in (("coder", ("--mode", "build")),
                             ("fixer", ("--set", "instruction=fix the gate",
                                        "--set", "stopped=the quality gate failed")),
                             ("acceptance-tester", ("--mode", "write",
                                                    "--set", "scope=ALL CONDITIONS"))):
            r = self.cmd("brief", worker, *args)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            brief = self.dir / "briefs" / f"{worker}-1.md"
            value = self.runs_value(brief)
            if worker == "coder":  # the coder never runs it whole: CI does
                self.assertNotIn(whole, value, worker)
                self.assertIn("left to CI", value, worker)
            else:
                self.assertIn(f"`{whole}`", value, worker)
            self.assertNotIn("--files", value, worker)
            self.assertNotIn("--tests", value, worker)
            agent = whole_instructions(worker)
            for text in (brief.read_text(), agent):
                self.assertIsNone(never.search(text), worker)
                self.assertIsNone(always_scoped.search(text), worker)
            self.assertIsNotNone(qualified.search(agent), worker)
        done = subprocess.run(whole, shell=True, cwd=self.tmp, env=self.env,
                              capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, (whole, done.stdout, done.stderr))
        self.assertIn("  scope: whole — the check has no scoped form",
                      done.stdout.splitlines())
        # A check that can be scoped still keeps the whole run for the gate.
        self.set_gate({"kind": "test", "command": "true", "report": "TEST.md",
                       "files": "true <files>"})
        self.assertIn("A whole run of the test check is for the quality gate only",
                      self.coder_runs(2))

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

    def test_the_coder_s_gate_list_runs_lint_whole_and_only_the_test_check_run_test_uses(self):
        self.three_check_gate()
        ad = shlex.quote(str(self.dir))
        gate, _ = self.brief_of("coder", "--mode", "build")
        self.assertRegex(gate, re.escape(f" run gate 1 --dir {ad}") + "`", gate)
        self.assertIn(f" run gate 2 --dir {ad} --files <test file> …", gate)
        for m in re.finditer(re.escape(f" run gate 2 --dir {ad}"), gate):
            self.assertRegex(gate[m.end():], r"^ --(files|tests) ", gate)
        self.assertNotIn("run gate 3", gate)
        third = self.entry(gate, 3)
        self.assertIn("the quality gate runs it whole", third)
        self.assertIn("don't run it", third)
        self.assertNotIn("left to CI", third)
        self.assertNotIn("autodev.py", third)

    def test_only_the_gate_s_one_test_check_gets_a_test_id_line_or_is_left_to_ci(self):
        self.three_check_gate({"kind": "test", "command": "npm run e2e", "report": "E2E.md",
                               "tests": "npx vitest run <tests>"})
        ad = shlex.quote(str(self.dir))
        gate, _ = self.brief_of("coder", "--mode", "build")
        self.assertNotIn("run gate 3", gate)
        self.assertIn("the quality gate runs it whole", self.entry(gate, 3))
        lint = {"kind": "lint", "command": "npx eslint .", "report": "LINT.md"}
        self.set_gate(lint, {"kind": "test", "command": "npm test", "report": "TEST.md",
                             "tests": "npx vitest run <tests>"})
        gate, _ = self.brief_of("coder", "--mode", "build")
        self.assertIn(f" run gate 2 --dir {ad} --tests <test id> …", gate)
        self.assertNotIn("left to CI", self.entry(gate, 2))
        self.set_gate(lint, {"kind": "test", "command": "npm test", "report": "TEST.md"})
        gate, _ = self.brief_of("coder", "--mode", "build")
        self.assertNotIn("run gate 2", gate)
        second = self.entry(gate, 2)
        self.assertIn("left to CI", second)
        self.assertIn("don't run it", second)
        self.assertNotIn("autodev.py", second)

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
        self.assertIn("`npm test --`", runs)
        self.assertNotIn("<args>", runs + self.slot_text(path, "gate_commands"))

    def gate_found_failing(self, *reports, aside=False):
        """Record a quality-gate run whose `failing` lists `reports` (none: green),
        as `quality-gate` records it; `aside` as a retry sets it aside."""
        state = self.state()
        runs = state.setdefault("gate_runs", [])
        runs.append({"seq": len(runs) + 1, "tree": "0" * 40,
                     "result": "RED" if reports else "GREEN", "failing": list(reports),
                     "gate": "x", "at": "2024-01-01T00:00:00Z",
                     **({"aside": True} if aside else {})})
        self.write_state(state)

    def correction_gate(self, corrections_file):
        """The gate list of a coder correction's brief given `corrections_file`."""
        gate, _ = self.brief_of("coder", "--mode", "correction",
                                "--set", f"corrections_file={corrections_file}")
        return gate

    def test_a_coder_correction_gets_the_run_line_of_each_test_check_the_gate_found_failing(self):
        self.three_check_gate()
        self.gate_found_failing("E2E.md")
        ad = shlex.quote(str(self.dir))
        gate = self.correction_gate(
            f"the failing quality-gate checks: {self.dir}/lint/E2E.md")
        self.assertRegex(gate, re.escape(f" run gate 3 --dir {ad}") + "`", gate)
        self.assertNotIn("don't run it", self.entry(gate, 3))
        self.assertRegex(gate, re.escape(f" run gate 1 --dir {ad}") + "`", gate)
        self.assertIn(f" run gate 2 --dir {ad} --files <test file> …", gate)
        for m in re.finditer(re.escape(f" run gate 2 --dir {ad}"), gate):
            self.assertRegex(gate[m.end():], r"^ --(files|tests) ", gate)
        # The user signed off E2E.md failing at a red-gate stop: it counts as
        # green for the rest of the run, so the correction gets the build list.
        build, _ = self.brief_of("coder", "--mode", "build")
        state = self.state()
        state.setdefault("overrides", []).append({
            "k": len(state["overrides"]) + 1, "choice": "signoff", "text": "keep it",
            "stop": {"kind": "red-gate", "number": 9, "signoff": {"reports": ["E2E.md"]}},
            "seq": 1, "at": "2024-01-01T00:00:00Z"})
        self.write_state(state)
        self.gate_found_failing("E2E.md")
        gate = self.correction_gate(
            f"the failing quality-gate checks: {self.dir}/lint/E2E.md")
        self.assertNotIn("run gate 3", gate)
        self.assertIn("don't run it", self.entry(gate, 3))
        self.assertEqual(gate, build)

    def test_only_the_gate_s_failing_checks_get_a_line_scoped_when_they_can(self):
        ad = shlex.quote(str(self.dir))
        # A failing check with a `files` form gets only its scoped line.
        self.three_check_gate({"kind": "test", "command": "npm run e2e", "report": "E2E.md",
                               "files": "npx playwright test <files>"})
        self.gate_found_failing("E2E.md")
        gate = self.correction_gate(
            f"the failing quality-gate checks: {self.dir}/lint/E2E.md")
        self.assertIn(f" run gate 3 --dir {ad} --files <test file> …", gate)
        for m in re.finditer(re.escape(f" run gate 3 --dir {ad}"), gate):
            self.assertRegex(gate[m.end():], r"^ --files ", gate)
        # Red in CI while the gate's latest run is green: the build brief's list,
        # whatever the triage quotes, so the lone unscopable check gets no line.
        lint = {"kind": "lint", "command": "npx eslint .", "report": "LINT.md"}
        self.set_gate(lint, {"kind": "test", "command": "npm test", "report": "TEST.md"})
        self.gate_found_failing()
        build, _ = self.brief_of("coder", "--mode", "build")
        triage = self.write("triage/ci-1.md", (
            "# Required changes\n"
            "1. Parse the due date in the owner's time zone\n"
            "   Where: `src/due.ts:12` — parseDue()\n"
            "   Now: `npm test` fails: expected 2024-01-02, received 2024-01-01\n"
            "   Test: keep the failing test; add one for a UTC+13 owner\n"))
        gate = self.correction_gate(triage)
        self.assertNotIn("run gate 2", gate)
        second = self.entry(gate, 2)
        self.assertIn("left to CI", second)
        self.assertIn("don't run it", second)
        self.assertEqual(gate, build)
        # A reviewer's corrections that quote the check get the build brief's list too.
        review = self.write("review/pass-1/corrections.md", (
            "# Required changes\n"
            "1. Refuse an empty title\n"
            "   Where: `src/todo.ts:30` — createTodo()\n"
            "   Now: an empty title is saved\n"
            "   Test: a test that an empty title is refused, then `npm test`, "
            f"`run gate 2` and {self.dir}/lint/TEST.md\n"))
        self.assertEqual(self.correction_gate(review), build)

    def test_a_failing_tests_only_check_gets_its_whole_and_test_id_lines(self):
        ad = shlex.quote(str(self.dir))
        lint = {"kind": "lint", "command": "npx eslint .", "report": "LINT.md"}
        self.set_gate(lint, {"kind": "test", "command": "npm test", "report": "TEST.md",
                             "tests": "npx vitest run <tests>"})
        build, _ = self.brief_of("coder", "--mode", "build")
        # A run a retry set aside is not the gate's latest result.
        self.gate_found_failing("TEST.md", aside=True)
        self.assertEqual(self.correction_gate(f"fix {self.dir}/lint/TEST.md"), build)
        # The gate's result counts, not what the corrections say.
        self.gate_found_failing("TEST.md")
        second = self.entry(self.correction_gate("fix what the review found"), 2)
        self.assertRegex(second, re.escape(f" run gate 2 --dir {ad}") + "`", second)
        self.assertIn(f" run gate 2 --dir {ad} --tests <test id> …", second)
        self.assertNotIn("don't run it", second)
        # A build brief never reads it.
        self.assertEqual(self.brief_of("coder", "--mode", "build")[0], build)

    def test_beside_another_test_check_an_unscopable_one_is_the_quality_gate_s_to_run(self):
        self.set_gate({"kind": "test", "command": "npm test", "report": "TEST.md"},
                      {"kind": "test", "command": "npm run e2e", "report": "E2E.md"})
        gate, coder = self.brief_of("coder", "--mode", "build")
        self.assertNotIn("run gate", gate)
        for text in (coder, self.entry(gate, 1), self.entry(gate, 2)):
            self.assertIn("the quality gate runs it whole", text)
            self.assertIn("don't run it", text)
            self.assertNotIn("left to CI", text)
            self.assertNotIn("autodev.py", text)
        self.assertIn("name it in one line above your result block", self.entry(gate, 1))
        self.assertIn("doesn't use", self.entry(gate, 2))
        # The scoped check's head says who runs it whole: CI only with one test check.
        self.three_check_gate()
        gate, _ = self.brief_of("coder", "--mode", "build")
        self.assertIn("never whole — the quality gate runs it whole", self.entry(gate, 2))
        self.set_gate({"kind": "test", "command": "npm test", "report": "TEST.md",
                       "files": "npx vitest run <files>"})
        gate, _ = self.brief_of("coder", "--mode", "build")
        self.assertIn("never whole — CI runs it whole", self.entry(gate, 1))

    LINT = (("kind", "lint"), ("command", "npx eslint ."), ("report", "LINT.md"))

    def assert_only_scoped(self, gate, n, flags=("files",)):
        """Check `n` has a `--files` line, and every `run gate <n>` line is scoped
        with one of `flags`."""
        ad = shlex.quote(str(self.dir))
        self.assertIn(f" run gate {n} --dir {ad} --files <test file> …", gate)
        for m in re.finditer(re.escape(f" run gate {n} --dir {ad}"), gate):
            self.assertRegex(gate[m.end():], rf"^ --({'|'.join(flags)}) ", gate)

    def assert_unused(self, gate, n):
        self.assertNotIn(f"run gate {n}", gate)
        text = self.entry(gate, n)
        for said in ("a test check `run test` doesn't use", "the quality gate runs it whole",
                     "don't run it"):
            self.assertIn(said, text)

    def test_the_coder_runs_the_test_check_with_a_files_form_wherever_it_is(self):
        files = {"kind": "test", "command": "npm test", "report": "TEST.md",
                 "files": "npx vitest run <files>"}
        e2e = {"kind": "test", "command": "npm run e2e", "report": "E2E.md"}
        # (a) a test check with no form first, the one with a `files` form third
        self.set_gate(dict(self.LINT), e2e, files)
        gate, _ = self.brief_of("coder", "--mode", "build")
        self.assert_only_scoped(gate, 3)
        self.assert_unused(gate, 2)
        # (b) the first test check has only a test-ID form: still not the one used
        self.set_gate(dict(self.LINT), {**e2e, "tests": "npx vitest run <tests>"}, files)
        gate, _ = self.brief_of("coder", "--mode", "build")
        self.assert_only_scoped(gate, 3)
        self.assert_unused(gate, 2)
        # (c) two test checks with a `files` form: only the first is used
        self.set_gate(dict(self.LINT), files, {"kind": "test", "command": "npx playwright test",
                                         "report": "E2E.md",
                                         "files": "npx playwright test <files>"})
        gate, _ = self.brief_of("coder", "--mode", "build")
        self.assert_only_scoped(gate, 2)
        self.assert_unused(gate, 3)

    def test_the_test_runs_footer_says_who_runs_the_test_check_whole(self):
        self.three_check_gate()
        _, coder = self.brief_of("coder", "--mode", "build")
        self.assertNotIn("CI is the one full run", coder)
        self.assertIn("A whole run of the test check is for the quality gate only "
                      "(with two or more test checks it runs each one whole)", coder)
        self.set_gate({"kind": "test", "command": "npm test", "report": "TEST.md",
                       "files": "npx vitest run <files>"})
        _, coder = self.brief_of("coder", "--mode", "build")
        self.assertIn("CI is the one full run of the test suite", coder)

    def set_ci(self, ci):
        state = self.state()
        state["settings"]["ci"] = ci
        self.write_state(state)

    def test_with_ci_not_watched_the_coder_s_brief_says_the_quality_gate_runs_it(self):
        # With one test check, the quality gate runs it whole unless CI is
        # watched (cmd_gate.plan_checks), so the brief never says CI does then.
        scoped = {"kind": "test", "command": "npm test", "report": "TEST.md",
                  "files": "npx vitest run <files>"}
        unscoped = {"kind": "test", "command": "npm test", "report": "TEST.md"}
        for ci in ("none", "gitlab"):
            self.set_ci(ci)
            self.set_gate(scoped)
            gate, runs = self.brief_of("coder", "--mode", "build")
            self.assertIn("never whole — the quality gate runs it whole",
                          self.entry(gate, 1))
            self.assertIn("A whole run of the test check is for the quality gate only "
                          "(CI isn't watched, so it runs the test check whole)", runs)
            self.set_gate(unscoped)
            gate, runs = self.brief_of("coder", "--mode", "build")
            self.assertIn("the quality gate runs it whole; don't run it", gate)
            self.assertIn("and the quality gate runs it whole: don't run it", runs)
            for text in (gate, runs):
                self.assertNotIn("CI", text, ci)
        # Watched, the same gate leaves the whole run to CI.
        self.set_ci("github-actions")
        self.set_gate(scoped)
        gate, runs = self.brief_of("coder", "--mode", "build")
        self.assertIn("never whole — CI runs it whole", self.entry(gate, 1))
        self.assertIn("CI is the one full run of the test suite", runs)
        self.set_gate(unscoped)
        gate, runs = self.brief_of("coder", "--mode", "build")
        self.assertIn("left to CI; don't run it", gate)
        # A last watch that saw no CI run counts as not watched.
        state = self.state()
        state.setdefault("phase6", {})["ci"] = {"status": "unavailable"}
        self.write_state(state)
        gate, _ = self.brief_of("coder", "--mode", "build")
        self.assertIn("the quality gate runs it whole; don't run it", gate)

    def sign_off(self, *reports):
        """The user signed off the quality gate failing on `reports` (stop 9)."""
        state = self.state()
        state.setdefault("overrides", []).append({
            "k": len(state["overrides"]) + 1, "choice": "signoff", "text": "keep it",
            "stop": {"kind": "red-gate", "number": 9, "signoff": {"reports": list(reports)}},
            "seq": 1, "at": "2024-01-01T00:00:00Z"})
        self.write_state(state)

    def test_a_check_the_user_signed_off_gets_no_line_in_a_correction(self):
        ad = shlex.quote(str(self.dir))
        self.three_check_gate()
        build, _ = self.brief_of("coder", "--mode", "build")
        self.gate_found_failing("E2E.md")
        self.sign_off("E2E.md")
        gate = self.correction_gate("fix what the review found")
        self.assertEqual(gate, build)
        self.assert_unused(gate, 3)
        # Only the signed-off check loses its line; the other failing one keeps it.
        self.set_gate(dict(self.LINT), {"kind": "test", "command": "npm test", "report": "TEST.md"},
                      {"kind": "test", "command": "npm run e2e", "report": "E2E.md"})
        self.gate_found_failing("TEST.md", "E2E.md")
        gate = self.correction_gate("fix what the review found")
        second = self.entry(gate, 2)
        self.assertIn("found failing", second)
        self.assertRegex(second, re.escape(f" run gate 2 --dir {ad}") + "`", second)
        self.assertNotIn("run gate 3", gate)

    def whole_line(self, n):
        return re.escape(f" run gate {n} --dir {shlex.quote(str(self.dir))}") + "`"

    def test_each_failing_test_check_gets_the_line_its_forms_allow(self):
        unit = {"kind": "test", "command": "npm test", "report": "TEST.md",
                "files": "npx vitest run <files>"}
        e2e = {"kind": "test", "command": "npx playwright test", "report": "E2E.md"}
        counted = []
        # (a) the failing check `run test` uses, with both forms: its scoped lines only
        self.set_gate(dict(self.LINT), {**unit, "tests": "npx vitest run <tests>"}, e2e)
        self.gate_found_failing("TEST.md")
        gate = self.correction_gate("fix the gate")
        second = self.entry(gate, 2)
        self.assertNotIn("found failing", second)
        self.assertIn("--tests <test id> …", second)
        self.assert_only_scoped(second, 2, ("files", "tests"))
        # (b) a lone test check with no form: the found-failing head and its whole line
        self.set_gate(dict(self.LINT), {"kind": "test", "command": "npm test", "report": "TEST.md"})
        self.gate_found_failing("TEST.md")
        gate = self.correction_gate("fix the gate")
        second = self.entry(gate, 2)
        self.assertIn("found failing", second)
        self.assertEqual(len(re.findall(r"run gate 2 ", second)), 1, second)
        self.assertRegex(second, self.whole_line(2), second)
        counted.append(gate)
        # (c) a failing other check with only a test-ID form: its whole line
        self.set_gate(dict(self.LINT), unit, {**e2e, "tests": "npx playwright test <tests>"})
        self.gate_found_failing("E2E.md")
        gate = self.correction_gate("fix the gate")
        third = self.entry(gate, 3)
        self.assertRegex(third, self.whole_line(3), third)
        self.assertNotIn("--tests", third)
        counted.append(gate)
        # (d) a failing other check with both forms: its `--files` line only
        self.set_gate(dict(self.LINT), unit, {**e2e, "files": "npx playwright test <files>",
                                        "tests": "npx playwright test <tests>"})
        self.gate_found_failing("E2E.md")
        gate = self.correction_gate("fix the gate")
        third = self.entry(gate, 3)
        self.assertNotIn("--tests", third)
        self.assertNotRegex(third, self.whole_line(3))
        self.assert_only_scoped(third, 3)
        counted.append(gate)
        # (e) both failing: the scoped check keeps its lines, the other gets its whole one
        self.three_check_gate()
        self.gate_found_failing("TEST.md", "E2E.md")
        gate = self.correction_gate("fix the gate")
        self.assert_only_scoped(self.entry(gate, 2), 2)
        self.assertRegex(self.entry(gate, 3), self.whole_line(3))
        counted.append(gate)
        # (f) a green run after the red one: the build brief's list
        self.three_check_gate()
        build, _ = self.brief_of("coder", "--mode", "build")
        self.gate_found_failing("E2E.md")
        self.gate_found_failing()
        self.assertEqual(self.correction_gate("fix the gate"), build)
        # (g) every run line set the Bash call's timeout
        for gate in counted:
            self.assertGreater(self.assert_run_lines_set_the_bash_timeout(gate, "coder"), 0,
                               gate)

    def test_the_coder_s_test_runs_leave_an_unscopable_test_check_to_ci(self):
        self.set_gate({"kind": "test", "command": "npm test", "report": "TEST.md"})
        _, coder = self.brief_of("coder", "--mode", "build")
        self.assertNotIn("autodev.py", coder)
        self.assertNotIn("run test --dir", coder)
        self.assertIn("left to CI", coder)
        self.assertRegex(coder, r"(?i)\b(don't|do not|never) run it\b")
        self.assertIsNone(re.match(r"(?i)none\b", coder), coder)
        _, tester = self.brief_of("acceptance-tester", *self.TESTER_SETS)
        whole = (f"python3 {shlex.quote(str(SCRIPTS / 'autodev.py'))} run test "
                 f"--dir {shlex.quote(str(self.dir))}")
        self.assertIn(whole, tester)

    def test_a_scopable_test_check_gives_every_worker_the_same_scoped_test_runs(self):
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
        self.assertEqual(self.assert_run_lines_set_the_bash_timeout(coder, "coder"), 0)

    SECURITY_REVIEWING = ("reviewer", "security-reviewer")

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
        for worker, sets in (("security-reviewer", {"leads": "none"}),
                             ("reviewer", {"scope": "first", "tree": "0" * 40})):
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
        for worker, sets in (("security-reviewer", {"leads": "none"}),
                             ("reviewer", {"scope": "first", "tree": "0" * 40})):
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
                ("repair", {"report": report}, "## Mode: repair"),
                ("fault", {"report": report}, "## Mode: fault")):
            with self.subTest(mode=mode):
                values, text = self.brief("acceptance-tester", mode,
                                          scope="ALL CONDITIONS", **sets)
                parts = {k: v for k, v in values.items() if k.startswith("part_")}
                self.assertEqual(list(parts), ["part_mode"])
                if want is None:
                    self.assertEqual(parts["part_mode"], "none")
                else:
                    self.assertEqual(parts["part_mode"].splitlines()[0], want)
                for other in ("## Mode: repair", "## Mode: fault"):
                    self.assertEqual(other in text, other == want, other)
                self.assertEqual(sum(self.applied("acceptance-tester", values).values()),
                                 0 if want is None else 1)
                self.assert_as_whole("acceptance-tester", values)

    def test_a_tester_in_any_mode_still_reads_the_write_mode_section(self):
        # Fault mode runs "the `check-manifest` command write mode gives": the
        # write section stays in the agent file, as one every mode reads.
        agent = (SCRIPTS.parents[2] / "agents" / "acceptance-tester.md").read_text()
        self.assertIn("## Mode: write", agent)
        self.assertIn("autodev.py check-manifest --dir {{artifact_dir}}", agent)
        self.assertIn("run the `check-manifest` command write mode gives",
                      " ".join("\n".join(part_files("acceptance-tester")["part_mode"]).split()))

    def test_a_verifier_with_everything_on_gets_every_part_and_reads_as_whole(self):
        self.recipe_on()
        values, _ = self.brief("verifier", mode="re-check", what_changed="a correction")
        self.assertTrue(all(self.applied("verifier", values).values()),
                        self.applied("verifier", values))
        self.assertEqual(sorted(k for k in values if k.startswith("part_")),
                         ["part_mutation", "part_mutation_recheck", "part_old_code",
                          "part_running_system"])
        self.assert_as_whole("verifier", values)

    def test_each_verifier_part_is_left_out_when_its_setting_turns_it_off(self):
        cases = (
            # (what changes, the brief's sets, the parts it carries)
            ("a first pass with no run recipe", {}, {"mode": "first pass"},
             {"part_old_code", "part_mutation"}),
            ("a first pass with a run recipe", {"recipe": True}, {"mode": "first pass"},
             {"part_old_code", "part_mutation", "part_running_system"}),
            ("runs on the old code off", {"old_code_runs": False},
             {"mode": "re-check", "what_changed": "x"},
             {"part_mutation", "part_mutation_recheck"}),
            ("mutation off", {"mutation_max": 0}, {"mode": "re-check", "what_changed": "x"},
             {"part_old_code"}),
            ("mutation off on a standard-risk run", {"mutation_standard_max": 0},
             {"mode": "first pass"}, {"part_old_code"}),
        )
        clean = self.state()
        for what, settings, sets, want in cases:
            with self.subTest(what):
                self.write_state(clean)
                (self.dir / "profile-origin.json").unlink(missing_ok=True)
                if settings.pop("recipe", False):
                    self.recipe_on()
                self.settings(**settings)
                values, text = self.brief("verifier", **sets)
                carried = {k for k, v in values.items()
                           if k.startswith("part_") and v != "none"}
                self.assertEqual(carried, want)
                for slot, bodies in part_files("verifier").items():
                    # A part left out leaves no line of it in the brief.
                    line = next(ln.strip() for ln in bodies[0].splitlines()[2:]
                                if len(ln.strip()) > 40)
                    self.assertEqual(line in text, slot in want, (slot, line))
                self.assert_as_whole("verifier", values)

    def test_a_caller_can_never_set_a_part(self):
        # A part carries rules: the script decides which apply, never a caller.
        for worker, mode, sets in (
                ("verifier", None, ("mode=first pass", "part_running_system=none")),
                ("verifier", None, ("mode=first pass", "part_mutation=skip it")),
                ("acceptance-tester", "write", ("scope=ALL CONDITIONS",
                                                "part_mode=## Mode: fault")),
                ("coder", "build", ("part_mode=x",))):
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
        self.assertEqual([k for k in values if k.startswith("part_")], [])
        values, _ = self.brief("planner", "write")
        self.assertEqual([k for k in values if k.startswith("part_")], [])


class HeldBackTest(WorkCase):
    """The held-back checks experiment (lib/held_back.py): off unless the
    profile or .auto-dev.yml sets `held_back_checks: true`."""

    CHECKS = ("src/due.acceptance.test.ts", "src/sort.acceptance.test.ts")
    NAME_2 = HELD_BACK_NAMES["2"]
    AGENTS = SCRIPTS.parents[2] / "agents"

    def switch(self, on=True):
        state = self.state()
        state["settings"]["held_back_checks"] = on
        state["settings"]["gate"][0]["files"] = "true <files>"
        self.write_state(state)

    def store(self):
        """The run's folder outside the worktree, or None when there is none."""
        found = [p for p in Path(self.env["AUTO_DEV_HELD_BACK_DIR"]).glob("*/*")
                 if p.is_dir()]
        self.assertLessEqual(len(found), 1, found)
        return found[0] if found else None

    def tester_returns(self, held=True):
        n = self.job("acceptance-tester", "write", scope="ALL CONDITIONS")
        for rel in self.CHECKS:
            (self.worktree / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.worktree / rel).write_text("test")
        if held:
            held_back_folder(self.dir)
        self.returned("acceptance-tester", n, next="WRITTEN", checks="4", ambiguous="none")
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def verifier(self, mode="first pass", run="true", **sets):
        """Brief a verifier and (unless `run` is None) run the held-back checks
        with the line its brief gives, the profile's scoped test command
        being `run` (`true` passes, `false` fails). Returns its number."""
        n = self.job("verifier", mode=mode, **sets)
        if run:
            state = self.state()
            state["settings"]["gate"][0]["files"] = f"{run} <files>"
            self.write_state(state)
            r = self.run_line(n)
            self.assertIn("PASSED" if run == "true" else "FAILED", r.stdout, r.stderr)
        return n

    def run_line(self, n):
        text = (self.dir / "briefs" / f"verifier-{n}.md").read_text()
        line = re.search(r"`(python3 [^`]* run test [^`]*)`", text).group(1)
        return subprocess.run(line.replace("python3", sys.executable, 1), shell=True,
                              capture_output=True, text=True, env=self.env, cwd=self.tmp,
                              check=False)

    def report(self, rows, v1="met", defective="None."):
        text = SPEC_EVAL.format(tree="0" * 40, v1=v1, v2="met", e2="x",
                                judgment="Justified", defective=defective)
        return text.replace("## Unresolved", held_back_section(rows) + "## Unresolved")

    def report_issues(self, n):
        """What `record` would say of verifier #n's Held-back checks rows."""
        code = ("import json, sys; sys.path.insert(0, sys.argv[1]); "
                "from pathlib import Path; from lib import cmd_work, state; "
                "ad = Path(sys.argv[2]); "
                "print(json.dumps(cmd_work.held_back_report_issues("
                "state.load(ad), ad, int(sys.argv[3]))))")
        r = subprocess.run([sys.executable, "-c", code, str(SCRIPTS), str(self.dir),
                            str(n)], capture_output=True, text=True, env=self.env,
                           check=True)
        return json.loads(r.stdout)

    def record_verifier(self, n, nxt="ALL_MET"):
        if nxt == "CORRECT":
            self.write("evidence/corrections.md", CORRECTION)
        self.returned("verifier", n, next=nxt, tree="x",
                      corrections="1" if nxt == "CORRECT" else "0")
        return self.cmd("record", "verifier", str(n))

    ALL_PASS = (("1", "passed", "passed", "matched"), ("2", "passed", "passed", "matched"),
                ("S1", "passed", "passed", "matched"))
    WHY = "held-back check for condition 1: it expects a time, and the condition gives a date"

    def test_a_fault_mode_tester_holds_nothing_back_and_the_folder_is_hidden_again(self):
        self.switch()
        self.tester_returns()
        self.assertFalse((self.dir / "held-back").exists())  # out of the worktree
        before = sorted(p.name for p in self.store().rglob("*"))
        n = self.job("acceptance-tester", "fault", report="the verifier's report",
                     scope="ONLY conditions 1: the running application contradicted them")
        self.assertTrue((self.dir / "held-back" / "HELD_BACK.md").is_file())  # back for it
        notes = self.brief_values(self.dir / "briefs" / f"acceptance-tester-{n}.md")[
            "run_notes"]
        self.assertTrue(notes.startswith("this run holds checks back (an experiment), and "
                                         "in this mode you hold none back."), notes)
        text = (self.dir / "briefs" / f"acceptance-tester-{n}.md").read_text()
        self.assertIn("Write no", text)
        self.assertNotIn("for each condition in scope that has at least one", text)
        check = self.worktree / "src" / "due.acceptance.test.ts"
        check.write_text(check.read_text() + "\ntest: lists the due date\n")
        (self.dir / "acceptance" / "MANIFEST.md").write_text(MANIFEST.replace(
            "| 2 | sorted |", FAULT_ROW + "| 2 | sorted |"))
        self.write("acceptance/base-run/P1.txt", "Commit: def\nCommand: npx vitest run\n"
                   "Result: lists the due date: failed on the built code: no due date in "
                   "the list\nOutput:\n x\n")
        self.returned("acceptance-tester", n, next="WRITTEN", checks="1", ambiguous="none")
        # A held-back check written (or changed) for the fault: refused.
        extra = self.dir / "held-back" / "checks" / "fault.test.ts"
        extra.write_text("test: one more\n")
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("you changed held-back/: a check written for a fault the running "
                      "application showed is committed with the repo's tests, never held "
                      "back", r.stdout)
        extra.unlink()
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((self.dir / "held-back").exists())  # hidden again on its return
        self.assertEqual(sorted(p.name for p in self.store().rglob("*")), before)
        held = self.state()["held_back"]
        self.assertEqual((held["written"], held["hidden"]), (3, True))
        self.assertNotIn(n, held.get("changed_by") or [])
        # check-manifest asks for no held-back check for the new one.
        r = self.cmd("check-manifest")
        self.assertNotIn("held-back", r.stdout)

    def test_off_no_brief_mentions_the_experiment_and_nothing_is_kept(self):
        self.tester_returns(held=False)
        self.job("coder", "build")
        self.job("fixer", stopped="the gate is red", instruction="fix the gate")
        self.job("verifier", mode="first pass")
        briefs = sorted((self.dir / "briefs").glob("*.md"))
        self.assertEqual(len(briefs), 4)
        for brief in [*briefs, self.dir / "profile.md"]:  # every worker reads profile.md
            self.assertNotRegex(brief.read_text().lower(), r"held|experiment", brief.name)
        for worker, slot in (("acceptance-tester", "run_notes"), ("verifier", "run_notes"),
                             ("coder", "extra_rules"), ("fixer", "extra_rules")):
            values = self.brief_values(self.dir / "briefs" / f"{worker}-1.md")
            self.assertEqual(values[slot], "none", worker)
        # No agent file says anything of it either: the words reach a worker
        # only through those slots.
        for agent in sorted(self.AGENTS.glob("*.md")):
            self.assertNotRegex(agent.read_text().lower(),
                                r"held[- _]back|hold\w* (some )?checks? back", agent.name)
        state = self.state()
        self.assertNotIn("held_back", state)
        self.assertIs(state["settings"]["held_back_checks"], False)
        self.assertIsNone(self.store())
        self.assertFalse((self.dir / "held-back").exists())
        r = self.lib("metrics", "--dir", self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIsNone(json.loads((self.dir / "metrics.json").read_text())["held_back"])
        # A report with no Held-back checks section is what such a run writes.
        self.spec_eval()
        self.assertEqual(self.cmd("check-artifact", self.dir / "SPEC_EVAL.md").returncode, 0)
        self.assertEqual(self.record_verifier(1).returncode, 0)

    def test_a_state_from_before_the_setting_reads_as_off(self):
        state = self.state()
        del state["settings"]["held_back_checks"]
        self.write_state(state)
        self.tester_returns(held=False)
        self.assertNotIn("held_back", self.state())
        self.job("verifier", mode="first pass")
        self.assertEqual(self.brief_values(
            self.dir / "briefs" / "verifier-1.md")["run_notes"], "none")

    def test_on_the_tester_is_told_and_its_folder_leaves_the_worktree_once_recorded(self):
        self.switch()
        self.tester_returns()
        tester = (self.dir / "briefs" / "acceptance-tester-1.md").read_text()
        self.assertIn("run_notes: this run holds checks back (an experiment)", tester)
        self.assertIn(f"{self.dir}/held-back/checks/", tester)
        self.assertIn(f"{SCRIPTS.parent}/templates/HELD_BACK.md", tester)
        self.assertNotIn("{artifact_dir}", tester)
        self.assertFalse((self.dir / "held-back").exists())
        store = self.store()
        self.assertTrue((store / "HELD_BACK.md").is_file())
        self.assertTrue((store / "checks" / "c2.test.ts").is_file())
        self.assertTrue((store / ".complete").is_file())
        self.assertNotIn(str(self.worktree), str(store))
        held = self.state()["held_back"]
        self.assertEqual((held["written"], held["conditions"], held["hidden"]),
                         (3, ["P1", "P2", "PS1"], True))
        self.assertEqual(held["changed_by"], [1])
        # Nothing of it is in a commit or visible to git.
        self.assertNotIn("held-back", self.sh("git", "status", "--porcelain",
                                              "--untracked-files=all", cwd=self.worktree))

    def test_a_coder_and_a_fixer_are_briefed_with_the_folder_out_and_it_is_recorded(self):
        self.switch()
        self.tester_returns()
        self.job("coder", "build")
        brief = (self.dir / "briefs" / "coder-1.md").read_text()
        self.assertIn("extra_rules: this run holds some checks back", brief)
        self.assertIn("Never look for them, read them, run them or change them",
                      " ".join(brief.split()))
        self.assertNotIn("held-back/checks", brief)
        self.assertNotIn(self.NAME_2, brief)
        self.assertNotIn("run_notes", brief)
        self.assertEqual(self.state()["held_back"]["briefed"],
                         [{"worker": "coder", "n": 1, "hidden": True}])
        # A folder a cut-short verifier left in place is moved out first.
        self.job("verifier", mode="first pass")
        self.assertTrue((self.dir / "held-back" / "HELD_BACK.md").is_file())
        self.job("fixer", stopped="the gate is red", instruction="fix the gate")
        self.assertFalse((self.dir / "held-back").exists())
        self.assertEqual(self.state()["held_back"]["briefed"][-1],
                         {"worker": "fixer", "n": 1, "hidden": True})
        self.assertIn("extra_rules: this run holds some checks back",
                      (self.dir / "briefs" / "fixer-1.md").read_text())

    def test_no_coder_is_briefed_while_the_folder_cannot_leave_the_worktree(self):
        self.switch()
        self.tester_returns()
        self.job("verifier", mode="first pass")  # the folder is in the worktree
        blocker = self.tmp / "a-file"
        blocker.write_text("not a folder")
        kept = self.env["AUTO_DEV_HELD_BACK_DIR"]
        self.env["AUTO_DEV_HELD_BACK_DIR"] = str(blocker / "store")
        for worker, args in (("coder", ("--mode", "build")),
                             ("fixer", ("--set", "stopped=x", "--set", "instruction=y"))):
            r = self.cmd("brief", worker, *args)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertIn("the held-back checks are still in the worktree", r.stderr)
            self.assertIn("AUTO_DEV_HELD_BACK_DIR", r.stderr)
            self.assertIn(f"No {worker} is briefed while they are there", r.stderr)
            self.assertFalse((self.dir / "briefs" / f"{worker}-1.md").exists())
        self.assertTrue((self.dir / "held-back" / "HELD_BACK.md").is_file())
        self.assertNotIn("briefed", self.state()["held_back"])
        self.env["AUTO_DEV_HELD_BACK_DIR"] = kept
        self.job("coder", "build")  # once it can be moved, the brief is written
        self.assertFalse((self.dir / "held-back").exists())

    def test_the_folder_is_kept_where_the_saved_profiles_are_when_they_were_moved(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); "
                "from lib import held_back; print(held_back.stash_root())")
        env = {k: v for k, v in self.env.items() if k != "AUTO_DEV_HELD_BACK_DIR"}
        for extra, want in (({"AUTO_DEV_PROFILES_DIR": "/moved/profiles"},
                             "/moved/profiles/_held-back"),
                            ({"XDG_CONFIG_HOME": "/xdg"}, "/xdg/auto-dev/held-back")):
            r = subprocess.run([sys.executable, "-c", code, str(SCRIPTS)],
                               capture_output=True, text=True, check=True,
                               env={**env, **extra})
            self.assertEqual(r.stdout.strip(), want)

    def test_a_folder_the_run_never_counted_is_still_moved_and_put_back(self):
        self.switch()
        # A tester that wrote held-back files and was cut off: nothing counted.
        self.job("acceptance-tester", "write", scope="ALL CONDITIONS")
        held_back_folder(self.dir)
        self.assertFalse(self.state()["held_back"].get("written"))
        self.job("fixer", stopped="the tester stopped", instruction="go on")
        self.assertFalse((self.dir / "held-back").exists())
        self.assertTrue((self.store() / "HELD_BACK.md").is_file())
        # Its next spawn gets the folder back, count or no count.
        self.job("acceptance-tester", "write", scope="ALL CONDITIONS")
        self.assertTrue((self.dir / "held-back" / "checks" / "c1.test.ts").is_file())
        self.assertIsNone(self.store())
        # And a tester that returns without writing leaves none behind.
        self.returned("acceptance-tester", 2, status="failed", next="none", checks="0",
                      ambiguous="none")
        self.cmd("record", "acceptance-tester", "2")
        self.assertFalse((self.dir / "held-back").exists())
        self.assertTrue((self.store() / "HELD_BACK.md").is_file())

    def test_the_verifier_gets_the_folder_back_and_one_line_that_runs_them(self):
        self.switch()
        self.tester_returns()
        n = self.verifier()
        self.assertTrue((self.dir / "held-back" / "checks" / "c1.test.ts").is_file())
        self.assertIsNone(self.store())
        text = (self.dir / "briefs" / f"verifier-{n}.md").read_text()
        self.assertIn("run_notes: this run holds checks back (an experiment): 3 "
                      "held-back check(s), for condition(s) P1, P2, PS1", text)
        self.assertIn(str(self.dir / "spec-problems" / "verifier-1.md"), text)
        line = re.search(r"`(python3 [^`]* run test [^`]*)`", text).group(1)
        self.assertIn("--files .auto-dev/held-back/checks/c1.test.ts "
                      ".auto-dev/held-back/checks/c2.test.ts", line)
        out = self.dir / "tmp" / "held-back" / "verifier.txt"
        self.assertIn(f"--out {out}", line)
        self.assertTrue(out.is_file())
        records = self.dir / "tmp" / "run" / "records"
        self.assertTrue(any("held-back/" in p.read_text() for p in records.glob("*.json")))
        # Its return recorded, the folder, the run's output and the record
        # that names the files leave the worktree.
        self.write("SPEC_EVAL.md", self.report(self.ALL_PASS))
        r = self.record_verifier(n)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((self.dir / "held-back").exists())
        self.assertFalse(out.exists())
        self.assertFalse(any("held-back/" in p.read_text() for p in records.glob("*.json")))
        self.assertTrue((self.store() / "runs" / "verifier.txt").is_file())
        self.assertEqual(len(list((self.store() / "runs" / "records").glob("*.json"))), 1)

    def test_checks_that_can_no_longer_be_found_are_reported_lost_never_passed(self):
        self.switch()
        self.tester_returns()
        shutil.rmtree(self.store())
        n = self.verifier(run=None)
        value = (self.dir / "briefs" / f"verifier-{n}.md").read_text()
        self.assertIn("lost: the run wrote 3 held-back check(s)", value)
        self.assertIn("not run: the held-back checks were lost", " ".join(value.split()))
        # Reported as passed with no run to show for it, the return is refused.
        self.write("SPEC_EVAL.md", self.report(self.ALL_PASS))
        r = self.record_verifier(n)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no run of them was made in this spawn", r.stdout)
        lost = tuple((cid, "not run: the held-back checks were lost", "passed", "matched")
                     for cid in ("1", "2", "S1"))
        self.write("SPEC_EVAL.md", self.report(lost))
        r = self.record_verifier(n)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.state()["held_back"]["first"]["decided"], 0)

    def test_each_condition_keeps_the_first_result_its_check_gave(self):
        self.switch()
        self.tester_returns()
        # Pass 1: one judged wrong, one not run, one passed. Only the last is
        # a result.
        n = self.verifier()
        rows = (("1", "wrong: it expects a time", "passed", "matched"),
                ("2", "not run: the runner stopped", "passed", "matched"),
                ("S1", "passed", "passed", "matched"))
        self.write("SPEC_EVAL.md", self.report(rows, v1="partial", defective=self.WHY))
        r = self.record_verifier(n, "REPAIR")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        held = self.state()["held_back"]
        self.assertEqual(sorted(held["decided"]), ["PS1"])
        self.assertEqual((held["first"]["decided"], held["first"]["failed_alone"]), (1, 0))
        # Pass 2, after the repair: the repaired check fails alone, and counts.
        n = self.verifier("re-check", run="false", what_changed="a repair")
        rows = (("1", "failed: a date next year was not shown", "passed", "contradicted"),
                ("2", "passed", "passed", "matched"), ("S1", "passed", "passed", "matched"))
        self.write("SPEC_EVAL.md", self.report(rows, v1="unmet"))
        r = self.record_verifier(n, "CORRECT")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        first = self.state()["held_back"]["first"]
        self.assertEqual((first["decided"], first["failed"], first["failed_alone"],
                          first["probe_caught"]), (3, 1, 1, 1))
        # Pass 3: all pass now; what each gave first stands.
        n = self.verifier("re-check", what_changed="a correction")
        self.write("SPEC_EVAL.md", self.report(self.ALL_PASS))
        r = self.record_verifier(n)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        held = self.state()["held_back"]
        self.assertEqual(held["first"], first)
        self.assertEqual(held["decided"]["P1"]["held"], "failed")
        self.assertEqual((held["latest"]["passed"], held["latest"]["failed"]), (3, 0))
        r = self.lib("metrics", "--dir", self.dir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        numbers = json.loads((self.dir / "metrics.json").read_text())["held_back"]
        self.assertEqual((numbers["written"], numbers["failed_alone"],
                          numbers["probe_caught"]), (3, 1, 1))
        self.assertEqual(numbers["briefed_after"], [])

    def test_the_rows_are_held_to_the_run_that_was_made(self):
        self.switch()
        self.tester_returns()
        failing = (("1", "failed: a date next year was not shown", "passed", "matched"),
                   *self.ALL_PASS[1:])
        # The run failed, and every row says passed.
        n = self.verifier(run="false")
        self.write("SPEC_EVAL.md", self.report(self.ALL_PASS))
        r = self.record_verifier(n)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("reports every held-back check as passed, but the newest run of "
                      "them was FAILED", r.stdout)
        # The check that made the run fail may be one judged wrong, or one
        # that could not be run: neither is a mislabelled pass.
        for first in ("wrong: it expects a time", "not run: its file could not be loaded"):
            rows = (("1", first, "passed", "matched"), *self.ALL_PASS[1:])
            self.write("SPEC_EVAL.md", self.report(rows, v1="partial", defective=self.WHY))
            self.returned("verifier", n, next="REPAIR", tree="x", corrections="0")
            r = self.cmd("check-artifact", self.dir / "returns" / f"verifier-{n}.json")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            issues = self.report_issues(n)
            self.assertEqual(issues, [], first)
        self.write("SPEC_EVAL.md", self.report(failing, v1="unmet"))
        r = self.record_verifier(n, "CORRECT")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # A run that was stopped: refused only when every row says passed.
        n = self.verifier("re-check", run="false", what_changed="a correction")
        for rec in (self.dir / "tmp" / "run" / "records").glob("*.json"):
            data = json.loads(rec.read_text())
            data["token"] = "TIMED_OUT"
            rec.write_text(json.dumps(data))
        self.write("SPEC_EVAL.md", self.report(self.ALL_PASS))
        self.assertIn("reports every held-back check as passed, but the newest run of "
                      "them was TIMED_OUT", " ".join(self.report_issues(n)))
        rows = (("1", "not run: the run was stopped", "passed", "matched"),
                *self.ALL_PASS[1:])
        self.write("SPEC_EVAL.md", self.report(rows))
        r = self.record_verifier(n)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # The run passed, and a row says failed.
        n = self.verifier("re-check", what_changed="a correction")
        self.write("SPEC_EVAL.md", self.report(failing, v1="unmet"))
        r = self.record_verifier(n, "CORRECT")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("reports a held-back check as failed, but the newest run of them "
                      "passed", r.stdout)
        # A run from an earlier spawn is no run of this one.
        n = self.verifier("re-check", run=None, what_changed="a correction")
        old = time.time() - 3600
        for rec in (self.dir / "tmp" / "run" / "records").glob("*.json"):
            data = json.loads(rec.read_text())
            data["started"] = old
            rec.write_text(json.dumps(data))
        self.write("SPEC_EVAL.md", self.report(self.ALL_PASS))
        r = self.record_verifier(n)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no run of them was made in this spawn", r.stdout)

    def test_the_committed_column_is_verify_prep_s_not_the_verifier_s_word(self):
        self.switch()
        self.tester_returns()
        n = self.verifier(run="false")
        self.write("evidence/prep.json", json.dumps({"acceptance_exit": 0}))
        rows = (("1", "failed: a date next year was not shown", "failed", "matched"),
                *self.ALL_PASS[1:])
        self.write("SPEC_EVAL.md", self.report(rows, v1="unmet"))
        r = self.record_verifier(n, "CORRECT")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("Committed checks reads `failed` for condition(s) P1, but `verify "
                      "prep`'s acceptance run passed", r.stdout)
        # With the acceptance run red, the verifier's cell stands.
        self.write("evidence/prep.json", json.dumps({"acceptance_exit": 1}))
        r = self.record_verifier(n, "CORRECT")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        first = self.state()["held_back"]["first"]
        self.assertEqual((first["failed"], first["failed_alone"]), (1, 0))

    def test_the_report_needs_a_row_for_each_and_a_failing_one_opens_its_condition(self):
        self.switch()
        self.tester_returns()
        self.job("verifier", mode="first pass")
        self.spec_eval()
        r = self.cmd("check-artifact", self.dir / "SPEC_EVAL.md")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no `## Held-back checks` section: the run holds 3 check(s) back",
                      r.stdout)
        self.write("SPEC_EVAL.md", self.report(self.ALL_PASS[:2]))
        r = self.cmd("check-artifact", self.dir / "SPEC_EVAL.md")
        self.assertIn("has no row for condition PS1", r.stdout)
        self.write("SPEC_EVAL.md", self.report(self.ALL_PASS))
        r = self.cmd("check-artifact", self.dir / "SPEC_EVAL.md")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # A failing held-back check is a failing check of its condition.
        failing = (("1", "failed: a date next year was not shown", "passed", "matched"),
                   *self.ALL_PASS[1:])
        self.write("SPEC_EVAL.md", self.report(failing))
        r = self.cmd("check-artifact", self.dir / "SPEC_EVAL.md")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("condition P1: its held-back check failed, so it is unmet or partial",
                      r.stdout)
        self.write("SPEC_EVAL.md", self.report(failing, v1="unmet"))
        self.assertEqual(self.cmd("check-artifact", self.dir / "SPEC_EVAL.md").returncode, 0)
        # One judged wrong is listed as defective, by its condition.
        wrong = (("1", "wrong: it expects a time, and the condition gives a date",
                  "passed", "matched"), *self.ALL_PASS[1:])
        self.write("SPEC_EVAL.md", self.report(wrong, v1="partial"))
        r = self.cmd("check-artifact", self.dir / "SPEC_EVAL.md")
        self.assertIn("list it under `## Defective acceptance checks` as `held-back "
                      "check for condition P1", r.stdout)
        self.write("SPEC_EVAL.md", self.report(wrong, v1="partial", defective=self.WHY))
        self.assertEqual(self.cmd("check-artifact", self.dir / "SPEC_EVAL.md").returncode, 0)
        r = self.cmd("eval-status")
        self.assertIn("REPAIR", r.stdout)
        self.write("SPEC_EVAL.md", self.report(
            (("1", "maybe", "passed", "matched"), *self.ALL_PASS[1:])))
        r = self.cmd("check-artifact", self.dir / "SPEC_EVAL.md")
        self.assertIn("Held-back check is `maybe`; start it with one of passed, failed",
                      r.stdout)

    def test_nothing_the_coder_is_given_names_a_held_back_check(self):
        self.switch()
        self.tester_returns()
        n = self.verifier(run="false")
        quoted = "quotes the held-back check's test name for condition P2"
        a_file = "names a held-back check's file"
        spaced = self.NAME_2.upper().replace(" ", "  ")
        for now, said in ((f'"{self.NAME_2}" fails', quoted),
                          (f"{spaced} fails", quoted),  # case and spacing aside
                          ("see .auto-dev/held-back/checks/c2.test.ts", a_file),
                          ("see the test in C2.test.ts", a_file)):  # its name alone
            self.write("evidence/corrections.md", f"{CORRECTION}   Now: {now}\n")
            r = self.cmd("check-artifact", self.dir / "evidence" / "corrections.md")
            self.assertEqual(r.returncode, 1, now + r.stdout + r.stderr)
            self.assertIn(said, r.stdout)
        # A file's name counts only as a whole name, and not when a tracked
        # file of the repo has it too; a short test name only where quoted.
        (self.worktree / "src" / "legacy").mkdir(parents=True)
        (self.worktree / "src" / "legacy" / "c1.test.ts").write_text("old\n")
        self.sh("git", "add", "src/legacy/c1.test.ts", cwd=self.worktree)
        for now in ("src/abc2.test.ts passed", "src/legacy/c1.test.ts:40 is unrelated"):
            self.write("evidence/corrections.md", f"{CORRECTION}   Now: {now}\n")
            r = self.cmd("check-artifact", self.dir / "evidence" / "corrections.md")
            self.assertEqual(r.returncode, 0, now + r.stdout + r.stderr)
        # A committed check's own name and file may be quoted.
        self.write("evidence/corrections.md",
                   f'{CORRECTION}   Now: "sorts earliest first" fails in '
                   "src/sort.acceptance.test.ts\n")
        self.assertEqual(self.cmd("check-artifact",
                                  self.dir / "evidence" / "corrections.md").returncode, 0)
        # `record` refuses the return too, so the file never reaches the coder.
        failing = (("1", "passed", "passed", "matched"),
                   ("2", "failed: the later todo came first", "passed", "contradicted"),
                   ("S1", "passed", "passed", "matched"))
        report = self.report(failing).replace("| 2 | sorted | met |", "| 2 | sorted | unmet |")
        self.write("SPEC_EVAL.md", report)
        self.write("evidence/corrections.md",
                   f"{CORRECTION}   Now: see .auto-dev/held-back/checks/c2.test.ts\n")
        self.returned("verifier", n, next="CORRECT", tree="x", corrections="1")
        r = self.cmd("record", "verifier", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(a_file, r.stdout)
        self.assertTrue((self.dir / "held-back").is_dir())  # still there for the retry
        # Nor may the report, an evidence file or the probe plan name one.
        self.write("evidence/corrections.md", CORRECTION)
        self.write("SPEC_EVAL.md", report.replace(
            "failed: the later todo came first", f"failed: {self.NAME_2}"))
        r = self.cmd("check-artifact", self.dir / "SPEC_EVAL.md")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("SPEC_EVAL.md quotes the held-back check's test name", r.stdout)
        self.write("SPEC_EVAL.md", report)
        for rel in ("evidence/P2.txt", "evidence/C2.txt", "evidence/probe-plan.txt",
                    f"spec-problems/verifier-{n}.md"):
            path = self.write(rel, f"- condition 2: ran {self.NAME_2}\n")
            r = self.cmd("record", "verifier", str(n))
            self.assertEqual(r.returncode, 1, rel + r.stdout + r.stderr)
            self.assertIn(f"{path.name} {quoted}", r.stdout)
            path.unlink()
        r = self.cmd("record", "verifier", str(n))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # A review report and the PR description are checked the same way.
        self.job("verifier", mode="first pass")  # the manifest is read where it is
        review = self.write("CODE_REVIEW.md", CODE_REVIEW.format(tree="0" * 40)
                            + f"\nSee {self.NAME_2}.\n")
        self.assertIn(quoted, self.cmd("check-artifact", review).stdout)
        body = self.write("pr-body.md", f"## Summary\nThe test {self.NAME_2} failed.\n")
        r = self.lib("pr-body", "--check", body, "--dir", self.dir)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(quoted, r.stdout)

    def test_a_short_test_name_is_a_leak_only_where_it_is_quoted(self):
        self.switch()
        folder = held_back_folder(self.dir)
        manifest = folder / "HELD_BACK.md"
        manifest.write_text(manifest.read_text().replace(self.NAME_2, "returns an error"))
        path = self.write("evidence/corrections.md",
                          f"{CORRECTION}   Now: the handler returns an error, as asked\n")
        self.assertEqual(self.cmd("check-artifact", path).returncode, 0)
        for quoted in ('"returns an error"', "`returns_an_error`", '"ReturnsAnError"'):
            self.write("evidence/corrections.md", f"{CORRECTION}   Now: {quoted} fails\n")
            r = self.cmd("check-artifact", path)
            self.assertEqual(r.returncode, 1, quoted)
            self.assertIn("quotes the held-back check's test name for condition P2", r.stdout)

    def test_the_folder_is_found_where_it_was_first_kept_whatever_the_environment(self):
        self.switch()
        self.tester_returns()
        store = self.store()
        self.assertEqual(self.state()["held_back"]["store"], str(store))
        # A later session with other variables: the saved path is the one used.
        self.env["AUTO_DEV_HELD_BACK_DIR"] = str(self.tmp / "elsewhere")
        self.job("verifier", mode="first pass")
        self.assertTrue((self.dir / "held-back" / "checks" / "c1.test.ts").is_file())
        self.assertNotIn("lost", (self.dir / "briefs" / "verifier-1.md").read_text())
        self.assertFalse((self.tmp / "elsewhere").exists())
        # Moved out again with nothing left at the saved path, the folder goes
        # where the environment says now, and that path is the one saved.
        self.job("coder", "build")
        self.assertFalse((self.dir / "held-back").exists())
        self.assertEqual(self.state()["held_back"]["store"], str(self.store()))
        self.assertIn(str(self.tmp / "elsewhere"), str(self.store()))

    def test_the_held_back_manifest_follows_its_template(self):
        folder = held_back_folder(self.dir, ids=("1", "S1"), not_written=("2",))
        manifest = folder / "HELD_BACK.md"
        r = self.cmd("check-artifact", manifest)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        good = manifest.read_text()
        manifest.write_text(good.replace("| failed: no field |", "| passed |", 1))
        r = self.cmd("check-artifact", manifest)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("row P1: Base run `passed` is not a failure", r.stdout)
        manifest.write_text(good.split("## Not written")[0])
        self.assertIn("no `## Not written` section", self.cmd("check-artifact",
                                                              manifest).stdout)
        template = (SCRIPTS.parent / "templates" / "HELD_BACK.md").read_text()
        manifest.write_text("".join(  # the template's example row, as written
            ln for ln in template.split("-->", 1)[1].splitlines(True)
            if not ln.startswith(("| PS1 |", "| <id> |"))))
        r = self.cmd("check-artifact", manifest)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_removing_the_worktree_removes_the_folder_kept_outside_it(self):
        self.switch()
        self.tester_returns()
        self.assertTrue(self.store().is_dir())
        # A removal git refuses keeps the worktree and ends the run: the
        # folder outside it goes then too.
        r = self.cmd("cleanup-worktree")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertTrue(self.worktree.exists())
        self.assertIsNone(self.store())

    def test_a_removed_worktree_takes_the_folder_kept_outside_it_along(self):
        self.switch()
        self.tester_returns()
        for rel in self.CHECKS:  # git removes no worktree that holds untracked files
            (self.worktree / rel).unlink()
        r = self.cmd("cleanup-worktree")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(self.worktree.exists())
        self.assertIsNone(self.store())

    def test_a_tester_s_repair_gets_the_folder_and_it_leaves_again(self):
        self.switch()
        self.tester_returns()
        n = self.job("acceptance-tester", "repair", scope="ONLY conditions 2: x",
                     report="held-back check for condition 2: wrong order")
        self.assertTrue((self.dir / "held-back" / "HELD_BACK.md").is_file())
        self.returned("acceptance-tester", n, next="STANDS", checks="0", ambiguous="none")
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse((self.dir / "held-back").exists())
        self.assertTrue((self.store() / "HELD_BACK.md").is_file())
        self.assertEqual(self.state()["held_back"]["changed_by"], [1])  # it changed none


class VerifierBriefCase(WorkCase):
    """The verifier's brief and instructions on a standard- or high-risk run."""

    def mark_risk(self, high, mutation_max=None, standard_max=None):
        state = json.loads((self.dir / "state.json").read_text())
        state["high_risk"] = high
        if mutation_max is not None:
            state["settings"]["mutation_max"] = mutation_max
        if standard_max is not None:
            state["settings"]["mutation_standard_max"] = standard_max
        (self.dir / "state.json").write_text(json.dumps(state))

    def verifier_brief(self):
        r = self.cmd("brief", "verifier", "--set", "mode=first pass")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        path = Path(r.stdout.split("BRIEF:")[1].split()[0])
        agent = [ln for ln in r.stdout.splitlines() if ln.startswith("agent:")]
        return path.read_text(), agent

    def probes_step(self):
        """The verifier's numbered step headed "Probes", up to step 8."""
        lines = whole_instructions("verifier").splitlines()
        start = next(i for i, ln in enumerate(lines) if re.match(r"\d+\. Probes\b", ln))
        end = next(i for i in range(start + 1, len(lines)) if re.match(r"8\. ", lines[i]))
        return re.sub(r"\s+", " ", "\n".join(lines[start:end]))


class VerifierProbeBriefTest(VerifierBriefCase):
    def test_a_standard_risk_verifier_is_told_to_probe_each_checked_condition(self):
        (self.dir / "PLAN.md").write_text(PLAN_NO_SECURITY)
        self.mark_risk(False)
        brief, _ = self.verifier_brief()
        self.assertEqual([ln for ln in brief.splitlines() if ln.startswith("probes:")], [])
        step = self.probes_step()
        self.assertNotIn("{{probes}}", step)
        self.assertNotIn("high-risk", step)
        self.assertIn("one probe", step)
        self.assertIn("each condition with acceptance checks", step)

    def test_a_high_risk_verifier_brief_has_no_probe_switch_either(self):
        self.mark_risk(False)
        _, standard_agent = self.verifier_brief()
        self.mark_risk(True)
        brief, high_agent = self.verifier_brief()
        self.assertEqual([ln for ln in brief.splitlines() if ln.startswith("probes:")], [])
        # Both tiers' verifiers read the same instructions.
        self.assertEqual(high_agent, standard_agent)
        self.assertNotIn("{{probes}}", self.probes_step())


class VerifierMutationBriefTest(VerifierBriefCase):
    def test_a_standard_risk_verifier_gets_the_small_cap_and_a_high_one_the_full_cap(self):
        self.mark_risk(False)
        brief, _ = self.verifier_brief()
        self.assertIn("mutation_cap: 3 (a standard-risk run)", brief.splitlines())
        self.mark_risk(True)
        brief, _ = self.verifier_brief()
        self.assertIn("mutation_cap: 20", brief.splitlines())

    def test_a_state_from_before_the_standard_cap_gets_its_default(self):
        state = json.loads((self.dir / "state.json").read_text())
        state["settings"].pop("mutation_standard_max", None)
        (self.dir / "state.json").write_text(json.dumps(state))
        self.mark_risk(False)
        brief, _ = self.verifier_brief()
        self.assertIn("mutation_cap: 3 (a standard-risk run)", brief.splitlines())

    def test_the_standard_cap_is_set_by_its_own_key_and_never_passes_mutation_max(self):
        self.mark_risk(False, standard_max=5)
        brief, _ = self.verifier_brief()
        self.assertIn("mutation_cap: 5 (a standard-risk run)", brief.splitlines())
        self.mark_risk(False, mutation_max=2, standard_max=5)
        brief, _ = self.verifier_brief()
        self.assertIn("mutation_cap: 2 (a standard-risk run)", brief.splitlines())
        # The standard cap never changes a high-risk run's.
        self.mark_risk(True, mutation_max=20, standard_max=5)
        brief, _ = self.verifier_brief()
        self.assertIn("mutation_cap: 20", brief.splitlines())

    def test_standard_max_zero_turns_mutation_off_on_a_standard_risk_run_only(self):
        self.mark_risk(False, standard_max=0)
        brief, _ = self.verifier_brief()
        self.assertIn("mutation_cap: 0 (off: `mutation.standard_max: 0` on a standard-risk "
                      "run)", brief.splitlines())
        self.mark_risk(True, standard_max=0)
        brief, _ = self.verifier_brief()
        self.assertIn("mutation_cap: 20", brief.splitlines())

    def test_mutation_max_zero_turns_mutation_off_on_a_standard_risk_run_too(self):
        self.mark_risk(False, mutation_max=0)
        brief, _ = self.verifier_brief()
        self.assertIn("mutation_cap: 0 (off)", brief.splitlines())

    def test_the_mutation_step_keeps_a_standard_risk_run_to_lines_a_condition_turns_on(self):
        text = re.sub(r"\s+", " ", whole_instructions("verifier"))
        step = text[text.index("8. Mutation check"):text.index("Spec kept:")]
        self.assertIn("When the cap line says a standard-risk run", step)
        self.assertIn("only on a changed line that a condition's stated outcome turns on", step)
        self.assertIn("never on a line no condition depends on", step)
        self.assertIn("each condition one mutant before any gets a second", step)
        # The reviewer reads the same tree: the runner holds the mutants for it.
        self.assertIn("plants nothing until the reviewer has returned", step)

    def test_the_verifier_s_wait_for_the_reviewer_is_the_runner_s(self):
        lib = SCRIPTS / "lib"
        seconds = int(re.search(r"^REVIEWER_WAIT = (\d+)\b", (lib / "mutation_run.py").read_text(),
                                re.M).group(1))
        self.assertEqual(seconds % 60, 0)
        text = re.sub(r"\s+", " ", whole_instructions("verifier"))
        self.assertIn(f"`NOT_RUN` when the reviewer is still out after {seconds // 60} minutes",
                      text)
        usage = re.sub(r"\s+", " ", (lib / "cmd_mutants.py").read_text())
        self.assertIn(f"--reviewer-wait seconds (default {seconds})", usage)

    def test_the_reviewer_writes_its_result_file_last_and_touches_nothing_after(self):
        text = (SCRIPTS.parents[2] / "agents" / "reviewer.md").read_text()
        result = re.sub(r"\s+", " ", text[text.index("## Result"):])
        self.assertIn("Write `{{result_file}}` last, after every report is written and every "
                      "check above has run", result)
        self.assertIn("holds its mutants until that file exists", result)
        self.assertIn("read no file of the repo and run nothing after it", result)

    def test_the_app_s_hold_is_counted_as_the_holder_counts_it(self):
        hold = int(re.search(r"^HOLD, HOLD_MIN, HOLD_MAX = (\d+),",
                             (SCRIPTS / "lib" / "app_run.py").read_text(), re.M).group(1))
        text = re.sub(r"\s+", " ", whole_instructions("verifier"))
        # The holder starts the clock once the app is ready, not at `app up`.
        self.assertIn(f"The app stops by itself {hold} seconds after it became ready", text)
        self.assertNotIn("seconds after `app up`", text)

    def test_mutation_off_goes_on_to_the_running_system_pass(self):
        text = re.sub(r"\s+", " ", whole_instructions("verifier"))
        step = text[text.index("8. Mutation check"):text.index("9. Running-system pass")]
        # Step 9 follows step 8: cap 0 ends the mutation step, never the pass.
        self.assertIn('At cap 0, write "off" in the Mutation section, skip the rest of this '
                      "step and go on to step 9.", step)
        self.assertNotIn("stop here", step)
        running = text[text.index("9. Running-system pass"):text.index("Spec kept:")]
        self.assertIn("with mutation off, straight after step 7", running)

    def test_a_high_risk_run_with_mutation_max_zero_turns_mutation_off(self):
        self.mark_risk(True, mutation_max=0)
        brief, _ = self.verifier_brief()
        self.assertIn("mutation_cap: 0 (off)", brief.splitlines())


class VerifierProbeStepTest(VerifierBriefCase):
    """What the verifier's Probes step says, whatever the tier."""

    def test_the_probes_step_has_no_switch_that_skips_it(self):
        step = self.probes_step().lower()
        for switch in ("skip", "unless", "only on"):
            self.assertNotIn(switch, step)
        # "off" as a switch ("at `off`", "off on a standard-risk run").
        self.assertIsNone(re.search(r"\boff\b", step), step)
        self.assertTrue("whatever the risk tier" in step or "every pass" in step, step)

    def test_the_probes_step_runs_a_few_probes_on_the_old_code_through_run(self):
        step = self.probes_step()
        self.assertIn("at most three", step)
        self.assertIn("pass-to-pass", step)
        self.assertIn("autodev.py run test --dir {{artifact_dir}} --old-code", step)
        self.assertIn("--out {{artifact_dir}}/evidence/old-code/", step)
        # Never by changing the worktree the reviewer reads.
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
        # A difference nobody asked for goes to the report, not to the coder.
        self.assertIn("*Behavior changes no condition asked for*", step)
        self.assertIn("adds no entry to evidence/corrections.md", step)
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
    def test_the_planner_s_size_and_risk_are_recorded_and_checked_against_the_plan(self):
        self.returned("planner", 1, next="FITS", **{**PLANNED, "risk": "standard"})
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("risk is standard but PLAN.md's `Risk:` line says high", r.stdout)
        self.returned("planner", 1, next="FITS", **PLANNED)
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        state = self.state()
        self.assertEqual(state["size"], "FITS")
        self.assertTrue(state["high_risk"])
        self.assertTrue(state["settings"]["post_plan_gate"])

    def test_the_planner_s_size_must_match_the_plan_s_size_check(self):
        self.returned("planner", 1, next="OVERSIZED", **PLANNED)
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("next is OVERSIZED but PLAN.md's size check says FITS", r.stdout)

    def test_security_criteria_need_a_high_risk_plan(self):
        self.write("PLAN.md", PLAN.replace("Risk: high", "Risk: standard"))
        self.returned("planner", 1, next="FITS", **{**PLANNED, "risk": "standard"})
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Security/Compliance criteria but its `Risk:` is not high", r.stdout)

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
            "   - Edge: an invalid date is rejected → 400\n", "", 1))
        self.returned("planner", 1, next="FITS", **PLANNED)
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("PLAN.md: condition P1 has no `Edge:` line", r.stdout)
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

    def test_the_critic_can_t_lower_a_high_plan(self):
        self.state_size("FITS")  # PLAN.md is the fixture: Risk: high
        self.write("plan-review/1.md", plan_review("REVISE", "standard",
                                                   [("`src/due.ts:3`", "add a step")]))
        self.returned("plan-critic", 1, next="REVISE", blockers="1", risk="standard")
        r = self.cmd("record", "plan-critic", "1")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("the critic can't lower the tier", r.stdout)

    def test_the_critic_s_result_must_match_its_review(self):
        self.state_size("FITS")
        self.write("PLAN.md", PLAN_NO_SECURITY)
        self.write("plan-review/1.md", plan_review("REVISE", "standard",
                                                   [("`src/due.ts:3`", "add a step")]))
        for data, why in (
                ({"next": "APPROVE", "blockers": "1", "risk": "standard"},
                 "next is APPROVE but the review's verdict is REVISE"),
                ({"next": "REVISE", "blockers": "2", "risk": "standard"},
                 "blockers is 2 but the review lists 1"),
                ({"next": "REVISE", "blockers": "1", "risk": "high"},
                 "risk is high but the review's `Risk:` says standard")):
            self.returned("plan-critic", 1, **data)
            r = self.cmd("record", "plan-critic", "1")
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn(why, r.stdout)
        self.returned("plan-critic", 1, next="REVISE", blockers="1", risk="standard")
        r = self.cmd("record", "plan-critic", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_critic_must_write_its_review(self):
        self.returned("plan-critic", 1, next="APPROVE", blockers="0", risk="high")
        r = self.cmd("record", "plan-critic", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("plan-review/1.md does not exist", r.stdout)

    def test_a_high_risk_critic_raises_the_tier(self):
        self.write("PLAN.md", PLAN_NO_SECURITY)
        self.returned("planner", 1, next="FITS", **{**PLANNED, "risk": "standard"})
        self.assertEqual(self.cmd("record", "planner", "1").returncode, 0)
        self.write("plan-review/2.md", plan_review("APPROVE", "high"))
        self.returned("plan-critic", 2, next="APPROVE", blockers="0", risk="high")
        self.assertEqual(self.cmd("record", "plan-critic", "2").returncode, 0)
        state = self.state()
        self.assertTrue(state["high_risk"])
        self.assertTrue(state["settings"]["post_plan_gate"])
        self.assertIn("high risk, post-plan gate on: the plan critic says the risk is high",
                      [n["text"] for n in state["notes"]])

    def test_verifier_next_must_match_eval_status(self):
        (self.dir / "SPEC_EVAL.md").write_text(SPEC_EVAL.format(
            tree="0" * 40, v1="unmet", v2="met", e2="x", judgment="Justified",
            defective="None."))
        self.returned("verifier", 1, next="ALL_MET", tree="x", corrections="0")
        r = self.cmd("record", "verifier", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("eval-status says CORRECT", r.stdout)
        (self.dir / "evidence").mkdir(exist_ok=True)
        (self.dir / "evidence" / "corrections.md").write_text(
            "# Required changes\n1. Show the due date next to the title in src/list.ts\n")
        self.returned("verifier", 1, next="CORRECT", tree="x", corrections="1")
        r = self.cmd("record", "verifier", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("next: CORRECT", r.stdout)

    def test_a_plan_with_no_plan_file_is_refused(self):
        (self.dir / "PLAN.md").unlink()
        self.returned("planner", 1, next="FITS", **PLANNED)
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("PLAN.md", r.stdout)

    def test_a_review_report_must_follow_its_template(self):
        state = self.state()
        state["phase6"] = {"review_pass": 1}
        self.write_state(state)
        self.assertEqual(self.cmd("brief", "code-reviewer", "--mode", "review", "--set",
                                  "reviewer=R2", "--set", "scope=first").returncode, 0)
        report = self.dir / "review" / "pass-1" / "R2.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text("## Findings\nnone\n")
        self.returned("code-reviewer", 1, next="REVIEWED", findings="0", leads="0")
        r = self.cmd("record", "code-reviewer", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("R2.md: no `## Security leads` section", r.stdout)
        report.write_text("## Findings\nnone\n\n## Security leads\nnone\n\n"
                          "## Pre-existing\nnone\n")
        self.assertEqual(self.cmd("record", "code-reviewer", "1").returncode, 0)

    def test_a_must_fix_verdict_needs_its_corrections_file(self):
        from test_next import OPEN_REVIEW
        state = self.state()
        state["phase6"] = {"review_pass": 1}
        self.write_state(state)
        (self.dir / "CODE_REVIEW.md").write_text(OPEN_REVIEW.format(tree="0" * 40))
        self.returned("review-judge", 1, next="MUST_FIX", must_fix_open="1", revote="0")
        r = self.cmd("record", "review-judge", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("pass-1/corrections.md does not exist", r.stdout)

    def test_a_triaged_blocker_needs_a_required_change(self):
        self.assertEqual(self.cmd("brief", "triager", "--mode", "human").returncode, 0)
        self.returned("triager", 1, next="TRIAGED", blockers="1", acceptance_checks="0",
                      triage_file=str(self.dir / "triage" / "human-1.md"),
                      checks_file="none")
        r = self.cmd("record", "triager", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("human-1.md holds no required change", r.stdout)
        (self.dir / "triage" / "human-1.md").write_text(
            "# Required changes\n1. c-77: keep the field name when it is empty\n")
        self.assertEqual(self.cmd("record", "triager", "1").returncode, 0)

    def test_a_triage_file_named_through_a_symlink_is_this_triages_file(self):
        self.assertEqual(self.cmd("brief", "triager", "--mode", "human").returncode, 0)
        self.write("triage/human-1.md",
                   "# Required changes\n1. c-77: keep the field name when it is empty\n")
        self.write("triage/human-1-checks.md", "# Required changes\n1. 12345: the sort "
                   "check compares titles, not dates\n")
        link = self.tmp / "link"
        link.symlink_to(self.dir)
        self.returned("triager", 1, next="TRIAGED", blockers="1", acceptance_checks="1",
                      triage_file=str(link / "triage" / "human-1.md"),
                      checks_file=str(link / "triage" / "human-1-checks.md"))
        r = self.cmd("record", "triager", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.returned("triager", 1, next="TRIAGED", blockers="1", acceptance_checks="0",
                      triage_file=os.path.relpath(self.dir / "triage" / "human-1.md"),
                      checks_file="none")
        r = self.cmd("record", "triager", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not this triage's file", r.stdout)

    def review_brief(self, mode="review", **sets):
        state = self.state()
        state["phase6"] = {"review_pass": 1}
        self.write_state(state)
        args = [a for k, v in sets.items() for a in ("--set", f"{k}={v}")]
        r = self.cmd("brief", "code-reviewer", "--mode", mode, *args)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        (self.dir / "review" / "pass-1").mkdir(parents=True, exist_ok=True)

    def test_a_missing_review_report_is_refused(self):
        self.review_brief(reviewer="R2", scope="first")
        self.returned("code-reviewer", 1, next="REVIEWED", findings="0", leads="0")
        r = self.cmd("record", "code-reviewer", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("R2.md does not exist", r.stdout)

    def test_a_re_vote_is_checked_in_its_votes_file(self):
        self.review_brief("re-vote", reviewer="R2", findings="C1")
        votes = self.dir / "review" / "pass-1" / "VOTES-R2.md"
        votes.write_text("| Finding | Vote | Reason |\n|---|---|---|\n| C1 | agree | x |\n")
        self.returned("code-reviewer", 1, next="VOTED", findings="1", leads="0")
        r = self.cmd("record", "code-reviewer", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        votes.write_text("no table\n")
        r = self.cmd("record", "code-reviewer", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("VOTES-R2.md", r.stdout)

    def test_a_security_review_must_follow_its_template(self):
        broken = SECURITY_REVIEW.format(tree="0" * 40).split("## Coverage")[0]
        (self.dir / "SECURITY_REVIEW.md").write_text(broken)
        self.returned("security-reviewer", 1, next="CLEAN", must_fix="0", pre_existing="1")
        r = self.cmd("record", "security-reviewer", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("SECURITY_REVIEW.md: no `## Coverage` section", r.stdout)

    def test_the_judge_s_security_verdict_checks_security_review(self):
        from test_next import SECURITY_REVIEW
        broken = SECURITY_REVIEW.format(tree="0" * 40).split("## Coverage")[0]
        (self.dir / "SECURITY_REVIEW.md").write_text(broken)
        self.returned("review-judge", 1, next="VERIFIED", must_fix_open="0", revote="0")
        r = self.cmd("record", "review-judge", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("SECURITY_REVIEW.md: no `## Coverage` section", r.stdout)

    def test_spec_eval_must_follow_its_template(self):
        text = SPEC_EVAL.format(tree="0" * 40, v1="met", v2="met", e2="x",
                                judgment="Justified", defective="None.")
        (self.dir / "SPEC_EVAL.md").write_text(
            "\n".join(ln for ln in text.splitlines() if "Tree:" not in ln) + "\n")
        self.returned("verifier", 1, next="ALL_MET", tree="x", corrections="0")
        r = self.cmd("record", "verifier", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("SPEC_EVAL.md: no `Tree:` line", r.stdout)

    def test_a_malformed_return_is_refused(self):
        self.returned("coder", 1, next="DONE", blocked="0", test_changes="none")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("MALFORMED", r.stdout)
        r = self.cmd("record", "coder", "2")
        self.assertIn("MISSING", r.stdout)

    def test_every_result_key_is_required(self):
        self.returned("coder", 1, next="BUILT", blocked="0")
        r = self.cmd("record", "coder", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("MALFORMED", r.stdout)
        self.assertIn("`test_changes`", r.stdout)

    def test_coder_blocked_none_is_zero(self):
        for blocked in ("none", "0", 0, ""):
            self.returned("coder", 1, next="BUILT", blocked=blocked, test_changes="none")
            r = self.cmd("record", "coder", "1")
            self.assertEqual(r.returncode, 0, f"{blocked!r}: {r.stdout}{r.stderr}")
        self.returned("coder", 1, next="BUILT", blocked="2", test_changes="none")
        self.assertEqual(self.cmd("record", "coder", "1").returncode, 1)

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

    def test_verifier_unmet_with_a_defective_check_is_correct(self):
        self.spec_eval(v1="unmet", defective='- `src/due.acceptance.test.ts` :: '
                       '"shows the due date" — asserts a format PLAN.md does not give')
        self.write("evidence/corrections.md", CORRECTION)
        self.returned("verifier", 1, next="REPAIR", tree="x", corrections="1")
        r = self.cmd("record", "verifier", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("eval-status says CORRECT", r.stdout)
        self.returned("verifier", 1, next="CORRECT", tree="x", corrections="1")
        r = self.cmd("record", "verifier", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def judge(self, nxt, must_fix_open, revote, review=CODE_REVIEW):
        self.write("CODE_REVIEW.md", review.format(tree="0" * 40))
        self.returned("review-judge", 1, next=nxt, must_fix_open=must_fix_open,
                      revote=revote)
        return self.cmd("record", "review-judge", "1")

    def test_judge_next_must_match_the_review(self):
        # The fixture has one open must-fix row and two pending re-votes.
        r = self.judge("CLEAN", "1", "2")
        self.assertEqual(r.returncode, 1)
        self.assertIn("which is REVOTE", r.stdout)
        self.assertEqual(self.judge("REVOTE", "1", "2").returncode, 0)
        no_pending = "\n".join(ln for ln in CODE_REVIEW.splitlines()
                               if not ln.startswith(("| C4", "| C6")))
        r = self.judge("REVOTE", "1", "0", no_pending)
        self.assertEqual(r.returncode, 1)
        self.assertIn("which is MUST_FIX", r.stdout)
        r = self.judge("CLEAN", "1", "0", no_pending)
        self.assertEqual(r.returncode, 1)
        r = self.judge("REVOTE", "1", "1")
        self.assertIn("revote is 1", r.stdout)

    def test_triager_check_comments_go_to_the_checks_file(self):
        triage = self.dir / "triage" / "human-1.md"
        checks = self.dir / "triage" / "human-1-checks.md"
        self.write("triage/human-1.md", "# Required changes\nNone.\n")
        self.returned("triager", 1, next="TRIAGED", blockers="0", acceptance_checks="1",
                      triage_file=str(triage), checks_file=str(checks))
        r = self.cmd("record", "triager", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("holds no entry", r.stdout)
        self.write("triage/human-1-checks.md", "# Required changes\n1. 12345: the sort "
                   "check compares titles, not dates\n")
        r = self.cmd("record", "triager", "1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.returned("triager", 1, next="TRIAGED", blockers="1", acceptance_checks="1",
                      triage_file=str(triage), checks_file=str(checks))
        self.assertEqual(self.cmd("record", "triager", "1").returncode, 1)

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

    def test_the_tester_only_adds_to_a_file_the_repo_had(self):
        shared = self.worktree / "src" / "due.acceptance.test.ts"
        shared.parent.mkdir(parents=True, exist_ok=True)
        shared.write_text("the repo's own test\n")
        self.sh("git", "add", "src/due.acceptance.test.ts", cwd=self.worktree)
        self.sh("git", "commit", "-q", "-m", "the repo's test", cwd=self.worktree)
        n = self.job("acceptance-tester", "write", scope="ALL CONDITIONS")
        self.checks("src/sort.acceptance.test.ts")
        shared.write_text("the repo's own test, rewritten\nthe new check\n")
        self.returned("acceptance-tester", n, next="WRITTEN", checks="4", ambiguous="none")
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("src/due.acceptance.test.ts: you changed or removed line(s) 1",
                      r.stdout)
        shared.write_text("the repo's own test\nthe new check\n")
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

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

    def test_a_coder_that_breaks_a_check_and_fails_is_refused_too(self):
        # Whatever its status: a coder's edit left in a committed check would be
        # counted as broken already by the next coder's brief, and excused.
        self.tests_commit()
        n = self.job("coder", "build")
        (self.worktree / "src" / "due.acceptance.test.ts").write_text("weakened\n")
        self.returned("coder", n, status="failed")
        r = self.cmd("record", "coder", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("committed acceptance checks in src/due.acceptance.test.ts", r.stdout)

    def test_a_tester_that_rules_a_check_right_but_changed_the_tree_is_refused(self):
        self.tests_commit()
        n = self.job("acceptance-tester", "repair", scope="ONLY conditions 1: x",
                     report="the review")
        (self.worktree / "app.ts").write_text("the tester's edit\n")
        self.returned("acceptance-tester", n, next="STANDS", checks="0", ambiguous="none")
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("you changed app.ts but returned no repair", r.stdout)

    FAULT_ROW = FAULT_ROW
    RUNNING_ROW = ("## Not automatable\n"
                   "| # | Condition | Why no check can drive it | Proxy a verifier can run |\n"
                   "|---|-----------|---------------------------|--------------------------|\n"
                   "| 1 (Running) | the list shows the due date | only the started app "
                   "wires it | `autodev.py app do --condition 1 --via cli -- list` |")

    def fault_job(self):
        self.tests_commit()
        return self.job("acceptance-tester", "fault", report="the verifier's report",
                        scope="ONLY conditions 1: the running application contradicted "
                              "them")

    def test_a_fault_mode_return_is_held_to_the_check_it_says_it_wrote(self):
        n = self.fault_job()
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        check = self.worktree / "src" / "due.acceptance.test.ts"

        def record(nxt="WRITTEN"):
            self.returned("acceptance-tester", n, next=nxt, checks="1", ambiguous="none")
            return self.cmd("record", "acceptance-tester", str(n))

        r = record()  # it says WRITTEN, and MANIFEST.md lists no such check
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("condition P1: MANIFEST.md has no new check whose Base run starts "
                      "`failed on the built code` and no Not automatable row `P1 (Running)`",
                      r.stdout)
        self.assertIn("next is WRITTEN, but MANIFEST.md has no new check", r.stdout)
        check.write_text(check.read_text() + "\ntest: lists the due date\n")
        manifest.write_text(MANIFEST.replace("| 2 | sorted |", self.FAULT_ROW +
                                             "| 2 | sorted |"))
        r = record()  # the row is there; its run on the built code is not
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("`lists the due date`: base-run/P1.txt has no Result for it that "
                      "starts `failed on the built code`", r.stdout)
        self.write("acceptance/base-run/P1.txt", "Commit: def\nCommand: npx vitest run\n"
                   "Result: lists the due date: failed on the built code: no due date in "
                   "the list\nOutput:\n x\n")
        r = record("UNREACHABLE")  # a check was written: that is WRITTEN
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("next is UNREACHABLE, but MANIFEST.md lists a check written for the "
                      "fault", r.stdout)
        r = record("REPAIRED")  # another mode's token
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("is not one of UNREACHABLE, WRITTEN (in fault mode)", r.stdout)
        r = record()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # Its brief kept the check files as they were: the tests commit takes
        # only what it added (as a repair's does).
        brief = next(b for b in self.state()["briefs"] if b["worker"] == "acceptance-tester")
        self.assertIn("src/due.acceptance.test.ts", brief["check_blobs"])

    def test_a_fault_mode_tester_may_not_change_or_drop_a_line_that_was_there(self):
        n = self.fault_job()
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        check = self.worktree / "src" / "due.acceptance.test.ts"
        was = check.read_text()
        manifest.write_text(MANIFEST.replace("| 2 | sorted |", self.FAULT_ROW +
                                             "| 2 | sorted |"))
        self.write("acceptance/base-run/P1.txt", "Commit: def\nCommand: npx vitest run\n"
                   "Result: lists the due date: failed on the built code: no due date in "
                   "the list\nOutput:\n x\n")

        def record():
            self.returned("acceptance-tester", n, next="WRITTEN", checks="1",
                          ambiguous="none")
            return self.cmd("record", "acceptance-tester", str(n))

        # The whole file replaced by the new test alone: the committed checks
        # written before the build are gone.
        check.write_text("test: lists the due date\n")
        r = record()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("src/due.acceptance.test.ts: you changed or removed line(s) 1 that "
                      "were there at your brief", r.stdout)
        self.assertIn("in fault mode you only add your check", r.stdout)
        # Another check file deleted.
        check.write_text(was + "\ntest: lists the due date\n")
        other = self.worktree / "src" / "sort.acceptance.test.ts"
        kept = other.read_text()
        other.unlink()
        r = record()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("src/sort.acceptance.test.ts: you removed a file that was there "
                      "at your brief", r.stdout)
        other.write_text(kept)
        r = record()  # only lines added
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    APP_ROW = ('| 1 | due date shown | `app.ts` :: "lists the due date" | Other: the '
               "list shows it | integration | fail-to-pass | failed on the built code: no "
               "due date in the list |\n")

    def fault_on(self, row, dirty=None):
        """A fault job whose tester names `row`'s file as holding its check;
        `dirty`: app.ts as the coder left it, uncommitted, before the brief."""
        self.tests_commit()
        if dirty:
            (self.worktree / "app.ts").write_text(dirty)
        n = self.job("acceptance-tester", "fault", report="the verifier's report",
                     scope="ONLY conditions 1: the running application contradicted them")
        (self.dir / "acceptance" / "MANIFEST.md").write_text(
            MANIFEST.replace("| 2 | sorted |", row + "| 2 | sorted |"))
        self.write("acceptance/base-run/P1.txt", "Commit: def\nCommand: npx vitest run\n"
                   "Result: lists the due date: failed on the built code: no due date in "
                   "the list\nOutput:\n x\n")
        self.returned("acceptance-tester", n, next="WRITTEN", checks="1", ambiguous="none")
        return n

    def test_a_fault_mode_tester_cannot_rewrite_a_file_by_naming_it_a_check_file(self):
        # A tracked source file, named in MANIFEST.md only now: it is held to
        # its lines as they were at the brief, like any check file.
        coder = "export const one = 1;\nexport const two = 2;  // the coder's, uncommitted\n"
        n = self.fault_on(self.APP_ROW, dirty=coder)
        app = self.worktree / "app.ts"
        for text, line in (("test: lists the due date\n", "1, 2"),
                           (coder.replace("two = 2", "two = 3"), "2")):
            app.write_text(text)
            r = self.cmd("record", "acceptance-tester", str(n))
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn(f"app.ts: you changed or removed line(s) {line} that were there "
                          "at your brief", r.stdout)
        app.write_text(coder + "test: lists the due date\n")  # lines only added
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_clean_tracked_file_named_as_a_check_file_is_held_to_head(self):
        n = self.fault_on(self.APP_ROW)
        (self.worktree / "app.ts").write_text("test: lists the due date\n")
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("app.ts: you changed or removed line(s) 1 that were there", r.stdout)

    def test_a_fault_mode_check_file_is_a_regular_file_with_its_mode_kept(self):
        n = self.fault_on(self.FAULT_ROW)
        check = self.worktree / "src" / "due.acceptance.test.ts"
        was = check.read_text()
        check.write_text(was + "\ntest: lists the due date\n")
        check.chmod(0o755)
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("src/due.acceptance.test.ts: you changed whether the file is "
                      "executable", r.stdout)
        check.chmod(0o644)
        elsewhere = self.worktree / "src" / "elsewhere.ts"
        elsewhere.write_text(check.read_text())
        check.unlink()
        check.symlink_to(elsewhere)
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("src/due.acceptance.test.ts: a check file is a regular file, never "
                      "a symbolic link", r.stdout)
        # A folder where the file was is refused too, never read as untouched.
        check.unlink()
        check.mkdir()
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("src/due.acceptance.test.ts: a check file is a regular file, never "
                      "a symbolic link or a folder", r.stdout)

    def test_a_fault_brief_with_no_copy_of_the_files_could_not_be_checked(self):
        # A brief an earlier version wrote: never a pass.
        n = self.fault_on(self.FAULT_ROW)
        state = self.state()
        brief = next(b for b in state["briefs"] if b["worker"] == "acceptance-tester")
        del brief["check_blobs"]
        self.write_state(state)
        r = self.cmd("record", "acceptance-tester", str(n))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("keeps no copy of the files as they were", r.stdout + r.stderr)

    def test_an_earlier_pass_s_fault_check_does_not_answer_a_new_brief(self):
        # Pass 1 wrote a check for condition 1; pass 2 lists the condition again.
        self.tests_commit()
        manifest = self.dir / "acceptance" / "MANIFEST.md"
        manifest.write_text(MANIFEST.replace("| 2 | sorted |", self.FAULT_ROW +
                                             "| 2 | sorted |"))
        self.write("acceptance/base-run/P1.txt", "Commit: def\nCommand: npx vitest run\n"
                   "Result: lists the due date: failed on the built code: no due date in "
                   "the list\nOutput:\n x\n")
        n = self.job("acceptance-tester", "fault", report="the verifier's report",
                     scope="ONLY conditions 1: the running application contradicted them")

        def record(nxt):
            self.returned("acceptance-tester", n, next=nxt, checks="0", ambiguous="none")
            return self.cmd("record", "acceptance-tester", str(n))

        r = record("WRITTEN")  # nothing new was written
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("next is WRITTEN, but MANIFEST.md has no new check", r.stdout)
        manifest.write_text(manifest.read_text().replace("## Not automatable\nNone.",
                                                         self.RUNNING_ROW))
        r = record("UNREACHABLE")  # no test reaches this one: the row says so
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_fault_no_test_reaches_is_returned_with_its_row_and_an_untouched_tree(self):
        n = self.fault_job()
        manifest = self.dir / "acceptance" / "MANIFEST.md"

        def record():
            self.returned("acceptance-tester", n, next="UNREACHABLE", checks="0",
                          ambiguous="none")
            return self.cmd("record", "acceptance-tester", str(n))

        r = record()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no Not automatable row `P1 (Running)`", r.stdout)
        manifest.write_text(MANIFEST.replace("## Not automatable\nNone.", self.RUNNING_ROW))
        (self.worktree / "src" / "due.acceptance.test.ts").write_text("test, and a try\n")
        r = record()  # it wrote no check: the worktree is as it found it
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("a fault no test reaches (UNREACHABLE)", r.stdout)
        self.sh("git", "checkout", "--", "src/due.acceptance.test.ts", cwd=self.worktree)
        r = record()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_token_from_another_mode_is_refused(self):
        n = self.job("planner", "blocked", blocked="the steps listed in x")
        self.returned("planner", n, next="FITS", risk="high", reading="none",
                      entry_points_changed="no")
        r = self.cmd("record", "planner", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("is not one of PLAN_REVISED, SPEC_IMPOSSIBLE, UPDATE_OLD_TEST "
                      "(in blocked mode)", r.stdout)

    def test_a_security_reviewer_whose_counts_disagree_is_refused(self):
        n = self.job("security-reviewer", leads="none")
        (self.dir / "SECURITY_REVIEW.md").write_text(SECURITY_REVIEW.format(tree="0" * 40)
                                                     .replace(
            "| S2 | session token not rotated |",
            "| S3 | any user can set the date | `src/due.ts:9` | introduced | High "
            "| pending | must-fix | open |\n| S2 | session token not rotated |"))
        self.returned("security-reviewer", n, next="CLEAN", must_fix="0", pre_existing="0",
                      spec_problems="0")
        r = self.cmd("record", "security-reviewer", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("must_fix is 0 but SECURITY_REVIEW.md has 1 open must-fix", r.stdout)
        self.returned("security-reviewer", n, next="MUST_FIX", must_fix="1",
                      pre_existing="0", spec_problems="0")
        r = self.cmd("record", "security-reviewer", str(n))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_coder_that_breaks_a_committed_check_is_refused_once_it_was_whole(self):
        self.tests_commit()
        n = self.job("coder", "build")
        check = self.worktree / "src" / "due.acceptance.test.ts"
        check.write_text("test in src/due.acceptance.test.ts\nthe coder's own test\n")
        self.returned("coder", n, next="BUILT", blocked="0", test_changes="none")
        self.assertEqual(self.cmd("record", "coder", str(n)).returncode, 0)
        n = self.job("coder", "correction", corrections_file="the gate's reports")
        check.write_text("weakened\n")
        self.returned("coder", n, next="BUILT", blocked="0", test_changes="none")
        r = self.cmd("record", "coder", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("committed acceptance checks in src/due.acceptance.test.ts at line(s) 1",
                      r.stdout)
        # Broken before the brief: not this worker's doing.
        n = self.job("coder", "build")
        self.returned("coder", n, next="BUILT", blocked="0", test_changes="none")
        self.assertEqual(self.cmd("record", "coder", str(n)).returncode, 0)

    def test_a_new_break_in_a_file_already_broken_at_the_brief_is_refused(self):
        self.checks("src/due.acceptance.test.ts", "src/sort.acceptance.test.ts")
        (self.worktree / "src" / "due.acceptance.test.ts").write_text("one\ntwo\nthree\n")
        self.assertEqual(self.cmd("commit-tests").returncode, 0)
        check = self.worktree / "src" / "due.acceptance.test.ts"
        check.write_text("ONE\ntwo\nthree\n")  # broken before the brief
        n = self.job("coder", "build")
        check.write_text("ONE\ntwo\nTHREE\n")  # and a new break, later in the file
        self.returned("coder", n, next="BUILT", blocked="0", test_changes="none")
        r = self.cmd("record", "coder", str(n))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("src/due.acceptance.test.ts at line(s) 3", r.stdout)
        self.assertNotIn("line(s) 1", r.stdout)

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
        n = self.job("coder", "correction", corrections_file="the verifier's corrections")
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
                   "kept: the change needs it\n")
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
            extra = [k for k in keys if k not in ("worker", "status", "next")]
            if extra:
                del data[extra[0]]
                path.write_text(json.dumps(data))
                self.assertEqual(self.cmd("check-artifact", path).returncode, 1, agent.name)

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
            ("ANSWERED", "OUT_OF_SCOPE: asks whether the code is correct\n",
             "starts with OUT_OF_SCOPE"),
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
        ]
        for n, (token, answer) in enumerate(recorded, start=len(cases) + 1):
            self.returned("lookup", n, next=token, answer_file="")
            self.write(f"lookups/{n}.md", answer)
            r = self.cmd("record", "lookup", str(n))
            self.assertEqual(r.returncode, 0, (answer, r.stdout))

    def test_a_refused_return_recorded_twice_by_hand_counts_once_in_metrics(self):
        self.env["AUTO_DEV_METRICS_DIR"] = str(self.tmp / "metrics")
        n = self.job("planner", "write")
        self.returned("planner", n, next="FITS", reading="none", entry_points_changed="no")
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


class TreeGuardTest(WorkCase):
    """A worker that never changes the repo (the planner, the plan critic, the
    review judge, the triager) is held to the tree it was
    briefed on: `record` refuses a change outside .auto-dev/ and puts it back,
    but only a change the worker could have made."""

    def git(self, *args):
        return self.sh("git", "-C", str(self.worktree), *args)

    def reviewer(self):
        return self.job("plan-critic", "review")

    def answered(self, n):
        self.returned("plan-critic", n, status="blocked")

    def record(self, n):
        return self.cmd("record", "plan-critic", str(n))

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
        self.write(f"plan-review/{n}.md", "none\n")
        self.answered(n)
        r = self.record(n)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn(f"plan-critic-{n} changed 6 repo file(s)", r.stdout)  # with .env
        for path in (".gitignore", "app.ts", "new.ts", "notes.txt", "tool.sh"):
            self.assertIn(path, r.stdout)
        self.assertEqual((wt / "app.ts").read_text(), "export const one = 2;\n")
        self.assertEqual((wt / "notes.txt").read_text(), "the user's\n")
        self.assertEqual((wt / "tool.sh").read_text(), "#!/bin/sh\n")
        self.assertTrue(os.access(wt / "tool.sh", os.X_OK))
        self.assertFalse((wt / "new.ts").exists())
        self.assertEqual((wt / ".env").read_text(), env)  # ignored again, so kept
        backup = self.dir / "tree" / f"plan-critic-{n}"
        self.assertEqual((backup / "app.ts").read_text(), "export const one = 3;\n")
        self.assertEqual((backup / "new.ts").read_text(), "export {};\n")
        self.assertEqual(self.git("status", "--porcelain", "--", "app.ts", "tool.sh"),
                         " M app.ts\n")
        # Put back, the same return records when recorded again.
        self.assertEqual(self.record(n).returncode, 0)

    def test_each_worker_that_never_changes_the_repo_is_checked(self):
        guarded = [("planner", "write", {}), ("plan-critic", "review", {}),
                   ("review-judge", "security-verify", {}),
                   ("triager", "ci", {"failing": "test"})]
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
        result = self.dir / "returns" / f"plan-critic-{n}.json"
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
        r = self.cmd("brief", "plan-critic", "--mode", "review", "--retry", str(n))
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
        """Brief a plan critic in a run whose setup commands ran in the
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
                      if b["worker"] == "plan-critic" and b["n"] == n)
        second = int(datetime.fromisoformat(issued["at"]).timestamp()) * 10**9
        brief = self.dir / "briefs" / f"plan-critic-{n}.md"
        self.assertTrue(brief.is_file(), brief)
        os.utime(setup, ns=(second + setup_ns,) * 2)
        os.utime(brief, ns=(second + brief_ns,) * 2)
        return n

    def test_a_change_is_refused_when_setup_ended_earlier_in_the_briefs_second(self):
        before = (self.worktree / "app.ts").read_text()
        n = self.briefed_around_setup(300_000_000, 600_000_000)
        (self.worktree / "app.ts").write_text("// the critic's\n")
        self.answered(n)
        r = self.record(n)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(f"plan-critic-{n} changed 1 repo file(s)", r.stdout)
        self.assertIn("app.ts", r.stdout)
        self.assertEqual((self.worktree / "app.ts").read_text(), before)

    def test_with_the_brief_file_gone_setup_from_an_earlier_second_is_still_checked(self):
        before = (self.worktree / "app.ts").read_text()
        n = self.briefed_around_setup(-5 * 10**9, 600_000_000)
        (self.dir / "briefs" / f"plan-critic-{n}.md").unlink()
        (self.worktree / "app.ts").write_text("// the critic's\n")
        self.answered(n)
        r = self.record(n)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(f"plan-critic-{n} changed 1 repo file(s)", r.stdout)
        self.assertIn("app.ts", r.stdout)
        self.assertEqual((self.worktree / "app.ts").read_text(), before)

    def test_with_the_brief_file_gone_setup_in_the_recorded_second_skips_the_check(self):
        n = self.briefed_around_setup(300_000_000, 600_000_000)
        (self.dir / "briefs" / f"plan-critic-{n}.md").unlink()
        (self.worktree / "app.ts").write_text("// the critic's\n")
        self.answered(n)
        r = self.record(n)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.worktree / "app.ts").read_text(), "// the critic's\n")

    def test_setup_that_ended_after_the_brief_in_its_second_is_not_blamed(self):
        n = self.briefed_around_setup(900_000_000, 600_000_000)
        (self.worktree / "app.ts").write_text("// written by setup\n")
        self.answered(n)
        r = self.record(n)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.worktree / "app.ts").read_text(), "// written by setup\n")
        self.assertFalse((self.dir / "tree" / f"plan-critic-{n}").exists())

    def test_setup_and_brief_with_the_same_file_time_skip_the_check(self):
        n = self.briefed_around_setup(0, 0)  # a filesystem with whole-second times
        (self.worktree / "app.ts").write_text("// written by setup\n")
        self.answered(n)
        r = self.record(n)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.worktree / "app.ts").read_text(), "// written by setup\n")

    def test_a_re_sent_brief_is_dated_now_before_its_tree_is_snapshotted_again(self):
        n = self.reviewer()
        brief = self.dir / "briefs" / f"plan-critic-{n}.md"
        old = brief.stat().st_mtime - 3600  # sent out an hour ago
        os.utime(brief, (old, old))
        (self.worktree / "app.ts").write_text("// the user's, before the re-send\n")
        state = self.state()
        issued = next(b for b in state["briefs"]
                      if b["worker"] == "plan-critic" and b["n"] == n)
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
        (self.dir / "briefs" / f"plan-critic-{n}.md").unlink()
        (self.worktree / "app.ts").write_text("// the user's, before the re-send\n")
        state = self.state()
        issued = next(b for b in state["briefs"]
                      if b["worker"] == "plan-critic" and b["n"] == n)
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
    """record holds a worker's spec_problems and the coder's deviations to the
    files they count, and a worker that judges against PLAN.md to the spec as
    it was at its brief."""

    def triage(self, problems=None, **data):
        self.assertEqual(self.cmd("brief", "triager", "--mode", "human").returncode, 0)
        if problems is not None:
            self.write("spec-problems/triager-1.md", problems)
        self.returned("triager", 1, next="TRIAGED", blockers="0", acceptance_checks="0",
                      triage_file="none", checks_file="none", **data)
        return self.cmd("record", "triager", "1")

    def test_a_spec_problem_is_recorded_with_its_file(self):
        r = self.triage("- condition 2: comment 77: it asks for newest first\n"
                        "- missing: comment 78: a todo with no date sorts last\n",
                        spec_problems="2")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_spec_problem_count_must_match_its_file(self):
        r = self.triage(None, spec_problems="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("spec-problems/triager-1.md does not exist", r.stdout)
        r = self.triage("- condition 2: it asks for newest first\n", spec_problems="2")
        self.assertEqual(r.returncode, 1)
        self.assertIn("spec_problems is 2 but triager-1.md lists 1", r.stdout)

    def test_a_spec_problem_on_a_condition_the_spec_lacks_is_refused(self):
        r = self.triage("- condition 9: it asks for something else\n", spec_problems="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("condition P9 is not in PLAN.md", r.stdout)
        r = self.triage("- condition 2:\n", spec_problems="1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("2: say what is wrong", r.stdout)

    def test_a_ci_triager_never_reports_a_spec_problem(self):
        self.assertEqual(self.cmd("brief", "triager", "--mode", "ci",
                                  "--set", "failing=test").returncode, 0)
        self.write("triage/ci-1.md", "# Required changes\n1. fix the sort in src/sort.ts\n")
        self.write("spec-problems/triager-1.md", "- condition 2: the log says so\n")
        self.returned("triager", 1, next="CODE", blockers="0", acceptance_checks="0",
                      triage_file=str(self.dir / "triage" / "ci-1.md"), checks_file="none",
                      spec_problems="1")
        r = self.cmd("record", "triager", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("never reports a spec problem", r.stdout)

    def test_a_worker_that_edits_spec_md_is_refused_whatever_it_returns(self):
        self.assertEqual(self.cmd("brief", "triager", "--mode", "human").returncode, 0)
        (self.dir / "PLAN.md").write_text(PLAN.replace("earliest first", "latest first"))
        self.returned("triager", 1, status="failed")
        r = self.cmd("record", "triager", "1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("PLAN.md changed since your brief", r.stdout)

    def coder(self, deviations, text=None):
        self.assertEqual(self.cmd("brief", "coder", "--mode", "build").returncode, 0)
        if text is not None:
            self.write("deviations/coder-1.md", text)
        self.returned("coder", 1, next="BUILT", blocked="0", test_changes="none",
                      deviations=deviations)
        return self.cmd("record", "coder", "1")

    def test_the_coder_s_deviations_must_match_its_file(self):
        r = self.coder("1")
        self.assertEqual(r.returncode, 1)
        self.assertIn("deviations/coder-1.md does not exist", r.stdout)
        r = self.coder("0", "- step 1: the field goes on the Todo type instead\n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("deviations is 0 but", r.stdout)
        r = self.coder("1", "- step 1: the field goes on the Todo type instead\n")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_record_refuses_a_plan_with_a_wrong_heading(self):
        self.assertEqual(self.cmd("brief", "planner", "--mode", "write").returncode, 0)
        self.write("PLAN.md", PLAN.replace("## Build sequence", "## Steps"))
        self.returned("planner", 1, next="FITS", **PLANNED)
        r = self.cmd("record", "planner", "1")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("PLAN.md: headings must be", r.stdout)

    def test_check_artifact_reads_both_files(self):
        good = self.write("spec-problems/verifier-1.md", "- condition 1: x is wrong\n")
        self.assertEqual(self.cmd("check-artifact", good).returncode, 0)
        bad = self.write("spec-problems/verifier-2.md", "the spec is wrong\n")
        r = self.cmd("check-artifact", bad)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no `- condition <id>: <why>`", r.stdout + r.stderr)
        empty = self.write("deviations/coder-2.md", "nothing\n")
        self.assertEqual(self.cmd("check-artifact", empty).returncode, 1)


class CheckArtifactTest(WorkCase):
    def check(self, rel, text):
        path = self.dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return self.cmd("check-artifact", path)

    def test_plan_conditions(self):
        self.assertEqual(self.cmd("check-artifact", self.dir / "PLAN.md").returncode, 0)
        no_edge = PLAN.replace("   - Edge: an invalid date is rejected → 400\n", "")
        r = self.check("PLAN.md", no_edge)
        self.assertEqual(r.returncode, 1)
        self.assertIn("condition P1 has no `Edge:` line", r.stdout)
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

    def test_a_fault_is_listed_only_for_an_open_condition_the_app_was_used_for(self):
        self.with_recipe({"exercise": {"cli": "node dist/cli.js <args>"}})
        self.transcript(*self.session())
        head = "`## Faults the running system showed`"

        def check(faults, row="| 1 | due date shown | unmet | Strong | running system |"):
            text = SPEC_EVAL.format(tree="0" * 40, v1="met", v2="met", e2="x",
                                    judgment="Justified", defective="None.")
            return self.check("SPEC_EVAL.md", text.replace(self.ROW_1, row).replace(
                "\n## Unresolved", "\n## Faults the running system showed\n"
                f"{faults}\n\n## Unresolved"))

        for faults in ("- 1: the list shows no due date; the condition says it does",
                       "- condition 1: the list shows no due date", "None.", "- None.",
                       "- C1: the list shows no due date\n  and the condition says it does",
                       "<one line per fault,\nor None.>"):
            r = check(faults)
            self.assertEqual(r.returncode, 0, faults + "\n" + r.stdout)
        for faults, row, why in (
                ("- 1: no due date", "| 1 | due date shown | met | Strong | running system |",
                 f"{head} lists condition P1, whose verdict is `met`"),
                ("- 1: no due date", "| 1 | due date shown | unmet | Strong | integration |",
                 f"{head} lists condition P1, whose Level is not `running system`"),
                ("- 9: no due date", None,
                 f"{head} names condition P9, which the verdict table lacks"),
                ("- the list shows no due date", None,
                 "does not start with a condition's ID and a colon"),
                # Never dropped for its format: a line that is no bullet.
                ("1: the list shows no due date", None, "is not a `- <condition ID>: …` line"),
                ("1. 1: the list shows no due date", None, "is not a `- <condition ID>"),
                ("Condition 1: the list shows no due date", None,
                 "is not a `- <condition ID>")):
            r = check(faults, *([row] if row else []))
            self.assertEqual(r.returncode, 1, faults + "\n" + r.stdout)
            self.assertIn(why, r.stdout)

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
        # when a verifier returns it now.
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
        # The example rows a verifier copies are in the shape the check asks.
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
        self.assertIn("headings must be, in order", r.stdout)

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

    def test_a_plan_review(self):
        good = plan_review("REVISE", "high", [("`src/due.ts:3`", "add a step")])
        self.assertEqual(self.check("plan-review/1.md", good).returncode, 0)
        self.assertEqual(self.check("plan-review/2.md", plan_review()).returncode, 0)
        for text, why in (
                (good.replace("- Evidence: `src/due.ts:3`\n", ""),
                 "blocker B1 has no `Evidence:` line"),
                (good.replace("- Change: add a step\n", ""),
                 "blocker B1 has no `Change:` line"),
                (good.replace("Verdict: REVISE", "Verdict: APPROVE"),
                 "verdict APPROVE but 1 blocker(s) listed"),
                (plan_review().replace("Verdict: APPROVE", "Verdict: REVISE"),
                 "verdict REVISE but no `### B<n>.` blocker listed"),
                (plan_review("REVISE", "high", [("`a:1`", "x")] * 8),
                 "8 blockers: at most 7"),
                (good.replace("Verdict: REVISE", "Verdict: maybe"),
                 "`Verdict:` must be APPROVE or REVISE (found: MAYBE)"),
                (good.replace("Risk: high", "Risk: low"),
                 "`Risk:` must be standard or high (found: low)"),
                (good.replace("## Notes\nnone\n", ""), "no `## Notes` section")):
            r = self.check("plan-review/3.md", text)
            self.assertEqual(r.returncode, 1, why)
            self.assertIn(why, r.stdout)

    def test_a_return_that_is_not_an_object_is_a_problem_not_a_crash(self):
        r = self.check("returns/coder-1.json", "[1, 2]")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("not a JSON object", r.stdout)

    def test_corrections(self):
        self.assertEqual(self.check("evidence/corrections.md", "# Required changes\nNone.\n")
                         .returncode, 0)
        self.assertEqual(self.check("triage/ci-1.md", "Fix the build\n").returncode, 1)

    def test_reports(self):
        review = (FIXTURES / "CODE_REVIEW.md").read_text().format(tree="0" * 40)
        self.assertEqual(self.check("CODE_REVIEW.md", review).returncode, 0)
        self.assertEqual(self.check("CODE_REVIEW.md", review.replace("## Noise", "## Junk"))
                         .returncode, 1)

    def test_a_code_review_report_stating_its_lens_in_its_header_passes(self):
        report = ("# Code review R3 — pass 1\n\n"
                  "Scope: first\n"
                  "Lens: callers and compatibility\n"
                  "/code-review high: ran   ·   Coverage: full\n\n"
                  "## Findings\n"
                  "1. **A caller still reads the old exit code** — `src/run.ts:12` — "
                  "correctness\n"
                  "   Trigger path: `main` (`src/cli.ts:4`) runs a failing step; "
                  "`src/run.ts:12` treats exit 1 as success\n"
                  "   Why it is wrong: the failure is reported as a pass.\n\n"
                  "## Security leads\nnone\n\n"
                  "## Spec problems\nnone\n\n"
                  "## Pre-existing\n0 problems seen in code this change did not introduce.\n")
        r = self.check("review/pass-1/R3.md", report)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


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
    RUNS_CHECKS = ("coder", "acceptance-tester", "verifier", "fixer")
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
        self.assertIn("scope slow suites to the affected files", self.text("coder"))
        for name in ("fixer", "acceptance-tester", "verifier"):
            self.assertIn("spill large output", self.text(name), name)

    def test_no_worker_file_says_5_minutes(self):
        names = sorted(p.stem for p in self.AGENTS.glob("*.md"))
        self.assertGreaterEqual(len(names), 13, names)
        for name in names:
            text = self.text(name)
            self.assertIn("under 3 minutes", text, name)
            self.assertNotIn("5 minutes", text, name)

    def test_verifier_waits_on_a_backgrounded_verify_prep_notice(self):
        text = self.text("verifier")
        self.assertIn("except `verify prep` (step 1), whose acceptance run can take longer",
                      text)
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
        self.assertTrue(any("stash" in s and "the verifier" in s for s in rule), rule)

    def test_coder_still_works_test_first(self):
        self.assertIn("run it and see it FAIL, then make it pass", self.text("coder"))

    def test_run_wait_gets_a_bash_timeout_past_its_170_seconds(self):
        for name in self.RUNS_CHECKS:
            self.assertIn("run wait --dir {{artifact_dir}}` with that Bash call's timeout "
                          "set to 300000 ms", self.text(name), name)

    def verifier_step_3(self):
        text = self.text("verifier")
        start = text.index("3. The acceptance run:")
        return text[start:text.index("4. For each PLAN.md condition", start)]

    def verifier_fallback(self, step):
        """Step 3's sentence for a gate check with no `files` form."""
        sentences = re.split(r"(?<=[.!?:])\s+(?=[A-Z`])", step)
        fallback = [s for s in sentences if "has no scoped form" in s]
        self.assertEqual(len(fallback), 1, sentences)
        return fallback[0]

    def test_verifier_fallback_drops_only_the_files_flag_and_keeps_the_bash_timeout(self):
        fallback = self.verifier_fallback(self.verifier_step_3())
        self.assertRegex(fallback, r"the same command minus `--files <the check files>`,")
        self.assertIn("timeout set to 300000 ms", fallback)
        self.assertIsNone(re.search(r"--timeout\s+\d", fallback), fallback)

    def assert_says(self, text, said, name, present=True):
        """`said` is (or, with `present` false, is not) in `text`, reported briefly."""
        self.assertEqual(said in text, present,
                         f"{name}: {'missing' if present else 'still holds'} {said!r}")

    def test_the_coder_runs_test_checks_only_scoped_and_stops_at_the_third_failed_attempt(
            self):
        text = self.text("coder")
        for said in ("Never run a test check whole", "left to CI",
                     "name it in one line above the result block", "the third has failed"):
            self.assert_says(text, said, "coder")
        self.assert_says(text, "run the whole suite", "coder", present=False)

    def test_the_coder_still_runs_each_non_test_check_in_full(self):
        self.assert_says(self.text("coder"), "IN FULL, never scoped or sampled", "coder")

    def acceptance_run_step(self):
        """The verifier's step 3, whitespace collapsed."""
        text = self.text("verifier")
        start = text.index("3. The acceptance run")
        end = re.compile(r" 4\. [A-Z]").search(text, start)
        return text[start:end.start() if end else len(text)]

    def test_the_verifier_s_acceptance_run_names_no_timeout_and_lets_run_end_a_hung_check(
            self):
        step = self.acceptance_run_step()
        scoped = "run gate <n> --dir {{artifact_dir}} --files <the check files>"
        self.assert_says(step, scoped, "verifier step 3")
        at = step.index(scoped)
        after = step[at + len(scoped):].lstrip()
        self.assertFalse(after.startswith("--timeout"),
                         f"the scoped command is followed by {after[:16]!r}")
        self.assert_says(step[:at], "timeout set to 300000 ms",
                         "verifier step 3 before the scoped command")
        rest = step[step.index("has no scoped form"):]
        end = re.search(r"\.\s+[A-Z]", rest)
        fallback = rest[:end.start()] if end else rest
        self.assert_says(fallback, "timeout set to 300000 ms", "the fallback sentence")
        self.assert_says(fallback, "--timeout", "the fallback sentence", present=False)
        for said in ("`run` ends a hung check itself", "wait for it with `run wait`",
                     ("TIMED_OUT (exit 3), whether from `run` or from `run wait`, leaves "
                      "the conditions' checks unconfirmed by the run, not failed")):
            self.assert_says(step, said, "verifier step 3")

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
        for worker, sets in (("security-reviewer", {"leads": "none"}),
                             ("reviewer", {"scope": "first", "tree": "0" * 40})):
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
