"""autodev.py brief / record / check-artifact — briefing workers and checking what they return.

brief <worker> [--mode M] [--set name=value ...] [--retry N] [--dir <artifact-dir>]
brief profiler --out <dir> --set repo=<path> --set base=<branch> --set draft_path=<path>
brief lookup --out <dir> --set worktree=<repo> --set question='<question>'
    Writes briefs/<worker>-<n>.md: one `name: value` line for every slot the
    worker's agent file (agents/<worker>.md) uses in that mode. It fills what it
    can from state.json and the artifacts (the parts of the worker's
    instructions that only some spawns need, from templates/instructions/: in
    full when this spawn needs one, `none` otherwise (lib/instructions.py);
    paths, base, the task (the ticket's
    text, verbatim, when `init --ticket-text-file` stored it), the profile's
    test command and gate, the profile's property-based testing library (for
    the acceptance tester; `none`, with what to do, when the profile names
    none), each gate check's `run` lines (whole, and a test check's scoped
    forms), the acceptance checks' files and test names, the
    last survivors, the next review pass, the result file) and takes the rest
    from --set. The reviewer's `tree` is the tree its pass started on, so the
    caller passes it (`--set tree=<hash noted as the pass started>`); its
    instructions part for sensitive paths is filled as lib/instructions.py
    says. `--retry N` marks the brief
    as a re-spawn of job <worker>-N, which `record` refused: its
    `previous_issues` slot carries the issues saved for that job, after a line
    telling the worker to fix up its refused return rather than redo the job
    (none when it wrote no result file) (--set
    overrides), and job N is marked replaced, so `next` never re-spawns it
    too. Without --retry it is `none`. It refuses when a slot the worker needs has no value.
    A brief for a worker that judges against PLAN.md and may report it wrong
    (the reviewer)
    keeps PLAN.md's digest on its state entry (a --retry keeps the first
    brief's): `record` refuses a return that changed PLAN.md.
    A brief for a worker that never changes the repo (the planner)
    keeps the worktree's HEAD and the content of every file `git status` lists
    outside the artifact dir on its state entry, for `record`. A retry takes
    its own, and so does a brief `next` sends out again.
    Prints the agent type to spawn and the one-line prompt to give it.
    With --out (the profiler always; a lookup before the run exists), the
    brief goes to <dir> with no state.json: a lookup's answer goes to
    <dir>/lookup-<n>-answer.md and its symbol lookup is `grep -n`, and nothing is
    recorded (`record` needs a run; read the answer from the worker's reply).
    Exit: 0 written; 1 refused (the missing slots are listed, a --set names a
    part of the instructions (`part_…`), which only `brief` fills, or --retry
    names a job `record` did not refuse).

record <worker> <n>
    `next` does this itself, before it decides, for every issued brief whose
    result file exists; run it by hand to record one result now and see its
    verdict, as `next` would.
    For a worker whose brief kept the tree (see brief), it first compares the
    worktree with it, whatever the worker returned: a file `git status` lists
    outside the artifact dir that changed is refused. It backs each changed
    file up to tree/<worker>-<n>/ and puts it back as it was at the brief (a
    file git ignored again once .gitignore is back stays). Only a change the
    worker could have made counts: a file last written after its result file
    is left alone, and the check is skipped when HEAD moved (an outside
    commit, which Phase 6 handles), for a job already recorded or replaced or
    with no result file yet, when a worker that does change the repo was
    briefed while it was out, or when init's setup commands were still
    running at its brief.
    Reads returns/<worker>-<n>.json leniently: one JSON object; else its
    fenced block alone (an `auto-dev-result` block first, else the first
    that holds a JSON object or `key: value` lines with a status), so prose
    around it never counts; else its own `key: value` lines, where a key
    given twice with different values is refused; the worker is the
    job's; `status` and `next` are read by their first word in any case; a
    key of the block that is missing reads `none`. Refused as MALFORMED only
    when nothing reads as a result, a key is given twice with different
    values, the status isn't ok, blocked or failed,
    `next` is one the worker may not return (in its mode), or the planner's
    `reading` or `entry_points_changed` is none of its values. Those two are
    decisions and never default: left out, they read `none`, which is refused
    (MISMATCH) for `reading` when the brief names an ambiguous condition, and
    for `entry_points_changed` on a revision or a blocked step's decision
    once acceptance/MANIFEST.md exists. A fixer's
    FIXED with a status other than ok is read as no fix (`next` none).
    For an ok return it reads what the worker's files settle, rather than
    checking numbers the worker returned, and records that, noting a value
    read differently: the reviewer's `next` (MUST_FIX or CLEAN) and its
    `must_fix_open` and `must_fix` from CODE_REVIEW.md (which must be this
    pass's, as its `Latest pass:` line says, with the pass's JUDGMENT.md)
    and SECURITY_REVIEW.md (each Verdict and Status cell read leniently:
    `**Must-fix**` is must-fix; a MUST_FIX the reports hold no open must-fix
    for is refused, never read as CLEAN), and its `spec_problems` from
    spec-problems/reviewer-<n>.md (no file, an empty one or one that says
    only `none` is none; else the file holds only `-
    condition <id>: <why>` and `- missing: <why>` lines, each id a condition
    or criterion PLAN.md has; no other worker reports one); the planner's
    write-mode `next` from PLAN.md's size check (FITS or OVERSIZED, or it is
    refused) and its `risk` from the `Risk:` line (high when PLAN.md has
    Security/Compliance criteria); the coder's BLOCKED from
    blocked/coder-<n>.md, whose `- step <n>:` lines alone count (a BUILT
    whose file lists a step is BLOCKED; a BLOCKED whose file lists none is
    refused; a re-spawn's copy of an earlier spawn's list,
    coder-<n>.earlier.md, counts for nothing); a lookup's OUT_OF_SCOPE from
    its answer file's first line (an answer file with nothing in it, an
    OUT_OF_SCOPE whose file doesn't start with the decline, and a decline
    with more than its line and an `ask instead:` line, or citing a
    `file:line`, are refused: no verdict reaches the orchestrator).
    Refused as MISMATCH: a file the result needs is missing or invalid, or
    evidence doesn't hold. PLAN.md must pass check-artifact for the
    planner's plan results (a revision's size check stays FITS); SPEC_EVAL.md,
    CODE_REVIEW.md and SECURITY_REVIEW.md must exist and pass it. The
    coder's BUILT needs SPEC_EVAL.md, its evidence, with a row for every
    condition PLAN.md has, a valid verdict in each, and a Tree line that is
    the code as it is at `record` (the evidence is for the code it
    returned), written after its brief, on the tree `verify prep` checked in
    that job (evidence/tree-start.txt). The coder's UNCHANGED only on a
    correction with no required-changes file that carries red CI (its
    brief's `failing`) or the PR's comments (`comments`), with its summary
    of the red checks at ci/coder-<n>.md for red CI and its replies at
    comments/replies-coder-<n>.md for comments, and its last SPEC_EVAL.md
    still for the code as it is. A required-changes file that reaches the
    coder unedited (the reviewer's) must exist and hold numbered entries.
    The acceptance tester: each file MANIFEST.md names is in the worktree
    (it leaves its checks there; `next` commits them), in write mode as a
    file of its own, it changed no other file; its ambiguous conditions are
    read from acceptance/AMBIGUOUS.md when it wrote that file in this job
    (refused when that file can't be read or names none, and when it returns
    one with no such file); a tester that returned no repair left
    the tree as it was. A coder may change the contract: its changes are
    shown and judged, never refused here (lib/contract.py); its return is
    refused only when an approved condition is left with no check, or a
    condition it added leaves a gap in MANIFEST.md (check-manifest's rules:
    its checks' Base run reads `not run (added during the build)`), whatever
    its status. Each contract worker's result (the coder's too) notes each
    contract change it moved, with its new digest, who and why (state's
    contract_log, the coder's reasons from its deviations lines; the fixer's
    as kept): shown, never enforced here. A judge's (the reviewer's) return
    is refused, whatever its status, when PLAN.md changed since its brief.
    A fixer's report must exist, with HEAD where its brief found it; for
    NEEDS_CONSENT its proposal and for CANNOT_FIX why; for FIXED, its list of
    changes beyond the instruction (see overrides.beyond) and what
    `amend-checks` left. The paths it changed are read from the tree, not
    from its Changed section, except a file the running app left, which it
    keeps only by naming it under Changed.
    Once recorded it updates state.json (for the planner's write-mode
    return, the size check; a high tier in PLAN.md turns a run that FITS
    high-risk with the post-plan gate on, and nothing turns it off; a note
    of what came back and of each value read differently, and the result in
    the log `autodev.py next` reads) and prints `RECORDED` with the `next`
    token.
    Exit: 0 recorded; 1 refused: the return is missing or can't be read
    (`MISSING`, `MALFORMED`), or a file it needs is missing or invalid, or
    its evidence doesn't hold (`MISMATCH`), each issue printed. Either way the
    issues are saved in state.json for job
    <worker>-<n>: run `autodev.py next`, which re-spawns it with a brief whose
    `previous_issues` carries them (as `brief <worker> --retry <n>` writes). A
    later RECORDED for <worker>-<n> clears them. Each refused job is counted
    once for metrics.json (by worker and token), even when it is recorded again
    or its retry is accepted. Recording a job again keeps its place in the
    log. Don't guess.

check-artifact <file>
    Checks one artifact against its template before a worker returns it:
    PLAN.md (its headings, in any order, each condition's Verify by line and
    its own code, a `Risk:` line of standard or high, and a `Review effort:`
    line of high or xhigh; an OVERSIZED plan may stop at its size check),
    acceptance/MANIFEST.md, SPEC_EVAL.md
    (its verdicts, its `Tree:` line, and each row's Level: one of none, unit,
    integration, end-to-end, running system, with `not verified against the
    running system: <reason>` when it is none or below the condition's Verify
    by, where a condition is never met at Strong; no higher than the
    condition's lowest check in MANIFEST.md, except `running system`, which is
    accepted only when the run has a usable run recipe and `autodev.py app`'s
    transcript beside the report holds an `app do` run for that condition on
    the report's tree, with the recipe's command and its output file in the
    session's folder, in a session `app up` opened and that ended without the
    tree changing; no other row saying the
    running system was verified; and, when the run has a run recipe, no
    condition met at Strong whose cell says it was not verified against the
    running system), CODE_REVIEW.md and SECURITY_REVIEW.md (their lines and
    sections, a `Must-fix: <n> open` line that agrees with the open must-fix
    rows, and each security finding's Verdict and Status, read leniently,
    one of its words), lint/<CHECK>.md, a
    required-changes file (corrections.md), a spec-problems file
    (spec-problems/<worker>-<n>.md, held to the run's PLAN.md), the coder's
    deviations (deviations/coder-<n>.md: a contract line is noted when it
    gives no reason, or names a condition the run's PLAN.md lacks), or a
    returns/<worker>-<n>.json file (read as `record` reads it before it looks
    at any other file: the same lenient parse, the worker from the file's
    name, the tokens of the mode the run briefed that job in).
    Exit: 0 it follows the template; 1 problems (each printed).

All exit 2 when they could not run — never a pass.
"""

import copy
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import (
    appeared,
    base_merge,
    briefs,
    cmd_run,
    contract,
    instructions,
    overrides,
    questions,
    tree_guard,
)
from . import artifacts as art
from . import state as st
from .base_gate import BASE_DIR
from .output import CANNOT_RUN, FAILED, Fail, emit
from .testfiles import test_keys

SCRIPTS = Path(__file__).resolve().parent.parent
SKILL_DIR = SCRIPTS.parent
BINDING_RULES = ("the repo's CLAUDE.md or AGENTS.md, CONTRIBUTING and coding-guideline "
                 "docs, and the security directives named in {artifact_dir}/profile.md; "
                 "they override finishing the task")
# PLAN.md's headings, in order. An OVERSIZED plan stops at its size check.
PLAN_HEADINGS = ("## Context", "## Conditions", "## Assumptions", "## Size check")
STEP_HEADINGS = ("## Files", "## Design", "## Build sequence", "## Test plan",
                 "## Migrations / config")
VERDICTS = {"met", "partial", "unmet", "manual"}
# The workers that judge against PLAN.md and may report a criterion wrong or
# missing (spec-problems/<worker>-<n>.md); they never edit PLAN.md.
SPEC_JUDGES = ("reviewer",)
# The workers that may change the contract after the seal: the coder, the
# planner and the tester (a plan revision), and the fixer (the user's words).
# Their brief notes the diff, so each change they make is shown with who made
# it and why, bound to that change (lib/contract.py): the coder's reasons are
# its deviations lines, the others' come from their brief.
CONTRACT_WORKERS = ("coder", "planner", "acceptance-tester", "fixer")
# The planner's keys `next` acts on, compared word for word.
PLANNER_VALUES = {"reading": {"none", "tester", "other"},
                  "entry_points_changed": {"none", "yes", "no"}}
# A spec problem's line: `- condition <id>: <why>`, `- condition <id>
# (blocking, contradicts <other id>): <why>` (no change can meet the
# conditions together: the run stops), or `- missing: <why>`. Emphasis around
# the head is ignored, and `blocking` anywhere in the head or a parenthetical
# right after the colon marks it (`non-blocking` doesn't). A line that starts
# `- condition` or `- missing` and reads as none of these is refused, never
# dropped (spec_problem_parse).
SPEC_LINE_RE = re.compile(r"^\s*[-*]\s+[*_`]*(condition|missing)\b(.*)$", re.IGNORECASE)
SPEC_ID_RE = re.compile(r"^[*_`\s]*(" + art.CONDITION_ID_PATTERN + r")\b(.*)$",
                        re.IGNORECASE)
SPEC_PAREN_RE = re.compile(r"^\s*[*_`]*\s*[(\[]([^)\]]*)[)\]][*_`]*(.*)$")
NON_BLOCKING_RE = re.compile(r"\bnon[-\s]?blocking\b", re.IGNORECASE)
BLOCKING_RE = re.compile(r"\bblocking\b", re.IGNORECASE)
DEVIATION_RE = re.compile(r"^\s*[-*]\s+\S")
# A blocked step's line: `- step <n>: <why>` (in any case, its words bold or not).
STEP_LINE_RE = re.compile(r"^\s*[-*]\s+[*_`]*step\s+\d+[*_`]*\s*:", re.IGNORECASE)


def add_arguments(parser, name):
    parser.add_argument("--dir", default=".auto-dev", help="the run's .auto-dev/")
    if name == "brief":
        parser.add_argument("worker")
        parser.add_argument("--mode")
        parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE")
        parser.add_argument("--out", help="where to write a profiler brief, or a lookup "
                                          "brief before the run exists (no state.json)")
        parser.add_argument("--retry", type=int, metavar="N",
                            help="re-spawn job <worker>-N, which record refused")
    elif name == "record":
        parser.add_argument("worker")
        parser.add_argument("n", type=int)
    elif name == "check-artifact":
        parser.add_argument("file")


# ---------------------------------------------------------------- brief

def parse_sets(pairs):
    values = {}
    for pair in pairs:
        name, sep, value = pair.partition("=")
        if not sep or not name:
            raise Fail(f"--set {pair!r} is not name=value", CANNOT_RUN, "ERROR")
        values[name.strip()] = value
    return values


def next_number(directory, worker):
    taken = [int(m.group(1)) for p in directory.glob(f"{worker}-*.md")
             if (m := re.match(rf"{re.escape(worker)}-(\d+)\.md$", p.name))]
    return max(taken, default=0) + 1


def tester_issues(state, ad):
    """The acceptance tester leaves its checks in the worktree, where `next`
    commits them: each file MANIFEST.md names must be there."""
    wt = Path(state["worktree"])
    return [f"{rel} is in MANIFEST.md but not in the worktree: write its checks there "
            "(at the path the repo's test layout uses) and leave them in place"
            for rel in check_files(ad) if not (wt / rel).is_file()]


def tester_tree_issues(state, ad, nxt, n):
    """The tester changes only the files MANIFEST.md names (its check files
    and its Other files), and in write mode writes the check files as files
    of their own: never into a file the repo has (a test file or a source
    file), since a sealed check file is compared whole from then on
    (lib/contract.py). An Other file may be one the repo has: a build or
    manifest file that registers a test file, say."""
    wt = state["worktree"]
    checks = check_files(ad)
    issues = []
    issued = next((b for b in state.get("briefs", [])
                   if b["worker"] == "acceptance-tester" and b["n"] == n), {})
    if nxt == "WRITTEN":
        base = base_commit(wt, state["repo"]["base"]) or "HEAD"
        try:
            rows, _ = art.manifest(Path(ad) / "acceptance" / "MANIFEST.md")
        except art.ArtifactError:
            rows = []
        for rel in sorted(test_names(rows)):  # a file it registers a check in may exist
            try:
                tree_guard.git(wt, "cat-file", "-e", f"{base}:{rel}")
            except Fail:
                continue  # a new file: all of it is the tester's
            issues.append(f"{rel} is a file the repo already has: write your checks in a "
                          "test file of their own, where the repo's layout puts tests for "
                          "that code, and put this file back as it was")
    before = issued.get("tester_tree")
    if before:
        after = tree_guard.snapshot(wt, ad)
        if after["head"] == before["head"]:
            other = [p for p in tree_guard.changed(before, after) if p not in checks]
            if other:
                issues.append("you changed " + ", ".join(other) + ", which MANIFEST.md names "
                              "as no check file: change only your check files (and "
                              "MANIFEST.md and base-run/); put the rest back, and remove "
                              "any file your test runs left")
    return issues


def tester_untouched_issues(state, ad, n):
    """A tester that ruled its checks right as written (STANDS), or stopped
    without a result, changed nothing in the worktree since its brief."""
    issued = next((b for b in state.get("briefs", [])
                   if b["worker"] == "acceptance-tester" and b["n"] == n), {})
    before = issued.get("tester_tree")
    if not before:
        return []
    after = tree_guard.snapshot(state["worktree"], ad)
    changed = tree_guard.changed(before, after) if after["head"] == before["head"] else []
    if not changed:
        return []
    return ["you changed " + ", ".join(changed) + " but returned no repair: a check you "
            "rule right as written (STANDS), or a return that isn't ok, leaves the "
            "worktree as it was. Put each back"]


def seal_text(state):
    """The reviewer's contract_seal slot: the commit that sealed the checks,
    and how to see a sealed file's change against it; for a run whose checks
    were committed before the seal existed, that it has none."""
    sha = contract.seal_commit(state)
    if not sha:
        return ("no commit: this run's checks were committed before auto-dev sealed the "
                "contract")
    return (f"commit {sha}; `git -C {state['worktree']} diff {sha} -- <path>` shows a "
            "sealed file's change since")


def check_files(ad):
    """The files MANIFEST.md names, sorted: those that hold acceptance checks,
    and the other files the tester wrote or edited for them (its `## Other
    files`: a fixture, a helper, a build file that registers a test file);
    [] when it can't be read. The tests commit holds exactly these."""
    try:
        rows, _ = art.manifest(Path(ad) / "acceptance" / "MANIFEST.md")
    except art.ArtifactError:
        return []
    return sorted(set(test_names(rows)) | set(contract.other_files(ad)))


def check_snapshot(state, ad):
    """{path: blob sha, or None when absent} for every check file MANIFEST.md
    names and every file a tests commit holds, as they are now."""
    wt = Path(state["worktree"])
    paths = sorted(set(check_files(ad)) | {p for c in state.get("tests_commits") or []
                                           for p in c["paths"]})
    present = [p for p in paths if (wt / p).is_file()]
    found = tree_guard.blobs(wt, present) if present else {}
    return {p: found.get(p) for p in paths}


def tests_shas(state):
    return [c["sha"] for c in state.get("tests_commits") or []]


def test_names(rows_):
    """{check file: [its checks' test names]}, in MANIFEST.md's order, each
    name once (a file with none maps to [])."""
    names = {}
    for r in rows_:
        cell = r["Check (path :: test name)"]
        path = art.check_path(cell)
        if path:
            name = cell.split("::", 1)[-1].strip().strip('"') if "::" in cell else ""
            names.setdefault(path, [])
            if name and name not in names[path]:
                names[path].append(name)
    return names


def acceptance_paths(ad):
    """Each file that holds committed acceptance checks, with their test names:
    a file can hold the coder's own tests too."""
    try:
        rows, _ = art.manifest(ad / "acceptance" / "MANIFEST.md")
    except art.ArtifactError:
        return "none"
    names = test_names(rows)
    return "; ".join(f"{p} (tests: " + ", ".join(f'"{n}"' for n in names[p]) + ")"
                     if names[p] else p for p in sorted(names)) or "none"


def survivors(ad):
    try:
        rows = art.spec_eval(ad / "SPEC_EVAL.md")["survivors"]
    except art.ArtifactError:
        return "none"
    keys = ("Mutant", "Location", "Change", "Condition", "Judgment")
    lines = ["| " + " | ".join(keys) + " |"] + [
        "| " + " | ".join(r.get(k, "") for k in keys) + " |" for r in rows]
    return "\n".join(lines) if rows else "none"


def symbol_lookup(ad):
    profile = ad / "profile.md"
    if profile.exists():
        for line in profile.read_text(encoding="utf-8").splitlines():
            if line.startswith("- **Symbol lookup:**"):
                return line.split(":**", 1)[1].strip()
    return "`grep -n`"


# The acceptance tester's property_testing slot when the profile names no
# library (or profile.md predates the line): example-based checks only.
NO_PROPERTY_TESTING = ("none (the profile names no property-based testing library: "
                       "write example-based checks only)")


def property_testing(ad):
    """The property-based testing library profile.md names, or the fallback."""
    return art.property_library(ad) or NO_PROPERTY_TESTING


def print_tree(worktree):
    out = subprocess.run([sys.executable, str(SCRIPTS / "check-fresh.py"), "--print-tree",
                          worktree], capture_output=True, text=True, check=False)
    tree = out.stdout.strip()
    if out.returncode != 0 or not tree:
        raise Fail(f"check-fresh.py --print-tree exited {out.returncode}: "
                   f"{(out.stderr or out.stdout).strip()}", CANNOT_RUN, "ERROR")
    return tree


def cut_commit(worktree, base):
    """The commit the worktree was cut from, as a literal sha, so a worker's
    git commands need no `$(...)` and stay put when origin/<base> moves.
    While a merge of the base is in progress (lib/base_merge.py), the base
    commit it brings in: the cut the merge commit will have, so a diff from
    it holds the change and the conflicts' resolution, not the base's own
    commits."""
    out = subprocess.run(["git", "-C", worktree, "merge-base", f"origin/{base}", "HEAD"],
                         capture_output=True, text=True, check=False)
    cut = out.stdout.strip()
    if out.returncode != 0 or not cut:
        raise Fail(f"git merge-base origin/{base} HEAD exited {out.returncode}: "
                   f"{(out.stderr or out.stdout).strip()}", CANNOT_RUN, "ERROR")
    merging = base_merge.merge_head(worktree)
    if merging and merging != cut and subprocess.run(
            ["git", "-C", worktree, "merge-base", "--is-ancestor", merging,
             f"origin/{base}"], capture_output=True, check=False).returncode == 0 and \
            subprocess.run(["git", "-C", worktree, "merge-base", "--is-ancestor", cut,
                            merging], capture_output=True, check=False).returncode == 0:
        return merging
    return cut


def base_commit(worktree, base):
    """`cut_commit`, or '' where that fails: measured against origin/<base>,
    never the main checkout's local base branch, which can lag far behind
    (every commit merged since would count as the run's). The local branch
    is read only when origin's can't be: it can only reach back further."""
    for ref in (f"origin/{base}", base):
        out = subprocess.run(["git", "-C", str(worktree), "merge-base", ref, "HEAD"],
                             capture_output=True, text=True, check=False)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    return ""


def issues_text(issues):
    return "\n".join(f"- {i}" for i in issues)


def mutation_cap_text(state):
    """The coder's `mutation_cap` line: the run's cap (lib/state.py) and, on
    a standard-risk run, the tier, which the coder's mutation step
    (templates/instructions/coder/mutation.md)
    reads to keep its few mutants to the lines a condition depends on."""
    cap, high = st.mutation_cap(state), state.get("high_risk")
    if cap:
        return str(cap) if high else f"{cap} (a standard-risk run)"
    if high or not state["settings"].get("mutation_max", st.MUTATION_MAX):
        return "0 (off)"
    return "0 (off: `mutation.standard_max: 0` on a standard-risk run)"


def old_code_runs_text(state):
    """The coder's `old_code_runs` line: whether its probes step may run
    a probe on the old code (lib/old_code.py)."""
    from . import old_code
    if old_code.enabled(state):
        return "allowed"
    return (f"not allowed (`{old_code.SETTING}: false`): run none, and write `Not "
            "checked: runs on the old code are turned off for this repo`")


def auto_values(worker, n, state, ad, mode):
    """Every AUTO slot's value for this run (some depend on the worker)."""
    s = state["settings"]
    found = cmd_run.test_check(s.get("gate", []))
    # As the gate runs it: a command's <args> is for `run … -- <arg>`.
    test = cmd_run.with_args(str(found[1].get("command") or ""), ()) if found else ""
    gate = gate_lines(s.get("gate", []), ad)
    phase6 = state.get("phase6", {})
    values = {
        "worktree": state["worktree"], "artifact_dir": str(ad), "skill_dir": str(SKILL_DIR),
        "base": state["repo"]["base"], "branch": state["branch"],
        "task": (state["task"].get("ticket_text") or state["task"].get("ask")
                 or state["task"].get("text", "")),
        "ticket": st.ticket_line(state["task"]).split(" — ")[0],
        "binding_rules": BINDING_RULES.format(artifact_dir=ad),
        "test_command": test or "none", "test_notes": s.get("test_notes") or "none",
        "mutation_cap": mutation_cap_text(state),
        "old_code_runs": old_code_runs_text(state),
        "gate_commands": gate or "none",
        "test_runs": test_runs(found[1], ad) if found else "none",
        "result_file": str(ad / "returns" / f"{worker}-{n}.json"),
        "pr": str(phase6.get("pr") or "none"),
        "pass": str(phase6.get("review_pass") or 1),
        "ci_file": str(ad / "ci" / f"coder-{n}.md"),
        "replies_file": str(ad / "comments" / f"replies-coder-{n}.md"),
        "answer_file": str(ad / "lookups" / f"{n}.md"),
        "blocked_file": str(ad / "blocked" / f"coder-{n}.md"),
        "deviations_file": str(ad / "deviations" / f"coder-{n}.md"),
        "spec_problem_file": str(ad / "spec-problems" / f"{worker}-{n}.md"),
        "fix_report": str(ad / overrides.FIX_DIR / f"fixer-{n}.md"),
        # Only the reviewer's brief names it: the diff reads every check file.
        "contract_changes": changes_text(state, ad) if worker == "reviewer" else "none",
        "contract_diff": str(ad / contract.DIFF_FILE),
        "contract_seal": seal_text(state),
        "contract_files": ", ".join(f"`{p}`" for p in sorted(
            (state.get("contract") or {}).get("files") or {})) or "none",
        "contract_kept": contract.kept_text(state),
        "base_red": base_red(state, ad),
    }
    return values


def changes_text(state, ad):
    """The reviewer's contract_changes slot (lib/contract.py). A diff that
    can't be read is never shown as no change: the brief can't be written."""
    try:
        items = contract.with_reasons(state, ad)
        return contract.brief_text(items, contract.write_full_diff(ad, items))
    except contract.ContractError as exc:
        raise Fail(f"cannot compare the contract with the sealed copy: {exc}", CANNOT_RUN,
                   "ERROR") from None


def base_red(state, ad):
    """The base_red slot: how the gate did on the untouched code before the
    plan (`quality-gate --base`), with the user's answer for each check red
    there."""
    base = state.get("base_gate")
    if not base:
        return "not run (the run started before this step)"
    if base.get("result") == "GREEN":
        return "every check passed there"
    answers = overrides.base_answers(state)
    commands = base.get("commands") or {}
    lines = []
    for report in base.get("failing") or []:
        what = ("it failed only on the run's own files under .auto-dev/, so it is the "
                "coder's to fix in this run" if report in (base.get("scratch") or []) else
                {"fix": "the user chose to fix it in this run",
                 "signoff": "the user signed it off as red on the base branch"}.get(
                    answers.get(report), "not answered"))
        lines.append(f"- `{commands.get(report, report)}` (its run there: "
                     f"{ad}/{BASE_DIR}/{report}): {what}")
    return "\n".join(lines)


# After every `run` line a brief gives: the Bash tool's default 120 s would cut
# a check short (a call still running at 180 s moves to the background, where
# `run wait` waits for it; `run` ends a hung check at its own timeout).
BASH = " with that Bash call's timeout set to 300000 ms"


def gate_lines(gate, ad):
    """The gate_commands slot: each check with the `run:` line that runs it
    whole, and a test check with its scoped lines too (`--files`, `--tests`),
    so a worker runs any check at any scope."""
    entries = []
    for i, c in enumerate(gate, 1):
        invocation = f"run gate {i}"
        shown = cmd_run.with_args(str(c.get("command") or ""), ())  # as the gate runs it
        lines = [(cmd_run.run_line(ad, invocation), "whole")]
        if c.get("kind") == "test":
            lines += cmd_run.scoped_runs(ad, c, invocation)
        entries.append("\n".join([f"{i}. `{shown}`"] + [
            f"   run: `{line}`{BASH}" + (f" ({note})" if note else "")
            for line, note in lines]))
    return "\n".join(entries)


def test_runs(check, ad):
    """The test_runs slot: the test check's scoped commands, filled in and ready
    to copy, and the line that runs it whole."""
    lines = [f"- `{line}`{BASH}" + (f" ({note})" if note else "")
             for line, note in cmd_run.scoped_runs(ad, check)]
    if lines and not cmd_run.has_form(check, "tests"):
        lines.append("- no test-ID form: scope by file")
    lines.append(f"- `{cmd_run.run_line(ad)}`{BASH} (the whole test check)")
    return "\n".join(lines)


def job(worker, n):
    return f"{worker}-{n}"


BLOCKED_ONCE = ("Your last spawn for this job returned `blocked`, and the run spawned "
                "you again once. If a tool call was refused because of how it was "
                "written, write it out in full (literal paths, `git -C <path>`, no shell "
                "variable or `$(…)`) and go on. If a person denied the call, don't ask "
                "again: return `blocked` at once. Otherwise return `blocked` again only "
                "for a reason a new attempt can't fix, and say what it is.")


# A worker blocked twice running on the same job is sent back once, to the
# worker that returned the second one (cmd_next.not_ok), before stop 6.
BLOCKED_AGAIN = ("The last two spawns for this job returned `blocked`. The run sends "
                 "it back once more before it stops and asks the user. If you returned "
                 "the last one, the reason you gave above its result block still "
                 "stands, so don't try the same thing again: find another way to do "
                 "the step. For a command "
                 "that was refused, use the form your instructions give for it "
                 "(`autodev.py run` where they name it), write it out in full (literal "
                 "paths, `git -C <path>`, no shell variable or `$(…)`), or use another "
                 "tool (Read, Grep or Glob rather than a shell command); then do the "
                 "job. If a person denied the call, return `blocked` at once. Return "
                 "`blocked` again only when no other way exists, and say what you "
                 "tried.")
# Workers whose own step handles a second blocked or failed return: not_ok
# leaves them out, and so does reading a blocked streak (blocked_last).
OWN_STOPS = ("fixer", "reviewer")
# Never sent back: OWN_STOPS, and the lookup, which no step spawns again (the
# orchestrator briefs each one itself), so a second blocked stops (stop 6).
NEVER_SENT_BACK = OWN_STOPS + ("lookup",)


def streak_log(state, worker):
    """The log since the last resume or lifting retry that a blocked streak of
    `worker` reads: without OWN_STOPS' results (their own steps handle them),
    unless `worker` is one."""
    lifted = max(state.get("resumed_seq", 0), state.get("lifted_seq", 0))
    return [e for e in sorted((e for e in state.get("log") or [] if not e.get("aside")),
                              key=lambda e: e.get("seq", 0))
            if e.get("seq", 0) > lifted
            and (e.get("worker") == worker or e.get("worker") not in OWN_STOPS)]


def blocked_last(state, worker, mode=None):
    """Whether the newest result since the last resume is this worker's (in
    `mode`), blocked. The same worker's results in another mode are skipped,
    and so are OWN_STOPS' (streak_log)."""
    log = [e for e in streak_log(state, worker)
           if not (e.get("worker") == worker and e.get("mode") != mode)]
    return bool(log) and log[-1].get("worker") == worker and \
        log[-1].get("status") == "blocked"


def blocked_twice(state, worker, mode=None):
    """Whether this worker's two newest results in `mode` since the last
    resume are both blocked, the newest being the newest result (blocked_last):
    the job then goes back once more (BLOCKED_AGAIN), to the worker that
    returned it when it can be reached. Never for NEVER_SENT_BACK."""
    if worker in NEVER_SENT_BACK or not blocked_last(state, worker, mode):
        return False
    same = [e for e in streak_log(state, worker)
            if e.get("worker") == worker and e.get("mode") == mode]
    return len(same) >= 2 and same[-2].get("status") == "blocked"


REFUSED_RETRY = ("`record` refused your last return for this job, and the files you wrote "
                 "for it are still in place. If they are complete, and any Tree line in "
                 "them is the tree now, start from them: fix each issue below, redo what "
                 "your fix makes stale (re-run, re-save, re-judge and re-stamp "
                 "the Tree line of whatever depends on what you change, as your "
                 "instructions say), and redo nothing else, even where your instructions "
                 "say to start clean or from scratch. If they are missing, partial or "
                 "from an earlier pass, do the job as your instructions say.")
NO_RESULT = "you wrote no result file at"  # MISSING: nothing returned to fix up
# The note a worker with a turn cap gets when its last spawn ended with no
# result file (next's pending_briefs): it may have run out of turns mid-job.
NO_RESULT_RETRY = ("Your last spawn for this job ended without writing its result file "
                   "(it may have run out of turns). What it changed is still in the "
                   "worktree: keep those edits, don't revert them or start over. Check "
                   "them against your instructions, finish what is left, and write your "
                   "result file. This is your one re-spawn for that: ending without a "
                   "result file again stops the run.")
# After the issues the replaced brief carried (a refusal's, BLOCKED_ONCE): they
# still stand, and one that says to undo an edit wins over "keep those edits".
NO_RESULT_AFTER = ("Fix each issue above too: where one says to undo an edit, undo it, "
                   "and keep the rest.")


def saved_issues(state, worker, retry):
    """The issues record saved for job <worker>-<retry>, after a line saying to
    fix up the refused return rather than redo the job; None without --retry."""
    if retry is None:
        return None
    issues = state.get("refused", {}).get(job(worker, retry))
    if not issues:
        raise Fail(f"--retry {retry}: record refused no return for {job(worker, retry)}",
                   FAILED, "REFUSED")
    if issues[0].startswith(NO_RESULT):
        return issues_text(issues)
    return REFUSED_RETRY + "\n" + issues_text(issues)


def run_recipe(ad):
    """The coder's run_recipe slot: how the profile says to run the app, or
    `none — <why>` (no recipe, turned off, or a run started before the key)."""
    from . import recipe
    return recipe.brief_text(st.load(ad), ad)


LAZY = {"acceptance_paths": acceptance_paths, "survivors": survivors,
        "symbol_lookup": symbol_lookup, "property_testing": property_testing,
        "run_recipe": run_recipe}


def brief(args):
    worker = args.worker
    given = parse_sets(args.set)
    if worker == "profiler" or (worker == "lookup" and args.out):
        if not args.out:
            raise Fail("a profiler brief needs --out <dir> (there is no run yet)",
                       CANNOT_RUN, "ERROR")
        if args.retry is not None:
            raise Fail(f"a {worker} brief with --out takes no --retry", CANNOT_RUN,
                       "ERROR")
        path, values = write_brief(None, Path(args.out).resolve(), worker, args.mode, given)
    else:
        try:
            state = st.load(args.dir)
        except st.StateError as exc:
            raise Fail(str(exc), CANNOT_RUN, "ERROR") from None
        path, values = write_brief(state, Path(state["artifact_dir"]), worker,
                                   args.mode, given, args.retry)
        st.save(args.dir, state)
    n = int(path.stem.rsplit("-", 1)[1])
    emit(args.json, "BRIEF", str(path), agent=f"auto-dev:{worker}", n=n,
         prompt=prompt_for(path), result_file=values.get("result_file", ""))
    return 0


def prompt_for(path, since=None, earlier=None):
    """The Agent call's prompt for brief `path`. With `since`, the short brief
    of a follow-up job (write_since), and `earlier`, the brief entry of the job
    it continues, one prompt serves both ways the job can go out: to the
    worker that did `earlier`, which reads only what changed, and to a fresh
    spawn, which reads the whole brief."""
    if since is None:
        return f"Your brief is at {path}. Read it first."
    return (f"Your brief is at {path}. If you did {earlier['worker']} #{earlier['n']} "
            f"earlier in this conversation, read only {since} instead: it lists what "
            "changed since that job's brief. Otherwise read the brief first.")


def nudge_prompt(path, worker, n, result):
    """The prompt that asks the worker of job <worker>-<n>, which ended without
    writing its result file `result`, to write it now (cmd_next.pending_briefs).
    It names the job's brief, so the plugin's hook counts its tokens to that
    job, and a fresh spawn that gets it instead does the job from the brief."""
    return (f"Your brief is at {path}. If you did {worker} #{n} earlier in this "
            f"conversation, you ended without writing your result file {result}: write "
            "it now, with any other file your instructions say to write with it that "
            "is missing, from the work you already did. Don't redo the job. Otherwise "
            "read the brief first.")


def since_path(ad, worker, n):
    """Where write_since puts the short brief of job <worker>-<n>: beside its
    brief, under a name next_number never counts."""
    return Path(ad) / "briefs" / f"{worker}-{n}.continue.md"


def write_since(ad, entry, earlier):
    """Write the short brief of brief entry `entry`, a follow-up job `next`
    offers to the worker that did brief entry `earlier`: the lines of its
    brief that changed since that job's (briefs.render_since). Marks `entry`
    as offered (`continues`, which metrics.json reads; the caller saves).
    Returns its path, or None when a brief file can't be read: the job then
    goes to a fresh spawn only."""
    folder = Path(ad) / "briefs"
    full = folder / f"{entry['worker']}-{entry['n']}.md"
    try:
        old = briefs.parse((folder / f"{earlier['worker']}-{earlier['n']}.md")
                           .read_text(encoding="utf-8"))
        new = briefs.parse(full.read_text(encoding="utf-8"))
        path = since_path(ad, entry["worker"], entry["n"])
        path.write_text(briefs.render_since(entry["worker"], entry["n"], earlier["n"],
                                            old, new, full), encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    entry["continues"] = job(earlier["worker"], earlier["n"])
    return path


def write_brief(state, where, worker, mode, given, retry=None, note=None):
    """Write briefs/<worker>-<n>.md and log it in `state` (the caller saves).

    `where` is the artifact dir, or with no run (state None: the profiler, a
    lookup before init) the folder to write into. `retry` re-spawns job
    <worker>-<retry>, which record refused: its saved issues fill
    previous_issues. With `note` (and `retry`), `record` need not have refused
    the job: previous_issues is the issues the brief of job <worker>-<retry>
    carried (its `carried` text: a refusal's issues, BLOCKED_ONCE), when it
    carried any, followed by the note; `next` re-spawns a worker that ended
    with no result file this way. Returns (path, the slot values)."""
    if worker not in briefs.RESULTS:
        raise Fail(f"unknown worker {worker!r}; one of {', '.join(sorted(briefs.RESULTS))}",
                   CANNOT_RUN, "ERROR")
    parts = sorted(s for s in given if s.startswith(instructions.PREFIX))
    if parts:
        # A part carries rules: which apply is the script's call, never a caller's.
        raise Fail(f"{', '.join(parts)}: a part of a worker's instructions is never "
                   "set by hand; `brief` fills it from the mode and the run's settings",
                   FAILED, "REFUSED")
    worker_modes = briefs.modes(worker)
    if worker_modes and mode not in worker_modes:
        raise Fail(f"{worker} needs --mode, one of {', '.join(worker_modes)}",
                   FAILED, "REFUSED")
    if not worker_modes and mode:
        raise Fail(f"{worker} has no modes", FAILED, "REFUSED")
    if state is None:
        ad, directory, previous, carried = None, where, None, None
        n = next_number(directory, worker)
        auto = {"skill_dir": str(SKILL_DIR),
                "result_file": str(where / f"{worker}-{n}.json"),
                "answer_file": str(where / f"{worker}-{n}-answer.md"),
                "symbol_lookup": "`grep -n`"}
    else:
        ad = where
        # Workers spill long output here: a path they can write out in full,
        # where TMPDIR would be a shell variable a permission check refuses.
        (ad / "tmp").mkdir(parents=True, exist_ok=True)
        directory = ad / "briefs"
        n = next_number(directory, worker)
        auto = auto_values(worker, n, state, ad, mode)
        # The parts of its instructions this spawn needs; `none` for the rest.
        auto.update(instructions.values(worker, mode, given, state, ad))
        if note is not None:
            # The replaced brief's issues still stand: the note goes after them.
            replaced = next((b for b in state.get("briefs") or []
                             if b["worker"] == worker and b["n"] == retry), {})
            carried = replaced.get("carried")
            previous = f"{carried}\n{note} {NO_RESULT_AFTER}" if carried else note
        else:
            carried = previous = saved_issues(state, worker, retry)
            if previous is None and blocked_last(state, worker, mode):
                carried = previous = BLOCKED_AGAIN if blocked_twice(state, worker, mode) \
                    else BLOCKED_ONCE
    needed = briefs.slots(worker, mode)
    values, missing = {}, []
    for slot in sorted(needed):
        kind = briefs.kind(worker, slot)
        if slot in given:
            values[slot] = given[slot]
        elif kind == "auto" and slot in auto:
            values[slot] = auto[slot]
        elif kind == "auto" and slot == "tree" and ad is not None:
            values[slot] = print_tree(auto["worktree"])
        elif kind == "auto" and slot == "cut" and ad is not None:
            values[slot] = cut_commit(auto["worktree"], auto["base"])
        elif kind == "auto" and slot in LAZY and ad is not None:
            values[slot] = LAZY[slot](ad)
        elif slot == "previous_issues" and previous:
            values[slot] = previous
        elif kind == "optional":
            values[slot] = "none"
        else:
            missing.append(slot)
    unknown = sorted(set(given) - needed)
    if missing:
        raise Fail(f"{worker} needs " + ", ".join(f"--set {m}=..." for m in missing),
                   FAILED, "REFUSED")
    if unknown:
        raise Fail(f"{worker} ({mode or 'no mode'}) uses no slot named "
                   f"{', '.join(unknown)}", FAILED, "REFUSED")
    directory.mkdir(parents=True, exist_ok=True)
    if ad is not None:
        for sub in ("returns", "lookups", "blocked", "deviations", "spec-problems",
                    overrides.FIX_DIR):
            (ad / sub).mkdir(exist_ok=True)
    path = directory / f"{worker}-{n}.md"
    path.write_text(briefs.render(worker, n, mode, values), encoding="utf-8")
    if state is not None:
        entry = {"worker": worker, "n": n, "mode": mode, "sets": given, "at": st.now(),
                 "retry": retry, "seq": st.seq(state)}
        if carried and briefs.max_turns(worker):
            # A capped re-spawn of this brief carries them on (`note`).
            entry["carried"] = carried
        watch_spec(state, ad, worker, retry, entry)
        if previous == BLOCKED_AGAIN:
            # The one send-back of a job blocked twice: a third blocked stops.
            entry["sent_back"] = True
        if retry is None and worker in CONTRACT_WORKERS:
            # How the contract differs from the sealed copy now: its result
            # is credited with what it moves from here (lib/contract.py).
            entry["contract_before"] = contract.digests(state, ad)
        if worker in tree_guard.GUARDED:
            entry["tree"] = tree_guard.snapshot(auto["worktree"], ad)
        if worker == "acceptance-tester" and retry is None:
            # It may change only its check files: compared at `record`.
            entry["tester_tree"] = tree_guard.snapshot(auto["worktree"], ad)
        if retry is None and (worker == "fixer" or (worker == "acceptance-tester"
                                                    and mode == "repair")):
            # The check files as they are: its tests commit takes only its change.
            entry["check_blobs"] = check_snapshot(state, ad)
        if worker == "fixer" and retry is None:
            # What it changes is listed, and put back if it ends without fixing.
            entry["fix_tree"] = tree_guard.snapshot(auto["worktree"], ad)
            entry["artifacts"] = overrides.save_artifacts(ad, n)
            entry["artifacts_n"] = n
            entry["settings"] = copy.deepcopy(state["settings"])  # never the fixer's
        state.setdefault("briefs", []).append(entry)
        # A gate asked before this spawn is timed anew when asked again
        # (metrics.json): the spawn's time is not the person's.
        state.pop("asked", None)
        for old in state["briefs"]:
            if retry is not None and old["worker"] == worker and old["n"] == retry:
                old["retried_as"] = n  # replaced: `next` never re-issues it
    return path, values


def watch_spec(state, ad, worker, retry, entry):
    """A worker that judges against PLAN.md is held to it as it was when it was
    briefed: keep PLAN.md's digest on its brief entry. A retry keeps the first
    brief's copies, so the base never moves."""
    if retry is not None:
        old = next((b for b in state.get("briefs", [])
                    if b["worker"] == worker and b["n"] == retry), {})
        for key in ("spec", "contract_before", "tester_tree", "check_blobs",
                    "fix_tree", "artifacts", "artifacts_n", "settings"):
            if key in old:
                entry[key] = old[key]
        return
    if worker in SPEC_JUDGES:
        entry["spec"] = digest(ad / "PLAN.md")


def digest(path):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def fresh_tree(state, issued):
    """A brief `next` sends out again (no result came back) is held to the tree
    and PLAN.md as they are now: what changed while no worker was out is not
    this spawn's. The brief file is re-dated first: its mtime is when this
    spawn started (`run gate`'s attempt count starts again from there), and
    `setup_running` measures setup against it, so it must be no later than
    the new snapshot."""
    try:
        os.utime(Path(state["artifact_dir"]) / "briefs"
                 / f"{issued['worker']}-{issued['n']}.md")
    except OSError:
        pass
    if issued.get("tree"):
        issued["tree"] = tree_guard.snapshot(state["worktree"], state["artifact_dir"])
    if issued.get("spec"):
        issued["spec"] = digest(Path(state["artifact_dir"]) / "PLAN.md")


def refresh_spec(state, ad):
    """After a fix at a stop changed PLAN.md: every brief not yet recorded is
    held to PLAN.md as it is now, not as it was before the fix."""
    done = {(e["worker"], e["n"]) for e in state.get("log") or []}
    for b in state.get("briefs") or []:
        if b.get("spec") and (b["worker"], b["n"]) not in done:
            b["spec"] = digest(Path(ad) / "PLAN.md")


# ---------------------------------------------------------------- record

class Refused(Exception):
    """The return can't be recorded: (token, message, issues)."""


def load_return(ad, worker, n):
    path = ad / "returns" / f"{worker}-{n}.json"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise Refused("MISSING", f"no {path}: the worker wrote no result file",
                      [f"{NO_RESULT} {path}"]) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise Refused("MALFORMED", f"{path} can't be read",
                      [f"{path} can't be read: {exc}"]) from None
    data, problems = read_return(text, worker, mode_of(ad, worker, n), path)
    if problems:
        raise Refused("MALFORMED", f"{path} " + ("holds no result" if data is None
                                                   else "is malformed"), problems)
    return data


def read_return(text, worker, mode, path):
    """(data, problems) of a result file's text for job worker's, briefed in
    `mode`: what `record` reads before it looks at any other file, and what
    `check-artifact` checks a returns/*.json file against."""
    data, problems = parse_return(text)
    if problems:
        return data, problems
    if data is None:
        return None, [(f"{path} holds no result: write the keys of your result block as "
                       "one JSON object")]
    return data, return_problems(worker, data, mode)


FENCE_RE = re.compile(r"^\s*(```|~~~)\s*([\w-]*)")
KEY_LINE_RE = re.compile(r"^\s*[-*]?\s*([A-Za-z_]+)\s*:\s*(.*?)\s*$")


def fenced_blocks(text):
    """[(info string, body)] of each fenced code block in `text`."""
    blocks, info, body, fence = [], None, [], None
    for line in text.splitlines():
        match = FENCE_RE.match(line)
        if fence is None and match:
            fence, info, body = match.group(1), match.group(2).lower(), []
        elif fence is not None and line.strip().startswith(fence):
            blocks.append((info, "\n".join(body)))
            fence = None
        elif fence is not None:
            body.append(line)
    return blocks


def key_lines(text):
    """({key: value}, problems) from `key: value` lines; a key given twice
    with different values is a problem (which is meant can't be told)."""
    data, problems = {}, []
    for line in text.splitlines():
        match = KEY_LINE_RE.match(line)
        if not match:
            continue
        key, value = match.group(1).lower(), match.group(2).strip()
        if key in data and data[key].lower() != value.lower():
            problems.append(f"`{key}` is given twice, as {data[key]!r} and {value!r}: "
                            "write it once")
        data.setdefault(key, value)
    return data, problems


def read_block(body):
    """(data or None, problems) of one candidate: a JSON object, or key lines
    with a `status`."""
    try:
        data = json.loads(body)
    except ValueError:
        data, problems = key_lines(body)
        return (data, problems) if "status" in data else (None, [])
    return (data, []) if isinstance(data, dict) else (None, [])


def parse_return(text):
    """A result file's keys, read leniently: one JSON object; else the
    fenced block it holds (an `auto-dev-result` block first, else the first
    fenced block that holds a JSON object or key lines with a `status`),
    read alone, so prose around it never counts; else the file's own `key:
    value` lines. Returns (data, problems): data None when nothing reads as a
    result; a problem for a key given twice with different values."""
    try:
        data = json.loads(text)
    except ValueError:
        pass
    else:
        return (data, []) if isinstance(data, dict) else (None, [])
    blocks = fenced_blocks(text)
    for _, body in sorted(blocks, key=lambda b: b[0] != "auto-dev-result"):
        data, problems = read_block(body)
        if data is not None:
            return data, problems
    return read_block(text)


def mode_of(ad, worker, n):
    """The mode job <worker>-<n> was briefed in (None when it has none, or the
    brief isn't in state.json)."""
    try:
        state = st.load(ad)
    except st.StateError:
        return None
    issued = next((b for b in state.get("briefs") or []
                   if b["worker"] == worker and b["n"] == n), {})
    return issued.get("mode")


NONE_WORDS = ("", "none", "null", "n/a", "-")


def says_none(text):
    """Whether a file's whole text is a none-word: `none`, `None.`, `- none`."""
    return str(text or "").strip().strip(" .`*_-").lower() in NONE_WORDS


def word(value):
    """A value's first word, without the markdown a model wraps it in: `BUILT`,
    **BUILT**, "BUILT (all met)" all read BUILT. "" for none."""
    match = re.search(r"[A-Za-z_][A-Za-z_-]*", "" if value is None else str(value))
    return match.group(0).strip("_-") if match else ""


def return_problems(worker, data, mode=None):
    """Read a return leniently, in place, and say what can't be read. The
    worker is the job's, whatever the file says; `status` and `next` are read
    by their first word in any case; a key of the worker's result block that
    is missing reads `none`. Refused only: a status that isn't ok, blocked or
    failed (whether the worker did its job can't be told), and a `next` the
    worker may not return (in its mode), since `next` acts on it. The
    planner's `reading` and `entry_points_changed` are decisions `next` acts
    on too: read by their first word, and refused when neither is one of its
    values."""
    if not isinstance(data, dict):
        return ["not a JSON object"]
    if not isinstance(worker, str) or not worker:
        return [f"worker is {worker!r}, not a worker's name"]
    data["worker"] = worker
    problems = []
    status = word(data.get("status")).lower()
    if status not in briefs.STATUSES:
        problems.append(f"status {data.get('status')!r} is not ok/blocked/failed")
    else:
        data["status"] = status
    allowed = briefs.MODE_RESULTS.get((worker, mode)) or briefs.RESULTS.get(worker, set())
    if "next" in data:
        raw = "" if data.get("next") is None else str(data.get("next"))
        # A none-word is read whole, before its first word: `n/a` is none.
        data["next"] = "none" if raw.strip(" `*_\"'").lower() in NONE_WORDS \
            else word(raw).upper()
    nxt = data.get("next")
    if status == "ok" or nxt not in (None, "none"):
        if nxt not in allowed:
            problems.append(f"next {nxt!r} is not one of {', '.join(sorted(allowed))}"
                            + (f" (in {mode} mode)" if (worker, mode) in briefs.MODE_RESULTS
                               else ""))
    if worker in briefs.RESULTS:
        for key in briefs.result_keys(worker):
            if key in PLANNER_VALUES:
                continue  # a decision: left out is not none (decision_issues)
            if data.get(key) is None or str(data.get(key)).strip() == "":
                data[key] = "none"
    if worker == "planner" and status == "ok":
        for key, values in PLANNER_VALUES.items():
            if data.get(key) is None or str(data.get(key)).strip() == "":
                data.pop(key, None)
                continue
            raw = str(data.get(key)).strip(" `*_").lower()
            value = "none" if raw in NONE_WORDS else word(raw).lower()
            if value not in values:
                problems.append(f"{key} is {data.get(key)!r}: write one of "
                                + ", ".join(sorted(values)))
            else:
                data[key] = value
    return problems


def run_autodev(*args):
    out = subprocess.run([sys.executable, str(SCRIPTS / "autodev.py"), *args],
                         capture_output=True, text=True, check=False)
    return out.returncode, out.stdout, out.stderr


def derive(worker, data, ad, state, n, notes=None):
    """Return why the result can't be recorded: a file it needs missing or
    invalid, or evidence that doesn't hold. What the files settle (the
    reviewer's verdict and counts, the planner's size and tier, the coder's
    BLOCKED, a lookup's decline, the reviewer's spec problems) is read from
    them and written into `data` in place, whatever the worker returned;
    `notes` gets a line for each value read differently."""
    notes = [] if notes is None else notes
    issued = next((b for b in state.get("briefs", [])
                   if b["worker"] == worker and b["n"] == n), {})
    issues = []
    if worker in SPEC_JUDGES and issued.get("spec") and \
            digest(ad / "PLAN.md") != issued["spec"]:
        # Whatever the status: only the user changes PLAN.md (a fix at a stop).
        issues.append("PLAN.md changed since your brief: never edit it. Put it back as "
                      "it was, and report a criterion you find wrong or missing in "
                      "your spec-problems file instead")
    if worker == "fixer" and data.get("status") != "ok" and data.get("next") == "FIXED":
        # A fix that stopped part way is no fix: what it changed is put back.
        data["next"] = "none"
        notes.append(f"its status is {data.get('status')}: read as no fix (next none), "
                     "not FIXED")
    # Whatever the status: a coder never leaves an approved condition with no
    # check, nor a condition it added with a gap (its contract changes are
    # shown, not refused), and a tester that wrote nothing it returns leaves
    # the tree as it found it.
    if worker == "coder":
        issues += contract_issues(state, ad, n, issued)
    if worker == "acceptance-tester" and (data.get("status") != "ok" or
                                          data.get("next") == "STANDS"):
        issues += tester_untouched_issues(state, ad, n)
    if data.get("status") != "ok":
        return issues
    issues += result_issues(worker, data, ad, state, n, notes)
    issues += artifact_issues(worker, data, ad, state, n)
    issues += spec_problem_issues(worker, data, ad, n, notes)
    return issues


def read_as(data, key, value, notes, where):
    """Set data[key] to `value`, what the worker's files say, noting it when
    the worker returned something else."""
    given = data.get(key)
    if key in data and str(given).strip().lower() != str(value).lower():
        notes.append(f"{key} read as {value} from {where} (returned {given})")
    data[key] = value


def contract_issues(state, ad, n, issued):
    """The contract's changes are never refused here: the gates and the
    reviewer judge them (lib/contract.py). What `record` refuses is substance:
    an approved condition the coder's change left with no check, and a
    condition it added whose checks leave a gap in MANIFEST.md (a condition
    with no check can't be verified)."""
    approved = contract.sealed_conditions(state)
    if approved is None:
        return []
    from .cmd_checks import manifest_gaps
    try:
        gaps = manifest_gaps(ad, state["worktree"])
        plan = {c["id"] for c in art.spec_conditions(ad / "PLAN.md")}
    except art.ArtifactError as exc:
        return [f"PLAN.md or MANIFEST.md can't be read: {exc}"]
    issues = []
    for cid, whys in sorted(gaps.items()):
        for why in whys:
            if cid in plan and cid not in approved:
                issues.append(f"acceptance/MANIFEST.md: condition {cid} you added: {why}")
            elif why == LEFT_WITHOUT:
                issues.append(f"acceptance/MANIFEST.md: condition {cid}, which the user "
                              f"approved, has {why}: never take away its last check")
    return issues


# The check-manifest gap that means an approved condition lost its last check.
LEFT_WITHOUT = "no check and no Not automatable row"


def spec_problem_items(path):
    """[(condition id, or `missing`, why)] of a spec-problems file."""
    return [(cid, why) for cid, why, _ in spec_problem_entries(path)]


def spec_problem_entries(path):
    """[(condition id, or `missing`, why, whether it is marked blocking)] of a
    spec-problems file."""
    return spec_problem_parse(path)[0]


def spec_problem_parse(path):
    """(the entries, as spec_problem_entries gives them; the lines that start
    `- condition` or `- missing` but read as no item, each with why)."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return [], []
    items, bad = [], []
    for line in text.splitlines():
        match = SPEC_LINE_RE.match(line)
        if not match:
            continue
        kind, rest = match.group(1).lower(), match.group(2)
        cid = "missing"
        if kind == "condition":
            found = SPEC_ID_RE.match(rest)
            if not found:
                bad.append(f"{line.strip()!r}: name the condition's id "
                           "(`- condition <id>: <why>`)")
                continue
            cid, rest = art.condition_id(found.group(1)), found.group(2)
        head, colon, why = rest.partition(":")
        if not colon:
            bad.append(f"{line.strip()!r}: put a colon before the why "
                       "(`- condition <id>: <why>`)")
            continue
        paren = SPEC_PAREN_RE.match(why)
        if paren and BLOCKING_RE.search(paren.group(1)):  # `: (blocking) why`
            head, why = head + f" ({paren.group(1)})", paren.group(2)
        bare = re.sub(r"[(\[][^)\]]*[)\]]", " ", head)
        bare = re.sub(r"\bnon[-\s]?blocking\b|\bblocking\b|[*_`—–,;\-\s]", "", bare,
                      flags=re.IGNORECASE)
        if bare:
            bad.append(f"{line.strip()!r}: write `- condition <id>: <why>`, `- condition "
                       "<id> (blocking, contradicts <other id>): <why>` or `- missing: "
                       "<why>`")
            continue
        blocking = bool(BLOCKING_RE.search(head)) and not NON_BLOCKING_RE.search(head)
        if blocking and cid == "missing":
            bad.append(f"{line.strip()!r}: a missing criterion never blocks: write "
                       "`- missing: <why>`")
            continue
        items.append((cid, why.strip(" *_"), blocking))
    return items, bad


def spec_problem_lines(path, spec):
    """Problems with a spec-problems file: no item, an item with no why, or a
    condition the run's PLAN.md does not have."""
    entries, bad = spec_problem_parse(path)
    items = [(cid, why) for cid, why, _ in entries]
    if bad:
        return [f"a line that can't be read: {why}" for why in bad]
    if not items:
        try:
            if says_none(Path(path).read_text(encoding="utf-8")):
                return []  # it says none: no spec problem
        except (OSError, UnicodeDecodeError):
            pass
        return ["no `- condition <id>: <why>` or `- missing: <why>` line"]
    try:
        ids = {c["id"] for c in art.spec_conditions(spec)} if spec else None
    except art.ArtifactError:
        ids = None
    out = []
    for cid, why in items:
        if not why:
            out.append(f"{cid}: say what is wrong and what shows it")
        elif ids is not None and cid != "missing" and cid not in ids:
            out.append(f"condition {cid} is not in PLAN.md (an added criterion is "
                       "`- missing: <why>`)")
    return out


def spec_problem_issues(worker, data, ad, n, notes):
    """The spec problems a judge found: spec-problems/<worker>-<n>.md, counted
    into `data`'s `spec_problems` from the file (no file, or an empty one, is
    none). The file must hold only items with a why, on conditions PLAN.md
    has. A worker that never reports one has none."""
    if worker not in SPEC_JUDGES:
        data.pop("spec_problems", None)
        return []
    path = ad / "spec-problems" / f"{worker}-{n}.md"
    try:
        written = path.read_text(encoding="utf-8").strip() if path.exists() else ""
    except (OSError, UnicodeDecodeError) as exc:
        return [f"{path} can't be read: {exc}"]
    if not written or says_none(written):
        read_as(data, "spec_problems", "0", notes,
                f"{path.name}, which " + ("says none" if written else "isn't there"))
        return []
    problems = [f"{path.name}: {p}" for p in spec_problem_lines(path, ad / "PLAN.md")]
    if problems:
        return problems
    read_as(data, "spec_problems", str(len(spec_problem_items(path))), notes, path.name)
    return []


def deviation_lines(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    return [ln for ln in text.splitlines() if DEVIATION_RE.match(ln)]


def written_files(worker, data, ad, state, n):
    """[(path, required)]: the files this result says the worker wrote that no
    other check reads (required-changes files are checked by coder_bound)."""
    nxt = data.get("next")
    files = []
    if worker == "coder" and nxt == "BUILT":
        files.append((ad / "SPEC_EVAL.md", True))
    elif worker == "reviewer":
        files += [(ad / "CODE_REVIEW.md", True), (ad / "SECURITY_REVIEW.md", True)]
    return files


def artifact_issues(worker, data, ad, state, n):
    """Each file the worker wrote must follow its template."""
    issues = []
    for path, required in written_files(worker, data, ad, state, n):
        if not path.exists():
            if required:
                issues.append(f"{path} does not exist")
            continue
        issues += [f"{path.name}: {p}" for p in check_file(path)]
    return issues


def result_issues(worker, data, ad, state, n, notes):
    nxt = data.get("next")
    issues = []
    if worker == "planner":
        if nxt in ("FITS", "OVERSIZED", "REVISED", "PLAN_REVISED", "UPDATE_OLD_TEST"):
            problems = check_file(ad / "PLAN.md")
            issues += [f"PLAN.md: {p}" for p in problems]
            if not problems:
                issues += plan_result_issues(data, ad / "PLAN.md", nxt, notes)
        else:
            data.pop("risk", None)  # SPEC_IMPOSSIBLE: no plan to read a tier from
        issues += decision_issues(data, ad, state, n)
    elif worker == "acceptance-tester" and nxt in ("WRITTEN", "REPAIRED"):
        # Gaps are not a disagreement: `next` re-spawns the tester for them.
        art.manifest(ad / "acceptance" / "MANIFEST.md")
        issues += ambiguous_issues(state, ad, n, data, notes)
        issues += tester_issues(state, ad)
        issues += tester_tree_issues(state, ad, nxt, n)
    elif worker == "coder":
        listed = ad / "blocked" / f"coder-{n}.md"
        steps = [ln for ln in deviation_lines(listed) if STEP_LINE_RE.match(ln)]
        if nxt == "BUILT" and steps:
            # A step under BLOCKED is BLOCKED, as the coder's result rule says.
            read_as(data, "next", "BLOCKED", notes, f"{listed.name}, which lists "
                    f"{len(steps)} step(s)")
            nxt = "BLOCKED"
        if nxt == "BLOCKED" and not steps:
            issues.append(f"next is BLOCKED but {listed} "
                          + ("lists no `- step <n>:` line" if listed.exists()
                             else "does not exist")
                          + ": write each step you stopped there, one `- step <n>: …` "
                          "line each")
        if nxt == "BUILT" and (ad / "SPEC_EVAL.md").is_file():
            issues += evidence_issues(state, ad) + evidence_age_issues(state, ad, n)
        if nxt == "UNCHANGED":
            issues += unchanged_issues(state, ad, n)
    elif worker == "reviewer":
        issues += derive_reviewer(data, ad, state, notes)
    elif worker == "lookup":
        issues += lookup_issues(data, ad / "lookups" / f"{n}.md", notes)
    elif worker == "fixer":
        issues += fixer_issues(nxt, ad, state, n)
    return issues


def plan_result_issues(data, plan, nxt, notes):
    """What PLAN.md settles, read into the result: its size check (FITS or
    OVERSIZED, the write mode's `next`) and its tier (`risk`: PLAN.md's
    `Risk:` line, high when it has Security/Compliance criteria). Refused: a
    size check that says neither in write mode, and a revision whose size
    check says OVERSIZED (a revision keeps the plan FITS)."""
    text = art.read(plan)
    issues = []
    said = plan_size(text)
    if nxt in ("FITS", "OVERSIZED"):
        if said not in ("FITS", "OVERSIZED"):
            issues.append(f"PLAN.md's size check starts with {said or 'nothing'}: start "
                          "it with FITS or OVERSIZED")
        else:
            read_as(data, "next", said, notes, "PLAN.md's size check")
    elif said == "OVERSIZED":
        issues.append("a revision keeps the plan FITS: its size check says OVERSIZED. Set "
                      "it back to FITS and put the size concern in Assumptions")
    tier = art.risk(text)
    if tier != "high" and any(art.is_security(c["id"]) for c in art.spec_conditions(plan)):
        tier = "high"  # security criteria make a run high risk, whatever the line says
        notes.append("PLAN.md has Security/Compliance criteria: its tier is high")
    read_as(data, "risk", tier, notes, "PLAN.md's `Risk:` line")
    return issues


def decision_issues(data, ad, state, n):
    """The planner's decisions `next` acts on, which never default to none:
    `reading` (tester or other) when its brief carries an ambiguous condition,
    and `entry_points_changed` (yes or no) on a revision or a blocked step's
    decision once acceptance checks exist. Left out, it reads `none`."""
    issued = next((b for b in state.get("briefs") or []
                   if b["worker"] == "planner" and b["n"] == n), {})
    sets = issued.get("sets") or {}
    issues = []
    ambiguous = str(sets.get("ambiguous") or "none").strip().lower() not in NONE_WORDS
    if ambiguous and data.get("reading", "none") == "none":
        issues.append("reading is " + repr(data.get("reading")) + ": your brief names an "
                      "ambiguous condition, so write `tester` (its checks test the reading "
                      "PLAN.md now says) or `other`")
    revising = data.get("next") in ("REVISED", "PLAN_REVISED", "UPDATE_OLD_TEST")
    if revising and (ad / "acceptance" / "MANIFEST.md").is_file() and \
            data.get("entry_points_changed", "none") == "none":
        issues.append("entry_points_changed is " + repr(data.get("entry_points_changed"))
                      + ": acceptance checks exist, so write `yes` when your revision "
                      "changes an entry point a check calls, else `no`")
    for key in PLANNER_VALUES:
        data.setdefault(key, "none")
    return issues


def raise_risk(state, why):
    """Turn high risk and the post-plan gate on; never off. Notes why when it
    changes anything."""
    settings = state.setdefault("settings", {})
    if state.get("high_risk") and settings.get("post_plan_gate"):
        return
    state["high_risk"] = True
    settings["post_plan_gate"] = True
    st.add_note(state, f"high risk, post-plan gate on: {why}")


def settings_changed(state, issued):
    """Whether the fixer of brief `issued` changed the run's settings in
    state.json since its brief, while its fix is still open (a new answer
    at the stop may change them once the fix is dropped)."""
    before = issued.get("settings")
    first = issued.get("artifacts_n", issued.get("n"))  # a retry keeps the first's
    if before is None or not any(o.get("status") == "open" and
                                 (o.get("job") or [None, None])[1] == first
                                 for o in overrides.fixes(state)):
        return False
    return state.get("settings") != before


FIX_SECTIONS = {"FIXED": "Changed", "NEEDS_CONSENT": "Proposal", "CANNOT_FIX": "Why not"}


def fixer_issues(nxt, ad, state, n):
    """A fixer's report must be there, with HEAD where its brief found it: for
    NEEDS_CONSENT its proposal, for CANNOT_FIX why. For FIXED, its list of
    changes beyond the instruction (beyond_issues), and what an amended
    MANIFEST.md left (amended_issues). The paths it changed are read from the
    tree (an acceptance check file it edited is committed as a new tests
    commit by `next`), never from its Changed section, except a file the
    running app left, which it keeps only by naming it under Changed
    (lib/appeared.py; stop 14). Whatever a fixer changed without fixing is
    put back by `next`."""
    report = ad / overrides.FIX_DIR / f"fixer-{n}.md"
    if not report.is_file():
        return [f"{report} does not exist: write your report there"]
    text = report.read_text(encoding="utf-8")
    section = FIX_SECTIONS.get(nxt)
    body = (art.find_section(text, section) or "").strip() if section else ""
    issued = next((b for b in state.get("briefs", [])
                   if b["worker"] == "fixer" and b["n"] == n), {})
    wt = state["worktree"]
    if issued.get("fix_tree"):
        head = tree_guard.git(wt, "rev-parse", "HEAD").decode().strip()
        if head != issued["fix_tree"]["head"]:
            return [(f"HEAD moved from {issued['fix_tree']['head'][:12]} to {head[:12]}: "
                     "you never commit, reset or check out. Put HEAD back with "
                     f"`git -C {wt} reset --soft {issued['fix_tree']['head']}`, keeping "
                     "your changes in the working tree")]
    if section and nxt != "FIXED" and body.lower() in ("", "none"):
        return [f"{report.name} has no `## {section}` section saying "
                + ("what else the fix needs" if nxt == "NEEDS_CONSENT" else "why not")]
    if nxt != "FIXED":
        return []
    # The paths it changed come from the tree, never from the report: one its
    # Changed section leaves out is still kept, shown and judged as changed.
    scratch = tree_guard.scratch(wt, ad) or ".auto-dev"
    changed = []
    if issued.get("fix_tree"):
        changed += tree_guard.changed(issued["fix_tree"], tree_guard.snapshot(wt, ad))
    if issued.get("artifacts") is not None:
        changed += [f"{scratch}/{p}"
                    for p in overrides.changed_artifacts(ad, issued["artifacts"])]
    if settings_changed(state, issued):
        changed.append(f"{scratch}/state.json")
    issues = beyond_issues(state, ad, text, report.name, changed, scratch)
    issues += amended_issues(state, ad, issued)
    issues += tester_issues(state, ad)
    return issues


def beyond_issues(state, ad, text, name, changed, scratch):
    """The report's Beyond the instruction section: readable (a missing or
    malformed one is refused, never read as nothing), naming only paths the
    fixer changed, and none that needs the user's consent (PLAN.md, an
    acceptance check, CI, a dependency lock file: overrides.needs_consent)."""
    try:
        items = overrides.beyond(text)
    except overrides.ReportError as exc:
        return [f"{name}: {exc}"]
    if not items:
        return []
    try:
        checks = check_paths(state, ad)
    except art.ArtifactError as exc:
        return [f"can't tell which files are acceptance checks: {exc}"]
    issues = []
    for item in items:
        path = item["path"]
        if path not in changed:
            issues.append(f"your report lists `{path}` under `## {overrides.BEYOND}`, but "
                          "you did not change it: list there only paths you changed")
            continue
        why = overrides.needs_consent(path, scratch, checks)
        if why:
            issues.append(
                f"you changed `{path}` beyond the instruction, but {why}: a change to "
                "PLAN.md, an acceptance check, a dependency or CI needs the user's consent. "
                "Unless the instruction asks for it (then it belongs under Changed only), "
                "put it back and return NEEDS_CONSENT, proposing it")
    return issues


def check_paths(state, ad):
    """The acceptance check files: those MANIFEST.md's rows name, and those the
    contract sealed."""
    paths = set((state.get("contract") or {}).get("files") or {})
    manifest = Path(ad) / "acceptance" / "MANIFEST.md"
    if manifest.is_file():
        paths |= set(test_names(art.manifest(manifest)[0]))
    return paths


def fixer_changed(ad, n):
    """The paths fixer-<n>'s report names in its Changed section."""
    try:
        text = (ad / overrides.FIX_DIR / f"fixer-{n}.md").read_text(encoding="utf-8")
    except OSError:
        return set()
    return set(re.findall(r"`([^`]+)`", art.find_section(text, "Changed") or ""))


def amended_issues(state, ad, issued):
    """After `amend-checks`: each test the fixer dropped is gone from its
    file, and no condition that had a check before the fix is left with none
    and no Not automatable row while PLAN.md still has it."""
    issues = []
    fix = next((o for o in overrides.fixes(state) if o.get("status") == "open"), {})
    before = overrides.backup_dir(ad, issued.get("artifacts_n", issued["n"])) / \
        "acceptance" / "MANIFEST.md"
    if not fix.get("dropped"):
        return issues
    try:
        rows, na_rows = art.manifest(ad / "acceptance" / "MANIFEST.md")
        ids = {c["id"] for c in art.spec_conditions(ad / "PLAN.md")}
        had = {row_id(r["#"]) for r in art.manifest(before)[0]} if before.is_file() else set()
    except art.ArtifactError as exc:
        return [str(exc)]
    names = test_names(rows)
    wt = Path(state["worktree"])
    for rel, name in fix["dropped"]:
        if name in names.get(rel, []):
            continue  # a row names it again: kept, moved or re-added
        others = test_keys(names.get(rel, []))
        keys = [k for k in test_keys([name]) if not any(k in other for other in others)]
        try:
            text = (wt / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        if any(names_test(text, k) for k in keys):
            issues.append(f'you dropped "{name}" from MANIFEST.md but {rel} still holds '
                          "its test: take it out of the file")
    covered = {row_id(r["#"]) for r in rows} | {row_id(r.get("#", "")) for r in na_rows}
    for cid in sorted((had & ids) - covered):
        issues.append(f"condition {cid} has no check left and no Not automatable row: "
                      "remove it from PLAN.md if the instruction says so, add a row with "
                      "`amend-checks --not-automatable`, or return NEEDS_CONSENT")
    return issues


def row_id(cell):
    """A MANIFEST.md row's condition id: `P3 (Edge)` is P3's."""
    return art.condition_id((cell.strip().split() or [""])[0].split("(")[0])


def names_test(text, key):
    """Whether source text names a test `key`: as a quoted string, or, for a
    name shaped like a function name (`testAdds`, `test_adds`), as a whole
    word. A plain lowercase word is only found quoted: as a word it would
    match inside another test's name."""
    if any(f"{q}{key}{q}" in text for q in ('"', "'", "`")):
        return True
    function = re.fullmatch(r"\w+", key) and re.search(r"[A-Z_0-9]", key)
    return bool(function) and re.search(rf"(?<!\w){re.escape(key)}(?!\w)", text) is not None


# A decline's line, under any markdown a model wraps it in: `OUT_OF_SCOPE:`,
# `**OUT_OF_SCOPE**:`, `> OUT_OF_SCOPE:`. The colon keeps a symbol such as
# OUT_OF_SCOPE_ERROR in a real answer from reading as a decline.
DECLINE_RE = re.compile(r"[*_`#>\s]*OUT_OF_SCOPE[*_`]*\s*:")
ASK_INSTEAD_RE = re.compile(r"[*_`#>\-\s]*ask instead\b", re.IGNORECASE)
FILE_LINE_RE = re.compile(r"\S\.\w+:\d")


def lookup_issues(data, answer, notes):
    """A lookup's answer file: an answer, or a decline (its first line
    `OUT_OF_SCOPE: <why>`). Its `next` is read from the file: one that starts
    with the decline is OUT_OF_SCOPE. Refused: no answer at all; an
    OUT_OF_SCOPE whose file doesn't start with the decline; and a decline
    with more than its `OUT_OF_SCOPE:` line (and an `ask instead:` line) or
    citing a `file:line`, since the orchestrator acts on what a lookup says
    without checking it, and a verdict must not reach it in a decline.
    Blank lines and code fences don't count."""
    nxt = data.get("next")
    text = answer.read_text(encoding="utf-8").strip() if answer.is_file() else ""
    lines = [line for line in text.splitlines()
             if line.strip() and not line.strip().startswith("```")]
    if not lines:
        return [f"next is {nxt} but {answer} holds no answer"
                + ("" if nxt == "ANSWERED" else ": it holds no `OUT_OF_SCOPE: <why>` line")]
    if DECLINE_RE.match(lines[0]) is None:
        if nxt == "OUT_OF_SCOPE":
            return [(f"next is OUT_OF_SCOPE but {answer} holds no `OUT_OF_SCOPE: <why>` "
                     "line first: start it with that line, or return ANSWERED")]
        return []
    read_as(data, "next", "OUT_OF_SCOPE", notes, f"{answer.name}, which declines")
    if [line for line in lines[1:] if not ASK_INSTEAD_RE.match(line)]:
        return [(f"{answer} declines, but holds more than the `OUT_OF_SCOPE:` line: "
                 "decline a verdict question in one line, with no part of an answer")]
    if FILE_LINE_RE.search(lines[0]):
        return [(f"{answer}'s decline cites a `file:line`: decline a verdict question "
                 "without reading the code, and give no part of an answer")]
    return []


def coder_bound(path, ad, what):
    """Problems with a required-changes file the coder gets unedited."""
    if not path.exists():
        return [f"{what}: {path} does not exist"]
    text = art.read(path)
    return [f"{what}: {p}" for p in check_corrections(text)]


def evidence_issues(state, ad):
    """The coder's SPEC_EVAL.md against the run: a row for every condition
    PLAN.md has, each verdict one of VERDICTS, and its Tree line the code as it
    is now, so the evidence is for the code the coder returned (check_file
    reads the rest: the levels, the running-system rows, the Tree line's
    presence)."""
    from .cmd_checks import eval_decision
    issues = []
    try:
        eval_decision(ad)
    except art.ArtifactError as exc:
        issues.append(f"SPEC_EVAL.md: {exc}")
    found = re.search(r"([0-9a-f]{64}|[0-9a-f]{40})",
                      art.header_line(art.read(ad / "SPEC_EVAL.md"), "Tree:") or "")
    now = print_tree(state["worktree"])
    if not found:
        issues.append("SPEC_EVAL.md's Tree line holds no tree hash: verify the code as "
                      "it is (your verification starts again at `verify prep` after "
                      "any edit) and write the hash `verify tree` prints")
    elif found.group(1) != now:
        issues.append(f"SPEC_EVAL.md's Tree line is {found.group(1)}, but the code is "
                      f"{now} now: the evidence is for other code. Verify the code as it "
                      "is (from `verify prep`, since every check must run after your "
                      "last edit) and write SPEC_EVAL.md again")
    return issues


def briefed_at(state, ad, worker, n):
    """When job <worker>-<n> was first briefed (the first brief of a refused
    job's retries, whose files a retry may start from), as its brief file's
    mtime in ns; None with no brief file (a job recorded by hand)."""
    briefs_ = {b["n"]: b for b in state.get("briefs") or [] if b.get("worker") == worker}
    first, seen = n, set()
    while briefs_.get(first, {}).get("retry") is not None and first not in seen:
        seen.add(first)
        first = briefs_[first]["retry"]
    try:
        return (ad / "briefs" / f"{worker}-{first}.md").stat().st_mtime_ns
    except OSError:
        return None


AMBIGUOUS_ID_RE = questions.READING_RE


def ambiguous_issues(state, ad, n, data, notes):
    """The tester's ambiguous conditions are acceptance/AMBIGUOUS.md's when it
    wrote that file in this job (one line per condition, starting with its
    id), whatever it returned; refused when such a file can't be read or
    names no condition. One it returned with no file, or with an earlier
    job's file that has no line for it, is refused; an earlier job's file
    settles nothing it didn't return."""
    path = ad / "acceptance" / "AMBIGUOUS.md"
    returned = str(data.get("ambiguous", "none")).strip().lower() not in NONE_WORDS
    briefed = briefed_at(state, ad, "acceptance-tester", n)
    try:
        fresh = path.is_file() and (briefed is None or path.stat().st_mtime_ns >= briefed)
    except OSError:
        fresh = False
    if not fresh and not returned:
        return []  # an earlier job's file settles nothing for this one
    if not path.is_file():
        return [(f"ambiguous is {data.get('ambiguous')} but {path} does not exist: write "
                "both readings of each condition there")]
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"{path} can't be read: {exc}"]
    ids = []
    for line in text.splitlines():
        match = AMBIGUOUS_ID_RE.match(line)
        if match and art.condition_id(match.group(1)) not in ids:
            ids.append(art.condition_id(match.group(1)))
    if not fresh:
        # An earlier job's file: it holds the readings of each condition this
        # job returns, or this job didn't write them.
        named = [art.condition_id(x.strip()) for x in
                 str(data.get("ambiguous")).split(",") if x.strip()]
        lacking = [cid for cid in named if cid not in ids]
        if lacking:
            return [(f"ambiguous is {data.get('ambiguous')} but {path}, an earlier job's, "
                    f"has no readings for {', '.join(lacking)}: write both readings of "
                    "each condition there")]
        return []
    if not ids:
        return [(f"{path} names no condition: write one `<id>. <reading you tested> | "
                "<the other reading>` line per condition")]
    read_as(data, "ambiguous", ", ".join(ids), notes, path.name)
    return []


def evidence_age_issues(state, ad, n):
    """The coder verified in this job: `verify prep` noted the tree it checked
    (evidence/tree-start.txt) after the job's brief (the first brief of a
    refused job's retries, whose files the retry may start from), that tree is
    SPEC_EVAL.md's, and the report was written after the brief too. Otherwise
    the report is an earlier job's, or verified other code."""
    briefed = briefed_at(state, ad, "coder", n)
    if briefed is None:
        return []  # no brief file (a job recorded by hand): nothing to compare
    report, start = ad / "SPEC_EVAL.md", ad / "evidence" / "tree-start.txt"
    issues = []
    if report.stat().st_mtime_ns < briefed:
        issues.append("SPEC_EVAL.md is older than this job's brief: it is an earlier job's "
                      "report. Verify the code as it is (from `verify prep`) and write it "
                      "again")
    try:
        prepped = start.read_text(encoding="utf-8").strip()
        fresh = start.stat().st_mtime_ns >= briefed
    except OSError:
        prepped, fresh = None, False
    found = re.search(r"([0-9a-f]{64}|[0-9a-f]{40})",
                      art.header_line(art.read(report), "Tree:") or "")
    if not fresh:
        issues.append("`verify prep` did not run in this job (evidence/tree-start.txt is "
                      "missing or older than your brief): verify the code from step 1")
    elif found and prepped != found.group(1):
        issues.append(f"SPEC_EVAL.md's Tree line is {found.group(1)}, but `verify prep` "
                      f"last checked {prepped}: run your verification from `verify prep` on "
                      "the code as it is, and write the hash `verify tree` prints")
    return issues


def derive_reviewer(data, ad, state, notes):
    """The reviewer: its verdict and counts, read from the CODE_REVIEW.md that
    `review-build` wrote for this pass (its `Latest pass:` line; a stale one
    means the reviewer ended before running it) and its SECURITY_REVIEW.md.
    MUST_FIX needs the required-changes file of each report with an open
    must-fix finding."""
    n = state.get("phase6", {}).get("review_pass") or 1
    folder = ad / "review" / f"pass-{n}"
    issues = []
    if not (folder / "JUDGMENT.md").exists():
        issues.append(f"no {folder / 'JUDGMENT.md'}: write your calls there and run "
                      "`autodev.py review-build`, which writes CODE_REVIEW.md")
    text = art.read(ad / "CODE_REVIEW.md")
    stamp = re.search(r"Latest pass:\s*(\d+)", text)
    if not stamp or int(stamp.group(1)) != n:
        issues.append("CODE_REVIEW.md is "
                      + (f"pass {stamp.group(1)}'s" if stamp else "not stamped with a pass")
                      + f", not this pass's ({n}): run `autodev.py review-build` on your "
                      "JUDGMENT.md, which writes it, before you return")
    open_rows = art.review_open(text)
    security = art.security_open(art.read(ad / "SECURITY_REVIEW.md"))
    read_as(data, "must_fix_open", str(open_rows), notes, "CODE_REVIEW.md")
    read_as(data, "must_fix", str(security), notes, "SECURITY_REVIEW.md")
    want = "MUST_FIX" if open_rows or security else "CLEAN"
    if data.get("next") == "MUST_FIX" and want == "CLEAN":
        # The worker's own verdict is the stricter one: never take the laxer.
        issues.append("next is MUST_FIX, but CODE_REVIEW.md and SECURITY_REVIEW.md hold no "
                      "open must-fix finding: write each must-fix finding into its report "
                      "(through JUDGMENT.md and `review-build` for the code review), or "
                      "return CLEAN")
    else:
        read_as(data, "next", want, notes, "CODE_REVIEW.md and SECURITY_REVIEW.md")
    if open_rows:
        issues += coder_bound(folder / "corrections.md", ad,
                              f"review/pass-{n}/corrections.md")
    if security:
        issues += coder_bound(ad / "review" / "security-corrections.md", ad,
                              "review/security-corrections.md")
    return issues


def unchanged_issues(state, ad, n):
    """The coder's UNCHANGED: only on a correction with no required-changes
    file that carries red CI (`failing` in its brief) or the PR's comments
    (`comments`); with its summary of the red checks for the user (red CI) or
    its replies (comments); and with the code as its last SPEC_EVAL.md
    verified it (it changed nothing, so that evidence stands)."""
    entry = next((b for b in state.get("briefs") or []
                  if b.get("worker") == "coder" and b.get("n") == n), {})
    sets = entry.get("sets") or {}

    def given(key):
        return str(sets.get(key) or "none").strip() not in ("", "none")
    if entry.get("mode") != "correction" or given("corrections_file") or \
            not (given("failing") or given("comments")):
        return [("next is UNCHANGED, but this job is not a correction for red CI or the "
                 "PR's comments alone: make the changes it asks for and return BUILT")]
    issues = []
    for key, path, what in (
            ("failing", ad / "ci" / f"coder-{n}.md",
             "one line per red check, what failed and why it needs a person"),
            ("comments", ad / "comments" / f"replies-coder-{n}.md",
             "a `## <comment id>` section answering each comment you changed nothing for")):
        if not given(key):
            continue
        try:
            written = path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            written = ""
        if not written:
            issues.append(f"next is UNCHANGED but {path} is missing or empty: write {what}")
    if (ad / "SPEC_EVAL.md").is_file():
        issues += evidence_issues(state, ad)
    return issues


def record(args):
    try:
        state = st.load(args.dir)
    except st.StateError as exc:
        raise Fail(str(exc), CANNOT_RUN, "ERROR") from None
    token, message, issues, data = record_job(state, args.worker, args.n)
    st.save(args.dir, state)
    if issues:
        fields = {"issue": issues}
        if data is not None:
            fields["returned"] = json.dumps(data)
        emit(args.json, token, f"{args.worker}-{args.n}: {message}; run `autodev.py "
             "next`: it re-spawns the worker with a brief whose previous_issues carries "
             "these issues. Don't guess",
             **fields)
        return FAILED
    emit(args.json, "RECORDED", f"{args.worker}-{args.n}", status=data.get("status"),
         next=data.get("next", ""))
    return 0


def record_job(state, worker, n):
    """Record job <worker>-<n>'s return into `state` (the caller saves it).
    Returns (token, message, issues, data): RECORDED with no issues, or the
    refusal (MISSING, MALFORMED, MISMATCH), whose issues are saved for the retry."""
    ad = Path(state["artifact_dir"])
    data = None
    try:
        moved = tree_issues(state, ad, worker, n)
        try:
            data = load_return(ad, worker, n)
        except Refused as exc:
            if moved:
                raise Refused(exc.args[0], exc.args[1], moved + exc.args[2]) from None
            raise
        notes = []
        try:
            issues = moved + derive(worker, data, ad, state, n, notes)
        except art.ArtifactError as exc:
            issues = moved + [str(exc)]
        if issues:
            raise Refused("MISMATCH", "a file the result needs is missing or invalid",
                          issues)
    except Refused as exc:
        token, message, issues = exc.args
        if job(worker, n) not in state.get("refused", {}):  # not the same return again
            state.setdefault("refusals", []).append(
                {"worker": worker, "n": n, "token": token, "seq": st.seq(state)})
        note_end(state, worker, n, "refused", token)
        state.setdefault("refused", {})[job(worker, n)] = issues
        st.add_note(state, f"{worker} #{n} refused ({token})")
        return token, message, issues, data
    for line in notes:
        st.add_note(state, f"{worker} #{n}: {line}")
    record_ok(state, ad, worker, n, data)
    note_end(state, worker, n, "accepted")
    return "RECORDED", f"{worker}-{n}", [], data


def note_end(state, worker, n, outcome, token=None):
    """Stamp brief <worker>-<n>'s entry with when its result was first
    recorded (`ended`: at, outcome `accepted` or `refused`, and a refusal's
    token), for metrics.json's seconds per spawn. The first time stands: a
    result recorded again keeps it, and only a refused one accepted later
    changes its outcome."""
    issued = next((b for b in state.get("briefs") or []
                   if b["worker"] == worker and b["n"] == n), None)
    if issued is None:
        return
    ended = issued.get("ended")
    if ended is None:
        issued["ended"] = {"at": st.now(), "outcome": outcome,
                           **({"token": token} if token else {})}
    elif outcome == "accepted" and ended.get("outcome") == "refused":
        ended["outcome"] = "accepted"
        ended.pop("token", None)


def tree_issues(state, ad, worker, n):
    """Whether job <worker>-<n>, which never changes the repo, changed it
    (tree_guard). Skipped when the change could be someone else's: the job was
    already recorded or replaced, left no result file yet, a worker that does
    change the repo was out while it ran, or the setup commands had not
    finished when it was briefed. A brief from before the check holds no
    snapshot."""
    issued = next((b for b in state.get("briefs", [])
                   if b["worker"] == worker and b["n"] == n), {})
    if not issued.get("tree") or issued.get("retried_as") is not None:
        return []
    if any(e["worker"] == worker and e["n"] == n for e in state.get("log") or []):
        return []
    if writer_out(state, issued) or setup_running(state, ad, issued):
        return []
    result = ad / "returns" / f"{worker}-{n}.json"
    if not result.is_file():
        return []  # it may still be running; `record` refuses it as MISSING
    return tree_guard.issues(worker, n, issued["tree"], state["worktree"], ad,
                             result.stat().st_mtime)


def writer_out(state, issued):
    """Whether a brief for a worker outside tree_guard.GUARDED was out at any
    time between `issued` and now: briefed since, or briefed before and not
    yet recorded or replaced when `issued` was."""
    seq = issued.get("seq", 0)
    briefs_ = state.get("briefs", [])
    by_job = {(b["worker"], b["n"]): b for b in briefs_}
    logged = {(e["worker"], e["n"]): e.get("seq", 0) for e in state.get("log") or []}
    for b in briefs_:
        if b["worker"] in tree_guard.GUARDED:
            continue
        if b.get("seq", 0) > seq:
            return True
        done = logged.get((b["worker"], b["n"]))
        if done is not None and done < seq:
            continue
        again = by_job.get((b["worker"], b.get("retried_as")))
        if again is not None and again.get("seq", 0) < seq:
            continue
        return True
    return False


def setup_running(state, ad, issued):
    """Whether init's setup commands were still running when `issued` was
    briefed: they write setup.json when they end.

    The brief file's mtime is when it was briefed (`fresh_tree` re-dates it
    when the brief goes out again): file time against file time, to the
    nanosecond, since the entry's `at` keeps whole seconds only and setup
    ending earlier in that second would read as still running. A tie counts
    as running. With no brief file, fall back to `at`: setup within its
    second may have ended after the brief, so only setup from an earlier
    second counts as ended. With `at` unreadable too, it counts as running."""
    if not (state.get("init") or {}).get("setup_pid"):
        return False
    done = ad / "setup.json"
    if not done.is_file():
        return True
    try:
        brief = ad / "briefs" / f"{issued['worker']}-{issued['n']}.md"
        return done.stat().st_mtime_ns >= brief.stat().st_mtime_ns
    except (KeyError, OSError):
        pass  # no brief file: the entry's whole-second time stands in
    try:
        briefed = datetime.fromisoformat(issued["at"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return True
    return done.stat().st_mtime >= briefed


def record_ok(state, ad, worker, n, data):
    """Log an accepted return, and what it settles in state."""
    state.get("refused", {}).pop(job(worker, n), None)
    ok = data.get("status") == "ok"
    if ok and worker == "planner" and data.get("next") in ("FITS", "OVERSIZED"):
        state["size"] = data["next"]
        if state.get("high_risk") is None:
            state["high_risk"] = False
        if data["next"] == "OVERSIZED":
            st.set_phase(state, 2, "stopped", "OVERSIZED")
            for number in (3, 4, 5, 6):
                st.set_phase(state, number, "n/a", "")
    # The tier only goes up: the planner proposes it (its own review of the
    # draft may raise it), and `next` re-checks it from the diff after the build.
    if ok and worker == "planner" and state.get("size") == "FITS" and \
            str(data.get("risk", "")).strip().lower() == "high":
        raise_risk(state, "the plan says the risk is high")
    issued = next((b for b in state.get("briefs", [])
                   if b["worker"] == worker and b["n"] == n), {})
    log = state.setdefault("log", [])
    entry = {"worker": worker, "n": n, "mode": issued.get("mode"),
             "sets": issued.get("sets", {}), "status": data.get("status"),
             "next": data.get("next", ""), "data": data, "seq": st.seq(state)}
    again = next((i for i, e in enumerate(log)
                  if e["worker"] == worker and e["n"] == n), None)
    if again is None:
        log.append(entry)
    else:  # recorded again: it keeps its place, so `next` reads the same order
        entry["seq"] = log[again].get("seq", entry["seq"])
        log[again] = entry
    st.add_note(state, f"{worker} #{n} returned {data.get('status')} "
                f"{data.get('next', '')}".rstrip())
    if ok and worker == "coder" and data.get("next") == "BUILT":
        # The contract its evidence was written against (cmd_next.verify_step).
        state["evidence_spec"] = digest(ad / "PLAN.md")
    if worker in CONTRACT_WORKERS:
        # Who moved which contract change, and why: shown beside it.
        contract.note_job(state, ad, worker, issued, data)
    if worker in ("coder", "fixer"):
        # A file the running app left that this worker took into its change
        # is part of the change from now on (lib/appeared.py).
        named = fixer_changed(ad, n) if worker == "fixer" else ()
        for rel in appeared.adopt(ad, state["worktree"], named):
            st.add_note(state, f"{worker} #{n} took {rel}, which the running app left, "
                        "into its change")


# ---------------------------------------------------------------- check-artifact

def check_file(path):
    """Problems with one artifact, by its name; [] when it follows its template."""
    path = Path(path)
    name, parent = path.name, path.parent.name
    try:
        text = art.read(path)
    except art.ArtifactError as exc:
        return [str(exc)]
    try:
        if parent == "spec-problems":
            return spec_problem_lines(path, run_spec(path))
        if parent == "deviations":
            if not deviation_lines(path):
                return ["no `- step <n>: <what you built instead, and why>` line"]
            return contract.problems(contract.parse(path), run_spec(path))
        if name == "PLAN.md":
            return check_plan(path, text)
        if name == "MANIFEST.md":
            rows, _ = art.manifest(path)
            return [f"row {r['#']}: Kind `{r['Kind']}` is not fail-to-pass/pass-to-pass"
                    for r in rows if r["Kind"].strip() not in ("fail-to-pass", "pass-to-pass")]
        if name == "SPEC_EVAL.md":
            ev = art.spec_eval(path)
            problems = [f"row {r['#']}: verdict `{r['Verdict']}` is not one of "
                        f"{', '.join(sorted(VERDICTS))}" for r in ev["rows"]
                        if r["Verdict"].strip().lower() not in VERDICTS]
            if not art.header_line(text, "Tree:"):
                problems.append("no `Tree:` line")
            changed = art.behavior_changes(art.find_section(text, art.BEHAVIOR_CHANGES))
            return problems + level_problems(path, ev["rows"]) + changed[1]
        if name == "CODE_REVIEW.md":
            return need_lines(text, ("**Overall confidence", "Latest pass:", "Tree:",
                                     "Must-fix:")) + need_sections(
                text, ("Must-fix", "Advisory", "Noise", "Passes")
            ) + open_count_problems(text, art.review_open(text))
        if name == "SECURITY_REVIEW.md":
            problems = need_lines(text, ("**Overall confidence", "Tree:", "Must-fix:")) + \
                need_sections(text, ("Findings", "Coverage"))
            if problems:
                return problems
            return security_row_problems(text) or \
                open_count_problems(text, art.security_open(text))
        if name.endswith("corrections.md"):
            return check_corrections(text)
        if parent == "returns" and name.endswith(".json"):
            # As `record` reads it: the worker and job from the file's name,
            # the mode from the run's brief.
            job_ = re.fullmatch(r"(.+)-(\d+)\.json", name)
            if not job_:
                return [f"{name} is not named <worker>-<n>.json"]
            worker, n = job_.group(1), int(job_.group(2))
            return read_return(text, worker, mode_of(path.parent.parent, worker, n),
                               path)[1]
    except art.ArtifactError as exc:
        return [str(exc)]
    except ValueError as exc:
        return [f"not valid JSON: {exc}"]
    return [f"no template is known for {name}"]


def security_row_problems(text):
    """SECURITY_REVIEW.md's Findings rows whose Verdict or Status, read
    leniently (art.cell_word), is none of its words: such a row can't be
    counted, so it is never read as no must-fix."""
    problems = []
    for row in art.security_rows(text):
        fid = row["ID"].strip()
        if art.cell_word(row["Verdict"]) not in art.SECURITY_VERDICTS:
            problems.append(f"row {fid}: Verdict `{row['Verdict'].strip()}` is not one of "
                            + ", ".join(art.SECURITY_VERDICTS))
        if not art.status_known(row["Status"]):
            problems.append(f"row {fid}: Status `{row['Status'].strip()}` is not open, "
                            "fixed (run <n>) or —")
    return problems


def open_count_problems(text, counted):
    """A review report's `Must-fix: <n> open` line against its table's open
    must-fix rows: when they disagree, which is meant can't be told."""
    said = art.header_open(text)
    if said is None:
        return ["the `Must-fix:` line gives no `<n> open` count"]
    if said != counted:
        return [(f"the `Must-fix:` line says {said} open, but the table has {counted} "
                "open must-fix row(s): make them agree")]
    return []


def run_state(path):
    """The state of the run that artifact `path` belongs to (its folder, or one
    of the two above it, holds state.json), or None when no run is found."""
    folder = Path(path).resolve().parent
    for home in (folder, folder.parent, folder.parent.parent):
        try:
            return st.load(home)
        except st.StateError:
            continue
    return None


def level_problems(path, rows):
    """What is wrong with SPEC_EVAL.md's Level column: the level each condition
    was verified at. A level is never taken as reached because nothing says
    otherwise: a cell must name one, and say `not verified against the running
    system` with the reason when it is `none`, or below the Verify by line of
    the PLAN.md beside the report (a `manual` Verify by asks for no level). A
    condition met at Strong needs the level Verify by asks, and never `none`;
    a level is no higher than the lowest check MANIFEST.md (beside the report,
    when there is one) lists for the condition. The one level above them all,
    `running system`, is taken only from `autodev.py app`'s transcript beside
    the report, and only when the run has a usable run recipe: an `app do`
    run for that condition, on the report's tree, whose command is the
    recipe's and whose output file is in its session's folder, in a session
    `app up` opened and that ended without the tree changing
    (app_run.observed); no other row may say the running system was
    verified. And when the run has a run
    recipe, a condition whose cell says it was not verified against the
    running system is never met at Strong."""
    if not rows:
        return []
    if "Level" not in rows[0]:
        return [("the verdict table has no `Level` column: the level each condition "
                 "was verified at")]
    levels = ", ".join(art.VERIFIED_LEVELS)
    wanted, lowest = {}, {}
    plan, manifest = run_spec(path), Path(path).parent / "acceptance" / "MANIFEST.md"
    try:
        if plan is not None:
            wanted = {c["id"]: art.asked_level(c["verify"])
                      for c in art.spec_conditions(plan)}
        if manifest.is_file():
            checks, _ = art.manifest(manifest)
            lowest = {cid: art.checks_level(checks, cid)[0]
                      for cid in {r["#"].strip() for r in checks}}
    except art.ArtifactError:
        pass  # the report's own format is all that can be checked
    problems = []
    ad = Path(path).parent
    tree = re.search(r"[0-9a-f]{40,64}", art.header_line(art.read(path), "Tree:"))
    try:
        from . import recipe
        rec, no_recipe = recipe.usable(st.load(ad), ad)
    except st.StateError as exc:
        rec, no_recipe = None, f"the run's state can't be read ({exc})"
    has_recipe = rec is not None
    for row in rows:
        cid, cell = row["#"].strip(), row["Level"].strip()
        if row["Verdict"].strip().lower() == "manual":
            continue  # nothing was observed: the row hands it to a person
        found = art.verified_level(cell)
        level, where = found["level"], f"row {cid}: Level"
        if level is None:
            problems.append(f"{where} `{cell}` does not start with one of {levels}")
            continue
        if found["not_verified"] and not found["reason"]:
            problems.append(f"{where} says `{art.NOT_RUNNING}` with no reason after it")
        running = level == art.RUNNING_LEVEL
        if running:
            from . import app_run
            if has_recipe:
                seen, why_not = app_run.observed(ad, cid, rec,
                                                 tree.group(0) if tree else None)
            else:  # nothing could have started an app
                seen, why_not = False, f"the run has no run recipe to run ({no_recipe})"
            if not seen:
                problems.append(
                    f"{where} `{level}` is written only for a condition `autodev.py app "
                    f"do` exercised against the running app, and {why_not} "
                    f"({app_run.path(ad, 'transcript')}): write the level its checks ran "
                    f"at, then ` — {art.NOT_RUNNING}: <reason>`")
            if found["not_verified"]:
                problems.append(f"{where} `{cell}` says both `{level}` and "
                                f"`{art.NOT_RUNNING}`: write one")
        elif found["claims_running"]:
            problems.append(f"{where} `{cell}` says the running system was verified: only "
                            f"a row whose Level is `{art.RUNNING_LEVEL}` may say so")
        want, have = wanted.get(cid), lowest.get(cid)
        below = bool(want) and art.level_rank(level) < art.level_rank(want)
        if not found["not_verified"] and (below or level == art.NO_LEVEL):
            why = f"is below the plan's Verify by ({want})" if below else \
                "means nothing was run"
            problems.append(f"{where} `{level}` {why}: write `{level} — "
                            f"{art.NOT_RUNNING}: <reason>`; missing proof is never a pass")
        # Only a met condition: an unmet one keeps the tier of the failing
        # check that shows it, whatever level that check runs at.
        if (below or level == art.NO_LEVEL) and \
                row["Verdict"].strip(" *_`").lower() == "met" and \
                row["Tier"].strip(" *_`").lower() == "strong":
            why = f"is below the plan's Verify by ({want})" if below else \
                "means nothing was run"
            problems.append(f"row {cid}: met at Tier Strong, but its Level `{level}` {why}")
        elif (has_recipe and found["not_verified"] and not running
              and row["Verdict"].strip(" *_`").lower() == "met"
              and row["Tier"].strip(" *_`").lower() == "strong"):
            problems.append(f"row {cid}: met at Tier Strong, but its Level says "
                            f"`{art.NOT_RUNNING}` and the profile has a run recipe: such a "
                            "condition is Adequate at most until `autodev.py app do` has "
                            "exercised it")
        if have and not running and art.level_rank(level) > art.level_rank(have):
            problems.append(f"{where} `{level}` is above its lowest acceptance check "
                            f"({have} in MANIFEST.md): the Level is the lowest level its "
                            "checks run at")
    return problems


def run_spec(path):
    """The run's PLAN.md for a file under .auto-dev/ (up to two levels down)."""
    for parent in list(Path(path).resolve().parents)[:3]:
        if (parent / "PLAN.md").is_file():
            return parent / "PLAN.md"
    return None


def plan_size(text):
    """The first word of PLAN.md's Size check, uppercased (FITS, OVERSIZED), or ""."""
    size = (art.find_section(text, "Size check") or "").split()
    return size[0].strip("*_`.,:;—-").upper() if size else ""


def plan_has_steps(text):
    """Whether PLAN.md has every step heading (an OVERSIZED plan may have none)."""
    heads = {ln.strip() for ln in text.splitlines() if ln.startswith("## ")}
    return all(h in heads for h in STEP_HEADINGS)


def check_plan(path, text):
    """PLAN.md: its headings, in any order (an OVERSIZED plan may stop at its
    size check), each condition's Verify by line and its own code, its
    `Risk:` and `Review effort:` lines."""
    heads = {ln.strip() for ln in text.splitlines() if ln.startswith("## ")}
    oversized = plan_size(text) == "OVERSIZED"
    want = list(PLAN_HEADINGS) + ([] if oversized else list(STEP_HEADINGS))
    missing = [h for h in want if h not in heads]
    problems = [f"no {', '.join(f'`{h}`' for h in missing)} heading"
                + ("s" if len(missing) > 1 else "")] if missing else []
    tier = art.risk(text)
    if tier not in art.RISKS:
        problems.append(f"`Risk:` must be {' or '.join(art.RISKS)} (found: {tier or 'nothing'})")
    effort = art.review_effort(text)
    if not oversized and effort not in art.REVIEW_EFFORTS:
        problems.append(f"`Review effort:` must be {' or '.join(art.REVIEW_EFFORTS)}"
                        f" (found: {effort or 'nothing'})")
    return problems + check_conditions(path)


def check_conditions(path):
    """Each condition has its own code and a Verify by line (how it is
    checked); an Example or Edge line left out reads as none."""
    problems = []
    conditions = art.spec_conditions(path)
    ids = [c["id"] for c in conditions]
    for cid in sorted({i for i in ids if ids.count(i) > 1}):
        problems.append(f"condition {cid} is numbered twice: give each condition its own "
                        "code (P1, P2, …; a criterion PS1, …)")
    for c in conditions:
        if not c["verify"]:
            problems.append(f"condition {c['id']} has no `Verify by:` line")
    return problems


def check_corrections(text):
    """A required-changes file: numbered entries, or `None.` (its `# Required
    changes` heading may be left out)."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if lines and lines[0].strip().lower() == "# required changes":
        lines = lines[1:]
    if not lines:
        return ["no numbered entry, and not `None.`"]
    body = "\n".join(lines).strip()
    if body == "None.":
        return []
    if not re.search(r"^\d+\.\s", body, re.MULTILINE):
        return ["no numbered entry, and not `None.`"]
    return []


def need_lines(text, prefixes):
    return [f"no `{p}` line" for p in prefixes if not art.header_line(text, p)]


def need_sections(text, names):
    found = art.sections(text)
    return [f"no `## {n}` section" for n in names
            if not any(h.startswith(n) for h in found)]


def check_artifact(args):
    if not Path(args.file).exists():
        raise Fail(f"{args.file} does not exist", CANNOT_RUN, "ERROR")
    problems = check_file(args.file)
    if problems:
        emit(args.json, "PROBLEMS", f"{args.file} does not follow its template",
             problem=problems)
        return FAILED
    emit(args.json, "OK", f"{args.file} follows its template")
    return 0
