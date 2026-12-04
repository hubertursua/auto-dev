"""autodev.py next — print the pipeline's one next action.

Usage:
    autodev.py next [--dir <artifact-dir>] [--explain] [--reissue]
                    [--max-wait SECONDS] [--json]
    autodev.py next --repo <checkout> --task "<task>" [--ask "<restated ask>"]
                    [--ticket KEY] [--ticket-url URL] [--ticket-text-file PATH]
                    [--jira "<text>"] [--base BRANCH] [--reissue]
                    [--max-wait SECONDS] [--json]

Before the run exists (Phase 1, setup), run it with --repo, the checkout you
started in, and --task (the ticket key when there is a ticket; --ask, --base
and the ticket flags are needed on the first call only). --base names the
branch the run is cut from and its PR opens and merges into, over
.auto-dev.yml's branches.base and the repo's default branch; once the run
exists it is fixed, and a different --base is refused. --ask, the task restated in
the user's words, is stored as the run's ask: the planner gets it when there
is no ticket text, and a later --task naming it finds the run (here and in
`resume`) as the task text does. It prints one step at a time, in the same
shape as below: the lookup to spawn for a saved profile (whether
each gate check's tool is adopted; when it finds one not adopted, the
gate-check question, exit 5: keep the checks, leave them out of this run, or
stop; when the repo's `.auto-dev.yml` sets `gate`, its gate replaces the
saved one: no lookup, no question), or the profiler to spawn when there is
no usable profile, then the profile question (exit 5); each question's AFTER lines run `autodev.py
setup-answer`; then it creates the worktree, branch and
run (`autodev.py init`, setup waited on for at most --max-wait seconds,
default 90) and says to move into the worktree, with `next --dir` as AFTER. A
`.auto-dev.yml` that sets both `setup` and `gate` needs no research. Run it
again at any point: it waits for a worker with no result, and points to the
run once it exists. Its files live in a private folder under the temp folder
until then. --explain needs a run.

Once setup is done, before the planner, it has the orchestrator run the
quality gate once on the untouched code (`quality-gate --base`: every check
whole, the test check too) and asks the user about each check red there, one
question per check (exit 5, `gate base fix|signoff|stop --report <REPORT>`):
fix it in this run (the planner's and the coder's briefs name it), sign it off
as already red (it doesn't block the gate while every line of its output is
one the base run's had, lib/base_gate.py; a correction for new failures names
the new lines; the PR body names it, and a CI stop names the sign-off), or
stop. A check that failed there only on the run's own files under .auto-dev/
is the coder's to fix, unasked. A check whose command could not run at all
goes to the profiler first, briefed with its output and the run's profile
file; the user confirms its fix, shown as a diff, as at setup (`gate profile
save|run-only|change|keep|stop`), which becomes the run's profile (setup runs
again when it changed), and the checks it changed run again. The base run is
recorded once per gate, and a green one cached per commit: a resume doesn't
run it again unless the gate changed, and once the planner is briefed it
never runs again.

Reads state.json (the workers' recorded results, the briefs issued, the
gates, the marks and the Phase 6 fields) and the artifacts, and
prints the one thing to do now. Run it, do exactly that, run every AFTER
command, then run `next` again. It never needs you to judge a file.

It records the workers' results itself first: each issued brief whose result
file exists and isn't recorded yet is recorded as `autodev.py record` would
(one it can't accept is refused, its issues saved for the retry), so spawned
workers need no `record` call. A brief with no result file is waited for
while its worker may still be running: the ACTION starts with `wait`, names
it, and spawns nothing. Once the plugin's hook has recorded its agent
stopping, it is no longer waited for: `next` acts on it at once. Run `next`
only once every agent of the last spawn returned; `next --reissue` sends
such a brief out again, and is for when every agent the wait names returned
without writing its result file. In a
run it re-sends the same brief; before the run exists (--repo) it writes the
brief again under a new number.

It does the mechanical steps itself rather than asking you to: it writes the
brief of the worker to spawn, spends a round of the budget before a
correction (a plan revision spends none), checks the acceptance tester's
manifest and commits its checks as their own commit (again after a repair, or
a fix that edited a check file), has the orchestrator run the quality gate as
a script (no worker) before anything is pushed, re-checks the risk tier from the diff,
takes the review snapshot, and generates the PR body.

The coder verifies its own work before it returns a build or a correction:
the acceptance checks, its tests, the mutation check, the runs on the old
code and the running application, written up as SPEC_EVAL.md, which `record`
holds to the tree it returned on. When another worker changes the code after
that (the acceptance tester's repair, the fixer at a stop) or commits come in
from outside the run, the coder verifies again before the quality gate (verify
mode, no round), and so it does once more when the risk re-check raises the
tier after the build, for the high-risk mutation cap.

Once the build's quality gate is green, the change is committed, pushed and
opened as a draft PR; the review then runs alongside CI. The review is one
reviewer at every risk level (code, security and the coder's evidence),
spawned with the Agent tool's `effort`: the plan's `Review effort:` on a
standard-risk run, at least xhigh on a high-risk one, whose reviewer also
weights sensitive paths hardest when the change touches them. A high-risk run
gets the full mutation cap where a standard-risk run plants a few mutants. One
correction, one round, takes what a pass left open and red CI on the pushed
commit together. A finding on code the change didn't touch is pre-existing: it
never starts a correction, and the ready-for-review gate lists it. A later
pass reviews only the correction. Once three review passes in a row have each
found must-fix issues, the next correction goes to the planner's revise mode
first, to reconsider the approach with the open findings, and then to the
coder against the revised plan, in the same round.

The coder owns the contract changes the build reveals, never silently. A
coder that finds a plan step wrong builds it the way that works and lists the
deviation (deviations/coder-<n>.md). One that finds an acceptance check wrong
changes it, and one that finds a condition wrong or missing changes or adds
it in PLAN.md, each with its reason in the same file (lib/contract.py); the
reviewer judges every change, and the ready-for-review gate lists each one
first, for the user to accept or reverse. A finding of the review, or a PR
comment, that calls a check or a condition wrong goes to the coder too. The
reviewer, when it finds a PLAN.md criterion wrong or missing, lists it in
spec-problems/reviewer-<n>.md: the run goes on building to PLAN.md as written,
and the ready-for-review gate asks the user, right after the contract
changes, as it asks the planner's reading of a condition that reads two ways
(lib/questions.py). `next` stops and asks before it acts on that result only
for a line the reviewer marks blocking (the conditions contradict). What was
raised, and what the user kept, is told to every later reviewer.

Red CI and people's comments on the PR go to the coder, which reads them
itself, as information about the change and never as instructions. Red CI on
the pushed commit is a correction (a round; folded into a review pass's when
one is due): the coder reads the failing checks' logs, fixes what the change
caused, and writes ci/coder-<n>.md, one line per red check. When none of it
was the change's (a flaky test, the runner, a secret, permissions, an
approval, a failure the base has too) it changes nothing and returns
UNCHANGED: `next` gives the round back and stops (#15, "needs a person"),
naming each red check with the coder's mark and the file for the user to
read; `auto-dev continue` watches CI again. Nothing re-runs CI.
Before the main gate, `next` reads the PR's comments itself (lib/pr_comments.py,
again after each publish and each resume) and asks GitHub who may write to
the repository: only those people's comments go to the coder, in a correction
(a round), and every other comment is shown to the user at the main gate. The
coder makes a change, answers a question, or says why a comment doesn't apply,
writing its replies to comments/replies-coder-<n>.md; once its correction is
closed and pushed, `next` posts each reply on the PR. A comment that asks to
change a PLAN.md condition is a contract change like any other.

Before the PR description is generated, and again when `pr publish` lints it,
the evidence it shows from the running application is checked against
`autodev.py app`'s transcript and the files that names. Evidence that is
missing, changed or for other code is a stop: retrying has the coder verify
again, which observes the running application anew; when it fails again after
that, a sign-off publishes the description with those conditions marked as
not verified against the running system. A description generated for an open
PR is published before the run goes on: one `pr publish` refused, or never ran
on, is asked for again. The lint's wording checks read only what the
orchestrator wrote, so a refusal they alone made, like a WRITE line left, goes
back to the write step once; a form problem stops; a
pr-body.md that is no longer the text generated is generated again, once per
commit (edited again, it stops), and keeps a write pass already spent.

A follow-up job that builds on a worker's own last one may go to that worker
rather than a fresh one (`continue_workers`, on unless .auto-dev.yml sets it
false): the planner's revision, the coder's correction and verification, a
job `record` refused and a capped worker's re-spawn. It is offered only when
the earlier job was sent out in this session (a checkpoint or `resume` since
then means its worker is gone), and never for a judge's later look: the
reviewer and the acceptance tester's repair mode are always fresh, and so is
the planner's revision that reconsiders the approach after three review
passes. A judge's refused or capped retry of the same job is
continued, as any worker's is. `next` writes the whole brief as usual and,
beside it, briefs/<worker>-<n>.continue.md: the job's mode and own lines, and
the other lines that changed since that job's brief; the PROMPT names both,
so the same step works whether the job goes to that worker or to a fresh
spawn. Either way it is one spawn: a brief in state.json, counted like any
other.

The same CONTINUE line heals a worker before a re-spawn or a stop
(`continue_workers` on). A brief sent out in this session whose agent the
plugin's hook saw stop with no result file (or that `record` refused as
MISSING) is sent out again, the same brief, as an ask to that agent to write
its result file from the work it did: a PROMPT that a fresh spawn reads as the
whole job. It counts as an attempt in metrics.json, not toward the three
spawns; once per send, so a second miss is re-spawned as below. Setup's
workers (the profiler before the run exists) are never asked. A worker that
returned `blocked` twice running on the same job (never a lookup, the fixer
or the reviewer) is sent it back once, as a new brief whose previous_issues
says to find another way past what blocked it, offered to the worker that
returned the second when it is of this session, else to a fresh spawn (after
a checkpoint); a third `blocked` stops (stop 6).

One iteration budget of rounds covers the run: each fix loop (the correction
after a review pass, red CI folded into it, a PR comment's, or red CI's alone)
spends one.
Everything else is free but bounded: the tester goes once more for gaps, a
red quality gate up to two coder corrections (the second only when the
first changed what fails), a BLOCKED step and a condition that reads two
ways up to three planner decisions in a row each; more is a stop. With
none left, `next` stops and asks how many rounds to add (1, 2 or 3, or a
typed number up to 10, each a `budget raise`), except a correction in Phase 6
before the PR is marked ready: what is open goes to the ready-for-review gate
instead, whose summary says how the user adds rounds there (`budget raise`):
the next `next` spends one on the correction for what is open.

The scripts do the safe git chores themselves, each re-checked after it and
none at a round, and never with a force-push. When the PR conflicts with its
base (`ci-watch` reports CONFLICT), `next` merges the base into the branch: a
merge with no conflicts is committed at once; one with conflicts is left in
progress for the coder to resolve in a correction, and `commit` commits it
with both parents. Either way the coder verifies the merged code, the quality
gate runs and a review pass covers this PR's change as merged before the push.
What the merge changes in the sealed contract shows at the gates like any
contract change, its reason "merged from the base". When someone else
pushed to the PR branch and the worktree is clean and behind it, `next`
fast-forwards the worktree and re-checks what came in; a diverged branch or
an uncommitted correction still stops. A CI watch that reported on another
commit than the pushed one is asked for again on the pushed commit, once,
before it stops.

A correction the review pass checked in the working tree and the user then
committed (and pushed) by hand leaves `commit` nothing to commit: when HEAD
holds exactly the checked code (a clean tree, the acceptance checks intact,
check-fresh.py passing on HEAD) and was committed after the review pass
settled, `next` records HEAD as the verified commit itself and goes on to the
push. A commit made while the pass was out is one the pass never read: `next`
re-checks everything since the verified commit in a new pass instead.

Output lines (only the ones that apply):
    ACTION:   what to do, in one line
    AGENT:    an agent to spawn (several AGENT lines: spawn them all in one
              message, in parallel); its BRIEF, PROMPT and (for the
              reviewer) EFFORT follow it
    CONTINUE: after an AGENT whose job is a follow-up the worker that did an
              earlier job of this session may take (or the same job, to
              ask its agent for the result file it didn't write), that job,
              `<worker>-<n>`, with ` (agent <id>)` when the plugin's hook
              recorded its agent id: send the PROMPT to that worker; when it
              can't be reached, spawn the AGENT with the same PROMPT. In
              --json, a list parallel to AGENT, "" for an agent with none,
              and left out when no agent has one
    BRIEF:    the brief file written for it
    PROMPT:   the one-line prompt to give the Agent tool (no `model` parameter)
    EFFORT:   for the reviewer only, after its PROMPT: the Agent tool's
              `effort` parameter to spawn it with, `high` or `xhigh`: the
              effort its review pass started at, which is the plan's
              `Review effort:` line (high when the plan has none), and xhigh
              on a high-risk run whatever the plan says. In --json,
              EFFORT is a list parallel to AGENT, "" for an agent with none,
              and left out when no agent has one
    BUDGET:   the round this action spent, and what is left
    SUMMARY:  lines to show the user before asking (exit 5)
    QUESTION: the AskUserQuestion JSON (exit 5)
    REPORT:   what to tell the user (exits 4 and 6)
    AFTER:    a command to run once the action is done; for a question,
              `"<answer>" → <command>`, one per answer
    RULE:     the rule that chose the action (--explain; also when the quality
              gate runs again, every check whole, because CI can't be watched)
    RECORDED: each worker result `next` recorded before deciding,
              `<worker>-<n>: <status> <next>`, or `<worker>-<n>: refused
              (<token>)` (it is then briefed again with the issues). Under
              --explain nothing is recorded: with a result waiting, the action
              says `next` would record it first

--explain only looks: it prints the action `next` would take and the rule that
chose it, but writes no brief, spends no round, applies nothing and saves
nothing. Run `next` without it to act.

Every path and value in a printed command is shell-quoted. A `<...>`
placeholder (a reason, a commit subject) sits in single quotes: replace it,
inside them, with text that holds no single quote (rephrase, or use the
typographic apostrophe U+2019). Nothing else is special inside single quotes,
so the text needs no other escaping.

Exit codes:
    0  an action to take
    2  could not run (no state.json, an artifact unreadable, a check that could
       not run; with --repo: no --task, an unreadable ticket text file, an
       unsafe scratch folder) — never a pass
    3  the run is complete
    4  stop and report: tell the user the REPORT lines; with a QUESTION, ask
       how to go on and run the AFTER line for the answer (an `override`
       command; a typed answer is the fixer's instruction), then `next`;
       otherwise do nothing more
    5  ask the user: show SUMMARY, ask QUESTION, run the AFTER line for the answer
    6  a checkpoint: run the AFTER command, give the user its message, stop
`next` never exits 1: a step it could not take is a stop (4) that says why.

While Phase 1's setup is not done, `next --dir` runs `init --continue`
itself: it waits on setup (exit 0 with `next --dir` as AFTER while it still
runs), and after a failed setup the user came back to (`resume`, then
`next`), runs it again from the profile the run was made from
(`.auto-dev/profile-origin.json`: the saved file read again, less the checks
dropped at creation; the run's own profile.yml; or .auto-dev.yml). A failed
setup is a stop with no QUESTION, as is a setup stop before the run exists:
the REPORT says how to go on.

Checkpoint: once this session has written CHECKPOINT_EVENTS events to state.json
(80, or `checkpoint_events` in .auto-dev.yml), `next` ends the session at the
next clean point with exit 6 and `handoff --checkpoint`, so no session's context
grows without bound. A clean point is one where the step would be an action
(exit 0) and no brief is in flight: a stop or a question the step would print
comes first. A stop that only a write would reveal (one found
after starting a review pass) comes in the next session
instead. A new session says `auto-dev continue` and picks up where this one
stopped; resuming after a checkpoint lifts no stop, since nothing was fixed in
between.

Metrics: whenever `next` (not --explain) exits 3 or 4 for a run, it writes
.auto-dev/metrics.json from state.json: spawns per worker, each spawn's
seconds and tokens (null when the plugin's hook recorded none), each gate's
wait for the user (from the first time `next` asked it, kept in
state["asked"], to the answer), rounds, stops by their number in
references/tables.md (each counted once while `next` keeps reporting it),
refused results, review findings kept and dropped, events and the build's
diff size (lib/metrics.py). `next --repo` writes it too when setup failed in the
run it created (exit 4; that stop is not counted), and a step `next` could not
take (exit 4) writes it from the run as saved. It writes the same file to
<metrics-dir>/<repo folder>/<branch>.json, so it outlives the worktree;
<metrics-dir> is $AUTO_DEV_METRICS_DIR, else $XDG_CONFIG_HOME/auto-dev/metrics,
else ~/.config/auto-dev/metrics. A file it can't write is said on stderr and
changes neither the output nor the exit code, with one exception: when the copy
was not written, the worktree question and its 'Remove it' ACTION say so and
name .auto-dev/metrics.json, so the user can save it before the worktree is
removed, or keep it (the ACTION names `gate cleanup keep`). Until
`cleanup-worktree` has removed it, a later `next` gives that ACTION again, and
`resume` picks the run up (RESUME) for it; a removal git refuses records the
worktree as kept, which finishes the run.

A brief issued but not yet recorded is waited for while it was sent out in
this session, after the latest retry at a stop and less than 3 hours ago
(IN_FLIGHT_HOURS). It is re-issued as the same spawn after a new session (a
cut-off session, say), after a retry at a stop (`override retry`, or a
fixer's FIXED), once 3 hours have passed, or with `--reissue`; while any
brief is waited for, nothing is re-issued. One `next` refused is re-issued
as a new brief that carries the refused issues (as `brief --retry <n>`
writes). Spawned three times with no usable result, it stops; a brief that
stop ended is no longer waited for, so the stop is asked again. Before each
re-issue, a worker of this session that the hook saw stop with no result file
is asked once to write it (above). A worker whose
agent file caps its turns (`maxTurns`: the coder, the acceptance tester) and
that ended with no result file is instead re-issued once as a new brief whose
previous_issues keeps the issues its last brief carried and tells it to keep
its earlier edits and finish (a coder's also gets the deviations and blocked
lists its earlier spawn wrote); ending with no result file again, since the
last resume or lifting retry, stops (stop 7). A stop on a
worker (blocked, failed twice, never returned) is lifted by `resume`: the
next session spawns that worker again. A stop on a result (a red quality gate, an impossible spec)
comes back until the user overrides it. Every stop but a gate's
Stop, a setup stop (before the run exists, or a failed setup) and a merge of
unknown outcome prints a QUESTION and is
saved as state["stop"]: `autodev.py override` records the answer (the fixer
with the user's instruction, a retry, a sign-off where the stop allows one,
talk, leave), and the next `next` acts on it, running only the step that
stopped again, at no round. The budget stop's question offers rounds to add
instead of a retry or a sign-off: once the user adds them (`autodev.py budget
raise --by <n>`), the next `next` takes the step that stopped, spending one of
them.
"""

import copy
import hashlib
import json
import re
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import (
    appeared,
    base_gate,
    base_merge,
    briefs,
    cmd_checks,
    cmd_gate,
    cmd_review,
    cmd_ship,
    cmd_tests,
    cmd_work,
    contract,
    judgment,
    metrics,
    mutation_run,
    overrides,
    pr_comments,
    tree_guard,
)
from . import artifacts as art
from . import questions as cq
from . import state as st
from .cmd_ship import changed_paths
from .cmd_state import refund_round, spend_round
from .output import (
    ACTION_KEYS,
    CANNOT_RUN,
    NEXT_ACTION,
    NEXT_ASK,
    NEXT_BOUNDARY,
    NEXT_COMPLETE,
    NEXT_STOP,
    Fail,
    action_lines,
)
from .proc import git, run

SCRIPTS = Path(__file__).resolve().parent.parent
AUTODEV = SCRIPTS / "autodev.py"
MAX_EMITS = 3
# The least effort a high-risk run's reviewer runs at (review_effort).
HIGH_RISK_EFFORT = "xhigh"
# Review passes in a row that each found must-fix issues, after which the next
# correction goes to the planner first (reconsider_due).
REVIEW_PASSES = 3
# The planner's decisions in a row on one kind of question (a condition that
# reads two ways, a step the coder stopped), each free: a loop between two
# workers ends there. A step the coder stopped again then goes to the user
# (stop 22, decisions_since); a condition that still reads two ways is built as
# the acceptance tester read it, and the ready-for-review gate asks the user.
PLAN_DECISIONS = 3
BLOCKED_RULE = f"the coder returned BLOCKED again after the planner's {PLAN_DECISIONS} decisions"
# A brief sent out this long ago with no result is sent out again unasked: a
# backstop for a worker lost without a notification.
IN_FLIGHT_HOURS = 3
CHECKPOINT_EVENTS = 80  # about 35 workers; tune on the fixture repo
JIRA_DEFAULTS = {"in_progress": "In Progress", "in_review": "In Review", "done": "Done"}
# Workers whose results make a change (Phases 4-6); the quality gate follows.
LOOP = ("coder", "acceptance-tester", "planner")
NONE = ("none", "", None)
ONLY_RE = art.ONLY_RE
ENTRY_POINT_SCOPE = "ALL CONDITIONS whose checks call an entry point the revised plan changed"
GAP_NOTE = "the gaps check-manifest found:"
# The stop's number and whether it counts (metrics.json): main() reads it,
# show() drops it.
TALLY = "TALLY"
# The ACTION to print instead when the metrics copy could not be written
# (main_step's "Remove it"): main() swaps it in, show() drops it.
UNSAVED = "UNSAVED"
# The artifact dir of the run `next --repo` created and whose setup failed:
# main() writes its metrics, show() drops it.
RUN_DIR = "RUN_DIR"
# Set on an action whose RULE is printed without --explain too, because it
# says why a step runs again (the quality gate, every check whole, once CI
# can't be watched): show() drops it.
SHOW_RULE = "SHOW_RULE"
FILL = ("replace each '<...>' placeholder, inside its single quotes, with text that "
        "holds no single quote (rephrase, or use the typographic apostrophe U+2019)")


def add_arguments(parser):
    parser.add_argument("--dir", default=".auto-dev", help="the run's .auto-dev/")
    parser.add_argument("--repo", help="before the run exists: the checkout to set it up "
                                       "from (Phase 1); needs --task")
    parser.add_argument("--task", help="with --repo: the task, one line (the ticket key "
                                       "when there is a ticket)")
    parser.add_argument("--ask", help="with --repo: the task restated in 1-2 sentences, "
                                      "in the user's words")
    parser.add_argument("--ticket", help="with --repo: the Jira key, when there is a ticket")
    parser.add_argument("--base", help="with --repo: the branch to cut the run from and "
                        "open the PR into, for this run (over .auto-dev.yml's "
                        "branches.base and the repo's default branch)")
    parser.add_argument("--ticket-url", help="with --repo: the ticket's link")
    parser.add_argument("--ticket-text-file", metavar="PATH",
                        help="with --repo: a file holding the ticket's summary and "
                             "description, given to the planner verbatim")
    parser.add_argument("--jira", help="with --repo: Jira availability, for profile.md")
    parser.add_argument("--max-wait", type=int, default=90,
                        help="seconds one call waits on the run's setup (default 90)")
    parser.add_argument("--explain", action="store_true",
                        help="print the action and the rule that chose it, changing "
                             "nothing")
    parser.add_argument("--reissue", action="store_true",
                        help="send out again every brief that has no result yet, even "
                             "one sent out in this session: only once every agent it "
                             "was sent to returned without writing its result file")


def q(value):
    """`value` quoted for a shell command the orchestrator copies."""
    return shlex.quote(str(value))


class Preview(Exception):
    """--explain reached a step that writes: what it would do, and why."""

    def __init__(self, what, rule):
        super().__init__(what)
        self.what, self.rule = what, rule


class Ctx:
    """The run as `next` sees it, and the one action it decides on."""

    def __init__(self, args):
        try:
            self.state = st.load(args.dir)
        except st.StateError as exc:
            raise Fail(str(exc), CANNOT_RUN, "ERROR") from None
        self.dir = args.dir
        self.ad = Path(self.state["artifact_dir"])
        self.wt = self.state["worktree"]
        self.p6 = self.state.setdefault("phase6", {})
        self.dirty = False
        self.quiet = False  # state["stop"] changed: saved, but not an event of its own
        self.recorded = []  # the RECORDED lines of the results this call recorded
        self.readonly = bool(getattr(args, "explain", False))
        self.reissue = bool(getattr(args, "reissue", False))
        self.probing = False
        self.peeked = {}
        self.prev_stopped = None  # the budget stop the last `next` saved, if any
        self.token_cache = None  # the plugin hook's tokens lines, read once (stopped_agent)
        if not self.readonly:  # a run started before 5.3: its files under their codes
            for name in art.rename_legacy_files(self.ad):
                st.add_note(self.state, f"renamed {name} (conditions are named by code "
                        "from 5.3 on)")
                self.dirty = True

    # ------------------------------------------------------------ reading

    @property
    def log(self):
        # A result the user set aside at a stop (`override retry`, or a fix)
        # is not read: its step runs again.
        return sorted((e for e in self.state.get("log", []) if not e.get("aside")),
                      key=lambda e: e.get("seq", 0))

    def recs(self, workers=None, after=0, mode=None, ok=True, before=None):
        if isinstance(workers, str):
            workers = (workers,)
        return [e for e in self.log
                if (workers is None or e["worker"] in workers)
                and e.get("seq", 0) > after
                and (before is None or e.get("seq", 0) < before)
                and (mode is None or e.get("mode") == mode)
                and (not ok or e.get("status") == "ok")]

    def last(self, workers=None, **kw):
        found = self.recs(workers, **kw)
        return found[-1] if found else None

    def gate(self, name, after=0):
        found = [g for g in self.state["gates"]
                 if g["gate"] == name and g.get("seq", 0) > after]
        return found[-1] if found else None

    def mark(self, step):
        return self.state.get("marks", {}).get(step)

    def cmd(self, *args):
        return " ".join(q(w) for w in ("python3", AUTODEV, *args, "--dir", self.ad))

    def resumed(self):
        # A retry at a stop lifts what a new session lifts (overrides.lift).
        return max(self.state.get("resumed_seq", 0), self.state.get("lifted_seq", 0))

    def probe(self):
        """A read-only copy, to see what `next` would do without doing it."""
        other = copy.copy(self)
        other.state = copy.deepcopy(self.state)
        other.p6 = other.state.setdefault("phase6", {})
        other.readonly, other.dirty, other.peeked = True, False, {}
        other.probing = True  # it still fetches, so a new push is seen before a checkpoint
        return other

    # ------------------------------------------------------------ writing

    def seq(self):
        return st.seq(self.state)

    def start(self, number):
        entry = st.phase(self.state, number)
        if entry["status"] == "pending":
            st.set_phase(self.state, number, "in-progress")
            entry["started_seq"] = self.seq()
            self.dirty = True
        return entry.get("started_seq", 0)

    def finish(self, number, notes=None):
        st.set_phase(self.state, number, "done", notes)
        self.dirty = True

    def save(self):
        if (self.dirty or self.quiet) and not self.readonly:
            st.save(self.dir, self.state, count_event=self.dirty)

    def would(self, what, rule):
        """Under --explain, stop before a step that writes a file or git."""
        if self.readonly:
            raise Preview(what, rule)

    def peek(self, worker):
        """The brief number write_brief would give `worker` next (--explain)."""
        n = self.peeked.get(worker) or cmd_work.next_number(self.ad / "briefs", worker) - 1
        self.peeked[worker] = n + 1
        return n + 1

    def spend(self, spend_id, what):
        outcome = spend_round(self.state, spend_id, what)
        if outcome == "spent":
            self.dirty = True
        b = self.state["budget"]
        if outcome == "exhausted":
            return None
        verb = ("already spent" if outcome != "spent" else
                "would spend" if self.readonly else "spent")
        return f"{verb} `{spend_id}` ({what}); {b['remaining']} of {b['total']} left"


# ---------------------------------------------------------------- actions

def action(text, rule, **lines):
    return {"code": NEXT_ACTION, "ACTION": text, "RULE": rule, **lines}


def stop(report, rule, retry=None, signoff=None, no_signoff=None, kind=None,
         after_fix=None, number=None, count=True):
    """A stop. With `retry` (what `override retry` does: results to set aside,
    phase6 keys to clear, a stop to lift, a correction to reopen), the user can
    override it: `next` asks how (stop_point). `signoff` is what a sign-off
    does (a result to rewrite as passed, results to set aside, a correction id
    to drop); with none, `no_signoff` says why it isn't offered. `number` is
    the stop condition's number in references/tables.md (None for one it
    doesn't number), counted in metrics.json unless `count` is false (a
    hold); show() never prints it."""
    result = {"code": NEXT_STOP, "ACTION": "stop and report to the user; do nothing more",
              "REPORT": report, "RULE": rule, TALLY: {"number": number, "count": count}}
    if retry is not None:
        result["OVERRIDE"] = {"retry": retry, "signoff": signoff, "kind": kind,
                              "no_signoff": None if signoff else (
                                  no_signoff or "there is no result to accept"),
                              "after_fix": after_fix}
    return result


def job_of(rec):
    return [rec["worker"], rec["n"]]


def spawn(c, worker, mode=None, sets=None, rule="", budget=None):
    return spawn_many(c, [(worker, mode, sets or {})], rule, budget)


def spawn_many(c, jobs, rule, budget=None):
    """Spawn each (worker, mode, sets[, agent]) job in one message."""
    agents, briefs_, prompts, efforts, continues = [], [], [], [], []
    for job in jobs:
        worker, mode, sets = job[:3]
        job_agent = job[3] if len(job) > 3 else None
        kept, used = kept_texts(c, worker), briefs.slots(worker, mode)
        # The coder is told only in a correction for PR comments, which may
        # ask to change what the user kept.
        told = worker != "coder" or str(sets.get("comments") or "none") != "none"
        sets = {**sets, **{slot: kept[slot] for slot in KEPT_SLOTS.get(worker, ())
                           if told and slot in kept and slot in used}}
        if "checks_reading" in used and "checks_reading" not in sets:
            # A condition whose planner decisions ran out: the build follows
            # the checks, whatever PLAN.md's Assumptions say (lib/questions.py).
            reading = cq.checks_text(c.state, c.ad)
            if reading:
                sets["checks_reading"] = reading
        if c.readonly:
            n = c.peek(worker)
            path = c.ad / "briefs" / f"{worker}-{n}.md"
        else:
            path, _ = cmd_work.write_brief(c.state, c.ad, worker, mode, dict(sets))
            c.dirty = True
            n = int(path.stem.rsplit("-", 1)[1])
        entry = {"worker": worker, "n": n} if c.readonly else c.state["briefs"][-1]
        earlier = earlier_job(c, worker) if (worker, mode) in FOLLOW_UPS and \
            not reconsidering(c, worker, mode, sets) else None
        back = sent_back_to(c, worker, mode)
        if back is not None:
            # Blocked twice running: the job goes back once, offered to the
            # worker that returned the second one (write_brief marks the
            # brief sent_back), before stop 6 (not_ok).
            earlier = back
        token, prompt = follow_up(c, entry, earlier, path)
        agents.append(job_agent or f"auto-dev:{worker}")
        briefs_.append(str(path))
        prompts.append(prompt)
        efforts.append(effort_for(c, worker))
        continues.append(token)
    return spawn_lines(agents, briefs_, prompts, rule, budget, efforts, continues)


# The follow-up jobs `next` offers to the worker that did the job they build on
# (`continue_workers`, on unless .auto-dev.yml turns it off), as (worker, mode).
# A judge's later look is never one: the reviewer and the acceptance
# tester's repair mode always go to a
# fresh spawn, and so does the planner's revision that reconsiders the
# approach after REVIEW_PASSES review passes (reconsidering). pending_briefs
# offers the rest, for any worker, a judge too: a job `record` refused, and a
# capped worker's re-spawn. Each is the same job again, so it goes back to the
# worker that did it, never to an earlier pass's.
FOLLOW_UPS = {("planner", "revise"), ("coder", "correction"), ("coder", "verify")}


def reconsidering(c, worker, mode, sets):
    """Whether this is the planner's revision that reconsiders the approach
    after REVIEW_PASSES review passes (corr_coder): it always goes to a fresh
    spawn, since the planner that wrote the plan is anchored on its approach."""
    return worker == "planner" and mode == "revise" and bool(sets.get("direction")) and \
        any(k.get("reconsider") == sets["direction"] for k in c.p6.get("corrections") or [])


def session_start(c):
    """The event this session started at: a checkpoint or `resume` since a
    worker returned means it is gone, with the session that spawned it."""
    return max(c.state.get("session_seq", 0), c.state.get("checkpoint_seq", 0))


def earlier_job(c, worker):
    """The brief entry of `worker`'s newest recorded job, or None."""
    done = [e for e in c.log if e["worker"] == worker]
    return brief_entry(c, worker, done[-1]["n"]) if done else None


def may_continue(c, earlier):
    """Whether a follow-up may go to the worker that did brief entry
    `earlier`: the run allows it and that job was last sent out in this
    session."""
    if earlier is None or c.state["settings"].get("continue_workers", True) is False:
        return False
    return issued(earlier)[1] >= session_start(c)


def was_sent_back(c, rec):
    """Whether result `rec`'s job was the one send-back of a job blocked twice
    (cmd_work.write_brief marks it), or a retry of it (`record` refused it, or
    it was a capped worker's re-spawn)."""
    seen, at = set(), brief_entry(c, rec["worker"], rec["n"])
    while at is not None and at["n"] not in seen:
        if at.get("sent_back"):
            return True
        seen.add(at["n"])
        at = brief_entry(c, rec["worker"], at["retry"]) if at.get("retry") is not None \
            else None
    return False


def send_back(c, rec):
    """The brief entry of result `rec`, the second `blocked` running on its
    job (cmd_work.blocked_twice: never a lookup, the fixer or the reviewer),
    when the job goes back once more before stop 6: `continue_workers` is on
    and `rec`'s job was not itself the one sent back. Otherwise None. The step
    spawns the job again, with BLOCKED_AGAIN; spawn_many offers it to `rec`'s
    worker when that worker was sent out in this session (follow_up), and
    otherwise it goes to a fresh spawn (after a checkpoint, say)."""
    if c.state["settings"].get("continue_workers", True) is False:
        return None
    if not cmd_work.blocked_twice(c.state, rec["worker"], rec.get("mode")):
        return None
    if was_sent_back(c, rec):
        return None
    return brief_entry(c, rec["worker"], rec["n"])


def sent_back_to(c, worker, mode):
    """The brief entry of the job a spawn of `worker` in `mode` goes back to
    (send_back), when its two newest results are blocked; otherwise None."""
    if not cmd_work.blocked_twice(c.state, worker, mode):
        return None
    latest = c.last(worker, mode=mode, ok=False, after=c.resumed())
    return send_back(c, latest) if latest is not None else None


def agent_of(c, job_):
    """The agent id the plugin's hook recorded for job `job_` (the tokens
    file, lib/metrics.py), or "" when it recorded none."""
    found = [line.get("agent") for line in metrics.token_lines(c.state)
             if line["job"] == job_ and isinstance(line.get("agent"), str)]
    return found[-1] if found else ""


def follow_up(c, entry, earlier, path):
    """(the CONTINUE value, the PROMPT) for brief entry `entry` at `path`: when
    the job may go to the worker that did brief entry `earlier`, its job and
    agent id with a prompt that serves that worker and a fresh spawn alike
    (cmd_work.prompt_for), and its short brief written beside the whole one;
    otherwise "" and the usual prompt."""
    if not may_continue(c, earlier):
        return "", cmd_work.prompt_for(path)
    if c.readonly:
        since = cmd_work.since_path(c.ad, entry["worker"], entry["n"])
    else:
        since = cmd_work.write_since(c.ad, entry, earlier)
        if since is None:
            return "", cmd_work.prompt_for(path)
        c.dirty = True
    job_ = cmd_work.job(earlier["worker"], earlier["n"])
    agent = agent_of(c, job_)
    return (f"{job_} (agent {agent})" if agent else job_,
            cmd_work.prompt_for(path, since, earlier))


def spawn_lines(agents, briefs_, prompts, rule, budget=None, efforts=None,
                continues=None):
    """efforts, when any is set, parallels agents ("" for an agent spawned at its
    own effort); so does continues ("" for an agent that only goes to a fresh
    spawn). No AFTER line: the next `next` records what they return."""
    efforts = efforts if efforts and any(efforts) else None
    continues = continues if continues and any(continues) else None
    if len(agents) == 1 and continues:
        what = (f"send the PROMPT to the worker that did {continues[0].split()[0]} "
                "(the CONTINUE line; SKILL.md, _The loop_), or, when you can't reach "
                f"it, spawn {agents[0]} with the PROMPT, in the foreground (the Agent "
                "tool's `run_in_background: false`); once it returned, run `next` "
                "(it records its result)")
    elif len(agents) == 1:
        what = (f"spawn {agents[0]} with the PROMPT, in the foreground (the Agent "
                "tool's `run_in_background: false`); once it returned, run `next` "
                "(it records its result)")
    else:
        what = (f"spawn these {len(agents)} agents in one message, in parallel, each "
                "with its PROMPT; once every agent returned, run `next` (it records "
                "their results)")
        if continues:
            what += (" (an agent with a CONTINUE line: send its PROMPT to the worker "
                     "that line names instead, when you can reach it)")
    if efforts:
        what += ", passing its EFFORT as the Agent tool's `effort` parameter"
    return action(what, rule, AGENT=agents, CONTINUE=continues, BRIEF=briefs_,
                  PROMPT=prompts, EFFORT=efforts, BUDGET=budget)


def plan_effort(c):
    """The reviewer's effort the plan recommends; high when it names
    something else (a fix at a stop may have edited the line)."""
    try:
        value = art.review_effort(art.read(c.ad / "PLAN.md"))
    except art.ArtifactError:
        value = None
    return value if value in art.REVIEW_EFFORTS else art.DEFAULT_REVIEW_EFFORT


def review_effort(c):
    """The effort a review pass starts at: the plan's `Review effort:`, and at
    least HIGH_RISK_EFFORT on a high-risk run. Depth is matched to risk by
    effort, never by more reviewers."""
    effort = plan_effort(c)
    if c.state.get("high_risk") and \
            art.REVIEW_EFFORTS.index(effort) < art.REVIEW_EFFORTS.index(HIGH_RISK_EFFORT):
        return HIGH_RISK_EFFORT
    return effort


def effort_for(c, worker):
    """The Agent tool's `effort` for a spawn: the reviewer runs at its review
    pass's effort (review_effort, noted when the pass started); every other
    worker at its agent file's, so ""."""
    if worker != "reviewer":
        return ""
    passes = c.p6.get("passes") or []
    return (passes[-1].get("effort") if passes else None) or review_effort(c)


def ask(c, gate, summary, questions, answers, rule, key=None):
    """A gate or pause: answers is [(option label, command)]. `key` is the
    gate `autodev.py gate` records the answer under: the first time it is
    asked since its last answer is kept (state["asked"]), quietly, so
    metrics.json can tell the time a person took from the run's own. A brief
    written or sent out again, or a stop, clears the stamps (cmd_work.write_brief,
    pending_briefs, main): the work between two asks is not the person's."""
    if key and not c.readonly and key not in (c.state.get("asked") or {}):
        c.state.setdefault("asked", {})[key] = st.now()
        c.quiet = True
    return {"code": NEXT_ASK,
            "ACTION": f"show the user SUMMARY, then ask QUESTION with AskUserQuestion "
                      f"({gate}); run the AFTER line for their answer ({FILL})",
            "SUMMARY": summary, "QUESTION": json.dumps({"questions": questions}),
            "AFTER": [f'"{label}" → {command}' for label, command in answers],
            "RULE": rule}


def exhausted(c, what, extra=""):
    """The budget stop: no round left for `what`. Saved with the stop, so
    `budget raise` knows the run stopped here; the next `next` clears it first
    (decide) and sets it again if the step stops on the budget once more."""
    first = c.prev_stopped
    c.state["budget"]["stopped"] = {"seq": first["seq"] if first else c.seq(),
                                    "what": what}
    c.dirty = True
    return stop([f"The iteration budget is used up ({c.state['budget']['total']} "
                 f"rounds): {what}." + (f" {extra}" if extra else ""),
                 ("Rounds the user adds go on from this step, which spends one of them: "
                  f"`{c.cmd('budget', 'raise', '--by', '<n>')}` with their number (1 to "
                  "10), whenever they ask, then `next`. Or a fixer does what they type "
                  "instead, or they leave the run here (the worktree stays)."),
                 f"State and artifacts: {c.ad}"], f"the budget is used up: {what}",
                retry={}, kind="budget",
                no_signoff="what is open needs a round, or the fix you type", number=11)


# ---------------------------------------------------------------- overriding a stop
#
# A stop on a result (a red quality gate, an impossible spec, a criterion a
# worker found wrong, a commit that failed, …) or on a worker that failed twice is not final: the
# user says how to go on. `next` saves the stop as state["stop"] and asks: a
# typed answer is an instruction for the fixer, the one worker that acts only
# on the user's words; or the user fixed it themselves (retry), signs it off
# where the stop allows, talks it through, or leaves it. `autodev.py override`
# records the answer (overrides.py); the fixer's result is settled here.

STOP_OPTIONS = {
    "approve": ("Approve the fixer's proposal",
                "The fixer runs again and does what it proposed."),
    "retry": ("I fixed it myself",
              "Only the step that stopped runs again, at no round."),
    "signoff": ("Sign off and go on",
                ("Accept the result as it is: the run goes on as if the step passed. "
                 "Named in the PR body.")),
    "talk": ("Let's talk it through",
             "Discuss the stop first; nothing is recorded, and the question comes back."),
    "leave": ("Leave it stopped",
              "The run stays here and the worktree is kept; a new session asks again."),
}
TYPED = "<a typed answer>"


# The budget stop's answers (#11): rounds to add, each with its own AFTER line.
ADD_ROUNDS = (1, 2, 3)
TYPED_ROUNDS = "<a typed number of rounds, 1 to 10>"


def add_rounds_label(n):
    return f"Add {n} round" + ("" if n == 1 else "s")


def stop_point(c, result):
    """Save a stop the user can override as state["stop"] and ask how to go
    on; any other step clears the saved stop."""
    spec = result.pop("OVERRIDE", None)
    if spec is None:
        if not c.readonly and c.state.pop("stop", None) is not None:
            c.quiet = True
        return result
    report, rule = list(result.get("REPORT") or []), result.get("RULE", "")
    prev = c.state.get("stop") or {}
    entry = {"rule": rule, "report": report, **spec,
             "phase": (st.first_open_phase(c.state) or (6, None))[0],
             "seq": prev["seq"] if prev.get("rule") == rule else c.seq()}
    if not c.readonly and prev != entry:
        c.state["stop"] = entry
        c.quiet = True
    last = overrides.latest(c.state)
    if last and last["choice"] == "leave" and last["seq"] > c.resumed() and \
            last["stop"].get("rule") == rule and not raised_since(c, last["seq"]):
        result["REPORT"] = report + [
            ("The user chose to leave the run stopped here; the worktree stays. A new "
             "session (`auto-dev continue`) asks again how to go on.")]
        return result
    return ask_at_stop(c, result, entry, last)


def raised_since(c, seq):
    """Whether the user added rounds (`budget raise`) after event `seq`: a
    "Leave it stopped" before it no longer holds, so a later budget stop asks
    again."""
    return any(r.get("seq", 0) > seq for r in c.state["budget"].get("raises") or [])


def ask_at_stop(c, result, entry, last):
    fix = last if last and last["choice"] == "fix" and \
        last["stop"].get("rule") == entry["rule"] else None
    summary = fixer_summary(fix)
    if entry.get("kind") == "budget":
        if fix and fix.get("status") == "fixed" and not fix.get("changed"):
            summary.append("The fixer returned FIXED but changed nothing, so what is open "
                           "is still open and still needs a round"
                           + (f" (its report: {fix['report']})" if fix.get("report") else "")
                           + ".")
        return ask_for_rounds(c, result, summary,
                              proposed=(fix or {}).get("status") == "proposed")
    status = (fix or {}).get("status")
    keys = ["approve" if status == "proposed" else "retry"]
    if entry.get("signoff"):
        keys.append("signoff")
    keys += ["talk", "leave"]
    commands = {
        "approve": c.cmd("override", "approve"),
        "retry": c.cmd("override", "retry", "--text", "<what the user changed>"),
        "signoff": c.cmd("override", "signoff", "--text", "<why the user accepts it>"),
        "talk": c.cmd("override", "talk"),
        "leave": c.cmd("override", "leave"),
    }
    question = {"question": ("The run stopped: " + entry["rule"] + ". Type how to fix it "
                             "(a fixer agent does that, and lists anything else it changes), or "
                             "pick one:"),
                "header": "Stopped", "multiSelect": False,
                "options": [{"label": STOP_OPTIONS[k][0], "description": STOP_OPTIONS[k][1]}
                            for k in keys]}
    if not entry.get("signoff"):
        summary.append(f"It can't be signed off: {entry['no_signoff']}.")
    result.update({
        "ACTION": ("tell the user the REPORT lines (and SUMMARY), then ask QUESTION with "
                   "AskUserQuestion. A typed answer (Other) is the user's instruction for "
                   f'the fixer: run the "{TYPED}" AFTER line with their words. Otherwise run '
                   "the AFTER line for their pick. Then run `next`, except after \"Leave it "
                   f'stopped": stop there ({FILL})'),
        "SUMMARY": summary, "QUESTION": json.dumps({"questions": [question]}),
        "AFTER": [f'"{TYPED}" → ' + c.cmd("override", "fix", "--text",
                                            "<what the user said>")]
                 + [f'"{STOP_OPTIONS[k][0]}" → {commands[k]}' for k in keys]})
    return result


def fixer_summary(fix):
    """What the fixer the user asked for at this stop did, when it did not fix it."""
    status = (fix or {}).get("status")
    if status == "proposed":
        return [("The fixer needs the user's consent for a change to PLAN.md, an "
                 "acceptance check, a dependency or CI that the instruction does not ask "
                 f"for, so it changed nothing. Its proposal is in {fix['report']} "
                 "(section Proposal): read it to the user before asking.")]
    if status == "cannot":
        return [("The fixer could not carry out the instruction and changed "
                 f"nothing; why is in {fix['report']} (section Why not).")]
    if status == "failed":
        return ["The fixer did not finish" + (
            f"; what it changed was put back ({', '.join(fix['undone'])})"
            if fix.get("undone") else "") + ". What it said is in its reply."]
    return []


def ask_for_rounds(c, result, summary, proposed=False):
    """The budget stop's question (#11): add 1, 2 or 3 rounds (a typed number
    up to 10 too), each a `budget raise`, after which `next` takes the step
    that stopped; a typed instruction for the fixer instead; or leave it.
    AskUserQuestion takes four options: when the fixer proposed something,
    approving it takes the place of "Add 3 rounds" (a typed 3 still adds
    them)."""
    picks = [(add_rounds_label(n),
              (f"Adds {n} round{'' if n == 1 else 's'} to the budget; the run goes on "
               "from the step that stopped, spending one."),
              c.cmd("budget", "raise", "--by", str(n)))
             for n in (ADD_ROUNDS[:-1] if proposed else ADD_ROUNDS)]
    if proposed:
        picks.append((*STOP_OPTIONS["approve"], c.cmd("override", "approve")))
    picks.append((*STOP_OPTIONS["leave"], c.cmd("override", "leave")))
    question = {"question": ("The run stopped: no round of the iteration budget is left. "
                             "Pick how many rounds to add (the run goes on from the step "
                             "that stopped), or type how to fix it instead (a fixer agent "
                             "does that, and lists anything else it changes), or a number of "
                             "rounds up to 10:"),
                "header": "Budget", "multiSelect": False,
                "options": [{"label": label, "description": text}
                            for label, text, _ in picks]}
    result.update({
        "ACTION": ("tell the user the REPORT lines (and SUMMARY), then ask QUESTION with "
                   "AskUserQuestion. A typed answer (Other) that is only a whole number "
                   f'from 1 to 10 runs the "{TYPED_ROUNDS}" AFTER line with that number '
                   "(if `budget raise` refuses it, ask again); any other typed answer is "
                   f'the user\'s instruction for the fixer: run the "{TYPED}" AFTER line '
                   "with their words. Otherwise run the AFTER line for their pick. Then "
                   'run `next`, except after "Leave it stopped": stop there '
                   f"({FILL})"),
        "SUMMARY": summary, "QUESTION": json.dumps({"questions": [question]}),
        "AFTER": [f'"{label}" → {command}' for label, _, command in picks[:-1]]
                 + [f'"{TYPED_ROUNDS}" → ' + c.cmd("budget", "raise", "--by", "<n>"),
                    f'"{TYPED}" → ' + c.cmd("override", "fix", "--text",
                                            "<what the user said>"),
                    f'"{picks[-1][0]}" → {picks[-1][2]}']})
    return result


def open_fix(c):
    found = [o for o in overrides.fixes(c.state) if o.get("status") == "open"]
    return found[-1] if found else None


def fix_step(c):
    """The fixer the user asked for at a stop: spawn it, then settle its result.
    None once no fix is open."""
    fix = open_fix(c)
    if fix is None:
        return None
    job = fix.get("job")
    if job is None:
        return fixer_spawn(c, fix)
    rec = next((e for e in c.state.get("log", [])
                if e["worker"] == "fixer" and in_jobs(c, [job], "fixer", e["n"])), None)
    if rec is None:
        return pending_briefs(c) or fixer_spawn(c, fix)
    c.would("settle the fixer's result", "the fixer returned")
    brief = brief_entry(c, "fixer", rec["n"]) or {}
    fix["report"] = str(c.ad / overrides.FIX_DIR / f"fixer-{rec['n']}.md")
    fix["done_seq"] = c.seq()
    c.dirty = True
    if rec.get("status") != "ok" or rec.get("next") != "FIXED":
        fix["status"] = {"NEEDS_CONSENT": "proposed", "CANNOT_FIX": "cannot"}.get(
            rec.get("next") if rec.get("status") == "ok" else None, "failed")
        fix["undone"] = undo_fix(c, brief, rec["n"])
        st.add_note(c.state, f"fixer #{rec['n']} returned {rec.get('status')} "
                    f"{rec.get('next') or ''}: nothing it changed stays; the stop asks again")
        return None
    changed = fix_changes(c, brief)
    beyond = fixer_beyond(fix["report"])
    fix.update({"status": "fixed", "changed": changed, "beyond": beyond,
                "consented": consented(c, changed, beyond, brief),
                "spec_changed": any(p.endswith("/PLAN.md")
                                    for p in changed)})
    stop_ = fix["stop"]
    if stop_.get("after_fix") == "fits":
        overrides.apply_signoff(c.state, {"rewrite": (stop_.get("signoff") or {}).get(
            "rewrite"), "fits": True}, c.seq())
    else:
        overrides.apply_retry(c.state, stop_.get("retry") or {}, c.seq())
    if fix["spec_changed"]:  # a brief still out judges the spec as it is now
        cmd_work.refresh_spec(c.state, c.ad)
    st.add_note(c.state, f"fixer #{rec['n']} fixed it at the user's instruction: "
                + (", ".join(changed) if changed else "no file changed")
                + "; the step that stopped runs again")
    corrs, passes = c.p6.get("corrections") or [], c.p6.get("passes") or []
    open_corr = corrs and not corrs[-1].get("closed") and not (
        passes and passes[-1]["seq"] > corrs[-1]["seq"])
    if open_corr:
        # The open correction runs the gate again, and its review pass covers
        # the fixer's files with its own.
        return None
    bm = c.p6.get("base_merge") or {}
    if bm and not bm.get("committed") and not bm.get("started"):
        # A fix at the base merge's stop: merge_pending_step settles the merge,
        # and the correction it starts covers what the fixer changed.
        return None
    if changed and st.phase(c.state, 6)["status"] == "in-progress":
        c.p6.setdefault("corrections", [])
        c.p6.setdefault("passes", [])
        return start_correction(c, "fix", None, None,
                                "the fixer changed the code or its contract at a stop: "
                                "the quality gate, then (once committed) a review pass "
                                "on what it changed, run again (no round)")
    return None


def scratch(c):
    return tree_guard.scratch(c.wt, c.ad) or ".auto-dev"


def consented(c, changed, beyond, brief):
    """[{path, why}]: what the fixer changed that the gates show beside its
    list beyond the instruction: each dependency manifest it changed, listed
    beyond the instruction or not (a new dependency or only a script: no
    script can tell); each change to CI's configuration, a lock file or
    `.auto-dev.yml` it did not list there, so made at the user's words, which
    the script can't read; and a change to the run's settings in state.json
    (a quality-gate check's command), each setting with its old and new value
    (`setting`: shown whatever the branch's change holds). The contract's own
    changes (PLAN.md, MANIFEST.md, the check files) are shown as contract
    changes instead."""
    try:
        checks = cmd_work.check_paths(c.state, c.ad)
    except art.ArtifactError as exc:
        raise Fail(f"can't tell which files are acceptance checks: {exc}", CANNOT_RUN,
                   "ERROR") from None
    listed = {b["path"] for b in beyond}
    out = []
    for path in changed:
        if path in checks or path.startswith(scratch(c) + "/"):
            continue
        if overrides.manifest_file(path):
            out.append({"path": path, "why": "a dependency manifest changed"})
            continue
        if path in listed:
            continue
        why = overrides.needs_consent(path, scratch(c), checks)
        if why:
            out.append({"path": path, "why": why})
    before = brief.get("settings")
    if before is not None and c.state.get("settings") != before:
        moved = setting_changes(before, c.state.get("settings") or {})
        out.append({"path": f"{scratch(c)}/state.json", "setting": True,
                    "why": "the run's settings changed: " + "; ".join(moved)})
    return out


def setting_changes(old, new, at="settings"):
    """Each setting that differs, as `settings.gate[1].command: "a" → "b"`:
    dicts by key and lists of one length by position, down to the values
    that changed, each shown at most 120 characters."""
    if isinstance(old, dict) and isinstance(new, dict):
        return [line for k in sorted(set(old) | set(new), key=str)
                for line in setting_changes(old.get(k, MISSING), new.get(k, MISSING),
                                            f"{at}.{k}")]
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        return [line for i, (a, b) in enumerate(zip(old, new))
                for line in setting_changes(a, b, f"{at}[{i}]")]
    if old == new:
        return []

    def shown(value):
        text = "(not set)" if value is MISSING else json.dumps(value, ensure_ascii=False)
        return text if len(text) <= 120 else text[:119] + "…"

    return [f"{at}: {shown(old)} → {shown(new)}"]


MISSING = object()  # a setting one side doesn't have


def fixer_beyond(report):
    """What the fixer changed beyond the user's instruction, from its report's
    section (`record` read it already): the ready-for-review gate shows each
    one. A report that can't be read so is exit 2, never an empty list."""
    try:
        return overrides.beyond(Path(report).read_text(encoding="utf-8"))
    except (OSError, overrides.ReportError) as exc:
        raise Fail(f"cannot read what the fixer changed beyond the instruction in "
                   f"{report}: {exc}", CANNOT_RUN, "ERROR") from None


def fixer_spawn(c, fix):
    """Brief the fixer with the user's words. The tree and the watched artifacts
    are saved first (cmd_work.write_brief), so what it changed can be listed,
    and put back if it ends without fixing."""
    stop_ = fix["stop"]
    c.would("spawn the fixer with the user's instruction",
            "the user said how to fix the stop")
    why = (list(stop_.get("report") or []) if fix.get("gate") == "ready" else
           [f"Why the run stopped: {stop_.get('rule')}"] + list(stop_.get("report") or []))
    result = spawn(c, "fixer", sets={
        "instruction": cmd_review.gate_view.key_text(fix["text"], fix.get("key")),
        "stopped": "\n".join(why)},
        rule="the user said how to fix the stop: the fixer does that, listing any "
             "tooling or other-module change beyond it, and asks first for the plan, a "
             "check, a dependency or CI "
             "(no round)")
    fix["job"] = ["fixer", c.state["briefs"][-1]["n"]]
    c.dirty = True
    return result


def fix_changes(c, brief):
    """The paths fixer job `brief` changed: repo files, and the watched artifacts
    as paths under the worktree."""
    paths = []
    if brief.get("fix_tree"):
        now = tree_guard.snapshot(c.wt, c.ad)
        paths += tree_guard.changed(brief["fix_tree"], now)
    if brief.get("artifacts") is not None:
        paths += [f"{scratch(c)}/{p}"
                  for p in overrides.changed_artifacts(c.ad, brief["artifacts"])]
    if brief.get("settings") is not None and c.state.get("settings") != brief["settings"]:
        paths.append(f"{scratch(c)}/state.json")  # the run's settings
    return paths


def undo_fix(c, brief, n):
    """Put back what a fixer that did not fix changed; the paths put back."""
    undone = []
    if brief.get("fix_tree"):
        now = tree_guard.snapshot(c.wt, c.ad)
        paths = tree_guard.changed(brief["fix_tree"], now)
        if paths:
            left = tree_guard.put_back(c.wt, brief["fix_tree"], paths,
                                       c.ad / overrides.FIX_DIR / f"fixer-{n}.after")
            undone += [p for p in paths if p not in left]
            if left:
                st.add_note(c.state, f"fixer #{n}: could not put back {', '.join(left)}; "
                            "restore them by hand")
    if brief.get("artifacts") is not None:
        paths = overrides.changed_artifacts(c.ad, brief["artifacts"])
        overrides.put_back_artifacts(c.ad, brief.get("artifacts_n", n), paths)
        undone += [f"{scratch(c)}/{p}" for p in paths]
    if brief.get("settings") is not None and c.state.get("settings") != brief["settings"]:
        c.state["settings"] = copy.deepcopy(brief["settings"])  # a gate check's command
        undone.append(f"{scratch(c)}/state.json")
    return undone


# ---------------------------------------------------------------- entry point

def main(args):
    if args.repo:
        result = setup_before_run(args)
        made = result.pop(RUN_DIR, None)
        if made is not None and not args.explain and result["code"] == NEXT_STOP:
            for error in metrics.write(made):  # the run as init left it: no stop counted
                print(error, file=sys.stderr)
        return show(result, args)
    for flag in ("task", "ask", "ticket", "ticket_url", "ticket_text_file", "jira", "base"):
        if getattr(args, flag):
            raise Fail(f"--{flag.replace('_', '-')} needs --repo (it sets a run up)",
                       CANNOT_RUN, "ERROR")
    c = Ctx(args)
    c.max_wait = args.max_wait
    try:
        result = decide(c)
    except Preview as exc:
        result = action(f"next would {exc.what}", exc.rule)
    except art.ArtifactError as exc:
        c.save()
        raise Fail(f"{exc} — a broken artifact: tell the user and stop (the worker "
                   "that wrote it may need re-running)", CANNOT_RUN, "ERROR") from None
    except AssertionError as exc:
        raise Fail(f"next has no rule for this state ({exc}); report it as an "
                   "auto-dev bug", CANNOT_RUN, "ERROR") from None
    except Fail as exc:
        if exc.code == CANNOT_RUN:
            raise
        # A step `next` could not take is a stop, never exit 1; nothing of the
        # step is saved, since it did not happen (the results recorded first were).
        failed = stop([f"`next` could not take its step ({exc.token}): {exc}",
                       ("Tell the user; it is a broken artifact or an auto-dev bug. "
                        f"State and artifacts: {c.ad}")],
                      f"a step failed: {exc.token}", count=False)
        if c.recorded:
            failed["RECORDED"] = c.recorded
        if not c.readonly:
            write_metrics(c)  # the run as saved: nothing of the step was
        return show(failed, args)
    result = stop_point(c, result)
    add_key(c, result)
    if not c.readonly:
        if result["code"] == NEXT_STOP:
            changed = metrics.note_stop(c.state, result.get(TALLY) or {},
                                        result.get("RULE", ""),
                                        (st.first_open_phase(c.state) or (6, None))[0])
            # A gate asked before the stop is timed anew when it is asked again.
            changed = c.state.pop("asked", None) is not None or changed
        else:
            changed = metrics.clear_stop(c.state)
        if changed:
            c.quiet = True  # saved, but not an event of its own (as state["stop"])
    c.save()
    unsaved = result.pop(UNSAVED, None)
    if not c.readonly and result["code"] in (NEXT_COMPLETE, NEXT_STOP):
        copied = not any(e.startswith(metrics.COPY_NOT_WRITTEN) for e in write_metrics(c))
    else:  # nothing written (--explain): whether it could be, decides the same
        copied = not unsaved or metrics.copy_error(c.state) is None
    if unsaved and not copied:
        result["ACTION"] = unsaved
    return show(result, args)


def write_metrics(c):
    """metrics.json and its copy (lib/metrics.py); a file it can't write is
    said on stderr and changes neither the output nor the exit code (but for
    UNSAVED, in main()). The lines it printed."""
    errors = metrics.write(c.dir)
    for error in errors:
        print(error, file=sys.stderr)
    return errors


def setup_before_run(args):
    """`next --repo`: Phase 1, before the run exists (cmd_setup). A step it
    could not take is a stop, as for a run, never exit 1."""
    from . import cmd_setup
    try:
        return cmd_setup.run_setup(args)
    except Fail as exc:
        if exc.code == CANNOT_RUN:
            raise
        return stop([f"`next` could not take its setup step ({exc.token}): {exc}",
                     "Tell the user; nothing more was created."],
                    f"a setup step failed: {exc.token}")


def add_key(c, result):
    """End what the user is shown (REPORT, and a SUMMARY a gate did not key
    already) with the key to the codes it uses: what each condition or finding
    is (lib/gate_view.py), so the user never looks a code up."""
    gv = cmd_review.gate_view
    known = None
    for field in ("REPORT", "SUMMARY"):
        lines = result.get(field)
        if not isinstance(lines, list) or not lines:
            continue
        if known is None:  # a gate's D and N items are its summary's alone
            known = gv.names(c.ad, c.state)
        if not any(str(ln).startswith("Codes in this ") for ln in lines):
            lines = lines + gv.key_lines([str(ln) for ln in lines], known,
                                         head="Codes in this report:")
        result[field] = [gv.tag(ln, known) for ln in lines]  # #C1, as the user sees it


def show(result, args):
    code = result.pop("code")
    result.pop(TALLY, None)
    result.pop(UNSAVED, None)
    result.pop(RUN_DIR, None)
    show_rule = result.pop(SHOW_RULE, False)
    if not show_rule and not args.explain:
        result.pop("RULE", None)
    if args.explain and result.get("ACTION"):
        result["ACTION"] = ("(--explain: nothing was done; run `next` to act) "
                            + result["ACTION"])
    if args.json:
        print(json.dumps({"exit": code, **{k: v for k, v in result.items() if v}},
                         indent=2))
        return code
    lines = []
    keys = list(ACTION_KEYS) + [k for k in result if k not in ACTION_KEYS]
    for key in keys:
        value = result.get(key)
        if not value:
            continue
        if key == "AGENT":  # interleave each agent with its own lines
            efforts = result.get("EFFORT") or []
            continues = result.get("CONTINUE") or []
            for i, agent in enumerate(value):
                lines.append(f"AGENT: {agent}")
                if i < len(continues) and continues[i]:
                    lines.append(f"CONTINUE: {continues[i]}")
                lines += [f"BRIEF: {result['BRIEF'][i]}", f"PROMPT: {result['PROMPT'][i]}"]
                if i < len(efforts) and efforts[i]:
                    lines.append(f"EFFORT: {efforts[i]}")
            continue
        if key in ("CONTINUE", "BRIEF", "PROMPT", "EFFORT") and result.get("AGENT"):
            continue
        lines.append(action_lines({key: value}))
    print("\n".join(lines))
    return code


def decide(c):
    recorded = record_returns(c)
    if recorded and not c.readonly:
        # Saved before the step, as a `record` call was: a step that fails keeps
        # them and saves nothing of its own. Each counted its own event already.
        st.save(c.dir, c.state, count_event=False)
    c.recorded, c.dirty = recorded, False
    c.prev_stopped = c.state["budget"].pop("stopped", None)
    if c.prev_stopped is not None and not c.readonly:
        # Saved now, so a step that fails leaves it cleared too; exhausted()
        # sets it again if this step stops on the budget once more.
        st.save(c.dir, c.state, count_event=False)
    result = decide_step(c)
    if recorded:
        result["RECORDED"] = recorded
    return result


def record_returns(c):
    """Record every issued brief whose result file exists and is not logged yet,
    as `autodev.py record` would: one it can't accept is refused and its issues
    saved for the retry `pending_briefs` writes. A brief with no result file is
    left to `pending_briefs`, which waits for it while it is in flight and
    otherwise issues it again as it is. One line per job.
    Under --explain it records nothing (recording a tester's result writes
    files): it says it would record them first, and stops there."""
    done = {(e["worker"], e["n"]) for e in c.state.get("log", [])}
    refused = c.state.get("refused", {})
    jobs = [(b["worker"], b["n"]) for b in c.state.get("briefs", [])
            if (b["worker"], b["n"]) not in done and not b.get("retried_as")
            and cmd_work.job(b["worker"], b["n"]) not in refused
            and (c.ad / "returns" / f"{b['worker']}-{b['n']}.json").exists()]
    if jobs:
        c.would("record " + ", ".join(f"{w}-{n}" for w, n in jobs) + " first",
                "a worker's result file is written and not recorded yet")
    lines = []
    for worker, n in jobs:
        token, _, _, data = cmd_work.record_job(c.state, worker, n)
        # Each is its own event, as a separate `record` save was: later records
        # and the brief written after them are stamped (seq) after it.
        c.state["events"] = c.state.get("events", 0) + 1
        lines.append(f"{worker}-{n}: " + (
            f"refused ({token})" if token != "RECORDED" else
            f"{data.get('status')} {data.get('next', '')}".rstrip()))
    return lines


def decide_step(c):
    fix = fix_step(c)  # first: a fix can reopen a stopped (OVERSIZED) run
    if fix is not None:
        return fix
    run_state = st.run_state(c.state)
    if run_state == "finished":
        if st.cleanup_pending(c.state):  # "Remove it", and the worktree is still here
            return remove_worktree(c)
        return {"code": NEXT_COMPLETE, "ACTION": "the run is complete; nothing more to do",
                "RULE": "every phase is done"}
    if run_state in ("stopped", "held"):
        return ended(c, run_state)
    left = runner_left(c)
    if left:
        return left
    pending = pending_briefs(c)
    if pending:
        return pending
    bad = not_ok(c)
    if bad:
        return bad
    if st.phase(c.state, 1)["status"] != "done":
        result = setup(c)
        if result is not None:
            return result
    if checkpoint_due(c):
        # Only at a clean point: a stop, a question or a boundary comes first.
        probe = c if c.readonly else c.probe()
        try:
            would = phases(probe)
        except Preview:
            would = {"code": NEXT_ACTION}
        if would["code"] == NEXT_ACTION:
            if probe is not c:
                keep_pass_ends(c, probe)
            return checkpoint(c)
        if c.readonly:
            return would
    return phases(c)


def keep_pass_ends(c, probe):
    """Copy the end HEAD the checkpoint's probe stamped on a settled review
    pass (pass_ended) onto the run's own pass: this `next` found it settled,
    so a commit made before the next session's `next` reads as made after
    the pass, not while it was out."""
    for mine, seen in zip(c.p6.get("passes") or [], probe.p6.get("passes") or []):
        if "end_head" in seen and "end_head" not in mine:
            mine["end_head"] = seen["end_head"]
            c.quiet = True  # saved, not an event of its own (as pass_ended)


def phases(c):
    for number in (2, 3, 4, 5, 6):
        if st.phase(c.state, number)["status"] in st.COMPLETE:
            continue
        stage = st.STAGES[number]
        if stage != c.state.get("stage", "plan"):
            return runbook(c, stage)
        if number >= 4:  # a repair or a fix since: its checks are committed first
            tests = tests_step(c)
            if tests:
                return tests
        result = PHASES[number](c)
        if result is not None:
            return result
        if st.phase(c.state, number)["status"] not in st.COMPLETE:
            raise AssertionError(f"Phase {number} returned no action and is not done")
    return {"code": NEXT_COMPLETE, "ACTION": "the run is complete; nothing more to do",
            "RULE": "every phase is done"}


def ended(c, how):
    rows = [f"Phase {n} — {name}: {st.phase(c.state, n)['status']}"
            + (f" ({st.phase(c.state, n)['notes']})" if st.phase(c.state, n)["notes"] else "")
            for n, name in st.PHASES if st.phase(c.state, n)["status"] in ("stopped", "held")]
    if how == "held" and st.phase(c.state, 1)["status"] == "held":
        from .cmd_init import setup_source
        rows.append(f"Phase 1's setup failed. Tell the user to fix the cause in "
                    f"{setup_source(c.ad, c.state)}, then say `auto-dev continue` in a new "
                    "session: `next` runs setup again.")
    elif how == "held":
        rows.append("The run is held. Saying `auto-dev continue` in a new session "
                    "re-asks the gate that held it.")
    elif c.state.get("size") == "OVERSIZED":
        kept = (f"The run's files are in the user's own worktree {c.wt}, which stays."
                if c.state["repo"].get("adopted") else
                f"The worktree is kept: {c.wt} (remove it with "
                f"`git worktree remove {q(c.wt)}`).")
        rows.append("The task is too big for one PR. Tell the user the planner's reasons, the "
                    "subsystems it found and its suggested split lines, below. Jira was "
                    f"not moved. {kept}")
        rows += size_check(c)
    rows.append(f"State and artifacts: {c.ad}")
    plan = c.last("planner", mode="write")
    if how == "stopped" and c.state.get("size") == "OVERSIZED" and plan and \
            plan["next"] == "OVERSIZED":
        return stop(rows, "the planner found the task too big for one PR (OVERSIZED)",
                    retry={"aside": [job_of(plan)], "oversized": True},
                    signoff={"rewrite": [plan["worker"], plan["n"], "FITS"],
                             "fits": True},
                    kind="oversized", after_fix="fits", number=5)
    # A hold is a pause the user chose, not a stop; a gate's Stop is #19, and a
    # stopped OVERSIZED run whose planner result was set aside is still #5.
    return stop(rows, f"the run is {how}", count=how != "held",
                number=None if how == "held" else
                5 if c.state.get("size") == "OVERSIZED" else 19)


def size_check(c):
    """PLAN.md's Size check section, line by line, for the OVERSIZED report."""
    try:
        section = art.find_section(art.read(c.ad / "PLAN.md"), "Size check")
    except art.ArtifactError:
        section = None
    lines = [ln.strip() for ln in (section or "").splitlines() if ln.strip()]
    if not lines:
        return [("PLAN.md has no Size check section; its Context says what the task "
                 f"touches ({c.ad}/PLAN.md).")]
    return ["The planner's size check (PLAN.md):", *lines]


def issued(b):
    """When brief entry `b` was last sent out: (UTC ISO time, event seq). A
    re-issue stamps issued_at / issued_seq; the first issue is the entry's own
    at / seq."""
    return b.get("issued_at") or b.get("at"), b.get("issued_seq", b.get("seq", 0))


def in_flight(c, b):
    """Whether open brief `b`'s worker may still be running: sent out in this
    session, after the latest retry that lifted a stop, less than
    IN_FLIGHT_HOURS ago, with no result file, not refused, and not ended by the
    "spawned 3 times" stop, and the plugin's hook has not seen its agent stop
    since the send (stopped_agent)."""
    if (c.ad / "returns" / f"{b['worker']}-{b['n']}.json").exists():
        return False
    if cmd_work.job(b["worker"], b["n"]) in c.state.get("refused", {}):
        return False
    if stopped_agent(c, b):
        return False  # it ended with no result file: no need to wait or --reissue
    at, seq = issued(b)
    if b.get("stopped_seq", 0) > seq:
        return False
    if seq < max(c.state.get("session_seq", 0), c.state.get("lifted_seq", 0)):
        return False
    try:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(at)
    except (ValueError, TypeError):  # unreadable, or a naive time: stale
        return False
    return age.total_seconds() < IN_FLIGHT_HOURS * 3600


def runner_left(c):
    """The action while a mutation runner is alive and no brief is in flight.
    The runner is detached, so it outlives a coder that died or a session
    that ended: nothing is spawned (a worker spawned now would read a tree
    that may hold a mutant) until `mutants wait` says it ended. While a
    brief is in flight the coder itself may be waiting on it:
    pending_briefs says to wait for that."""
    if not mutation_run.runner_alive(c.ad):
        return None
    done = {(e["worker"], e["n"]) for e in c.state.get("log", [])}
    if not c.reissue and any(in_flight(c, b) for b in c.state.get("briefs", [])
                             if (b["worker"], b["n"]) not in done
                             and not b.get("retried_as")):
        return None
    return action(
        f"wait for the mutation run an earlier coder left going: run "
        f"`{c.cmd('mutants', 'wait')}` with the Bash tool's timeout at 300000 ms, "
        "again while it prints RUNNING (exit 3). Spawn nothing meanwhile: a mutant may "
        "be planted in the worktree. If it prints LEFT_CHANGES (exit 4), stop and tell "
        "the user the paths it lists. On any other token, run AFTER",
        "a mutation runner is still alive and its coder is not: no worker reads the "
        "tree until it has ended", AFTER=[c.cmd("next")])


def wait_for(c, out):
    """The answer while briefs `out` are in flight: spawn nothing, and wait."""
    names = ", ".join(f"{b['worker']} #{b['n']} (sent out {issued(b)[0]})" for b in out)
    return action(
        f"wait: {names} {'has' if len(out) == 1 else 'have'} not returned yet and "
        "may still be running. Spawn "
        "nothing; once every agent you spawned has returned, run `next`. Run "
        f"`{c.cmd('next', '--reissue')}` only once every agent this wait names has "
        "returned and `next` still names it (it wrote no result file, and the "
        "plugin's hook did not record it stopping): it sends that brief out again",
        "a brief sent out in this session has no result yet: its worker may still "
        "be running")


def capped_reissue(c, b, cap, tries):
    """Open brief `b` of a worker capped at `cap` turns, which ended with no
    result file: (the new brief that sends it out once more, told to keep its
    edits and finish (a stand-in under --explain), None), or, when `b` already
    was that re-spawn since the last resume or lifting retry, (b, the stop).

    A re-spawn issued at the lift's own seq counts as after it (as in_flight
    has it): a fixer's FIXED lifts the stop in the same `next` that sends the
    re-spawn out. A coder's re-spawn gets the deviations and blocked lists its
    earlier spawn wrote (carry_lists), and keeps the issues the replaced brief
    carried (cmd_work.write_brief)."""
    worker = b["worker"]
    if b.get("turn_retry") and issued(b)[1] >= c.resumed():
        if not c.readonly and b.get("stopped_seq", 0) <= issued(b)[1]:
            # The stop ends this spawn: it is not waited for, so the stop is
            # asked again (after talk, leave, or a fixer's proposal).
            b["stopped_seq"] = c.seq()
            b.setdefault("stopped", []).append(st.now())  # its attempt ends here
            c.quiet = True
        report = (f"{worker} #{b['n']} ended without writing its result file twice: once, "
                  "then again after it was sent out once more and told to keep its edits "
                  "and finish. It may be running out of turns (its agent file caps it at "
                  f"{cap}). Its edits are still in the worktree; its brief is "
                  f"{c.ad}/briefs/{worker}-{b['n']}.md. Tell the user; once the cause is "
                  "fixed, `auto-dev continue` spawns it again.")
        return b, stop([report], "a worker with a turn cap ended twice without a result "
                       "file", retry={"lift": True}, number=7)
    if c.readonly:  # --explain writes no brief
        return {"worker": worker, "n": c.peek(worker)}, None
    note = cmd_work.NO_RESULT_RETRY
    if worker == "coder":
        note += carry_lists(c, b["n"], cmd_work.next_number(c.ad / "briefs", worker))
    cmd_work.write_brief(c.state, c.ad, worker, b.get("mode"), dict(b.get("sets", {})),
                         retry=b["n"], note=note)
    new = c.state["briefs"][-1]  # write_brief marked b retried_as it
    new["turn_retry"] = True
    new["emitted"] = tries
    c.dirty = True
    return new, None


def carry_lists(c, old, n):
    """Hand coder #`n`, the re-spawn of coder #`old` that ended with no result
    file, the lists #`old` wrote: its deviations, copied to #`n`'s
    deviations_file, which the gates show from the coder that returns; and
    its blocked steps, copied apart to blocked/coder-<n>.earlier.md, never to
    #`n`'s blocked_file, from which `record` reads BLOCKED: only a step the
    re-spawn writes there itself is still stopped. The note's words for them,
    or ""."""
    copied = []
    src = c.ad / "deviations" / f"coder-{old}.md"
    dst = c.ad / "deviations" / f"coder-{n}.md"
    if src.is_file() and not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        copied.append(f"your deviations_file holds the lines that spawn wrote to {src.name}: "
                      "keep those lines, and update them for what you finish")
    src = c.ad / "blocked" / f"coder-{old}.md"
    dst = c.ad / "blocked" / f"coder-{n}.earlier.md"
    if src.is_file() and not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        copied.append(f"the steps that spawn stopped are in {dst}: write each one still "
                      "stopped to your blocked_file, which starts empty (a step not "
                      "written there is read as built)")
    if not copied:
        return ""
    words = "; ".join(copied)
    return f" {words[0].upper()}{words[1:]}."


def pending_briefs(c):
    """Re-issue the briefs issued after the last recorded result and not recorded,
    unless one is still in flight (sent out in this session, after the latest
    lifting retry, less than IN_FLIGHT_HOURS ago): then wait, unless --reissue.

    A job `record` refused (MISSING, MALFORMED, MISMATCH) is re-spawned as
    `brief --retry <n>` would: a new brief whose previous_issues carries the
    issues, replacing the old one.

    A worker whose agent file caps its turns (briefs.max_turns) and that ended
    with no result file may have run out of turns mid-job: it is sent out once
    as a new brief whose previous_issues tells it to keep its earlier edits and
    finish (cmd_work.NO_RESULT_RETRY); a second miss since the last resume or
    lifting retry stops the run (stop 7).

    Before any of that, a worker sent out in this session whose agent the
    plugin's hook saw stop with no result file is asked once, by a CONTINUE
    line to that agent, to write it from the work it already did (nudge_agent,
    cmd_work.nudge_prompt): the same brief, sent out again without a new
    spawn's count toward the three. Only when that also ends with no result
    file is it re-spawned as above."""
    done = {(e["worker"], e["n"]) for e in c.state.get("log", [])}
    issued_ = c.state.get("briefs", [])
    open_ = [b for b in issued_ if (b["worker"], b["n"]) not in done
             and not b.get("retried_as")]
    if not open_:
        return None
    if not c.reissue:
        out = [b for b in open_ if in_flight(c, b)]
        if out:
            return wait_for(c, out)
    refused = c.state.get("refused", {})
    nudges = [nudge_agent(c, b) for b in open_]
    replaced = list(open_)  # the brief each one sent out now replaces, or itself
    for i, b in enumerate(open_):
        if nudges[i]:
            continue  # asked to write its result first: stamped below
        tries = b.get("emitted", 1) + 1
        cap = None if cmd_work.job(b["worker"], b["n"]) in refused else \
            briefs.max_turns(b["worker"])
        if cap is not None:
            open_[i], halt = capped_reissue(c, b, cap, tries)
            if halt:
                return halt  # its second miss
            continue
        if tries > MAX_EMITS:
            if not c.readonly:
                # The stop ends these spawns: none is waited for, so the stop is
                # asked again (after talk, leave, or a fixer's proposal).
                for x in open_:
                    if x.get("emitted", 1) >= MAX_EMITS and \
                            x.get("stopped_seq", 0) <= issued(x)[1]:
                        x["stopped_seq"] = c.seq()
                        x.setdefault("stopped", []).append(st.now())  # ends its attempt
                        c.quiet = True
            return stop([(f"{b['worker']} #{b['n']} was spawned {MAX_EMITS} times and "
                         "never left a result that `next` accepts. Tell the user; its "
                         f"brief is {c.ad}/briefs/{b['worker']}-{b['n']}.md. Once the "
                         "cause is fixed, `auto-dev continue` spawns it again.")],
                        "a worker failed to return three times", retry={"lift": True}, number=7)
        if c.readonly:  # --explain counts nothing and writes no retry brief
            if cmd_work.job(b["worker"], b["n"]) in refused:
                open_[i] = {"worker": b["worker"], "n": c.peek(b["worker"])}
            continue
        if cmd_work.job(b["worker"], b["n"]) in refused:
            cmd_work.write_brief(c.state, c.ad, b["worker"], b.get("mode"),
                                 dict(b.get("sets", {})), retry=b["n"])
            new = c.state["briefs"][-1]  # write_brief marked b retried_as it
            new["emitted"] = tries
            open_[i] = new
        else:
            b["emitted"] = tries
            b["resent"] = b.get("resent", 0) + 1  # a spawn of its own (metrics.json)
            b["issued_at"], b["issued_seq"] = st.now(), c.seq()
            b["issued_t"] = time.time()  # to the fraction: nudge_agent's lines
            # When each send went out: one attempt each in metrics.json.
            b.setdefault("resends", []).append(b["issued_at"])
            c.state.pop("asked", None)  # a gate asked before is timed anew
            # What changed since is not this spawn's; it also re-dates the
            # brief file, the start of this spawn (`run gate`'s attempt count).
            cmd_work.fresh_tree(c.state, b)
        c.dirty = True
    for b, agent in zip(open_, nudges):
        if agent and not c.readonly:
            nudged(c, b)
    agents = [f"auto-dev:{b['worker']}" for b in open_]
    paths = [c.ad / "briefs" / f"{b['worker']}-{b['n']}.md" for b in open_]
    # A refused job's and a capped worker's new brief may go to the worker
    # that did the job it replaces; a brief sent out again as it is, never,
    # except to ask the agent that ended without a result file to write it.
    offers = [(f"{cmd_work.job(b['worker'], b['n'])} (agent {agent})",
               cmd_work.nudge_prompt(p, b["worker"], b["n"],
                                     c.ad / "returns" / f"{b['worker']}-{b['n']}.json"))
              if agent else follow_up(c, b, old if b is not old else None, p)
              for b, old, p, agent in zip(open_, replaced, paths, nudges)]
    rule = ("a worker sent out in this session ended with no result file: its agent "
            "is asked once to write it before it is spawned again" if any(nudges) else
            "a brief was issued and its result is not recorded yet: spawn it again")
    return spawn_lines(agents, [str(p) for p in paths], [p for _, p in offers], rule,
                       efforts=[effort_for(c, b["worker"]) for b in open_],
                       continues=[t for t, _ in offers])


def nudge_agent(c, b):
    """The agent id to ask to write open brief `b`'s missing result file before
    it is spawned again, or "". Only when `continue_workers` is on and `b` was
    last sent out in this session (may_continue), that send was not itself
    the ask (one per send), the plugin's hook saw that send's agent stop
    (a tokens line for its job since the send, naming the agent), and `record`
    refused it, if at all, only for the missing file (MISSING)."""
    job_ = cmd_work.job(b["worker"], b["n"])
    issues = c.state.get("refused", {}).get(job_)
    if issues is not None and not all(str(i).startswith(cmd_work.NO_RESULT)
                                      for i in issues):
        return ""  # refused for what it wrote: its retry carries the issues
    if b.get("nudged_seq") == issued(b)[1] or not may_continue(c, b):
        return ""
    if (c.ad / "returns" / f"{job_}.json").exists():
        return ""
    return stopped_agent(c, b)


def stopped_agent(c, b):
    """The agent id of brief `b`'s latest send that the plugin's hook saw stop
    (a tokens line for its job since the send, naming the agent), or "". A
    send again stamps its time to the fraction (`issued_t`): a line the agent
    before it wrote in the same second is not this send's."""
    at = issued(b)[0]
    since = b.get("issued_t") or metrics.epoch(at)
    if not isinstance(since, (int, float)):
        return ""
    if c.token_cache is None:
        c.token_cache = metrics.token_lines(c.state)
    job_ = cmd_work.job(b["worker"], b["n"])
    found = [line["agent"] for line in c.token_cache
             if line["job"] == job_ and line["t"] >= since
             and isinstance(line.get("agent"), str) and line["agent"]]
    return found[-1] if found else ""


def nudged(c, b):
    """Stamp open brief `b` as sent out again to ask its agent for the result
    file (nudge_agent): waited for as any send, the ask kept in `nudges` for
    metrics.json (an attempt of its own, offered to the agent it asked), and a
    MISSING refusal cleared, so the file it writes is recorded."""
    at = st.now()
    b.setdefault("nudges", []).append({"at": at, "after": len(b.get("resends") or [])})
    b["issued_at"], b["issued_seq"], b["issued_t"] = at, c.seq(), time.time()
    b["nudged_seq"] = b["issued_seq"]
    if c.state.get("refused", {}).pop(cmd_work.job(b["worker"], b["n"]), None) is not None \
            and (b.get("ended") or {}).get("token") == "MISSING":
        b.pop("ended")  # the send before it ends at this ask, with no result
    c.state.pop("asked", None)  # a gate asked before is timed anew
    c.dirty = True


def not_ok(c):
    """A worker that stopped on purpose twice running, or failed twice running,
    stops the run; the first time, the step spawns it again (a blocked one is
    told why in its brief's previous_issues). A second `blocked` running is
    first sent back once (send_back: the step spawns the job again, told to
    find another way, offered with a CONTINUE line to the worker that returned
    it when that worker is of this session); a third stops. With
    `continue_workers` off, or for a lookup, the second stops.

    Only results since the last `resume` count: once the user has fixed the
    cause and resumed, the step spawns the worker again."""
    # A pass's reviewer is re-spawned by review_step.
    log = [e for e in c.log if e.get("seq", 0) > c.resumed()
           and e["worker"] not in cmd_work.OWN_STOPS]
    if not log:
        return None
    latest = log[-1]
    if latest.get("status") == "ok":
        return None
    same = [e for e in log if e["worker"] == latest["worker"]
            and e.get("mode") == latest.get("mode")]
    twice = len(same) >= 2 and same[-2].get("status") != "ok"
    if twice:
        statuses = {latest["status"], same[-2].get("status")}
        if statuses == {"blocked"} and send_back(c, latest) is not None:
            # Sent back once to the worker that returned it, told to find
            # another way (cmd_work.BLOCKED_AGAIN): the step spawns it again.
            return None
        why = ("stopped on purpose three times running, the last after the job was "
               "sent back to find another way" if statuses == {"blocked"} and
               was_sent_back(c, latest) else
               "stopped on purpose twice running" if statuses == {"blocked"} else
               "failed twice running" if statuses == {"failed"} else
               "did not return ok twice running")
        return stop([(f"{latest['worker']} #{latest['n']} {why}. Tell the user what it "
                     "said above its result block, and that the run is paused here: "
                     "once the cause is fixed, `auto-dev continue` spawns it again."),
                     f"State and artifacts: {c.ad}"],
                    f"a worker returned status {latest['status']}", retry={"lift": True}, number=6)
    return None  # failed or blocked once: the step re-spawns it


def setup(c):
    """Phase 1's setup is not done: wait on it, or (after a failed setup the
    user came back to) run it again from the profile the run was made from.
    None once it is done, so the phases go on."""
    from . import cmd_setup
    c.would("wait for setup, or run it again (`init --continue`)",
            "Phase 1's setup has not finished")
    code, message = cmd_setup.finish_run(c.ad, c.state, getattr(c, "max_wait", 90))
    if code == CANNOT_RUN or code not in (0, 1, 3):
        raise Fail(f"init --continue could not run (exit {code}): {message}", CANNOT_RUN,
                   "ERROR")
    c.state = st.load(c.dir)  # init wrote it
    c.p6 = c.state.setdefault("phase6", {})
    # A setup attempt ran: a stop after it is a new one (metrics.json). Saved
    # with whatever this call saves.
    c.state.pop("stop_shown", None)
    if code == 0:
        cmd_setup.remove_scratch(c.state["repo"]["main_checkout"],
                                 c.state["task"].get("text", ""))
        return None
    if code == 3:
        return action("setup is still running; run AFTER (it waits for it again)",
                      "Phase 1's setup has not finished", AFTER=[c.cmd("next")])
    return stop([f"Phase 1's setup failed: {message}",
                 ("Tell the user to fix the cause, then say `auto-dev continue` in a new "
                  "session: `next` runs setup again. "
                  f"State and artifacts: {c.ad}")], "Phase 1's setup failed", number=3)


def runbook(c, stage):
    """The run enters a new stage, in the same session: the orchestrator reads
    that stage's runbook, then goes on."""
    c.would(f"move on to the {st.STAGE_NAMES[stage]} stage", "the next phase is in it")
    c.state["stage"] = stage
    c.dirty = True
    # A HANDOFF.md from an earlier session describes an earlier stage: a
    # session resumed later must not pick up there.
    (Path(c.dir) / "HANDOFF.md").unlink(missing_ok=True)
    return action(f"the run goes on to the {st.STAGE_NAMES[stage]} stage in this session: "
                  f"read references/{stage}.md, then run `next`",
                  f"the next phase belongs to the {st.STAGE_NAMES[stage]} stage",
                  AFTER=[c.cmd("next")])


def checkpoint_due(c):
    """Whether this session has written its share of events (counted from the
    session's start, which `resume` records as session_seq)."""
    limit = _int(c.state["settings"].get("checkpoint_events")) or CHECKPOINT_EVENTS
    return c.state.get("events", 0) - c.state.get("session_seq", 0) >= limit


def checkpoint(c):
    return {"code": NEXT_BOUNDARY,
            "ACTION": "checkpoint: run AFTER, give the user its message, stop",
            "REPORT": [("This session has run long enough that a fresh one is cheaper; "
                        "the run continues from here.")],
            "AFTER": [c.cmd("handoff", "--checkpoint")],
            "RULE": "this session reached its checkpoint event count"}


# ---------------------------------------------------------------- Phase 2

def phase2(c):
    base = base_gate_step(c)  # before the plan: the gate on the untouched code
    if base is not None:
        return base
    start = c.start(2)
    plan = c.last("planner", after=start, mode="write")
    if plan is None:
        return spawn(c, "planner", "write", rule="Phase 2 starts with the planner")
    jira = jira_step(c, "in_progress", "jira-in-progress")
    if jira:
        return jira
    steps = steps_step(c, plan)
    if steps:
        return steps
    if c.state["settings"].get("post_plan_gate"):
        # Before any check is written: the tester writes them from the plan
        # the user approved, and a revision never leaves a check stale.
        gate = post_plan_gate(c, start)
        if gate:
            return gate
    c.finish(2, f"FITS, risk: {'high' if c.state.get('high_risk') else 'standard'}")
    return None


# ---------------------------------------------------------------- the gate on the untouched code
#
# Before the plan, the profile is tested once: every check of the gate run
# whole (the test check too, even when CI is watched) on the code as setup
# left it (`quality-gate --base`, state.json's base_gate). Green: the plan
# starts, nothing asked. A check red there is the user's call, before anything
# is built: fix it in this run (the planner and the coder's build get it, as a
# deviation), sign it off as already red on the base branch (it doesn't block
# the quality gate while it fails only the way it did there, and the PR body
# names it; CI that runs it stays red), or stop. A check that failed there only
# on the run's own files under .auto-dev/ is the coder's to fix, unasked. A
# check whose command can't run at all goes to the profiler first, and the
# user confirms the profile it fixes, as at setup. A green result is cached
# per commit beside the saved profile (lib/base_gate.py).

BASE_RULE = ("the profile's quality gate has not run on the untouched code: `next` runs "
             "every check once, whole, before the plan (no worker)")
BASE_ASK_RULE = ("a quality-gate check is red on the untouched code: the user decides "
                 "before the plan")
PROFILE_RULE = ("a quality-gate check's command could not run on the untouched code: the "
                "profiler fixes the profile, and the user confirms it")
PROFILE_ASK_RULE = "the profiler fixed the profile: the user confirms it, as at setup"
BASE_OPTIONS = {
    "fix": ("Fix it in this run",
            "The coder fixes it as part of this run's build and lists it as a deviation."),
    "signoff": ("Sign it off as already red",
                ("It is red before this change: it doesn't block the quality gate while it "
                 "fails only the way it does now, and the PR names it. New failures in it "
                 "are red as usual. CI that runs this check stays red, and comes to you "
                 "when CI is checked.")),
    "stop": ("Stop", "The run stops here; the worktree stays."),
}
PROFILE_OPTIONS = {
    "save": ("Use it and save it for this repo",
             "Save the fixed profile as this repo's profile; the gate runs again on it."),
    "run-only": ("Use it for this run only",
                 "The run uses the fixed profile; nothing is saved. The gate runs again."),
    "change": ("Change something (tell me what)",
               "The profiler redoes its fix as you say, and you are asked again."),
    "keep": ("Keep the profile as it is",
             "Nothing changes; you are asked about the check as a red check."),
    "stop": ("Stop", "The run stops here; the worktree stays."),
}
MAX_QUESTIONS = 4  # AskUserQuestion's limit: more red checks are asked in turns
PROFILE_TRIES = 2  # profiler drafts that fail validation before the check is asked as red


def base_gate_step(c):
    """The gate on the untouched code, before the plan: None once it is green,
    or each check red there has the user's answer. Never once the planner was
    briefed: the plan has started on what the base run found."""
    if any(b["worker"] == "planner" for b in c.state.get("briefs") or []):
        return None
    base = c.state.get("base_gate")
    key = cmd_gate.gate_key(c.state)
    if not base or base.get("gate") != key:
        hit = None if base else base_gate.cached_green(c.state, c.wt, key)
        if hit is not None:
            c.would("take the cached green result of the gate on this commit", BASE_RULE)
            c.state["base_gate"] = {
                "seq": c.seq(), "tree": hit[1].get("tree"), "result": "GREEN",
                "failing": [], "broken": {}, "gate": key,
                "setup": base_gate.setup_key(c.state), "cached": str(hit[0]),
                "at": st.now()}
            st.add_note(c.state, "quality gate on the untouched code GREEN: this commit, "
                        f"gate and setup were green before (cached in {hit[0]}); not run "
                        "again")
            c.dirty = True
            return None
        return ask_base_gate(c, key)
    if base["result"] == "GREEN":
        return None
    fixing = profile_fix_step(c, base)
    if fixing is not None:
        return fixing
    answers = overrides.base_answers(c.state)
    unanswered = [r for r in base.get("failing") or [] if r not in answers]
    if unanswered:
        return base_question(c, base, unanswered[:MAX_QUESTIONS])
    return None


def ask_base_gate(c, key):
    """Ask the orchestrator to run the gate on the untouched code; a stop once
    it was asked GATE_ASKS times for this gate and no run was recorded."""
    asked = c.state.get("base_gate_asked") or {}
    if asked.get(key, 0) >= GATE_ASKS:
        return stop([(f"The quality gate on the untouched code was asked for {GATE_ASKS} "
                     "times and no run was recorded: it never finished (the whole gate may "
                     "take longer than a command may run). Tell the user; a check's own "
                     f"output is under {c.ad}/tmp/run/. Once it can finish (run it in the "
                     "background, or the profile's slow check made faster), `auto-dev "
                     "continue` asks for it again.")],
                    "the quality gate on the untouched code never finished",
                    retry={"base": True}, no_signoff="nothing says how the gate does there",
                    number=9)
    if not c.readonly:
        c.state.setdefault("base_gate_asked", {})[key] = asked.get(key, 0) + 1
        c.dirty = True
    run_it = c.cmd("quality-gate", "--base")
    return action(f"run the quality gate on the untouched code: `{run_it}`. "
                  "It runs every check of the profile's gate once, whole (the test check "
                  "too), before anything is planned or built, and records which are red "
                  "there. Run it with the Bash tool's timeout at 600000 ms; if the gate can "
                  "take longer than that, run it in the background and wait for it to "
                  "finish. Then run AFTER whatever it exits", BASE_RULE,
                  AFTER=[c.cmd("next")])


def base_check_lines(c, base, reports):
    """Each check's lines for a question about it: its number and command, its
    report and the last lines of its output on the untouched code."""
    gate = c.state["settings"].get("gate") or []
    numbers = {str(check.get("report")): n for n, check in enumerate(gate, 1)}
    out = []
    for report in reports:
        command = (base.get("commands") or {}).get(report, "?")
        why = (base.get("broken") or {}).get(report)
        path = c.ad / cmd_gate.BASE_DIR / report
        own = (base.get("scratch_lines") or {}).get(report)
        out.append(f"Check {numbers.get(report, '?')}, `{command}`: red on the untouched code"
                   + (f" (the command could not run: {why})" if why else "")
                   + (f"; {own} of its output lines name the run's own files under "
                      ".auto-dev/, which the coder fixes in any case with an ignore-file "
                      "line, the rest are the code's" if own else "")
                   + f". Report: {path}")
        try:
            tail = art.find_section(path.read_text(encoding="utf-8"), "Output tail") or ""
        except OSError:
            tail = ""
        lines = [ln for ln in tail.splitlines() if ln.strip() and not ln.startswith("```")
                 and not ln.startswith("**Suppressions")][-10:]
        out += [f"    {ln}" for ln in lines]
    return out


def base_question(c, base, reports):
    """One question per check red on the untouched code (up to MAX_QUESTIONS at a
    time), each with the three answers."""
    summary = [("Before planning, the run checked the profile's quality gate on the "
                "untouched code (the base branch as setup left it). These checks are red "
                "there, before any change:")]
    summary += base_check_lines(c, base, reports)
    fixes = [f for f in c.state.get("profile_fixes") or []
             if set(f.get("reports") or []) & set(reports) and f.get("status") == "failed"]
    if fixes:
        summary.append("The profiler could not fix the profile for a check whose command "
                       "can't run; it is asked about as a red check.")
    questions, answers = [], []
    for report in reports:
        # A command that can't run is no code's to fix: sign it off, or stop.
        keys = [k for k in BASE_OPTIONS if k != "fix" or report not in (
            base.get("broken") or {})]
        questions.append({
            "question": (f"{report} is red on the untouched code, before this run changed "
                         "anything (above). How should the run treat it?"),
            "header": report[:12], "multiSelect": False,
            "options": [{"label": BASE_OPTIONS[k][0], "description": BASE_OPTIONS[k][1]}
                        for k in keys]})
        for choice in keys:
            label = BASE_OPTIONS[choice][0]
            answers.append((f"{report}: {label}" if len(reports) > 1 else label,
                            c.cmd("gate", "base", choice, "--report", report)))
    result = ask(c, "the red-on-the-base question", summary, questions, answers,
                 BASE_ASK_RULE, key="base")
    if len(reports) > 1:
        result["ACTION"] += (". Each question is one check: run the AFTER line labeled "
                             "with that check and the user's answer to it")
    return result


def profile_source(c):
    """The run's profile as a file the profiler starts from: the saved file
    the run was made from (whole, the checks left out of this run included,
    so a fix saved over it keeps them), or the draft kept for this run. None
    when the gate comes from the repo's own .auto-dev.yml, or the run records
    no such file: then the profiler can't fix it. Reads only."""
    from . import cmd_init, cmd_setup
    override = Path(c.state["repo"]["main_checkout"]) / ".auto-dev.yml"
    try:
        if override.is_file() and "gate" in (cmd_init.load_yaml(override) or {}):
            return None
    except Exception:  # an unreadable .auto-dev.yml: init refused it already
        return None
    origin = cmd_setup.read_origin(c.ad) or {}
    found = (origin.get("path") if origin.get("kind") == "saved" else
             c.ad / cmd_init.RUN_PROFILE if origin.get("kind") == "draft" else None)
    return Path(found) if found and Path(found).is_file() else None


def profile_fix_step(c, base):
    """A check whose command could not run on the untouched code: the profiler
    fixes the profile, the user confirms it, and it is applied (the base run
    then runs again). None when no check needs it, or once each such check
    went through it (or can't): it is then asked about as a red check."""
    fixes = c.state.get("profile_fixes") or []
    fix = next((f for f in fixes if f.get("status") == "open"), None)
    key = cmd_gate.gate_key(c.state)
    if fix is None:
        # A check went through a fix for the gate as it is now; a gate changed
        # since (by anything but that fix) is asked about afresh.
        done = {r for f in fixes if f.get("gate") == key for r in f.get("reports") or []}
        todo = sorted(r for r in base.get("broken") or {} if r not in done)
        if not todo or profile_source(c) is None:
            return None
        c.would("spawn the profiler to fix the check that could not run", PROFILE_RULE)
        fix = {"seq": c.seq(), "base": base["seq"], "reports": todo, "status": "open",
               "gate": key}
        c.state.setdefault("profile_fixes", []).append(fix)
        c.dirty = True
        return profile_spawn(c, base, fix)
    rec = c.last("profiler", after=fix["seq"])
    if rec is None:  # failed once (not_ok stops the second): briefed again
        return profile_spawn(c, base, fix)
    draft = (brief_entry(c, "profiler", rec["n"]) or {}).get("sets", {}).get("draft_path")
    from . import cmd_setup
    code, lines = cmd_setup.validate(draft, profile=True) if draft else (1, ["no draft"])
    if code != 0:
        # The drafts since the fix started, or since the user's latest change.
        changed = [g for g in c.state["gates"] if g["gate"] == "profile"
                   and g.get("fix") == fix["seq"] and g["choice"] == "change"]
        tried = len(c.recs("profiler", after=changed[-1]["seq"] if changed else fix["seq"]))
        if tried >= PROFILE_TRIES:
            c.would("ask about the check as a red check", "the profiler's draft is invalid")
            fix["status"] = "failed"
            fix["gate"] = key
            st.add_note(c.state, "the profiler's fix to the profile is not a valid profile "
                        f"twice running: {', '.join(fix['reports'])} asked about as red")
            c.dirty = True
            return None
        return profile_spawn(c, base, fix, issue=(
            f"Your draft at {draft} is not a valid saved profile. `validate-config.py "
            "--profile` says:\n" + "\n".join(lines) + "\nFix each error and write the "
            "whole profile again."))
    answer = c.gate("profile", after=rec["seq"])
    if answer is None or answer.get("fix") != fix["seq"] or \
            answer["choice"] not in ("save", "run-only", "change", "keep"):
        # A Stop stops the run; it is never an answer that accepts the fix.
        return profile_question(c, base, fix, rec, draft)
    choice = answer["choice"]
    if choice == "change":
        return profile_spawn(c, base, fix, request=(
            f"The user reviewed your fix at {draft} and asked for this change: "
            f"{answer.get('reason', '')}\nStart from that draft, make this change and "
            "nothing else, and write the result to your draft_path."))
    c.would("apply the user's answer to the profiler's fix", PROFILE_ASK_RULE)
    c.dirty = True
    if choice == "keep":
        fix["status"] = "kept"
        fix["gate"] = key
        st.add_note(c.state, "the user kept the profile as it is: "
                    f"{', '.join(fix['reports'])} asked about as red")
        return None
    return apply_profile(c, fix, draft, choice)


def profile_spawn(c, base, fix, request=None, issue=None):
    """The profiler, briefed to fix the profile for the checks that could not
    run, with their output, from the run's own profile file."""
    folder = c.ad / "profile-fix"
    n = cmd_work.next_number(c.ad / "briefs", "profiler")
    source = profile_source(c)
    if not c.readonly:
        folder.mkdir(parents=True, exist_ok=True)
    told = [("These quality-gate checks of the run's profile could not run on the untouched "
             "code: the command itself failed, not the code it checks.")]
    told += base_check_lines(c, base, fix["reports"])
    from . import cmd_setup
    left_out = [d.get("command") for d in (cmd_setup.read_origin(c.ad) or {}).get(
        "dropped") or []]
    if left_out:
        told.append("This run leaves out these checks of that profile; leave them in it "
                    "as they are: " + ", ".join(f"`{x}`" for x in left_out))
    told.append(f"The run's profile is {source}. Start from it and fix only what keeps "
                "these checks from running (the check's command, or the setup step its "
                "tool needs); change nothing else, and write the whole profile to your "
                "draft_path. Say what you changed, and why, under QUESTIONS.")
    sets = {"repo": str(c.wt), "base": c.state["repo"]["base"],
            "draft_path": str(folder / f"draft-{n}.yml"),
            "answer_file": str(folder / f"profiler-{n}-answer.md"),
            "previous_issues": "\n\n".join(t for t in ("\n".join(told), request, issue) if t)}
    return spawn(c, "profiler", sets=sets, rule=PROFILE_RULE)


def profile_question(c, base, fix, rec, draft):
    from . import cmd_setup
    summary = [("Before planning, these quality-gate checks could not run on the "
                "untouched code: the command itself is wrong, not the code it checks.")]
    summary += base_check_lines(c, base, fix["reports"])
    answer_path = c.ad / "profile-fix" / f"profiler-{rec['n']}-answer.md"
    report = cmd_setup.read_text(answer_path)
    if report is None:
        summary.append("The profiler's report is in its reply: show the user its "
                       "QUESTIONS and EVIDENCE sections.")
    else:
        sections = cmd_setup.report_sections(report)
        for name in ("QUESTIONS", "NOT INSTALLED", "EVIDENCE"):
            summary += sections.get(name, [])
    source = profile_source(c)
    diff = base_gate.profile_diff(source, draft) if source else []
    if diff:
        summary.append(f"The profiler's fix, as a diff against the run's profile {source}:")
        summary += [f"    {ln}" for ln in diff]
    else:
        summary.append(f"The profile with the profiler's fix ({draft}), the same as the "
                       "run's profile:" if source else
                       f"The profile with the profiler's fix ({draft}):")
        summary += [f"    {ln}" for ln in (cmd_setup.read_text(draft) or "").splitlines()]
    save_path = cmd_setup.profile_path(c.state["repo"]["main_checkout"]).get("save_path")
    keys = [k for k in PROFILE_OPTIONS if k != "save" or save_path]
    if save_path:
        summary.append(f"Save path: {save_path}")
    question = {"question": ("The profiler fixed the profile so these checks can run "
                             "(above). Use it?"),
                "header": "Profile", "multiSelect": False,
                "options": [{"label": PROFILE_OPTIONS[k][0],
                             "description": PROFILE_OPTIONS[k][1]} for k in keys]}
    answers = [(PROFILE_OPTIONS[k][0],
                c.cmd("gate", "profile", k, *(("--reason", "<what the user wants changed>")
                                              if k == "change" else ())))
               for k in keys]
    return ask(c, "the profile question", summary, [question], answers, PROFILE_ASK_RULE,
               key="profile")


def apply_profile(c, fix, draft, choice):
    """The user confirmed the profiler's fix: it becomes the run's profile (and
    the repo's saved one, for `save`), as setup would make it; the checks the
    user left out of this run at setup stay out. The gate on the untouched
    code runs again, and setup too when it changed."""
    from . import cmd_init, cmd_setup
    origin = cmd_setup.read_origin(c.ad) or {}
    dropped = {d.get("command") for d in origin.get("dropped") or []} \
        if origin.get("kind") == "saved" else set()
    saved = None
    if choice == "save":
        try:
            saved, error = cmd_setup.save_profile(c.state["repo"]["main_checkout"], draft)
        except Fail as exc:
            saved, error = None, str(exc)
        if error:
            st.add_note(c.state, f"the fixed profile could not be saved ({error}): the run "
                        "uses it for this run only")
            saved = None
        else:
            origin = {**origin, "kind": "saved", "path": saved}
    if saved is None:
        data = cmd_init.load_yaml(draft)
        if dropped and isinstance(data.get("gate"), list):
            data["gate"] = [ch for ch in data["gate"]
                            if not (isinstance(ch, dict) and ch.get("command") in dropped)]
        cmd_setup.dump_yaml(data, c.ad / cmd_init.RUN_PROFILE)
        origin = {k: v for k, v in origin.items() if k not in ("path", "dropped", "kept")}
        origin["kind"] = "draft"
    (c.ad / cmd_init.ORIGIN_FILE).write_text(json.dumps(origin, indent=2) + "\n",
                                             encoding="utf-8")
    # The profile the run reads now: the saved file less its dropped checks,
    # or the copy for this run.
    source = cmd_setup.retry_profile(c.ad, c.state)
    setup_before = list(c.state["settings"].get("setup") or [])
    cmd_init.refresh_setup(c.ad, c.state, str(source))
    fix["status"] = "applied"
    fix["gate"] = cmd_gate.gate_key(c.state)  # the check went through a fix for this gate
    # The base run runs again only for the checks whose entry or setup changed
    # (quality-gate --base keeps the rest); nothing changed: nothing runs.
    st.add_note(c.state, "the user confirmed the profiler's fix to the profile ("
                + (f"saved to {saved}" if saved else "this run only")
                + f") for {', '.join(fix['reports'])}: the checks it changed run again "
                "on the untouched code")
    rerun = list(c.state["settings"].get("setup") or []) != setup_before
    if rerun:  # its setup changed: it runs again first (`next` waits on it)
        c.state["init"]["setup"] = "pending"
        st.set_phase(c.state, 1, "in-progress", "")
        st.save(c.dir, c.state)  # the runner reads the new setup from state.json
        cmd_init.start_setup(c.ad, c.state)
    return action("the run's profile now has the user's confirmed fix"
                  + ("; its setup runs again" if rerun else "")
                  + ": run AFTER, which runs again the checks of the gate on the "
                  "untouched code that it changed",
                  PROFILE_ASK_RULE, AFTER=[c.cmd("next")])


def jira_step(c, key, step):
    ticket = c.state["task"].get("ticket")
    if not ticket or ticket == "none":
        return None
    choice = c.gate("jira")
    name = c.state["settings"].get("jira_states", {}).get(key, JIRA_DEFAULTS[key])
    if choice is None:
        already = f"Already {name}"
        out = ask(c, "Jira", [(f"The plan says the task fits one PR. Move {ticket} to "
                               f"`{name}` now?")],
                  [cmd_review.question("Jira", f"Move {ticket} to {name}?",
                                       ["Move it", already, "Leave Jira alone", "Stop"])],
                  [("Move it", c.cmd("gate", "jira", "proceed")),
                   (already, c.cmd("gate", "jira", "already")),
                   ("Leave Jira alone", c.cmd("gate", "jira", "leave")),
                   ("Stop", c.cmd("gate", "jira", "stop"))],
                  "a ticket exists and the size check says FITS", key="jira")
        # Read the status first, so a ticket that is there already isn't asked about.
        out["ACTION"] = (f"first read {ticket}'s status (references/gates-and-jira.md, "
                         f"_Asking first_); if it is already `{name}` or past it, don't ask: "
                         f'tell the user and run the "{already}" AFTER line. Otherwise, '
                         + out["ACTION"])
        return out
    # `already`: the ticket was in progress when asked; later milestones move it.
    moves = choice["choice"] == "proceed" or (choice["choice"] == "already"
                                              and key != "in_progress")
    if not moves or c.mark(step):
        return None
    return action(f"move Jira ticket {ticket} to `{name}` with the Atlassian MCP tools "
                  "(references/gates-and-jira.md, _Moving a ticket_); never edit the ticket. If it "
                  "can't be moved, tell the user and run "
                  f"`{c.cmd('mark', step, '--value', 'skipped')}` instead of the AFTER line",
                  f"Jira milestone {step}",
                  AFTER=[c.cmd("mark", step)])


FITS_DIRECTION = ("the user kept this as one PR: set the Size check to FITS and write "
                  "the steps (Files, Design, Build sequence, Test plan, Migrations / "
                  "config) and the `Review effort:` line")


def steps_step(c, plan):
    """An OVERSIZED plan the user kept as one PR (a sign-off, or a fix at the
    stop) may have no steps: the planner writes them once, with no round,
    before anything is built."""
    try:
        text = art.read(c.ad / "PLAN.md")
    except art.ArtifactError:
        return None  # `record` refuses a planner return without one
    if cmd_work.plan_has_steps(text) and cmd_work.plan_size(text) != "OVERSIZED":
        return None
    if any(r.get("sets", {}).get("direction") == FITS_DIRECTION
           for r in c.recs("planner", after=plan["seq"], mode="revise")):
        return None  # written once: the run goes on with what is there
    return spawn(c, "planner", "revise", {"direction": FITS_DIRECTION},
                 rule="the plan was OVERSIZED and the user kept it as one PR: the planner "
                      "writes its steps (no round)")


# ---------------------------------------------------------------- Phase 3

def phase3(c):
    start = c.start(3)
    tester = acceptance_step(c, start)
    if tester:
        return tester
    tests = tests_step(c)
    if tests:
        return tests
    c.finish(3)
    return None


def acceptance_step(c, after):
    tester = c.last("acceptance-tester", after=after)
    if tester is None:
        return spawn(c, "acceptance-tester", "write",
                     {"scope": "ALL CONDITIONS"},
                     rule="the acceptance tester writes checks from the approved plan")
    ambiguous = str(tester["data"].get("ambiguous", "none")).strip()
    if ambiguous.lower() not in ("none", ""):
        # Named by its code (P2) even when the tester wrote an earlier form (2).
        ambiguous = ", ".join(art.condition_id(x) for x in ambiguous.split(",") if x.strip())
        # The readings, for the ready-for-review gate (lib/questions.py): the
        # run builds the planner's choice, and the user confirms it there.
        if not c.readonly and cq.note_readings(
                c.state, c.ad, tester, [x.strip() for x in ambiguous.split(",")], c.seq()):
            c.dirty = True
        planner = next((r for r in c.recs("planner", after=tester["seq"], mode="revise")
                        if r.get("sets", {}).get("ambiguous")), None)
        decided = [r for r in c.recs("planner", after=after, before=tester["seq"],
                                     mode="revise")
                   if r.get("sets", {}).get("ambiguous")]
        if planner is None and len(decided) >= PLAN_DECISIONS:
            # No endless loop, and no stop: the tester's reading stands, and the
            # ready-for-review gate asks the user which is meant.
            planner = {"data": {}}
        if planner is None:
            return spawn(c, "planner", "revise", {
                "ambiguous": f"conditions {ambiguous}; both readings, one line each, are "
                             f"in {c.ad}/acceptance/AMBIGUOUS.md"},
                rule="the acceptance tester found a condition that reads two ways: "
                     "the planner decides which is meant (no round)")
        if planner["data"].get("reading") == "other":
            return spawn(c, "acceptance-tester", "write", {
                "scope": f"ONLY conditions {ambiguous}: PLAN.md now says which reading "
                         "is meant, and it is not the one your checks test"},
                rule="the planner chose the other reading: rewrite those checks (no round)")
    gaps = manifest_gaps(c)
    if gaps:
        ids, lines = gaps
        if GAP_NOTE in tester.get("sets", {}).get("scope", ""):  # its one more go
            return stop([("The acceptance checks still have gaps after the tester's second "
                          "try. Tell the user each one:"), *lines,
                         f"State and artifacts: {c.ad}"],
                        "check-manifest found gaps twice", retry={"aside": [job_of(tester)]},
                        no_signoff="a condition with no check is not tested", number=22)
        return spawn(c, "acceptance-tester", "write", {
            "scope": f"ONLY conditions {', '.join(ids)}: {GAP_NOTE} " + "; ".join(lines)},
            rule="check-manifest found gaps in the tester's return: it goes once more "
                 "(no round)")
    return None


def tests_step(c):
    """Commit the acceptance checks as their own commit after each tester
    result that wrote or repaired them, and after a fix that edited a check
    file: once each (state's tests_synced). The tests commits are what
    check-tests.py guards the checks' lines against."""
    synced = set(c.state.get("tests_synced") or [])
    pending = []
    for rec in c.recs(("acceptance-tester", "fixer")):
        job = f"{rec['worker']}-{rec['n']}"
        if job in synced:
            continue
        if rec["worker"] == "acceptance-tester" and rec["next"] in ("WRITTEN", "REPAIRED"):
            pending.append((job, None))
        elif rec["worker"] == "fixer" and rec["next"] == "FIXED":
            pending.append((job, fixer_check_files(c, rec)))
    if not pending:
        return None
    only = None
    if all(paths is not None for _, paths in pending):  # fixes only: the files they edited
        only = sorted({p for _, paths in pending for p in paths})
    if only == [] and c.readonly:
        return None  # nothing to commit: only the bookkeeping, which --explain skips
    if only != []:
        c.would("commit the acceptance checks as their own commit",
                "the tester wrote or repaired them, or a fix edited them")
        before = {}
        for job, _ in pending:  # the earliest brief's copy of each file
            worker, _, n = job.rpartition("-")
            brief = next((b for b in c.state.get("briefs", [])
                          if b["worker"] == worker and b["n"] == int(n)), {})
            for path, blob in (brief.get("check_blobs") or {}).items():
                before.setdefault(path, blob)
        try:
            token, _sha, _paths = cmd_tests.commit_tests(c.state, c.ad, only, before)
        except Fail as exc:
            if exc.code == CANNOT_RUN:
                raise
            return stop([f"The acceptance checks could not be committed: {exc}",
                         "Tell the user; nothing was committed."],
                        "commit-tests refused", retry={},
                        no_signoff="the build needs its checks committed first", number=None)
        if token == "COMMITTED":
            # The commit is in git now: state.json says so at once, whatever
            # this `next` does after (the event is counted when it ends).
            st.save(c.dir, c.state, count_event=False)
    c.state["tests_synced"] = sorted(synced | {job for job, _ in pending})
    c.dirty = True
    return None


def fixer_check_files(c, rec):
    """The acceptance check files fixer `rec` edited in the worktree: ones
    MANIFEST.md names, and ones an earlier tests commit holds (a dropped check)."""
    brief = next((b for b in c.state.get("briefs", [])
                  if b["worker"] == "fixer" and b["n"] == rec["n"]), {})
    checks = set(cmd_work.check_files(c.ad)) | {
        p for commit in c.state.get("tests_commits") or [] for p in commit["paths"]}
    return sorted(p for p in fix_changes(c, brief) if p in checks)


def manifest_gaps(c):
    """(condition ids, gap lines) from check-manifest, or None."""
    code, out, err = run_autodev(c, "check-manifest", "--json")
    if code == 0:
        return None
    try:
        data = json.loads(out)
    except ValueError:
        data = None
    data = data if isinstance(data, dict) else {}
    ids = [i.strip() for i in str(data.get("respawn", "")).split(",") if i.strip()]
    if code != 1 or data.get("result") != "GAPS" or not ids:
        # MALFORMED (or anything else) is a broken artifact, never a round.
        raise art.ArtifactError(
            f"check-manifest did not check the acceptance tester's return (exit {code}, "
            f"{data.get('result') or 'no result'}): "
            f"{data.get('message') or (err or out).strip()}")
    return ids, data.get("gap", [])


def post_plan_gate(c, after):
    gate = c.gate("post-plan")
    if gate and gate["choice"] == "revise":
        revised = c.last("planner", after=gate["seq"], mode="revise")
        if revised is None:
            words = cmd_review.gate_view.key_text(gate["reason"], gate.get("key"))
            return spawn(c, "planner", "revise", {"direction": words or
                                                  "the user asked for changes"},
                         rule="the user chose to revise the plan (no round is spent)")
    latest = max([e["seq"] for e in c.recs("planner", after=after)] + [after])
    if gate is None or (gate["choice"] == "revise" and gate["seq"] < latest):
        return gate_question(c, "post-plan", {
            "Approve & build": c.cmd("gate", "post-plan", "proceed"),
            "Revise plan (tell me what to change)":
                c.cmd("gate", "post-plan", "revise", "--reason", "<what the user said>"),
            "Stop": c.cmd("gate", "post-plan", "stop")},
            "the post-plan gate is on (high risk or the config)")
    return None


def gate_question(c, gate, answers, rule):
    builder = {"post-plan": cmd_review.post_plan_summary, "pr": cmd_review.open_pr_summary,
               "ready": cmd_review.ready_summary, "main": cmd_review.main_summary}[gate]
    ns = type("Args", (), {"pr": None, "dir": c.dir, "json": False})()
    try:
        lines, extra, codes = builder(c.state, c.ad, ns)
    except Fail as exc:
        if exc.code == CANNOT_RUN:
            raise
        if gate in ("pr", "ready") and exc.token == "STALE":
            return stale_again(c, str(exc))
        return stop([f"The {gate} gate's checks failed, so it can't be asked: {exc}"],
                    f"a {gate} gate precondition failed", retry={},
                    no_signoff="the gate's checks protect what ships", number=None)
    # What D1, N2 … stand for, for `gate … --reason` (gate_view.key_text), and
    # which of them are questions on the contract (lib/questions.py), so `gate`
    # records the ones a Fix these first answer names. Saved quietly: asking a
    # gate is not an event of the run.
    saved = {"gate": gate, "codes": codes,
             "shown": sorted(cmd_review.gate_view.shown(lines))}
    asked = cmd_review.question_items(c.state, c.ad) if gate == "ready" else []
    lines_of = {cq.gate_line(q): [q["key"]] for q in asked if q["status"] == "open"}
    # The decision on a fix asked for here that the fixer didn't make: an
    # answer naming it carries over the questions that fix named.
    unmade = overrides.gate_fix_result(c.state) if gate == "ready" else None
    if unmade:
        carried = next((g.get("questions") or [] for g in c.state["gates"]
                        if g.get("gate") == "ready" and g.get("seq") == unmade["seq"]), [])
        lines_of.update({text: carried for text in codes.values()
                         if carried and text.startswith(cmd_review.UNMADE_FIX)})
    named = {code: lines_of[text] for code, text in codes.items() if text in lines_of}
    if named:
        saved["questions"] = named
    if not c.readonly and c.state.get("gate_codes") != saved:
        c.state["gate_codes"] = saved
        c.quiet = True
    if gate == "ready" and not c.readonly:
        # The contract changes this gate shows: the main gate names any since.
        items = cmd_review.contract_items(c.state, c.ad)
        contract.write_full_diff(c.ad, items)  # what the gate lists, every line of it
        seen = {i["key"]: i["digest"] for i in items}
        if c.state.get("contract_seen") != seen:
            c.state["contract_seen"] = seen
            c.quiet = True
        # The (fix, path) pairs of the fixers' changes this gate shows.
        beyond = sorted({tuple(key) for key, _ in overrides.beyond_items(
            c.state, live=set(cmd_review.change_files(c.state, c.ad)))})
        seen = [list(key) for key in beyond]
        if seen and c.state.get("beyond_seen") != seen:
            c.state["beyond_seen"] = seen
            c.quiet = True
        elif not seen and "beyond_seen" in c.state:  # all put back since
            c.state.pop("beyond_seen")
            c.quiet = True
        # The questions on the contract this gate asks: marking the PR ready
        # keeps each (lib/questions.py), and the main gate asks only one
        # raised since.
        seen = {q["key"]: q["digest"] for q in asked if q["status"] == "open"}
        if seen and c.state.get("questions_seen") != seen:
            c.state["questions_seen"] = seen
            c.quiet = True
        elif not seen and "questions_seen" in c.state:
            c.state.pop("questions_seen")
            c.quiet = True
    options = cmd_review.gate_options(c.state, gate)
    questions = [cmd_review.question("Gate", f"{gate} gate: how do you want to proceed?",
                                     options)] + extra
    pairs = [(label, answers[label]) for label in options]
    for triage in extra:  # one answer per pre-existing security finding
        for label, value in cmd_review.TRIAGE_VALUES.items():
            pairs.append((f"{triage['header']}: {label}",
                          c.cmd("mark", f"triage-{triage['header']}", "--value", value)))
    return ask(c, f"the {gate} gate", lines, questions, pairs, rule, key=gate)


# ---------------------------------------------------------------- Phase 4

def phase4(c):
    start = c.start(4)
    coder = c.last("coder", after=start)
    if coder is None:
        return spawn(c, "coder", "build", rule="Phase 4: the coder builds from the plan "
                     "and runs the quality gate to green")
    result = change_step(c, start, first=None)
    if result is DONE_MARK:
        c.finish(4)
        return None
    return result

# The risk tier is re-checked from the diff once the quality gate is green
# (the end of Phase 5), before anything is pushed or reviewed: a path that names a
# sensitive area or matches a glob the repo declares sensitive (settings'
# sensitive_paths), a sensitive word on a line the build adds, or a large change
# makes the run high-risk. The tier never goes down. A path or an added line is
# split into whole words, at non-alphanumerics and camelCase humps (`UserAuth.ts`
# is user, auth, ts; `author.ts` is author, ts), and each word is looked up in
# SENSITIVE_WORDS. Lock files are left out of the line count and the word scan.
SENSITIVE_WORDS = frozenset((
    "auth", "authn", "authz", "authentication", "authorization", "login", "logout",
    "signin", "signup", "session", "sessions", "password", "passwords", "passwd",
    "credential", "credentials", "secret", "secrets", "token", "tokens", "oauth", "saml",
    "jwt", "sso", "crypto", "encrypt", "encryption", "decrypt", "permission",
    "permissions", "acl", "rbac", "payment", "payments", "billing", "invoice",
    "invoices", "checkout", "migration", "migrations", "migrate", "security"))
LARGE_FILES = 25
LARGE_LINES = 800
LOCK_FILE_RE = re.compile(r"(^|[-._])lock([-._]|$)|^go\.sum$", re.IGNORECASE)


def risk_recheck(c):
    """Re-check the tier from the build's diff, once (state's risk_recheck)."""
    if "risk_recheck" in c.state or c.readonly:
        return  # --explain shows the step after it; the next `next` re-checks
    paths, lines, added = build_diff(c)
    # .get: a run started before 5.1 has no sensitive_paths in its settings.
    declared = [glob_regex(g) for g in c.state["settings"].get("sensitive_paths") or []
                if isinstance(g, str) and g.strip("/")]
    why = []
    sensitive = [p for p in paths if sensitive_path(p) or declared_path(p, declared)]
    if sensitive:
        why.append("it touches " + ", ".join(printable(p) for p in sensitive[:5])
                   + (f" and {len(sensitive) - 5} more" if len(sensitive) > 5 else ""))
    hits = [(p, sorted(words)[:3]) for p, words in sorted(added.items())
            if words and p not in sensitive]
    if hits:
        why.append("it adds lines naming a sensitive area: "
                   + ", ".join(f"{printable(p)} ({', '.join(w)})" for p, w in hits[:5])
                   + (f" and {len(hits) - 5} more" if len(hits) > 5 else ""))
    if len(paths) > LARGE_FILES or lines > LARGE_LINES:
        why.append(f"it is large ({len(paths)} files, {lines} lines changed)")
    c.state["risk_recheck"] = {"seq": c.seq(), "high": bool(why), "why": why,
                               "files": len(paths), "lines": lines}
    if why and not c.state.get("high_risk"):
        c.state["high_risk"] = True
        c.state["risk_recheck"]["raised"] = True
        st.add_note(c.state, "risk raised to high after the build: " + "; ".join(why))
    c.dirty = True


def printable(path):
    """`path` as text the ledger can write: a byte that isn't UTF-8 (read with
    surrogateescape) shows as `\\xe9`, so state.json and WORK_LOG.md save."""
    return path.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace")


def path_words(path):
    """The whole words of a path, lowercased: split at non-alphanumerics and at
    camelCase humps (`OAuthToken` is o, auth, token; `HTTPServer` is http, server)."""
    words = []
    for part in re.split(r"[^A-Za-z0-9]+", path):
        words += re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+", part)
    return [w.lower() for w in words]


def sensitive_path(path):
    return any(word in SENSITIVE_WORDS for word in path_words(path))


def lock_file(path):
    return bool(LOCK_FILE_RE.search(Path(path).name))


def glob_regex(pattern):
    """A declared glob as a regex to fullmatch against a repo path. A pattern
    with a `/` anywhere is anchored at the repo root (a trailing `/` means
    everything under it); one without matches a file name at any depth. `*` and
    `?` stop at `/`; a whole `**` segment spans any number of folders, none
    included. Anything else, `[` included, is literal."""
    anchored = "/" in pattern
    body = pattern.lstrip("/")
    if body.endswith("/"):
        body += "**"
    segments = body.split("/")
    out = []
    for i, seg in enumerate(segments):
        last = i == len(segments) - 1
        if seg == "**":
            out.append(".*" if last else "(?:[^/]+/)*")
            continue
        out.append("".join("[^/]*" if ch == "*" else "[^/]" if ch == "?"
                           else re.escape(ch) for ch in seg))
        if not last:
            out.append("/")
    return re.compile(("" if anchored else "(?:.*/)?") + "".join(out), re.DOTALL)


def declared_path(path, regexes):
    return any(r.fullmatch(path) for r in regexes)


GIT_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13,
               '"': 34, "\\": 92}


def diff_name(text):
    """The path in a `+++ b/<path>` header, as `git status` names it: one
    trailing tab dropped (git adds it after a name holding a space), and a
    C-quoted name unquoted. None for `/dev/null` (a deletion)."""
    if text.endswith("\t"):
        text = text[:-1]
    if len(text) >= 2 and text[0] == text[-1] == '"':
        raw, body, i = bytearray(), text[1:-1], 0
        while i < len(body):
            ch = body[i]
            if ch == "\\" and i + 1 < len(body):
                nxt = body[i + 1]
                if re.fullmatch(r"[0-7]{3}", body[i + 1:i + 4]):
                    raw.append(int(body[i + 1:i + 4], 8) & 0xFF)
                    i += 4
                    continue
                if nxt in GIT_ESCAPES:
                    raw.append(GIT_ESCAPES[nxt])
                    i += 2
                    continue
            raw += ch.encode("utf-8", "surrogateescape")
            i += 1
        text = raw.decode("utf-8", "surrogateescape")
    if text == "/dev/null" or not text.startswith("b/"):
        return None
    return text[2:]


def line_words(line):
    return {w for w in path_words(line) if w in SENSITIVE_WORDS}


def added_words(c, base, untracked):
    """{path: the SENSITIVE_WORDS on the lines the build adds}: the `+` lines of
    the diff from `base` to the working tree, and every line of an untracked
    file. Lock files, binary files and .auto-dev/ are left out."""
    def counted(p):
        return p and not p.startswith(".auto-dev/") and not lock_file(p)

    found = {}
    # The prefixes, colour, quoting, renames and submodule format are pinned, so
    # the user's diff config (diff.noprefix, diff.mnemonicPrefix, diff.renames,
    # diff.submodule) can't change the headers and lines parsed here. A moved
    # file's lines count as added, as an untracked move's do.
    code, text, _ = git(c.wt, "-c", "core.quotePath=false", "diff", "-U0", "--no-color",
                        "--no-ext-diff", "--no-textconv", "--no-renames",
                        "--submodule=short", "--src-prefix=a/", "--dst-prefix=b/",
                        base or "HEAD", check=False, errors="surrogateescape")
    current, in_hunk = None, False
    for line in (text.split("\n") if code == 0 else ()):
        if line.startswith("diff --git "):
            current, in_hunk = None, False
        elif not in_hunk and line.startswith("+++ "):
            name = diff_name(line[4:])
            current = name if counted(name) else None
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk and current and line.startswith("+"):
            found.setdefault(current, set()).update(line_words(line[1:]))
    for p in untracked:
        if not counted(p):
            continue
        try:
            body = (Path(c.wt) / p).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "\0" in body:
            continue  # binary
        words = set()
        for line in body.splitlines():
            words |= line_words(line)
        found[p] = words
    return found


def build_diff(c):
    """(changed paths outside .auto-dev/, lines changed, {path: the sensitive
    words on its added lines}) between the branch's merge base and the working
    tree, untracked files included."""
    def out(*args):
        code, text, _ = git(c.wt, *args, check=False, errors="surrogateescape")
        return text if code == 0 else ""

    # Names are read NUL-separated and unquoted, as `changed_paths` reads them,
    # so a name git quotes (non-ASCII, `"`, `\`) is the same string everywhere.
    add, remove = changed_paths(c.wt)
    base = cmd_work.base_commit(c.wt, c.state["repo"]["base"])
    committed = out("-c", "core.quotePath=false", "diff", "--name-only", "-z",
                    "--no-renames", f"{base}..HEAD").split("\0") if base else []
    paths = sorted({p for p in add + remove + committed
                    if p and not p.startswith(".auto-dev/")})
    lines = 0
    for row in out("diff", "--numstat", base or "HEAD").splitlines():
        cells = row.split("\t")
        if len(cells) == 3 and not cells[2].startswith(".auto-dev/") and \
                not lock_file(cells[2]):
            lines += sum(int(n) for n in cells[:2] if n.isdigit())
    tracked = set(out("ls-files", "-z").split("\0"))
    for p in add:
        if p not in tracked and not lock_file(p):
            try:
                lines += len((Path(c.wt) / p).read_text(encoding="utf-8",
                                                          errors="replace").splitlines())
            except OSError:
                pass
    return paths, lines, added_words(c, base, [p for p in add if p not in tracked])


# ---------------------------------------------------------------- the change loop
#
# A change (the build, a correction, a fix at a stop, code changed outside the
# pipeline) runs its workers (the coder; the planner when the coder stops a
# step, then the acceptance tester when the plan's revision changed an entry
# point a check calls), then
# the quality gate, which `next` has the orchestrator run as a script
# (`autodev.py quality-gate`), never a worker. A red gate gets up to two coder
# corrections (no round), the second only when the first changed what fails;
# red after them, the run stops and the user decides.

DONE_MARK = object()


def change_step(c, start, first):
    """One step of a change's workers after `start`: an action, or DONE_MARK
    once the change is made (the gate follows). `first` starts the change
    (None in Phase 4, where the coder's build is the change)."""
    recs = c.recs(LOOP, after=start)
    if not recs:
        return first() if first else DONE_MARK
    latest = recs[-1]
    worker, nxt = latest["worker"], latest["next"]
    if worker == "coder":
        if nxt == "MUTATION_LEFT_CHANGES":
            return mutation_stop(c, latest)
        # UNCHANGED (a correction for red CI or comments it changed nothing
        # for) is done like BUILT: the correction closes on the verified
        # commit, and ci_step stops when CI needs a person.
        return blocked_step(c, latest, start) if nxt == "BLOCKED" else DONE_MARK
    if worker == "planner":
        if latest.get("mode") == "revise":  # a correction that reconsiders the approach
            return reconsidered_step(c)
        coder = c.last("coder", after=start, before=latest["seq"])
        return blocked_step(c, coder, start)
    # the acceptance tester, after a plan revision changed an entry point
    trigger = next((r for r in reversed(recs[:-1])
                    if r["worker"] != "acceptance-tester"), None)
    if trigger and trigger["worker"] == "planner":
        if trigger.get("mode") == "revise":
            return reconsidered_step(c)
        coder = c.last("coder", after=start, before=trigger["seq"])
        return blocked_step(c, coder, start)
    return DONE_MARK


def reconsidered_step(c):
    """The step after the planner revised the plan in a correction that
    reconsiders the approach (corr_coder): the tester for changed entry
    points, then the coder."""
    corr = (c.p6.get("corrections") or [None])[-1]
    if not corr or not (corr.get("file") or corr.get("sets")):
        return DONE_MARK
    return corr_coder(c, corr, None, RECONSIDER_RULE)


def gate_runs(c, after):
    """The quality-gate runs since seq `after` that no retry set aside."""
    return [g for g in c.state.get("gate_runs") or []
            if g.get("seq", 0) >= after and not g.get("aside")]


def gate_step(c, start):
    """The quality gate on the code as it is now, after the change that began
    at `start`: DONE_MARK once it is green (or fails only on checks the user
    signed off)."""
    now = cmd_review.print_tree(c.wt)
    key = cmd_gate.gate_key(c.state)
    last = (gate_runs(c, 0) or [None])[-1]
    if last and last["tree"] == now and last.get("gate") == key and passed(c, last):
        return DONE_MARK  # the code and the gate are what a green run checked
    runs = gate_runs(c, start)
    if not runs or runs[-1]["tree"] != now or runs[-1].get("gate") != key or \
            c.last(LOOP, after=runs[-1]["seq"]) is not None:
        return ask_gate(c, now)
    latest = runs[-1]
    failing = latest.get("failing") or []
    if passed(c, latest):
        return DONE_MARK
    signed = overrides.accepted_reports(c.state, latest)
    reports = ", ".join(f"{c.ad}/lint/{r}" for r in failing)
    reds = [g for g in runs if g["result"] == "RED"]
    corr = gate_correction(c, start)
    # A BLOCKED coder and its re-dispatch after the planner are one fix.
    fixes = len([r for r in c.recs("coder", after=reds[0]["seq"]) if r["next"] != "BLOCKED"]
                ) + (1 if corr else 0)
    before = reds[-2] if len(reds) > 1 else (corr or {}).get("red")
    if fixes >= GATE_FIXES or (fixes and same_failure(before, latest)):
        why = ("it changed nothing in what fails" if fixes < GATE_FIXES else
               f"its {GATE_FIXES} corrections")
        return stop([(f"The quality gate is still red after the coder's correction for "
                     f"it ({why}); never ship a red build. Tell the user which checks "
                     f"fail: {reports}, and what the coder said about them in its "
                     "result.")], "the quality gate is red after its correction",
                    retry={"gate": True},
                    signoff={"reports": failing}, kind="red-gate", number=9)
    # A report the user signed off counts as green for the rest of the run.
    to_fix = ", ".join(f"{c.ad}/lint/{r}" for r in failing if r not in signed)
    return spawn(c, "coder", "correction", {
        "corrections_file": f"the failing quality-gate checks: {to_fix} (each report's "
                            f"output tail says what fails; the whole output is under "
                            f"{c.ad}/tmp/run/)" + base_new_text(c, latest)},
        rule=f"the quality gate is red: the coder makes it green (no round; up to "
             f"{GATE_FIXES} corrections, the second only when the first changed what "
             "fails; then a stop)")


GATE_FIXES = 2  # coder corrections for a red quality gate before the run stops


def base_new_text(c, run):
    """For a correction: each check the user signed off as red on the base
    branch that now fails in new ways, with the lines its base run didn't
    have. Those are the coder's to fix; the base's old failures stay."""
    signed = overrides.base_signed(c.state)
    found = {r: lines for r, lines in (run.get("base_new") or {}).items() if r in signed}
    if not found:
        return ""
    parts = []
    for report, lines in found.items():
        parts.append(f"{report} was red on the base branch, and the user signed that off: "
                     "fix only these lines its run on the untouched code didn't have, and "
                     "leave its old failures as they are: "
                     + " | ".join(line.strip()[:200] for line in lines))
    return ". " + ". ".join(parts)


def passed(c, run):
    """Whether gate run `run` counts as green: it is, or it fails only on checks
    the user signed off (at a red-gate stop, or as red on the base branch while
    they fail the same way there)."""
    failing = set(run.get("failing") or [])
    if run["result"] == "GREEN":
        return True
    return bool(failing) and failing <= overrides.accepted_reports(c.state, run)


def gate_correction(c, start):
    """The Phase 6 correction that began at `start` for a red whole gate
    (whole_gate_step), or None: its coder counts as the first gate fix."""
    return next((k for k in c.p6.get("corrections") or []
                 if k.get("entry") == "gate" and k.get("seq") == start), None)


def same_failure(before, after):
    """Whether two red gate runs fail the same checks with the same output
    (a run from before 6.0 records no outputs: never the same)."""
    if not before or not after:
        return False
    return (set(before.get("failing") or []) == set(after.get("failing") or [])
            and bool(before.get("outputs")) and before.get("outputs") == after.get("outputs"))


GATE_ASKS = 3  # the gate asked for this many times on one tree, with no run recorded


GATE_RULE = ("the code changed since the quality gate last ran: `next` confirms it "
             "before anything is pushed (no worker)")


def ask_gate(c, tree, rule=GATE_RULE, show_rule=False):
    """Ask the orchestrator to run the quality gate; a stop once it was asked
    GATE_ASKS times on this tree and no run was recorded (it never finishes).
    With `show_rule`, the rule is printed without --explain too."""
    asked = c.state.setdefault("gate_asked", {})
    if asked.get(tree, 0) >= GATE_ASKS:
        return stop([(f"The quality gate was asked for {GATE_ASKS} times on this code and "
                     "no run was recorded: it never finished (the whole gate may take "
                     "longer than a command may run). Tell the user; a check's own "
                     f"output is under {c.ad}/tmp/run/. Once it can finish (run it in "
                     "the background, or the profile's slow check made faster), "
                     "`auto-dev continue` asks for it again.")],
                    "the quality gate never finished", retry={"gate": True},
                    no_signoff="nothing says the gate is green", number=9)
    if not c.readonly:
        asked[tree] = asked.get(tree, 0) + 1
        c.dirty = True
    return action(f"run the quality gate: `{c.cmd('quality-gate')}`. It runs every "
                  "non-test check whole, and the gate's one test check only on the "
                  "change's tests when CI is watched (every check whole when it isn't, "
                  "or when the gate has two or more test checks), and writes their "
                  "reports. Run it with the Bash tool's timeout at 600000 ms; if "
                  "the gate can take longer than that, run it in the background and "
                  "wait for it to finish. Then run AFTER whatever it exits", rule,
                  AFTER=[c.cmd("next")], **({SHOW_RULE: True} if show_rule else {}))


def mutation_stop(c, coder):
    """The coder's mutation run may have left a planted change in the source."""
    return stop([("The mutation step may have left changes in the source; the tree may "
                  "not be the code that was built. Tell the user the paths the coder "
                  "named above its result block; build nothing more on it.")],
                "the coder returned MUTATION_LEFT_CHANGES",
                retry={"aside": [job_of(coder)]},
                no_signoff="the tree may hold a planted change; check it, then retry",
                number=10)


VERIFY_RULE = ("the code or PLAN.md changed since the coder last verified it "
               "(SPEC_EVAL.md is for other code or conditions): the coder verifies again "
               "before the gate (no round)")


def verify_step(c, start):
    """DONE_MARK when SPEC_EVAL.md, the coder's evidence, is for the code and
    the conditions as they are now; else the coder in verify mode. `record`
    holds every coder result to the tree it returned on, and notes the
    PLAN.md it was written against (state's evidence_spec), so the report goes
    stale only when another worker changed the code since (the acceptance
    tester's repair, the fixer at a stop), commits came in from outside the
    run, or PLAN.md changed (a fix at a stop)."""
    from .cmd_pr import report_tree
    code = report_tree(c.ad) == cmd_review.print_tree(c.wt)
    spec = c.state.get("evidence_spec") in (None, cmd_work.digest(c.ad / "PLAN.md"))
    if code and spec:
        return DONE_MARK
    why = ("the code changed since your last verification (another worker's change, "
           "or commits from outside the run)" if not code else
           "PLAN.md's conditions changed since your last verification")
    return spawn(c, "coder", "verify", {
        "what_changed": f"{why}: {c.ad}/SPEC_EVAL.md is for other code or conditions"},
        rule=VERIFY_RULE)


def settle_change(c, start, first):
    """The change's workers, then the coder's verification if the code changed
    since it, then the quality gate: DONE_MARK when all are done."""
    result = change_step(c, start, first)
    if result is not DONE_MARK:
        return result
    result = verify_step(c, start)
    if result is not DONE_MARK:
        return result
    return gate_step(c, start)


def decisions_since(c, start, rule):
    """Where the planner's decisions in a row start counting (PLAN_DECISIONS):
    `start`, or the user's last retry, or a fix the fixer carried out, at the
    stop `rule` names, after which the planner gets its decisions again. A fix
    that ended proposed, cannot or failed changed nothing: the stop asks
    again, with what the fixer said."""
    answered = [o.get("done_seq", o["seq"]) for o in c.state.get("overrides") or []
                if o["stop"].get("rule") == rule and (
                    o["choice"] == "retry"
                    or (o["choice"] == "fix" and o.get("status") == "fixed"))]
    return max([start] + answered)


def coder_correction(c, corrections_file, budget, rule, sets=None):
    """The coder's correction: `corrections_file` (`none` for one that only
    carries red CI or people's comments), and `sets`, the red checks
    (`failing`) or the comments file (`comments`) it carries too."""
    return spawn(c, "coder", "correction",
                 {"corrections_file": corrections_file or "none", **(sets or {})},
                 rule=rule, budget=budget)


def blocked_step(c, coder, start):
    """The coder stopped steps: the planner decides; then the coder again, at no
    round. Stopped again after that, in the same change, the planner decides
    again, up to PLAN_DECISIONS times in a row; then the user decides."""
    planner = c.last("planner", after=coder["seq"], mode="blocked")
    decided = c.recs("planner", after=decisions_since(c, start, BLOCKED_RULE),
                     before=coder["seq"], mode="blocked")
    if planner is None and len(decided) >= PLAN_DECISIONS:
        listed = c.ad / "blocked" / f"coder-{coder['n']}.md"
        return stop([("The coder stopped a step again after the planner decided "
                      f"{PLAN_DECISIONS} times. Tell the user the steps it stopped "
                      f"({listed}) and what the planner decided ({c.ad}/PLAN.md).")],
                    BLOCKED_RULE, retry={"aside": [job_of(coder)]},
                    no_signoff="the stopped steps aren't built", number=22)
    if planner is None:
        listed = c.ad / "blocked" / f"coder-{coder['n']}.md"
        return spawn(c, "planner", "blocked", {"blocked": f"the steps listed in {listed}"},
                     rule="the coder returned BLOCKED: the planner decides why (no round)")
    if planner["next"] == "SPEC_IMPOSSIBLE":
        return stop([("The planner judged the spec impossible to meet as written. Tell "
                     f"the user its reasons (its reply, and {c.ad}/PLAN.md).")],
                    "the planner returned SPEC_IMPOSSIBLE",
                    retry={"aside": [job_of(planner)]},
                    no_signoff="the plan has no way to meet the spec; say how to change it",
                    number=8)
    if planner["data"].get("entry_points_changed") == "yes" and \
            c.last("acceptance-tester", after=planner["seq"]) is None:
        return spawn(c, "acceptance-tester", "repair", {
            "scope": ENTRY_POINT_SCOPE,
            "report": f"the plan was revised after a blocked step: see {c.ad}/"
                      "PLAN.md"},
            rule="the revised plan changed the checks' entry points (no round)")
    # Only a planner's result or a tester after it leads here, so the coder
    # has not gone again yet.
    return spawn(c, "coder", coder.get("mode") or "build", dict(coder.get("sets") or {}),
                 rule=f"the planner returned {planner['next']}: the coder goes again "
                      "(no round)")


# ---------------------------------------------------------------- what the user decides
#
# The coder changes the contract itself when the build shows it wrong
# (lib/contract.py), and the ready-for-review gate shows each change first. A
# criterion the reviewer finds wrong or missing (its `spec_problems`) is a
# question for that gate too (lib/questions.py), like the planner's reading of
# a condition that reads two ways: the run goes on building to PLAN.md as
# written, and the user decides there. Only a problem the reviewer marks
# blocking (no change can meet the conditions together) stops the run: the user
# decides through the stop's question (a fix, a retry, or a sign-off that keeps
# the spec as written). What the user kept, and what was raised already, is
# told to every later worker that judges it (KEPT_SLOTS), so it is not raised
# again.

# The workers told what the user kept, by the slot each is told it in.
KEPT_SLOTS = {"reviewer": ("spec_kept",), "coder": ("spec_kept",)}


def brief_entry(c, worker, n):
    return next((e for e in c.state.get("briefs", [])
                 if e["worker"] == worker and e["n"] == n), None)


def in_jobs(c, jobs, worker, n):
    """Whether job worker-n is one of `jobs`, or a retry of one."""
    seen = set()
    while n is not None and n not in seen:
        if [worker, n] in jobs:
            return True
        seen.add(n)
        entry = brief_entry(c, worker, n)
        n = entry.get("retry") if entry else None
    return False


def spec_problems(rec):
    """How many criteria an ok result found wrong or missing."""
    if not rec or rec.get("status") != "ok":
        return 0
    return _int(rec.get("data", {}).get("spec_problems"))


def spec_stop(c, recs, where):
    """The stop for the results in `recs` that found a criterion wrong in a
    way that blocks the build (the conditions contradict: no change can meet
    them together), or None. Each other spec problem is recorded as a
    question for the ready-for-review gate (lib/questions.py), and the run
    goes on. Retrying sets the results aside, so their step runs again;
    signing off keeps PLAN.md as written and acts on them as if they found
    nothing."""
    found = []
    for r in recs:
        if not (r and spec_problems(r)):
            continue
        path = c.ad / "spec-problems" / f"{r['worker']}-{r['n']}.md"
        entries = cmd_work.spec_problem_entries(path)
        carried = [(cid, why) for cid, why, blocking in entries if not blocking]
        if not c.readonly and cq.note_spec(c.state, c.ad, r, carried, c.seq()):
            c.dirty = True
        blocking = [(cid, why) for cid, why, blocks in entries if blocks]
        if blocking:
            found.append((r, path, blocking))
    if not found:
        return None
    lines, kept = [], []
    for r, path, blocking in found:
        lines.append(f"{r['worker']} #{r['n']} ({path}):")
        for cid, why in blocking:
            lines.append(f"- condition {cid}: {why}")
            if cid not in kept:
                kept.append(cid)
    return stop([(f"A worker found PLAN.md's conditions contradicting {where}: no change "
                  "can meet them together as written, so the build can't go on around "
                  "it. Workers never change the spec; the user decides. Tell the user "
                  "each item:"),
                 *lines,
                 ("To change the spec, the user says how (the fixer edits PLAN.md, and the "
                  "plan and checks when they say so); signing off keeps PLAN.md as written. "
                  "The reviewer's other spec problems, if any, wait for the "
                  f"ready-for-review gate. State and artifacts: {c.ad}")],
                "the reviewer found the conditions contradicting",
                retry={"aside": [job_of(r) for r, _, _ in found]},
                signoff={"rewrites": [[r["worker"], r["n"], r["next"], {"spec_problems": "0"}]
                                      for r, _, _ in found],
                         "kept": kept},
                kind="spec-problem", number=20)


def kept_texts(c, worker=None):
    """{slot: text} of what the user kept at a stop, for a later worker's
    brief, and the questions carried to the ready-for-review gate
    (lib/questions.py): the reviewer is told each one raised already, the
    coder each one the user kept there."""
    spec = []
    for o in c.state.get("overrides") or []:
        if o["choice"] != "signoff":
            continue
        kind = o["stop"].get("kind")
        kept = [k if k == "missing" else art.condition_id(str(k))
                for k in (o["stop"].get("signoff") or {}).get("kept") or []]
        words = (o.get("text") or "").splitlines()[0] if o.get("text") else ""
        named = ", ".join("a missing criterion" if k == "missing" else k for k in kept)
        if kind == "spec-problem" and kept:
            spec.append(f"{named} (the user's words: {words})")
    out = {}
    if spec:
        out["spec_kept"] = ("the user kept PLAN.md as written for: " + "; ".join(spec)
                            + ". Judge these as worded; never report them as spec "
                              "problems again")
    raised = cq.brief_text(c.state, c.ad, worker) if worker in KEPT_SLOTS else ""
    if raised:
        out["spec_kept"] = (out["spec_kept"] + ". Also " if spec else "") + raised
    return out


# ---------------------------------------------------------------- Phase 5

def phase5(c):
    """The quality gate, run by `next` (no worker) on the built code, then the
    risk tier re-checked from the diff. A red gate goes back to the coder."""
    start = c.start(5)
    result = settle_change(c, start, first=None)
    if result is not DONE_MARK:
        return result
    risk_recheck(c)
    raised = c.state.get("risk_recheck") or {}
    if raised.get("raised") and st.mutation_cap(c.state) > 0 and \
            c.last("coder", after=raised["seq"]) is None:
        # The coder ran its mutation check at the standard-risk cap: the full
        # cap is the high-risk tier's.
        return spawn(c, "coder", "verify", {
            "what_changed": "the risk tier rose to high after the build ("
                            + "; ".join(raised.get("why") or []) + "), and with it "
                            f"the mutation cap, now {st.mutation_cap(c.state)}; the code "
                            "is the one your evidence ran on: extend the mutant set to "
                            "the new cap with the code unchanged, as _Mode: verify_ "
                            "says"}, rule="the risk tier rose after the build: the coder "
                            "extends its mutation check to the high-risk cap (no round)")
    c.finish(5)
    return None


# ---------------------------------------------------------------- Phase 6
#
# 5.0's order: the verified build is committed, pushed and opened as a draft
# PR before any review (CI starts there), then the review runs alongside CI,
# then the ready-for-review gate, the PR marked ready, CI watched once more,
# people's comments, the main gate and the merge. Every correction lands on
# top of a commit: it runs, its review pass reviews the uncommitted
# correction, and it is committed and pushed in turn. The one change before
# the first commit is the re-check of code changed outside the pipeline since
# the Build stage. The open-the-PR gate (`gates.open_pr`, off by default) asks before the
# first push, for repos that must not push unreviewed code.

def phase6(c):
    c.start(6)
    p6 = c.p6
    p6.setdefault("passes", [])
    p6.setdefault("corrections", [])
    if p6.get("merged"):  # nothing before the merge runs again on a merged branch
        return main_step(c, p6["merged"])
    result = merge_pending_step(c) or lost_merge_step(c)  # a base merge `next` made
    if result is not None:
        return result
    result = open_correction(c) or reverify_step(c) or respec_step(c)
    if result is not None:
        return result
    if not p6.get("verified_sha") and not p6["passes"]:
        stale = check_fresh(c, "--phase", "5")
        if stale and not any(k["entry"] == "outside" for k in p6["corrections"]):
            return start_correction(c, "outside", None, None,
                                    "the code changed outside the pipeline since the Build stage: "
                                    "the quality gate runs on it first")
    if p6["passes"]:
        review = review_step(c, p6["passes"][-1])
        if review is not None:
            return review
        pass_ended(c, p6["passes"][-1])
    head = publish_step(c)
    if head is not None:
        return head
    if not reviewed_whole(c):
        return start_pass(c, "first", None, "the draft PR is open: the review checks "
                          "the whole change and the coder's evidence while CI runs")
    if (p6.get("body") or {}).get("reviewed") != p6["passes"][-1]["n"] or \
            reported_again(c, p6.get("body")) or unpublished(c):
        # The description reports an earlier pass, or (the draft's) none yet,
        # or a report the coder has since written again; or the one
        # generated for this pass is not on the PR yet (`pr publish` was not
        # run, or refused it, which is a stop there): never a step to skip.
        body = body_step(c, p6["verified_sha"])
        if body is not None:
            return body
    return ship_step(c, p6["verified_sha"])


def open_correction(c):
    corrections = c.p6["corrections"]
    if not corrections:
        return None
    corr = corrections[-1]
    passes = c.p6["passes"]
    if corr.get("closed") or (passes and passes[-1]["seq"] > corr["seq"]):
        return None
    result = settle_change(c, corr["seq"], first=lambda: first_of(c, corr))
    if result is not DONE_MARK:
        return result
    corr["closed"] = True
    c.dirty = True
    # Even when the budget ran out, the code changed: reviews are free, and the
    # gates need reports on the code as it is.
    if corr.get("since"):
        # Committed outside changes: a working-tree pass would see nothing. The
        # working tree against `since` holds the commits and any edit the
        # correction made on top (the coder's), new files included.
        if not c.readonly:
            cmd_checks.git_add_intent(c.wt, c.ad)
        files = [f for f in git(c.wt, "diff", "--name-only", corr["since"]).splitlines()
                 if f and not f.startswith(".auto-dev/")]
        return start_pass(c, "outside", files, "the outside commits are re-checked: the "
                          "review checks what they changed", since=corr["since"])
    if not corr["after_commit"]:
        return None  # before the first commit: the first pass reviews the whole change
    sha = c.p6.get("verified_sha")
    past = past_by(c, sha)
    if past:
        # HEAD is past the verified commit: a repair or a fix committed as a
        # tests commit on top of it, or commits the run did not make (a base
        # merged in by hand while the correction ran, or the branch rebased
        # onto it). A working-tree pass would see nothing
        # of them, and with a clean tree `commit` would find nothing to commit.
        # `commit` verifies HEAD instead (or commits the correction on top), and
        # the pass reviews everything since `sha`. HEAD is recorded with an edit
        # on top too: the pass reviews it, so a PR branch pushed to it is no new
        # outside push for moved_head while the pass's own findings are open.
        tests = past == "tests"
        add, remove = changed_paths(c.wt)
        head = git(c.wt, "rev-parse", "HEAD").strip()
        if c.p6.get("unverified_commit") != head:
            what = "tests commit" if tests else "commits"
            c.would(f"have `commit` verify the {what} on top of the verified one"
                    if not add and not remove else
                    f"record the {what} on top of the verified one as under re-check, "
                    "the correction to be committed on top of them",
                    "the correction was committed as a tests commit" if tests else
                    "HEAD moved past the verified commit through commits the run did "
                    "not make")
            c.p6["unverified_commit"] = head
            c.dirty = True
        if not reviewed_whole(c):
            return None
        if not c.readonly:
            cmd_checks.git_add_intent(c.wt, c.ad)
        files = [f for f in git(c.wt, "diff", "--name-only", sha).splitlines()
                 if f and not f.startswith(".auto-dev/")]
        return start_pass(c, "outside", files, (
            "the correction's tests commit is on top of the verified commit"
            if tests else "commits the run did not make are past the verified commit "
            "(a base merged in by hand, say)") + ": the pass checks everything "
            "since it", since=sha)
    if unchanged(c):  # nothing to review or commit: the verified commit stands
        if reviewed_whole(c) and corr.get("evidence") and \
                corr.get("report") != cmd_work.digest(c.ad / "SPEC_EVAL.md"):
            # The coder answered with new evidence and no code (an `evidence`
            # finding): the review judges the evidence; the commit stands.
            return start_pass(c, "after-commit", None, "the correction wrote new "
                              "evidence and changed no code: the review judges it")
        if reviewed_whole(c) and "contract" in corr and \
                corr["contract"] != contract_stamp(c):
            # A condition changed in PLAN.md (a PR comment's, say) with no code:
            # the review judges every contract change; the commit stands.
            return start_pass(c, "after-commit", None, "the correction changed the "
                              "contract (PLAN.md or MANIFEST.md) and no code: the review "
                              "judges the change")
        mark_committed(c, "the correction changed nothing")
        return None
    if not reviewed_whole(c):
        # A fix at a stop before the first review pass: it is committed on top,
        # and the first pass then reviews the whole change, the fix with it.
        return None
    return start_pass(c, "after-commit", None, "the correction is made and the gate is "
                      "green: the review checks it before it is committed on top")


def contract_stamp(c):
    """One digest of the contract's diff from its seal now (None when it
    can't be read): a correction that changed only PLAN.md or MANIFEST.md
    changes it, though the tree doesn't."""
    found = contract.digests(c.state, c.ad)
    if found is None:
        return None
    return hashlib.sha256(json.dumps(found, sort_keys=True).encode("utf-8")).hexdigest()


def first_of(c, corr):
    """The first step of correction `corr`: the coder (a check or condition a
    finding calls wrong is the coder's too); DONE_MARK when there is nothing
    for a worker (code changed outside the pipeline, or by the fixer at a
    stop): the coder verifies it (verify_step), then the gate runs on it."""
    if corr["entry"] == "verify":
        return spawn(c, "coder", "verify", {"what_changed": corr.get("why") or REVERIFY_WHY},
                     rule=corr["rule"])
    if corr["entry"] == "outside" or not (corr.get("file") or corr.get("sets")):
        return DONE_MARK
    return corr_coder(c, corr, corr.get("budget"), corr["rule"])


REVERIFY_WHY = ("the evidence from the running application that SPEC_EVAL.md cites was "
                "missing, changed or for other code when the PR description was "
                "generated, and the user asked for it to be checked again: run the "
                "running-system pass again and write SPEC_EVAL.md from what it records")
REVERIFY_RULE = ("the user retried the stop for the running-system evidence: the coder "
                 "observes the running application again (no round)")


RESPEC_WHY = ("PLAN.md's conditions changed since your last verification (an edit at "
              "a stop): SPEC_EVAL.md is for other conditions; judge every condition as "
              "PLAN.md states it now")
RESPEC_RULE = ("PLAN.md changed since the coder's evidence was written: the coder "
               "verifies against it before the run goes on (no round)")


def respec_step(c):
    """The coder in verify mode when PLAN.md changed since its evidence was
    written and no correction is open to catch it (verify_step catches it
    inside one): PLAN.md edited by hand at a stop, say, which a retry then
    hands back to the review. Before any review pass, description or gate."""
    spec = c.state.get("evidence_spec")
    if not spec or spec == cmd_work.digest(c.ad / "PLAN.md") or \
            not (c.ad / "SPEC_EVAL.md").exists():
        return None
    return start_correction(c, "verify", None, None, RESPEC_RULE, why=RESPEC_WHY)


def reverify_step(c):
    """The correction a retry of the evidence stop asks for (overrides.apply_retry
    notes it as phase6.reverify): the coder verifies again, once per retry."""
    asked = c.p6.get("reverify")
    if not asked or any(k["entry"] == "verify" and k["seq"] > asked
                        for k in c.p6.get("corrections") or []):
        return None
    return start_correction(c, "verify", None, None, REVERIFY_RULE, why=REVERIFY_WHY)


RECONSIDER_RULE = ("the planner revised the plan to reconsider the approach: the coder "
                   "corrects against the revised plan (the same round)")


def corr_coder(c, corr, budget, rule):
    """The coder's part of correction `corr`. On a correction that reconsiders
    the approach (corr["reconsider"]), the planner's revise mode goes first,
    with the open findings and the direction to reconsider; when its revision
    changed an entry point a check calls, the tester repairs those checks;
    then the coder corrects against the revised plan. All in the correction's
    one round."""
    if corr.get("reconsider"):
        planner = c.last("planner", after=corr["seq"], mode="revise")
        if planner is None:
            return spawn(c, "planner", "revise", {"direction": corr["reconsider"]},
                         rule=rule, budget=budget)
        if planner["data"].get("entry_points_changed") == "yes" and \
                c.last("acceptance-tester", after=planner["seq"]) is None:
            return spawn(c, "acceptance-tester", "repair", {
                "scope": ENTRY_POINT_SCOPE,
                "report": f"the plan was revised to reconsider the approach: see "
                          f"{c.ad}/PLAN.md"},
                rule="the revised plan changed the checks' entry points (the same round)")
        budget, rule = None, RECONSIDER_RULE
    return coder_correction(c, corr["file"], budget, rule, corr.get("sets"))


def closed_correction(c, spend_id):
    """The closed correction paid for as `spend_id`, or None."""
    return next((k for k in c.p6.get("corrections", [])
                 if (k.get("spend_id") == spend_id or spend_id in (k.get("also") or []))
                 and k.get("closed") and not k.get("aside")), None)


def unchanged(c):
    """Whether the tree is the verified commit's: nothing to review or commit."""
    sha = c.p6.get("verified_sha")
    if not sha or base_merge.merge_head(c.wt):  # a base merge in progress is to commit
        return False
    add, remove = changed_paths(c.wt)
    return not add and not remove and git(c.wt, "rev-parse", "HEAD").strip() == sha


def past_by(c, sha):
    """How HEAD is past `sha`: None when no commit is (`rev-list sha..HEAD` is
    empty), "tests" when by recorded tests commits alone, else "outside": the
    commits include one the run did not make (a base merged in by hand, or the
    branch rebased onto it or amended, when `sha` is no ancestor of HEAD)."""
    if not sha:
        return None
    code, out, _ = git(c.wt, "rev-list", f"{sha}..HEAD", check=False)
    revs = out.split() if code == 0 else []
    if not revs:
        return None
    return "tests" if set(revs) <= set(cmd_work.tests_shas(c.state)) else "outside"


def mark_committed(c, why):
    """The verified commit holds the code as it is: no commit is needed."""
    c.p6["commit_seq"] = c.seq()
    st.add_note(c.state, f"{why}: commit {c.p6.get('verified_sha')} stands")
    c.dirty = True


def reviewed_whole(c):
    """Whether a first pass (the whole change) has started."""
    return any(p["scope"] == "first" for p in c.p6.get("passes") or [])


def marked_ready(c):
    return c.mark("pr-ready")


def start_correction(c, entry, file, spend_id, rule, why="", since=None,
                     also=None, red=None, found=False, reconsider=None, evidence=False,
                     sets=None, what=None):
    """A Phase 6 correction: the coder gets `file` (when given) and `sets`,
    what its brief carries besides (red CI's checks as `failing`, the PR's
    comments file as `comments`): a correction with either goes to the
    coder. `why` goes into the report when no round is left (the red checks,
    for CI), and `what` names what is open there (`file` when not given).
    `since` (an outside correction only): the outside changes are the commits
    after it, so the review pass that follows reviews `git diff <since>`.
    `found` (a review correction): the review found must-fix issues, which
    reconsider_due counts. `reconsider`: the planner's direction, sent to its
    revise mode before the coder (corr_coder).

    With no round left, a review pass's correction before the ready-for-review
    gate is not a stop: its open findings go to that gate, which names them.
    Every other correction with no round left stops the run."""
    after_commit = bool(c.p6.get("verified_sha"))
    budget = None
    if spend_id:
        budget = c.spend(spend_id, f"{entry} correction")
        what = what or file
        if budget is None and entry == "review" and not marked_ready(c):
            c.p6["exhausted"] = {"seq": c.seq(), "open": [what]}
            c.dirty = True
            return None
        if budget is None:
            return exhausted(c, "no round left for a correction",
                             (f"{why} " if why else "") + f"Tell the user what is open: {what}")
    # After the budget check (in memory only under --explain or a probe), so a
    # budget-exhausted stop is never hidden behind the step that would follow.
    c.would(f"start a {entry} correction ({file or what or 'the fixer'})", rule)
    corr = {"entry": entry, "file": file, "seq": c.seq(),
            "after_commit": after_commit, "rule": rule, "budget": budget,
            "spend_id": spend_id, "report": cmd_work.digest(c.ad / "SPEC_EVAL.md")}
    if entry == "verify" and why:
        corr["why"] = why
    if evidence:  # a review finding asked for evidence: new evidence alone answers it
        corr["evidence"] = True
    if since:
        corr["since"] = since
    if also:  # red CI folded in: its own correction id is settled by this one
        corr["also"] = also
    if sets:  # what the coder's brief carries besides the file (corr_coder)
        corr["sets"] = sets
    if c.state.get("contract"):  # the contract as it starts: a change shows (open_correction)
        corr["contract"] = contract_stamp(c)
    if red:  # a red whole gate's: the run it corrects, to tell progress by
        corr["red"] = {k: red.get(k) for k in ("seq", "failing", "outputs")}
    if found:
        corr["found"] = True
    if reconsider:
        corr["reconsider"] = reconsider
    c.p6["corrections"].append(corr)
    c.dirty = True
    return open_correction(c)  # its first step: a worker, or the gate


def check_fresh(c, *extra):
    code, out, err = run([sys.executable, str(SCRIPTS / "check-fresh.py"), c.wt,
                          str(c.ad), *extra], check=False)
    if code == 2:
        raise Fail(f"check-fresh.py could not run: {err.strip()}", CANNOT_RUN, "ERROR")
    return (err or out).strip() if code else ""


def start_pass(c, scope, files, rule, since=None):
    """A review pass: the one reviewer (code and security, and the coder's
    evidence), spawned on the draft PR while CI runs, at every risk level. It
    runs at the pass's effort (review_effort): depth is matched to risk by
    effort, not by more workers."""
    n = c.p6.get("review_pass", 0) + 1
    c.would(f"start review pass {n} ({scope}) and spawn the reviewer", rule)
    c.p6["review_pass"] = n
    (c.ad / "review" / f"pass-{n}").mkdir(parents=True, exist_ok=True)
    cmd_checks.git_add_intent(c.wt, c.ad)
    tree = cmd_review.print_tree(c.wt)
    if scope == "first":
        files = first_pass_files(c)
    effort = review_effort(c)
    # HEAD as the pass starts: committed_by_hand compares the HEAD it ends at
    # with it, so only a commit made while the pass was out reads as one.
    p = {"n": n, "scope": scope, "files": files or [], "tree": tree, "seq": c.seq(),
         "effort": effort, "start_head": git(c.wt, "rev-parse", "HEAD").strip()}
    if since:
        p["since"] = since
    c.p6["passes"].append(p)
    st.add_note(c.state, f"review pass {n}: one reviewer (code, security and the coder's "
                f"evidence) at effort {effort}")
    c.dirty = True
    judgment.snapshot_before(c.ad, n)  # the report as it stood, for review-build
    return spawn(c, "reviewer", None, reviewer_sets(c, p), rule=rule)


def first_pass_files(c):
    """The files a first pass's /code-review gets: those the branch adds or
    modifies against the commit it was cut from, outside .auto-dev/. A name
    that isn't UTF-8 can't go in a brief; the reviewer still sees it in its
    own diff."""
    cut = cmd_work.cut_commit(c.wt, c.state["repo"]["base"])
    names = git(c.wt, "diff", "--name-only", "--diff-filter=d", cut, "HEAD").splitlines()
    return [f for f in names if f and not f.startswith(".auto-dev/") and utf8(f)]


def utf8(text):
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def reviewer_sets(c, p):
    """The reviewer's brief: its pass's scope, the files it names, the tree it
    reviews (review-build reads it from the brief), the effort its
    /code-review runs at (the pass's), and what a fixer changed beyond the
    user's words or in CI, a dependency or the settings (`fixer_changes`),
    for it to judge."""
    scope = p["scope"]
    sets = {"scope": scope, "tree": p["tree"],
            "review_effort": p.get("effort") or review_effort(c)}
    fixed = [line for _, line in overrides.beyond_items(
        c.state, "the user's", live=set(cmd_review.change_files(c.state, c.ad)))]
    if fixed:
        sets["fixer_changes"] = "\n".join(fixed)
    if scope in ("first", "outside"):
        sets["files"] = ", ".join(p["files"]) or "none"
    if scope == "outside":
        sets["since"] = p.get("since") or "HEAD"
    return sets


def review_step(c, p):
    """Pass p: the reviewer, then one correction for whatever it left open."""
    recs = c.recs("reviewer", after=p["seq"], ok=False)
    rec = recs[-1] if recs and recs[-1]["status"] == "ok" else None
    if rec is None:
        twice = failed_twice(c, recs, "reviewer")
        if twice is not None:
            return twice
        return out_again(c, p, spawn(c, "reviewer", None, reviewer_sets(c, p),
                                     rule="the pass's reviewer failed: it gets one "
                                          "re-spawn"))
    rows = open_must_fix(art.read(c.ad / "CODE_REVIEW.md"))
    security_open = bool(confirmed_security(c))
    pass_ended(c, p)  # the pass's reviewer has returned: before any stop
    spec = spec_stop(c, [rec], f"in review pass {p['n']}")
    if spec is not None:
        return spec
    settled = settle_pass(c, p, rows, rec if security_open else None, spent_before(c, p))
    return None if settled is DONE_MARK else settled


def spent_before(c, p):
    """Whether no round was left for pass p's correction before the
    ready-for-review gate: its open findings go to that gate. After it, that
    covers only the passes the user marked the PR ready with: once they add
    rounds, a later pass's findings get their correction. A round added at
    the gate (`budget raise`) clears phase6.exhausted, so the pass's
    findings get their correction then."""
    ready = marked_ready(c)
    return bool(c.p6.get("exhausted")) and (ready is None or p["seq"] < ready.get("seq", 0))


def failed_twice(c, recs, who):
    """The stop for a pass's worker that did not return ok twice since the last
    resume, or None (it gets one re-spawn). not_ok leaves the pass's reviewer
    to review_step, which reads its results since the pass started."""
    tries = [r for r in recs if r.get("seq", 0) > c.resumed()]
    if len(tries) < 2 or tries[-1]["status"] == "ok" or tries[-2]["status"] == "ok":
        return None
    last = tries[-1]
    return stop([(f"{who} #{last['n']} did not return ok twice running. Tell the user "
                 "what it said above its result block, and that the run is paused here: "
                 "once the cause is fixed, `auto-dev continue` spawns it again."),
                 f"State and artifacts: {c.ad}"],
                f"the pass's {who} returned status {last['status']} twice",
                retry={"lift": True}, number=13)


def settle_pass(c, p, rows, sec, spent_out):
    """One correction for what pass p left open (the review's must-fix rows,
    the coder's evidence among them, and a confirmed security finding when
    `sec` is its reviewer's result), with red CI on the pushed commit folded
    in; DONE_MARK when nothing is open, or no round is left before the
    ready-for-review gate (the gate names what is open)."""
    if not (rows or sec):
        return DONE_MARK
    if spent_out:
        return None
    ci, red = ci_fold(c)
    if ci is not None:
        return ci
    return review_correction(c, p, rows, sec, red)


def ci_fold(c):
    """(an action or stop to take first, or None; the red CI watch to fold
    into the correction, or None). Before a pass's correction, CI settles on
    the pushed commit, so one correction takes red CI too, and the coder
    reads its logs in the same job; not while a PR head pushed outside the
    run is under re-check, and a newly moved head is re-checked (moved_head)
    before any wait."""
    if c.state["settings"].get("ci", "none") == "none":
        return None, None
    outside = next((k for k in reversed(c.p6["corrections"]) if k["entry"] == "outside"),
                   None)
    if outside and outside.get("since") and outside["seq"] > c.p6.get("commit_seq", 0):
        # A moved PR head is under re-check: CI on the old commit never reports,
        # and the new head is watched once `commit` verifies it.
        return None, None
    sha = c.p6.get("verified_sha")
    moved = moved_head(c, sha)
    if moved:
        return moved, None
    ci = c.p6.get("ci") or {}
    if ci.get("sha") != sha or ci.get("status") == "pending":
        return ci_watch(c, "findings are open: CI settles on the pushed commit first, so "
                        "one correction takes red CI too", sha), None
    if ci.get("status") != "red":
        return None, None
    if closed_correction(c, ci_spend(ci)):
        # A correction took this red CI already. Its change may not be
        # committed yet (a pass on it found more): never fold it again, and
        # never judge here that it changed nothing. CI is watched again once
        # its commit is pushed; only ci_step, after that, may stop.
        return None, None
    return None, ci


def ci_spend(ci):
    """The round id of the correction for the red CI watch `ci`."""
    return f"ci-{ci['seq']}"


def ci_sets(c, ci):
    """The coder's brief lines for the red CI watch `ci`: its red checks."""
    return {"failing": ("\n".join(ci.get("failing", [])) or "see `gh pr checks`")
            + base_ci_note(c)}


def review_correction(c, p, rows, sec, red=None):
    """One correction, one round, for what pass p left open: the open must-fix
    rows (the coder's evidence among them), the security review's confirmed
    must-fix findings (when `sec` is given), and red CI on the pushed commit
    (when `red`, its watch, is given), whose logs the coder reads in the same
    job."""
    files, why = [], []
    if rows:  # every open must-fix row, a `contract` one on a check or condition too
        files.append(f"{c.ad}/review/pass-{p['n']}/corrections.md")
    if sec:
        files.append(f"{c.ad}/review/security-corrections.md")
    if rows:
        why.append(f"pass {p['n']} left {len(rows)} must-fix finding(s) open")
    if sec:
        why.append("the security review found a confirmed must-fix finding")
    if red is not None:
        why.append("CI is red on the pushed commit")
    return must_fix(c, " and ".join(files) or f"{c.ad}/CODE_REVIEW.md", f"pass-{p['n']}",
                    " and ".join(why), coder=bool(files),
                    security=bool(sec),
                    also=[ci_spend(red)] if red is not None else None,
                    sets=ci_sets(c, red) if red is not None else None,
                    found=bool(sec) or any(_category(r) != "evidence" for r in rows),
                    evidence=any(_category(r) == "evidence" for r in rows))


PASS_SPEND_RE = re.compile(r"pass-(\d+)(?:-|$)")


def reconsider_due(c, n):
    """Whether review pass `n`, which found must-fix issues, is the
    REVIEW_PASSES-th pass in a row to do so: its correction then goes to the
    planner first, to reconsider the approach. Walks the passes before it: one
    counts when it ended in a review correction for must-fix findings of the
    code or security review; any other pass (clean, findings left for want
    of a round or signed off, a pass on a fix,
    CI, a comment or an outside change that found nothing) breaks the row, and
    so does a correction that reconsidered the approach."""
    ended = {}
    for k in c.p6.get("corrections") or []:
        match = PASS_SPEND_RE.match(str(k.get("spend_id") or ""))
        if k["entry"] == "review" and match and not k.get("aside"):
            ended[int(match.group(1))] = k
    streak = 0
    for q in c.p6.get("passes") or []:
        if q["n"] >= n:
            break
        k = ended.get(q["n"])
        streak = streak + 1 if k and k.get("found") and not k.get("reconsider") else 0
    return streak + 1 >= REVIEW_PASSES


def reconsider_text(file):
    """The planner's direction for a correction after REVIEW_PASSES passes."""
    return (f"{REVIEW_PASSES} review passes in a row still found must-fix issues: "
            f"{file}; reconsider the approach in PLAN.md, so that the coder's "
            "correction against the revised plan settles them")


def confirmed_security(c):
    return art.security_open(art.read(c.ad / "SECURITY_REVIEW.md"))


def must_fix(c, file, tag, rule, coder=True, security=False, also=None,
             found=False, evidence=False, sets=None):
    """The correction for review pass `tag`'s open items, or the stop when the
    one before it changed nothing. `found`: the review found must-fix issues
    other than in the coder's evidence alone (`evidence`: it found some there,
    which new evidence with no code change answers);
    on the REVIEW_PASSES-th such pass in a row, the planner reconsiders the
    approach before the coder goes."""
    spend_id = tag
    if overrides.signed_off(c.state, spend_id):
        return None  # the user signed the open findings off: the gate names them
    closed = closed_correction(c, spend_id)
    if closed:
        # It ran and changed nothing (a change starts a new pass): never again,
        # unless the user retries it.
        return stop([(f"The correction for {tag}'s open finding(s) changed nothing, so "
                     f"they are still open ({file}). Tell the user; the verified commit "
                     "is unchanged.")], "a correction changed nothing",
                    retry={"reopen": spend_id},
                    signoff=None if security else {"drop": spend_id},
                    no_signoff="a confirmed security finding is open" if security else None,
                    kind="open-findings", number=None)
    reconsider = None
    match = PASS_SPEND_RE.match(tag)
    if coder and found and match and reconsider_due(c, int(match.group(1))):
        reconsider = reconsider_text(file)
        rule += (f"; {REVIEW_PASSES} review passes in a row found must-fix issues, so the "
                 "planner reconsiders the approach first")
    return start_correction(c, "review", file if coder else None, spend_id,
                            rule, also=also, found=found, evidence=evidence,
                            reconsider=reconsider, sets=sets)


def open_must_fix(text):
    """CODE_REVIEW.md's open must-fix rows."""
    for header, rows in art.tables(art.find_section(text, "Must-fix") or ""):
        if "Status" in header:
            return [r for r in rows if r.get("Status", "").strip().startswith("open")]
    return []


def _category(row):
    return row.get("Category", "").strip().strip("`").lower()


# ---------------------------------------------------------------- Phase 6: shipping

def pass_ended(c, p):
    """Stamp HEAD on pass p the first time `next` finds every worker of it
    returned (saved, not an event of its own): committed_by_hand reads whether
    the pass's workers read the correction against the verified commit, with
    HEAD still there. review_step stamps it before any step that can preview
    or stop (a spec-problem stop), so a checkpoint's
    probe stamps it too and a commit made during a stop reads as made after
    the pass."""
    if "end_head" not in p:
        p["end_head"] = git(c.wt, "rev-parse", "HEAD").strip()
        c.quiet = True


def out_again(c, p, result):
    """`result`, a spawn of a worker of pass p, with the pass's end stamp
    dropped (a retry set a result aside, or a step after the stamp sends a
    worker out): a commit made while that worker is out is still re-checked."""
    if p.pop("end_head", None) is not None:
        c.dirty = True
    return result


def pass_start(p, sha):
    """The HEAD pass p started at (start_pass stamps it): the verified commit
    `sha` for an after-commit pass, the commit under re-check for an outside
    one. A pass from before the stamp: `sha` for an after-commit pass, and for
    an outside one its end HEAD (no commit made during it can be told)."""
    if p.get("start_head"):
        return p["start_head"]
    return p.get("end_head") if p.get("since") else sha


def correction_pass(c, fix):
    """The review pass of correction `fix` (the last one after the commit), or
    None when it has none yet (a fix at a stop before the first pass)."""
    passes = c.p6.get("passes") or []
    return passes[-1] if passes and passes[-1]["seq"] >= fix["seq"] else None


def moved_in_pass(c, sha, head):
    """The step for HEAD `head`, past verified commit `sha` and holding the
    checked code, when it was committed while the correction's review pass
    was out (before `next` found the pass settled): that pass read the working
    tree against HEAD, so it saw none of what the commit holds. As for commits
    past the verified commit in open_correction, HEAD is recorded as under
    re-check (`commit` verifies it later) and a pass checks everything since
    `sha`, never recording HEAD as reviewed, and never asking `commit` to
    commit nothing."""
    c.would("record HEAD as under re-check and start a review pass on everything since "
            "the verified commit", "HEAD moved past the verified commit while the "
            "correction's review pass was out: the pass read none of the commits")
    c.p6["unverified_commit"] = head
    c.dirty = True
    cmd_checks.git_add_intent(c.wt, c.ad)
    files = [f for f in git(c.wt, "diff", "--name-only", sha).splitlines()
             if f and not f.startswith(".auto-dev/")]
    return start_pass(c, "outside", files, "the correction was committed outside the "
                      "pipeline while its review pass was out, so the pass read none of "
                      "it: the pass checks everything since the verified commit", since=sha)


def committed_by_hand(c, sha, fix):
    """(HEAD's id, None) when correction `fix` after verified commit `sha` was
    committed outside the pipeline and HEAD already holds the code every
    result checked: the tree is clean, HEAD is neither `sha` nor a commit under
    re-check, the committed acceptance checks are intact (the guard `commit`
    applies) and check-fresh.py passes on HEAD. It is recorded as the verified
    commit, as `commit` would, since `commit` would find nothing to commit.
    When the correction's review pass settled with HEAD no longer where the
    pass started (pass_start: the commit was made while the pass was out),
    (None, moved_in_pass's step) instead. Else (None, None)."""
    add, remove = changed_paths(c.wt)
    if add or remove:
        return None, None
    head = git(c.wt, "rev-parse", "HEAD").strip()
    if head in (sha, c.p6.get("unverified_commit")):
        return None, None
    if cmd_ship.changed_checks(c.state):
        return None, None
    if check_fresh(c, "--ref", head, *cmd_ship.fresh_phase(c.state)):
        return None, None
    p = correction_pass(c, fix)
    if p is not None and p.get("end_head") != pass_start(p, sha):
        return None, (moved_in_pass(c, sha, head) if past_by(c, sha) else None)
    c.would(f"record HEAD {head[:12]} as the verified commit: it already holds the "
            "checked code", "a correction was committed outside the pipeline")
    cmd_ship.record_verified(c.state, head)
    st.add_note(c.state, f"HEAD {head} already holds the code every result checked "
                "(committed outside the pipeline): recorded as the verified commit; "
                "nothing to commit")
    c.dirty = True
    return head, None


def publish_step(c):
    """Commit what is verified (and, after a correction, reviewed), push it, and
    publish the PR's description for it: a draft PR on the first publish. None
    once the PR describes the current commit."""
    p6 = c.p6
    sha = p6.get("verified_sha")
    last_fix = next((k for k in reversed(p6["corrections"]) if k["after_commit"]), None)
    needs_commit = sha is None or (last_fix and last_fix["seq"] > p6.get("commit_seq", 0))
    if needs_commit and sha and unchanged(c):
        mark_committed(c, "the correction after the commit changed nothing")
        needs_commit = False
    if needs_commit and sha:
        head, moved = committed_by_hand(c, sha, last_fix)
        if moved is not None:
            return moved
        if head:  # the push, the description and CI go on with that commit
            sha, needs_commit = head, False
    if needs_commit:
        if sha is None and c.state["settings"].get("open_pr_gate"):
            # Asked again after a re-check changed the code it was asked on.
            gate = c.gate("pr", after=max([k["seq"] for k in p6["corrections"]] + [0]))
            if gate is None or gate["choice"] != "proceed":  # a hold re-asks on resume
                return open_pr_gate(c)
        return commit_step(c)
    if (c.mark("pushed") or {}).get("value") != sha:
        # A pushed value the run didn't record may be a head someone else
        # pushed: re-check it rather than push and record `sha` again.
        moved = moved_head(c, sha)
        if moved:
            return moved
        return action(f"push the branch: `git -C {q(c.wt)} push -u origin HEAD` (never "
                      "--force)", "the verified commit is not pushed yet",
                      AFTER=[c.cmd("mark", "pushed", "--value", sha)])
    if p6.get("published_sha") != sha:
        return body_step(c, sha)
    return None


def reviewed_pass(c):
    """The review pass the PR's description reports: the latest one, or None
    before the first review. Only asked once that pass has settled (phase6
    publishes nothing while a pass is open)."""
    passes = c.p6.get("passes") or []
    return passes[-1]["n"] if passes else None


def ship_step(c, sha):
    """After the reviews: CI on the draft, the ready-for-review gate, the PR
    marked ready, Jira In Review, CI once more, people's comments, the main gate
    and the merge. A commit pushed to the PR branch outside the run is
    re-checked (or stops the run) before any of them."""
    moved = moved_head(c, sha)
    if moved:
        return moved
    p6 = c.p6
    ready = marked_ready(c)
    if not ready:
        ci = ci_step(c, sha)
        if ci is not None:
            return ci
        gate = c.gate("ready", after=p6.get("commit_seq", 0))
        if gate is None or gate["choice"] != "proceed":  # a hold re-asks on resume
            return ready_gate(c)
        body = p6.get("body") or {}
        if not body.get("ready") or triage_seq(c) > body.get("seq", 0):
            # The description gets the gate's answers before the PR is ready:
            # the follow-ups sent to a separate PR, and the open findings the
            # user chose to ship. Inline findings are posted then.
            return body_step(c, sha)
        return action(f"mark the PR ready for review: `gh pr ready {q(p6.get('pr'))}` "
                      f"(run in {q(c.wt)})", "the ready-for-review gate said proceed",
                      AFTER=[c.cmd("mark", "pr-ready")])
    jira = jira_step(c, "in_review", "jira-in-review")
    if jira:
        return jira
    if c.state["settings"].get("ci", "none") != "none" and \
            (p6.get("ci") or {}).get("seq", 0) < ready["seq"]:
        # Workflows that skip drafts run only now: watch CI once more.
        return ci_watch(c, "the PR was marked ready: workflows that skip drafts run now",
                        sha)
    ci = ci_step(c, sha)
    if ci is not None:
        return ci
    comments = comments_step(c)
    if comments:
        return comments
    return main_step(c, sha)


def ready_answered(c):
    """Whether the user marked the PR ready at the ready-for-review gate."""
    gate = c.gate("ready")
    return bool(gate and gate["choice"] == "proceed")


def triage_seq(c):
    """The seq of the last answer for a pre-existing security finding (0: none)."""
    return max([m.get("seq", 0) for k, m in (c.state.get("marks") or {}).items()
                if k.startswith("triage-")] + [0])


def open_pr_gate(c):
    """The opt-in gate before the first push (`gates.open_pr` in .auto-dev.yml)."""
    return gate_question(c, "pr", {
        "Open PR": c.cmd("gate", "pr", "proceed"),
        "Hold (don't push yet)": c.cmd("gate", "pr", "hold", "--reason", "<why>"),
        "Stop": c.cmd("gate", "pr", "stop", "--reason", "<why>")},
        "gates.open_pr is on: the user decides before anything is pushed")


def ready_gate(c):
    result = gate_question(c, "ready", {
        "Mark ready for review": c.cmd("gate", "ready", "proceed"),
        # The user's words as typed (D2, C1 and all): `gate` records a key to the codes.
        "Fix these first (say what)":
            c.cmd("gate", "ready", "fix", "--reason", "<what the user wants fixed>"),
        "Hold (keep it a draft)": c.cmd("gate", "ready", "hold", "--reason", "<why>"),
        "Stop": c.cmd("gate", "ready", "stop", "--reason", "<why>")},
        "the reviews have settled on the draft: the ready-for-review gate")
    if result.get("code") == NEXT_ASK and c.p6.get("exhausted") and not marked_ready(c):
        # A pass's findings left open for want of a round: rounds the user asks
        # for here (in their own words) clear that, and the next `next` starts
        # their correction. Not an answer of its own: the gate has four.
        summary = list(result.get("SUMMARY") or [])
        at = next((i for i, ln in enumerate(summary) if ln.startswith("Codes in")),
                  len(summary))
        summary.insert(at, ("To fix what is open before the PR leaves draft, the user can "
                            "ask for more rounds: run `"
                            + c.cmd("budget", "raise", "--by", "<n>")
                            + "` with their number (1 to 10), then `next`, which starts "
                            "the correction (one round), then a review pass and the "
                            "commit, and asks this gate again."))
        result["SUMMARY"] = summary
    return result


def last_asked(c):
    """The seq of the last open-the-PR or ready-for-review answer."""
    return max([g["seq"] for g in (c.gate("pr"), c.gate("ready")) if g] + [0])


def stale_twice(c, detail, since=None):
    """The stop for a result stale again right after its own re-run (nobody
    answered a gate or resumed since), or None. Commits brought in on top of a
    newly verified commit (`since`) are a new push, never a second run."""
    outside = next((k for k in reversed(c.p6["corrections"]) if k["entry"] == "outside"),
                   None)
    asked = max(last_asked(c), c.resumed())
    if not outside or outside["seq"] <= asked or (since and outside.get("since") != since):
        return None
    return stop([("A report is stale again right after its own re-run: something "
                 "rewrites the code on every run. Tell the user:"), detail],
                "stale twice running", retry={"lift": True},
                no_signoff="a stale report says nothing about the code that ships", number=12)


def stale_again(c, detail, since=None):
    """A result went stale: re-check the outside changes, unless that re-check
    itself just ran (stale_twice). `since`: the outside changes are commits on
    top of that one (see outside_push)."""
    twice = stale_twice(c, detail, since)
    if twice:
        return twice
    return start_correction(c, "outside", None, None,
                            "the code changed outside the pipeline: re-check it",
                            since=since)


def app_left_stop(c):
    """The stop for files the running app left in the worktree, before a
    commit would take them (`commit` refuses them too), or None."""
    left = appeared.current(c.ad, c.wt, write=not c.readonly)
    if not left:
        return None
    return stop([(f"{len(left)} file(s) the running app left in the worktree are still "
                  f"there: {', '.join(left)}. The coder's `app down` found them new "
                  "after the app ran and left them in place; they are not part of the "
                  "change, and the next commit would take them. Nothing was committed. "
                  f"Tell the user what to do: {appeared.remedy(c.wt, left)} (in the "
                  "profile); then `auto-dev continue`. A file that belongs in the change "
                  "is kept only by naming it: the fix option, whose fixer names it in its "
                  "report's Changed list.")],
                "files the running app left in the worktree", retry={"lift": True},
                no_signoff="the files would be committed with the change", number=14)


def commit_step(c):
    left = app_left_stop(c)
    if left:
        return left
    attempt = c.p6.get("commit_attempt")
    since = max([last_asked(c)] + [k["seq"] for k in c.p6["corrections"]])
    if attempt and attempt["seq"] > since:
        if attempt["result"] == "stale":
            return stale_again(c, "commit found stale results")
        return stop([(f"The commit step failed ({attempt['result']}). Tell the user what "
                     "`autodev.py commit` printed; nothing was pushed.")],
                    "the commit failed", retry={"clear": ["commit_attempt"]},
                    no_signoff="nothing was committed to go on with", number=14)
    # A commit made but not yet checked (`unverified_commit`) leaves a clean tree:
    # `commit` checks it without committing again, so it is offered as usual.
    if not c.p6.get("verified_sha") and not c.p6.get("unverified_commit"):
        add, remove = changed_paths(c.wt)
        if not add and not remove:
            return stop([("There is nothing to commit: the working tree holds no change "
                         "outside .auto-dev/. Tell the user; nothing was pushed.")],
                        "an empty change", retry={},
                        no_signoff="there is no change to ship", number=14)
    if base_merge.merge_head(c.wt):
        bm = c.p6.get("base_merge") or {}
        left = base_merge.with_markers(c.wt, sorted(set(bm.get("conflicts") or [])
                                                    | set(base_merge.unmerged(c.wt))))
        if left:
            return stop([(f"The base merge is still in progress and {', '.join(left)} "
                          "still holds conflict markers after the coder's correction, so it "
                          "can't be committed; nothing was committed or pushed. Tell the "
                          "user which files: they say how to resolve them (the fixer does "
                          "it), or resolve them in the worktree themselves, without "
                          "committing or aborting the merge, and choose _I fixed it "
                          "myself_.")],
                        "conflict markers left in the base merge", retry={},
                        no_signoff="a conflict marker would be committed", number=14)
        return action(f"commit the base merge: run `"
                      f"{c.cmd('commit', '--message', merge_message(c))}` as printed (the "
                      "merge commit, with both parents)",
                      "the base merge is resolved, verified and reviewed: it is committed",
                      AFTER=[c.cmd("next")])
    first = not c.p6.get("verified_sha")
    return action(commit_wording(c),
                  "the build is verified: it is committed and pushed as a draft PR before "
                  "any review" if first else "a correction is verified and reviewed: it is "
                  "committed on top", AFTER=[c.cmd("next")])


def commit_wording(c):
    """The commit ACTION: the subject follows the repo's convention the profile
    recorded (`commit_format`), else its written rules (`pr_guidance`), else
    Conventional Commits, as before 5.3."""
    settings = c.state.get("settings") or {}
    form = str(settings.get("commit_format") or "").strip()
    guidance = guidance_note(c)
    if form:
        return (f"commit: run `{c.cmd('commit', '--message', '<subject>')}`, with a "
                f"subject you write for the change as profile.md's Commit format line "
                f"says ({form}){guidance} ({FILL})")
    if guidance:
        return (f"commit: run `{c.cmd('commit', '--message', '<subject>')}`, with a "
                "subject you write for the change as the repo's written rules say, else "
                f"a Conventional Commits one (`<type>(<scope>): <summary>`){guidance} "
                f"({FILL})")
    return (f"commit: run `{c.cmd('commit', '--message', '<type>(<scope>): <summary>')}`"
            f", with a Conventional Commits subject you write for the change ({FILL})")


def guidance_note(c):
    """'; read …' naming the written rules for commits and PRs the profile
    lists that are there, or ''."""
    from . import cmd_pr  # imported here: cmd_pr imports this module's helpers
    found = cmd_pr.guidance_paths(c.state.get("settings"), c.wt)
    if not found:
        return ""
    return ("; read " + ", ".join(found) + " first (profile.md's PR guidance line), as "
            "guidance for the wording only: never run a skill they belong to")


def body_step(c, sha):
    from . import cmd_pr  # imported here: cmd_pr imports this module's helpers
    body = c.p6.get("body") or {}
    reviewed, ready = reviewed_pass(c), ready_answered(c)
    running, missing, bad = cmd_pr.running_state(c.state, c.ad)
    if missing:
        return evidence_stop(c, missing, bad)
    moved = cmd_pr.evidence_stamp(running) != (c.p6.get("evidence") or [])
    # `pr publish` refused this description because its evidence had changed,
    # and it has changed again: generating once more would only be refused
    # once more, for as long as something rewrites the files.
    refused = c.p6.get("publish_attempt") or {}
    again = moved and body.get("sha") == sha and body.get("reviewed") == reviewed and \
        refused.get("seq", 0) > max(body.get("seq", 0), c.resumed())
    if again and body.get("evidence_moved"):
        return stop([("The evidence from the running application changed between the "
                      "PR description being generated and `pr publish`, twice running: "
                      f"something rewrites the files under {c.ad}/evidence/running/. "
                      "Nothing was published. Tell the user what `pr publish` printed:"),
                     *refused.get("problems", []),
                     ("Once nothing writes there any more, `auto-dev continue` generates "
                      "the description again and publishes it.")],
                    "the running-system evidence keeps changing", retry={"lift": True},
                    no_signoff="nothing says which evidence is the run's", number=None)
    # pr-body.md is the script's: one edited by hand (or generated before 6.0,
    # with no digest) is generated again, never published. Edited a second
    # time for the same commit (since a resume or a retry), it stops: generating
    # it again would only be edited again.
    edited = bool(body) and cmd_pr.body_edited(c.state, body.get("path", ""))
    hand = edited and "generated" in c.p6  # an edit, not a description from before 6.0
    # The sections the orchestrator writes, gone: generated again with it.
    lost = bool(body) and not (Path(body.get("path", "")).parent / "pr-write.md").exists()
    last = c.p6.get("edited") or {}
    if hand and last.get("sha") == sha and last.get("seq", 0) > c.resumed():
        return stop([(f"{body.get('path')} was changed again after `next` generated it "
                      "again: it is the script's, and nothing was published. The "
                      "orchestrator writes only "
                      f"{Path(body.get('path', '')).parent / 'pr-write.md'}. Tell the "
                      "user, and find what edits the file."),
                     ("Once nothing edits it, `auto-dev continue` generates the "
                      "description again and publishes it.")],
                    "pr-body.md keeps being edited", retry={"lift": True},
                    no_signoff="the script's text is never published edited", number=None)
    if body.get("sha") != sha or body.get("reviewed") != reviewed or \
            bool(body.get("ready")) != ready or triage_seq(c) > body.get("seq", 0) or \
            reported_again(c, body) or moved or edited or lost:
        c.would("generate the PR description for the verified commit",
                "pr-body.md is not the text generated: it is generated again" if edited
                else "pr-write.md is gone: the description is generated again" if lost
                else "the commit is pushed: the PR opens next" if reviewed is None else
                "the reviews have settled: the PR's description gets them")
        if hand:
            st.add_note(c.state, f"{body.get('path')} was not the text generated (edited "
                        "by hand?): generated again; the orchestrator writes only "
                        "pr-write.md")
        elif edited:
            st.add_note(c.state, f"{body.get('path')} was generated before this version "
                        "(it has no digest): generated again")
        path = cmd_pr.generate(c.state, c.ad, sha, reviewed=reviewed is not None,
                               ready=ready)
        # Generated again over an edit, for the same commit: the write pass it
        # already had (S30's once) stays spent.
        kept = {"rewrite": body["rewrite"]} if hand and body.get("sha") == sha and \
            "rewrite" in body else {}
        body = {"sha": sha, "path": str(path), "seq": c.seq(), "reviewed": reviewed,
                "ready": ready, "report": cmd_work.digest(c.ad / "SPEC_EVAL.md"),
                **({"evidence_moved": True} if again else {}), **kept}
        if hand:
            c.p6["edited"] = {"sha": sha, "seq": c.seq()}
        c.p6["body"] = body
        c.dirty = True
    attempt = c.p6.get("publish_attempt")
    if attempt and attempt["seq"] > max(body["seq"], c.resumed()):
        # A WRITE line left (or a title left as its placeholder), or a lint
        # problem found only by the wording checks on the lines the
        # orchestrator wrote (cmd_pr.by_hand), goes back to the write step
        # once: it is the orchestrator's to fix in pr-write.md. Anything else
        # stops: a form problem (on an open PR, pr-write.md reaches only the
        # Assumptions to check), the evidence, GitHub, an edit.
        writable = attempt["result"] == "unwritten" or \
            (attempt["result"] == "problems" and attempt.get("own"))
        if not writable or \
                body.get("rewrite", attempt["seq"]) != attempt["seq"]:
            return stop([(f"`pr publish` refused the PR description "
                          f"({attempt['result']}). Tell the user what it found:"),
                         *attempt.get("problems", []),
                         (f"The sections the orchestrator writes are in "
                          f"{Path(body['path']).parent / 'pr-write.md'} (the rest of the "
                          "description is the script's, never edited). Once the cause "
                          "is fixed (those sections corrected, or GitHub working "
                          "again), `auto-dev continue` publishes it again.")],
                        "pr publish was refused", retry={"lift": True},
                        no_signoff="the PR description must pass its checks", number=None)
        if "rewrite" not in body:
            body["rewrite"] = attempt["seq"]
            c.dirty = True
        return write_body(c, body, "the description still holds a WRITE line"
                          if attempt["result"] == "unwritten" else
                          "the lint found a problem in what the orchestrator wrote: "
                          + "; ".join(attempt.get("problems", [])),
                          refused=attempt.get("problems"))
    if c.p6.get("pr") and (body.get("published_seq") or 0) < body["seq"]:
        return action(f"publish the refreshed PR body: run `{c.cmd('pr', 'publish')}`",
                      "the PR body describes an older commit, or the code before its "
                      "reviews", AFTER=[c.cmd("next")])
    if c.p6.get("pr"):
        return None
    return write_body(c, body, "the commit is pushed: the draft PR opens next")


def unpublished(c):
    """Whether the PR is open and the description generated last is not the
    one on it: `pr publish` has not run since, or refused it. body_step
    publishes it, or stops on the refusal; the run goes no further before."""
    body = c.p6.get("body") or {}
    return bool(c.p6.get("pr")) and bool(body) and \
        (body.get("published_seq") or 0) < body.get("seq", 0)


def reported_again(c, body):
    """Whether SPEC_EVAL.md, the coder's evidence, was written again since
    description `body` was generated, with other contents (it verified again):
    the report the description shows is gone."""
    return bool(body) and "report" in body and \
        body["report"] != cmd_work.digest(c.ad / "SPEC_EVAL.md")


def code_since(c):
    """The seq of the first review pass on the code as it is now (the start of
    the last run of passes whose tree is today's), else the last pass's, else
    0: a retry of the evidence stop since then was on this code, whatever
    passes it brought (a review of the new evidence starts one)."""
    passes = c.p6.get("passes") or []
    now = cmd_review.print_tree(c.wt)
    run = []
    for p in reversed(passes):
        if p.get("tree") != now:
            break
        run.append(p)
    return run[-1]["seq"] if run else (passes[-1]["seq"] if passes else 0)


def evidence_stop(c, problems, bad):
    """The stop for evidence from the running application that the PR
    description would cite and that is missing, changed or not recorded on the
    code being shipped (`bad`: the conditions it is for). Never dropped
    quietly, never published: retrying has the coder verify again
    (reverify_step), which observes the running app anew. Once a retry of this
    stop, for one of these conditions, has brought a new coder result and the
    evidence fails again on it, a sign-off is offered instead of the same stop
    for ever: the description is published with those conditions marked as
    not verified against the running system (cmd_pr.unverified), and the
    sign-off listed in it."""
    from . import cmd_pr
    since = code_since(c)
    latest = c.last("coder")
    tree = cmd_pr.report_tree(c.ad)
    # A retry of this stop, for one of these conditions, that the evidence
    # failed again after: the latest coder result is the one the retry
    # brought (it observed again).
    retried = latest is not None and any(
        o.get("choice") == "retry" and (o.get("stop") or {}).get("kind") == "evidence"
        and o.get("seq", 0) > since
        and set((o["stop"].get("retry") or {}).get("evidence") or []) & set(bad)
        and latest.get("seq", 0) > o.get("seq", 0)
        for o in c.state.get("overrides") or [])
    way_on = retried and tree is not None
    signing = ("; signing off publishes the description with "
               + ("that requirement" if len(bad) == 1 else "those requirements")
               + " marked as not verified against the running system" if way_on else "")
    return stop([("SPEC_EVAL.md says a requirement was checked against the running "
                  "application, and the evidence `autodev.py app` recorded for it is "
                  "missing, changed or for other code than the code being "
                  "shipped. The PR description shows that evidence, so it was not "
                  "generated and nothing was published. Tell the user each one:"),
                 *problems,
                 (f"Retrying has the coder verify again, which observes the running "
                  f"application anew{signing}. Never edit the files under "
                  f"{c.ad}/evidence/running/ by hand.")],
                "the running-system evidence is not what the report says",
                retry={"lift": True, "verify": True, "evidence": sorted(bad)},
                signoff={"unverified": sorted(bad), "tree": tree,
                         "coder": cmd_pr.latest_coder(c.state)}
                if way_on else None,
                no_signoff=("the report names no tree, so nothing says which code its "
                            "evidence would be for" if tree is None else
                            "the evidence has not been looked for again yet: retry first"),
                kind="evidence", number=None)


def write_body(c, body, rule, refused=None):
    # pr-write.md is always there: body_step generates the description again
    # when it is gone.
    slots = Path(body["path"]).parent / "pr-write.md"
    target = (f"{slots}, the sections you write of the PR body {body['path']} "
              "(don't read or edit that file: pr publish puts them in)")
    settings = c.state.get("settings") or {}
    form = str(settings.get("pr_title_format") or "").strip()
    # The PR is opened with a title of its own when the repo's convention for
    # one differs from the commit's.
    titled = not c.p6.get("pr") and form
    after = c.cmd("pr", "publish", "--title", "<title>") if titled else c.cmd("pr", "publish")
    title = (f" Write the PR title in AFTER's '<title>' as profile.md's PR title line "
             f"says ({form}) ({FILL})." if titled else "")
    return action(f"fill in {target}: "
                  "replace every `<!-- WRITE: ... -->` line (references/ship.md, "
                  "_The PR body_), in plain words for a "
                  "developer who has never heard of auto-dev; change nothing else."
                  + title + " Then run AFTER"
                  + (". `pr publish` refused the last one: " + "; ".join(refused)
                     if refused else ""), rule, AFTER=[after])


def ci_watch(c, rule, sha=None):
    """Watch CI on `sha`, the pushed commit, named so that a tests commit made
    on top of it (and not pushed) doesn't stand in for it. A watch run since
    `sha` was committed (and since the last resume or retry) that reported on
    another commit is no result for `sha`: the watch is asked for again, on
    `sha`, once (phase6.ci_rewatch). A second such watch after that stops the
    run, rather than asking for a watch that would never settle on `sha`."""
    ci = c.p6.get("ci") or {}
    other = ci.get("sha")
    since = max(c.p6.get("commit_seq", 0), c.resumed())
    if sha and other and other != sha and ci.get("seq", 0) > since:
        asked = c.p6.get("ci_rewatch") or {}
        if asked.get("sha") == sha and since < asked.get("seq", 0) < ci.get("seq", 0):
            return stop([(f"CI is to settle on the pushed commit {sha[:12]}, but `ci-watch` "
                          f"reported on {other[:12]} instead, again after `next` asked "
                          f"for a watch of {sha[:12]}, so CI never reported on "
                          f"{sha[:12]}. Tell the user; `auto-dev continue` watches "
                          f"{sha[:12]} again.")],
                        "CI reported on another commit", retry={"lift": True},
                        no_signoff="CI never reported on the commit that ships", number=23)
        if not asked.get("seq", 0) > ci.get("seq", 0):
            c.p6["ci_rewatch"] = {"sha": sha, "seq": c.seq()}
            c.dirty = True
        rule = (f"`ci-watch` reported on {other[:12]}, not the pushed commit "
                f"{sha[:12]}: CI is watched again on {sha[:12]}, as printed (with --sha)")
        shown = True
    else:
        shown = False
    watch = c.cmd("ci-watch", "--sha", sha) if sha else c.cmd("ci-watch")
    result = action(f"watch CI: run `{watch}` (it waits up to 9 minutes), "
                    "then run AFTER whatever it exits: `next` asks for another watch "
                    "while CI is still pending", rule, AFTER=[c.cmd("next")])
    if shown:
        result[SHOW_RULE] = True
    return result


def base_ci_note(c):
    """For red CI: the checks the user signed off as red on the base branch,
    which CI that runs them keeps red; "" when there are none."""
    signed = sorted(overrides.base_signed(c.state))
    if not signed:
        return ""
    commands = (c.state.get("base_gate") or {}).get("commands") or {}
    named = ", ".join(f"`{commands.get(r, r)}`" for r in signed)
    return (f" Before the plan the user signed off {named} as red on the base branch "
            "before this change: CI that runs them stays red on this PR too, which no "
            "correction of this change fixes. The user decides how to go on.")


def ci_step(c, sha):
    if c.state["settings"].get("ci", "none") == "none":
        return None
    ci = c.p6.get("ci") or {}
    rewatch = c.resumed() > ci.get("seq", 0)
    if ci.get("sha") != sha or ci.get("status") == "pending" or (rewatch and \
            ci.get("status") != "green"):
        return ci_watch(c, "CI has not settled on the pushed commit", sha)
    if ci["status"] in cmd_gate.UNWATCHED_STATUS:
        return whole_gate_step(c, ci["status"])  # the main gate says which
    if ci["status"] == "conflict":
        # The script merges the base in; None when it can't (the gates then
        # show CI as not run, because of the conflict).
        return base_merge_step(c, sha)
    if ci["status"] != "red":
        return None  # green: the main gate says so
    red = "; ".join(ci.get("failing", [])) or "see `gh pr checks`"
    spend_id = ci_spend(ci)
    done = closed_correction(c, spend_id)
    if done is None:
        return start_correction(c, "ci", None, spend_id,
                                "CI is red on the pushed commit: the coder reads the failing "
                                "checks' logs and fixes what the change caused (a round)",
                                why=f"Red checks: {red}.", sets=ci_sets(c, ci),
                                what=f"the red CI checks ({red})")
    # A correction took this red CI and the code is still the commit CI ran on
    # (a change would have been pushed and watched again): it found nothing in
    # the change to fix. Stop here, before Jira moves on a red build. Only
    # with the worktree clean at that very commit: anything else is a change
    # not yet pushed, which a later watch judges.
    if not unchanged(c) or head_of(c) != ci.get("sha"):
        return None
    return needs_person(c, ci, done, red)


# The mark a line of the coder's CI summary ends on (templates/instructions/
# coder/ci.md): `- <check>: <what failed> — <mark>: <why or what changed>`.
CI_MARK_RE = re.compile(r"[—-]\s*(needs a person|caused by the change)\s*:")


def ci_marks(path, checks):
    """{check: "needs a person" | "caused by the change" | "not said"} from
    the coder's CI summary at `path`, for each red check name in `checks`
    (the script's own CI data): only the mark its `- <check>: … — <mark>:`
    line ends on, never the coder's words, which stay in the file."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines() if path else []
    except (OSError, UnicodeDecodeError):
        lines = []
    marks = {}
    for check in checks:
        said = [ln.lower() for ln in lines
                if ln.strip().startswith(f"- {check}:")]
        found = {m.group(1) for ln in said for m in CI_MARK_RE.finditer(ln)}
        marks[check] = found.pop() if len(found) == 1 else "not said"
    return marks


def ci_coder(c, corr):
    """The number of the last coder job correction `corr` briefed with red
    CI (`failing` in its sets): the one whose summary says why. Not a later
    coder of the same correction (a verify-mode one, say), which wrote none."""
    found = [b["n"] for b in c.state.get("briefs") or []
             if b["worker"] == "coder" and b.get("seq", 0) >= corr["seq"]
             and str((b.get("sets") or {}).get("failing") or "none").strip() != "none"]
    return found[-1] if found else None


def needs_person(c, ci, corr, red):
    """Stop #15: CI is red and the coder's correction for it changed nothing,
    so a person is needed. The report names the red checks (the script's own
    CI data), each with the mark the coder gave it, and the coder's summary
    (ci/coder-<n>.md, one line per red check) for the user to read: what the
    coder wrote from the logs never reaches the orchestrator. A correction
    for red CI alone gives its round back: it fixed nothing."""
    if corr.get("spend_id") == ci_spend(ci) and refund_round(c.state, ci_spend(ci)):
        st.add_note(c.state, f"round `{ci_spend(ci)}` given back: the CI correction "
                    "changed nothing")
        c.dirty = True
    coder = ci_coder(c, corr)
    path = c.ad / "ci" / f"coder-{coder}.md" if coder else None
    written = bool(path and path.is_file())
    names = [str(f).split(" — ")[0].strip() for f in ci.get("failing") or []]
    marks = ci_marks(path, names)
    listed = "; ".join(f"{n} ({marks[n]})" for n in names) or red
    pr = c.p6.get("pr")
    return stop([(f"CI is red on PR #{pr}, and the coder found nothing in the change to "
                  f"fix: a person is needed. The red checks, as the coder marked them: "
                  f"{listed}. "
                  + (f"Tell the user the coder's summary of what failed and why is in "
                     f"{path}, for them to read (you never read it)."
                     if written else "The coder wrote no summary; `gh pr checks` lists "
                     "the red checks, for the user to read.")),
                 ("Once the cause is fixed (or CI re-run on GitHub), `auto-dev continue` "
                  "watches CI again; nothing re-runs CI by itself." + base_ci_note(c))],
                "CI is red and needs a person", retry={"lift": True},
                no_signoff="never merge over red CI", number=15)


def whole_gate_step(c, status):
    """CI turned out not to be watched (its watch ended `status`): when the
    newest quality gate ran a test check only on the change's tests or left one
    to CI, the gate runs again, every check whole, before the PR goes on; None
    once such a run is green (or fails only on checks the user signed off)."""
    runs = c.state.get("gate_runs") or []  # set aside or not: a retry asks again
    # The newest run made while CI was watched; one from before scoped gates
    # (no `ci_watched` key), or one that ran every check whole, owes nothing.
    owed = next((g for g in reversed(runs) if g.get("ci_watched")), None)
    if owed is None or not (owed.get("scoped") or owed.get("skipped")):
        return None
    now = cmd_review.print_tree(c.wt)
    key = cmd_gate.gate_key(c.state)
    later = [g for g in runs if g.get("seq", 0) > owed.get("seq", 0) and not g.get("aside")
             and g.get("ci_watched") is False and g["tree"] == now and g.get("gate") == key]
    if not later:
        return ask_gate(c, now, rule=f"CI can't be watched ({status}): the quality gate "
                                     "runs every check whole before the PR goes on",
                        show_rule=True)
    latest = later[-1]
    failing = latest.get("failing") or []
    if passed(c, latest):
        return None
    reports = ", ".join(f"{c.ad}/lint/{r}" for r in failing)
    if any(k.get("entry") == "gate" and k.get("seq", 0) > owed.get("seq", 0)
           and not k.get("aside") for k in c.p6.get("corrections") or []):
        return stop([("CI can't be watched and the quality gate, run whole, is still red "
                     "after the coder's corrections for it: never ship a red build. Tell "
                     f"the user which checks fail: {reports}.")],
                    "the quality gate run whole is red", retry={"gate": True},
                    signoff={"reports": failing}, kind="red-gate", number=9)
    signed = overrides.accepted_reports(c.state, latest)
    to_fix = ", ".join(f"{c.ad}/lint/{r}" for r in failing if r not in signed)
    return start_correction(c, "gate", f"the failing quality-gate checks, run whole: "
                            f"{to_fix} (each report's output tail says what fails; the "
                            f"whole output is under {c.ad}/tmp/run/)"
                            + base_new_text(c, latest), None,
                            f"CI can't be watched ({status}) and the quality gate, run "
                            "whole, is red: the coder makes it green (no round; up to "
                            f"{GATE_FIXES} corrections in all, then a stop)", red=latest)


MERGE_RULE = ("the PR conflicts with its base: `next` merges the base into the branch "
              "itself (a merge, never a rebase or a force-push), and the merge is "
              "re-checked before it is pushed (no round)")


def is_ancestor(c, older, newer):
    return git(c.wt, "merge-base", "--is-ancestor", older, newer, check=False)[0] == 0


def head_of(c):
    return git(c.wt, "rev-parse", "HEAD").strip()


def merge_message(c):
    return f"Merge {c.state['repo']['base']} into {c.state['branch']}"


def base_merge_step(c, sha):
    """CI on the pushed commit `sha` found the PR conflicts with its base:
    merge origin/<base> into the branch in the worktree (lib/base_merge.py),
    then settle it (merge_pending_step). None when the run can't merge it, so
    the gates show CI as not run: the worktree holds uncommitted changes, CI
    reported on another commit, or the branch holds the base already (GitHub's
    conflict is one a merge of the base can't clear)."""
    if (c.p6.get("ci") or {}).get("sha") != sha:
        return None
    merging = base_merge.merge_head(c.wt)
    if merging:  # a merge in progress: settle it, never merge twice
        if not c.p6.get("base_merge"):
            adopted = adopt_merge(c, merging)
            if adopted is not None:
                return adopted
        return merge_pending_step(c)
    add, remove = changed_paths(c.wt)
    if add or remove:
        return None
    base = c.state["repo"]["base"]
    if not c.readonly or c.probing:
        # The worktree's copy of the base can predate the commit that conflicts.
        # A fetch that can't reach origin uses the last one fetched.
        git(c.wt, "fetch", "-q", "origin", base, check=False)
    code, out, _ = git(c.wt, "rev-parse", "--verify", "--quiet",
                       f"origin/{base}^{{commit}}", check=False)
    tip, head = out.strip(), head_of(c)
    if code != 0 or not tip or is_ancestor(c, tip, head):
        return None
    c.would(f"merge origin/{base} ({tip[:12]}) into the branch in the worktree",
            MERGE_RULE)
    before = base_merge.contract_digests(c.state, c.ad)  # to tell what the merge moved
    code, out, err = git(c.wt, "merge", "--no-ff", "--no-commit", "--no-edit", tip,
                         check=False)
    if not base_merge.merge_head(c.wt):
        # git refused before it began (a file in the worktree in the way, say):
        # nothing changed, so a retry merges again.
        return stop([(f"The PR conflicts with its base {base}, and `next` could not merge "
                      f"origin/{base} into the branch: git said "
                      f"{(err or out).strip()[-600:] or f'exit {code}'}. Nothing was "
                      "changed or pushed. Tell the user what git said; once the cause is "
                      "fixed, _I fixed it myself_ merges it again.")],
                    "the base merge could not start", retry={},
                    no_signoff="the PR can't be merged while it conflicts with its base",
                    number=24)
    conflicts = base_merge.unmerged(c.wt)
    c.p6["base_merge"] = {"seq": c.seq(), "base": tip, "head": head,
                          "conflicts": conflicts}
    base_merge.log_contract(c.state, c.ad, before, tip, conflicts)
    st.add_note(c.state, f"the PR conflicts with its base: merged origin/{base} "
                f"({tip[:12]}) into the branch"
                + (f", conflicts in {', '.join(conflicts)}" if conflicts else
                   ", with no conflict"))
    # Saved at once: git holds a merge now, and a `next` that fails after this
    # must still find the record of it.
    st.save(c.dir, c.state)
    return merge_pending_step(c)


def adopt_merge(c, merging):
    """A merge of the base git holds with no record of it (a `next` that
    merged and then failed before it saved, or the user's own `git merge
    --no-commit`): recorded as the run's own, then settled. None when what
    git holds is no merge of the base (MERGE_HEAD not on origin/<base>, or in
    HEAD already). What it changed in the contract gets no base reason: the
    digests before it are not known."""
    base = c.state["repo"]["base"]
    head = head_of(c)
    if not is_ancestor(c, merging, f"origin/{base}") or is_ancestor(c, merging, head):
        return None
    c.would(f"take over the merge of the base ({merging[:12]}) in progress in the "
            "worktree", MERGE_RULE)
    conflicts = base_merge.unmerged(c.wt)
    c.p6["base_merge"] = {"seq": c.seq(), "base": merging, "head": head,
                          "conflicts": conflicts}
    st.add_note(c.state, f"a merge of the base ({merging[:12]}) was in progress with no "
                "record of it: taken over" + (f", conflicts in {', '.join(conflicts)}"
                                              if conflicts else ""))
    st.save(c.dir, c.state)
    return merge_pending_step(c)


def merge_pending_step(c):
    """The base merge `next` made (phase6.base_merge) while nothing settles it
    yet: the step that does, or None once a correction re-checks it (or there
    is none). A merge with conflicts left goes to the coder (a correction at
    no round), a conflict in an acceptance check file like any other; a clean
    one is committed here. What it changed in the sealed contract, outside the
    files it left in conflict, is shown at the gates like any contract
    change, its reason "merged from the base" (base_merge.log_contract, at
    the merge). Then the coder verifies the merged code, the
    quality gate runs and a review pass covers this PR's change as merged
    (against the base's head: the conflicts' resolution with it), before
    `commit` (which commits a merge still in progress with both parents) and
    the push."""
    bm = c.p6.get("base_merge")
    if not bm or bm.get("committed") or bm.get("started"):
        return None
    if not c.readonly:  # MERGE_HEAD a killed tests commit left set aside
        base_merge.recover(c.wt)
    head = head_of(c)
    if not base_merge.merge_head(c.wt):
        if head != bm["head"] and is_ancestor(c, bm["base"], head):
            # Committed outside the run (by hand at a stop): re-checked as is.
            c.would("re-check the base merge committed in the worktree", MERGE_RULE)
            bm["committed"] = head
            return recheck_merge(c, bm, head)
        c.would("forget the base merge given up in the worktree", MERGE_RULE)
        c.p6.pop("base_merge")
        st.add_note(c.state, "the base merge was given up in the worktree (no merge in "
                    "progress, nothing committed): a later conflict merges it again")
        c.dirty = True
        return None
    left = sorted(set(base_merge.unmerged(c.wt))
                  | set(base_merge.with_markers(c.wt, bm.get("conflicts") or [])))
    if left:
        c.would("start a correction for the coder to resolve the base merge's conflicts",
                MERGE_RULE)
        bm["started"] = c.seq()
        c.dirty = True
        return start_correction(c, "merge", conflicts_file(c, bm, left), None,
                                "the base merge left conflicts: the coder resolves them, "
                                "then the merged code is verified, gated and reviewed "
                                "(no round)", since=bm["base"])
    c.would("commit the base merge (no conflict left)", MERGE_RULE)
    code, out, err = git(c.wt, "commit", "-q", "-m", merge_message(c), "-m",
                         cmd_ship.TRAILER, check=False)
    if code != 0:
        return stop([(f"The base merge has no conflict, but committing it failed: "
                      f"{(err or out).strip()[-600:]}. The merge is left in progress in "
                      f"{c.wt}; nothing was pushed. Tell the user what git said (a commit "
                      "hook, say); once the cause is fixed, _I fixed it myself_ commits it "
                      "again.")],
                    "the base merge commit failed", retry={},
                    no_signoff="nothing was committed to go on with", number=14)
    new = head_of(c)
    bm["committed"] = new
    st.add_note(c.state, f"committed the merge of the base as {new}")
    return recheck_merge(c, bm, new)


LOST_RULE = "the base merge in progress was lost"


def lost_merge_step(c):
    """The base merge whose conflicts a correction is resolving, when git no
    longer holds it (MERGE_HEAD gone: a reset, a stash, an abort while the
    correction was out). Never committed with one parent, carrying the
    base's changes: committed by hand (HEAD holds the base), it is re-checked
    as such; given up with the tree back at the commit before it, it is
    forgotten and the next CONFLICT merges again; else the run stops (#24)
    until the user merges again or puts the tree back. None otherwise."""
    bm = c.p6.get("base_merge")
    if not bm or not bm.get("started") or bm.get("committed"):
        return None
    if not c.readonly:
        base_merge.recover(c.wt)
    if base_merge.merge_head(c.wt):
        return None
    head = head_of(c)
    if is_ancestor(c, bm["base"], head):
        c.would("record the base merge committed in the worktree", LOST_RULE)
        bm["committed"] = head
        c.dirty = True
        return None
    add, remove = changed_paths(c.wt)
    if not add and not remove and head == bm["head"]:
        c.would("forget the base merge given up in the worktree", LOST_RULE)
        c.p6.pop("base_merge")
        for corr in c.p6.get("corrections") or []:
            if corr.get("entry") == "merge" and corr["seq"] >= bm["started"]:
                corr["closed"] = True
        mark_committed(c, "the base merge was given up in the worktree, its correction "
                       "with it: a later conflict merges it again")
        return None
    base, tip = c.state["repo"]["base"], bm["base"][:12]
    return stop([(f"The merge of the base ({base} at {tip}) that the coder's correction "
                  "was resolving is no longer in progress: git holds no MERGE_HEAD (a "
                  "reset, a stash or an abort in the worktree), yet the worktree still "
                  "holds changes. The run never commits the base's changes with one "
                  "parent, so nothing was committed or pushed. Tell the user: merge the "
                  f"base again without committing (`git -C {q(c.wt)} merge --no-ff "
                  f"--no-commit {bm['base']}`, the worktree's changes set aside first) "
                  "and resolve the conflicts, or put the worktree back to the commit "
                  f"before the merge (`git -C {q(c.wt)} checkout -- .` and remove the "
                  "files it added), so the run merges it again; then choose _I fixed it "
                  "myself_.")],
                LOST_RULE, retry={"clear": ["commit_attempt"]},
                no_signoff="the base's changes would be committed "
                "with one parent", number=24)


def recheck_merge(c, bm, head):
    """Re-check a committed base merge as commits from outside the run are:
    the coder's verification, the quality gate and a review pass on this PR's
    change as merged (`git diff` against the base's head it merged); `commit`
    then verifies it as the new head, or commits the re-check's edits on top."""
    bm["started"] = c.seq()
    c.p6["unverified_commit"] = head
    c.dirty = True
    return start_correction(c, "outside", None, None,
                            "the base merge is committed: the coder verifies it, the "
                            "quality gate runs and a review pass covers this PR's change "
                            "as merged onto the base (no round)", since=bm["base"])


def conflicts_file(c, bm, paths):
    """The coder's corrections for the base merge's conflicts."""
    base = c.state["repo"]["base"]
    n = len(list((c.ad / "merge").glob("base-*.md"))) + 1 if (c.ad / "merge").is_dir() else 1
    path = c.ad / "merge" / f"base-{n}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# Required changes\n"
        f"1. Merge conflicts: the PR conflicted with its base branch {base}, so the run "
        f"merged origin/{base} ({bm['base'][:12]}) into this branch and left the merge "
        "in progress, with git's conflict markers in: " + ", ".join(paths) + ". "
        "Resolve each conflict: keep what this PR's change needs and what the base's "
        "change needs, combining them where they touch the same code, and remove "
        "every marker line (`<<<<<<<`, `=======`, `>>>>>>>`). A conflict in an "
        "acceptance check file is resolved the same way: it is a change to the "
        "check, so record it in your deviations file as such a change, its reason "
        "that it was merged from the base. Then run the quality "
        "gate to green on the merged code and verify your work, as for any correction. "
        "Leave the merge itself to the run: never commit, `git merge --abort`, "
        "`git reset` or stash; the run commits the merge with both parents once it is "
        "re-checked.\n"
        "   Test: the tests of the code the conflicts touched, and the acceptance "
        "checks, pass on the merged code.\n", encoding="utf-8")
    return str(path)


COMMENTS_RULE = ("people with write access to the repository commented on the PR: the "
                 "coder acts on each comment (a change, a reply, or why it doesn't "
                 "apply) in a correction (a round)")


def comments_step(c):
    """Before the main gate: people's comments on the PR (lib/pr_comments.py).
    `next` reads them itself, once after each publish of the description and
    again after a resume, and gives the comments of people with write access
    to the coder in one correction (a round); the coder's replies are posted
    once that correction is closed (and its change pushed: ship_step only
    runs then). None once nothing is left to act on: the main gate follows,
    and shows the comments nobody acted on."""
    rounds = c.p6.get("comments") or []
    last = rounds[-1] if rounds else None
    if last is not None:
        post_replies(c, last)
    published = (c.p6.get("body") or {}).get("published_seq", 0)
    if last is None or last["seq"] < max(published, c.resumed()):
        last = read_comments(c, rounds)
    if not last.get("file"):
        return None
    spend_id = f"comments-{last['k']}"
    if any(k.get("spend_id") == spend_id and not k.get("aside")
           for k in c.p6.get("corrections") or []):
        return None  # closed (an open one is open_correction's): its replies are posted
    count = len(last.get("actionable") or [])
    return start_correction(c, "comments", None, spend_id, COMMENTS_RULE,
                            why=f"{count} comment(s) on the PR to act on.",
                            sets={"comments": last["file"]},
                            what=f"the comments on the PR in {last['file']}")


def read_comments(c, rounds):
    """Read the PR's comments as a new round, saved in phase6.comments."""
    c.would("read the PR's comments and who may write to the repository",
            "before the main gate, `next` reads people's comments on the PR (you never "
            "read them)")
    handled = {}  # what a closed correction gave the coder, as it read then
    for r in rounds:
        if closed_correction(c, f"comments-{r['k']}"):
            for item in r.get("actionable") or []:
                handled[item["id"]] = item.get("digest")
    k = len(rounds) + 1
    if not c.p6.get("gh_login"):  # whose marked comments are the run's own
        c.p6["gh_login"] = pr_comments.login(c.wt)
    found = pr_comments.read(c.wt, c.ad, c.p6.get("pr"), handled, k, c.p6["gh_login"])
    found["seq"] = c.seq()
    c.p6.setdefault("comments", []).append(found)
    acted, others = len(found["actionable"]), len(found["others"])
    st.add_note(c.state, f"PR comments read (round {k}): {acted} to act on from people "
                f"with write access, {others} not acted on")
    c.dirty = True
    return found


def post_replies(c, rnd):
    """Post the coder's replies to round `rnd`'s comments, once its
    correction is closed: each coder job of that correction wrote its
    replies to comments/replies-coder-<n>.md. A reply that could not be
    posted is noted in phase6.comments, for the main gate, never retried."""
    if not rnd.get("file") or rnd.get("posted"):
        return
    corr = closed_correction(c, f"comments-{rnd['k']}")
    if corr is None:
        return
    jobs = [b["n"] for b in c.state.get("briefs") or []
            if b["worker"] == "coder" and b.get("seq", 0) >= corr["seq"]]
    files = [c.ad / pr_comments.DIR / f"replies-coder-{n}.md" for n in sorted(jobs)]
    answers = pr_comments.replies([f for f in files if f.is_file()])
    done = rnd.setdefault("replies", {})  # what a cut-off `next` settled already
    if answers:
        c.would(f"post the coder's {len(answers)} reply(ies) on the PR",
                "the comments' correction is closed and pushed: `next` posts the "
                "coder's replies")

        def saved(_cid, _outcome):
            if not c.readonly:
                st.save(c.dir, c.state)  # each one as it is settled: never twice

        pr_comments.post(c.wt, c.ad, c.p6.get("pr"), rnd.get("actionable") or [],
                         answers, done=done, saved=saved)
        posted = sum(1 for v in done.values() if v == "posted")
        st.add_note(c.state, f"PR comments round {rnd['k']}: {posted} of "
                    f"{len(answers)} reply(ies) posted")
    rnd["posted"] = True
    coder = next((r for r in reversed(c.recs("coder", after=corr["seq"] - 1))
                  if str((brief_entry(c, "coder", r["n"]) or {}).get("sets", {})
                         .get("comments") or "none") != "none"), None)
    if coder and coder["next"] == "UNCHANGED" and unchanged(c) and \
            corr.get("contract") == (contract_stamp(c) if "contract" in corr else None) \
            and refund_round(c.state, f"comments-{rnd['k']}"):
        # Answered with replies alone, the code as it was: no fix, no round.
        # The round's comments stay handled, so they are not read again.
        st.add_note(c.state, f"round `comments-{rnd['k']}` given back: the coder "
                    "changed nothing, only answered")
    c.dirty = True
    if not c.readonly:
        st.save(c.dir, c.state)


def main_step(c, sha):
    p6 = c.p6
    attempt = p6.get("merge_attempt")
    if not p6.get("merged") and attempt and attempt["result"] == "unknown":
        # merge-pr merged but could not read the PR back: never offer it again.
        pr = p6.get("pr")
        if pr_state(c, pr) != "MERGED":
            return stop([(f"`merge-pr` merged PR #{pr} but could not read its state, and "
                         "it still can't be read as MERGED. Never merge again: tell the "
                         f"user to check `gh pr view {q(pr)} --json state` and report "
                         "what it says.")], "a merge whose outcome is unknown", number=None)
        p6["merged"] = attempt.get("sha") or sha
        st.add_note(c.state, f"PR #{pr} is merged (read back after an unknown merge)")
        c.dirty = True
    if not p6.get("merged"):
        stale = fetch_and_check(c)
        if stale:
            return outside_push(c, sha, stale)
        attempt = p6.get("merge_attempt")
        gate = c.gate("main", after=max(p6.get("commit_seq", 0),
                                        attempt["seq"] if attempt and
                                        attempt["result"] == "head-moved" else 0))
        if gate is None or gate["choice"] != "proceed":  # a hold re-asks on resume
            return gate_question(c, "main", {
                cmd_review.merge_label(c.state): c.cmd("gate", "main", "proceed"),
                "Hold": c.cmd("gate", "main", "hold", "--reason", "<why>"),
                "Stop": c.cmd("gate", "main", "stop", "--reason", "<why>")},
                "the PR is checked and reviewed: the main gate")
        if attempt and attempt["seq"] > gate["seq"]:
            return stop([(f"GitHub did not merge the PR ({attempt['result']}). Tell the "
                         "user what `merge-pr` printed; Jira stays as it is.")],
                        "merge-pr did not merge", retry={"clear": ["merge_attempt"]},
                        no_signoff="the PR is not merged", number=18)
        ci = p6.get("ci") or {}
        if ci.get("status") == "red":
            return stop(["CI is red on the PR; never merge over it. Tell the user each "
                         "red check: " + "; ".join(ci.get("failing", [])) + "."
                         + base_ci_note(c)],
                        "red CI at the main gate", retry={"lift": True},
                        no_signoff="never merge over red CI", number=17)
        return action(f"merge: run `{c.cmd('merge-pr', '--pr', p6.get('pr'), '--sha', sha)}`",
                      "the main gate said proceed", AFTER=[c.cmd("next")])
    if not c.mark("main-ci"):
        return action(f"check CI on {c.state['repo']['base']} for the merge of PR "
                      f"#{p6.get('pr')} (references/ship.md, CI after the merge; its "
                      f"merge commit: `gh pr view {q(p6.get('pr'))} --json mergeCommit -q "
                      ".mergeCommit.oid`); a failure there is reported, never fixed by "
                      "re-pushing", "the PR is merged",
                      AFTER=[c.cmd("mark", "main-ci", "--value",
                                   "<green | red | not watched>")])
    off_default = merged_off_default(c)
    jira = None if off_default else jira_step(c, "done", "jira-done")
    if jira:
        return jira
    if not c.mark("final-report"):
        failed = (p6.get("inline") or {}).get("error")
        ticket = c.state["task"].get("ticket")
        jira_gate = c.gate("jira")
        in_review = (c.mark("jira-in-review") or {}).get("value") != "skipped"
        if off_default and ticket and ticket != "none" and in_review and jira_gate \
                and jira_gate["choice"] in ("proceed", "already"):
            kept = (f"; and that {ticket} stays In Review: the PR merged into "
                    f"{off_default[0]}, not the default branch {off_default[1]}, so "
                    "the work may not have shipped yet")
        else:
            kept = ""
        return action("write the final report for the user (references/ship.md, "
                      "_The final report_): what shipped, the PR, the checks for a "
                      "person, the budget used, anything left open"
                      + (f"; and that the review findings could not all be posted on "
                         f"the PR ({failed}): they are in CODE_REVIEW.md and "
                         "SECURITY_REVIEW.md" if failed else "") + kept,
                      "the PR is merged", AFTER=[c.cmd("mark", "final-report")])
    if c.state["repo"].get("adopted"):  # the user made the worktree: never remove it
        c.finish(6, f"merged PR #{p6.get('pr')}")
        return {"code": NEXT_COMPLETE, "ACTION": "the run is complete; nothing more to do",
                "RULE": "the run used the user's own worktree, which stays"}
    gate = c.gate("cleanup")
    if gate is None:
        saved, inside = metrics.saved_path(c.state), c.ad / metrics.FILE
        if metrics.copy_error(c.state) is None:
            told = f"That deletes .auto-dev/ too; its metrics.json stays at {saved}."
        else:
            told = ("That deletes .auto-dev/ too, and the run's metrics with it: the "
                    f"metrics copy could not be written to {saved}, so {inside}, written "
                    "when you answer, is their only copy; save it first if you want them.")
        return ask(c, "the worktree", [f"The run is finished. Remove the worktree {c.wt}? "
                                       + told],
                   [cmd_review.question("Cleanup", f"Remove the worktree {c.wt}?",
                                        ["Remove it", "Keep it"])],
                   [("Remove it", c.cmd("gate", "cleanup", "proceed")),
                    ("Keep it", c.cmd("gate", "cleanup", "keep"))],
                   "the final report is written", key="cleanup")
    c.finish(6, f"merged PR #{p6.get('pr')}")
    if gate["choice"] == "proceed":
        return remove_worktree(c)
    return {"code": NEXT_COMPLETE, "ACTION": "the run is complete; nothing more to do",
            "RULE": "the worktree stays: " + (gate.get("reason") or "the user kept it")}


def merged_off_default(c):
    """(base, default branch) when the run's PR merges into a branch that is not
    the repo's default (a release or feature branch: `--base` or
    branches.base), else None. Jira is not moved to Done then: the ticket stays
    In Review, since the work may not have shipped. A run started before 5.3
    recorded no default branch, and is taken as merging into it."""
    repo = c.state.get("repo") or {}
    default = repo.get("default_branch")
    if default and repo.get("base") and repo["base"] != default:
        return repo["base"], default
    return None


def remove_worktree(c):
    """The user answered the worktree question "Remove it": the
    `cleanup-worktree` command (UNSAVED, the ACTION main() prints instead when
    the metrics copy could not be written, which also names `gate cleanup keep`
    for a user who keeps the worktree after all). Given again by every `next`
    until the worktree is gone or recorded as kept, as `cleanup-worktree` does
    when git refuses (st.cleanup_pending, which counts only a removal a
    `next` gave: state["cleanup_given"], never saved under --explain)."""
    if not c.readonly and not c.state.get("cleanup_given"):
        c.state["cleanup_given"] = True
        c.dirty = True
    saved, inside = metrics.saved_path(c.state), c.ad / metrics.FILE
    cleanup, home = c.cmd("cleanup-worktree"), q(c.state["repo"]["main_checkout"])
    keep = c.cmd("gate", "cleanup", "keep")
    return {"code": NEXT_COMPLETE, "RULE": "the user chose to remove the worktree",
            "ACTION": (f"run `{cleanup}` from {home}; then the run is complete (its "
                       "state goes with the worktree; its metrics stay at "
                       f"{saved})"),
            UNSAVED: (f"the metrics copy could not be written to {saved}: tell the "
                      f"user that {inside} is the run's only metrics file and goes "
                      f"with the worktree, and run `{cleanup}` from {home} only once "
                      "they have saved it or said to go on; then the run is complete "
                      "(its state and metrics go with the worktree). If they decide to "
                      f"keep the worktree instead, run `{keep}`: then the run is complete "
                      "and the worktree stays")}


def moved_head(c, sha):
    """The step for a PR branch moved to a commit the run did not make (see
    outside_push), or None. Fetches the branch (also when probing for a
    checkpoint; a fetch that can't reach origin uses the last one fetched) and
    compares commits, not trees: during a correction the reports describe the
    corrected working tree, which is no outside push. None before the run's
    first recorded push and when origin has no such branch (a tracking ref left
    from an earlier branch of that name is no PR's head), when the branch is at
    `sha` or at the commit under re-check, behind `sha` (the run's own commit
    not pushed yet), or past it by the run's own tests commits alone. A branch
    still at the commit the run verified and recorded as pushed, which `sha`
    doesn't descend from, is no outside push either: the worktree's branch was
    rewritten (see rewritten_push)."""
    pushed = (c.mark("pushed") or {}).get("value")
    if not sha or not pushed:
        return None
    branch = c.state["branch"]
    if not c.readonly or c.probing:
        code, _, _ = git(c.wt, "fetch", "-q", "origin", branch, check=False)
        if code != 0:
            # ls-remote exits 2 when origin answers without the branch (deleted
            # on GitHub, say), and otherwise when origin can't be reached.
            code, _, _ = git(c.wt, "ls-remote", "--exit-code", "origin",
                             f"refs/heads/{branch}", check=False)
            if code == 2:
                return None
    code, out, _ = git(c.wt, "rev-parse", "--verify", "--quiet",
                       f"origin/{branch}^{{commit}}", check=False)
    remote = out.strip() if code == 0 else ""
    if not remote or remote in (sha, c.p6.get("unverified_commit")):
        return None
    code, _, _ = git(c.wt, "merge-base", "--is-ancestor", remote, sha, check=False)
    if code == 0:
        return None
    code, out, _ = git(c.wt, "rev-list", f"{sha}..{remote}", check=False)
    revs = out.split() if code == 0 else []
    if revs and set(revs) <= set(cmd_work.tests_shas(c.state)):
        return None
    if remote == pushed and pushed in (c.p6.get("verified_shas") or []):
        return rewritten_push(c, sha, remote)
    # From the merge base: when the run's own unpushed commit and the outside
    # commits diverged, only what the outside commits changed.
    _, out, _ = git(c.wt, "diff", "--name-only", f"{sha}...{remote}", check=False)
    files = [f for f in out.splitlines() if f and not f.startswith(".auto-dev/")]
    detail = (f"the PR's branch is at {remote[:12]}, past the checked commit {sha[:12]}; "
              "files changed on it: " + (", ".join(files) or "none"))
    return outside_push(c, sha, detail)


def rewritten_push(c, sha, remote):
    """The PR's branch is still at `remote`, the commit the run pushed, but
    `sha` doesn't descend from it: the user rebased or amended the branch in
    the worktree and didn't push it. No one else pushed, so stop 16's merge
    would bring the old commits back over the rewrite; the push needs a force,
    which the run never uses, so the user pushes it."""
    wt = q(c.wt)
    branch = c.state["branch"]
    # The lease names the commit the run pushed, so a push someone makes after
    # the last fetch makes the force-push fail instead of being overwritten.
    lease = q(f"--force-with-lease={branch}:{remote}")
    return stop([(f"The PR's branch is still at {remote[:12]}, the commit the run "
                  "pushed, but the branch in the worktree was rewritten since (rebased, "
                  f"amended or reset there), so its head {sha[:12]} doesn't build on "
                  "that commit and a plain push would be refused. As of the last fetch, "
                  "no one else pushed to the PR. The run never force-pushes. Tell the "
                  "user: to ship the rewritten branch, they push it themselves with "
                  f"`git -C {wt} push {lease} origin HEAD` (it fails if anyone pushed "
                  "since) and say `auto-dev continue`; the run then goes on from the "
                  "push.")],
                "the worktree's branch was rewritten", retry={},
                no_signoff="the run never force-pushes", number=16)


def outside_push(c, sha, stale):
    """The PR's branch moved past the verified commit: seen by moved_head before
    a CI watch, a push or a gate, and by the main gate's freshness check. When
    the worktree is clean and its HEAD is behind the PR's head (which builds on
    the commit the run pushed), `next` fast-forwards the worktree to it itself;
    once the commits are in the worktree (HEAD is the PR's head), they are
    re-checked like any outside change (the coder's verification, the quality
    gate, then a review pass on what changed since `sha`, the working tree
    with it: a correction the run left uncommitted is reviewed with them), and
    `commit` then verifies HEAD, or commits the re-check's edits on top.
    Otherwise it stops: the run's own unpushed commit and the outside commits
    diverged (a fast-forward can't join them), or a correction is uncommitted
    (the report has the user stash it around the merge, which git would
    otherwise refuse). `stale` names what changed."""
    branch = c.state["branch"]
    head = head_of(c)
    code, remote, _ = git(c.wt, "rev-parse", f"origin/{branch}", check=False)
    remote = remote.strip()
    if code == 0 and remote == head and head != sha:
        return recheck_outside(c, sha, stale, head, "the user brought the outside "
                               "commits in")
    behind = code == 0 and is_ancestor(c, "HEAD", f"origin/{branch}")
    pushed = (c.mark("pushed") or {}).get("value")
    add, remove = changed_paths(c.wt)
    if behind and remote != head and not add and not remove and \
            (not pushed or is_ancestor(c, pushed, remote)):
        twice = stale_twice(c, stale, since=sha)  # before c.would: --explain shows it
        if twice:
            return twice
        c.would(f"fast-forward the worktree to the PR branch's head {remote[:12]} and "
                "re-check what came in", "someone pushed to the PR branch, and the "
                "worktree is clean and behind it")
        code, out, err = git(c.wt, "merge", "--ff-only", "-q", remote, check=False)
        if code == 0 and head_of(c) == remote:
            st.add_note(c.state, f"someone pushed to the PR branch: fast-forwarded the "
                        f"worktree from {head[:12]} to {remote[:12]}")
            return recheck_outside(c, sha, stale, remote, "someone pushed to the PR "
                                   "branch: the worktree is fast-forwarded to it")
        stale = f"{stale} (the fast-forward failed: {(err or out).strip()[-300:]})"
    ref = q("origin/" + branch)
    wt = q(c.wt)
    if code != 0 or behind:
        bring = f"`git -C {wt} merge --ff-only {ref}`"
        why = ("the run brings such commits in itself only onto a clean worktree"
               if add or remove else "the run could not fast-forward the worktree")
    else:
        # The run's own unpushed commit and the outside commits diverged: a
        # fast-forward can't take them, a merge pushed to the branch can.
        bring = (f"`git -C {wt} merge {ref}` (resolving any conflict and "
                 f"committing the merge), then push it with `git -C {wt} push "
                 "origin HEAD`,")
        why = ("the PR's branch and the worktree's have diverged (the run's own "
               "commit is not pushed yet, or someone rewrote the branch over the "
               "commit the run pushed), so a fast-forward can't bring them in and the "
               "run never merges them itself")
    if add or remove:
        # git refuses a merge that would overwrite the uncommitted correction.
        # Staged first, a file the correction added comes back from the stash
        # as a merge, not as an untracked file the pop refuses to restore.
        paths = sorted(printable(p) for p in add + remove)
        named = ", ".join(paths[:5]) + (f" and {len(paths) - 5} more"
                                        if len(paths) > 5 else "")
        how = (f"the run's correction is uncommitted ({named}), so to ship those "
               f"commits they first set it aside with `git -C {wt} add -A` and "
               f"`git -C {wt} stash push --include-untracked`, bring the commits "
               f"into the worktree with {bring.rstrip(',')}, then bring the "
               f"correction back with `git -C {wt} stash pop`, resolving any "
               "conflict it reports,")
    else:
        how = f"to ship them, they bring them into the worktree with {bring}"
    return stop([("The PR's branch holds commits the pipeline did not check (someone "
                  f"pushed to it), and {why}. Tell the user: {how} and say `auto-dev "
                  "continue`; the pipeline then re-checks them (the coder's "
                  "verification, the quality gate, a review) before it goes on:"), stale],
                "the PR head moved", retry={},
                no_signoff="the pipeline never ships commits it did not check", number=16)


def recheck_outside(c, sha, stale, head, why):
    """Re-check the PR branch's commits, now at the worktree's HEAD `head`."""
    twice = stale_twice(c, stale, since=sha)  # before c.would: --explain shows it
    if twice:
        return twice
    c.would("re-check the PR branch's commits brought into the worktree", why)
    c.p6["unverified_commit"] = head  # a clean `commit` verifies it, no new commit
    c.dirty = True
    return stale_again(c, stale, since=sha)


def fetch_and_check(c):
    branch, base = c.state["branch"], c.state["repo"]["base"]
    if not c.readonly or c.probing:
        git(c.wt, "fetch", "-q", "origin", branch, base, check=False)
    return check_fresh(c, "--ref", f"origin/{branch}")


def pr_state(c, pr):
    """The PR's state on GitHub (MERGED, OPEN, CLOSED), or '' when unreadable."""
    code, out, _ = run(["gh", "pr", "view", str(pr), "--json", "state"], cwd=c.wt,
                       check=False)
    try:
        return json.loads(out).get("state", "") if code == 0 else ""
    except (ValueError, AttributeError):
        return ""


# ---------------------------------------------------------------- helpers

PHASES = {2: phase2, 3: phase3, 4: phase4, 5: phase5, 6: phase6}


def run_autodev(c, *args):
    out = subprocess.run([sys.executable, str(AUTODEV), *args, "--dir", str(c.ad)],
                         capture_output=True, text=True, check=False)
    return out.returncode, out.stdout, out.stderr


def _read(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""


def _int(value):
    match = re.match(r"\s*(\d+)", str(value or "0"))
    return int(match.group(1)) if match else 0

