"""autodev.py show / phase / note / budget / gate — read and write state.json.

Usage (each takes `--dir <artifact-dir>`, default `./.auto-dev`, and `--json`):
    autodev.py show
    autodev.py phase <1-6> <pending|in-progress|done|n/a|held|stopped> [--notes TEXT]
    autodev.py note "<decision or assumption>"
    autodev.py budget show
    autodev.py budget spend --id <round-id> [--what TEXT]
    autodev.py budget raise --by <n>
    autodev.py gate <gate> <choice> [--reason TEXT] [--report <REPORT> ...]
    autodev.py mark <step> [--value TEXT]

`show` prints the task, the restated ask (an `ask:` line, when there is one), the
run's state, the first open phase, the size, the budget, the worktree and the
branch.

Only these commands (and init) write state.json; WORK_LOG.md is regenerated on
every write.

`budget spend` spends one round of the run's one iteration budget, before the
re-review or correction it pays for is dispatched (references/tables.md, _The
iteration budget_). Spending an id that was already spent is a no-op (exit 0,
`ALREADY-SPENT`), so a resumed run never pays twice. At zero it spends nothing,
prints `EXHAUSTED` and exits 3.

`budget raise` adds <n> rounds (1 to 10) whenever the user asks for them. At a
budget stop (its "Add 1 / 2 / 3 rounds" answers) the next `next` takes the step
that stopped. At the ready-for-review gate when a review pass left findings
open for want of a round and the PR is not marked ready (the gate's "Add a
round and fix it"), it clears that, and the next `next` starts their
correction. Any other time, later corrections spend the new rounds. It prints
`RAISED`.

`mark` records a step done outside autodev.py, so `next` moves past it. Steps:
jira-in-progress, jira-in-review, jira-done (a Jira transition made through the
MCP tools, or skipped: --value skipped), pushed (--value <the sha pushed>),
pr-ready (the draft PR marked ready for review), final-report, main-ci (CI on
main checked after the merge); and triage-<ID> (the user's answer at
the ready-for-review gate for a pre-existing security finding, `triage-Others` for the
grouped rest: --value separate or ignore; it is also noted in WORK_LOG.md).

`gate` records a gate decision. Gates: post-plan, pr (open the PR, only with
`gates.open_pr`), ready (ready for review), main, base, profile, jira,
cleanup. Choices: proceed, hold, stop, revise (post-plan only), fix (ready:
the user named what to fix before the PR leaves draft, in --reason, which it
needs; the fixer does that, then the quality gate, a commit and a review pass
run, and the gate is asked again; no round is spent; each question on the
contract its words name by code, lib/questions.py, is recorded with the
answer (an answer naming the gate's decision on a fix the fixer didn't
make carries over those that fix named), and is answered once the fixer
carries the fix out; `proceed` keeps each question the gate showed), leave (jira
only: start work but leave Jira alone), already (jira only: the ticket is in
progress already, so start work without moving it now; later milestones move
it as after proceed), keep (cleanup: keep the worktree). `hold` marks the
gate's phase held (resuming re-fires the gate); `stop` marks it stopped (the
run ends).

`base` answers the question about the checks red on the untouched code
(`quality-gate --base`, before the plan), for each --report it names (every
red check without one): fix (the coder fixes it in this run; refused for a
check whose command could not run), signoff (it is already red on the base
branch: it doesn't block the quality gate while it fails only the way it did
there, and the PR body names it) or stop. `profile` answers the question
about the profiler's fix to a check whose command could not run there: save
(use it and save it as the repo's profile), run-only (use it for this run
only), change (the profiler redoes it as --reason says, which it needs), keep
(the profile stays; the check is asked about as a red check) or stop.

Exit codes:
    0  done (and for `budget spend`, a round was spent or was already spent)
    1  refused: a bad value, a choice the gate doesn't offer, or a `mark` step
       that is not one of those above (or a triage answer not separate/ignore),
       or a `budget raise` whose <n> is not 1 to 10; a `base` answer with no
       check red on the untouched code, a --report that isn't one, or `fix`
       for a check whose command could not run; a `profile` answer with no
       profiler fix waiting for one
    2  could not run (no state.json, unreadable) — not a pass
    3  `budget spend` only: the budget is exhausted; nothing was spent
"""

import re
from pathlib import Path

from . import gate_view, overrides
from . import state as st
from .output import FAILED, Fail, emit

EXIT_EXHAUSTED = 3
MAX_RAISE = 10

GATE_PHASE = {"post-plan": 3, "pr": 6, "ready": 6, "main": 6, "base": 1, "profile": 1,
              "jira": 2, "cleanup": 6}
GATE_CHOICES = {"post-plan": {"proceed", "revise", "stop"},
                "pr": {"proceed", "hold", "stop"},
                "ready": {"proceed", "hold", "stop", "fix"},
                "main": {"proceed", "hold", "stop"},
                "base": {"fix", "signoff", "stop"},
                "profile": {"save", "run-only", "change", "keep", "stop"},
                "jira": {"proceed", "already", "leave", "stop"},
                "cleanup": {"proceed", "keep"}}
MARKS = ("jira-in-progress", "jira-in-review", "jira-done", "pushed", "pr-ready",
         "final-report", "main-ci")
TRIAGE_RE = re.compile(r"triage-[A-Za-z0-9]+")
TRIAGE_ANSWERS = ("separate", "ignore")


def add_arguments(parser, name):
    parser.add_argument("--dir", default=".auto-dev", help="the run's .auto-dev/")
    if name == "phase":
        parser.add_argument("number", type=int, choices=range(1, 7))
        parser.add_argument("status", choices=st.STATUSES)
        parser.add_argument("--notes")
    elif name == "note":
        parser.add_argument("text")
    elif name == "budget":
        parser.add_argument("action", choices=("show", "spend", "raise"))
        parser.add_argument("--id", dest="spend_id")
        parser.add_argument("--what", default="")
        parser.add_argument("--by", type=int, help="raise only: rounds to add")
    elif name == "mark":
        parser.add_argument("step", help=f"one of {', '.join(MARKS)}, or triage-<ID>")
        parser.add_argument("--value", default="done")
    elif name == "gate":
        parser.add_argument("gate", choices=sorted(GATE_PHASE))
        parser.add_argument("choice")
        parser.add_argument("--reason", default="")
        parser.add_argument("--report", action="append", default=[],
                            help="base only: a check red on the untouched code this "
                                 "answer is for (repeatable; default: every one)")


def load(args):
    try:
        return st.load(args.dir)
    except st.StateError as exc:
        raise Fail(str(exc), 2, "ERROR") from None


def show(args):
    state = load(args)
    opened = st.first_open_phase(state)
    phase = (f"{opened[0]} — {st.PHASE_NAMES[opened[0]]} ({opened[1]})"
             if opened else "none")
    emit(args.json, "STATE", state["task"].get("text", ""),
         ask=" ".join(str(state["task"].get("ask") or "").split()) or None,
         run=st.run_state(state),
         phase=phase, size=state.get("size") or "—",
         budget=f"{state['budget']['remaining']} of {state['budget']['total']}",
         worktree=state["worktree"], branch=state["branch"])
    return 0


def phase(args):
    state = load(args)
    st.set_phase(state, args.number, args.status, args.notes)
    st.save(args.dir, state)
    emit(args.json, "PHASE", f"{args.number} — {st.PHASE_NAMES[args.number]}: "
         f"{args.status}")
    return 0


def note(args):
    state = load(args)
    st.add_note(state, args.text)
    st.save(args.dir, state)
    emit(args.json, "NOTED", args.text)
    return 0


def budget(args):
    state = load(args)
    b = state["budget"]
    if args.action == "show":
        emit(args.json, "BUDGET", f"{b['remaining']} of {b['total']} remaining",
             spent=[s["id"] for s in b["spends"]])
        return 0
    if args.action == "raise":
        return raise_budget(args, state)
    if not args.spend_id:
        raise Fail("budget spend needs --id", FAILED, "ERROR")
    outcome = spend_round(state, args.spend_id, args.what)
    if outcome == "already":
        emit(args.json, "ALREADY-SPENT", f"`{args.spend_id}` was already paid for; "
             "dispatch without spending again", remaining=b["remaining"])
        return 0
    if outcome == "exhausted":
        emit(args.json, "EXHAUSTED", "no revise rounds left",
             action="stop and report what is still open, by name")
        return EXIT_EXHAUSTED
    st.save(args.dir, state)
    emit(args.json, "SPENT", f"`{args.spend_id}` — {b['remaining']} of {b['total']} left",
         remaining=b["remaining"])
    return 0


def raise_budget(args, state):
    """Add rounds whenever the user asks. At a budget stop, `next` then takes
    the step that stopped; at the ready-for-review gate with a pass's findings
    open for want of a round (and the PR not marked ready), it clears that, so
    `next` starts their correction; any other time the rounds wait for the
    next correction."""
    b = state["budget"]
    stopped = b.get("stopped")
    p6 = state.get("phase6") or {}
    at_gate = not stopped and p6.get("exhausted") and \
        not (state.get("marks") or {}).get("pr-ready")
    if args.by is None or not 1 <= args.by <= MAX_RAISE:
        raise Fail(f"budget raise needs --by <n>, 1 to {MAX_RAISE}", FAILED, "ERROR")
    b["total"] += args.by
    b["remaining"] += args.by
    b.setdefault("raises", []).append({"by": args.by, "at": st.now(),
                                       "seq": st.seq(state)})
    if stopped:
        del b["stopped"]
        st.add_note(state, f"the user raised the iteration budget by {args.by} after it "
                    f"ran out ({stopped.get('what') or 'no round left'}): "
                    f"{b['remaining']} of {b['total']} left")
        after = "run `next`: it takes the step that stopped"
    elif at_gate:
        open_ = "; ".join(str(x) for x in p6["exhausted"].get("open") or [] if x)
        del p6["exhausted"]
        st.add_note(state, f"the user added {args.by} round(s) at the ready-for-review "
                    "gate to correct what is open"
                    + (f" ({open_})" if open_ else "")
                    + f": {b['remaining']} of {b['total']} left")
        after = "run `next`: it starts the correction for what is open"
    else:
        st.add_note(state, f"the user raised the iteration budget by {args.by}: "
                    f"{b['remaining']} of {b['total']} left")
        after = "run `next`: later corrections spend the new rounds"
    st.save(args.dir, state)
    emit(args.json, "RAISED", f"{b['remaining']} of {b['total']} left", after=after)
    return 0


def spend_round(state, spend_id, what=""):
    """Spend one round in `state` (not saved): `spent`, `already` or `exhausted`."""
    b = state["budget"]
    if any(s["id"] == spend_id for s in b["spends"]):
        return "already"
    if b["remaining"] <= 0:
        return "exhausted"
    b["remaining"] -= 1
    b["spends"].append({"id": spend_id, "what": what, "at": st.now(),
                        "seq": st.seq(state)})
    return "spent"


def refund_round(state, spend_id):
    """Give back the round `spend_id` spent (a correction that fixed nothing,
    `cmd_next.needs_person`), in `state` (not saved): whether one was."""
    b = state["budget"]
    kept = [s for s in b["spends"] if s["id"] != spend_id]
    if len(kept) == len(b["spends"]):
        return False
    b["spends"] = kept
    b["remaining"] += 1
    return True


def mark(args):
    triage = TRIAGE_RE.fullmatch(args.step)
    if args.step not in MARKS and not triage:
        raise Fail(f"no step {args.step!r}: one of {', '.join(MARKS)}, or triage-<ID>",
                   FAILED, "ERROR")
    if triage and args.value not in TRIAGE_ANSWERS:
        raise Fail(f"{args.step} takes --value {' or '.join(TRIAGE_ANSWERS)}", FAILED,
                   "ERROR")
    state = load(args)
    state.setdefault("marks", {})[args.step] = {"value": args.value, "at": st.now(),
                                                "seq": st.seq(state)}
    if triage:
        st.add_note(state, f"ready-for-review gate triage, {args.step[len('triage-'):]}: "
                    f"{args.value}")
    st.save(args.dir, state)
    emit(args.json, "MARKED", f"{args.step}: {args.value}")
    return 0


def as_list(value):
    """A saved question entry: a key list (6.0's own was a single key)."""
    if not value:
        return []
    return [value] if isinstance(value, str) else list(value)


def gate(args):
    state = load(args)
    choice = args.choice.lower()
    if choice not in GATE_CHOICES[args.gate]:
        raise Fail(f"gate {args.gate} offers {', '.join(sorted(GATE_CHOICES[args.gate]))}, "
                   f"not {args.choice!r}", FAILED, "ERROR")
    # The user's words, as they typed them, and what each code they name is
    # (lib/gate_view.py): the worker that acts on them gets that key beside them.
    reason = args.reason
    entry = {"gate": args.gate, "choice": choice, "reason": reason, "at": st.now(),
             "seq": st.seq(state)}
    asked = (state.get("asked") or {}).get(args.gate)
    if asked:  # when `next` asked it: the wait is the person's (metrics.json)
        entry["asked"] = asked
    key = gate_view.answer_key(reason,
                               gate_view.gate_names(Path(args.dir), state, args.gate))
    if key:
        entry["key"] = key
    saved = state.get("gate_codes") or {}
    if args.gate == "ready" and choice == "fix" and saved.get("gate") == "ready":
        # The questions on the contract the user's words name (lib/questions.py):
        # once the fixer carries the fix out, each is answered.
        # Each code maps to its question's key, and the decision on a fix the
        # fixer didn't make to the keys that fix named (an answer that names
        # it, "do what the fixer's report on #D2 proposes", carries them over).
        named = []
        for c in key or {}:
            for k in as_list((saved.get("questions") or {}).get(c)):
                if k not in named:
                    named.append(k)
        if named:
            entry["questions"] = named
    if args.gate == "ready" and choice == "proceed" and state.get("questions_seen"):
        # Marking the PR ready keeps each question the gate showed open.
        state.setdefault("questions_kept", {}).update(state["questions_seen"])
    if args.report and args.gate != "base":
        raise Fail("--report is for `gate base` only", FAILED, "ERROR")
    if args.gate == "base":
        entry.update(base_entry(state, args.report, choice))
    if args.gate == "profile":
        entry.update(profile_entry(state, choice, reason))
    if args.gate == "ready" and choice == "fix" and not reason.strip():
        raise Fail("gate ready fix needs --reason: what the user wants fixed",
                   FAILED, "ERROR")
    if args.gate == "ready" and choice == "fix" and \
            st.phase(state, GATE_PHASE[args.gate])["status"] == "stopped":
        raise Fail("the run was stopped at this gate: a fix needs a run that goes on",
                   FAILED, "ERROR")
    if args.gate == "ready" and choice != "fix":
        overrides.drop_gate_fix(state)  # a later answer replaces a fix not yet made
    number = GATE_PHASE[args.gate]
    if asked:  # answered: the next ask is timed anew
        del state["asked"][args.gate]
        if not state["asked"]:
            del state["asked"]
    state["gates"].append(entry)
    after = "continue"
    if choice == "hold":
        st.set_phase(state, number, "held", f"held at the {args.gate} gate: "
                     f"{reason}".rstrip(": "))
        after = "stop here; resuming re-fires this gate, starting with its checks"
    elif choice == "stop":
        st.set_phase(state, number, "stopped", f"stopped at the {args.gate} gate: "
                     f"{reason}".rstrip(": "))
        after = "write the final report and end the run"
    elif choice == "revise":
        after = ("spawn the planner in revise mode with the user's direction, "
                 "then ask this gate again (no round is spent)")
    elif args.gate == "base":
        after = ("run `next`: " + ("the coder fixes it in this run's build" if choice == "fix"
                                   else "it no longer blocks the gate while it fails the "
                                        "same way"))
    elif args.gate == "profile":
        after = {"save": "run `next`: the profile is saved and the run uses it",
                 "run-only": "run `next`: the run uses the profile",
                 "change": "run `next`: the profiler redoes its fix as the user said",
                 "keep": "run `next`: the check is asked about as a red check"}[choice]
    elif choice == "fix":
        overrides.gate_fix(state, reason, entry["seq"], key)
        if st.phase(state, number)["status"] == "held":  # the fix goes on from a hold
            st.set_phase(state, number, "in-progress")
        after = ("run `next`: it spawns the fixer with the user's words; the quality "
                 "gate, a commit and a review pass follow, then this gate is asked "
                 "again (no round is spent)")
    elif choice == "leave":
        after = "start work without moving Jira"
    elif choice == "already":
        after = "start work without moving Jira now; later milestones move it"
    elif st.phase(state, number)["status"] == "held":
        st.set_phase(state, number, "in-progress")
    st.save(args.dir, state)
    emit(args.json, "GATE", f"{args.gate}: {choice}", after=after)
    return 0


def base_entry(state, reports, choice):
    """What a `gate base` answer is for: the base run (its seq) and the red
    checks it names. Refused when there is no red check to answer."""
    base = state.get("base_gate") or {}
    failing = base.get("failing") or []
    if not failing:
        raise Fail("no check is red on the untouched code: `gate base` answers the "
                   "question `next` asks about one", FAILED, "ERROR")
    unknown = [r for r in reports if r not in failing]
    if unknown:
        raise Fail(f"{', '.join(unknown)}: not red on the untouched code (red there: "
                   f"{', '.join(failing)})", FAILED, "ERROR")
    named = list(dict.fromkeys(reports)) or failing
    broken = [r for r in named if r in (base.get("broken") or {})]
    if choice == "fix" and broken:
        raise Fail(f"{', '.join(broken)}: its command could not run, which no code change "
                   "fixes; sign it off or stop", FAILED, "ERROR")
    return {"base": base.get("seq"), "reports": named}


def profile_entry(state, choice, reason):
    """What a `gate profile` answer is for: the open profiler fix. Refused when
    none waits for an answer, and for `change` with no --reason."""
    fix = next((f for f in state.get("profile_fixes") or [] if f.get("status") == "open"),
               None)
    if fix is None:
        raise Fail("no profiler fix waits for an answer: `gate profile` answers the "
                   "question `next` asks about one", FAILED, "ERROR")
    if choice == "change" and not reason.strip():
        raise Fail("gate profile change needs --reason: what the user wants changed",
                   FAILED, "ERROR")
    return {"fix": fix.get("seq")}
