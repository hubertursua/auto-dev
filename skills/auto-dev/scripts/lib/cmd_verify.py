"""autodev.py verify prep|tree — the coder's routine verification steps, as one
command each.

Usage:
    autodev.py verify prep --dir <artifact-dir>
                           [--wait <seconds>] [--tree-only] [--json]
    autodev.py verify tree --dir <artifact-dir> [--json]

The coder (agents/coder.md, _Verify your work_; before it returns a build or a
correction) runs `prep` first and `tree` once its runs are done. Both write
only under <artifact-dir>/ and to the worktree's index (intent-to-add, as the
coder's own diff would).

prep
    In order, stopping at the first that fails:
    0. An earlier pass's runs on the old code (evidence/old-code/) are
       deleted, and so is a copy of the old code a killed `run --old-code`
       left in the system's temporary folder.
    1. An earlier pass's mutation run still going (`mutants run`'s runner, or
       mutate.py) is waited for, up to --wait seconds (default 170, no longer
       than `mutants wait`; a run still alive then is STILL_RUNNING); then a
       backup or lock it left (evidence/mutants.json.backup, .lock) is put
       back with `mutate.py --restore`. The earlier pass's mutation-run.json,
       mutation-run-args.json and mutation-pass.json are deleted.
    2. The audit of the build's test changes (`check-tests.py --base <cut>
       --tests-commit <sha> …`, every tests commit in state.json, so a changed
       or removed line of the committed acceptance checks is a finding), saved
       to evidence/integrity.txt with its exit code on the first line. The
       checks are in the worktree already: nothing is installed.
    3. The code's tree hash (`check-fresh.py --print-tree`), saved to
       evidence/tree-start.txt.
    4. The change set: untracked files are marked intent-to-add, and `git diff
       <cut>` is saved to evidence/changes.diff. A file the running app left
       in the worktree (`app down`'s `appeared:`, recorded in
       <artifact-dir>/app-appeared.json) is neither: it is not part of the
       change, and `commit` refuses while it is there.
    5. The acceptance run: the profile's test check (the first `kind: test`
       check with a `files` form, else the first; `autodev.py run test`),
       scoped to the files that hold the checks when it has a `files` form,
       saved to evidence/acceptance.txt, and its exit code to
       evidence/prep.json (`acceptance_exit`, null when it was stopped); it
       gets what is left of 570
       seconds after the wait in 1, at least 60, and is stopped past that.
       A whole run that finished saves its time to tmp/run/timings.json, for
       `autodev.py run`'s default timeout.
    6. For each PLAN.md condition with acceptance checks, evidence/<id>.txt:
       Expected, Command and Result lines and the lines of the run's output
       that name the condition's checks (its last 30 lines when none does). A
       line that names several checks goes to the longest name it holds.
       The coder adds a group for each run of its own after it.
    Prints one token, then `key: value` lines:
      PREPARED: <what ran> — then `tree:`, `integrity:`, `changes:`,
                 `acceptance:`, a `warning:` line when the run finished and no
                 line of its output names any check MANIFEST.md lists,
                 `evidence:`, one `level:` line per condition with checks
                 (`<id>: <the lowest Level MANIFEST.md gives its checks>`,
                 then `, below Verify by <level>: <that check's Level cell>`
                 when PLAN.md asks for a higher one: what SPEC_EVAL.md's
                 Level column starts from), one `unnamed:` line per check
                 MANIFEST.md lists that no line of the run's output names,
      MUTATION_LEFT_CHANGES: `mutate.py --restore` could not put a file back
                 — its output follows
      STILL_RUNNING: an earlier mutation run is still alive after --wait
                 seconds; run prep again
      RUN_AGAIN: the acceptance run ran out of time that the wait for an
                 earlier mutation run took; run prep again
    --tree-only, for a verification of code whose other evidence stands (the
    mutation cap rose with the code unchanged): steps 1 to 4 only. The
    earlier acceptance run, its evidence/<id>.txt files and the runs on the
    old code are kept, and PREPARED says `acceptance: kept`. Refused (exit 2)
    when the code is not the tree SPEC_EVAL.md's Tree line names: changed
    code is verified from a whole prep.
tree
    Compares the tree hash now with evidence/tree-start.txt.
      TREE: <hash> — the code is as it was when prep ran: write this hash on
                 the Tree line
      TREE_CHANGED: <first> → <now> — the code changed during the pass: write
                 `Tree: changed during the run`; `changed:` lines name the files

Exit codes:
    0  PREPARED, or TREE
    1  TREE_CHANGED
    2  could not run (no state, no MANIFEST.md, git or a script failing) —
       `ERROR: …`, never a pass
    3  STILL_RUNNING or RUN_AGAIN
    4  MUTATION_LEFT_CHANGES
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import appeared, cmd_run, cmd_work, mutation_run, old_code
from . import artifacts as art
from . import state as st
from .output import CANNOT_RUN, FAILED, OK, Fail, emit

STILL_RUNNING, LEFT_CHANGES = 3, 4
SCRIPTS = Path(__file__).resolve().parent.parent
WAIT = mutation_run.WAIT  # no longer than `mutants wait`
POLL = 5
# The coder runs prep in one Bash call of at most 600 s: the acceptance run
# gets what the wait left of BUDGET, and never less than MIN_RUN.
BUDGET, MIN_RUN = 570, 60
TAIL = 30
PREP_FILES = ("integrity.txt", "tree-start.txt", "changes.diff", "acceptance.txt",
              "prep.json")
EXPECTED = "the tests written before the code to pass"


def add_arguments(parser):
    parser.add_argument("action", choices=("prep", "tree"))
    parser.add_argument("--dir", required=True, help="the run's .auto-dev/")
    parser.add_argument("--budget", type=int, default=BUDGET, help=argparse.SUPPRESS)
    parser.add_argument("--wait", type=int, default=WAIT,
                        help=f"prep: seconds to wait for a live mutation run (default {WAIT})")
    parser.add_argument("--tree-only", action="store_true",
                        help="prep: note the tree and the change set only, keeping the "
                             "earlier acceptance run's evidence (the code is unchanged)")


def main(args):
    return prep(args) if args.action == "prep" else tree(args)


def script(name, *args, cwd=None):
    done = subprocess.run([sys.executable, str(SCRIPTS / name), *map(str, args)],
                          capture_output=True, text=True, cwd=cwd, check=False)
    return done.returncode, done.stdout, done.stderr


def git(wt, *args, check=True):
    done = subprocess.run(["git", "-C", str(wt), *args], capture_output=True,
                          env={**os.environ, "GIT_LITERAL_PATHSPECS": "1"},
                          check=False)
    if check and done.returncode != 0:
        raise Fail(f"git {' '.join(args)} exited {done.returncode}: "
                   f"{done.stderr.decode('utf-8', 'replace').strip()}", CANNOT_RUN, "ERROR")
    return done.stdout


def restore(ad, wt, wait):
    """None when nothing is left over, else (token, exit code, message, lines)."""
    evidence = ad / "evidence"
    mutants = evidence / "mutants.json"
    backup, lock = Path(f"{mutants}.backup"), Path(f"{mutants}.lock")
    deadline = time.monotonic() + wait
    # An earlier pass's mutation runner (`mutants run`) may still be going.
    while mutation_run.runner_alive(ad):
        if time.monotonic() >= deadline:
            return ("STILL_RUNNING", STILL_RUNNING,
                    (f"an earlier mutation run is still alive after {wait}s; run "
                     "`verify prep` again"), [])
        time.sleep(POLL)
    for key in ("result", "args", "pass"):  # an earlier pass's, never this one's
        mutation_run.ev(ad, key).unlink(missing_ok=True)
    if not backup.exists() and not lock.exists():
        return None
    while True:
        code, out, err = script("mutate.py", wt, "--restore", "--mutants", mutants)
        if code == 0:
            return None
        if code == 4:
            return ("MUTATION_LEFT_CHANGES", LEFT_CHANGES,
                    "mutate.py --restore could not put a file back",
                    (out + err).strip().splitlines())
        if code != 9:
            raise Fail(f"mutate.py --restore exited {code}: {(err or out).strip()}",
                       CANNOT_RUN, "ERROR")
        if time.monotonic() >= deadline:
            return ("STILL_RUNNING", STILL_RUNNING,
                    (f"an earlier mutation run is still alive after {wait}s; run "
                     "`verify prep` again"), [])
        while lock.exists() and time.monotonic() < deadline:
            time.sleep(POLL)


def audit(ad, wt, cut, state):
    shas = [c["sha"] for c in state.get("tests_commits") or []]
    args = [a for sha in shas for a in ("--tests-commit", sha)]
    code, out, err = script("check-tests.py", wt, "--base", cut, *args)
    (ad / "evidence" / "integrity.txt").write_text(
        f"check-tests.py exit {code}\n{out}{err}", encoding="utf-8")
    return code


def change_set(ad, wt, cut):
    """Mark untracked files intent-to-add, save `git diff <cut>`; (lines, files).
    A file the running app left (lib/appeared.py) is not part of the change:
    it is never marked, and never in the diff."""
    left = {os.fsencode(p) for p in appeared.current(ad, wt, write=False)}
    untracked = [p for p in git(wt, "ls-files", "-z", "--others",
                                "--exclude-standard").split(b"\0") if p and p not in left]
    for i in range(0, len(untracked), 200):
        git(wt, "add", "-N", "--", *[os.fsdecode(p) for p in untracked[i:i + 200]])
    names = [n for n in git(wt, "diff", "--no-ext-diff", "--name-only", "-z", cut)
             .split(b"\0") if n]
    if left & set(names):  # marked by an earlier run: the diff names the rest only
        names = [n for n in names if n not in left]
        diff = git(wt, "diff", "--no-color", "--no-ext-diff", "--no-renames", cut, "--",
                   *[os.fsdecode(n) for n in names]) if names else b""
    else:
        diff = git(wt, "diff", "--no-color", "--no-ext-diff", cut)
    (ad / "evidence" / "changes.diff").write_bytes(diff)
    return diff.count(b"\n"), len(names)


def check_names(rows):
    """{condition id: [test name]} from MANIFEST.md's check rows."""
    names = {}
    for row in rows:
        cell = row["Check (path :: test name)"]
        name = cell.split("::", 1)[-1].strip().strip('"').strip("`").strip()
        names.setdefault(row["#"].strip(), []).append(name)
    return names


def line_owners(lines, names):
    """{line index: {(check name, condition id)}}: each output line goes to the
    checks whose name it holds, less a name that is only part of a longer one
    it holds, so `keeps the date` never takes the line of `keeps the date when
    edited`, while a line naming two unrelated checks goes to both."""
    pairs = [(name, cid) for cid, ns in names.items() for name in ns if name]
    owners = {}
    for i, line in enumerate(lines):
        found = [(name, cid) for name, cid in pairs if name in line]
        kept = {(n, c) for n, c in found
                if not any(n != m and n in m for m, _ in found)}
        if kept:
            owners[i] = kept
    return owners


def acceptance_run(ad, wt, state, budget):
    """Run the checks; (command, exit code or None on a timeout, seconds,
    output lines, scoped)."""
    gate = state["settings"].get("gate", [])
    n, check = cmd_run.pick(gate, "test", None)
    files = cmd_work.check_files(ad)
    scoped = cmd_run.PLACEHOLDER in str(check.get("files") or "")
    command = cmd_run.command_for(n, check, wt, files if scoped and files else None)
    path = ad / "evidence" / "acceptance.txt"
    code, seconds = cmd_run.execute(command, wt, path, budget)
    if code is not None and not (scoped and files):  # a whole run that finished
        cmd_run.save_timing(ad, command, seconds, "verify prep")
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return command, code, seconds, lines, scoped


def ran(code, budget):
    if code is None:
        return f"ran past {budget}s and was stopped"
    return "passed" if code == 0 else f"exited {code}"


def write_evidence(ad, conditions, names, command, code, lines, owners, budget):
    """evidence/<id>.txt for each condition with acceptance checks; the ids."""
    written = []
    for cond in conditions:
        cid = cond["id"]
        if cid not in names:
            continue
        hits = [lines[i] for i, who in sorted(owners.items())
                if any(c == cid for _, c in who)]
        output = hits[-TAIL:] if hits else lines[-TAIL:]
        failed = " (any failing check fails it)" if code not in (0, None) else ""
        result = f"the run {ran(code, budget)}{failed}" + (
            "; the lines naming this condition's checks are below" if hits else
            "; no line of its output names this condition's checks, so its last "
            "lines are below")
        text = "\n".join([f"Expected: {EXPECTED}", f"Command: {command}",
                          f"Result: {result}", "Output (last lines):", *output])
        (ad / "evidence" / f"{cid}.txt").write_text(text + "\n", encoding="utf-8")
        written.append(f"{cid}.txt")
    return written


def check_levels(conditions, rows):
    """One line per condition with checks: the lowest level its checks run at,
    and whether that is below the condition's Verify by."""
    out = []
    for cond in conditions:
        level, cell = art.checks_level(rows, cond["id"])
        if not level:
            continue
        want = art.asked_level(cond["verify"])
        below = bool(want) and art.level_rank(level) < art.level_rank(want)
        out.append(f"{cond['id']}: {level}"
                   + (f", below Verify by {want}: {cell}" if below else ""))
    return out


def prep(args):
    ad = Path(args.dir)
    state = st.load(ad)
    wt = Path(state["worktree"])
    evidence = ad / "evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    tree_only = bool(getattr(args, "tree_only", False))
    if tree_only:
        found = re.search(r"([0-9a-f]{64}|[0-9a-f]{40})", art.header_line(
            art.read(ad / "SPEC_EVAL.md"), "Tree:") or "") \
            if (ad / "SPEC_EVAL.md").exists() else None
        if not found or found.group(1) != cmd_work.print_tree(str(wt)):
            raise Fail("--tree-only keeps the earlier evidence, so the code must be the "
                       "tree SPEC_EVAL.md's Tree line names, and it is not: run `verify "
                       "prep` without it", CANNOT_RUN, "ERROR")
    for name in (("integrity.txt", "tree-start.txt", "changes.diff") if tree_only
                 else PREP_FILES):  # an earlier pass's, never read as this one's
        (evidence / name).unlink(missing_ok=True)
    if not tree_only and not (evidence / "old-code").is_symlink():
        shutil.rmtree(evidence / "old-code", ignore_errors=True)
    old_code.sweep(ad)
    started = time.monotonic()
    left = restore(ad, wt, args.wait)
    if left:
        token, code, message, lines = left
        emit(args.json, token, message, output=lines)
        return code
    cut = cmd_work.cut_commit(str(wt), state["repo"]["base"])
    audit_code = audit(ad, wt, cut, state)
    tree_hash = cmd_work.print_tree(str(wt))
    (evidence / "tree-start.txt").write_text(tree_hash + "\n", encoding="utf-8")
    diff_lines, diff_files = change_set(ad, wt, cut)
    if tree_only:
        emit(args.json, "PREPARED", f"audit exit {audit_code}, acceptance run kept",
             tree=tree_hash, cut=cut,
             integrity=f"{evidence / 'integrity.txt'} (check-tests.py exit {audit_code})",
             changes=f"{evidence / 'changes.diff'} ({diff_lines} lines, {diff_files} files)",
             acceptance="kept: the earlier run's evidence stands (--tree-only)")
        return OK
    rows, _na = art.manifest(ad / "acceptance" / "MANIFEST.md")
    names = check_names(rows)
    waited = time.monotonic() - started
    budget = int(max(args.budget - waited, min(MIN_RUN, args.budget)))
    command, code, seconds, lines, scoped = acceptance_run(ad, wt, state, budget)
    if code is None and budget < args.budget and waited >= POLL:
        # The wait for a mutation run took the time: a fresh call gets it all.
        emit(args.json, "RUN_AGAIN", f"the acceptance run ran past {budget}s, cut short "
             f"by {int(waited)}s spent on an earlier mutation run; run `verify prep` "
             "again")
        return STILL_RUNNING
    # The acceptance run's result, for a script that reads it; null when the
    # run was stopped.
    (evidence / "prep.json").write_text(json.dumps({"acceptance_exit": code}) + "\n",
                                        encoding="utf-8")
    conditions = art.spec_conditions(ad / "PLAN.md")
    owners = line_owners(lines, names)
    written = write_evidence(ad, conditions, names, command, code, lines, owners, budget)
    named = {pair for who in owners.values() for pair in who}
    unnamed = [f"{cid}: {name}" for cid, ns in names.items() for name in ns
               if name and (name, cid) not in named]
    listed = sum(1 for ns in names.values() for name in ns if name)
    warning = (f"the acceptance run's output names none of the {listed} checks "
               f"MANIFEST.md lists, so `{command}` may not run them: run them yourself"
               if code is not None and listed and len(unnamed) == listed else None)
    how = ran(code, budget)
    emit(args.json, "PREPARED",
         f"audit exit {audit_code}, acceptance run {how}",
         tree=tree_hash, cut=cut,
         integrity=f"{evidence / 'integrity.txt'} (check-tests.py exit {audit_code})",
         changes=f"{evidence / 'changes.diff'} ({diff_lines} lines, {diff_files} files)",
         acceptance=(f"{evidence / 'acceptance.txt'} — `{command}` {how}"
                     + (f" in {seconds:g}s" if code is not None else "")
                     + ("" if scoped else " (the whole suite: the test check has no "
                                          "scoped form)")),
         warning=warning, evidence=", ".join(written) or "none",
         level=check_levels(conditions, rows), unnamed=unnamed)
    return OK


def tree(args):
    ad = Path(args.dir)
    state = st.load(ad)
    wt = Path(state["worktree"])
    start = ad / "evidence" / "tree-start.txt"
    try:
        first = start.read_text(encoding="utf-8").strip()
    except OSError:
        raise Fail(f"{start} does not exist: run `verify prep` first", CANNOT_RUN,
                   "ERROR") from None
    now = cmd_work.print_tree(str(wt))
    if now == first:
        emit(args.json, "TREE", now)
        return OK
    changed = [os.fsdecode(n) for n in
               git(wt, "diff", "--name-only", "-z", first, now).split(b"\0") if n]
    emit(args.json, "TREE_CHANGED", f"{first} → {now}", changed=changed)
    return FAILED
