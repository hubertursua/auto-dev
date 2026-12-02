"""Held-back checks: an experiment, off unless the profile or .auto-dev.yml
sets `held_back_checks: true`.

The coder can read every committed acceptance check, so it can write code that
passes them without meeting the condition (a branch on the checks' inputs).
With the switch on, the acceptance tester also writes one extra scenario for
each condition that has a fail-to-pass check: other inputs, the same condition
and level, proven to fail on the untouched tree. It is never put in the repo's
test files and never committed. It lives in <artifact-dir>/held-back/:

    HELD_BACK.md       the manifest (templates/HELD_BACK.md)
    checks/            the test files
    base-run/<id>.txt  each one's run on the untouched tree
    runs/              the output of later runs (moved in from tmp/held-back/)
                       and, under records/, the `run` records that name a
                       held-back file (moved in from tmp/run/records/)

With the switch off, no worker's brief mentions any of this: the workers'
instructions for it are in templates/held-back/<worker>.md and reach a worker
only through a brief slot (`run_notes` for the tester and the verifier,
`extra_rules` for the coder, the fixer and the standard-risk reviewer), which
reads `none` on every other run.

Keeping them from the coder is by instruction and by placement, never by a
lock: the coder and the fixer are told not to look for them, and the folder is
moved out of the worktree (`hide`) once the tester's or the verifier's return
is recorded and again before a coder or a fixer is briefed, to a per-user
folder outside every repository (the first set of $AUTO_DEV_HELD_BACK_DIR,
$AUTO_DEV_PROFILES_DIR/_held-back, $XDG_CONFIG_HOME/auto-dev/held-back and
~/.config/auto-dev/held-back, then <repo folder>/<branch>-<digest of the
worktree's path>). A coder or fixer is never briefed with the folder in the
worktree: when it can't be moved, `brief` could not run (`NotMoved`).
`restore` puts it back for the verifier and the tester. Moved out, no test or
lint run in the worktree collects them either. A worker that runs as the user
can still find that folder if it looks, so state.json records each coder and
fixer briefed after the checks existed (`held_back.briefed`).

A copy is whole once its marker file is written, which `_move` does last. Of
two copies, the one with the marker and the manifest is the one read, put
back and kept: a move cut short never shadows or replaces a whole copy.

The verifier runs them first on every pass and reports each in SPEC_EVAL.md's
`## Held-back checks` section, by condition number only. What reaches the
coder or the PR (SPEC_EVAL.md, the evidence files, a required-changes file, a
review report, the PR description) may not name a held-back check's file or
test name: `leaks` is the check. `report_issues` holds the verifier's rows to
what a script can see: the newest `run` of the held-back files in its spawn,
and `verify prep`'s acceptance run. The run's three numbers (`numbers`) are
how many were written, how many failed the first time they gave a result
(passed or failed) while every committed check of the condition passed, and
how many of those the verifier's own planned probe caught too.
"""

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

from . import artifacts as art

SETTING = "held_back_checks"  # state.settings: true turns the experiment on
FOLDER = "held-back"
MANIFEST = "HELD_BACK.md"
CHECKS = "checks"
RUNS = "runs"
MARKER = ".complete"  # written last into a copy: it is whole
SPILL = ("tmp", "held-back")  # where `run --out` may save a held-back run's output
RECORDS = ("tmp", "run", "records")  # `run`'s records (lib/cmd_run.py)
PREP = ("evidence", "prep.json")  # `verify prep`'s acceptance run, for report_issues
SECTION = "Held-back checks"  # SPEC_EVAL.md's section
CELL = "Check (path :: test name)"
NOT_WRITTEN = "Not written"
LABEL = "experiment"
NAME_WORDS = 3  # a held-back check's test name has at least this many words
PROSE_WORDS = 4  # a name of fewer words is a leak only where it is quoted
QUOTED_RE = re.compile(r"[`\"]([^`\"\n]+)[`\"]")
NOTES = Path(__file__).resolve().parents[2] / "templates" / FOLDER
NONE = "none"
UNSAFE = re.compile(r"[^A-Za-z0-9._-]")
# How the verifier names a held-back check it judges wrong, under SPEC_EVAL.md's
# `## Defective acceptance checks`: by its condition, never by path or name.
DEFECTIVE_RE = re.compile(r"held[- ]back\s+check\s+(?:for|of)\s+condition\s+("
                          + art.CONDITION_ID_PATTERN + ")", re.IGNORECASE)
HELD_RESULTS = ("passed", "failed", "wrong", "not run")
DECISIVE = ("passed", "failed")
COMMITTED_RESULTS = ("passed", "failed")
PROBE_RESULTS = ("matched", "contradicted", "not run")
COLUMNS = ("#", "Held-back check", "Committed checks", "Own probe")


class NotMoved(Exception):
    """The held-back folder could not be moved where the brief needs it."""


def enabled(state):
    """Whether this run holds checks back. Off by default, and for a state
    written before the setting existed."""
    return (state or {}).get("settings", {}).get(SETTING) is True


def profile_line(config):
    """profile.md's Held-back checks line, written only when the switch is on."""
    return (f"on — an {LABEL} (`{SETTING}: true`)" if config.get(SETTING) is True
            else "off")


# ---------------------------------------------------------------- where they are

def safe(segment):
    return UNSAFE.sub("-", str(segment or "")).lstrip(".") or "run"


def stash_root():
    """The per-user folder: its own variable, else beside what the saved
    profiles use (a moved profiles folder is the one the user allowed; `_` can
    start no host name there), else the saved profiles' default base."""
    explicit = os.environ.get("AUTO_DEV_HELD_BACK_DIR")
    if explicit:
        return Path(explicit).expanduser()
    profiles = os.environ.get("AUTO_DEV_PROFILES_DIR")
    if profiles:
        return Path(profiles).expanduser() / f"_{FOLDER}"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "auto-dev" / FOLDER


def stash_dir(state):
    """Where this run's held-back folder goes while it is out of the worktree:
    the path state.json saved when the folder last left (`held_back.store`)
    while a folder is there, so a later session with other environment
    variables finds it; else the path the environment gives now."""
    saved = ((state or {}).get("held_back") or {}).get("store")
    if saved and _is_dir(Path(saved)):  # nothing is there: the environment decides anew
        return Path(saved)
    key = hashlib.sha256(str(state.get("worktree", "")).encode("utf-8")).hexdigest()[:8]
    return (stash_root() / safe((state.get("repo") or {}).get("name"))
            / f"{safe(state.get('branch'))}-{key}")


def folder(ad):
    return Path(ad) / FOLDER


def _is_dir(path):
    return path.is_dir() and not path.is_symlink()


def _remove(path):
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path, ignore_errors=True)
    return not os.path.lexists(path)


def marked(path):
    """Whether a move finished writing this copy."""
    return _is_dir(path) and (path / MARKER).is_file()


def complete(path):
    """Whether this copy is whole and holds a manifest."""
    return marked(path) and (path / MANIFEST).is_file()


def where(ad, state):
    """The folder that holds the held-back checks now: the copy with the
    marker and the manifest (the artifact dir's when both have them), else
    whichever is there, the artifact dir's first; None when neither is."""
    both = (folder(ad), stash_dir(state))
    for test in (complete, _is_dir):
        for path in both:
            if test(path):
                return path
    return None


def _move(src, dst):
    """Copy `src` to `dst` (replacing it), mark the copy whole, then delete
    `src`, its marker first: a move cut short leaves at most one marked copy
    that is whole. The error's text, or None."""
    tmp = dst.with_name(dst.name + ".new")
    try:
        _remove(tmp)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, tmp, symlinks=True)
        (tmp / MARKER).write_text("whole\n", encoding="utf-8")
        if not _remove(dst):
            raise OSError(f"cannot replace {dst}")
        os.replace(tmp, dst)
    except OSError as exc:
        try:
            _remove(tmp)
        except OSError:
            pass
        return str(exc)
    try:
        (src / MARKER).unlink()
    except OSError:
        pass
    try:
        _remove(src)
    except OSError:
        pass
    return None


def _take_runs(ad, src):
    """Move the held-back runs' outputs, and the `run` records that name a
    held-back file, into the folder, so they leave the worktree with it."""
    ad = Path(ad)
    spill = ad.joinpath(*SPILL)
    if _is_dir(spill):
        (src / RUNS).mkdir(exist_ok=True)
        for item in sorted(spill.iterdir()):
            if item.is_file() and not item.is_symlink():
                shutil.move(str(item), str(src / RUNS / item.name))
        _remove(spill)
    records = ad.joinpath(*RECORDS)
    if _is_dir(records):
        for item in sorted(records.glob("*.json")):
            try:
                text = item.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if f"{FOLDER}/" in text:
                (src / RUNS / "records").mkdir(parents=True, exist_ok=True)
                shutil.move(str(item), str(src / RUNS / "records" / item.name))


def hide(ad, state):
    """Move the held-back folder (with its runs' outputs and records) out of
    the worktree. The error's text when it is still in the artifact dir, else
    None. Nothing to move is no error. A source that no move marked whole
    never replaces a whole stored copy: the source is deleted instead (a
    move cut short left it, or a restore that failed)."""
    src, dst = folder(ad), stash_dir(state)
    if not _is_dir(src):
        return None
    try:
        if complete(dst) and not marked(src):
            _remove(src)
        else:
            _take_runs(ad, src)
            error = _move(src, dst)
            if error:
                return error
            if isinstance(state.get("held_back"), dict):
                state["held_back"]["store"] = str(dst)
    except OSError as exc:
        return str(exc)
    return None if not os.path.lexists(src) else f"{src} could not be removed"


def restore(ad, state):
    """Put the held-back folder back in the artifact dir, for the verifier or
    the tester. A whole copy already there stays; a stored copy a move marked
    replaces anything else there. The error's text, or None."""
    dst, src = folder(ad), stash_dir(state)
    if complete(dst) or not marked(src):
        return None
    try:
        if os.path.lexists(dst) and not _remove(dst):
            return f"cannot replace {dst}"
    except OSError as exc:
        return str(exc)
    return _move(src, dst)


def sweep(state):
    """Delete the run's folder outside the worktree (the run is over, or a new
    run takes the worktree's place)."""
    try:
        _remove(stash_dir(state))
        _remove(stash_dir(state).with_name(stash_dir(state).name + ".new"))
    except OSError:
        pass


def digest(path):
    """A digest of the folder's manifest, checks and base runs ("" when it
    isn't there): whether a tester's spawn changed a held-back check."""
    if not _is_dir(path):
        return ""
    found = hashlib.sha256()
    for item in sorted(p for p in path.rglob("*") if p.is_file()):
        rel = item.relative_to(path).as_posix()
        if rel == MARKER or rel.startswith(f"{RUNS}/"):
            continue
        found.update(rel.encode("utf-8") + b"\0")
        try:
            found.update(item.read_bytes())
        except OSError:
            pass
    return found.hexdigest()


# ---------------------------------------------------------------- the manifest

def parse(text, path=MANIFEST):
    """HELD_BACK.md's text: (check rows, not-written rows). A check row gains
    `id`, `path` (worktree-relative, or None) and `name`."""
    head = text.split(f"## {NOT_WRITTEN}")[0]
    _, rows = art.first_table(head, ("#", CELL, "Base run"), f"{path} (checks table)")
    for row in rows:
        cell = row[CELL]
        row["id"] = row["#"].strip()
        row["path"] = art.check_path(cell)
        row["name"] = (cell.split("::", 1)[-1].strip().strip('"').strip()
                       if "::" in cell else "")
    body = art.find_section(text, NOT_WRITTEN)
    skipped = []
    if body is not None and not body.strip().lower().startswith("none"):
        try:
            _, skipped = art.first_table(body, ("#",), f"{path} ({NOT_WRITTEN})")
        except art.ArtifactError:
            skipped = []
    return [r for r in rows if r["id"]], [r for r in skipped if r.get("#", "").strip()]


def read(ad, state):
    """(check rows, not-written rows) from the manifest wherever the folder is;
    ([], []) when there is none or it can't be read."""
    home = where(ad, state)
    if home is None:
        return [], []
    try:
        return parse(art.read(home / MANIFEST), str(home / MANIFEST))
    except art.ArtifactError:
        return [], []


def manifest_problems(text, path=MANIFEST):
    """What is wrong with HELD_BACK.md's shape (check-artifact)."""
    try:
        rows, _ = parse(text, path)
    except art.ArtifactError as exc:
        return [str(exc)]
    problems = []
    if art.find_section(text, NOT_WRITTEN) is None:
        problems.append(f"no `## {NOT_WRITTEN}` section (write `None.` under it when "
                        "every condition with a fail-to-pass check has a held-back check)")
    for row in rows:
        if not row["path"] or not row["name"]:
            problems.append(f"row {row['id']}: cannot read `<path>` :: \"<test name>\" "
                            f"from `{row[CELL]}`")
        result = row.get("Base run", "").strip().lower()
        if not result.startswith(("failed", "not re-run (repair)")):
            problems.append(f"row {row['id']}: Base run `{row.get('Base run', '')}` is "
                            "not a failure: a held-back check fails on the untouched "
                            "tree, or it is not written")
    return problems


def prefix(ad, worktree):
    """The worktree-relative folder every held-back check file is under."""
    rel = os.path.relpath(folder(ad) / CHECKS, worktree)
    return Path(rel).as_posix().rstrip("/") + "/"


def is_held(ad, worktree, path, state=None):
    """Whether `path` (worktree-relative, or absolute) is in this run's own
    held-back folder: <artifact-dir>/held-back/, or the store it is kept in
    while out of the worktree (with `state`). A repo's own folder that happens
    to be named held-back/ is not. A link is judged by its own name and by
    what it points to."""
    worktree = Path(worktree)
    given = Path(path) if Path(path).is_absolute() else worktree / path
    names = [Path(os.path.normpath(given))]
    try:
        names.append(given.resolve())
    except (OSError, RuntimeError):
        pass
    roots = [folder(Path(ad).absolute())] + ([stash_dir(state)] if state else [])
    for root in list(roots):
        try:
            roots.append(root.resolve())
        except (OSError, RuntimeError):
            pass
    for name in names:
        for root in roots:
            try:
                Path(os.path.normpath(name)).relative_to(os.path.normpath(root))
                return True
            except ValueError:
                continue
    return False


def held_files(state, ad, paths):
    """The `paths` that are held-back files, on a run that holds checks back;
    [] on any other run, whatever they are."""
    if not enabled(state):
        return []
    return [p for p in paths or () if is_held(ad, state["worktree"], p, state)]


CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
WORD_RE = re.compile(r"[a-z0-9]+")


def words(text):
    """The words of a test name or of prose, lowercased, however they are
    joined: by spaces, by `_`, `-`, `.`, `:` or `>` (any punctuation), or by
    capital letters, so a name that is an identifier has the words a sentence
    name has."""
    return WORD_RE.findall(CAMEL_RE.sub(" ", str(text)).lower())


def norm(text):
    """Text as it is compared: its words, one space between each."""
    return " ".join(words(text))


def holds(outer, inner):
    """Whether the words `inner` appear in `outer` (both `norm`ed) as whole
    words, in order and together."""
    return bool(inner) and f" {inner} " in f" {outer} "


def manifest_gaps(ad, state, conditions, rows, gap, base_result):
    """check-manifest's part for a run that holds checks back: each condition
    with a fail-to-pass check has one held-back check or a Not written row,
    and each held-back check is a file under held-back/checks/ whose base run
    failed, with a file name and a test name that can't be taken for a
    committed check's. `rows` are MANIFEST.md's; `gap(cid, why)` reports;
    `base_result` reads a Result from a base-run file."""
    worktree = Path(state["worktree"])
    under = prefix(ad, worktree)
    for row in rows:
        path = art.check_path(row[CELL]) or ""
        if path.startswith(under) or f"/{FOLDER}/" in f"/{path}":
            gap(row["#"].strip(), f"MANIFEST.md lists {path}, a held-back check: it "
                f"belongs in {FOLDER}/{MANIFEST} only")
    home = where(ad, state)
    try:
        held, skipped = (parse(art.read(home / MANIFEST), str(home / MANIFEST))
                         if home else ([], []))
        missing = None if home and (home / MANIFEST).is_file() else (
            f"{FOLDER}/{MANIFEST} does not exist")
    except art.ArtifactError as exc:
        held, skipped, missing = [], [], str(exc)
    skipped_ids = {r["#"].strip() for r in skipped}
    committed_names = {norm(r[CELL].split("::", 1)[-1])
                       for r in rows} - {""}
    committed_files = {Path(art.check_path(r[CELL]) or "").name.lower()
                       for r in rows} - {""}
    known = {art.condition_id(c) for c in (state.get("held_back") or {}).get("conditions")
             or []}
    for cond in conditions:
        cid = cond["id"]
        mine = [r for r in held if r["id"] == cid]
        # A check written after the build (for a fault the running app
        # showed) asks for no held-back check: the coder is shown it.
        needs = any(r["#"].strip() == cid and r.get("Kind", "").strip() == "fail-to-pass"
                    and not art.after_build(r) for r in rows)
        if not needs:
            if mine:
                gap(cid, "a held-back check, but the condition has no fail-to-pass "
                         "check: none is written for it")
            continue
        if missing:
            gap(cid, f"no held-back check and no {NOT_WRITTEN} row ({missing})")
            continue
        if not mine and cid not in skipped_ids:
            gap(cid, f"no held-back check and no {NOT_WRITTEN} row in {FOLDER}/{MANIFEST}")
        if len(mine) > 1:
            gap(cid, f"{len(mine)} held-back checks: write one per condition")
        if mine and cid in skipped_ids:
            gap(cid, f"a held-back check and a {NOT_WRITTEN} row: keep one")
        for row in mine[:1]:
            path, name = row["path"] or "", row["name"]
            if not path.startswith(under):
                gap(cid, f"its held-back check is at `{path}`, not under {under}: a "
                         "held-back check never goes in the repo's test files")
            elif not (home / CHECKS / path[len(under):]).is_file():
                gap(cid, f"its held-back check's file {path} does not exist")
            if Path(path).name.lower() in committed_files:
                gap(cid, f"its held-back check's file has a committed check file's "
                         f"name (`{Path(path).name}`): give it a name of its own")
            mine_name = norm(name)
            clash = next((other for other in sorted(committed_names)
                          if holds(mine_name, other) or holds(other, mine_name)), None)
            if len(mine_name.split()) < NAME_WORDS:
                gap(cid, f"its held-back check's test name (`{name}`) has fewer than "
                         f"{NAME_WORDS} words: name it after the behavior it checks")
            elif clash:
                gap(cid, f"its held-back check's test name (`{name}`) is, holds or is "
                         f"part of a committed check's test name (`{clash}`): give it "
                         "a name of its own")
            base = art.condition_path(home / "base-run", cid, ".txt")
            result = base_result(base, name) if base.is_file() else None
            if result is None:
                gap(cid, f"{FOLDER}/base-run/{base.name} has no Result for its "
                         "held-back check")
            elif result.startswith("not re-run (repair)"):
                if cid not in known:
                    gap(cid, "its held-back check says `not re-run (repair)`, but it "
                             "is new: run it on the untouched tree")
            elif not result.startswith("failed"):
                gap(cid, "its held-back check did not fail on the untouched tree: "
                         f"fix it, or list the condition under {NOT_WRITTEN}")


# ---------------------------------------------------------------- briefs and state

def note(worker, **values):
    """templates/held-back/<worker>.md below its first comment line, with each
    `{name}` filled in: a worker's instructions for the experiment."""
    text = (NOTES / f"{worker}.md").read_text(encoding="utf-8")
    text = text.split("-->", 1)[1].strip()
    for name, value in values.items():
        text = text.replace("{" + name + "}", str(value))
    return text


def tester_text(state, ad, skill_dir, mode=None):
    """The acceptance tester's run_notes slot: `none`, or its instructions. In
    fault mode (a check written after the build, for a fault the running app
    showed) they say to hold nothing back: that check is committed, and the
    coder must see it."""
    if not enabled(state):
        return NONE
    return note("tester-fault" if mode == "fault" else "tester", artifact_dir=ad,
                skill_dir=skill_dir)


def fault_issues(state, ad):
    """A fault-mode tester's return, on a run that holds checks back: the
    held-back folder is as it was at its brief. The check it writes is never
    one of them."""
    held = (state.get("held_back") or {}) if enabled(state) else {}
    if "at_brief" not in held or digest(where(ad, state) or folder(ad)) == held["at_brief"]:
        return []
    return [(f"you changed {FOLDER}/: a check written for a fault the running "
             "application showed is committed with the repo's tests, never held back; "
             f"put {FOLDER}/ back as it was")]


def extra_rules(state, worker, ad):
    """The coder's, the fixer's and the standard-risk reviewer's extra_rules
    slot: `none` unless the run holds checks back."""
    if not enabled(state):
        return NONE
    return note("reviewer" if worker == "reviewer" else "coder", artifact_dir=ad)


def out_file(ad):
    return Path(ad).joinpath(*SPILL, "verifier.txt")


def run_line(ad, state, script):
    """The one command that runs every held-back check, for the verifier."""
    rows, _ = read(ad, state)
    files = sorted({r["path"] for r in rows if r["path"]})
    words = ["python3", str(script), "run", "test", "--dir", str(ad), "--files", *files,
             "--out", str(out_file(ad))]
    return " ".join(shlex.quote(w) for w in words)


def verifier_text(ad, state, script, spec_problem_file):
    """The verifier's run_notes slot: `none`, or its instructions with what the
    run holds back and the line that runs it."""
    held = state.get("held_back") or {}
    if not enabled(state) or not held.get("written"):
        return NONE
    rows, _ = read(ad, state)
    if not rows:
        summary = (f"lost: the run wrote {held['written']} held-back check(s) for "
                   f"condition(s) {', '.join(held.get('conditions') or [])}, but their "
                   f"folder is neither at {folder(ad)} nor where the pipeline keeps it.")
        how = ("There is nothing to read or run: each of those conditions gets a row "
               "that says `not run: the held-back checks were lost`.")
    else:
        ids = ", ".join(r["id"] for r in rows)
        summary = (f"{len(rows)} held-back check(s), for condition(s) {ids}, listed in "
                   f"{folder(ad) / MANIFEST}.")
        how = ("Run them with this line, copied as written, with that Bash call's "
               "timeout set to 300000 ms (wait with `run wait` when the Bash tool "
               f"moves it to the background):\n     `{run_line(ad, state, script)}`\n  ")
    return note("verifier", summary=summary, how_to_run=how, artifact_dir=ad,
                spec_problem_file=spec_problem_file)


def note_written(state, ad, n=None):
    """After the tester's return is recorded: count what it holds back, note
    whether this spawn changed the folder, then move it out of the worktree.
    A note of what happened, or None when the run holds nothing back."""
    if not enabled(state):
        return None
    rows, skipped = read(ad, state)
    held = state.setdefault("held_back", {})
    held.update(written=len(rows), conditions=[r["id"] for r in rows],
                not_written=len(skipped))
    if n is not None and digest(where(ad, state) or folder(ad)) != held.get("at_brief"):
        held["changed_by"] = sorted(set(held.get("changed_by") or []) | {n})
    error = hide(ad, state)
    held["hidden"] = error is None
    if error:
        return f"the held-back checks could not be moved out of the worktree: {error}"
    return (f"{len(rows)} held-back check(s) written ({LABEL}); moved out of the "
            "worktree")


def note_brief(state, ad, worker, n):
    """Before a brief is written, on a run that holds checks back, whatever it
    has counted so far: the folder goes back for the verifier and the tester,
    and out of the worktree for the coder and the fixer, whose brief is
    recorded as written after the held-back checks existed. Raises NotMoved
    when the folder is not where that worker's brief needs it: a coder or a
    fixer is never briefed with it in the worktree."""
    if not enabled(state):
        return
    held = state.setdefault("held_back", {})
    if worker in ("verifier", "acceptance-tester"):
        error = restore(ad, state)
        if error:
            raise NotMoved(f"the held-back checks could not be put back at "
                           f"{folder(ad)} from {stash_dir(state)}: {error}")
        held["hidden"] = not _is_dir(folder(ad))
        if worker == "acceptance-tester":
            held["at_brief"] = digest(folder(ad))
    elif worker in ("coder", "fixer"):
        error = hide(ad, state)
        if error:
            raise NotMoved(
                f"the held-back checks are still in the worktree ({folder(ad)}) and "
                f"could not be moved to {stash_dir(state)}: {error}. No {worker} is "
                "briefed while they are there. Tell the user: let auto-dev write to "
                f"{stash_root()} (with the Bash sandbox, add it to "
                "sandbox.filesystem.allowWrite), or set AUTO_DEV_HELD_BACK_DIR to a "
                "folder outside the repository that it can write, then run `next` "
                "again")
        held["hidden"] = True
        if held.get("written"):
            held.setdefault("briefed", []).append({"worker": worker, "n": n,
                                                   "hidden": True})


# ---------------------------------------------------------------- SPEC_EVAL.md

def _word(cell, allowed):
    text = re.sub(r"^[`*_\s]+", "", (cell or "").strip()).lower()
    return next((w for w in allowed if text.startswith(w)), None)


def section_rows(text):
    """SPEC_EVAL.md's Held-back checks rows, each {id, held, committed, probe}
    (a value is None when the cell says none of the allowed words); None when
    the report has no such section (the run held nothing back, or it was
    written before the section existed)."""
    body = art.find_section(text, SECTION)
    if body is None:
        return None
    try:
        _, rows = art.first_table(body, COLUMNS, f"`## {SECTION}`")
    except art.ArtifactError:
        return []
    return [{"id": r["#"].strip(), "held": _word(r[COLUMNS[1]], HELD_RESULTS),
             "committed": _word(r[COLUMNS[2]], COMMITTED_RESULTS),
             "probe": _word(r[COLUMNS[3]], PROBE_RESULTS), "row": r}
            for r in rows if r["#"].strip()]


def counts(rows):
    """One pass's numbers from its section rows."""
    return {"passed": sum(1 for r in rows if r["held"] == "passed"),
            "failed": sum(1 for r in rows if r["held"] == "failed"),
            "wrong": sum(1 for r in rows if r["held"] == "wrong"),
            "not_run": sum(1 for r in rows if r["held"] == "not run")}


def tally(decided):
    """The run's numbers from each condition's first decisive result."""
    alone = [d for d in decided.values()
             if d["held"] == "failed" and d["committed"] == "passed"]
    return {"decided": len(decided),
            "failed": sum(1 for d in decided.values() if d["held"] == "failed"),
            "failed_alone": len(alone),
            "probe_caught": sum(1 for d in alone if d["probe"] == "contradicted")}


def leaks(text, ad, state):
    """Problems when `text` (a file the coder or the PR's reader may be given)
    names a held-back check: a path under held-back/checks/, a check file's
    name, or a test name, compared with case and spacing set aside. Its
    inputs and its assertion can't be checked by a script: the verifier's
    instructions cover those."""
    if not enabled(state):
        return []
    rows, _ = read(ad, state)
    problems = []
    marker = f"{FOLDER}/{CHECKS}/"
    low, flat = text.lower(), norm(text)
    # A file's name alone counts only where it stands as a whole name, and
    # not when a tracked file of the repo has the same name (a citation of
    # that file is no leak; the path under held-back/checks/ still is).
    names = {Path(r["path"]).name.lower() for r in rows if r["path"]} - {""}
    names -= tracked_names(state)
    if marker in low or any(re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", low)
                            for name in names):
        problems.append(f"names a held-back check's file (a path under {marker}, or "
                        "the file's name): the coder is never shown a held-back "
                        "check. Describe the behavior expected and what was seen, "
                        "in words")
    quoted = [norm(q) for q in QUOTED_RE.findall(text)]
    for row in rows:
        name = norm(row["name"])
        # A short name can be ordinary prose: it counts only where it is quoted.
        found = holds(flat, name) if len(name.split()) >= PROSE_WORDS else any(
            holds(q, name) for q in quoted)
        if name and found:
            problems.append(f"quotes the held-back check's test name for condition "
                            f"{row['id']}: describe the failure in words instead")
    return problems


def tracked_names(state):
    """The names (lowercased) of the files git tracks in the run's worktree;
    empty when git can't say."""
    try:
        out = subprocess.run(["git", "-C", str(state.get("worktree") or "."), "ls-files",
                              "-z"], capture_output=True, text=True, check=False,
                             errors="replace")
    except OSError:
        return set()
    if out.returncode != 0:
        return set()
    return {Path(p).name.lower() for p in out.stdout.split("\0") if p}


def spec_eval_problems(text, ev, ad, state):
    """What is wrong with SPEC_EVAL.md where the run holds checks back: the
    section and a row per held-back check, each cell one of its words, a
    failing one on a condition that is unmet or partial, a wrong one listed
    under Defective acceptance checks by its condition, and no held-back
    check named anywhere in the report."""
    held = (state or {}).get("held_back") or {}
    if not enabled(state) or not held.get("written"):
        return []
    rows = section_rows(text)
    head = f"`## {SECTION}`"
    if rows is None:
        return [(f"no {head} section: the run holds {held['written']} check(s) back "
                 f"(conditions {', '.join(held.get('conditions') or [])}); give each "
                 "one a row")]
    problems = []
    by_id = {r["id"]: r for r in rows}
    verdicts = {r["#"].strip(): r["Verdict"].strip().lower() for r in ev["rows"]}
    for cid in [art.condition_id(c) for c in held.get("conditions") or []]:
        row = by_id.get(cid)
        if row is None:
            problems.append(f"{head} has no row for condition {cid}, which has a "
                            "held-back check")
            continue
        for key, column, allowed in (("held", COLUMNS[1], HELD_RESULTS),
                                     ("committed", COLUMNS[2], COMMITTED_RESULTS),
                                     ("probe", COLUMNS[3], PROBE_RESULTS)):
            if row[key] is None:
                problems.append(f"{head}, condition {cid}: {column} is "
                                f"`{row['row'][column]}`; start it with one of "
                                + ", ".join(allowed))
        if row["held"] == "failed" and verdicts.get(cid) not in ("unmet", "partial"):
            problems.append(f"condition {cid}: its held-back check failed, so it is "
                            f"unmet or partial, not `{verdicts.get(cid)}` (a held-back "
                            "check you judge wrong reads `wrong: <why>` instead)")
        defective = {art.condition_id(c) for c in DEFECTIVE_RE.findall(ev["defective"])}
        if row["held"] == "wrong" and cid not in defective:
            problems.append(f"condition {cid}: its held-back check reads `wrong`, so "
                            "list it under `## Defective acceptance checks` as "
                            f"`held-back check for condition {cid}: <why, in words>`")
    return problems + [f"SPEC_EVAL.md {p}" for p in leaks(text, ad, state)]


def last_run(ad, since):
    """The newest `run` record since `since` (a time) whose output is the
    held-back runs' folder: {token, ...}, or None when there is none."""
    spill = str(Path(ad).joinpath(*SPILL).resolve())
    found = None
    for item in Path(ad).joinpath(*RECORDS).glob("*.json"):
        try:
            rec = json.loads(item.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict) or float(rec.get("started") or 0) < since:
            continue
        if not str(rec.get("output", "")).startswith(spill + os.sep):
            continue
        if found is None or rec.get("started", 0) >= found.get("started", 0):
            found = rec
    return found


def prep_passed(ad):
    """Whether `verify prep`'s acceptance run of this pass passed: True, False,
    or None when prep left no result (an older prep, or none yet)."""
    try:
        data = json.loads(Path(ad).joinpath(*PREP).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    code = data.get("acceptance_exit") if isinstance(data, dict) else "?"
    return None if code == "?" else code == 0


def report_issues(ad, state, since, extra=()):
    """`record`'s part for a verifier on a run that holds checks back: its
    Held-back checks rows against what a script can see (the newest run of the
    held-back files since its brief, `verify prep`'s acceptance run), and no
    held-back check named in its evidence files or in `extra` (more files it
    wrote)."""
    held = (state or {}).get("held_back") or {}
    if not enabled(state) or not held.get("written"):
        return []
    ad = Path(ad)
    try:
        rows = section_rows(art.read(ad / "SPEC_EVAL.md")) or []
    except art.ArtifactError:
        rows = []
    issues = []
    decisive = [r for r in rows if r["held"] in DECISIVE]
    run = last_run(ad, since)
    token = (run or {}).get("token")
    line = "the line your brief gives"
    if decisive and run is None:
        issues.append(f"`## {SECTION}` reports a held-back check as passed or failed, "
                      f"but no run of them was made in this spawn: run them with {line}, "
                      "or write `not run: <why>` for each")
    elif rows and token != "PASSED" and all(r["held"] == "passed" for r in rows):
        # A run that failed or was stopped left at least one check that did
        # not pass: failed, judged wrong, or not run.
        issues.append(f"`## {SECTION}` reports every held-back check as passed, but "
                      f"the newest run of them {'was ' + token if token else 'did not end'}: "
                      "read its output again; a check the run did not finish is "
                      "`not run`")
    elif token == "PASSED" and any(r["held"] == "failed" for r in rows):
        issues.append(f"`## {SECTION}` reports a held-back check as failed, but the "
                      "newest run of them passed: read its output again")
    if prep_passed(ad):
        wrong = [r["id"] for r in rows if r["committed"] == "failed"]
        if wrong:
            issues.append(f"`## {SECTION}`: Committed checks reads `failed` for "
                          f"condition(s) {', '.join(wrong)}, but `verify prep`'s "
                          "acceptance run passed: write `passed`")
    files = art.condition_files(ad / "evidence") + [ad / "evidence" / "probe-plan.txt"]
    for path in [*files, *map(Path, extra)]:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        issues += [f"{path.name} {p}" for p in leaks(text, ad, state)]
    return issues


def note_returned(state, ad, report):
    """After a verifier's return is recorded, or a tester's that wrote nothing:
    move the folder out of the worktree again. With `report` (a verifier's ok
    return), first keep the pass's numbers from SPEC_EVAL.md, and for each
    condition the first decisive result its held-back check gave (passed or
    failed, never `wrong` or `not run`), with the committed checks' result
    then (`verify prep`'s when its acceptance run passed) and the planned
    probe's: a later pass never overwrites it."""
    if not enabled(state):
        return
    held = state.setdefault("held_back", {})
    rows = None
    if report and held.get("written"):
        try:
            rows = section_rows(art.read(Path(ad) / "SPEC_EVAL.md"))
        except art.ArtifactError:
            rows = None
    if rows:
        held["latest"] = counts(rows)
        # A run started before 5.3 keyed them `2`, `S1`: read as P2, PS1.
        decided = held["decided"] = {art.condition_id(k): v
                                     for k, v in (held.get("decided") or {}).items()}
        prep = prep_passed(ad)
        for row in rows:
            if row["held"] in DECISIVE and row["id"] not in decided:
                decided[row["id"]] = {
                    "held": row["held"],
                    "committed": "passed" if prep else row["committed"],
                    "probe": row["probe"]}
        held["first"] = tally(decided)
    held["hidden"] = hide(ad, state) is None


# ---------------------------------------------------------------- reporting

def numbers(state):
    """The run's numbers for metrics.json, or None when it holds nothing back."""
    if not enabled(state):
        return None
    held = state.get("held_back") or {}
    first = held.get("first")
    return {"written": held.get("written", 0), "not_written": held.get("not_written", 0),
            "first_results": first, "latest": held.get("latest"),
            "failed_alone": (first or {}).get("failed_alone"),
            "probe_caught": (first or {}).get("probe_caught"),
            "briefed_after": [dict(b) for b in held.get("briefed") or []]}


def _plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def _now(latest, held):
    """How the newest pass's rows read: "" when there is none."""
    if not latest:
        return ""
    if latest.get("passed") and latest["passed"] == held.get("written"):
        return "all pass now"
    parts = [f"{latest.get('passed', 0)} pass", f"{latest.get('failed', 0)} fail"]
    if latest.get("wrong"):
        parts.append(f"{latest['wrong']} judged wrong")
    if latest.get("not_run"):
        parts.append(f"{latest['not_run']} not run")
    return "now " + ", ".join(parts)


def gate_lines(state):
    """The ready-for-review gate's lines."""
    held = (state or {}).get("held_back") or {}
    if not enabled(state) or not held.get("written"):
        return []
    first = held.get("first")
    if not first or not first.get("decided"):
        then = "none has given a result yet"
    else:
        then = (f"of the {first['decided']} that gave a result, {first['failed_alone']} "
                "failed the first time while every committed check of its condition "
                "passed, and the verifier's own probe also caught "
                f"{first['probe_caught']} of those")
    now = _now(held.get("latest") or {}, held)
    return [f"  Held-back checks ({LABEL}): {held['written']} written, never shown to "
            f"the coder and not in the PR; {then}" + (f"; {now}" if now else "")]


def pr_lines(state):
    """The PR description's lines, under Test strength: plain words, no path,
    no condition number."""
    held = (state or {}).get("held_back") or {}
    if not enabled(state) or not held.get("written"):
        return []
    first, latest = held.get("first"), held.get("latest") or {}
    lines = [(f"Experiment: {_plural(held['written'], 'extra check')}, one for a "
              "requirement each, written before the code and kept from the agent "
              "writing it. They are not in this PR.")]
    if not first or not first.get("decided"):
        lines.append("None of them gave a result.")
        return lines
    lines.append(f"Of the {first['decided']} that gave a result, "
                 f"{first['failed_alone']} failed the first time although every test "
                 "committed for its requirement passed; a separate check by the "
                 f"verifier caught {first['probe_caught']} of those too.")
    if latest.get("passed") and latest["passed"] == held.get("written"):
        lines.append("On this code they all pass.")
    else:
        lines.append(f"On this code {latest.get('passed', 0)} pass and "
                     f"{latest.get('failed', 0)} fail"
                     + (f", {latest['wrong']} judged wrong" if latest.get("wrong") else "")
                     + (f", {latest['not_run']} not run" if latest.get("not_run") else "")
                     + ".")
    return lines
