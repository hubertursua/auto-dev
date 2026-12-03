"""Briefs and results: what a worker is told, and what it must say back.

A worker's fixed instructions live in agents/<worker>.md, which is its system
prompt, and in the parts of them only some spawns need, which the brief
carries (lib/instructions.py). Each `{{slot}}` there is filled by `autodev.py
brief`, which writes the values to briefs/<worker>-<n>.md; the Agent call's
prompt only names that file. Slots inside a `## Mode: <name>` section are
needed only in that mode.

Every slot is one of:
  AUTO      filled from state.json and the run's artifacts;
  CALLER    passed with `--set name=value`; the brief refuses without it;
  OPTIONAL  passed with `--set` when it applies; `none` otherwise.
A slot can be one kind for most workers and another for a few (AUTO_FOR,
CALLER_FOR). `previous_issues` is OPTIONAL for every worker: a brief written
with `--retry <n>` fills it from the issues `record` saved when it refused job
<worker>-<n>.

Each worker ends its reply with an `auto-dev-result` block and writes the same
keys to returns/<worker>-<n>.json. RESULTS lists the `next` tokens each may
return (its agent file's block lists exactly these), and MODE_RESULTS narrows
them for a worker briefed in a mode; `autodev.py record` checks the return
against the artifacts. Every key of the block is required.
"""

import re
from pathlib import Path

from . import instructions

AGENTS_DIR = Path(__file__).resolve().parents[4] / "agents"
SLOT_RE = re.compile(r"\{\{([a-z_]+)\}\}")
MODE_RE = re.compile(r"^## Mode: ([a-z-]+)\s*$", re.MULTILINE)

AUTO = {"worktree", "artifact_dir", "skill_dir", "base", "branch", "task", "ticket",
        "binding_rules", "test_command", "test_runs", "test_notes", "mutation_cap",
        "gate_commands", "acceptance_paths", "survivors", "result_file",
        "symbol_lookup", "property_testing", "run_recipe", "old_code_runs", "run_notes",
        "extra_rules",
        "pass",
        "tree", "cut", "run", "pr",
        "triage_file", "checks_file",
        "answer_file", "blocked_file", "deviations_file", "spec_problem_file",
        "fix_report", "sensitive_weight"}
CALLER = {"repo", "draft_path", "scope", "mode", "reviewer", "findings", "reviewers",
          "report", "blocked", "failing", "question", "corrections_file", "leads",
          "instruction", "stopped"}
OPTIONAL = {"review_file", "ambiguous", "direction", "files", "since", "what_changed",
            "previous_issues", "earlier", "focus", "spec_kept", "checks_kept",
            "review_effort", "claude_dir"}
# review_file is AUTO for the plan critic, who writes it; OPTIONAL for the
# planner, who revises from it.
AUTO_FOR = {"review_file": {"plan-critic"}}
# tree is AUTO (the tree at spawn time) for the security reviewer; the judge
# needs the tree the panel reviewed, and the reviewer the tree its pass
# started on (review-build reads it from the brief), which only the caller noted.
CALLER_FOR = {"tree": {"review-judge", "reviewer"}}

RESULTS = {
    "profiler": {"CONFIRM"},
    "planner": {"FITS", "OVERSIZED", "REVISED", "PLAN_REVISED", "UPDATE_OLD_TEST",
                "SPEC_IMPOSSIBLE"},
    "plan-critic": {"APPROVE", "REVISE"},
    "acceptance-tester": {"WRITTEN", "REPAIRED", "STANDS", "UNREACHABLE"},
    "coder": {"BUILT", "BLOCKED"},
    "verifier": {"ALL_MET", "CORRECT", "REPAIR", "MUTATION_LEFT_CHANGES"},
    "reviewer": {"CLEAN", "MUST_FIX"},
    "code-reviewer": {"REVIEWED", "VOTED"},
    "review-judge": {"CLEAN", "MUST_FIX", "REVOTE", "VERIFIED"},
    "security-reviewer": {"CLEAN", "MUST_FIX"},
    "triager": {"CODE", "INFRA", "FLAKY", "SECRET", "UNKNOWN", "TRIAGED"},
    "lookup": {"ANSWERED", "OUT_OF_SCOPE"},
    "fixer": {"FIXED", "NEEDS_CONSENT", "CANNOT_FIX"},
}
# The tokens a worker briefed in a mode may return there (its agent file says
# which mode returns which).
MODE_RESULTS = {
    ("planner", "write"): {"FITS", "OVERSIZED"},
    ("planner", "revise"): {"REVISED"},
    ("planner", "blocked"): {"PLAN_REVISED", "UPDATE_OLD_TEST", "SPEC_IMPOSSIBLE"},
    ("acceptance-tester", "write"): {"WRITTEN"},
    ("acceptance-tester", "repair"): {"REPAIRED", "STANDS"},
    ("acceptance-tester", "fault"): {"WRITTEN", "UNREACHABLE"},
    ("triager", "ci"): {"CODE", "INFRA", "FLAKY", "SECRET", "UNKNOWN"},
    ("triager", "human"): {"TRIAGED"},
    ("review-judge", "consolidate"): {"CLEAN", "MUST_FIX", "REVOTE"},
    ("review-judge", "security-verify"): {"VERIFIED"},
    ("code-reviewer", "review"): {"REVIEWED"},
    ("code-reviewer", "re-vote"): {"VOTED"},
}
STATUSES = {"ok", "blocked", "failed"}


class BriefError(Exception):
    """A brief can't be written; the message says what is missing."""


def agent_text(worker):
    path = AGENTS_DIR / f"{worker}.md"
    if not path.exists():
        raise BriefError(f"no agent file {path}: unknown worker {worker!r}")
    return path.read_text(encoding="utf-8")


def full_text(worker):
    """The worker's whole instructions: its agent file with every part that
    could go there placed after its slot line (lib/instructions.py)."""
    return instructions.expand(worker, agent_text(worker))


def modes(worker):
    return MODE_RE.findall(full_text(worker))


def max_turns(worker):
    """The turn cap the agent file's frontmatter sets (`maxTurns: <n>`), or
    None when it sets none. A worker stopped at its cap returns with no last
    turn, so it writes no result file."""
    text = agent_text(worker)
    front = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    if not front:
        return None
    found = re.search(r"^maxTurns:\s*(\d+)\s*$", front.group(1), re.MULTILINE)
    return int(found.group(1)) if found else None


def slots(worker, mode=None):
    """The slots the worker's instructions use in `mode` (outside any mode
    section, plus inside that mode's section, with every part that may go in
    them: a part's slot is needed in every mode, since `brief` fills it)."""
    text = full_text(worker)
    pieces = MODE_RE.split(text)
    # pieces: [before, mode1, body1, mode2, body2, ...]; a body runs to the next
    # mode heading, so the text after the last mode (Result, Scopes) is shared.
    shared = [pieces[0]]
    per_mode = {}
    for i in range(1, len(pieces), 2):
        body = pieces[i + 1]
        tail = re.split(r"^## (?!Mode: )", body, maxsplit=1, flags=re.MULTILINE)
        per_mode[pieces[i]] = tail[0]
        if len(tail) > 1:
            shared.append(tail[1])
    found = set(SLOT_RE.findall("\n".join(shared))) | instructions.slots(worker)
    if mode:
        found |= set(SLOT_RE.findall(per_mode.get(mode, "")))
    return found


def result_keys(worker):
    """The keys the worker's `auto-dev-result` block lists, in order."""
    block = re.search(r"```auto-dev-result\n(.*?)```", agent_text(worker), re.DOTALL)
    if not block:
        raise BriefError(f"agents/{worker}.md has no auto-dev-result block")
    return re.findall(r"^([a-z_]+):", block.group(1), re.MULTILINE)


def kind(worker, slot):
    if slot in instructions.slots(worker):
        return "auto"  # a part of its instructions (lib/instructions.py)
    if slot in AUTO_FOR and worker in AUTO_FOR[slot]:
        return "auto"
    if slot in CALLER_FOR and worker in CALLER_FOR[slot]:
        return "caller"
    if slot in AUTO:
        return "auto"
    if slot in CALLER:
        return "caller"
    if slot in OPTIONAL:
        return "optional"
    return None


def render(worker, n, mode, values):
    lines = [f"# Brief — {worker} #{n}"]
    if "mode" not in values:
        # A worker whose own slot is named `mode` (the verifier's pass kind)
        # gets that one line, never a second.
        lines.append(f"mode: {mode or 'none'}")
    for name in sorted(values):
        value = str(values[name]).rstrip()
        first, *rest = value.split("\n") if value else ["none"]
        lines.append(f"{name}: {first}")
        lines += [f"  {line}" for line in rest]
    return "\n".join(lines) + "\n"


def parse(text):
    """A brief file's `name: value` lines, as {name: value} (render's inverse:
    a value's indented lines join it again; the title line is skipped)."""
    values, name = {}, None
    for line in text.splitlines()[1:]:
        if line.startswith("  ") and name is not None:
            values[name] += "\n" + line[2:]
            continue
        found = re.match(r"([a-z_]+): ?(.*)$", line)
        if found:
            name = found.group(1)
            values[name] = found.group(2)
    return values


def render_since(worker, n, earlier, old, new, full):
    """The short brief of a follow-up job sent to the worker that did job
    <worker>-<earlier> (`autodev.py next`'s CONTINUE line). It always lists
    the job's own lines: its mode and every slot the caller sets (CALLER and
    OPTIONAL) that is set, since a file such a line names (a corrections
    file, say) may keep its path and hold new contents. Of the AUTO slots,
    filled from the run, it lists those whose value changed from that job's
    brief (`old`; a slot not there reads as `none`). `full` is the whole
    brief's path, written beside it for a fresh spawn."""
    lines = [f"# Brief — {worker} #{n}, continuing your job {worker} #{earlier}",
             (f"You did {worker} #{earlier} earlier in this conversation. This is your "
              "next job: your instructions are the same. Below are this job's mode and "
              "its own lines, and every other line whose value changed from that job's "
              "brief; every line not listed here is as it was there. A file a line "
              "names may have new contents even where its path is the same: read it "
              f"again. The whole brief is {full}."), ""]
    for name in sorted(set(old) | set(new)):
        value = new.get(name, "none")
        own = name == "mode" or kind(worker, name) in ("caller", "optional")
        changed = old.get(name, "none") != value
        if not changed and not (own and value != "none"):
            continue
        first, *rest = value.split("\n") if value else ["none"]
        lines.append(f"{name}: {first}")
        lines += [f"  {line}" for line in rest]
    return "\n".join(lines) + "\n"
