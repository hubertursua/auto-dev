"""autodev.py app up|do|down|run — start the repo's app as the profile's run
recipe says, use it, and always stop it.

Usage:
    autodev.py app up --dir <artifact-dir> [--hold <seconds>] [--grace <seconds>]
                      [--wait <seconds>] [--json]
    autodev.py app do --dir <artifact-dir> --condition <id> --expect "<outcome>"
                      [--via request|cli|browser] [--timeout <seconds>]
                      [--tail <lines>] [--json] [-- <arg> ...]
    autodev.py app down --dir <artifact-dir> [--wait <seconds>] [--json]
    autodev.py app run --dir <artifact-dir> --condition <id> --expect "<outcome>"
                      [--via request|cli|browser] [--timeout <seconds>]
                      [--grace <seconds>] [--wait <seconds>] [--tail <lines>]
                      [--json] [-- <arg> ...]

The coder (agents/coder.md, step 9 of _Verify your work_, whose pass is in
templates/instructions/coder/running-system.md) uses the running app
through this command only. It runs the commands of the profile's `run_recipe`
(references/profiles.md),
from state.json, exactly as written and in the run's worktree; never a command
it is given. A caller adds only arguments (after `--`), each passed as one
quoted word, as `autodev.py run` does. A recipe is run only when the run
records that its profile is one the user confirmed
(.auto-dev/profile-origin.json: the user's saved profile, or a draft confirmed
at the profile question); the repo's .auto-dev.yml can turn a recipe off,
never supply one. POSIX only: on Windows every action prints NO_RECIPE.

up
    Starts the app and waits until it is ready, in a holder of its own that
    outlives this call (lib/app_run.py): the tree hash is noted; `ready` is run
    once first and must fail (when it passes, something else answers there, and
    nothing is started); each `seed` command runs; `start` runs in a process
    group of its own; `ready` is run until it exits 0 (`ready_timeout` seconds,
    default 120); each `sign_in` command runs. A recipe with no `start` only
    runs its `seed` commands. The app then stays up until `app down`, or --hold
    seconds (default 900, 5 to 3600) from when it is ready with no `app down`,
    after which the holder stops it by itself. The whole call waits up to
    --wait seconds (default and most 170: the Bash tool moves a longer call to
    the background), stopping an app left up on other code included; an app
    still starting then is STARTING (one still stopping, STOPPING): run `app
    up` again, which waits for the same one. An app already up on the same code
    is reported as UP again; one left up on other code is stopped first. A
    session that ended with nobody told (after a STARTING, say) is reported by
    the next `app up`, which starts nothing; the `app up` after that starts
    anew. After a STOP_FAILED, `app up` starts nothing until what was left
    running is gone (its process group empty and `ready` failing). It refuses
    to start while a mutation run is going or left files to put back (the app
    never runs on a tree that may hold a mutant), and while a run on the old
    code (`autodev.py run … --old-code`) is going; `run --old-code` in turn
    refuses while the app is up. --grace is the seconds between SIGTERM and
    SIGKILL at the stop (default 10), and how long `ready` may go on passing
    after it.
do
    Runs one of the recipe's `exercise` commands against the app that is up,
    for one PLAN.md condition, with the words after `--` where the command has
    `<args>` (else at its end). --expect is the outcome expected, written to
    the transcript before the command runs; --condition must be a condition
    or criterion ID of PLAN.md; --via picks the way (it may be left out when
    the recipe names one). The command gets two environment variables:
    AUTO_DEV_RUN_DIR (the recipe's own scratch folder, <artifact-dir>/tmp/app/,
    where `sign_in` leaves what later commands need) and AUTO_DEV_EVIDENCE_DIR
    (<artifact-dir>/evidence/running/<id>/, where a command may leave a file
    for that condition, such as a screenshot). It is stopped after --timeout
    seconds (default 120, at most 170).
down
    Asks the holder to stop the app and waits for it: the recipe's `stop`
    command, SIGTERM to the start command's process group, SIGKILL to what is
    left after the grace time, then `ready` again, which must fail within the
    grace time. Then the tree is compared with the one `up` found. A file that
    was there and was changed or deleted while the app was up (one git tracks
    or would add; ignored files don't count) is copied to
    evidence/running/tree/s<k>/ (s<k>: the session) and put back as it was. A
    file that appeared is never deleted: it is listed, and recorded in
    <artifact-dir>/app-appeared.json (lib/appeared.py), which keeps it out of
    `verify prep`'s change set and of the tree hash, and makes `autodev.py
    commit` refuse while it is there: delete it, or list it in the repository's
    local exclude file, and fix the recipe if it made it. Files are put back
    only by the call that saw the app stop; an app that had stopped by itself
    earlier (the hold time passed, or the call that owned it died) is only
    reported, by this call or the next `app up`, and a new file of its
    `changed:` list (untracked, not ignored, not in the snapshot `up` took) is
    recorded all the same. It needs no usable recipe, only a session, and waits
    up to --wait seconds (STOPPING, exit 4, past that). Asked while the app is
    still starting, it ends the start at once: the session ends NOT_STARTED,
    saying `app down` asked. While an app is being stopped it is not up: `app
    do` is refused and `app up` waits for the stop. A holder still alive 600
    seconds after `app down` first asked is STOP_FAILED.
run
    `up`, one `do`, `down`, in one call kept under 280 seconds as a whole:
    the start gets --wait, the `do` its --timeout or what is left of the 280
    less 20 for the stop, and the stop what is left (at least the grace time;
    a stop still going then is STOPPING, and the holder finishes it). The
    holder also stops the app when this call dies. Its exit code is `down`'s
    when that is not 0, else `do`'s.

Every command the recipe ran, with its exit code, time, tree hash and last
output lines, is appended to <artifact-dir>/evidence/running/transcript.jsonl
(lib/app_run.py describes the entries); whole outputs are in
evidence/running/s<k>/.

Each prints one token:
    UP: the app is ready — then `session:`, `tree:`, `address:`, a `way:` line
        per exercise command, `stops:` (when the holder stops it by itself)
    STARTING: the app is still starting after --wait seconds; run `app up` again
    RAN: `<command>` exited <code> in <s>s — then `condition:`, `expected:`,
        `output:`, `files:` and the output's last --tail lines (default 40)
    TIMED_OUT: `<command>` ran past <s>s and was stopped
    DOWN: the app is stopped, and the tree is as `up` found it
    STOPPING: the app is still stopping after --wait seconds; run `app down` again
    NO_RECIPE: <why> — not run: the profile has no run recipe, it is turned
        off, nothing records that the user confirmed it, or the system is not
        POSIX. Never a pass
    NOT_STARTED: <the blocker> — a seed or sign-in command failed, the start
        command exited, `ready` never passed, or it passed before anything was
        started; the last lines of the output that shows it follow. What was
        started is stopped. Never a pass
    STOP_FAILED: <why> — the app, or part of it, may still be running; then
        the process group to stop. The session stays a failed stop until
        that is gone
    TREE_CHANGED: <n> file(s) changed while the app was up — `restored:`
        lines (put back; the changed versions are kept), `appeared:` lines
        (new files, left in place and recorded) and `changed:` lines (nothing
        put back: the app had stopped before this call; a new file among them
        is recorded too)

Exit codes:
    0  UP, DOWN, or RAN with the command exiting 0
    1  RAN: the command exited non-zero (what came back is still recorded)
    2  could not run — NOT_STARTED, or `ERROR: …` (no state, bad arguments, no
       app up for `do` or one being stopped, an unknown condition or way, a
       mutation run or a run on the old code going, a lock file the
       filesystem can't `flock`) — never a pass
    3  TIMED_OUT (`do`)
    4  STARTING or STOPPING: run the same command again
    5  STOP_FAILED (also from `app up`, while what an earlier stop left is
       still there)
    6  NO_RECIPE: not run
    7  TREE_CHANGED
"""

import json
import os
import time
from pathlib import Path

from . import app_run, cmd_run, mutation_run, recipe, tree_guard
from . import appeared as appeared_files
from . import artifacts as art
from . import state as st
from .output import CANNOT_RUN, FAILED, OK, Fail

TIMED_OUT, GOING, STOP_FAILED, NO_RECIPE, TREE_CHANGED = 3, 4, 5, 6, 7
WAIT = cmd_run.WAIT_MAX
DO_TIMEOUT = 120
RUN_MAX, RUN_STOP = 280, 20  # `app run` as a whole, and what it keeps for the stop
TAIL = cmd_run.TAIL
POLL = 0.2
START_TRIES = 25  # tries at the holder's lock while a probe or a dying holder has it
CODES = {"stopped": OK, "not_started": CANNOT_RUN, "stop_failed": STOP_FAILED,
         "tree_changed": TREE_CHANGED}
TOKENS = {"not_started": "NOT_STARTED", "stop_failed": "STOP_FAILED",
          "tree_changed": "TREE_CHANGED"}


def add_arguments(parser):
    parser.add_argument("action", choices=("up", "do", "down", "run"))
    parser.add_argument("--dir", required=True, help="the run's .auto-dev/")
    parser.add_argument("--condition", help="do, run: the PLAN.md condition exercised")
    parser.add_argument("--expect", help="do, run: the outcome expected, written down "
                                         "before the command runs")
    parser.add_argument("--via", choices=recipe.WAYS,
                        help="do, run: which of the recipe's exercise commands to run")
    parser.add_argument("--timeout", type=float, default=DO_TIMEOUT,
                        help=f"do, run: stop the command after this many seconds "
                             f"(default {DO_TIMEOUT}, at most {WAIT})")
    parser.add_argument("--tail", type=int, default=TAIL,
                        help=f"do, run: how many of the output's last lines to print "
                             f"(default {TAIL})")
    parser.add_argument("--hold", type=int, default=app_run.HOLD,
                        help=f"up: seconds the app stays up with no `app down` (default "
                             f"{app_run.HOLD}, {app_run.HOLD_MIN} to {app_run.HOLD_MAX})")
    parser.add_argument("--wait", type=int, default=WAIT,
                        help=f"up, down: seconds to wait for the app, 1 to {WAIT} "
                             f"(default {WAIT})")
    parser.add_argument("--grace", type=float, default=app_run.GRACE,
                        help="up: seconds between SIGTERM and SIGKILL at the stop "
                             f"(default {app_run.GRACE})")


class Out:
    """Print each result as it comes, or as one JSON object at the end."""

    def __init__(self, as_json):
        self.as_json, self.steps = as_json, []

    def emit(self, token, message, **fields):
        fields = {k: v for k, v in fields.items() if v not in (None, "", [])}
        self.steps.append({"result": token, "message": message, **fields})
        if self.as_json:
            return
        print(f"{token}: {message}")
        for key, value in fields.items():
            for item in value if isinstance(value, (list, tuple)) else [value]:
                print(f"  {key}: {item}")

    def close(self):
        if self.as_json:
            last = self.steps[-1] if self.steps else {}
            print(json.dumps({**last, "steps": self.steps} if len(self.steps) > 1 else last,
                             indent=2, sort_keys=True))


def left(deadline):
    """The seconds left until `deadline`, never negative."""
    return max(deadline - time.monotonic(), 0)


def main(args):
    ad = Path(os.path.abspath(args.dir))
    state = st.load(ad)
    check_arguments(args)
    out = Out(args.json)
    deadline = time.monotonic() + args.wait  # one bound for the whole call
    try:
        rec, why = recipe.usable(state, ad)
        wt = Path(state["worktree"])
        # Stopping needs no usable recipe: one that became unusable since
        # `app up` must not leave the app up.
        if args.action == "down" and os.name != "nt" and app_run.read_session(ad):
            return down(args, ad, wt, out, deadline)
        if rec is None:
            out.emit("NO_RECIPE", f"not run: {why}")
            return NO_RECIPE
        if not wt.is_dir():
            raise Fail(f"the worktree {wt} does not exist", CANNOT_RUN, "ERROR")
        if args.action == "up":
            return up(args, ad, wt, rec, out, deadline)
        if args.action == "do":
            return do(args, ad, wt, rec, out)
        if args.action == "down":
            return down(args, ad, wt, out, deadline)
        return run(args, ad, wt, rec, out, deadline)
    finally:
        out.close()


def check_arguments(args):
    exercise = args.action in ("do", "run")
    if exercise and not (args.condition and (args.expect or "").strip()):
        raise Fail(f"`app {args.action}` needs --condition <id> and --expect \"<the "
                   "outcome you expect>\": the expectation is written down before the "
                   "command runs", CANNOT_RUN, "ERROR")
    if not exercise and (args.condition or args.expect or args.via
                         or getattr(args, "extra", None)):
        raise Fail(f"`app {args.action}` takes no --condition, --expect, --via or "
                   "arguments after `--`: those are for `app do`", CANNOT_RUN, "ERROR")
    if not 1 <= args.wait <= WAIT:
        raise Fail(f"--wait must be 1 to {WAIT} seconds: the Bash tool moves a call still "
                   "running after 180 s to the background", CANNOT_RUN, "ERROR")
    if not app_run.HOLD_MIN <= args.hold <= app_run.HOLD_MAX:
        raise Fail(f"--hold must be {app_run.HOLD_MIN} to {app_run.HOLD_MAX} seconds",
                   CANNOT_RUN, "ERROR")
    if not 0 < args.timeout <= WAIT or args.tail < 0 or args.grace < 0:
        raise Fail(f"--timeout must be more than 0 and at most {WAIT}, and --tail and "
                   "--grace 0 or more", CANNOT_RUN, "ERROR")


# ---------------------------------------------------------------- up

def no_mutant(ad):
    """Refuse while a mutation run is going, or left files to put back."""
    if (mutation_run.runner_alive(ad) or mutation_run.mutate_backup(ad).exists()
            or mutation_run.mutate_lock(ad).exists()):
        raise Fail("a mutation run is going, or left files to put back: wait for it "
                   "(`autodev.py mutants wait`), or run `verify prep`, which puts them "
                   "back. The app never runs on a tree that may hold a mutant",
                   CANNOT_RUN, "ERROR")


def no_old_code_run(ad):
    """Refuse while a run on the old code (`autodev.py run … --old-code`) is
    going under this artifact dir: its setup and the app would reach the same
    services."""
    if cmd_run.old_code_run_live(ad):
        raise Fail("a run on the old code is going (`autodev.py run … --old-code`): "
                   "wait for it with `autodev.py run wait`. The app is started only "
                   "once every old-code run has ended", CANNOT_RUN, "ERROR")


def wait_for(ad, states, seconds):
    """The session record once its state is one of `states` or its holder is
    gone (then as `settle` records it), else None after `seconds`."""
    deadline = time.monotonic() + seconds
    while True:
        session = app_run.read_session(ad)
        if session and session.get("state") in states:
            return session
        if not app_run.holder_alive(ad):
            time.sleep(POLL)  # it may have written the record as it ended
            return app_run.settle(ad)
        if time.monotonic() >= deadline:
            return None
        time.sleep(POLL)


def still_there(ad, wt, rec, session):
    """What shows that the app a failed stop left is still running, or ''."""
    pgid = session.get("pgid")
    if pgid and app_run.group_alive(pgid):
        return f"process group {pgid} still has a live process"
    if "ready" in rec:
        probe = app_run.folder(ad) / "still-there.txt"
        code, _ = cmd_run.execute(rec["ready"], wt, probe, app_run.READY_TRY)
        if code == 0:
            return f"the readiness check `{rec['ready']}` still passes"
    return ""


def failed_stop(ad, session, out, why=""):
    out.emit("STOP_FAILED", session.get("message") or "the app could not be stopped",
             session=session.get("id"), still=why,
             fix=(f"{app_run.kill_line(session)}: it starts nothing until that is gone. If "
                  "what is left is not this app's, delete "
                  f"{app_run.path(ad, 'session')}"),
             notes=session.get("notes"))
    return STOP_FAILED


def up(args, ad, wt, rec, out, deadline, watch=None):
    from .cmd_work import print_tree
    no_mutant(ad)
    no_old_code_run(ad)
    session = app_run.settle(ad)
    alive = going(ad)
    if alive and session and being_stopped(ad, session):
        # An app being stopped is not up: wait for the stop, then report it.
        session = wait_for(ad, (app_run.ENDED,), left(deadline))
        if session is None:
            out.emit("STOPPING", f"the app is still stopping after {args.wait}s; run `app "
                     "up` again")
            return GOING
        alive = False
    if session and not alive:
        if session.get("outcome") == "stop_failed" and not session.get("cleared"):
            why = still_there(ad, wt, rec, session)
            if why:  # never start a second app over one that may be running
                return failed_stop(ad, session, out, why)
            app_run.write_session(ad, {**session, "cleared": True, "reported": True})
        elif not session.get("reported"):
            # It ended with nobody told (after a STARTING, say): say it now.
            return report_end(ad, wt, session, out, restore=False)
    if alive and session:
        tree = print_tree(str(wt))
        if session.get("state") == app_run.UP and session.get("tree") == tree:
            return report_up(ad, rec, session, out)
        if session.get("state") == app_run.UP or session.get("tree") not in (None, tree):
            # Left up on other code (an earlier pass): stop it, then start anew.
            quiet = Out(True)
            code = down(args, ad, wt, quiet, deadline, restore=False)
            if code == GOING:
                out.emit("STOPPING", "an app left up on other code is still stopping after "
                         f"{args.wait}s; run `app up` again")
                return GOING
            if code == STOP_FAILED:
                return failed_stop(ad, app_run.settle(ad) or {}, out)
    if not going(ad):
        opts = {"hold": args.hold, "grace": args.grace, "watch": watch}
        before = tree_guard.snapshot(wt, ad)
        for _ in range(START_TRIES):
            # False: the lock was held. By a holder another call just started:
            # wait for that one. For a moment by a probe, or by a holder that
            # has written its end and is exiting: try again, and never take
            # that ended session for this call's.
            if app_run.start(ad, opts, before) or going(ad):
                break
            time.sleep(POLL)
        else:
            out.emit("STARTING", "the app's holder could not take its lock yet; run `app "
                     "up` again")
            return GOING
    session = wait_for(ad, (app_run.UP, app_run.ENDED), left(deadline))
    if session is None:
        out.emit("STARTING", f"the app is still starting after {args.wait}s; run `app up` "
                 "again: it waits for the same one")
        return GOING
    if session["state"] == app_run.UP:
        return report_up(ad, rec, session, out)
    return report_end(ad, wt, session, out, restore=True)


def going(ad):
    """Whether a live holder has a session that has not ended. A holder that
    has written its end and is still exiting is not one: its lock is about
    to go, and its session is over."""
    session = app_run.read_session(ad) or {}
    return session.get("state") != app_run.ENDED and app_run.holder_alive(ad)


def being_stopped(ad, session):
    """Whether the live holder's app is on its way down: it says so, or `app
    down` has asked and it has not seen the request yet."""
    return (session.get("state") == app_run.STOPPING
            or (session.get("state") == app_run.UP and app_run.path(ad, "stop").exists()))


def report_up(ad, rec, session, out):
    exercise = rec["exercise"]
    out.emit("UP", "the app is ready" if "start" in rec else
             "nothing to start: the app is used as built",
             session=session.get("id"), tree=session.get("tree"),
             address=exercise.get("address"),
             way=[f"{way}: `{exercise[way]}`" for way in recipe.ways(rec)],
             # The hold counts from when the app became ready (app_run's hold).
             stops=(f"by itself {session.get('hold')}s after "
                    f"{session.get('up_at') or session.get('started')}, when it became "
                    "ready, unless `app down` runs first"),
             transcript=str(app_run.path(ad, "transcript")))
    return OK


# ---------------------------------------------------------------- down

def down(args, ad, wt, out, deadline, restore=True):
    session = app_run.settle(ad)
    if session is None:
        raise Fail(f"no app was started under {ad}: run `app up` first", CANNOT_RUN,
                   "ERROR")
    live = going(ad)
    if live:
        stop = app_run.path(ad, "stop")
        if not stop.exists():  # the first request's time is kept
            stop.write_text(app_run.now() + "\n", encoding="utf-8")
        try:
            asked = stop.stat().st_mtime
        except OSError:
            asked = time.time()
        session = wait_for(ad, (app_run.ENDED,), left(deadline))
        if session is None:
            waited = int(time.time() - asked)
            if waited > app_run.STOP_BOUND:
                held = app_run.read_session(ad) or {}
                return failed_stop(ad, {
                    **held, "message": (f"the holder (pid {held.get('pid')}) has not "
                                        f"stopped the app {waited}s after `app down` asked; "
                                        "stop it and the app by hand")}, out)
            out.emit("STOPPING", f"the app is still stopping after {args.wait}s; run `app "
                     "down` again")
            return GOING
    return report_end(ad, wt, session, out, restore=restore and live)


def put_back(ad, wt, session):
    """Put back what changed in the tree since `up`: (restored, appeared,
    left). A file that was there and was changed or deleted is copied aside
    and put back; one that appeared is never deleted (`appeared`); `left`
    could not be put back. Nothing when a commit was made since `up`."""
    try:
        before = json.loads(app_run.path(ad, "before").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], [], []
    after = tree_guard.snapshot(wt, ad)
    if after["head"] != before.get("head"):
        return [], [], []
    files = before.get("files") or {}
    appeared, rest = [], []
    for name in tree_guard.changed(before, after):
        was = files.get(name, tree_guard.CLEAN)
        new = (was is None or (was == tree_guard.CLEAN
                               and not tree_guard.at_head(wt, name)))
        (appeared if new else rest).append(name)
    left_over = []
    if rest:
        backup = app_run.folder(ad) / "tree" / str(session.get("id"))
        left_over = tree_guard.put_back(wt, before, rest, backup)
    return rest, appeared, left_over


def record_unwatched(ad, wt, session):
    """For a session whose stop nobody saw: record each path of its `changed`
    list that git lists as an untracked file it would add and that the
    snapshot `up` took did not hold (it appeared while the app was up).
    Recording only marks a file; nothing is deleted or put back."""
    try:
        before = json.loads(app_run.path(ad, "before").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    files = before.get("files") or {}
    new = [name for name in session.get("changed") or []
           if name in appeared_files.untracked(wt, [name]) and name not in files]
    if new:
        appeared_files.record(ad, wt, new, session.get("id"))
    return new


def report_end(ad, wt, session, out, restore):
    """Print how the session ended; with `restore` (this call saw it end), put
    back the files that were changed or deleted while the app was up."""
    outcome = session.get("outcome") or "stop_failed"
    done = session.get("restore")
    if restore and done is None:
        restored, appeared, left_over = put_back(ad, wt, session)
        done = {"restored": restored, "appeared": appeared, "left": left_over}
        if appeared:
            # Kept out of the change, and out of a commit, until it is gone,
            # ignored, or a coder or fixer takes it in (lib/appeared.py).
            appeared_files.record(ad, wt, appeared, session.get("id"))
        if restored or appeared:
            app_run.append(ad, {"session": session.get("id"), "at": app_run.now(),
                                "step": "restore", "tree": session.get("tree"), **done})
            if outcome == "stopped":
                outcome = "tree_changed"
        elif outcome == "tree_changed":
            outcome = "stopped"  # nothing differs from what `up` found
        session = {**session, "outcome": outcome, "restore": done}
    elif (outcome == "tree_changed" and session.get("restore") is None
          and session.get("recorded") is None):
        # It stopped with nobody watching (the hold time, a dead coder):
        # nothing is put back, but a new file is recorded all the same.
        session = {**session, "recorded": record_unwatched(ad, wt, session)}
    session = {**session, "reported": True}
    app_run.write_session(ad, session)
    message = session.get("message") or ""
    if outcome == "stopped":
        out.emit("DOWN", message or "the app is stopped", session=session.get("id"),
                 notes=session.get("notes"))
        return OK
    if outcome == "stop_failed":
        return failed_stop(ad, session, out)
    fields = {}
    if outcome == "tree_changed":
        backup = app_run.folder(ad) / "tree" / str(session.get("id"))
        done = done or {}
        left_over = done.get("left") or []
        restored = [name for name in done.get("restored") or [] if name not in left_over]
        count = (len(done.get("restored") or []) + len(done.get("appeared") or [])
                 if session.get("restore") else len(session.get("changed") or []))
        message = (f"{count} file(s) changed while the app was up (files git tracks or "
                   "would add). When the recipe's commands did it, that is a problem in "
                   "the recipe, not in the build: have them write only to ignored paths or "
                   "to $" + app_run.RUN_DIR_ENV + ". What was exercised in this session "
                   "does not count as observed")
        fields = {
            "restored": [f"{name} (put back as `app up` found it; the changed version is "
                         f"in {backup}/)" for name in restored],
            "appeared": [f"{name} (a new file, left in place and recorded in "
                         f"{appeared_files.path(ad)}: it is kept out of the change, and "
                         "`autodev.py commit` refuses while it is there. Delete it, or "
                         "list it in the repository's local exclude file, and fix the "
                         "recipe if it made it)"
                         for name in done.get("appeared") or []],
            "unrestored": [f"{name} (could not be put back: restore it by hand)"
                           for name in left_over],
            "changed": ([] if session.get("restore") else
                        [f"{name} (not put back: the app had stopped before this call, and "
                         "something else may have written since"
                         + ("; a new file, recorded in "
                            f"{appeared_files.path(ad)}: it is kept out of the change, "
                            "and `autodev.py commit` refuses while it is there)"
                            if name in (session.get("recorded") or []) else ")")
                         for name in session.get("changed") or []])}
    out.emit(TOKENS[outcome], message, session=session.get("id"), **fields,
             output=session.get("lines"), notes=session.get("notes"))
    return CODES[outcome]


# ---------------------------------------------------------------- do

def condition_id(ad, given):
    """The PLAN.md condition or criterion `given` names (`3` and `C3` read as
    `P3`)."""
    try:
        ids = [c["id"] for c in art.spec_conditions(ad / "PLAN.md")]
    except art.ArtifactError as exc:
        raise Fail(f"PLAN.md's conditions can't be read: {exc}", CANNOT_RUN,
                   "ERROR") from None
    cid = art.condition_id(given)
    if cid in ids:
        return cid
    raise Fail(f"{given!r} is not a condition or criterion of PLAN.md ({', '.join(ids)}): "
               "the running app is used only for what the conditions name", CANNOT_RUN,
               "ERROR")


def exercise_command(rec, via, extra):
    found = recipe.ways(rec)
    if via is None:
        if len(found) != 1:
            raise Fail(f"the recipe names {len(found)} ways to use the app "
                       f"({', '.join(found)}): pick one with --via", CANNOT_RUN, "ERROR")
        via = found[0]
    if via not in found:
        raise Fail(f"the recipe has no `{via}` way (it has: {', '.join(found)}): a "
                   "condition that needs one is not verified against the running system",
                   CANNOT_RUN, "ERROR")
    form = rec["exercise"][via]
    if cmd_run.quoted_placeholder(form, (cmd_run.ARGS_PLACEHOLDER,)):
        raise Fail(f"the recipe's `{via}` command (`{form}`) has {cmd_run.ARGS_PLACEHOLDER} "
                   "inside quotes: `app do` quotes each argument itself", CANNOT_RUN,
                   "ERROR")
    return via, cmd_run.with_args(form, list(extra or ()))


def listing(directory):
    try:
        return {p.name: p.stat().st_mtime_ns for p in directory.iterdir() if p.is_file()}
    except OSError:
        return {}


def do(args, ad, wt, rec, out, timeout=None):
    cid = condition_id(ad, args.condition)
    via, command = exercise_command(rec, args.via, getattr(args, "extra", None))
    session = app_run.settle(ad)
    live = bool(session) and app_run.holder_alive(ad)
    if live and being_stopped(ad, session):
        raise Fail("the app is being stopped (`app down` asked): nothing is run against "
                   "it. Run `app up` for a new one once it is down", CANNOT_RUN, "ERROR")
    if not (live and session.get("state") == app_run.UP):
        why = (session or {}).get("message") or "no `app up` has run"
        raise Fail(f"the app is not up ({why}): run `app up` first", CANNOT_RUN, "ERROR")
    timeout = args.timeout if timeout is None else timeout
    sid = session["id"]
    evidence = art.condition_path(app_run.folder(ad), cid)
    evidence.mkdir(parents=True, exist_ok=True)
    os.environ[app_run.RUN_DIR_ENV] = str(app_run.run_dir(ad))
    os.environ[app_run.EVIDENCE_ENV] = str(evidence)
    k = 1
    while True:
        try:
            output = app_run.folder(ad) / sid / f"do-{k}-{cid}.txt"
            with open(output, "x", encoding="utf-8"):
                break
        except FileExistsError:
            k += 1
    before, expected_at = listing(evidence), app_run.now()
    code, seconds = cmd_run.execute(command, wt, output, timeout)
    after = listing(evidence)
    files = sorted(str(evidence / name) for name, stamp in after.items()
                   if before.get(name) != stamp)
    lines = output.read_text(encoding="utf-8", errors="replace").splitlines()
    app_run.append(ad, {"session": sid, "at": app_run.now(), "step": "exercise",
                        "tree": session.get("tree"), "condition": cid,
                        "expected": args.expect.strip(), "expected_at": expected_at,
                        "via": via, "command": command, "exit": code, "seconds": seconds,
                        "output": str(output), "tail": lines[-app_run.TAIL:],
                        "files": files,
                        # As the command left each one: a file changed since is
                        # not what was observed (app_run.evidence_files).
                        "hashes": {name: app_run.file_hash(name) for name in files}})
    shown = lines[-args.tail:] if args.tail else []
    fields = {"condition": cid, "expected": args.expect.strip(),
              "output": f"{output} ({len(lines)} lines)", "files": files, "tail": shown}
    if code is None:
        out.emit("TIMED_OUT", f"`{command}` ran past {timeout:g}s and was stopped",
                 **fields)
        return TIMED_OUT
    out.emit("RAN", f"`{command}` exited {code} in {seconds:g}s", **fields)
    return OK if code == 0 else FAILED


# ---------------------------------------------------------------- run

def run(args, ad, wt, rec, out, deadline):
    condition_id(ad, args.condition)  # refused before anything starts
    exercise_command(rec, args.via, getattr(args, "extra", None))
    began = time.monotonic()
    code = up(args, ad, wt, rec, out, deadline, watch=os.getpid())
    if code == GOING:
        # One call owns the app: an app that isn't ready in time is stopped
        # (the holder goes on stopping it if this call's time is up too).
        down(args, ad, wt, out, time.monotonic() + POLL)
        return CANNOT_RUN
    if code != OK:
        return code
    try:
        spent = time.monotonic() - began
        did = do(args, ad, wt, rec, out,
                 timeout=max(1, min(args.timeout, RUN_MAX - RUN_STOP - spent)))
    finally:
        # The stop gets what is left of the whole, and at least the grace time.
        stopped = down(args, ad, wt, out,
                       max(began + RUN_MAX,
                           time.monotonic() + args.grace + app_run.AFTER_STOP))
    return stopped if stopped != OK else did
