"""autodev.py app up|do|down|run — start the repo's app as the profile's run
recipe says, use it, and always stop it.

Usage:
    autodev.py app up --dir <artifact-dir> [--hold <seconds>] [--wait <seconds>]
                      [--json]
    autodev.py app do --dir <artifact-dir> --condition <id> --expect "<outcome>"
                      [--via request|cli|browser] [--timeout <seconds>]
                      [--tail <lines>] [--json] [-- <arg> ...]
    autodev.py app down --dir <artifact-dir> [--wait <seconds>] [--json]
    autodev.py app run --dir <artifact-dir> --condition <id> --expect "<outcome>"
                      [--via request|cli|browser] [--timeout <seconds>]
                      [--tail <lines>] [--json] [-- <arg> ...]

The verifier (agents/verifier.md) uses the running app through this command
only. It runs the commands of the profile's `run_recipe` (references/profiles.md),
from state.json, exactly as written and in the run's worktree; never a command
it is given. A caller adds only arguments (after `--`), each passed as one
quoted word, as `autodev.py run` does. A recipe is run only when the run
records where its profile came from (.auto-dev/profile-origin.json: the user's
saved profile, a draft the user confirmed, or the repo's .auto-dev.yml).

up
    Starts the app and waits until it is ready, in a holder of its own that
    outlives this call (lib/app_run.py): the tree hash is noted; `ready` is run
    once first and must fail (when it passes, something else answers there,
    and nothing is started); each `seed` command runs; `start` runs in a
    process group of its own; `ready` is run until it exits 0 (`ready_timeout`
    seconds, default 120); each `sign_in` command runs. A recipe with no
    `start` only runs its `seed` commands. The app then stays up until `app
    down`, or --hold seconds (default 900, 5 to 3600) with no `app down`,
    after which the holder stops it by itself. It waits up to --wait seconds
    (default and most 170: the Bash tool moves a longer call to the
    background); an app still starting then is STARTING: run `app up` again,
    which waits for the same one. An app already up on the same code is
    reported as UP again; one left up on other code is stopped first. It
    refuses to start while a mutation run is going or left files to put back:
    the app never runs on a tree that may hold a mutant.
do
    Runs one of the recipe's `exercise` commands against the app that is up,
    for one PLAN.md condition, with the words after `--` where the command has
    `<args>` (else at its end). --expect is the outcome expected, written to
    the transcript before the command runs; --condition must be a condition
    or criterion ID of PLAN.md; --via picks the way (it may be left out when
    the recipe names one). The command gets two environment variables:
    AUTO_DEV_RUN_DIR (the recipe's own scratch folder, <artifact-dir>/tmp/app/,
    where `sign_in` leaves what later commands need) and AUTO_DEV_EVIDENCE_DIR
    (<artifact-dir>/evidence/running/C<id>/, where a command may leave a file
    for that condition, such as a screenshot). It is stopped after --timeout
    seconds (default 120, at most 170).
down
    Asks the holder to stop the app and waits for it: the recipe's `stop`
    command, SIGTERM to the start command's process group, SIGKILL to what is
    left after 10 seconds, then `ready` once more, which must fail. Then the
    tree is compared with the one `up` found: a file the recipe's commands
    changed (one git tracks or would add; ignored files don't count) is
    copied to evidence/running/tree/<session>/ and put back as it was. Files
    are put back only by the call that saw the app stop; an app that had
    stopped by itself earlier is only reported.
run
    `up`, one `do`, `down`, in one call; the holder also stops the app when
    this call dies. Its exit code is `down`'s when that is not 0, else `do`'s.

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
        off, or nothing records that the user confirmed it. Never a pass
    NOT_STARTED: <the blocker> — a seed or sign-in command failed, the start
        command exited, `ready` never passed, or it passed before anything was
        started; the last lines of the output that shows it follow. What was
        started is stopped. Never a pass
    STOP_FAILED: <why> — the app, or part of it, may still be running
    TREE_CHANGED: the recipe's commands changed <n> file(s) — `changed:` lines,
        then whether each was put back; a recipe problem, not a build problem

Exit codes:
    0  UP, DOWN, or RAN with the command exiting 0
    1  RAN: the command exited non-zero (what came back is still recorded)
    2  could not run — NOT_STARTED, or `ERROR: …` (no state, bad arguments, no
       app up for `do`, an unknown condition or way, a mutation run going) —
       never a pass
    3  TIMED_OUT (`do`)
    4  STARTING or STOPPING: run the same command again
    5  STOP_FAILED
    6  NO_RECIPE: not run
    7  TREE_CHANGED
"""

import json
import os
import time
from pathlib import Path

from . import app_run, cmd_run, mutation_run, recipe, tree_guard
from . import artifacts as art
from . import state as st
from .output import CANNOT_RUN, FAILED, OK, Fail

TIMED_OUT, GOING, STOP_FAILED, NO_RECIPE, TREE_CHANGED = 3, 4, 5, 6, 7
WAIT = cmd_run.WAIT_MAX
DO_TIMEOUT = 120
TAIL = cmd_run.TAIL
POLL = 0.2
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


def main(args):
    ad = Path(os.path.abspath(args.dir))
    state = st.load(ad)
    check_arguments(args)
    out = Out(args.json)
    try:
        rec, why = recipe.usable(state, ad)
        if rec is None:
            out.emit("NO_RECIPE", f"not run: {why}")
            return NO_RECIPE
        wt = Path(state["worktree"])
        if not wt.is_dir():
            raise Fail(f"the worktree {wt} does not exist", CANNOT_RUN, "ERROR")
        if args.action == "up":
            return up(args, ad, wt, rec, out)
        if args.action == "do":
            return do(args, ad, wt, rec, out)
        if args.action == "down":
            return down(args, ad, wt, out)
        return run(args, ad, wt, rec, out)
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


def wait_for(ad, states, seconds):
    """The session record once its state is one of `states` or its holder is
    gone, else None after `seconds`."""
    deadline = time.monotonic() + seconds
    while True:
        session = app_run.read_session(ad)
        if session and session.get("state") in states:
            return session
        if not app_run.holder_alive(ad):
            time.sleep(POLL)  # it may have written the record as it ended
            session = app_run.read_session(ad)
            if session and session.get("state") == app_run.ENDED:
                return session
            return {**(session or {}), "state": app_run.ENDED, "outcome": "stop_failed",
                    "message": ("the holder ended without recording a stop (its log: "
                                f"{app_run.path(ad, 'log')}); what it started may still "
                                "be running"), "died": True}
        if time.monotonic() >= deadline:
            return None
        time.sleep(POLL)


def up(args, ad, wt, rec, out, watch=None):
    from .cmd_work import print_tree
    no_mutant(ad)
    session = app_run.read_session(ad)
    if app_run.holder_alive(ad) and session:
        tree = print_tree(str(wt))
        if session.get("state") == app_run.UP and session.get("tree") == tree:
            return report_up(ad, rec, session, out)
        if session.get("state") == app_run.UP or session.get("tree") not in (None, tree):
            # Left up on other code (an earlier pass): stop it, then start anew.
            code = down(args, ad, wt, Out(True), restore=False)
            if code in (GOING, STOP_FAILED):
                raise Fail("an app an earlier call started is still up and could not be "
                           "stopped: run `app down`", CANNOT_RUN, "ERROR")
    if not app_run.holder_alive(ad):
        app_run.folder(ad).mkdir(parents=True, exist_ok=True)
        app_run.path(ad, "before").write_text(
            json.dumps(tree_guard.snapshot(wt, ad)), encoding="utf-8")
        opts = {"id": app_run.next_session(ad), "hold": args.hold, "grace": args.grace,
                "watch": watch}
        app_run.start(ad, opts)
    session = wait_for(ad, (app_run.UP, app_run.ENDED), args.wait)
    if session is None:
        out.emit("STARTING", f"the app is still starting after {args.wait}s; run `app up` "
                 "again: it waits for the same one")
        return GOING
    if session["state"] == app_run.UP:
        return report_up(ad, rec, session, out)
    return report_end(ad, wt, session, out, restore=True)


def report_up(ad, rec, session, out):
    exercise = rec["exercise"]
    out.emit("UP", "the app is ready" if "start" in rec else
             "nothing to start: the app is used as built",
             session=session.get("id"), tree=session.get("tree"),
             address=exercise.get("address"),
             way=[f"{way}: `{exercise[way]}`" for way in recipe.ways(rec)],
             stops=(f"by itself {session.get('hold')}s after {session.get('started')} "
                    "unless `app down` runs first"),
             transcript=str(app_run.path(ad, "transcript")))
    return OK


# ---------------------------------------------------------------- down

def down(args, ad, wt, out, restore=True):
    session = app_run.read_session(ad)
    if session is None:
        raise Fail(f"no app was started under {ad}: run `app up` first", CANNOT_RUN,
                   "ERROR")
    live = app_run.holder_alive(ad)
    if live:
        app_run.path(ad, "stop").write_text(app_run.now() + "\n", encoding="utf-8")
        session = wait_for(ad, (app_run.ENDED,), args.wait)
        if session is None:
            out.emit("STOPPING", f"the app is still stopping after {args.wait}s; run `app "
                     "down` again")
            return GOING
    elif session.get("state") != app_run.ENDED:
        session = wait_for(ad, (app_run.ENDED,), 0)  # a holder that died
    return report_end(ad, wt, session, out, restore=restore and live)


def put_back(ad, wt, session):
    """Put back what the recipe's commands changed since `up`; (changed,
    left): the paths that differed, and those that could not be put back."""
    try:
        before = json.loads(app_run.path(ad, "before").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], []
    after = tree_guard.snapshot(wt, ad)
    if after["head"] != before.get("head"):
        return [], []  # a commit since `up`: not the recipe's doing
    paths = tree_guard.changed(before, after)
    if not paths:
        return [], []
    backup = app_run.folder(ad) / "tree" / str(session.get("id"))
    left = tree_guard.put_back(wt, before, paths, backup)
    return paths, left


def report_end(ad, wt, session, out, restore):
    """Print how the session ended; with `restore` (this call saw it end), put
    back what the recipe's commands changed in the tree."""
    outcome = session.get("outcome") or "stop_failed"
    changed, left, restored = list(session.get("changed") or []), [], False
    if restore and not session.get("restore"):
        changed_now, left = put_back(ad, wt, session)
        if changed_now:
            changed, restored = changed_now, True
            if outcome == "stopped":
                outcome = "tree_changed"
        elif outcome == "tree_changed":
            outcome = "stopped"  # only ignored files differ now
        session = {**session, "outcome": outcome, "restore": {
            "changed": changed_now, "left": left}}
        if not session.get("died"):
            app_run.write_session(ad, session)
        if changed_now:
            app_run.append(ad, {"session": session.get("id"), "at": app_run.now(),
                                "step": "restore", "tree": session.get("tree"),
                                "changed": changed_now, "left": left})
    elif session.get("restore"):
        done = session["restore"]
        restored = bool(done.get("changed"))
        changed, left = done.get("changed") or changed, done.get("left") or []
    message = session.get("message") or ""
    if outcome == "stopped":
        out.emit("DOWN", message or "the app is stopped", session=session.get("id"),
                 notes=session.get("notes"))
        return OK
    backup = app_run.folder(ad) / "tree" / str(session.get("id"))
    if outcome == "tree_changed":
        message = (f"the recipe's commands changed {len(changed)} file(s) git tracks or "
                   "would add: a recipe problem, not a build problem. Make the recipe "
                   "write only to ignored paths or to $" + app_run.RUN_DIR_ENV)
    kept = ("put back as `up` found them; the changed versions are in "
            f"{backup}/" if restored and not left else
            f"could not be put back: {', '.join(left)}; restore them by hand" if left else
            "not put back: the app had stopped before this call, and something else may "
            "have written since" if changed else None)
    out.emit(TOKENS[outcome], message, session=session.get("id"), changed=changed,
             files=kept, output=session.get("lines"), notes=session.get("notes"))
    return CODES[outcome]


# ---------------------------------------------------------------- do

def condition_id(ad, given):
    """The PLAN.md condition or criterion `given` names (`C3` reads as 3)."""
    try:
        ids = [c["id"] for c in art.spec_conditions(ad / "PLAN.md")]
    except art.ArtifactError as exc:
        raise Fail(f"PLAN.md's conditions can't be read: {exc}", CANNOT_RUN,
                   "ERROR") from None
    for cid in (given, given[1:] if given[:1] in "Cc" else given):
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


def do(args, ad, wt, rec, out):
    cid = condition_id(ad, args.condition)
    via, command = exercise_command(rec, args.via, getattr(args, "extra", None))
    session = app_run.read_session(ad)
    if not (session and session.get("state") == app_run.UP and app_run.holder_alive(ad)):
        why = (session or {}).get("message") or "no `app up` has run"
        raise Fail(f"the app is not up ({why}): run `app up` first", CANNOT_RUN, "ERROR")
    sid = session["id"]
    evidence = app_run.folder(ad) / f"C{cid}"
    evidence.mkdir(parents=True, exist_ok=True)
    os.environ[app_run.RUN_DIR_ENV] = str(app_run.run_dir(ad))
    os.environ[app_run.EVIDENCE_ENV] = str(evidence)
    k = 1
    while True:
        try:
            output = app_run.folder(ad) / sid / f"do-{k}-C{cid}.txt"
            with open(output, "x", encoding="utf-8"):
                break
        except FileExistsError:
            k += 1
    before, expected_at = listing(evidence), app_run.now()
    code, seconds = cmd_run.execute(command, wt, output, args.timeout)
    after = listing(evidence)
    files = sorted(str(evidence / name) for name, stamp in after.items()
                   if before.get(name) != stamp)
    lines = output.read_text(encoding="utf-8", errors="replace").splitlines()
    app_run.append(ad, {"session": sid, "at": app_run.now(), "step": "exercise",
                        "tree": session.get("tree"), "condition": cid,
                        "expected": args.expect.strip(), "expected_at": expected_at,
                        "via": via, "command": command, "exit": code, "seconds": seconds,
                        "output": str(output), "tail": lines[-app_run.TAIL:],
                        "files": files})
    shown = lines[-args.tail:] if args.tail else []
    fields = {"condition": cid, "expected": args.expect.strip(),
              "output": f"{output} ({len(lines)} lines)", "files": files, "tail": shown}
    if code is None:
        out.emit("TIMED_OUT", f"`{command}` ran past {args.timeout:g}s and was stopped",
                 **fields)
        return TIMED_OUT
    out.emit("RAN", f"`{command}` exited {code} in {seconds:g}s", **fields)
    return OK if code == 0 else FAILED


# ---------------------------------------------------------------- run

def run(args, ad, wt, rec, out):
    condition_id(ad, args.condition)  # refused before anything starts
    exercise_command(rec, args.via, getattr(args, "extra", None))
    code = up(args, ad, wt, rec, out, watch=os.getpid())
    if code == GOING:
        # One call owns the app: an app that isn't ready in time is stopped.
        down(args, ad, wt, out)
        return CANNOT_RUN
    if code != OK:
        return code
    try:
        did = do(args, ad, wt, rec, out)
    finally:
        stopped = down(args, ad, wt, out)
    return stopped if stopped != OK else did
