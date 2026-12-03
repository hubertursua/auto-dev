"""The quality gate on the untouched code, before the plan (`autodev.py
quality-gate --base`), and what the change's own gate runs compare with it.

The base run runs every check of the profile's gate once, whole, on the code as
setup left it. It writes one report per check to <artifact-dir>/base-gate/,
keeps each check's whole output beside it (<REPORT>.txt), and records the run
in state.json's `base_gate`:

    seq, tree, result (GREEN or RED), gate (the gate's digest), setup (the
    setup commands' digest), failing, broken ({report: why}), scratch (the
    reports whose failures name only the run's own files under .auto-dev/),
    scratch_lines ({report: how many of its lines name them} when it names
    other files too), commands ({report: command}), checks ({report: the
    check's digest}), carried ({report: the seq of the base run whose result
    it carries}), cached (true when a green result was taken from the cache)

A check whose own entry, and the setup, are what the last base run on the
same tree ran is not run again: its result is carried over. A check that
changes the tree runs once more on what it wrote; it is red only when the tree
changes again, and what it wrote is put back either way, so the code stays
untouched.

A command is broken (it could not run at all, so the profile is at fault, not
the code) when it exits 126 or 127, or its output says so in a way tied to the
command itself, never to a test's own text: the shell's "not found" naming
the check's own executable, npm's `Missing script:`, Python's `No module
named <the command's tool>`, cargo's `no such subcommand`, clap's
`unrecognized subcommand`, Gradle's `Task '…' not found`, or a `usage:` line
as the output's first line.

"Fails the same way" (new_lines): a check signed off as red on the base
branch stays accepted while every line of its whole output, normalized
(line:col positions, durations, timestamps, hex addresses, temp-folder paths,
colors), is a line the base run's output also had. Fixing some old failures,
or printing them in another order, is fine. A summary line whose numbers
differ from a base line of the same shape (a total, `Tests: 5 failed`) counts
as new only when a failure count in it rose (a count next to fail, error,
problem, warning, issue, offense or violation): a count that fell, or a
total of tests run, is not a new failure.

A green result is cached per (HEAD commit, gate, setup) next to the repo's
saved profile (`<repo>.base-gate.json` beside `<repo>.yml`), when the repo
has a save path and the worktree holds nothing beyond HEAD: the next run on
the same commit takes it instead of running the gate again.
"""

import difflib
import hashlib
import json
import os
import re
import shlex
import shutil
import tempfile
from pathlib import Path

from . import state as st

BASE_DIR = "base-gate"
CACHE_SUFFIX = ".base-gate.json"
CACHE_MAX = 20  # entries kept in a repo's cache file
NEW_SHOWN = 20  # new lines a gate run records per check

# --------------------------------------------------------------- broken commands

BROKEN_CODES = (126, 127)


def command_names(command):
    """The first words of `command` that name a program or a tool (no option,
    no VAR=value before it), as file names: `python -m pytest -q` →
    [python, pytest]."""
    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    names = []
    for word in words:
        if word.startswith("-") or ("=" in word and not names):
            continue
        if not re.fullmatch(r"[\w./@+-]+", word) or word in (".", ".."):
            break
        names.append(os.path.basename(word))
        if len(names) == 3:
            break
    return names


def broken_patterns(command):
    names = command_names(command)
    if not names:
        return []
    exe = re.escape(names[0])
    tools = "|".join(re.escape(n) for n in names)
    return [
        re.compile(rf"(?:^|[\s:/]){exe}:\s*(?:command\s+)?not found\b"),
        re.compile(rf"\bcommand not found:\s*{exe}\b"),
        re.compile(rf"'?{exe}'? is not recognized as an internal or external command"),
        re.compile(r"\bMissing script:"),
        re.compile(rf"\bNo module named '?(?:{tools})'?(?:\s|$)"),
        re.compile(r"\bno such subcommand\b"),
        re.compile(r"\bunrecognized subcommand\b"),
        re.compile(r"\bTask '[^']+' not found\b"),
    ]


def broken_why(code, lines, command):
    """Why a failing check's command could not run at all, or None when it ran
    and found the code at fault."""
    if code in BROKEN_CODES:
        return f"exit {code}"
    first = next((ln.strip() for ln in lines if ln.strip()), "")
    if first.lower().startswith("usage:"):
        return f"exit {code}: {first[:160]}"
    patterns = broken_patterns(command)
    for line in lines:
        if any(p.search(line) for p in patterns):
            return f"exit {code}: {line.strip()[:160]}"
    return None


# --------------------------------------------------------------- the run's own files

PATH_RE = re.compile(r"[\w.@~+-]*(?:/[\w.@~+-]+)+|[\w@~+-][\w.@~+-]*\.[A-Za-z][A-Za-z0-9]{0,7}\b")
SCRATCH = ".auto-dev"


def own_files(lines):
    """(lines naming the run's own files under .auto-dev/, lines naming other
    files): each path-like word of the output counts."""
    own = other = 0
    for line in lines:
        paths = PATH_RE.findall(line)
        mine = [p for p in paths if f"{SCRATCH}/" in p or p.startswith(SCRATCH)]
        if mine:
            own += 1
        if len(mine) < len(paths):
            other += 1
    return own, other


# --------------------------------------------------------------- fails the same way

_TEMP = re.escape(os.path.realpath(tempfile.gettempdir()))
NORMALIZE = (
    (re.compile(r"\x1b\[[0-9;?]*[A-Za-z]"), ""),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?"
                r"(?:Z|[+-]\d{2}:?\d{2})?"), "<time>"),
    (re.compile(r"\b\d{1,2}:\d{2}:\d{2}(?:[.,]\d+)?\b"), "<time>"),
    (re.compile(r"\b0x[0-9a-fA-F]+\b"), "0x#"),
    (re.compile(rf"(?:{_TEMP}|(?:/private)?/var/folders|/tmp)/[^\s:'\"),]*"), "<tmp>"),
    (re.compile(r"\b\d+(?:\.\d+)?\s?(?:ns|µs|us|ms|s|sec|secs|seconds?|m|min|mins|"
                r"minutes?|h)\b"), "<time>"),
    (re.compile(r"(?<=[\w)\]])(?::\d+){1,2}\b"), ":#"),
    (re.compile(r"\bline \d+\b"), "line #"),
    (re.compile(r"\s+"), " "),
)
FAIL_WORDS = (r"(?:fail\w*|error\w*|problem\w*|warning\w*|issue\w*|offen[cs]e\w*|"
              r"violation\w*|broken)")
FAIL_COUNT = re.compile(rf"(\d+)\s*{FAIL_WORDS}|\b{FAIL_WORDS}\W{{0,3}}(\d+)", re.IGNORECASE)
SUMMARY = re.compile(r"(\d+)\s*(?:total|tests?|passed|pass|ok|ran|files?|suites?|checked|"
                     r"found|skipped|todo|specs?|examples?|assertions?)\b"
                     r"|\b(?:total|tests?|passed|ran|files?|suites?|summary|checked|found|"
                     r"skipped|specs?|examples?)\W{0,3}\d+", re.IGNORECASE)


def normalize(line):
    out = line
    for pattern, repl in NORMALIZE:
        out = pattern.sub(repl, out)
    return out.strip()


def shape(line):
    """A line with its numbers taken out, and a word's plural `s` with them
    (`2 problems` and `1 problem` share a shape)."""
    return re.sub(r"(?<=[a-z])s\b", "", re.sub(r"\d+", "#", line))


def fail_counts(line):
    return [int(a or b) for a, b in FAIL_COUNT.findall(line)]


def summary_line(line):
    return bool(FAIL_COUNT.search(line) or SUMMARY.search(line))


def new_lines(base_lines, lines):
    """The lines of `lines` (a check's whole output) that the base run's
    output (`base_lines`) didn't have, as module docstring says, in order,
    each once."""
    base = {normalize(ln) for ln in base_lines}
    base.discard("")
    shapes = {}
    for b in base:
        shapes.setdefault(shape(b), []).append(b)
    out, seen = [], set()
    for raw in lines:
        n = normalize(raw)
        if not n or n in base or n in seen:
            continue
        seen.add(n)
        if summary_line(n) and any(
                len(fail_counts(v)) == len(fail_counts(n))
                and all(now <= was for now, was in zip(fail_counts(n), fail_counts(v)))
                for v in shapes.get(shape(n), [])):
            continue  # a total or a count that didn't rise
        out.append(raw.rstrip())
    return out


def output_copy(ad, report):
    return Path(ad) / BASE_DIR / f"{report}.txt"


def read_lines(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None


def compare(ad, state, failing, paths):
    """For a change's gate run: ({report: its new lines}, [reports failing
    only the way they failed on the base]) for each failing report that was
    red on the untouched code and whose whole output is at `paths[report]`."""
    base = state.get("base_gate") or {}
    new, same = {}, []
    for report in failing:
        if report not in (base.get("failing") or []) or report not in paths:
            continue
        before, now = read_lines(output_copy(ad, report)), read_lines(paths[report])
        if before is None or now is None:
            continue
        found = new_lines(before, now)
        if found:
            new[report] = found[:NEW_SHOWN]
        else:
            same.append(report)
    return new, same


# --------------------------------------------------------------- keys and the cache

def digest(value):
    text = json.dumps(value, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def setup_key(state):
    return digest(state["settings"].get("setup") or [])


def cache_file(state):
    """The repo's cache file beside its saved profile, or None when the repo
    has no save path."""
    from .cmd_setup import profile_path
    found = profile_path(state["repo"]["main_checkout"]).get("save_path")
    return Path(found).with_suffix(CACHE_SUFFIX) if found else None


def cache_key(state, worktree, gate):
    """`<HEAD sha>:<gate digest>:<setup digest>`, or None when the worktree
    holds anything beyond HEAD (then the code isn't the commit's)."""
    from .proc import CommandError, git
    try:
        if git(str(worktree), "status", "--porcelain", "--untracked-files=all").strip():
            return None
        head = git(str(worktree), "rev-parse", "HEAD").strip()
    except (CommandError, OSError):
        return None
    return f"{head}:{gate}:{setup_key(state)}"


def read_cache(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def cached_green(state, worktree, gate):
    """(the cache file, its entry) when this commit's gate was green before,
    else None."""
    key = cache_key(state, worktree, gate)
    path = cache_file(state) if key else None
    if path is None:
        return None
    entry = read_cache(path).get(key)
    return (path, entry) if isinstance(entry, dict) else None


def remember_green(state, worktree, gate, tree):
    """Add this commit's green result to the cache; a cache that can't be
    written is skipped (the next run runs the gate again)."""
    key = cache_key(state, worktree, gate)
    path = cache_file(state) if key else None
    if path is None:
        return None
    data = read_cache(path)
    data[key] = {"at": st.now(), "tree": tree}
    data = dict(list(data.items())[-CACHE_MAX:])
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        return None
    return path


# --------------------------------------------------------------- the profile fix

def profile_diff(source, draft):
    """The profiler's fix as a unified diff against the profile it started
    from."""
    try:
        old = Path(source).read_text(encoding="utf-8").splitlines()
        new = Path(draft).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError, TypeError):
        return []
    return list(difflib.unified_diff(old, new, str(source), str(draft), lineterm=""))


def keep_output(src, ad, report):
    """Keep a check's whole output beside its base report."""
    target = output_copy(ad, report)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, target)
