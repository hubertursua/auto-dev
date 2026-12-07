"""autodev.py quality-gate — run the profile's quality gate in the run's
worktree (a lone test check only on the change's tests when CI is watched)
and write its reports.

Usage:
    autodev.py quality-gate --dir <artifact-dir> [--base] [--timeout <seconds>] [--json]

The coder runs the quality gate to green before it returns; `next` confirms it
before anything is pushed by having the orchestrator run this, so no worker is
spawned for it. It runs each check of the profile's `gate` (state.json's
settings, confirmed in Phase 1) in order, exactly as written, in the worktree
(the same runner as `autodev.py run gate <n>`), and writes one
<artifact-dir>/lint/<REPORT>.md per check in the shape of templates/lint.md
(removing the report of a check the gate no longer has):
the command, pass, fail or skipped, its scope, the last 20 lines of its output
and the `Tree:` line of the code it checked. Every check runs, even after one
fails. Each check's whole output is saved under <artifact-dir>/tmp/run/.

CI is the one full run of the test suite when it is watched and the gate has
one `kind: test` check. CI is watched when the run's CI provider is neither
`none` nor `gitlab` (which `ci-watch` can't read) and its last CI watch didn't
end `unavailable` or `timeout`. Then, when the gate has one `kind: test`
check, each non-test check runs whole and that test check, when it has a
`files` form, runs only on the change's test files: the test
files the branch added or changed since its cut, committed or not, that still
exist, plus the acceptance check files MANIFEST.md names. That test check with
no `files` form, or when the change has no test file, is not run: its report
says `skipped` and CI runs it. When the gate has two or more `kind: test`
checks, when CI isn't watched, when the cut can't be found, or when a test
file's name isn't UTF-8, every check runs whole.

The time each whole run that finished took is saved in
<artifact-dir>/tmp/run/timings.json, keyed by its command: `autodev.py run`
stops a check at twice that time (at least 600 s) when given no --timeout.

A check that rewrites the code (a formatter that writes) changes the tree: the
gate then runs once more on the rewritten code, and a tree that changes again
is RED (something rewrites the code on every run). --timeout stops each check
after that many seconds; a check stopped fails.

It records the run in state.json (`gate_runs`: the tree, GREEN or RED, the
failing reports, a digest of the gate it ran, the reports run on the change's
tests (`scoped`) and left to CI (`skipped`), whether CI was watched
(`ci_watched`), and a digest of each failing check's output tail, numbers left
out (`outputs`)), which `next` reads: a run counts only for that tree and that
gate, and the same digests after a correction mean it changed nothing. It
never commits, stages or edits a file itself.

Prints one token, then one line per check (`pass`, `fail` or `skipped`, the
report, the command, and for a scoped or skipped check why):
    GREEN: every check passed on tree <hash>
    GREEN: every check run passed on tree <hash>; <k> left to CI
    RED: <k> of <n> checks failed on tree <hash>
      pass: <report> — `<command>` (the change's tests; CI runs the whole check)
      skipped: <report> — `<command>` (no scoped form | no test file changed; CI runs it)
With --json, `result`, `message`, `tree`, `failing` and `checks` (each with
`status`, `report`, `command` and `scope`: `whole`, `files` or `skipped`).

With --base, it runs once before the plan, on the untouched code (the
worktree as setup left it, before the run changes anything): every check
whole, the test check too, whether or not CI is watched (lib/base_gate.py
says what it records and how). Its reports go to <artifact-dir>/base-gate/
instead of lint/, each beside the check's whole output (<REPORT>.txt), and
the run to state.json's `base_gate`, never `gate_runs`: `next` reads it to
ask the user about each check red there, and to send a check whose command is
broken to the profiler. A check whose entry and the setup are unchanged since
the last base run on the same tree keeps that run's result. A check that
changes the tree runs once more: it is red only when the tree changes again,
and what it wrote is put back either way. A green run is cached per commit
beside the repo's saved profile. Once the planner has been briefed, --base is
refused: the plan started on what the last base run found. The first line
names the untouched code:
    GREEN: every check passed on the untouched code (tree <hash>)
    RED: <k> of <n> checks failed on the untouched code (tree <hash>)
      fail: <report> — `<command>` (the command could not run: <why>)

A run after the base run compares each failing check that was red there with
its base output (lib/base_gate.py, new_lines) and records, in its
`gate_runs` entry, `base_same` (the reports failing only the way they did on
the base) and `base_new` (each other one's new lines): `next` lets a check
the user signed off as red on the base pass only while it is in base_same.

Exit codes:
    0  GREEN
    1  RED: the failing reports are listed
    2  could not run (no state, no gate, no worktree, a command that could not
       start; with --base, the plan started already, or a check that rewrote
       the code and could not be put back)
"""

import hashlib
import json
import re
from pathlib import Path

from . import base_gate, cmd_run, tree_guard
from . import state as st
from .cmd_review import print_tree
from .output import CANNOT_RUN, FAILED, OK, Fail
from .proc import CommandError, git
from .testfiles import is_test_file

TAIL = 20
FENCE = "````"
# CI providers `ci-watch` can't read, and the watch results that saw no CI run.
UNWATCHED_CI = ("none", "gitlab")
UNWATCHED_STATUS = ("unavailable", "timeout")
SCOPED_NOTE = " (the change's tests; CI runs the whole check)"
BASE_DIR = base_gate.BASE_DIR


def gate_key(state):
    """A digest of the profile's gate as state.json holds it: a run of another
    gate (a check added, a command the fixer changed) says nothing of this one."""
    text = json.dumps(state["settings"].get("gate") or [], sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def output_digest(tail):
    """A digest of a failing check's output tail with every number taken out,
    so a duration, a seed or a count of seconds doesn't make the same failure
    look new."""
    text = re.sub(r"\d+", "#", "\n".join(tail))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def add_arguments(parser):
    parser.add_argument("--dir", required=True, help="the run's .auto-dev/")
    parser.add_argument("--base", action="store_true",
                        help="run every check once, whole, on the untouched code, "
                             "before the plan (state.json's base_gate)")
    parser.add_argument("--timeout", type=float,
                        help="stop each check after this many seconds (it fails)")


def ci_watched(state):
    """Whether CI runs the whole test suite on the push and the run watches it:
    a provider `ci-watch` can read, and no last watch that saw no CI run."""
    ci = str(state["settings"].get("ci") or "none").lower()
    status = (state.get("phase6", {}).get("ci") or {}).get("status")
    return ci not in UNWATCHED_CI and status not in UNWATCHED_STATUS


def change_test_files(ad, state, worktree):
    """The change's test files, sorted: the test files the branch added or
    changed since its cut (committed or not) that still exist, and the
    acceptance check files; None when the cut can't be found or a test file's
    name can't be read as UTF-8 (the check then runs whole)."""
    from .cmd_work import check_files, cut_commit  # cmd_work imports cmd_review
    wt = str(worktree)
    try:
        cut = cut_commit(wt, state["repo"]["base"])
        # surrogateescape: a name that isn't UTF-8 (another file's) must not
        # stop the gate; it round-trips to the file system as it was.
        names = git(wt, "diff", "--name-only", "--no-renames", "-z", cut,
                    errors="surrogateescape").split("\0")
        names += git(wt, "ls-files", "--others", "--exclude-standard", "-z",
                     errors="surrogateescape").split("\0")
    except (Fail, CommandError, KeyError, UnicodeError):
        return None
    found = {p for p in names if p and is_test_file(p) and not p.startswith(".auto-dev/")}
    found |= set(check_files(ad))
    found = sorted(p for p in found if (Path(worktree) / p).is_file())
    try:  # the scoped command and its report are UTF-8 text
        for p in found:
            p.encode("utf-8")
    except UnicodeError:
        return None
    return found


def plan_checks(ad, state, worktree, gate):
    """[(mode, detail)] per check, decided once before the runs: ("whole", None),
    ("files", [paths]) or ("skip", why)."""
    whole = [("whole", None)] * len(gate)
    # The change's test files can't be handed to one test check of several: a
    # file another check owns may be one it can't run. So only a gate with one
    # test check is scoped; with two or more, every check runs whole.
    if not ci_watched(state) or sum(c.get("kind") == "test" for c in gate) != 1:
        return whole
    files = change_test_files(ad, state, worktree)
    if files is None:
        return whole
    plan = []
    for check in gate:
        if check.get("kind") != "test":
            plan.append(("whole", None))
        elif not cmd_run.has_form(check, "files"):
            plan.append(("skip", "no scoped form"))
        elif not files:
            plan.append(("skip", "no test file changed"))
        else:
            plan.append(("files", files))
    return plan


def scope_text(mode, detail):
    if mode == "files":
        count = f"{len(detail)} file" + ("" if len(detail) == 1 else "s")
        return f"the change's tests ({count}); CI runs the whole check"
    if mode == "skip":
        return f"not run: {detail}; CI runs it"
    return "whole"


def run_one(ad, worktree, n, check, mode, detail, timeout, label="gate"):
    """(report, command, status, tail, mode, detail, exit code, output file)
    for one run of check <n>: status `pass`, `fail` or `skipped`."""
    report = str(check["report"])
    if mode == "skip":
        command = cmd_run.command_for(n, check, worktree, None)
        return (report, command, "skipped", ["(not run: CI runs this check)"], mode,
                detail, None, None)
    command = cmd_run.command_for(n, check, worktree, detail if mode == "files" else None)
    path = cmd_run.output_file(ad, None, f"{label}-{n}")
    code, seconds = cmd_run.execute(command, worktree, path, timeout)
    if code is not None and mode == "whole":
        cmd_run.save_timing(ad, command, seconds, "quality-gate")
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    tail = lines[-TAIL:]
    if code is None:
        tail = tail + [f"(stopped after {timeout:g}s)"]
    return (report, command, "pass" if code == 0 else "fail", tail, mode, detail, code,
            path)


def run_all(ad, worktree, gate, timeout, plan, paths=None):
    """[(report, command, status, tail, mode, detail)] for one run of every
    check: status `pass`, `fail` or `skipped`. `paths` gets each run check's
    whole output file."""
    out = []
    for n, (check, (mode, detail)) in enumerate(zip(gate, plan), 1):
        found = run_one(ad, worktree, n, check, mode, detail, timeout)
        if paths is not None and found[7] is not None:
            paths[found[0]] = found[7]
        out.append(found[:6])
    return out


def report_text(report, command, status, tail, tree, scope,
                fixed="- none: run by `autodev.py quality-gate`, which changes no file"):
    name = Path(report).stem.upper()
    return "\n".join([
        f"# {name} — {status}", "",
        f"- **Command:** `{command}`",
        f"- **Final status:** {status}",
        f"- **Scope:** {scope}",
        f"- **Runs:** {0 if status == 'skipped' else 1}",
        f"- **Tree:** {tree}", "",
        "## Fixed to get here",
        fixed, "",
        "## Output tail (final run)",
        FENCE, *tail, FENCE, "",
        "**Suppressions:** none", ""])


def main(args):
    ad = Path(args.dir)
    try:
        state = st.load(ad)
    except st.StateError as exc:
        raise Fail(str(exc), CANNOT_RUN, "ERROR") from None
    worktree = Path(state["worktree"])
    if not worktree.is_dir():
        raise Fail(f"the worktree {worktree} does not exist", CANNOT_RUN, "ERROR")
    gate = state["settings"].get("gate") or []
    if not gate:
        raise Fail("the profile has no quality gate", CANNOT_RUN, "ERROR")
    if args.timeout is not None and args.timeout <= 0:
        raise Fail("--timeout must be more than 0", CANNOT_RUN, "ERROR")
    if getattr(args, "base", False):
        return base_main(args, ad, state, worktree, gate)
    watched = ci_watched(state)
    before = first_tree = print_tree(str(worktree))
    plan = plan_checks(ad, state, worktree, gate)
    paths = {}
    results = run_all(ad, worktree, gate, args.timeout, plan, paths)
    tree = print_tree(str(worktree))
    rewrites = 0
    if tree != before:  # a check rewrote the code: check what it wrote
        rewrites = 1
        before = tree
        results = run_all(ad, worktree, gate, args.timeout, plan, paths)
        tree = print_tree(str(worktree))
    changing = tree != before
    # The code changed on every run: no check that ran can pass.
    results = [(r, c, "fail" if changing and s == "pass" else s, t, m, d)
               for r, c, s, t, m, d in results]
    lint = ad / "lint"
    lint.mkdir(parents=True, exist_ok=True)
    for old in lint.glob("*.md"):  # a check the gate no longer has: its report goes
        if old.name not in {r[0] for r in results}:
            old.unlink()
    for report, command, status, tail, mode, detail in results:
        (lint / report).write_text(report_text(report, command, status, tail, tree,
                                               scope_text(mode, detail)), encoding="utf-8")
    failing = [r for r, _, status, _, _, _ in results if status == "fail"]
    scoped = [r for r, _, _, _, mode, _ in results if mode == "files"]
    skipped = [r for r, _, _, _, mode, _ in results if mode == "skip"]
    outputs = {r: output_digest(t) for r, _, status, t, _, _ in results if status == "fail"}
    base_new, base_same = base_gate.compare(ad, state, failing, paths)
    result = "RED" if failing else "GREEN"
    asked = state.get("gate_asked") or {}
    for t in (first_tree, tree):  # `next` counts asks with no run since the last one
        asked.pop(t, None)
    state.setdefault("gate_runs", []).append(
        {"seq": st.seq(state), "tree": tree, "result": result, "failing": failing,
         "gate": gate_key(state), "scoped": scoped, "skipped": skipped,
         "ci_watched": watched, "outputs": outputs,
         **({"base_new": base_new} if base_new else {}),
         **({"base_same": base_same} if base_same else {}), "at": st.now()})
    why = " (the code changed on every run)" if changing else (
        " (a check rewrote the code; the gate ran again on it)" if rewrites else "")
    split = [f"{', '.join(scoped)} scoped to the change"] if scoped else []
    split += [f"{', '.join(skipped)} left to CI"] if skipped else []
    st.add_note(state, f"quality gate {result} on tree {tree[:12]}{why}"
                + (f" ({', '.join(split)})" if split else "")
                + (f": {', '.join(failing)} fail" if failing else ""))
    st.save(ad, state)
    if failing:
        message = f"{len(failing)} of {len(results)} checks failed on tree {tree}{why}"
    elif skipped:
        message = f"every check run passed on tree {tree}; {len(skipped)} left to CI"
    else:
        message = f"every check passed on tree {tree}"
    scopes = {"whole": "whole", "files": "files", "skip": "skipped"}
    if args.json:
        print(json.dumps({"result": result, "message": message, "tree": tree,
                          "failing": failing,
                          "checks": [{"status": s, "report": r, "command": c,
                                      "scope": scopes[m]}
                                     for r, c, s, _, m, _ in results]},
                         indent=2, sort_keys=True))
    else:
        print(f"{result}: {message}")
        for report, command, status, _, mode, detail in results:
            note = (SCOPED_NOTE if mode == "files" else
                    f" ({detail}; CI runs it)" if mode == "skip" else "")
            print(f"  {status}: {ad / 'lint' / report} — `{command}`{note}")
    return FAILED if failing else OK


# ---------------------------------------------------------------- --base

BASE_SCOPE = "whole, on the untouched code (before the run changed anything)"
BASE_FIXED = ("- none: run by `autodev.py quality-gate --base`, before the run changed "
              "anything")


def base_check(ad, worktree, n, check, timeout, tree, before):
    """One check's base run: {status, tail, code, path, note}. A check that
    changes the tree runs once more on what it wrote, and is red only when
    the tree changes again; what it wrote is put back either way."""
    _, command, status, tail, _, _, code, path = run_one(
        ad, worktree, n, check, "whole", None, timeout, label="base-gate")
    first = print_tree(str(worktree))
    if first == tree:
        return {"status": status, "tail": tail, "code": code, "path": path}
    _, _, status, tail, _, _, code, path = run_one(
        ad, worktree, n, check, "whole", None, timeout, label="base-gate")
    again = print_tree(str(worktree)) != first
    paths = tree_guard.changed(before, tree_guard.snapshot(worktree, ad))
    left = tree_guard.put_back(worktree, before, paths, ad / BASE_DIR / f"rewritten-{n}")
    if left:
        raise Fail(f"`{command}` wrote {', '.join(left)} on the untouched code and they "
                   "could not be put back; restore them by hand", CANNOT_RUN, "ERROR")
    if again:
        return {"status": "fail", "code": code, "path": path, "rewrote": True,
                "tail": tail + [(f"(it rewrote {len(paths)} file(s) of the untouched code "
                                 "on every run; they were put back)")]}
    return {"status": status, "code": code, "path": path,
            "tail": tail + [(f"(it wrote {len(paths)} file(s); a second run left them as "
                             "they were, so they were put back and this is that run)")]}


def base_main(args, ad, state, worktree, gate):
    """Every check once, whole, on the untouched code: the reports go to
    base-gate/, the run to state.json's base_gate (lib/base_gate.py)."""
    if any(b.get("worker") == "planner" for b in state.get("briefs") or []):
        raise Fail("the plan has started: the gate on the untouched code runs only "
                   "before it (its answers stand for the rest of the run)", CANNOT_RUN,
                   "ERROR")
    tree = print_tree(str(worktree))
    before = tree_guard.snapshot(worktree, ad)
    folder = ad / BASE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    prev = state.get("base_gate") or {}
    reuse = prev.get("tree") == tree and prev.get("setup") == base_gate.setup_key(state)
    seq = st.seq(state)
    checks, failing, broken, scratch, scratch_lines = {}, [], {}, [], {}
    commands, carried, rerun = {}, {}, []
    for n, check in enumerate(gate, 1):
        report = str(check["report"])
        key = base_gate.digest(check)
        old_report = folder / report
        if reuse and (prev.get("checks") or {}).get(report) == key and old_report.is_file() \
                and (report not in (prev.get("failing") or [])
                     or base_gate.output_copy(ad, report).is_file()):
            checks[report], commands[report] = key, (prev.get("commands") or {}).get(report)
            carried[report] = (prev.get("carried") or {}).get(report, prev.get("seq"))
            if report in (prev.get("failing") or []):
                failing.append(report)
                for name, into in (("broken", broken), ("scratch_lines", scratch_lines)):
                    if report in (prev.get(name) or {}):
                        into[report] = prev[name][report]
                if report in (prev.get("scratch") or []):
                    scratch.append(report)
            continue
        command = cmd_run.command_for(n, check, worktree, None)
        ran = base_check(ad, worktree, n, check, args.timeout, tree, before)
        rerun.append(report)
        checks[report], commands[report] = key, command
        if ran["status"] == "fail":
            failing.append(report)
            whole = base_gate.read_lines(ran["path"]) or ran["tail"]
            base_gate.keep_output(ran["path"], ad, report)
            why = None if ran.get("rewrote") else base_gate.broken_why(
                ran["code"], whole, command)
            if why:
                broken[report] = why
            elif not ran.get("rewrote"):
                own, other = base_gate.own_files(whole)
                if own and not other:
                    scratch.append(report)
                elif own:
                    scratch_lines[report] = own
        (folder / report).write_text(report_text(
            report, command, ran["status"], ran["tail"], tree, BASE_SCOPE, fixed=BASE_FIXED),
            encoding="utf-8")
    for old in folder.glob("*.md"):  # a check the gate no longer has: its report goes
        if old.name not in checks:
            old.unlink()
            base_gate.output_copy(ad, old.name).unlink(missing_ok=True)
    result = "RED" if failing else "GREEN"
    state["base_gate"] = {
        "seq": seq, "tree": tree, "result": result, "failing": failing, "broken": broken,
        "scratch": scratch, "scratch_lines": scratch_lines, "gate": gate_key(state),
        "setup": base_gate.setup_key(state), "commands": commands, "checks": checks,
        **({"carried": carried} if carried else {}), "at": st.now()}
    state.pop("base_gate_asked", None)
    st.add_note(state, f"quality gate on the untouched code {result}"
                + (f": {', '.join(failing)} fail" if failing else "")
                + (f" ({', '.join(sorted(broken))} could not run)" if broken else "")
                + (f"; {', '.join(sorted(carried))} kept from the last run (unchanged)"
                   if carried else ""))
    if scratch:
        st.add_note(state, f"{', '.join(scratch)} failed on the untouched code only on the "
                    "run's own files under .auto-dev/: not asked; the coder fixes it as "
                    "any check failing on them (an ignore-file line)")
    cached = base_gate.remember_green(state, worktree, gate_key(state), tree) \
        if not failing else None
    st.save(ad, state)
    if failing:
        message = (f"{len(failing)} of {len(checks)} checks failed on the untouched code "
                   f"(tree {tree})")
    else:
        message = f"every check passed on the untouched code (tree {tree})"
    statuses = [(r, commands[r], "fail" if r in failing else "pass") for r in checks]
    if args.json:
        print(json.dumps({"result": result, "message": message, "tree": tree,
                          "failing": failing, "broken": broken, "scratch": scratch,
                          "rerun": rerun, "cached": str(cached) if cached else None,
                          "checks": [{"status": s_, "report": r, "command": c,
                                      "scope": "whole"} for r, c, s_ in statuses]},
                         indent=2, sort_keys=True))
    else:
        print(f"{result}: {message}")
        for report, command, status in statuses:
            note = (f" (the command could not run: {broken[report]})" if report in broken
                    else " (only the run's own files under .auto-dev/)" if report in scratch
                    else " (unchanged: kept from the last run)" if report in carried else "")
            print(f"  {status}: {folder / report} — `{command}`{note}")
    return FAILED if failing else OK
