"""The run's state: `.auto-dev/state.json`, written only by autodev.py.

`WORK_LOG.md` is generated from it after every write, for people to read.
Nothing parses the generated file; it keeps the 3.x ledger's layout so
`autodev.py resume` can still recognize a 3.x run (WORK_LOG.md, no state.json).
"""

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = 6  # 6.0: a 5.x run (schema 5) or a 4.x one (schema 4) can't resume on it
OLD_SCHEMAS = {4: "4.x", 5: "5.x"}  # the release line an older schema belongs to
STATE_FILE = "state.json"
LEDGER = "WORK_LOG.md"

PHASES = ((1, "Setup"), (2, "Plan"), (3, "Tests"), (4, "Build"), (5, "Gate"),
          (6, "Ship"))
PHASE_NAMES = dict(PHASES)
# The run goes straight through in one session. Its phases fall in three
# stages, each with the runbook the orchestrator reads as the run enters it
# (references/<stage>.md).
STAGES = {1: "plan", 2: "plan", 3: "plan", 4: "build", 5: "build", 6: "ship"}
STAGE_NAMES = {"plan": "Plan", "build": "Build", "ship": "Ship"}

# `held` pauses the run where it is (resuming re-fires the gate that held it, or
# for Phase 1 a failed setup, which `next` runs again after `resume`);
# `stopped` ends it (nothing resumes on its own).
STATUSES = ("pending", "in-progress", "done", "n/a", "held", "stopped")
COMPLETE = ("done", "n/a")
# How each status reads in the generated ledger, which keeps the 3.x words.
LEDGER_STATUS = {"held": "blocked", "stopped": "blocked"}


class StateError(Exception):
    """state.json is missing, unreadable, or not this version's state."""


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def new_state(task, repo, worktree, branch, settings, budget_total):
    """A fresh state for a run whose worktree was just created."""
    return {
        "schema": SCHEMA,
        "created": now(),
        "task": task,          # text, ticket, ticket_url, ask
        "repo": repo,          # name, main_checkout, base, prefix
        "worktree": str(worktree),
        "branch": branch,
        "artifact_dir": str(Path(worktree) / ".auto-dev"),
        "size": None,          # FITS | OVERSIZED, from the planner
        "high_risk": None,     # True | False: the planner's tier, raised by the critic or the diff
        "phases": {str(n): {"status": "pending", "notes": ""} for n, _ in PHASES},
        "gates": [],           # {gate, choice, reason, at, asked: when `next` asked it}
        "notes": [],           # decisions and assumptions, {text, at}
        "budget": {"total": budget_total, "remaining": budget_total, "spends": []},
        "settings": settings,  # ci, ci_timeout, mutation_max, post_plan_gate, ...
        "init": {"setup": "pending"},
        "phase6": {},
        "events": 0,           # bumped on every write; `seq` stamps order events
        "stage": "plan",       # the stage whose runbook the orchestrator has read
    }


MUTATION_MAX, MUTATION_STANDARD_MAX = 20, 3  # the caps' defaults (.auto-dev.yml `mutation`)


def mutation_cap(state):
    """The most mutants this run's verifier keeps across its passes; 0 is off.
    A high-risk run gets `mutation.max`; a standard-risk run gets
    `mutation.standard_max`, never more than `mutation.max`, whose 0 turns
    mutation off on every run. A state written before 5.2 has no standard
    cap: it gets the default."""
    s = state["settings"]
    cap = int(s.get("mutation_max", MUTATION_MAX) or 0)
    if not cap or state.get("high_risk"):
        return cap
    return min(cap, int(s.get("mutation_standard_max", MUTATION_STANDARD_MAX) or 0))


def seq(state):
    """The event number the next save() gives this write.

    Every record `next` orders by (a worker's result, a gate, a mark, a fix, a
    commit) is stamped with it, so one counter orders them all.
    """
    return state.get("events", 0) + 1


def path_of(artifact_dir):
    return Path(artifact_dir) / STATE_FILE


def load(artifact_dir):
    path = path_of(artifact_dir)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise StateError(f"no {path} — not an auto-dev run") from None
    except OSError as exc:
        raise StateError(f"cannot read {path}: {exc}") from None
    try:
        state = json.loads(text)
    except ValueError as exc:
        raise StateError(f"{path} is not valid JSON: {exc}") from None
    if not isinstance(state, dict):
        raise StateError(f"{path} holds a JSON {type(state).__name__}, not a "
                         "state object")
    if state.get("schema") != SCHEMA:
        raise StateError(f"{path} has schema {state.get('schema')!r}, expected {SCHEMA}"
                         + (f": a run started on auto-dev {OLD_SCHEMAS[state['schema']]}, "
                            "which this version can't resume"
                            if state.get("schema") in OLD_SCHEMAS else ""))
    return state


def save(artifact_dir, state, count_event=True):
    """Write state.json atomically, then regenerate WORK_LOG.md from it."""
    if count_event:
        state["events"] = state.get("events", 0) + 1
    state["updated"] = now()
    directory = Path(artifact_dir)
    directory.mkdir(parents=True, exist_ok=True)
    _atomic_write(directory / STATE_FILE,
                  json.dumps(state, indent=2, sort_keys=True) + "\n")
    _atomic_write(directory / LEDGER, render_ledger(state))


def _atomic_write(path, text):
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def phase(state, number):
    return state["phases"][str(number)]


def set_phase(state, number, status, notes=None):
    if status not in STATUSES:
        raise StateError(f"status {status!r} is not one of {', '.join(STATUSES)}")
    entry = phase(state, number)
    entry["status"] = status
    if notes is not None:
        entry["notes"] = notes


def first_open_phase(state):
    """The first phase not done or n/a, as (number, status), or None."""
    for number, _ in PHASES:
        status = phase(state, number)["status"]
        if status not in COMPLETE:
            return number, status
    return None


def run_state(state):
    """`open`, `held`, `stopped` or `finished` for the run as a whole."""
    statuses = [phase(state, n)["status"] for n, _ in PHASES]
    if "stopped" in statuses:
        return "stopped"
    if all(s in COMPLETE for s in statuses):
        return "finished"
    if "held" in statuses:
        return "held"
    return "open"


def resumable(state):
    """Whether a new session can pick the run up: it is open or held, it
    stopped on a step the user can still override (state["stop"], saved by
    `next`: an OVERSIZED task), or it finished with its worktree removal still
    to run (cleanup_pending)."""
    run = run_state(state)
    return run in ("open", "held") or (run == "stopped" and bool(state.get("stop"))) \
        or cleanup_pending(state)


def cleanup_pending(state):
    """Whether the run finished with the user's answer "Remove it" to the
    worktree question, and its own worktree is still there: `next` gives the
    `cleanup-worktree` command again. Only once a `next` of this version gave
    that command (state["cleanup_given"]): a run that finished on 5.0, where a
    removal git refused left the worktree in place, stays finished."""
    if run_state(state) != "finished" or state["repo"].get("adopted") \
            or not state.get("cleanup_given"):
        return False
    gates = [g for g in state.get("gates") or [] if g.get("gate") == "cleanup"]
    return bool(gates) and gates[-1].get("choice") == "proceed" and \
        Path(state["worktree"]).is_dir()


def add_note(state, text):
    state["notes"].append({"text": text, "at": now()})


def ticket_line(task):
    head = task.get("ticket") or "none"
    if task.get("ticket_url"):
        head = f"{head} {task['ticket_url']}"
    ask = task.get("ask") or task.get("text", "")
    return f"{head} — {ask}"


def render_ledger(state):
    """The human-readable ledger, in the 3.x WORK_LOG.md template's shape."""
    task, repo, budget = state["task"], state["repo"], state["budget"]
    size = state.get("size") or "—"
    risk = {True: "yes", False: "no"}.get(state.get("high_risk"), "—")
    lines = [
        "# Work Log",
        "",
        ("<!-- Generated from state.json by autodev.py. Do not edit: changes "
         "here are overwritten. -->"),
        "",
        f"- **Task:** {task.get('text', '')}",
        f"- **Ticket:** {ticket_line(task)}",
        (f"- **Repo:** {repo.get('name', '')}   **Base:** {repo.get('base', '')}   "
         f"**Stack:** {state['settings'].get('stack') or '—'}"),
        f"- **Worktree:** {state['worktree']}   **Branch:** {state['branch']}",
        f"- **Size:** {size}   **High risk:** {risk}",
        (f"- **Iteration budget:** {budget['total']} total revise rounds "
         f"({budget['remaining']} remaining)"),
        "",
        "## Phase status",
        "| # | Phase | Status | Notes |",
        "|---|-------|--------|-------|",
    ]
    for number, name in PHASES:
        entry = phase(state, number)
        status = LEDGER_STATUS.get(entry["status"], entry["status"])
        notes = entry.get("notes", "").replace("|", "/").replace("\n", " ")
        if entry["status"] in LEDGER_STATUS:
            notes = f"{entry['status']}: {notes}" if notes else entry["status"]
        lines.append(f"| {number} | {name} | {status} | {notes} |")
    lines += ["", "## Decisions & assumptions"]
    for gate in state["gates"]:
        reason = f" — {gate['reason']}" if gate.get("reason") else ""
        lines.append(f"- {gate['at']} gate `{gate['gate']}`: {gate['choice']}{reason}")
    for spend in budget["spends"]:
        lines.append(f"- {spend['at']} round spent (`{spend['id']}`): "
                     f"{spend.get('what') or 'correction'}")
    for note in state["notes"]:
        lines.append(f"- {note['at']} {note['text']}")
    return "\n".join(lines) + "\n"
