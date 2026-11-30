"""Files the running app left in the worktree.

`autodev.py app down` lists a file that appeared while the app was up (one git
would add: untracked and not ignored) under `appeared:` and leaves it where it
is: it never deletes a file it can't prove is the recipe's. It also records
each one here, in <artifact-dir>/app-appeared.json, with the session, so that
nothing takes the file for part of the change:

- `verify prep` and the quality gate never mark it intent-to-add, and `verify
  prep` leaves it out of evidence/changes.diff;
- check-fresh.py leaves it out of the tree hash while it is not at HEAD (it
  reads this file itself), so a file that appears during the verifier's pass,
  and its deletion later, never make a result stale;
- `commit` refuses while one is still there, and `next` stops and asks the
  user before it would ask for a commit; the ready-for-review gate shows it.

A path drops off the record once it is gone, git ignores it, or it is at
HEAD; and when a coder or fixer takes it into its own change after the
session: its content is no longer what `app down` found, or a fixer's report
names it in its Changed section.

A file of its own, not state.json: `app down` runs inside the verifier, while
the orchestrator may be writing state.json for a worker that runs beside it.
"""

import json
import os
import subprocess
from pathlib import Path

from . import state as st
from . import tree_guard
from .output import CANNOT_RUN, Fail

FILE = "app-appeared.json"


def path(ad):
    return Path(ad) / FILE


def load(ad):
    """The recorded entries ({path, session, at, content}); [] when none. A
    record that exists and can't be read is could-not-run: reading it as empty
    would let the files it names into a commit."""
    try:
        text = path(ad).read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise Fail(f"cannot read {path(ad)}: {exc}", CANNOT_RUN, "ERROR") from None
    try:
        data = json.loads(text)
        entries = data["files"]
        if not all(isinstance(e, dict) and isinstance(e.get("path"), str) and e["path"]
                   for e in entries):
            raise ValueError("an entry has no path")
    except (ValueError, KeyError, TypeError) as exc:
        raise Fail(f"{path(ad)} is not a record of files the running app left ({exc}): "
                   "delete it once each file `app down` listed under appeared: is gone",
                   CANNOT_RUN, "ERROR") from None
    return entries


def save(ad, entries):
    if not entries:
        path(ad).unlink(missing_ok=True)
        return
    st._atomic_write(path(ad), json.dumps({"files": entries}, indent=2, sort_keys=True)
                     + "\n")


def content(wt, rel):
    """What the file holds now, as tree_guard records it: its blob id, `link
    <target>` for a symbolic link, None when nothing is there."""
    full = Path(wt) / rel
    if full.is_symlink():
        return "link " + os.readlink(full)
    if not full.is_file():
        return None
    out = subprocess.run(["git", "-C", str(wt), "hash-object", "--no-filters", "--", rel],
                         capture_output=True, text=True, check=False)
    return out.stdout.strip() if out.returncode == 0 else None


def record(ad, wt, paths, session):
    """Add the paths `app down` found appeared in `session`."""
    entries = {e["path"]: e for e in load(ad)}
    for rel in paths:
        entries[rel] = {"path": rel, "session": session, "at": st.now(),
                        "content": content(wt, rel)}
    save(ad, sorted(entries.values(), key=lambda e: e["path"]))


def lingers(wt, rel):
    """Whether a recorded file is still there for a commit to take: present,
    not ignored, not at HEAD."""
    return (os.path.lexists(Path(wt) / rel) and not tree_guard.ignored(wt, rel)
            and not tree_guard.at_head(wt, rel))


def current(ad, wt, write=True):
    """The recorded paths still in the worktree, untracked; the others drop
    off the record (with `write`)."""
    entries = load(ad)
    keep = [e for e in entries if lingers(wt, e["path"])]
    if write and len(keep) != len(entries):
        save(ad, keep)
    return [e["path"] for e in keep]


def adopt(ad, wt, named=()):
    """After a coder's or fixer's return: drop each recorded path it took into
    its change (its content changed since `app down`, or `named`, the paths a
    fixer's report lists). Returns the dropped paths."""
    entries = load(ad)
    if not entries:
        return []
    named = set(named)
    keep, dropped = [], []
    for e in entries:
        taken = e["path"] in named or content(wt, e["path"]) != e.get("content")
        (dropped if taken else keep).append(e)
    if dropped:
        save(ad, keep)
    return [e["path"] for e in dropped]
