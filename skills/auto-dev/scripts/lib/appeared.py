"""Files the running app left in the worktree.

`autodev.py app down` lists a file that appeared while the app was up (one git
would add: untracked and not ignored) under `appeared:` and leaves it where it
is: it never deletes a file it can't prove is the recipe's. It also records
each one here, in <artifact-dir>/app-appeared.json, with the session, so that
nothing takes the file for part of the change. A session nobody saw end (the
hold time passed, or the verifier died) is recorded the same way by the `app
down` or `app up` that reports it. Then:

- `verify prep` and the quality gate never mark it intent-to-add, and `verify
  prep` leaves it out of evidence/changes.diff;
- check-fresh.py leaves it out of the tree hash while git lists it as an
  untracked file (`untracked`, which it imports), so a file that appears
  during the verifier's pass, and its deletion later, never make a result
  stale;
- `commit` refuses while one is still there (`lingers`), and `next` stops and
  asks the user before it would ask for a commit; the ready-for-review gate
  shows it.

A path drops off the record once it is gone, git ignores it (and it is not in
the index), or it is at HEAD; and when it is named for the change: by a
fixer's report, in its Changed section (the user's answer at the stop goes to
the fixer). A coder or fixer whose own run rewrites it takes nothing in: the
record keeps the path, with its new content, and the stop still asks.

A recorded path must be a plain path inside the worktree: one that is
absolute, holds a `.` or `..` segment, or lies under .auto-dev/ is dropped
from the record with a warning, never read as a file the app left.

A file of its own, not state.json: `app down` runs inside the verifier, while
the orchestrator may be writing state.json for a worker that runs beside it.
"""

import json
import os
import subprocess
import sys
from pathlib import Path, PurePosixPath

from . import state as st
from . import tree_guard
from .output import CANNOT_RUN, Fail

FILE = "app-appeared.json"
SCRATCH = ".auto-dev"


def path(ad):
    return Path(ad) / FILE


def bad_path(rel):
    """Why `rel` can't be a file the app left in the worktree, or ''."""
    if not isinstance(rel, str) or not rel:
        return "not a path"
    if "\0" in rel or "\\" in rel or PurePosixPath(rel).is_absolute() or \
            (len(rel) > 1 and rel[1] == ":"):
        return "not a relative path"
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return "holds an empty, `.` or `..` segment"
    if parts[0] == SCRATCH:
        return f"lies under {SCRATCH}/"
    return ""


def read(ad):
    """(entries, dropped): the record's entries with a usable path, and a line
    for each one dropped. Raises ValueError when the file is no record."""
    try:
        text = path(ad).read_text(encoding="utf-8")
    except FileNotFoundError:
        return [], []
    data = json.loads(text)
    entries = data["files"]
    if not isinstance(entries, list):
        raise ValueError("`files` is not a list")
    kept, dropped = [], []
    for e in entries:
        why = bad_path(e.get("path")) if isinstance(e, dict) else "not an entry"
        if why:
            name = e.get("path") if isinstance(e, dict) else e
            dropped.append(f"{name if isinstance(name, str) else repr(name)}: {why}")
        else:
            kept.append(e)
    return kept, dropped


def load(ad, write=True):
    """The recorded entries ({path, session, at, content}); [] when none. An
    entry whose path is no plain worktree path is dropped (with `write`,
    from the file too), with a warning on stderr. A record that exists and
    can't be read is could-not-run: reading it as empty would let the files
    it names into a commit."""
    try:
        entries, dropped = read(ad)
    except OSError as exc:
        raise Fail(f"cannot read {path(ad)}: {exc}", CANNOT_RUN, "ERROR") from None
    except (ValueError, KeyError, TypeError) as exc:
        raise Fail(f"{path(ad)} is not a record of files the running app left ({exc}): "
                   "delete it once each file `app down` listed under appeared: is gone",
                   CANNOT_RUN, "ERROR") from None
    for line in dropped:
        print(f"warning: {path(ad)}: dropped {line}", file=sys.stderr)
    if dropped and write:
        save(ad, entries)
    return entries


def save(ad, entries):
    if not entries:
        path(ad).unlink(missing_ok=True)
        return
    st._atomic_write(path(ad), json.dumps({"files": entries}, indent=2, sort_keys=True)
                     + "\n")


def git_lines(wt, *args):
    out = subprocess.run(["git", "-C", str(wt), *args], capture_output=True,
                         env={**os.environ, "GIT_LITERAL_PATHSPECS": "1"}, check=False)
    if out.returncode != 0:
        return None
    return {p for p in out.stdout.decode("utf-8", "surrogateescape").split("\0") if p}


def untracked(wt, paths):
    """The `paths` git lists, exactly, as untracked files it would add (`git
    ls-files --others --exclude-standard`): never a folder, an index entry or
    an ignored file. check-fresh.py leaves these out of the tree hash."""
    paths = [p for p in paths if not bad_path(p)]
    if not paths:
        return set()
    found = git_lines(wt, "ls-files", "-z", "--others", "--exclude-standard", "--", *paths)
    return set(paths) & (found or set())


def staged_new(wt, paths):
    """The `paths` that are index entries (intent-to-add or staged) not at
    HEAD: a commit would take them, and git never calls them ignored."""
    paths = [p for p in paths if not bad_path(p)]
    if not paths:
        return set()
    found = git_lines(wt, "ls-files", "-z", "--cached", "--", *paths) or set()
    return {p for p in set(paths) & found if not tree_guard.at_head(wt, p)}


def lingering(wt, paths):
    """The recorded paths still there for a commit to take: an untracked file
    git would add, or an index entry not at HEAD (an intent-to-add file is
    never reported ignored, whatever the exclude files say)."""
    return untracked(wt, paths) | staged_new(wt, paths)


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
    """Add the paths `app down` (or `app up`, reporting a session nobody saw
    end) found appeared in `session`. Recording only marks a file: it is never
    deleted or restored here."""
    entries = {e["path"]: e for e in load(ad)}
    for rel in paths:
        if bad_path(rel):
            continue
        entries[rel] = {"path": rel, "session": session, "at": st.now(),
                        "content": content(wt, rel)}
    save(ad, sorted(entries.values(), key=lambda e: e["path"]))


def current(ad, wt, write=True):
    """The recorded paths still in the worktree for a commit to take; the
    others drop off the record (with `write`)."""
    entries = load(ad, write=write)
    left = lingering(wt, [e["path"] for e in entries])
    keep = [e for e in entries if e["path"] in left]
    if write and len(keep) != len(entries):
        save(ad, keep)
    return [e["path"] for e in keep]


def adopt(ad, wt, named=()):
    """After a coder's or fixer's return: drop each recorded path `named` for
    the change (the paths a fixer's report lists in its Changed section), and
    keep every other one, with the content it holds now: a file the worker's
    own run rewrote is still not part of the change, and the stop still asks.
    Returns the dropped paths."""
    entries = load(ad)
    if not entries:
        return []
    named = set(named)
    keep, dropped, moved = [], [], False
    for e in entries:
        if e["path"] in named:
            dropped.append(e)
            continue
        now = content(wt, e["path"])
        if now != e.get("content"):
            e, moved = {**e, "content": now}, True
        keep.append(e)
    if dropped or moved:
        save(ad, keep)
    return [e["path"] for e in dropped]


def exclude_file(wt):
    """The repository's local exclude file (`.git/info/exclude`, as git names
    it for this worktree): ignoring a path there changes no file of the change,
    where a .gitignore edit would make every result stale."""
    out = subprocess.run(["git", "-C", str(wt), "rev-parse", "--git-path", "info/exclude"],
                         capture_output=True, text=True, check=False)
    name = out.stdout.strip() if out.returncode == 0 else ".git/info/exclude"
    return Path(name) if Path(name).is_absolute() else Path(wt) / name


def remedy(wt, paths):
    """What the user does about the recorded files still there: the steps that
    work, an index entry's unstaging included."""
    staged = sorted(staged_new(wt, paths))
    text = ("Delete each one, or list it in the repository's local exclude file "
            f"({exclude_file(wt)}; a .gitignore edit would be part of the change and "
            "make every result stale)")
    if staged:
        text += (f". {', '.join(staged)} {'is' if len(staged) == 1 else 'are'} in the "
                 "index already, where no exclude file reaches: unstage "
                 f"{'it' if len(staged) == 1 else 'them'} first with `git -C {wt} rm "
                 f"--cached -- {' '.join(staged)}`")
    return (text + ". Then fix the run recipe so the app writes only to ignored paths "
            "or to $AUTO_DEV_RUN_DIR")
