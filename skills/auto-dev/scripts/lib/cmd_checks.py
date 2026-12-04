"""autodev.py check-manifest / eval-status.

Mechanical reads of the workers' artifacts, so the orchestrator acts on a
printed decision instead of judging the files itself. Each takes `--dir
<artifact-dir>` (default `./.auto-dev`) and `--json`.

check-manifest
    Checks the acceptance tester's MANIFEST.md against PLAN.md: every condition
    has a check or a Not automatable row; every condition with a real Edge has
    a check covering it or an `<id> (Edge)` row; a property-based check (its
    Covers cell reads `Property: <the invariant>`) covers neither the Example
    nor the Edge, so a condition has another check beside it, has a row of
    its own (never `Example, Property: …`), and there is none unless
    profile.md's Property testing line names a library; no check's Level is
    below its
    condition's Verify by (unless the Level cell says why); every condition with
    checks has base-run/<id>.txt with a Result for each check that fits its
    kind (pass-to-pass passed, fail-to-pass failed, `not re-run (repair)`
    only for a check a tests commit already holds), except a check added
    during the build, once the contract is sealed (lib/contract.py): its Base
    run reads `not run (added during the build)` and it needs no Result
    (every check of a condition the approved contract in state.json lacks
    reads so); and every check's
    file is
    in the worktree (the tester leaves its checks there, and `next` commits
    them). A check's Result is the
    base-run line for its exact test name, else the one line whose name
    contains it.
    Prints `OK: <n> condition(s) covered`, or `GAPS: <n> condition(s) with
    gaps` with a `gap: <condition>: <why>` line for each gap and `respawn:
    <conditions>` naming what to re-spawn the tester for (Scope "ONLY
    conditions <...>").
    Exit: 0 no gaps; 1 gaps.

eval-status [--mutation-left-changes]
    Turns SPEC_EVAL.md, the coder's evidence, into one decision, printed as
    one token (pass the coder's MUTATION LEFT CHANGES report as a flag). It
    is a summary for a person or a worker reading the report: `next` routes
    nothing on it (the reviewer's findings carry what is open to the coder),
    and `record` uses its reading to check that every condition has a row
    with a valid verdict:
      STOP                    mutation left changes: stop and report the paths
      CORRECT                 open items for the code: each open condition and
                              Unjustified finding is a `correct:` line
      REPAIR                  only defective acceptance checks are open: the
                              coder changes the `repair:` conditions' checks,
                              with its reason (agents/coder.md)
      ALL_MET                 nothing open; manual conditions go to the ready gate
    A condition with a check listed under `## Defective acceptance checks` (as
    MANIFEST.md names it, `path` :: "test name", matched exactly; or by path
    alone when only that condition has checks in that file) goes to `repair:`.
    A `partial` one is settled by the repair alone; an `unmet` one (a check
    failed, maybe on a real bug) is also corrected. A listed check whose
    condition is met changes nothing. CORRECT with a `repair:` line means
    change those checks first, then correct. Also printed:
    `manual:` (the manual conditions) and a `survivor:` line per Mutation
    row, which the coder's next mutation pass reads.
    Exit: 0 a decision; 1 SPEC_EVAL.md is malformed or misses a condition
    (the coder writes it again).

All exit 2 when they could not run (a file missing, unreadable) — never a pass.
"""

import re
import subprocess
import tempfile
from pathlib import Path

from . import artifacts as art
from . import contract
from . import state as st
from .output import CANNOT_RUN, FAILED, Fail, emit


def add_arguments(parser, name):
    parser.add_argument("--dir", default=".auto-dev", help="the run's .auto-dev/")
    if name == "eval-status":
        parser.add_argument("--mutation-left-changes", action="store_true")


def worktree_of(args):
    """The worktree from state.json, or the artifact dir's parent."""
    try:
        return Path(st.load(args.dir)["worktree"])
    except st.StateError:
        return Path(args.dir).resolve().parent


def wrap(fn):
    def run(args):
        try:
            return fn(args)
        except art.ArtifactError as exc:
            missing = "does not exist" in str(exc) or "cannot read" in str(exc)
            raise Fail(str(exc), CANNOT_RUN if missing else FAILED,
                       "ERROR" if missing else "MALFORMED") from None
    return run


def edge_is_real(edge):
    return bool(edge) and not edge.lower().startswith("none")


@wrap
def check_manifest(args):
    ad = Path(args.dir)
    conditions = art.spec_conditions(ad / "PLAN.md")
    gaps = manifest_gaps(ad, worktree_of(args))
    if gaps:
        ids = sorted(gaps, key=sort_key)
        emit(args.json, "GAPS", f"{len(ids)} condition(s) with gaps",
             gap=[f"{cid}: {why}" for cid in ids for why in gaps[cid]],
             respawn=", ".join(ids))
        return FAILED
    emit(args.json, "OK", f"{len(conditions)} condition(s) covered")
    return 0


def manifest_gaps(ad, worktree):
    """{condition id: [why, …]} for each condition MANIFEST.md leaves a gap in
    (check_manifest's checks); {} when there is none. A condition the coder
    added during the build (lib/contract.py) has no run on the old code:
    each of its checks' Base run reads `not run (added during the build)`,
    as may a check added later for an approved condition; neither needs a
    base-run Result. Which conditions were added is read from the approved
    copy in state.json, never from PLAN.md; before the seal no check may say
    so."""
    ad, worktree = Path(ad), Path(worktree)
    conditions = art.spec_conditions(ad / "PLAN.md")
    rows, na_rows = art.manifest(ad / "acceptance" / "MANIFEST.md")
    gaps = {}
    added, sealed = added_conditions(ad)

    def gap(cid, why):
        if why not in gaps.setdefault(cid, []):
            gaps[cid].append(why)

    na_ids = {r.get("#", "").strip() for r in na_rows}
    library = art.property_library(ad)
    by_id = {}
    for row in rows:
        by_id.setdefault(row["#"].strip(), []).append(row)
    for cond in conditions:
        cid = cond["id"]
        checks = by_id.get(cid, [])
        if not checks and cid not in na_ids:
            gap(cid, "no check and no Not automatable row")
            continue
        if edge_is_real(cond["edge"]) and cid not in na_ids \
                and f"{cid} (Edge)" not in na_ids \
                and not any("edge" in r.get("Covers", "").lower() for r in checks
                            if not art.is_property(r)):
            gap(cid, "its Edge has no check and no `(Edge)` Not automatable row")
        shared = [r for r in checks if art.shares_property(r)]
        if shared:
            gap(cid, "a check's Covers names Property beside another part: a "
                     "property-based check has a row of its own")
        properties = [r for r in checks if art.is_property(r)]
        if properties and len(properties) == len(checks):
            gap(cid, "its only checks are property-based: a Property check is extra "
                     "to the Example check, never in its place")
        if (properties or shared) and not library:
            gap(cid, "a Property check, but the profile names no property-based "
                     "testing library: write example-based checks only")
        want = art.level_of(cond["verify"])
        for row in checks:
            level_cell = row.get("Level", "")
            have = art.level_of(level_cell)
            explained = len(level_cell.split()) > 1
            if want and have and art.LEVELS.index(have) < art.LEVELS.index(want) \
                    and not explained:
                gap(cid, f"a check is {have}, below Verify by {want}, with no reason")
        if checks and cid in added:
            for row in checks:
                if not (contract.is_added(row) or row.get("Base run", "").strip()
                        .startswith("not re-run (repair)")):
                    gap(cid, "it was added during the build, so its checks never ran on "
                             f"the old code: a check's Base run reads `{contract.ADDED_BASE}`")
        elif checks:
            for row in checks:
                if contract.is_added(row) and not sealed:
                    gap(cid, f"a check says `{contract.ADDED_BASE}`, but the checks are not "
                             "committed yet: a check written before the code runs on the old "
                             "code")
            ran = [r for r in checks if not (sealed and contract.is_added(r))]
            if ran:  # a check added during the build never ran on the old code
                gap_base_run(ad, cid, ran, gap, committed_checks(ad))
        for row in checks:
            path = art.check_path(row["Check (path :: test name)"])
            if not path:
                gap(cid, f"cannot read a check path from `{row['Check (path :: test name)']}`")
                continue
            if not (worktree / path).is_file():
                gap(cid, f"{path} is not in the worktree: write the check there")
    return gaps


def added_conditions(ad):
    """(the conditions PLAN.md has that the approved contract in state.json
    lacks: the ones added during the build, lib/contract.py; whether the
    contract is sealed). After the seal a check added during the build may
    belong to an approved condition too, or to one the user approved since."""
    try:
        state = st.load(ad)
    except st.StateError:
        return set(), False
    approved = (state.get("contract") or {}).get("conditions")
    if approved is None:
        return set(), False
    try:
        now = {c["id"] for c in art.spec_conditions(Path(ad) / "PLAN.md")}
    except art.ArtifactError:
        now = set()
    return {cid for cid in now if cid not in approved}, True


def committed_checks(ad):
    """The check files a tests commit already holds: only a check in one can
    have been repaired (`not re-run (repair)`); a new check runs on the old code."""
    try:
        state = st.load(ad)
    except st.StateError:
        return set()
    return {p for c in state.get("tests_commits") or [] for p in c.get("paths") or []}


def gap_base_run(ad, cid, checks, gap, committed=frozenset()):
    path = art.condition_path(ad / "acceptance" / "base-run", cid, ".txt")
    if not path.exists():
        gap(cid, f"no base-run/{path.name}")
        return
    results = art.base_run_results(path)
    for row in checks:
        cell = row["Check (path :: test name)"]
        name = cell.split("::", 1)[-1].strip().strip('"').strip()
        result = result_for(results, name)
        kind = row.get("Kind", "").strip().lower()
        if result is None:
            gap(cid, f"base-run/{path.name} has no Result for `{name}`")
        elif result.startswith("not re-run (repair)"):
            if art.check_path(cell) not in committed:
                gap(cid, f"`{name}` says `not re-run (repair)`, but no tests commit holds "
                         "it: a new check runs on the old code")
        elif kind == "pass-to-pass" and not result.startswith("passed"):
            gap(cid, f"`{name}` is pass-to-pass but did not pass on the old code")
        elif kind == "fail-to-pass" and not result.startswith("failed"):
            gap(cid, f"`{name}` is fail-to-pass but did not fail on the old code")


def result_for(results, name):
    """The Result for test `name`: its exact name, else the one name containing it."""
    if name in results:
        return results[name]
    near = [v for k, v in results.items() if name in k]
    return near[0] if len(near) == 1 else None


def sort_key(cid):
    return (art.is_security(cid), int(re.sub(r"\D", "", cid) or 0))


@wrap
def eval_status(args):
    token, fields = eval_decision(Path(args.dir), args.mutation_left_changes)
    message = {
        "STOP": "the mutation step may have left changes in the source: stop and "
                "report the paths the coder gave; build nothing more on this tree",
        "CORRECT": f"{len(fields.get('correct', []))} open item(s) for the code" + (
                       "; repair the listed checks first" if fields.get("repair") else ""),
        "REPAIR": "only defective acceptance checks are open: the coder changes these "
                  "conditions' checks, with its reason",
        "ALL_MET": "nothing open" + ("; the manual conditions go to the ready-for-review gate"
                                     if fields.get("manual") else ""),
    }[token]
    emit(args.json, token, message, **fields)
    return 0


def eval_decision(ad, mutation_left_changes=False):
    """SPEC_EVAL.md as one decision: (STOP|CORRECT|REPAIR|ALL_MET, fields)."""
    if mutation_left_changes:
        return "STOP", {}
    conditions = art.spec_conditions(ad / "PLAN.md")
    ev = art.spec_eval(ad / "SPEC_EVAL.md")
    verdicts = {r["#"].strip(): r for r in ev["rows"]}
    missing = [c["id"] for c in conditions if c["id"] not in verdicts]
    if missing:
        raise art.ArtifactError(f"SPEC_EVAL.md has no row for condition(s) "
                                f"{', '.join(missing)}: write a row for each")
    correct, repair, manual, open_ = [], [], [], []
    for cond in conditions:
        row = verdicts[cond["id"]]
        verdict = row["Verdict"].strip().lower()
        if verdict == "manual":
            manual.append(cond["id"])
        elif verdict in ("unmet", "partial"):
            open_.append((cond["id"], verdict, row.get("Evidence", "")))
        elif verdict != "met":
            raise art.ArtifactError(f"SPEC_EVAL.md: condition {cond['id']} has verdict "
                                    f"`{row['Verdict']}`, not met/partial/unmet/manual")
    defective = defective_conditions(ad, ev["defective"]) if open_ else set()
    for cid, verdict, evidence in open_:
        if cid in defective:
            repair.append(cid)
        # `partial` with a defective check is settled by the repair alone; `unmet`
        # means a check failed, which may be a real bug, so the coder hears of it too.
        if cid not in defective or verdict == "unmet":
            correct.append(f"condition {cid} {verdict}: {evidence}")
    for finding in ev["integrity"]:
        if finding.get("Judgment", "").strip().lower() == "unjustified":
            correct.append(f"integrity {finding.get('Finding', '')} at "
                           f"{finding.get('Location', '')}: {finding.get('Reason', '')}")
    survivors = [" | ".join(r.get(k, "") for k in ("Mutant", "Location", "Change",
                                                    "Condition", "Judgment"))
                 for r in ev["survivors"]]
    fields = {"correct": correct, "repair": ", ".join(repair), "manual": ", ".join(manual),
              "survivor": survivors}
    if correct:
        return "CORRECT", fields
    if repair:
        return "REPAIR", fields
    return "ALL_MET", fields


CHECK_REF_RE = re.compile(r'`([^`]+)`\s*::\s*"([^"]+)"')
PATH_REF_RE = re.compile(r"`([^`]+)`(?!\s*::)")


def defective_conditions(ad, section):
    """The conditions with a check listed under `## Defective acceptance checks`.

    A check is listed when the section names it as MANIFEST.md does
    (`path` :: "test name", matched exactly), or names its path alone when only
    that condition has checks in that file."""
    if not section:
        return set()
    rows, _ = art.manifest(ad / "acceptance" / "MANIFEST.md")
    named = {(p.strip(), n.strip()) for p, n in CHECK_REF_RE.findall(section)}
    paths = {p.strip() for p in PATH_REF_RE.findall(section)}
    checks, owners = [], {}
    for row in rows:
        cid, cell = row["#"].strip(), row["Check (path :: test name)"]
        match = CHECK_REF_RE.search(cell)
        if match:
            path, name = match.group(1).strip(), match.group(2).strip()
            checks.append((cid, path, name))
            owners.setdefault(path, set()).add(cid)
    return {cid for cid, path, name in checks
                   if (path, name) in named or (path in paths and owners[path] == {cid})}


def security_criteria(ad):
    """PLAN.md's Security/Compliance criteria (`PS<n>.` conditions)."""
    return [c for c in art.spec_conditions(Path(ad) / "PLAN.md") if art.is_security(c["id"])]


def git_add_intent(worktree, ad=None):
    """Mark untracked files intent-to-add so every diff sees them, except a
    file the running app left in the worktree (lib/appeared.py): it is not
    part of the change."""
    from . import appeared
    left = set(appeared.current(ad or Path(worktree) / ".auto-dev", worktree, write=False))
    out = subprocess.run(["git", "ls-files", "-z", "--others", "--exclude-standard"],
                         cwd=worktree, capture_output=True, text=True, check=False).stdout
    paths = [p for p in out.split("\0") if p and p not in left]
    if paths:
        with tempfile.TemporaryFile("w+") as fh:
            fh.write("\0".join(paths))
            fh.seek(0)
            subprocess.run(["git", "add", "-N", "--pathspec-from-file=-",
                            "--pathspec-file-nul"], cwd=worktree, stdin=fh,
                           capture_output=True, check=False)
