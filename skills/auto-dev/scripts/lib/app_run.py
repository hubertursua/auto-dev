"""The run recipe's app, owned by a script: `autodev.py app` (lib/cmd_app.py)
starts a detached holder (`autodev.py _app-holder <dir>`) that runs the
recipe's commands, keeps the app up, and always stops what it started.

The holder, in order:
  1. notes the code's tree hash (`check-fresh.py --print-tree`);
  2. runs `ready` once before anything is started: when it already exits 0,
     something else answers there (a port in use, an app left running), so
     nothing is started and nothing is stopped;
  3. runs each `seed` command, then `start` in a process group of its own;
  4. runs `ready` again and again until it exits 0, `ready_timeout` passes, or
     the start command exits non-zero;
  5. runs each `sign_in` command;
  6. holds the app up until `app down` asks it to stop, the hold time passes,
     the process it watches (`app run`) ends, the app exits, or a SIGTERM;
  7. stops the app: the recipe's `stop` command, then SIGTERM to the process
     group, then SIGKILL to what is left after the grace time; and runs
     `ready` once more, which must fail now;
  8. notes the tree hash again.
It never ends with step 7 undone, whatever failed before it.

Everything it ran goes to <artifact-dir>/evidence/running/transcript.jsonl,
one JSON object per line, appended by the holder and by each `app do`:
    {"session": "s<k>", "at": <UTC time>, "step": <step>, "tree": <hash>,
     "command": <as run>, "exit": <code, null when it timed out>,
     "seconds": <n>, "output": <file with the whole output>, "tail": [<its
     last lines>], …}
`step` is one of tree, ready-before, seed, start, ready, sign-in, exercise,
stop, stopped, ready-after, end, restore. An `exercise` entry (one per `app
do`) adds `condition`, `expected` (written before the command ran, at
`expected_at`), `via` and `files` (what the command left in the condition's
evidence folder, evidence/running/C<id>/, such as a screenshot). The `end`
entry closes a session: `outcome` (stopped, not_started, stop_failed,
tree_changed), `message` and `changed` (the files that differ).
"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import cmd_init, cmd_run, recipe
from . import state as st
from .output import Fail

SCRIPTS = Path(__file__).resolve().parent.parent
EV, RUNNING = "evidence", "running"
FILES = {"transcript": "transcript.jsonl", "session": "session.json", "args": "args.json",
         "lock": "holder.lock", "stop": "stop", "before": "tree-before.json",
         "log": "holder.log"}
ENDED, UP, STARTING = "ended", "up", "starting"
OUTCOMES = ("stopped", "not_started", "stop_failed", "tree_changed")
HOLD, HOLD_MIN, HOLD_MAX = 900, 5, 3600  # seconds the app stays up with no `app down`
GRACE = 10         # seconds a process group gets after SIGTERM before SIGKILL
SEED_CAP = 600     # one seed command
STEP_CAP = 120     # one sign-in command, or the stop command
READY_TRY = 15     # one run of the readiness check
READY_POLL = 1
AFTER_STOP = 5     # seconds the readiness check may keep passing after the stop
YOUNG = 30         # seconds a lock without a pid yet counts as a holder starting
TAIL = 20
RUN_DIR_ENV, EVIDENCE_ENV = "AUTO_DEV_RUN_DIR", "AUTO_DEV_EVIDENCE_DIR"


def folder(ad):
    return Path(ad) / EV / RUNNING


def path(ad, key):
    return folder(ad) / FILES[key]


def run_dir(ad):
    """The recipe's own scratch folder, outside the tree: what its commands
    keep between them (a session file from sign-in, a local data file)."""
    return Path(ad) / "tmp" / "app"


def now():
    return st.now()


# ---------------------------------------------------------------- the files

def append(ad, entry):
    """Add one line to the transcript, whole."""
    line = json.dumps(entry, sort_keys=True) + "\n"
    with open(path(ad, "transcript"), "a", encoding="utf-8") as out:
        out.write(line)


def transcript(ad):
    """The transcript's entries, oldest first; a line that isn't a JSON object
    is skipped."""
    try:
        lines = path(ad, "transcript").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    entries = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def read_session(ad):
    """The newest session's record, or None."""
    try:
        data = json.loads(path(ad, "session").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_session(ad, data):
    cmd_run.write_record(path(ad, "session"), data)


def tail_of(file, n=TAIL):
    try:
        return Path(file).read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
    except OSError:
        return []


def holder_alive(ad):
    """Whether a holder holds the lock: its pid is alive, or the lock is so new
    that the pid isn't written yet."""
    lock = path(ad, "lock")
    try:
        text = lock.read_text().strip()
        age = time.time() - lock.stat().st_mtime
    except OSError:
        return False
    if not text.isdigit():
        return age < YOUNG
    return cmd_init.runner_alive(int(text))


def take_lock(ad):
    lock = path(ad, "lock")
    for _ in range(2):
        try:
            os.close(os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
            return True
        except FileExistsError:
            if holder_alive(ad):
                return False
            lock.unlink(missing_ok=True)  # a dead holder's
    return False


def next_session(ad):
    """A new session's id and folder: s<k>, numbered after every one there."""
    k = 1
    while True:
        try:
            (folder(ad) / f"s{k}").mkdir(parents=True)
            return f"s{k}"
        except FileExistsError:
            k += 1


def start(ad, opts):
    """Start the detached holder on `opts`; False while another holds the lock."""
    folder(ad).mkdir(parents=True, exist_ok=True)
    if not take_lock(ad):
        return False
    path(ad, "stop").unlink(missing_ok=True)
    path(ad, "args").write_text(json.dumps(opts), encoding="utf-8")
    write_session(ad, {"id": opts["id"], "state": STARTING, "started": now()})
    try:
        with open(path(ad, "log"), "w", encoding="utf-8") as log:
            subprocess.Popen([sys.executable, str(SCRIPTS / "autodev.py"), "_app-holder",
                              str(ad)], stdout=log, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        path(ad, "lock").unlink(missing_ok=True)
        raise
    return True


# ---------------------------------------------------------------- processes

def group_alive(pgid):
    """Whether any live process is left in process group `pgid` (a zombie
    nobody reaped is not one)."""
    if os.name == "nt":
        return False
    proc = Path("/proc")
    if (proc / "self" / "stat").exists():
        for entry in proc.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                fields = (entry / "stat").read_text().rsplit(")", 1)[-1].split()
            except OSError:
                continue
            if len(fields) > 2 and fields[2] == str(pgid) and fields[0] != "Z":
                return True
        return False
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def end_group(proc, grace):
    """Stop everything the start command left in its process group: SIGTERM,
    then SIGKILL to what is left after `grace` seconds. Returns how it went."""
    if os.name == "nt":
        cmd_run.stop(proc)
        return "its process tree was stopped"
    pgid = proc.pid
    if proc.poll() is not None and not group_alive(pgid):
        return f"it had exited already ({proc.returncode})"
    try:
        os.killpg(pgid, signal.SIGTERM)
    except OSError:
        pass
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        proc.poll()
        if not group_alive(pgid):
            return "it stopped at SIGTERM"
        time.sleep(0.1)
    cmd_run.stop(proc)  # SIGKILL to the group
    deadline = time.monotonic() + AFTER_STOP
    while group_alive(pgid) and time.monotonic() < deadline:
        time.sleep(0.1)
    return f"it ignored SIGTERM for {grace:g}s and was killed"


# ---------------------------------------------------------------- the holder

class Stop:
    """A SIGTERM asks the holder to stop the app and end."""
    asked = False

    @classmethod
    def handler(cls, _signum, _frame):
        cls.asked = True


class NotStarted(Exception):
    """The app could not be started or made ready: the blocker, and the last
    lines of the output that shows it."""

    def __init__(self, message, lines=()):
        super().__init__(message)
        self.message, self.lines = message, list(lines)


class Session:
    def __init__(self, ad, wt, rec, opts):
        self.ad, self.wt, self.recipe, self.opts = Path(ad), Path(wt), rec, opts
        self.id = opts["id"]
        self.dir = folder(ad) / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.tree, self.k, self.proc, self.start_log = None, 0, None, None
        self.record = {"id": self.id, "pid": os.getpid(), "state": STARTING,
                       "started": now(), "hold": opts["hold"]}

    def save(self, **values):
        self.record.update(values)
        write_session(self.ad, self.record)

    def log(self, step, **fields):
        append(self.ad, {"session": self.id, "at": now(), "step": step,
                         "tree": self.tree, **fields})

    def output(self, step):
        self.k += 1
        return self.dir / f"{self.k}-{step}.txt"

    def step(self, step, command, cap, quiet=False):
        """Run one of the recipe's commands in the worktree; (exit code or None
        on a timeout, its output file)."""
        out = self.output(step)
        code, seconds = cmd_run.execute(command, self.wt, out, cap)
        if not quiet:
            self.log(step, command=command, exit=code, seconds=seconds, output=str(out),
                     tail=tail_of(out))
        return code, out

    def ready(self, step, cap, until):
        """Run the readiness check until `until(code)` holds or `cap` seconds
        pass; one transcript entry for all the tries. The last exit code."""
        command, out = self.recipe["ready"], self.output(step)
        began, tries, code = time.monotonic(), 0, None
        while True:
            left = cap - (time.monotonic() - began)
            code, _ = cmd_run.execute(command, self.wt, out, max(1, min(READY_TRY, left)))
            tries += 1
            why = until(code)
            if why or time.monotonic() - began >= cap or Stop.asked:
                break
            time.sleep(READY_POLL)
        self.log(step, command=command, exit=code, tries=tries, output=str(out),
                 seconds=round(time.monotonic() - began, 1), tail=tail_of(out))
        return code, out, why

    def start_up(self):
        rec = self.recipe
        if "start" in rec:
            code, _ = self.step("ready-before", rec["ready"], READY_TRY)
            if code == 0:
                raise NotStarted(
                    f"the readiness check `{rec['ready']}` already passes before the app "
                    "is started: something else answers there (the port may be in use, "
                    "or an app was left running). Nothing was started; stop that one "
                    "first")
        for command in rec.get("seed") or []:
            code, out = self.step("seed", command, SEED_CAP)
            if code != 0:
                how = f"exited {code}" if code is not None else f"ran past {SEED_CAP}s"
                raise NotStarted(f"the seed command `{command}` {how}", tail_of(out))
        if "start" not in rec:
            return
        self.start_log = self.output("start")
        with open(self.start_log, "w", encoding="utf-8", errors="replace") as log:
            try:
                self.proc = subprocess.Popen(
                    rec["start"], shell=True, cwd=self.wt, stdout=log,
                    stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    start_new_session=(os.name != "nt"),
                    creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP
                                   if os.name == "nt" else 0))
            except OSError as exc:
                raise NotStarted(f"the start command `{rec['start']}` could not be "
                                 f"started: {exc}") from None
        self.log("start", command=rec["start"], pid=self.proc.pid,
                 output=str(self.start_log))
        self.save(pgid=self.proc.pid)
        cap = int(rec.get("ready_timeout") or recipe.READY_TIMEOUT)

        def settled(code):
            exited = self.proc.poll()
            if code == 0:
                return "ready"
            return "exited" if exited not in (None, 0) else ""

        code, out, why = self.ready("ready", cap, settled)
        if why == "ready":
            pass
        elif Stop.asked:
            raise NotStarted("the app was stopped by a signal before it was ready")
        elif why == "exited":
            raise NotStarted(f"the start command `{rec['start']}` exited "
                             f"{self.proc.returncode} before the app was ready",
                             tail_of(self.start_log))
        else:
            raise NotStarted(
                f"the app never became ready: `{rec['ready']}` did not exit 0 within "
                f"{cap}s of `{rec['start']}`",
                ["the start command's last lines:", *tail_of(self.start_log),
                 "the readiness check's last lines:", *tail_of(out)])
        for command in rec.get("sign_in") or []:
            code, out = self.step("sign-in", command, STEP_CAP)
            if code != 0:
                how = f"exited {code}" if code is not None else f"ran past {STEP_CAP}s"
                raise NotStarted(f"the sign-in command `{command}` {how}", tail_of(out))

    def hold(self):
        """Keep the app up; why it stops."""
        deadline = time.monotonic() + self.opts["hold"]
        watch, detached = self.opts.get("watch"), False
        while True:
            if path(self.ad, "stop").exists():
                return "`app down` asked"
            if Stop.asked:
                return "a signal asked the holder to stop"
            if time.monotonic() >= deadline:
                return (f"the hold time ({self.opts['hold']}s) passed with no `app down`")
            if watch and not cmd_init.runner_alive(watch):
                return "the command that started it ended"
            if self.proc is not None and not detached and self.proc.poll() is not None:
                # The start command returned: the app runs on without it (a
                # daemon) when the readiness check still passes.
                code, _ = self.step("ready", self.recipe["ready"], READY_TRY, quiet=True)
                if code != 0:
                    return f"the app exited ({self.proc.returncode}) while it was held up"
                detached = True
            time.sleep(0.2)

    def stop_app(self):
        """Stop what was started; (what could not be stopped, notes)."""
        rec, notes, failures = self.recipe, [], []
        if self.proc is None:
            return failures, notes
        if "stop" in rec:
            code, _ = self.step("stop", rec["stop"], STEP_CAP)
            if code != 0:
                notes.append(f"the stop command `{rec['stop']}` "
                             + (f"exited {code}" if code is not None
                                else f"ran past {STEP_CAP}s"))
        how = end_group(self.proc, self.opts["grace"])
        self.log("stopped", command=rec["start"], exit=self.proc.returncode, how=how,
                 output=str(self.start_log), tail=tail_of(self.start_log))
        notes.append(f"the start command's process group: {how}")
        if group_alive(self.proc.pid):
            failures.append(f"process group {self.proc.pid} still has a live process "
                            "after SIGKILL")
        code, _, _ = self.ready("ready-after", AFTER_STOP, lambda c: "" if c == 0 else "down")
        if code == 0:
            failures.append(f"the readiness check `{rec['ready']}` still passes after the "
                            "stop: the app, or part of it, runs on outside the process "
                            "group the start command got (a start command that puts "
                            "the app in the background needs a `stop` command in the "
                            "recipe)")
        return failures, notes

    def run(self):
        from .cmd_work import print_tree
        os.environ[RUN_DIR_ENV] = str(run_dir(self.ad))
        os.environ[EVIDENCE_ENV] = str(self.dir)
        run_dir(self.ad).mkdir(parents=True, exist_ok=True)
        blocker, lines, why = None, [], ""
        failures, notes, changed = [], [], []
        try:
            self.tree = print_tree(str(self.wt))
            self.save(tree=self.tree)
            self.log("tree")
            self.start_up()
            self.save(state=UP, up_at=now())
            why = self.hold()
        except NotStarted as exc:
            blocker, lines = exc.message, exc.lines
        except Fail as exc:  # a command stopped by a signal, a script that can't run
            blocker = str(exc)
        except Exception as exc:  # never skip the stop below
            blocker = f"{type(exc).__name__}: {exc}"
        finally:
            for name in ("SIGTERM", "SIGINT", "SIGHUP"):  # nothing cuts the stop short
                if hasattr(signal, name):
                    signal.signal(getattr(signal, name), signal.SIG_IGN)
            Stop.asked = False
            try:
                failures, notes = self.stop_app()
            except Exception as exc:
                failures = [f"stopping it failed: {type(exc).__name__}: {exc}"]
            tree_after = None
            try:
                tree_after = print_tree(str(self.wt))
                if self.tree and tree_after != self.tree:
                    changed = changed_files(self.wt, self.tree, tree_after)
            except Fail as exc:
                notes.append(f"the tree could not be read after the stop: {exc}")
            if failures:
                outcome = "stop_failed"
                message = "the app could not be stopped: " + "; ".join(failures)
                if blocker:
                    message += f" (it had not started: {blocker})"
            elif blocker:
                outcome, message = "not_started", blocker
            elif changed:
                outcome = "tree_changed"
                message = (f"the recipe's commands changed {len(changed)} file(s) git "
                           "tracks or would add")
            else:
                outcome, message = "stopped", f"the app was stopped: {why}"
            self.log("end", outcome=outcome, message=message, changed=changed, notes=notes,
                     lines=lines, tree_after=tree_after, why=why)
            self.save(state=ENDED, outcome=outcome, message=message, changed=changed,
                      notes=notes, lines=lines, why=why, ended=now())


def changed_files(wt, before, after):
    done = subprocess.run(["git", "-C", str(wt), "diff", "--name-only", "-z", before, after],
                          capture_output=True, check=False)
    return [os.fsdecode(n) for n in done.stdout.split(b"\0") if n]


def holder(ad):
    """The detached holder: run the session, record how it ended."""
    ad = Path(ad)
    for name in ("SIGINT", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_IGN)
    signal.signal(signal.SIGTERM, Stop.handler)
    path(ad, "lock").write_text(f"{os.getpid()}\n", encoding="utf-8")
    opts = {}
    try:
        opts = json.loads(path(ad, "args").read_text(encoding="utf-8"))
        state = st.load(ad)
        rec, why = recipe.usable(state, ad)
        if rec is None:
            raise Fail(why)
        Session(ad, state["worktree"], rec, opts).run()
    except Exception as exc:  # before a session could run: nothing was started
        message = f"the holder could not run: {type(exc).__name__}: {exc}"
        sid = opts.get("id") or "s0"
        append(ad, {"session": sid, "at": now(), "step": "end", "outcome": "not_started",
                    "message": message, "changed": [], "tree": None})
        write_session(ad, {"id": sid, "state": ENDED, "outcome": "not_started",
                           "message": message, "changed": [], "notes": [], "lines": [],
                           "ended": now()})
    finally:
        try:  # only its own: a lock taken over since is another holder's
            if path(ad, "lock").read_text().strip() == str(os.getpid()):
                path(ad, "lock").unlink()
        except OSError:
            pass


# ---------------------------------------------------------------- the readers

def observed(ad, cid, tree=None):
    """(True, "") when the transcript shows condition `cid` exercised against
    the running app: an `exercise` entry that ran to its end, on `tree` when
    one is given, in a session that ended without the recipe changing the
    tree. Else (False, why not)."""
    entries = transcript(ad)
    ends = {e.get("session"): e for e in entries if e.get("step") == "end"}
    mine = [e for e in entries if e.get("step") == "exercise"
            and str(e.get("condition")) == str(cid)]
    if not mine:
        return False, "`autodev.py app do` recorded no run for it"
    ran = [e for e in mine if e.get("exit") is not None]
    if not ran:
        return False, "every `app do` run for it timed out"
    if tree:
        ran = [e for e in ran if e.get("tree") == tree]
        if not ran:
            return False, f"its `app do` runs were on other code than tree {tree}"
    closed = [e for e in ran if e.get("session") in ends]
    if not closed:
        return False, "the app it ran against was never stopped: run `app down`"
    if all(ends[e["session"]].get("outcome") == "tree_changed" for e in closed):
        return False, ("the recipe's commands changed the tree in that session, so what "
                       "ran was not the code as committed")
    return True, ""


def left_running(ad):
    """A line for the user when the newest session could not stop its app."""
    session = read_session(ad)
    if not session or session.get("outcome") != "stop_failed":
        return None
    return (f"The app the run recipe started may still be running: {session.get('message')}"
            + (f" (process group {session['pgid']})" if session.get("pgid") else "")
            + ". Stop it by hand.")
