"""Instructions on demand: the parts of a worker's instructions that only some
spawns need.

A worker's agent file (agents/<worker>.md) is its system prompt, sent on every
spawn. It holds what every spawn needs. Instructions for one mode, or for a
step the run's settings turn off, live in templates/instructions/<worker>/
<part>.md, moved there word for word. The agent file marks where each goes
with a line that holds only its slot (`{{part_<name>}}`); a part may mark a
part of its own the same way. `autodev.py brief` fills the slot with the part
in full, everything below its first-line comment, when the spawn needs it,
and with `none` when it doesn't, so the worker has it in the one file it reads
first. Which part applies is a fact the script knows (the mode, the run's
settings): the worker never chooses what to load.

PARTS is the table: each entry names the worker, the part file, the slot that
carries it and when it applies. tools/check-repo.py checks that every part
file is in it and every part it names exists, and that a part's slots are
slots `brief` knows for that worker.
"""

import re
import textwrap
from collections import namedtuple
from pathlib import Path

DIR = Path(__file__).resolve().parents[2] / "templates" / "instructions"
NONE = "none"
PREFIX = "part_"  # every part slot starts so
# A line that holds only a part's slot: where the part goes.
LINE_RE = re.compile(r"^[ \t]*\{\{(part_[a-z_]+)\}\}[ \t]*$", re.MULTILINE)

# What a part's `applies` reads: the spawn's mode (--mode), the caller's
# --set values, and, on a run, its state and artifact dir.
Spawn = namedtuple("Spawn", "mode sets state ad")
Part = namedtuple("Part", "worker name slot applies")


def _mutation_on(s):
    from . import state as st
    return st.mutation_cap(s.state) > 0


def _old_code_on(s):
    from . import old_code
    return old_code.enabled(s.state)


def _recipe_on(s):
    from . import recipe
    return not recipe.brief_text(s.state, s.ad).startswith(NONE)


def _recheck(s):
    # With mutation on, a set may already be there (an earlier job's, or this
    # job's own run before a fix): the part says how to keep it.
    return _mutation_on(s)


def _given(slot):
    """A part for a correction that carries `slot` (red CI's checks, the PR's
    comments file): set by `next`, never by the worker."""
    return lambda s: str(s.sets.get(slot) or NONE).strip() != NONE


def _sensitive(s):
    """A high-risk run whose change touches sensitive paths: PLAN.md has
    Security/Compliance criteria (the planner writes them only for a
    sensitive path), or the risk re-check found a sensitive path or word in
    the build's diff (cmd_next.risk_recheck)."""
    if not s.state or not s.state.get("high_risk"):
        return False
    why = (s.state.get("risk_recheck") or {}).get("why") or []
    if any(w.startswith(("it touches ", "it adds lines naming a sensitive area"))
           for w in why):
        return True
    from . import artifacts as art
    from . import cmd_checks
    try:
        return bool(cmd_checks.security_criteria(s.ad))
    except (art.ArtifactError, TypeError):  # no PLAN.md to read: none named
        return False


PARTS = (
    Part("acceptance-tester", "repair", "part_mode", lambda s: s.mode == "repair"),
    Part("coder", "old-code", "part_old_code", _old_code_on),
    Part("coder", "mutation", "part_mutation", _mutation_on),
    Part("coder", "mutation-recheck", "part_mutation_recheck", _recheck),
    Part("coder", "running-system", "part_running_system", _recipe_on),
    Part("coder", "ci", "part_ci", _given("failing")),
    Part("coder", "comments", "part_comments", _given("comments")),
    Part("reviewer", "sensitive", "part_sensitive", _sensitive),
)


def path(part):
    return DIR / part.worker / f"{part.name}.md"


def text(part):
    """The part as written, everything below its first-line comment."""
    raw = path(part).read_text(encoding="utf-8")
    return raw.split("-->", 1)[1].lstrip("\n") if raw.startswith("<!--") else raw


def parts(worker, slot=None):
    return [p for p in PARTS if p.worker == worker and (slot is None or p.slot == slot)]


def slots(worker):
    return {p.slot for p in parts(worker)}


def expand(worker, base):
    """`base` with every part that could go there placed after its slot line,
    the slot line kept (so a scan of the result finds every slot a spawn of the
    worker may use, the parts' own included)."""
    def place(match):
        found = [text(p).rstrip("\n") for p in parts(worker, match.group(1))]
        return "\n".join([match.group(0)] + [expand(worker, t) for t in found])
    return LINE_RE.sub(place, base)


def values(worker, mode, sets, state, ad):
    """Each part slot's value for this spawn: the part, unindented, when it
    applies, else `none`."""
    spawn = Spawn(mode, sets or {}, state, ad)
    out = {}
    for part in parts(worker):
        if part.applies(spawn):
            out[part.slot] = textwrap.dedent(text(part)).strip("\n")
        else:
            out.setdefault(part.slot, NONE)
    return out
