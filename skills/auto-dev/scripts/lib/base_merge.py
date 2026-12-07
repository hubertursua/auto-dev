"""The base branch merged into the PR's branch by the run itself.

When the PR conflicts with its base (`ci-watch` prints CONFLICT), `next`
merges `origin/<base>` into the worktree's branch: a merge, never a rebase,
and never a force-push. A merge with no conflicts is committed at once; one
with conflicts is left in progress (git's MERGE_HEAD, the markers in the
files) for the coder to resolve, and `autodev.py commit` then commits it with
both parents. Either way the merged code is re-checked before it is pushed
(references/ship.md).

These helpers read and guard that state; `next` (cmd_next.py) decides.
"""

import os
import re
from contextlib import contextmanager
from pathlib import Path

from . import contract
from .proc import git

# A conflict marker git writes: `<<<<<<< ours`, `>>>>>>> theirs`, and the
# diff3 style's `||||||| base`. A bare `=======` is left out: it is also a
# heading underline in several markup languages.
MARKER_RE = re.compile(r"^(?:<{7}|>{7}|\|{7})(?: |$)", re.MULTILINE)
# The files git keeps while a merge is in progress, beside MERGE_HEAD.
MERGE_FILES = ("MERGE_HEAD", "MERGE_MSG", "MERGE_MODE", "AUTO_MERGE")
ASIDE = ".auto-dev-aside"


def git_path(wt, name):
    """The path of `name` in the worktree's own git directory."""
    out = git(wt, "rev-parse", "--git-path", name).strip()
    return Path(out) if os.path.isabs(out) else Path(wt) / out


def recover(wt):
    """Put back merge files set_aside left aside (a process killed mid-way)."""
    for name in MERGE_FILES:
        path = git_path(wt, name)
        aside = path.with_name(path.name + ASIDE)
        if aside.exists() and not path.exists():
            aside.replace(path)


def merge_head(wt):
    """The commit a merge in progress brings in (MERGE_HEAD), or None. Read
    only: MERGE_HEAD set aside by a process killed mid-way counts too
    (set_aside and `commit` put it back)."""
    path = git_path(wt, "MERGE_HEAD")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        try:
            text = path.with_name(path.name + ASIDE).read_text(encoding="utf-8")
        except OSError:
            return None
    first = text.split()
    return first[0] if first else None


def unmerged(wt):
    """The paths git still lists as unmerged (a conflict not marked resolved)."""
    out = git(wt, "diff", "--name-only", "--diff-filter=U", "-z", errors="surrogateescape")
    return sorted({p for p in out.split("\0") if p})


def with_markers(wt, paths):
    """The paths among `paths` whose file still holds a conflict marker."""
    found = []
    for path in paths:
        try:
            text = (Path(wt) / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue  # deleted, or a folder: nothing to read
        if MARKER_RE.search(text):
            found.append(path)
    return found


@contextmanager
def set_aside(wt):
    """Hide a merge in progress from git for the duration (MERGE_HEAD and the
    files beside it), so a commit made meanwhile (the acceptance checks'
    tests commit) is an ordinary commit on HEAD, not the merge. Put back after,
    whatever happens; the merge commit made later then has that commit as its
    first parent."""
    recover(wt)
    moved = []
    try:
        for name in MERGE_FILES:
            path = git_path(wt, name)
            if path.exists():
                aside = path.with_name(path.name + ASIDE)
                path.replace(aside)
                moved.append((aside, path))
        yield bool(moved)
    finally:
        for aside, path in moved:
            aside.replace(path)


def contract_digests(state, ad):
    """{item: digest} of the contract's diff before a merge, or None (no seal,
    or a diff that can't be read)."""
    if not state.get("contract"):
        return None
    return contract.digests(state, ad)


def log_contract(state, ad, before, tip, conflicts):
    """Right after `git merge --no-commit`, give each contract item the merge
    moved (its digest differs from `before`, the digests just before it) the
    reason "merged from the base", in state's contract_log, as a planner's or
    tester's job is credited: the gates and the reviewer then show it with
    that reason, not "no reason given". Credited at the digest the merge left,
    so a later edit (the coder's) shows as a change of its own. An item in a
    file the merge left in conflict (`conflicts`) is not: what the check says
    is then the coder's resolution, which its deviation line explains."""
    if before is None or not state.get("contract"):
        return
    try:
        items = contract.diff(state, ad)
    except contract.ContractError:
        return
    after = {i["key"]: i["digest"] for i in items}
    mine = {i["key"] for i in items if i.get("path") in conflicts or i.get("to") in conflicts}
    moved = [k for k in contract.touched(before, after) if k in after and k not in mine]
    base = (state.get("repo") or {}).get("base") or "the base"
    why = f"merged from the base ({base} at {tip[:12]})"
    log = state.setdefault("contract_log", [])
    for key in moved:
        entry = {"key": key, "digest": after[key], "by": "the base merge", "reason": why}
        if entry not in log:
            log.append(entry)
